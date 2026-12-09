"""
ai_analyst/rag/rule_search.py
-----------------------------
Claim-driven rule retrieval shared by rag/retriever.py (session summary,
chat) and agent/thynk_retriever.py (agent pipeline).

For one ClaimQuery (see claim_query.py) it fills top_k slots from:

  1. thynk_fired  - rules Thynk fired on this claim, by exact rule ID.
                    At most ClaimQuery.thynk_rule_ids (default 2): support,
                    not the driver.
  2. code_match   - rules whose own code lists contain the claim's activity
                    or diagnosis codes (exact, ICD category, "to" ranges and
                    "series"). At most MAX_CODE_SLOTS, ranked by semantic
                    similarity, denied activities first.
  3. semantic     - one search per ClaimQuery sub-query (each top SHAP
                    driver weighted by its SHAP value, each predicted-denied
                    activity, the chat question, the blended text). The best
                    hit of each focused search gets a slot, strongest SHAP
                    weight first; the rest fill by weighted reciprocal-rank
                    fusion. Rules scoped to the claim's
                    payer get a small multiplicative boost; no rule is
                    excluded for its payer, because the stored payer IDs
                    also come from negative conditions ("payer is not X").

Each result is the rule_store result dict plus "source" and "matched_codes".
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional

from .claim_query import ClaimQuery
from .rule_store import all_rule_metadata, get_rules_by_ids, similarity_search

logger = logging.getLogger(__name__)

MAX_CODE_SLOTS = 2
CODE_MATCH_MIN_SIMILARITY = 0.30
# Payer match multiplies the fused score by (1 + boost). Kept small: the
# embedding model's similarities sit in a narrow band (about 0.80-0.92), so
# an additive similarity bonus would let payer alone decide the ranking.
PAYER_BOOST = 0.05
PAYER_DRIVER_BOOST = 0.10
SEMANTIC_OVERFETCH = 4          # fetch top_k * this per sub-query
RRF_K = 20                      # weighted reciprocal-rank fusion constant

MEDICAL_PROMPT_CAP = 1200
LOGIC_PROMPT_CAP = 1500
RELATED_PROMPT_CAP = 300
MAX_RELATED_IN_PROMPT = 3


# ------------------------------------------------------------------ #
# Exact-code index (built lazily from stored metadata, per region)
# ------------------------------------------------------------------ #

_code_index: Dict[str, Dict[str, Any]] = {}


def invalidate_code_index(region: Optional[str] = None) -> None:
    """Drop the cached index (call after an ingest)."""
    if region is None:
        _code_index.clear()
    else:
        _code_index.pop(region.lower(), None)


def _norm(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(code).upper())


def _split(value: Any) -> List[str]:
    return [v.strip() for v in str(value or "").split(",") if v.strip()]


def _build_code_index(region: str) -> Dict[str, Any]:
    exact: Dict[str, set] = {}
    prefixes: List[tuple] = []     # (prefix, rule_id)
    ranges: List[tuple] = []       # (lo, hi, rule_id), equal length

    for rule_id, meta in all_rule_metadata(region).items():
        for code in _split(meta.get("activity_codes")):
            # Short values ("9", "10") are activity types, not codes.
            if len(_norm(code)) >= 4:
                exact.setdefault(_norm(code), set()).add(rule_id)
        for code in _split(meta.get("diagnosis_codes")):
            norm = _norm(code)
            if len(norm) == 3:
                prefixes.append((norm, rule_id))      # ICD category: E78 covers E78.5
            elif len(norm) > 3:
                exact.setdefault(norm, set()).add(rule_id)
        for spec in _split(meta.get("code_ranges")):
            series = re.match(r"^(\S+)\s+series$", spec, re.IGNORECASE)
            bounds = re.split(r"\s+to\s+", spec, flags=re.IGNORECASE)
            if series and len(_norm(series.group(1))) >= 3:
                prefixes.append((_norm(series.group(1)), rule_id))
            elif len(bounds) == 2:
                lo, hi = _norm(bounds[0]), _norm(bounds[1])
                if lo and len(lo) == len(hi) and lo <= hi:
                    ranges.append((lo, hi, rule_id))

    logger.info(
        "[RuleSearch] Code index for '%s': %d exact codes, %d prefixes, %d ranges.",
        region, len(exact), len(prefixes), len(ranges),
    )
    return {"exact": exact, "prefixes": prefixes, "ranges": ranges}


def rules_for_codes(codes: List[str], region: str) -> Dict[str, set]:
    """rule_id -> set of claim codes that matched that rule's code lists."""
    region = region.lower()
    if region not in _code_index:
        _code_index[region] = _build_code_index(region)
    index = _code_index[region]

    matches: Dict[str, set] = {}
    for code in codes:
        norm = _norm(code)
        if len(norm) < 3:
            continue
        hits = set(index["exact"].get(norm, ()))
        hits.update(rid for prefix, rid in index["prefixes"] if norm.startswith(prefix))
        hits.update(
            rid for lo, hi, rid in index["ranges"]
            if len(norm) >= len(lo) and lo <= norm[:len(lo)] <= hi
        )
        for rid in hits:
            matches.setdefault(rid, set()).add(code)
    return matches


