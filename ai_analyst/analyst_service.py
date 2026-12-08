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
                from .rag.retriever import Retriever, _SHAP_FEATURE_LABELS
                region_retriever = Retriever(region=region)
                query_parts = []

                # -- Layer 2: Activity codes ----------------------
                activities = claim_intelligence.get("prediction", {}).get("activity_predictions", [])
                denied = [
                    a["activity_code"]
                    for a in activities
                    if a.get("predicted_denial") and a.get("activity_code")
                ]
                if denied:
                    query_parts.append(f"Denied activities: {', '.join(denied)}")

                all_codes = [a["activity_code"] for a in activities if a.get("activity_code")]
                non_denied = [c for c in all_codes if c not in denied]
                if non_denied:
                    query_parts.append(f"Other billed codes: {', '.join(non_denied)}")

                # -- Layer 3: Diagnosis codes ----------------------
                claim = claim_intelligence.get("claim", {})
                dx = claim.get("primary_diagnosis_code", "")
                if dx:
                    query_parts.append(f"Primary diagnosis: {dx}")

                sec_dx_seen: set = set()
                sec_dx_list: list = []
                for act_data in claim.get("activities", []):
                    for diag in act_data.get("diagnoses", []):
                        code = diag.get("diagnosis_code", "")
                        dtype = (diag.get("diagnosis_type") or "").lower()
                        if code and code != dx and code not in sec_dx_seen and dtype != "principal":
                            sec_dx_seen.add(code)
                            sec_dx_list.append(code)
                if sec_dx_list:
                    query_parts.append(f"Secondary diagnoses: {', '.join(sec_dx_list[:6])}")

                # -- Layer 4: ICD clinical category ---------------
                icd_category = claim.get("icd_category", "")
                if icd_category and icd_category not in ("Unknown", ""):
                    query_parts.append(f"Clinical category: {icd_category}")

                # -- Layer 5: Predicted denial reason labels -------
                reason_labels: list = []
                for act in activities:
                    if act.get("predicted_denial") and act.get("predicted_denial_reason"):
                        label = act["predicted_denial_reason"]
                        if label and label not in reason_labels:
                            reason_labels.append(label)
                if reason_labels:
                    query_parts.append(f"Predicted denial reasons: {', '.join(reason_labels)}")

                # -- Layer 7: SHAP drivers -------------------------
                # Note: Thynk runs in parallel here so its result is not yet
                # available. SHAP drivers are therefore the primary enrichment
                # signal alongside activity and diagnosis codes.
                shap_contribs = claim_intelligence.get("top_shap_contributions", [])
                denial_drivers = [d for d in shap_contribs if d.get("shap_value", 0) > 0]
                if denial_drivers:
                    top_labels = []
                    for driver in denial_drivers[:3]:
                        feature = driver.get("feature", "")
                        label = _SHAP_FEATURE_LABELS.get(feature, feature.replace("_", " "))
                        if label:
                            top_labels.append(label)
                    if top_labels:
                        query_parts.append(f"Model risk factors: {', '.join(top_labels)}")

                    # If nothing else is specific, escalate SHAP to give RAG real signal
                    if not denied and not dx:
                        extended = []
                        for driver in denial_drivers[:5]:
                            feature = driver.get("feature", "")
                            label = _SHAP_FEATURE_LABELS.get(feature, feature.replace("_", " "))
                            val = driver.get("shap_value", 0)
                            if label:
                                extended.append(f"{label} (impact {val:+.3f})")
                        if extended:
                            query_parts.append(
                                "Top denial risk drivers: " + "; ".join(extended)
                            )

                query_text = " | ".join(query_parts) if query_parts else "Claim overview and compliance"
                print(f"[RAG] Initial query ({region.upper()}): {query_text[:120]}...")
                rules = region_retriever.query(query_text, top_k=8)
                if rules:
                    print(f"[InitialSummary] RAG retrieved rules for region {region.upper()}")
                else:
                    print(f"[RAG] No rules above threshold for initial session ({region.upper()}).")
                return rules
            except Exception as exc:
                print(f"[RAG] Retrieval failed silently: {exc}")
                return None

        # Fire both in parallel — whichever finishes first doesn't block the other
        with ThreadPoolExecutor(max_workers=2) as executor:
            future_thynk = executor.submit(_fetch_thynk)
            future_rag   = executor.submit(_fetch_rag)
            thynk_data      = future_thynk.result()
            retrieved_rules = future_rag.result()

        claim_intelligence = dict(claim_intelligence)
        if thynk_data:
            claim_intelligence["thynk_validation"] = thynk_data
        else:
            print(f"[ThynkClient] No Thynk data for claim {claim_id} - session will use model evidence only.")
            claim_intelligence["thynk_validation"] = None

        # Create session
        session_id = self.session_manager.create_session(claim_intelligence)

        # ── Fire agent pipeline in background (Option B) ──────
        # Runs asynchronously — never blocks session creation or summary.
        # Results stored under claim_intelligence["agent_analysis"].
        if self.retriever is not None:
            self._run_agent_pipeline_async(session_id, claim_intelligence, region)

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

                claim_context = json.dumps({
                    "claim_id":               claim.get("claim_id"),
                    "primary_diagnosis_code": claim.get("primary_diagnosis_code"),
                    "encounter_type":         claim.get("encounter_type"),
                    "payer_classification":   claim.get("payer_classification"),
                    "facility_type":          claim.get("facility_type"),
                    "patient_age":            claim.get("patient_age"),
                    "gender":                 claim.get("gender"),
                }, indent=2)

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
                result = orch.run(claim_context, predictions_str, shap_str)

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
        use_rag: bool = True,   # kept for API compat, always True internally
        region: str = "uae",
    ) -> tuple[str, bool]:

        region = region.lower()
        if region not in ("uae", "ksa"):
            region = "uae"

        claim_intelligence = self.session_manager.get_claim_intelligence(session_id)

        # -- Always retrieve relevant rules from knowledge base --
        retrieved_rules: Optional[str] = None
        rag_used = False

        if self.retriever is not None:
            try:
                from .rag.retriever import Retriever
                region_retriever = Retriever(region=region)
                query_text = region_retriever.build_query(
                    user_message=user_message,
                    claim_intelligence=claim_intelligence,
                )
                print(f"[RAG] Chat query ({region.upper()}): {query_text[:120]}...")
                retrieved_rules = region_retriever.query(query_text, top_k=4)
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
