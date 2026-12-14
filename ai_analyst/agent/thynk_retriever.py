"""
ai_analyst/agent/thynk_retriever.py
-----------------------------------
LangChain retriever over the Thynk rule store (ChromaDB; UAE "uae_rag").

Two ways in:

  retrieve_for_claim(claim_intelligence)
      The agent pipeline's path. Uses the same claim query and slot logic
      as rag/retriever.py (rag/claim_query.py, rag/rule_search.py): SHAP
      drivers with claim values lead, Thynk fired rules support by exact ID,
      exact code matches fill up to two slots.

  invoke(query)  (LangChain BaseRetriever)
      Plain semantic search for a free-text query.

Each Document's page_content is the formatted rule block, including the
rule's Jira documentation (guideline, sub-rule logic, related tickets);
metadata carries rule_id, source, similarity and the documentation fields.

Unlike rag/retriever.py, embedding and query errors are NOT swallowed, so a
retrieval failure is never mistaken for "no applicable rules".

Usage:
    retriever = ThynkRuleRetriever(region="uae", top_k=6)
    docs = retriever.retrieve_for_claim(claim_intelligence)
    docs = retriever.invoke("medical necessity lipid panel E78.5")
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import PrivateAttr

from ..rag.claim_query import build_claim_query
from ..rag.embedder import Embedder
from ..rag.rule_search import candidate_rules_for_claim, format_rule, search_rules_for_claim
from ..rag.rule_store import _get_collection, _to_result

logger = logging.getLogger(__name__)

# Metadata copied onto each Document (scalar values only).
_DOC_METADATA_KEYS = (
    "rule_name", "parent_rule_id", "package_name", "severity", "object_type",
    "denial_category", "regulator", "payer", "doc_status", "subrule_match",
    "needs_review", "defining_ticket", "medical_source",
    # DRL facts for the orchestrator's engine check
    "has_drl", "preconditions_json", "engine_contexts", "engine_history",
)


class ThynkRuleRetriever(BaseRetriever):
    """Embed a query with Gemini and return the most relevant Thynk rules."""

    region: str = "uae"
    top_k: int = 6
    min_similarity: float = 0.40

    _embedder: Any = PrivateAttr(default=None)

    def model_post_init(self, __context: Any) -> None:
        self.region = self.region.lower()
        self._embedder = Embedder()

    def _to_document(self, result: Dict[str, Any]) -> Document:
        meta = result.get("metadata") or {}
        metadata = {
            "rule_id":       result["rule_id"],
            "title":         result.get("title", ""),
            "short_message": result.get("short_message", ""),
            "long_message":  result.get("long_message", ""),
            "similarity":    result.get("similarity"),
            "source":        result.get("source", "semantic"),
            "matched_codes": result.get("matched_codes", []),
            "match_kind":    result.get("match_kind", ""),
            "precondition_status": result.get("precondition_status", ""),
            "region":        self.region,
        }
        for key in _DOC_METADATA_KEYS:
            if key in meta:
                metadata[key] = meta[key]
        return Document(page_content=format_rule(result), metadata=metadata)

    def retrieve_for_claim(self, claim_intelligence: Dict[str, Any], user_message: str = "") -> List[Document]:
        cq = build_claim_query(claim_intelligence, user_message=user_message)
        logger.info("[ThynkRuleRetriever] Claim query (%s): %s", self.region.upper(), cq.text[:200])
        results = search_rules_for_claim(
            cq, self._embedder, region=self.region,
            top_k=self.top_k, min_similarity=self.min_similarity,
        )
        return [self._to_document(r) for r in results]

    def retrieve_candidates_for_claim(
        self, claim_intelligence: Dict[str, Any], max_rules: int = 20,
    ) -> List[Document]:
        """Rules this claim could violate (see rule_search.candidate_rules_for_claim):
        every Thynk-fired rule, the best rule per SHAP driver and denied
        activity, and the rules whose code lists name the claim's codes."""
        cq = build_claim_query(claim_intelligence, max_thynk=8)
        results = candidate_rules_for_claim(
            cq, self._embedder, region=self.region,
            max_rules=max_rules, min_similarity=self.min_similarity,
        )
        return [self._to_document(r) for r in results]

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: CallbackManagerForRetrieverRun,
    ) -> List[Document]:
        if not query or not query.strip():
            return []

        query_vec = self._embedder.embed(query)

        col = _get_collection(self.region)
        n_results = min(self.top_k, col.count())
        if n_results == 0:
            logger.warning("[ThynkRuleRetriever] Rule store for '%s' is empty.", self.region)
            return []

        results = col.query(
            query_embeddings=[query_vec],
            n_results=n_results,
            include=["metadatas", "distances"],
        )

        docs: List[Document] = []
        for rule_id, meta, dist in zip(
            results["ids"][0], results["metadatas"][0], results["distances"][0]
        ):
            result = _to_result(rule_id, meta, dist)
            if result["similarity"] < self.min_similarity:
                continue
            result["source"] = "semantic"
            docs.append(self._to_document(result))

        logger.info(
            "[ThynkRuleRetriever] %d/%d rules above %.2f for region '%s'.",
            len(docs), n_results, self.min_similarity, self.region,
        )
        return docs