# ------------------------------------------------------------------ #
# Retrieval
# ------------------------------------------------------------------ #

def _payer_matches(meta: Dict[str, Any], payer_values: List[str]) -> bool:
    if not payer_values:
        return False
    rule_ids = {_norm(p) for p in _split(meta.get("payer_ids"))}
    rule_names = {p.lower() for p in _split(meta.get("payer"))}
    for value in payer_values:
        if _norm(value) in rule_ids:
            return True
        if any(re.search(r"(?<![a-z])" + re.escape(n) + r"(?![a-z])", value.lower()) for n in rule_names):
            return True
    return False


def search_rules_for_claim(
    cq: ClaimQuery,
    embedder,
    region: str = "uae",
    top_k: int = 6,
    min_similarity: float = 0.40,
) -> List[Dict[str, Any]]:
    selected: List[Dict[str, Any]] = []
    seen: set = set()

    def take(result: Dict[str, Any], source: str, matched_codes=()) -> None:
        if result["rule_id"] in seen or len(selected) >= top_k:
            return
        seen.add(result["rule_id"])
        result["source"] = source
        result["matched_codes"] = sorted(matched_codes)
        selected.append(result)

    # 1. Thynk-fired rules by exact ID (support only, capped upstream).
    for result in get_rules_by_ids(cq.thynk_rule_ids, region=region):
        take(result, "thynk_fired")

    # 2. Focused semantic searches (SHAP drivers, denied activities, question,
    #    blended text), embedded in one call and fused by weighted rank.
    sub_queries = cq.sub_queries or [("full", cq.text, 1.0)]
    vectors = embedder.embed_many([text for _, text, _ in sub_queries])
    searches = [
        (label, weight, vec)
        for (label, _, weight), vec in zip(sub_queries, vectors)
        if vec is not None
    ]
    if not searches:
        raise RuntimeError("Embedding failed for every claim sub-query.")

    fused: Dict[str, Dict[str, Any]] = {}
    top_hit: Dict[str, str] = {}
    for label, weight, vec in searches:
        hits = similarity_search(vec, region=region, top_k=top_k * SEMANTIC_OVERFETCH)
        if hits:
            top_hit[label] = hits[0]["rule_id"]
        for rank, r in enumerate(hits, 1):
            entry = fused.setdefault(r["rule_id"], dict(r, fused_score=0.0, via=[]))
            entry["fused_score"] += weight / (RRF_K + rank)
            entry["via"].append(label)
            if (r["similarity"] or 0) > (entry["similarity"] or 0):
                entry["similarity"] = r["similarity"]

    # Payer-specific rules for the claim's payer rank a little higher.
    boost = PAYER_DRIVER_BOOST if cq.payer_is_driver else PAYER_BOOST
    for entry in fused.values():
        if _payer_matches(entry["metadata"], cq.payer_values):
            entry["fused_score"] *= 1.0 + boost

    # 3. Exact-code matches, ranked by fused score (else similarity to the
    #    first denied-activity search, else the blended one).
    code_hits = rules_for_codes(cq.activity_codes + cq.diagnosis_codes, region)
    if code_hits:
        candidates = {rid: fused[rid] for rid in code_hits if rid in fused}
        missing = [rid for rid in code_hits if rid not in candidates and rid not in seen]
        if missing:
            code_vec = next(
                (vec for label, _, vec in searches if label.startswith("denied:")),
                searches[-1][2],
            )
            for r in similarity_search(
                code_vec, region=region, top_k=min(len(missing), 50),
                where={"rule_id": {"$in": missing[:200]}},
            ):
                candidates[r["rule_id"]] = dict(r, fused_score=0.0, via=["code"])
        # A shared code alone is weak evidence: the same lab or CPT code sits in
        # many bundling and per-diem lists for other providers. Require the
        # rule to be about as relevant to this claim as the semantic results:
        # at least the similarity of the top_k-th best semantic hit.
        sims_sorted = sorted((r["similarity"] or 0 for r in fused.values()), reverse=True)
        floor = max(
            CODE_MATCH_MIN_SIMILARITY,
            sims_sorted[min(top_k, len(sims_sorted)) - 1] if sims_sorted else 0.0,
        )
        denied = set(cq.denied_codes)
        ranked = sorted(
            (r for r in candidates.values() if (r["similarity"] or 0) >= floor),
            key=lambda r: (bool(code_hits[r["rule_id"]] & denied), r["fused_score"], r["similarity"]),
            reverse=True,
        )
        for r in ranked[:MAX_CODE_SLOTS]:
            take(r, "code_match", code_hits[r["rule_id"]])

    # 4. Each focused search's best hit gets a slot, strongest signal first.
    #    Fusion alone favours rules that appear in many searches, which can
    #    bury the single rule the top SHAP driver points at.
    for label, weight, _ in sorted(searches, key=lambda s: s[1], reverse=True):
        rid = top_hit.get(label)
        if label != "full" and rid and (fused[rid]["similarity"] or 0) >= min_similarity:
            take(fused[rid], "semantic", code_hits.get(rid, ()))

    # 5. Fill the remaining slots in fused order.
    for r in sorted(fused.values(), key=lambda r: r["fused_score"], reverse=True):
        if (r["similarity"] or 0) >= min_similarity:
            take(r, "semantic", code_hits.get(r["rule_id"], ()))

    logger.info(
        "[RuleSearch] %d rules for claim query (thynk=%d code=%d semantic=%d).",
        len(selected),
        sum(r["source"] == "thynk_fired" for r in selected),
        sum(r["source"] == "code_match" for r in selected),
        sum(r["source"] == "semantic" for r in selected),
    )
    return selected


