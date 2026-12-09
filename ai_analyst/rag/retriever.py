"""
ai_analyst/rag/retriever.py
---------------------------
High-level RAG retriever.

Two entry points:

  retrieve_for_claim(claim_intelligence, user_message, top_k)
      The claim path used by the session summary and chat. The query is
      built by claim_query.build_claim_query: the prediction API's SHAP
      drivers (with the claim's values) and the claim context lead; Thynk
      fired rules only support, by exact ID in at most two slots. Exact
      activity/diagnosis code matches fill up to two more slots. See
      rule_search.search_rules_for_claim.

  query(query_text, top_k, min_similarity)
      Plain semantic search for free text (Knowledge Base search).

Both return a formatted block for LLM prompt injection, including each
rule's Jira documentation (guideline, sub-rule logic, related tickets)
when the store has it (UAE "uae_rag").

Usage:
    from ai_analyst.rag.retriever import Retriever

    retriever = Retriever(region="uae")
    block = retriever.retrieve_for_claim(claim_intelligence, user_message="why denied?")
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from .claim_query import ClaimQuery, build_claim_query
from .embedder import Embedder
from .rule_search import format_rules_block, search_rules_for_claim
from .rule_store import count_rules, similarity_search

logger = logging.getLogger(__name__)

# Minimum similarity threshold — below this rules are too off-topic
_MIN_SIMILARITY = 0.40

# Kept for callers that import it; the claim query now uses
# claim_query.FEATURE_NAMES with the claim's actual values.
_SHAP_FEATURE_LABELS: dict[str, str] = {
    "activity_code":          "procedure code medical necessity",
    "cpt_category":           "CPT procedure category",
    "icd_category":           "ICD diagnosis category clinical",
    "primary_diagnosis_code": "primary diagnosis ICD code",
    "length_of_stay":         "length of stay inpatient admission",
    "patient_age":            "patient age clinical appropriateness",
    "gender":                 "patient gender clinical appropriateness",
    "encounter_type":         "encounter type inpatient outpatient",
    "claim_gross":            "claim amount billing",
    "claim_net":              "net claim amount billing",
    "clinician_profession":   "clinician specialty provider type",
    "facility_type":          "facility type hospital clinic",
    "payer_classification":   "payer insurance classification",
    "payer_id":               "payer insurance company",
    "nationality":            "patient nationality",
    "payer_name":             "payer insurance plan",
    "network":                "insurance network",
}


def with_thynk_fired_rules(
    results: List[Dict[str, Any]],
    claim_intelligence: Dict[str, Any],
    region: str = "uae",
    max_fired: int = 3,
) -> List[Dict[str, Any]]:
    """Put the rules Thynk fired on this claim (by exact ID, most severe
    first) ahead of the claim-driven results, without duplicates."""
    from .claim_query import _thynk_rule_ids
    from .rule_store import get_rules_by_ids

    fired_ids = _thynk_rule_ids(claim_intelligence, max_fired)
    fired = get_rules_by_ids(fired_ids, region=region) if fired_ids else []
    for r in fired:
        r["source"] = "thynk_fired"
        r.setdefault("matched_codes", [])
    seen = {r["rule_id"] for r in fired}
    rest = []
    for r in results:
        if r["rule_id"] in seen:
            continue
        seen.add(r["rule_id"])
        rest.append(r)
    return fired + rest


class Retriever:
    """
    Embed a query and retrieve relevant Thynk rules for one region.
    """

    def __init__(self, region: str = "uae") -> None:
        self._embedder = Embedder()
        self._region = region.lower()

        total = count_rules(region=self._region)
        logger.info(
            "[Retriever] Ready for region '%s'. Rule store contains %d indexed rules.",
            self._region.upper(), total
        )

    # ------------------------------------------------------------------ #
    # Claim path (summary, chat)
    # ------------------------------------------------------------------ #

    def search_for_claim(
        self,
        claim_intelligence: Dict[str, Any],
        user_message: str = "",
        top_k: int = 6,
        min_similarity: float = _MIN_SIMILARITY,
    ) -> List[Dict[str, Any]]:
        """Structured results (dicts with metadata, source, similarity)."""
        cq = build_claim_query(claim_intelligence, user_message=user_message)
        logger.info("[Retriever] Claim query (%s): %s", self._region.upper(), cq.text[:200])
        return search_rules_for_claim(
            cq, self._embedder, region=self._region,
            top_k=top_k, min_similarity=min_similarity,
        )

    def retrieve_for_claim(
        self,
        claim_intelligence: Dict[str, Any],
        user_message: str = "",
        top_k: int = 6,
        min_similarity: float = _MIN_SIMILARITY,
    ) -> Optional[str]:
        """Formatted rule block for the prompt, or None if nothing relevant.
        Never raises: a failed retrieval returns None, as before."""
        try:
            results = self.search_for_claim(
                claim_intelligence, user_message=user_message,
                top_k=top_k, min_similarity=min_similarity,
            )
        except Exception as exc:
            logger.warning("[Retriever] Claim retrieval failed silently: %s", exc)
            return None
        return format_rules_block(results) if results else None

    # ------------------------------------------------------------------ #
    # Free-text path
    # ------------------------------------------------------------------ #

    def query(
        self,
        query_text: str,
        top_k: int = 4,
        min_similarity: float = _MIN_SIMILARITY,
    ) -> Optional[str]:
        """
        Retrieve relevant Thynk rules for a free-text query.

        Returns a formatted string block for LLM prompt injection,
        or None if no relevant rules are found.
        """
        if not query_text or not query_text.strip():
            return None

        try:
            query_vec = self._embedder.embed(query_text)
            results = similarity_search(query_vec, region=self._region, top_k=top_k)
            relevant = [r for r in results if r["similarity"] >= min_similarity]

            if not relevant:
                logger.info(
                    "[Retriever] No rules above threshold %.2f for query: %s",
                    min_similarity, query_text[:80],
                )
                return None

            logger.info(
                "[Retriever] Retrieved %d relevant rules (top sim=%.3f).",
                len(relevant), relevant[0]["similarity"],
            )
            return format_rules_block(relevant)

        except Exception as exc:
            logger.warning("[Retriever] Query failed silently: %s", exc)
            return None

    # ------------------------------------------------------------------ #
    # Compatibility
    # ------------------------------------------------------------------ #

    @staticmethod
    def build_claim_query(user_message: str, claim_intelligence: dict) -> ClaimQuery:
        return build_claim_query(claim_intelligence, user_message=user_message)

    @staticmethod
    def build_query(user_message: str, claim_intelligence: dict) -> str:
        """Semantic query text for a claim (see claim_query.build_claim_query)."""
        return build_claim_query(claim_intelligence, user_message=user_message).text

    @staticmethod
    def _format(rules: List[dict]) -> str:
        return format_rules_block(rules)
