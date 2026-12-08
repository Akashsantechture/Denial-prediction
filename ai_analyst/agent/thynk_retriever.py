"""
ai_analyst/agent/thynk_retriever.py
-----------------------------------
LangChain retriever over the existing Thynk rule store (ChromaDB).

It reuses the project's Gemini Embedder and rule_store.similarity_search,
so it searches exactly the same indexed rules as rag/retriever.py, but
returns LangChain Documents (page_content + metadata) as the agents expect.

Unlike rag/retriever.py, errors are NOT swallowed: if embedding or search
fails, the exception propagates, so a retrieval failure is never mistaken
for "no applicable rules".

Usage:
    retriever = ThynkRuleRetriever(region="uae", top_k=6)
    docs = retriever.invoke("medical necessity lipid panel E78.5")
"""

from __future__ import annotations

import logging
from typing import Any, List

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import PrivateAttr

from ..rag.embedder import Embedder
from ..rag.rule_store import _get_collection

logger = logging.getLogger(__name__)


class ThynkRuleRetriever(BaseRetriever):
    """Embed a query with Gemini and return the most similar Thynk rules."""

    region: str = "uae"
    top_k: int = 6
    min_similarity: float = 0.40

    _embedder: Any = PrivateAttr(default=None)

    def model_post_init(self, __context: Any) -> None:
        self.region = self.region.lower()
        self._embedder = Embedder()

    @staticmethod
    def _to_document(rule_id: str, meta: dict, similarity: float) -> Document:
        text = "\n".join([
            f"Rule ID     : {rule_id}",
            f"Package     : {meta.get('package_name', '')}",
            f"Severity    : {meta.get('severity', '')}",
            f"Applies to  : {meta.get('object_type', '')}",
            f"Title       : {meta.get('title', '')}",
            f"Issue       : {meta.get('short_message', '')}",
            f"Full detail : {meta.get('long_message', '')}",
        ])
        return Document(
            page_content=text,
            metadata={
                "rule_id": rule_id,
                "package_name": meta.get("package_name", ""),
                "severity": meta.get("severity", ""),
                "object_type": meta.get("object_type", ""),
                "title": meta.get("title", ""),
                "similarity": similarity,
                "region": "",
            },
        )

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
            # Same conversion as rule_store.similarity_search:
            # cosine distance in [0, 2] -> similarity in [0, 1].
            similarity = round(1.0 - dist / 2.0, 4)
            if similarity < self.min_similarity:
                continue
            doc = self._to_document(rule_id, meta or {}, similarity)
            doc.metadata["region"] = self.region
            docs.append(doc)

        logger.info(
            "[ThynkRuleRetriever] %d/%d rules above %.2f for region '%s'.",
            len(docs), n_results, self.min_similarity, self.region,
        )
        return docs
