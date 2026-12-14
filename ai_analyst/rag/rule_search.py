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
                    fusion.

Payer scope: each rule carries the receiver / payer IDs its DRL condition
limits it to or excludes (build_enriched_rag_rules.py, drl_scope.py). Rules
whose scope leaves out the claim's receiver / payer are dropped; rules
limited to the claim's payer get a small multiplicative boost; rules whose
scope is decided at run time are kept. Thynk-fired rules are never dropped.

Preconditions: each rule also carries the codes / provider its DRL requires
on the claim to fire at all (drl_preconditions.py). A rule needing an
activity, diagnosis or provider the claim does not have cannot be violated,
so it is dropped the same way (preconditions_status).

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


# How directly a claim code hits a rule's code lists. An exact listing is the
# rule naming that code; a prefix (ICD category, "series") is the rule naming
# its family; a "to" range is often a broad billing-type list.
MATCH_EXACT, MATCH_PREFIX, MATCH_RANGE = 3, 2, 1


def rule_code_matches(codes: List[str], region: str) -> Dict[str, Dict[str, Any]]:
    """rule_id -> {"codes": claim codes that matched, "kind": best match kind}."""
    region = region.lower()
    if region not in _code_index:
        _code_index[region] = _build_code_index(region)
    index = _code_index[region]

    matches: Dict[str, Dict[str, Any]] = {}

    def add(rid: str, code: str, kind: int) -> None:
        entry = matches.setdefault(rid, {"codes": set(), "kind": 0})
        entry["codes"].add(code)
        entry["kind"] = max(entry["kind"], kind)

    for code in codes:
        norm = _norm(code)
        if len(norm) < 3:
            continue
        for rid in index["exact"].get(norm, ()):
            add(rid, code, MATCH_EXACT)
        for prefix, rid in index["prefixes"]:
            if norm.startswith(prefix):
                add(rid, code, MATCH_PREFIX)
        for lo, hi, rid in index["ranges"]:
            if len(norm) >= len(lo) and lo <= norm[:len(lo)] <= hi:
                add(rid, code, MATCH_RANGE)
    return matches


def rules_for_codes(codes: List[str], region: str) -> Dict[str, set]:
    """rule_id -> set of claim codes that matched that rule's code lists."""
    return {rid: m["codes"] for rid, m in rule_code_matches(codes, region).items()}


# ------------------------------------------------------------------ #
# Retrieval
# ------------------------------------------------------------------ #

def payer_scope_status(meta: Dict[str, Any], cq: ClaimQuery) -> str:
    """Does the rule's DRL payer / receiver scope cover this claim?

    "in"       the rule is limited to payers / receivers and the claim's is one
    "any"      the rule applies to every payer (or the claim is not excluded)
    "out"      the rule is limited to other payers, or excludes the claim's
    "unknown"  the scope is decided at run time, or the claim has no payer IDs
    IDs written "@Name" in the DRL are matched against the payer name.
    """
    scope = meta.get("payer_scope") or "unknown"
    if scope == "all":
        return "any"
    if scope != "limited":
        return "unknown"
    receiver, payer = _norm(cq.receiver_id), _norm(cq.payer_id)
    name = cq.payer_name.lower()
    if not (receiver or payer or name):
        return "unknown"

    def hit(values: List[str], claim_id: str) -> bool:
        for v in values:
            if v.startswith("@"):
                if name and v[1:].strip().lower() in name:
                    return True
            elif claim_id and _norm(v) == claim_id:
                return True
        return False

    rec_in, rec_out = _split(meta.get("receiver_in")), _split(meta.get("receiver_not_in"))
    pay_in, pay_out = _split(meta.get("payer_in")), _split(meta.get("payer_not_in"))
    included = hit(rec_in, receiver) or hit(pay_in, payer)
    # Rules with several OR'd branches can list an ID both ways; an
    # inclusion wins over an exclusion.
    if not included and (hit(rec_out, receiver) or hit(pay_out, payer)):
        return "out"
    if rec_in or pay_in:
        return "in" if included else "out"
    return "any"


_PRE_LABELS = {
    "activity_any_of": "activity code",
    "diagnosis_any_of": "diagnosis code",
    "provider_any_of": "provider",
}


