"""
ai_analyst/rag/kb_service.py
----------------------------
Backend for the Knowledge Base tab: browse, rule detail, filter options and
hybrid search over the region's rule store (UAE "uae_rag").

All rule metadata for a region is cached in memory (about 15 MB for UAE).
The cache reloads when the collection's rule count changes, or when
invalidate_kb_cache() is called after an ingest.

Search combines four match types, fused by weighted reciprocal rank:
  rule_id  - exact sub-rule ID (J539.02) or family (J1155 -> J1155.xx)
  code     - activity / diagnosis codes in the rule's code lists
  keyword  - words in the rule name, messages, description, conditions,
             ticket summary, guideline and code groups; the last word also
             matches as a prefix ("dama" -> Daman) while typing
  semantic - embedding similarity (meaning)
Each result says which of these matched, instead of a similarity percent.
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from .rule_search import rules_for_codes
from .rule_store import all_rule_metadata, count_rules, similarity_search

logger = logging.getLogger(__name__)

# Keyword fields and their weights.
_KEYWORD_FIELDS = {
    "rule_name": 3.0,
    "short_message": 2.0,
    "ticket_summary": 2.0,
    "long_message": 1.0,
    "rule_description": 1.0,
    "condition_summary": 1.0,
    "medical_text": 1.0,
    "code_groups": 1.5,
    "payer": 1.5,
    "regulator": 1.5,
    "package_name": 1.0,
    "denial_category": 1.0,
}

# Weights of each match type in the fused ranking.
_MATCH_WEIGHTS = {"rule_id": 4.0, "code": 2.5, "keyword": 1.2, "semantic": 1.0}
_RRF_K = 20
_MAX_SEARCH_RESULTS = 200
_SEMANTIC_FETCH = 60

_STOPWORDS = {
    "the", "and", "for", "with", "rule", "rules", "of", "to", "in", "on", "is",
    "be", "a", "an", "by", "or", "as", "at", "not", "should", "code", "codes",
}

_SUMMARY_FIELDS = (
    "rule_name", "parent_rule_id", "package_name", "severity", "object_type",
    "denial_category", "short_message", "long_message", "payer", "regulator",
    "doc_status", "needs_review", "defining_ticket", "has_related_tickets",
)

_RULE_ID_RE = re.compile(r"\bJ(\d+)(?:\.(\d+))?\b", re.IGNORECASE)
_CODE_TOKEN_RE = re.compile(
    r"^(?:\d{4,5}|[A-Z]\d{4}|[A-Z]\d{2}(?:\.\d{1,4})?|\d{4}-\d{4}-\d{3})$",
    re.IGNORECASE,
)

_cache: Dict[str, Dict[str, Any]] = {}


# ------------------------------------------------------------------ #
# Cache
# ------------------------------------------------------------------ #

def invalidate_kb_cache(region: Optional[str] = None) -> None:
    if region is None:
        _cache.clear()
    else:
        _cache.pop(region.lower(), None)


def _tokens(text: Any) -> List[str]:
    words = re.findall(r"[a-z0-9]+", str(text or "").lower().replace("_", " "))
    return [w for w in words if len(w) >= 2 and w not in _STOPWORDS]


def _sort_key(rule_id: str) -> Tuple:
    m = re.match(r"J(\d+)(?:\.(\d+))?", rule_id)
    if not m:
        return (10 ** 9, 0, rule_id)
    return (int(m.group(1)), int(m.group(2) or 0), rule_id)


def _load(region: str) -> Dict[str, Any]:
    region = region.lower()
    current = count_rules(region=region)
    cached = _cache.get(region)
    if cached and cached["count"] == current:
        return cached

    metas = all_rule_metadata(region)
    ids = sorted(metas, key=_sort_key)

    # Keyword index: term -> {rule_id: weighted term frequency}
    postings: Dict[str, Dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for rid, meta in metas.items():
        for field, weight in _KEYWORD_FIELDS.items():
            for term in _tokens(meta.get(field)):
                postings[term][rid] += weight
    n_docs = max(1, len(metas))
    idf = {term: math.log(1 + n_docs / len(docs)) for term, docs in postings.items()}

    families: Dict[str, List[str]] = defaultdict(list)
    for rid in ids:
        families[metas[rid].get("parent_rule_id") or rid.split(".")[0]].append(rid)

    _cache[region] = {
        "count": current,
        "metas": metas,
        "ids": ids,
        "postings": {t: dict(d) for t, d in postings.items()},
        "vocab": sorted(postings),
        "idf": idf,
        "families": dict(families),
    }
    logger.info("[KB] Loaded %d rules for '%s' (%d keyword terms).", len(metas), region, len(postings))
    return _cache[region]


# ------------------------------------------------------------------ #
# Shaping
# ------------------------------------------------------------------ #

def _split(value: Any) -> List[str]:
    return [v.strip() for v in str(value or "").split(",") if v.strip()]


def _summary(rule_id: str, meta: Dict[str, Any]) -> Dict[str, Any]:
    out = {"rule_id": rule_id}
    for key in _SUMMARY_FIELDS:
        out[key] = meta.get(key, "")
    out["rule_name"] = out["rule_name"] or meta.get("title", "")
    return out


def _matches_filters(meta: Dict[str, Any], filters: Dict[str, str]) -> bool:
    sev = filters.get("severity")
    if sev and str(meta.get("severity", "")).upper() != sev.upper():
        return False
    pkg = filters.get("package")
    if pkg and meta.get("package_name") != pkg:
        return False
    doc = filters.get("doc_status")
    if doc and meta.get("doc_status") != doc:
        return False
    for key in ("payer", "regulator"):
        want = filters.get(key)
        if want and want.lower() not in [v.lower() for v in _split(meta.get(key))]:
            return False
    return True


def _clean_filters(**kwargs) -> Dict[str, str]:
    return {k: v.strip() for k, v in kwargs.items() if isinstance(v, str) and v.strip()}


# ------------------------------------------------------------------ #
# Browse, detail, facets
# ------------------------------------------------------------------ #

def browse(region: str, page: int = 1, limit: int = 20, **filters) -> Dict[str, Any]:
    data = _load(region)
    flt = _clean_filters(**filters)
    ids = [rid for rid in data["ids"] if _matches_filters(data["metas"][rid], flt)]
    limit = max(1, min(int(limit), 100))
    page = max(1, int(page))
    start = (page - 1) * limit
    return {
        "region": region,
        "total": len(ids),
        "total_indexed": len(data["ids"]),
        "page": page,
        "limit": limit,
        "rules": [_summary(rid, data["metas"][rid]) for rid in ids[start:start + limit]],
    }


def detail(region: str, rule_id: str) -> Optional[Dict[str, Any]]:
    data = _load(region)
    meta = data["metas"].get(rule_id)
    if meta is None:
        return None
    try:
        related = json.loads(meta.get("related_tickets_json") or "[]")
    except ValueError:
        related = []
    family_key = meta.get("parent_rule_id") or rule_id.split(".")[0]
    out = _summary(rule_id, meta)
    out.update({
        "rule_description":  meta.get("rule_description", ""),
        "condition_summary": meta.get("condition_summary", ""),
        "codes": {
            "activity_codes":  _split(meta.get("activity_codes")),
            "diagnosis_codes": _split(meta.get("diagnosis_codes")),
            "code_ranges":     _split(meta.get("code_ranges")),
            "payer_ids":       _split(meta.get("payer_ids")),
            "code_groups":     _split(meta.get("code_groups")),
        },
        "documentation": {
            "defining_ticket":   meta.get("defining_ticket", ""),
            "ticket_summary":    meta.get("ticket_summary", ""),
            "ticket_resolved":   meta.get("ticket_resolved", ""),
            "ticket_resolution": meta.get("ticket_resolution", ""),
            "medical_text":      meta.get("medical_text", ""),
            "medical_source":    meta.get("medical_source", ""),
            "medical_category":  meta.get("medical_category", ""),
            "subrule_logic":     meta.get("subrule_logic", ""),
            "subrule_match":     meta.get("subrule_match", ""),
            "lifecycle_signal":  meta.get("lifecycle_signal", ""),
            "related_tickets":   related,
        },
        "family": [rid for rid in data["families"].get(family_key, []) if rid != rule_id],
    })
    return out


def facets(region: str) -> Dict[str, Any]:
    data = _load(region)
    counts: Dict[str, Dict[str, int]] = {k: defaultdict(int) for k in
                                         ("severity", "package", "payer", "regulator", "doc_status")}
    for meta in data["metas"].values():
        if meta.get("severity"):
            counts["severity"][meta["severity"]] += 1
        if meta.get("package_name"):
            counts["package"][meta["package_name"]] += 1
        if meta.get("doc_status"):
            counts["doc_status"][meta["doc_status"]] += 1
        for key in ("payer", "regulator"):
            for value in _split(meta.get(key)):
                counts[key][value] += 1
    return {
        "region": region,
        "total_indexed": len(data["ids"]),
        **{k: dict(sorted(v.items(), key=lambda kv: (-kv[1], kv[0]))) for k, v in counts.items()},
    }


# ------------------------------------------------------------------ #
# Search
# ------------------------------------------------------------------ #

def _id_matches(query: str, data: Dict[str, Any]) -> List[str]:
    found: List[str] = []
    for m in _RULE_ID_RE.finditer(query):
        base, sub = m.group(1), m.group(2)
        if sub is not None:
            exact = f"J{base}.{sub}"
            if exact in data["metas"]:
                found.append(exact)
            else:   # tolerate J1155.2 for J1155.02
                found += [rid for rid in data["families"].get(f"J{base}", [])
                          if rid.split(".")[-1].lstrip("0") == sub.lstrip("0")]
        else:
            found += data["families"].get(f"J{base}", [])
    return list(dict.fromkeys(found))


def _keyword_matches(query: str, data: Dict[str, Any]) -> Dict[str, float]:
    terms = _tokens(_RULE_ID_RE.sub(" ", query))
    if not terms:
        return {}
    postings, idf, vocab = data["postings"], data["idf"], data["vocab"]
    scores: Dict[str, float] = defaultdict(float)
    hits_per_rule: Dict[str, int] = defaultdict(int)
    for i, term in enumerate(terms):
        matched = [term] if term in postings else []
        # The last word may still be being typed: also match it as a prefix.
        if i == len(terms) - 1 and len(term) >= 3:
            matched += [v for v in vocab if v.startswith(term) and v != term][:50]
        seen_rules = set()
        for v in matched:
            for rid, tf in postings[v].items():
                scores[rid] += idf[v] * (1 + math.log(tf))
                seen_rules.add(rid)
        for rid in seen_rules:
            hits_per_rule[rid] += 1
    # Rules matching more of the query's words rank first.
    return {rid: s * hits_per_rule[rid] / len(terms) for rid, s in scores.items()}


def search(
    region: str,
    query: str,
    embedder=None,
    page: int = 1,
    limit: int = 20,
    **filters,
) -> Dict[str, Any]:
    data = _load(region)
    flt = _clean_filters(**filters)
    query = (query or "").strip()
    metas = data["metas"]

    ranked_lists: Dict[str, List[str]] = {}
    reasons: Dict[str, List[str]] = defaultdict(list)
    similarity: Dict[str, float] = {}

    # 1. Rule IDs
    id_hits = _id_matches(query, data)
    if id_hits:
        ranked_lists["rule_id"] = id_hits
        for rid in id_hits:
            reasons[rid].append("rule ID")

    # 2. Codes
    code_tokens = [t for t in re.split(r"[\s,;]+", query) if _CODE_TOKEN_RE.match(t) and not _RULE_ID_RE.fullmatch(t)]
    if code_tokens:
        code_hits = rules_for_codes(code_tokens, region)
        ranked_lists["code"] = sorted(code_hits, key=lambda rid: (-len(code_hits[rid]), _sort_key(rid)))
        for rid, codes in code_hits.items():
            reasons[rid].append("code " + ", ".join(sorted(codes)))

    # 3. Keywords
    kw = _keyword_matches(query, data)
    if kw:
        ranked_lists["keyword"] = sorted(kw, key=lambda rid: -kw[rid])
        for rid in kw:
            reasons[rid].append("keyword")

    # 4. Meaning. Skipped for queries that are only IDs or codes, and for
    #    single short words, where embeddings return noise.
    words = [w for w in re.findall(r"[A-Za-z]{3,}", _RULE_ID_RE.sub(" ", query))]
    semantic_used = False
    if embedder is not None and (len(words) >= 2 or (len(words) == 1 and len(words[0]) >= 5)):
        try:
            vec = embedder.embed(query)
            hits = similarity_search(vec, region=region, top_k=_SEMANTIC_FETCH)
            ranked_lists["semantic"] = [h["rule_id"] for h in hits]
            for h in hits:
                similarity[h["rule_id"]] = h["similarity"]
                reasons[h["rule_id"]].append("related topic")
            semantic_used = True
        except Exception as exc:
            logger.warning("[KB] Semantic search failed, using ID/code/keyword only: %s", exc)

    fused: Dict[str, float] = defaultdict(float)
    for kind, ids in ranked_lists.items():
        for rank, rid in enumerate(ids, 1):
            fused[rid] += _MATCH_WEIGHTS[kind] / (_RRF_K + rank)

    ordered = [
        rid for rid in sorted(fused, key=lambda r: (-fused[r], _sort_key(r)))
        if rid in metas and _matches_filters(metas[rid], flt)
    ][:_MAX_SEARCH_RESULTS]

    limit = max(1, min(int(limit), 100))
    page = max(1, int(page))
    start = (page - 1) * limit
    results = []
    for rid in ordered[start:start + limit]:
        item = _summary(rid, metas[rid])
        item["match_reasons"] = list(dict.fromkeys(reasons[rid]))
        item["similarity"] = similarity.get(rid)
        results.append(item)

    return {
        "query": query,
        "region": region,
        "total_indexed": len(data["ids"]),
        "total_matches": len(ordered),
        "page": page,
        "limit": limit,
        "semantic_used": semantic_used,
        "results": results,
    }
