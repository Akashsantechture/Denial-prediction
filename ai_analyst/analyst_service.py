import json
import json
import threading
import traceback
from typing import Any, Dict, Optional

from .session_manager import SessionManager
from .llm_reasoner    import LLMReasoner


class AnalystService:

    def __init__(
        self,
        session_manager: SessionManager,
        llm_reasoner: LLMReasoner,
        retriever=None,          # rag.retriever.Retriever - optional
    ):

        self.session_manager = session_manager
        self.llm_reasoner    = llm_reasoner
        self.retriever       = retriever   # None when RAG is not available

    # ============================================================
    # CREATE SESSION
    # ============================================================

    def create_session(
        self,
        claim_intelligence: Dict[str, Any],
        region: str = "uae",
        auto_summarize: bool = True,
        use_thynk: bool = True,
        use_rag: bool = True,
    ) -> tuple[str, str | None]:
        """
        Create a new analyst session with optional auto-summary.
        """
        # --------------------------------------------------------
        # Enrich with Thynk validation data (backend-only lookup)
        # --------------------------------------------------------

        claim_id = (
            claim_intelligence.get("claim", {}).get("claim_id")
            or claim_intelligence.get("claim_id")
        )

        # -- Run Thynk API + RAG retrieval in parallel ------------
        # Thynk takes 5-15s. By running it concurrently with session
        # creation prep, the user sees results faster.
        from concurrent.futures import ThreadPoolExecutor, as_completed

        thynk_data      = None
        retrieved_rules = None

        def _fetch_thynk():
            try:
                from . import thynk_client
                result = thynk_client.validate(claim_intelligence, region=region)
                if result:
                    print(
                        f"[ThynkClient] Live API: {result['summary']['total']} rules "
                        f"(CRITICAL={result['summary']['critical']} "
                        f"SEVERE={result['summary']['severe']} "
                        f"WARNING={result['summary']['warning']})"
                    )
                return result
            except Exception as exc:
                print(f"[ThynkClient] Live call failed silently: {exc}")
                return None

        def _fetch_rag():
            if self.retriever is None:
                return None
            try:
                from .rag.retriever import Retriever
                region_retriever = Retriever(region=region)
                # Claim context + SHAP drivers lead the query (rag/claim_query.py).
                # Thynk runs in parallel here; its fired rules are added by ID
                # once it returns (see below).
                rules = region_retriever.search_for_claim(claim_intelligence, top_k=8)
                print(f"[InitialSummary] RAG retrieved {len(rules)} rules for region {region.upper()}")
                return rules
            except Exception as exc:
                print(f"[RAG] Retrieval failed silently: {exc}")
                return None

        # Fire both in parallel — whichever finishes first doesn't block the other
        with ThreadPoolExecutor(max_workers=2) as executor:
            future_thynk = executor.submit(_fetch_thynk) if use_thynk else None
            future_rag   = executor.submit(_fetch_rag)   if use_rag   else None
            thynk_data   = future_thynk.result() if future_thynk else None
            rag_results  = future_rag.result()   if future_rag   else None

        if not use_thynk:
            print(f"[ThynkClient] Skipped — use_thynk=False for session")
        if not use_rag:
            print(f"[RAG] Skipped — use_rag=False for session")

        claim_intelligence = dict(claim_intelligence)
        if thynk_data:
            claim_intelligence["thynk_validation"] = thynk_data
        else:
            print(f"[ThynkClient] No Thynk data for claim {claim_id} - session will use model evidence only.")
            claim_intelligence["thynk_validation"] = None

        # Add the rules Thynk fired (with their guideline and logic) to the
        # claim-driven rules, then format the block for the summary prompt.
        retrieved_rules = None
        if rag_results is not None:
            try:
                from .rag.retriever import with_thynk_fired_rules
                from .rag.rule_search import format_rules_block
                combined = with_thynk_fired_rules(rag_results, claim_intelligence, region=region)
                retrieved_rules = format_rules_block(combined) if combined else None
            except Exception as exc:
                print(f"[RAG] Could not add Thynk-fired rules: {exc}")

        # Create session
        session_id = self.session_manager.create_session(claim_intelligence)

        # ── Fire agent pipeline in background (Option B) ──────
        # Runs asynchronously — never blocks session creation or summary.
        # Skipped when use_rag=False: agents are rule-driven and have no
        # value without knowledge-base retrieval.
        if self.retriever is not None and use_rag:
            self._run_agent_pipeline_async(session_id, claim_intelligence, region)
        elif not use_rag:
            print(f"[AgentPipeline] Skipped — use_rag=False for session {session_id}")

        # --------------------------------------------------------
        # Generate initial summary if requested
        # --------------------------------------------------------

        if not auto_summarize:
            return session_id, None

        initial_summary = None
        rag_used = retrieved_rules is not None

        try:
            initial_summary = self.llm_reasoner.generate_initial_summary(
                claim_intelligence=claim_intelligence,
                retrieved_rules=retrieved_rules,
                region=region
            )

            self.session_manager.add_message(
                session_id=session_id,
                role="assistant",
                content=initial_summary,
            )

            print(f"[InitialSummary] Generated for session {session_id} (RAG: {rag_used})")

        except Exception as exc:
            print(f"[InitialSummary] Generation failed: {exc}")
            import traceback
            traceback.print_exc()
            initial_summary = None

        return session_id, initial_summary

    # ============================================================
    # BACKGROUND AGENT PIPELINE (Option B)
    # ============================================================

    def _run_agent_pipeline_async(
        self,
        session_id:         str,
        claim_intelligence: Dict[str, Any],
        region:             str,
    ) -> None:
        """
        Fire-and-forget: run the 3-agent pipeline in a background thread.
        Results are stored back into the session's claim intelligence
        under the key 'agent_analysis'.

        Never raises — all failures are caught and logged.
        """
        def _run():
            try:
                print(f"[AgentPipeline] Starting for session {session_id} (region: {region.upper()})")

                from .agent.orchestrator import SMEOrchestrator

                orch = SMEOrchestrator.from_config(region=region, top_k=6)

                # Build compact context strings for the agents
                claim      = claim_intelligence.get("claim", {})
                prediction = claim_intelligence.get("prediction", {})
                shap       = claim_intelligence.get("top_shap_contributions", [])

                # The agents compare rule conditions (codes, payer/receiver IDs,
                # diagnoses, approvals, time windows) with claim values, so they
                # need the activities and identifiers, not just the header.
                thynk = claim_intelligence.get("thynk_validation") or {}
                claim_context = json.dumps({
                    **{k: claim.get(k) for k in (
                        "claim_id", "primary_diagnosis_code", "icd_category",
                        "encounter_type", "encounter_start", "encounter_end",
                        "length_of_stay", "patient_age", "gender", "nationality",
                        "payer_classification", "payer_name", "payer_id",
                        "receiver_id", "network", "regulator", "facility_type",
                        "facility_id", "provider_id", "clinician_profession",
                        "claim_gross", "claim_net",
                    ) if claim.get(k) not in (None, "")},
                    "activities": [
                        {k: a.get(k) for k in (
                            "activity_code", "activity_description", "activity_type",
                            "activity_quantity", "activity_net", "activity_start",
                            "prior_auth_id", "diagnoses",
                        ) if a.get(k) not in (None, "")}
                        for a in claim.get("activities") or []
                    ],
                    "thynk_fired_rules": [
                        {k: i.get(k) for k in ("ruleId", "severity", "objectType", "objectId", "shortMessage")}
                        for i in (thynk.get("all") or [])
                    ] if thynk.get("found") else [],
                }, indent=2, default=str)

                predictions_str = json.dumps({
                    "claim_risk_level":          prediction.get("claim_risk_level"),
                    "claim_denial_probability":  prediction.get("claim_denial_probability_pct"),
                    "denied_activities": [
                        {
                            "activity_code":          a.get("activity_code"),
                            "denial_probability":     a.get("denial_probability"),
                            "predicted_denial_reason": a.get("predicted_denial_reason"),
                        }
                        for a in prediction.get("activity_predictions", [])
                        if a.get("predicted_denial")
                    ],
                }, indent=2)

                shap_str = json.dumps([
                    {"feature": d.get("feature"), "shap_value": d.get("shap_value"),
                     "direction": d.get("direction")}
                    for d in shap[:8]
                ], indent=2)

                # Run the full 3-agent pipeline
                result = orch.run(
                    claim_context, predictions_str, shap_str,
                    claim_intelligence=claim_intelligence,
                )

                # Store results back into the session's claim intelligence
                ci = self.session_manager.get_claim_intelligence(session_id)
                if isinstance(ci, dict):
                    ci["agent_analysis"] = {
                        "status":          "completed",
                        "region":          region,
                        "rule_matching":   result.get("rule_matching"),
                        "gap_analysis":    result.get("gap_analysis"),
                        "sme_analysis":    result.get("sme_analysis"),
                        "retrieved_rules": result.get("knowledge_base", {}).get("retrieved_rules_count", 0),
                    }
                    self.session_manager.update_claim_intelligence(session_id, ci)
                    print(f"[AgentPipeline] Completed for session {session_id} — "
                          f"rules={result.get('knowledge_base', {}).get('retrieved_rules_count', 0)} "
                          f"gaps={len(result.get('gap_analysis', {}).get('gaps', []))}")

            except Exception as exc:
                print(f"[AgentPipeline] Failed for session {session_id}: {exc}")
                traceback.print_exc()
                # Store failure status so frontend can show it
                try:
                    ci = self.session_manager.get_claim_intelligence(session_id)
                    if isinstance(ci, dict) and "agent_analysis" not in ci:
                        ci["agent_analysis"] = {"status": "failed", "error": str(exc)}
                        self.session_manager.update_claim_intelligence(session_id, ci)
                except Exception:
                    pass

        t = threading.Thread(target=_run, daemon=True)
        t.start()

    # ============================================================
    # CHAT
    # ============================================================

    def chat(
        self,
        session_id: str,
        user_message: str,
        use_rag: bool = True,   # False skips RAG retrieval for this turn
        region: str = "uae",
    ) -> tuple[str, bool]:

        region = region.lower()
        if region not in ("uae", "ksa"):
            region = "uae"

        claim_intelligence = self.session_manager.get_claim_intelligence(session_id)

        # -- Retrieve relevant rules from knowledge base (respects use_rag flag) --
        retrieved_rules: Optional[str] = None
        rag_used = False

        if self.retriever is not None and use_rag:
            try:
                from .rag.retriever import Retriever
                region_retriever = Retriever(region=region)
                retrieved_rules = region_retriever.retrieve_for_claim(
                    claim_intelligence or {},
                    user_message=user_message,
                    top_k=6,
                )
                if retrieved_rules:
                    rag_used = True
                    print(f"[RAG] Rules retrieved for session {session_id} (region: {region.upper()}).")
                else:
                    print(f"[RAG] No rules above threshold for session {session_id}.")
            except Exception as exc:
                print(f"[RAG] Retrieval failed silently: {exc}")
                retrieved_rules = None

        # -- Store user message ----------------------------------
        self.session_manager.add_message(
            session_id=session_id,
            role="user",
            content=user_message,
        )

        conversation = self.session_manager.get_messages(session_id)

        print("\n" + "=" * 80)
        print("ANALYST SERVICE -> LLM")
        print("=" * 80)
        print("\nSESSION:")
        print(session_id)
        print("\nUSER QUESTION:")
        print(user_message)
        print("\nRAG RULES RETRIEVED:", "YES" if retrieved_rules else "NO")
        print("=" * 80 + "\n")

        answer = self.llm_reasoner.generate_response(
            claim_intelligence=claim_intelligence,
            conversation=conversation,
            user_message=user_message,
            retrieved_rules=retrieved_rules,
        )

        self.session_manager.add_message(
            session_id=session_id,
            role="assistant",
            content=answer,
        )

        return answer, rag_used