def preconditions_status(meta: Dict[str, Any], cq: ClaimQuery) -> tuple:
    """Can the claim meet the facts the rule's DRL requires to fire?

    ("met", "")        every requirement the DRL states is on the claim
    ("unmet", reason)  a required code / provider is missing, so the rule
                       cannot fire on this claim
    ("unknown", "")    the rule states no checkable requirement, or the
                       claim lacks the field to compare
    Requirements come from build time (drl_preconditions.py): each group is
    "the claim has one of these", and every group must hold.
    """
    try:
        pre = json.loads(meta.get("preconditions_json") or "{}")
    except ValueError:
        return "unknown", ""
    have = {
        "activity_any_of": {_norm(c) for c in cq.activity_codes},
        "diagnosis_any_of": {_norm(c) for c in cq.diagnosis_codes},
        "provider_any_of": {_norm(cq.provider_id)} - {""},
    }

    def hit(value: str, codes: set) -> bool:
        if value.endswith("*"):
            prefix = _norm(value[:-1])
            return bool(prefix) and any(c.startswith(prefix) for c in codes)
        return _norm(value) in codes

    checked = False
    for key, label in _PRE_LABELS.items():
        codes = have[key]
        for group in pre.get(key) or []:
            if not codes:
                continue                    # claim lacks the field: cannot judge
            checked = True
            if not any(hit(v, codes) for v in group):
                shown = ", ".join(group[:5]) + (f" (+{len(group) - 5} more)" if len(group) > 5 else "")
                need = "one of " + shown if len(group) > 1 else shown
                return "unmet", f"rule requires {label} {need}, which is not on this claim"
    return ("met", "") if checked else ("unknown", "")


def claim_can_trigger(meta: Dict[str, Any], cq: ClaimQuery) -> bool:
    """False when the rule's DRL scope or preconditions rule this claim out."""
    return payer_scope_status(meta, cq) != "out" and preconditions_status(meta, cq)[0] != "unmet"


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
        in_scope = [r for r in hits if claim_can_trigger(r["metadata"], cq)]
        if in_scope:
            top_hit[label] = in_scope[0]["rule_id"]
        for rank, r in enumerate(hits, 1):
            entry = fused.setdefault(r["rule_id"], dict(r, fused_score=0.0, via=[]))
            entry["fused_score"] += weight / (RRF_K + rank)
            entry["via"].append(label)
            if (r["similarity"] or 0) > (entry["similarity"] or 0):
                entry["similarity"] = r["similarity"]

    # The rule's own DRL decides which payers it covers: rules limited to
    # other payers (or excluding this one) are dropped; rules limited to this
    # claim's payer rank a little higher.
    boost = PAYER_DRIVER_BOOST if cq.payer_is_driver else PAYER_BOOST
    for rid in list(fused):
        status = payer_scope_status(fused[rid]["metadata"], cq)
        fused[rid]["payer_status"] = status
        if status == "out" or preconditions_status(fused[rid]["metadata"], cq)[0] == "unmet":
            del fused[rid]
        elif status == "in":
            fused[rid]["fused_score"] *= 1.0 + boost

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
            (r for r in candidates.values()
             if (r["similarity"] or 0) >= floor
             and claim_can_trigger(r["metadata"], cq)),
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
        if label != "full" and rid in fused and (fused[rid]["similarity"] or 0) >= min_similarity:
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
# Candidate rules for the agent pipeline
# ------------------------------------------------------------------ #

MAX_CANDIDATES = 20
MAX_THYNK_CANDIDATES = 8


def _family(rule_id: str, meta: Optional[Dict[str, Any]] = None) -> str:
    parent = (meta or {}).get("parent_rule_id")
    return str(parent) if parent else str(rule_id).split(".")[0]