# ------------------------------------------------------------------ #
# Formatting for LLM prompts
# ------------------------------------------------------------------ #

_SOURCE_LABELS = {
    "thynk_fired": "fired by Thynk on this claim",
    "code_match":  "matches claim codes",
    "semantic":    "retrieved from claim context",
}


def _trim(text: Any, limit: int) -> str:
    text = re.sub(r"[ \t]+", " ", str(text or "")).strip()
    return text if len(text) <= limit else text[:limit].rstrip() + " ...[truncated]"


def format_rule(result: Dict[str, Any]) -> str:
    """One rule as a prompt block. Lines without content are left out, so
    rules from stores without documentation (KSA) still format cleanly."""
    meta = result.get("metadata") or {}
    source = result.get("source")
    header = result["rule_id"]
    tags = []
    if source:
        tags.append(_SOURCE_LABELS.get(source, source))
    if result.get("similarity") is not None:
        tags.append(f"similarity {result['similarity']:.2f}")
    if result.get("matched_codes"):
        tags.append("codes " + ", ".join(result["matched_codes"]))

    lines = [f"Rule ID      : {header}" + (f"  [{'; '.join(tags)}]" if tags else "")]

    def add(label: str, value: Any) -> None:
        if value not in (None, "", []):
            lines.append(f"{label:<13}: {value}")

    add("Rule name", meta.get("rule_name"))
    add("Package", result.get("package_name"))
    add("Severity", result.get("severity"))
    add("Applies to", result.get("object_type"))
    add("Issue", result.get("short_message"))
    add("Full Detail", result.get("long_message"))
    add("What it checks", meta.get("condition_summary"))

    if meta.get("medical_text"):
        label = "curated" if meta.get("medical_source") == "medical_documentation" else "fallback: ticket description"
        add("Guideline", f"[{label}, {meta.get('defining_ticket')}] {_trim(meta['medical_text'], MEDICAL_PROMPT_CAP)}")
    if meta.get("subrule_logic"):
        add(f"Logic [{meta.get('subrule_match')}]", _trim(meta["subrule_logic"], LOGIC_PROMPT_CAP))

    try:
        related = json.loads(meta.get("related_tickets_json") or "[]")
    except ValueError:
        related = []
    for item in related[:MAX_RELATED_IN_PROMPT]:
        add(
            "Related",
            f"{item.get('ticket_key')} ({item.get('relation')}, {item.get('lifecycle_signal')}): "
            f"{item.get('summary')}. {_trim(item.get('medical_text'), RELATED_PROMPT_CAP)}",
        )
    if meta.get("needs_review"):
        add("Review", "documentation flagged for SME review; weigh it with care")
    return "\n".join(lines)


def format_rules_block(results: List[Dict[str, Any]]) -> str:
    lines = [
        "============================================================",
        "RETRIEVED RULEBOOK CONTEXT",
        "============================================================",
        "Rules below were retrieved for this claim. Each is tagged with why:",
        "'retrieved from claim context' and 'matches claim codes' come from the",
        "claim, its predicted denials and the model's SHAP risk drivers;",
        "'fired by Thynk' rules actually fired on this claim and are supporting",
        "evidence. 'Guideline' is the medical documentation behind the rule",
        "('curated' is reviewed documentation; 'fallback' is the ticket request).",
        "'Logic' is the rule's technical conditions. Use the Full Detail,",
        "Guideline and Logic to explain the denial risk and the fix.",
        "Only cite rule IDs that appear below.",
        "",
    ]
    for i, result in enumerate(results, 1):
        lines.append(f"--- Rule {i} ---")
        lines.append(format_rule(result))
        lines.append("")
    lines.append("============================================================")
    return "\n".join(lines)
