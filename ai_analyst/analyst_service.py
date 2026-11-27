import json
import traceback
from typing import Any, Dict, Optional

from .session_manager import SessionManager
from .llm_reasoner    import LLMReasoner


class AnalystService:

    def __init__(
        self,
        session_manager: SessionManager,
        llm_reasoner: LLMReasoner,
        retriever=None,          # rag.retriever.Retriever — optional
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

        # ── Run Thynk API + RAG retrieval in parallel ─────────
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
                query_parts = []
                activities = claim_intelligence.get("prediction", {}).get("activity_predictions", [])
                denied = [a["activity_code"] for a in activities if a.get("predicted_denial")]
                if denied:
                    query_parts.append(f"Denied activities: {', '.join(denied)}")
                claim = claim_intelligence.get("claim", {})
                dx = claim.get("primary_diagnosis_code", "")
                if dx:
                    query_parts.append(f"Primary diagnosis: {dx}")
                query_text = " | ".join(query_parts) if query_parts else "Claim overview and compliance"
                rules = region_retriever.query(query_text, top_k=8)
                if rules:
                    print(f"[InitialSummary] RAG retrieved rules for region {region.upper()}")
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
            print(f"[ThynkClient] No Thynk data for claim {claim_id} — session will use model evidence only.")
            claim_intelligence["thynk_validation"] = None

        # Create session
        session_id = self.session_manager.create_session(claim_intelligence)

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

        # ── Always retrieve relevant rules from knowledge base ──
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
                retrieved_rules = region_retriever.query(query_text, top_k=4)
                if retrieved_rules:
                    rag_used = True
                    print(f"[RAG] Rules retrieved for session {session_id} (region: {region.upper()}).")
                else:
                    print(f"[RAG] No rules above threshold for session {session_id}.")
            except Exception as exc:
                print(f"[RAG] Retrieval failed silently: {exc}")
                retrieved_rules = None

        # ── Store user message ────────────────────────────────
        self.session_manager.add_message(
            session_id=session_id,
            role="user",
            content=user_message,
        )

        conversation = self.session_manager.get_messages(session_id)

        print("\n" + "=" * 80)
        print("ANALYST SERVICE → LLM")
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