def candidate_rules_for_claim(
    cq: ClaimQuery,
    embedder,
    region: str = "uae",
    max_rules: int = MAX_CANDIDATES,
    min_similarity: float = 0.40,
) -> List[Dict[str, Any]]:
    """Rules this claim could violate, for the Rule Matching Agent.

    Unlike search_rules_for_claim (which answers "what is this claim about"),
    this collects every rule whose scope the claim falls into and ranks it:

      1. thynk_fired  - every rule Thynk fired on the claim (up to
                        MAX_THYNK_CANDIDATES): violated by definition.
      2. shap_driver  - the best rule for each SHAP driver and each denied
                        activity: what the model says drives the denial.
      3. code_match   - every rule whose own code lists name a claim code,
                        scored by how directly it names it (exact > ICD
                        category or series > range), whether the code is on
                        a predicted-denied activity and its relevance to
                        the claim.

    Rules whose DRL payer / receiver scope excludes the claim, or whose DRL
    requires codes / a provider the claim lacks, are dropped
    (claim_can_trigger); Thynk-fired rules are always kept.

    Returns at most max_rules results, each tagged with "source",
    "matched_codes" and, for code matches, "match_kind".
    """
    selected: List[Dict[str, Any]] = []
    seen: set = set()

    def take(result: Dict[str, Any], source: str, matched=(), kind: Optional[str] = None) -> None:
        if result["rule_id"] in seen or len(selected) >= max_rules:
            return
        seen.add(result["rule_id"])
        result["source"] = source
        result["matched_codes"] = sorted(matched)
        result["payer_status"] = payer_scope_status(result.get("metadata") or {}, cq)
        result["precondition_status"] = preconditions_status(result.get("metadata") or {}, cq)[0]
        if kind:
            result["match_kind"] = kind
        selected.append(result)

    code_hits = rule_code_matches(cq.activity_codes + cq.diagnosis_codes, region)

    # 1. Thynk-fired rules.
    for result in get_rules_by_ids(cq.thynk_rule_ids[:MAX_THYNK_CANDIDATES], region=region):
        take(result, "thynk_fired", code_hits.get(result["rule_id"], {}).get("codes", ()))

    # 2. SHAP-driver and denied-activity searches: the best hit of each.
    sub_queries = cq.sub_queries or [("full", cq.text, 1.0)]
    vectors = embedder.embed_many([text for _, text, _ in sub_queries])
    searches = [
        (label, weight, vec)
        for (label, _, weight), vec in zip(sub_queries, vectors)
        if vec is not None
    ]
    if not searches:
        raise RuntimeError("Embedding failed for every claim sub-query.")
    full_vec = next((vec for label, _, vec in searches if label == "full"), searches[-1][2])

    for label, _, vec in sorted(searches, key=lambda s: s[1], reverse=True):
        if not (label.startswith("shap:") or label.startswith("denied:")):
            continue
        for hit in similarity_search(vec, region=region, top_k=8):
            if hit["rule_id"] in seen or (hit["similarity"] or 0) < min_similarity:
                continue
            if not claim_can_trigger(hit["metadata"], cq):
                continue
            take(hit, "shap_driver", code_hits.get(hit["rule_id"], {}).get("codes", ()))
            break

    # 3. Code-matched rules, scored.
    pending = [rid for rid in code_hits if rid not in seen]
    if pending and len(selected) < max_rules:
        scored = []
        for i in range(0, len(pending), 200):
            batch = pending[i:i + 200]
            for r in similarity_search(
                full_vec, region=region, top_k=len(batch),
                where={"rule_id": {"$in": batch}},
            ):
                m = code_hits[r["rule_id"]]
                denied_hit = bool(m["codes"] & set(cq.denied_codes))
                score = m["kind"] + (1.0 if denied_hit else 0.0) + 4.0 * (r["similarity"] or 0)
                scope = payer_scope_status(r["metadata"], cq)
                if scope == "out" or preconditions_status(r["metadata"], cq)[0] == "unmet":
                    continue
                if scope == "in":
                    score *= 1.0 + PAYER_BOOST
                scored.append((score, m, r))
        # Share the slots across the claim's codes (round-robin, strongest
        # first) and keep one rule per family, so four sibling rules on one
        # lab code cannot crowd out the rules on the diagnoses.
        kinds = {MATCH_EXACT: "exact", MATCH_PREFIX: "category", MATCH_RANGE: "range"}
        denied = set(cq.denied_codes)
        families = {_family(r["rule_id"], r.get("metadata")) for r in selected}
        buckets: Dict[str, List[tuple]] = {}
        for item in sorted(scored, key=lambda t: t[0], reverse=True):
            codes = item[1]["codes"]
            key = sorted(codes & denied)[0] if codes & denied else sorted(codes)[0]
            buckets.setdefault(key, []).append(item)
        queues = sorted(buckets.values(), key=lambda q: q[0][0], reverse=True)
        while queues and len(selected) < max_rules:
            for queue in list(queues):
                while queue:
                    _, m, r = queue.pop(0)
                    fam = _family(r["rule_id"], r.get("metadata"))
                    if fam in families or r["rule_id"] in seen:
                        continue
                    families.add(fam)
                    take(r, "code_match", m["codes"], kinds.get(m["kind"]))
                    break
                if not queue:
                    queues.remove(queue)

    logger.info(
        "[RuleSearch] %d candidate rules (thynk=%d shap=%d code=%d of %d code-matched).",
        len(selected),
        sum(r["source"] == "thynk_fired" for r in selected),
        sum(r["source"] == "shap_driver" for r in selected),
        sum(r["source"] == "code_match" for r in selected),
        len(code_hits),
    )
    return selected


# ------------------------------------------------------------------ #
# Formatting for LLM prompts
# ------------------------------------------------------------------ #

_SOURCE_LABELS = {
    "thynk_fired": "fired by Thynk on this claim",
    "code_match":  "matches claim codes",
    "semantic":    "retrieved from claim context",
    "shap_driver": "matches a model risk driver",
}


def _trim(text: Any, limit: int) -> str:
    text = re.sub(r"[ \t]+", " ", str(text or "")).strip()
    return text if len(text) <= limit else text[:limit].rstrip() + " ...[truncated]"


def _ids(values: Any, limit: int = 10) -> str:
    items = _split(values)
    return ", ".join(items[:limit]) + (f" (+{len(items) - limit} more)" if len(items) > limit else "")


def _scope_text(meta: Dict[str, Any], status: Optional[str]) -> str:
    """The rule's payer / receiver scope as read from its DRL code."""
    scope = meta.get("payer_scope")
    if not scope or scope == "unknown":
        return ""
    if scope == "all":
        text = "all payers and receivers"
    elif scope == "dynamic":
        text = "decided at run time from the payer / receiver"
    else:
        parts = []
        for key, label in (("receiver_in", "only receivers"), ("payer_in", "only payers"),
                           ("receiver_not_in", "not receivers"), ("payer_not_in", "not payers")):
            if meta.get(key):
                parts.append(f"{label} {_ids(meta[key])}")
        text = "; ".join(parts)
    note = {"in": " - covers this claim's payer", "any": " - covers this claim",
            "out": " - does NOT cover this claim's payer"}.get(status or "", "")
    return f"{text} [from rule code]{note}"


def _requires_text(meta: Dict[str, Any], status: Optional[str]) -> str:
    """What the rule's DRL needs on the claim to fire, e.g.
    "activity code 84466 AND activity code 83550 [from rule code]"."""
    try:
        pre = json.loads(meta.get("preconditions_json") or "{}")
    except ValueError:
        return ""
    parts = []
    for key, label in _PRE_LABELS.items():
        for group in pre.get(key) or []:
            parts.append(f"{label} {group[0]}" if len(group) == 1
                         else f"{label} one of {_ids(', '.join(group), 8)}")
    if not parts:
        return ""
    note = {"met": " - all present on this claim"}.get(status or "", "")
    return " AND ".join(parts) + f" [from rule code]{note}"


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
        kind = f" ({result['match_kind']})" if result.get("match_kind") else ""
        tags.append("codes " + ", ".join(result["matched_codes"]) + kind)

    lines = [f"Rule ID      : {header}" + (f"  [{'; '.join(tags)}]" if tags else "")]

    def add(label: str, value: Any) -> None:
        if value not in (None, "", []):
            lines.append(f"{label:<13}: {value}")

    add("Rule name", meta.get("rule_name"))
    add("Package", result.get("package_name"))
    add("Severity", result.get("severity"))
    add("Applies to", result.get("object_type"))
    add("Payer scope", _scope_text(meta, result.get("payer_status")))
    add("Requires", _requires_text(meta, result.get("precondition_status")))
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
        "'Logic' is the rule's technical conditions. 'Payer scope' is read",
        "from the rule's executable code and overrides any payer or receiver",
        "named in the Logic or Guideline text. Use the Full Detail,",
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
