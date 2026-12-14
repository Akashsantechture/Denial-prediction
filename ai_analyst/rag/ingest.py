"""
ai_analyst/rag/ingest.py
------------------------
One-time (or on-demand) ingestion script.

UAE
  Reads <project root>/thynk_rules_rag_enriched.json (built by
  Thynk/jira_rule_extractor/build_enriched_rag_rules.py) into the
  "uae_rag" collection. One vector per sub-rule, embedded from the
  file's embed_text (rule retrieval text + guideline sentence +
  regulator/payer). Filter fields and Jira documentation (medical text,
  sub-rule logic, related tickets) are stored as metadata, so search
  hits carry them. Override the file with UAE_ENRICHED_RULES_PATH.

KSA
Reads from TWO sources and combines them into the ChromaDB store:

  1. Thynk/thynk-claimlookup.json  — rules extracted from real claim
     responses (deduplicated by ruleId across all claims)

  2. Thynk/thynk-rag-rules.json    — standalone RAG knowledge base,
     rules added directly without needing a claim entry. This is the
     file to edit when you want to add new CHI rules to the LLM's
     knowledge base.

Both sources use the same ruleId deduplication — a rule in the RAG
file takes precedence over the same ruleId in the claim lookup.

Run via:
    python -m ai_analyst.rag.ingest
    # or via the API endpoint POST /analyst/ingest-rules

Safe to re-run — ChromaDB upsert is idempotent on rule_id.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

# Project root — two levels up from this file
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


# ------------------------------------------------------------------ #
# Rules excluded from ingestion
# Add rule_ids here to permanently suppress them from the RAG store.
# These are removed from ChromaDB on delete and blocked from re-ingest.
# ------------------------------------------------------------------ #

_EXCLUDED_RULE_IDS = {
    "K215.01_Lab_Panel_Bundling_Check",   # removed — not applicable
}

def _extract_rules(data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Extract unique rules from claim-lookup entries.
    Deduplicated by ruleId.
    """
    seen: Dict[str, Dict[str, Any]] = {}

    for claim_entry in data:
        for item in claim_entry.get("thynk_response", []):
            rule_id = item.get("ruleId", "").strip()
            if not rule_id or rule_id in seen:
                continue

            seen[rule_id] = {
                "rule_id":       rule_id,
                "package_name":  item.get("packageName", "unknown"),
                "severity":      item.get("severity", "INFO").upper(),
                "object_type":   item.get("objectType", "claim"),
                "short_message": item.get("shortMessage", ""),
                "long_message":  item.get("longMessage", ""),
                "code":          item.get("code") or "",
                "activity_type": item.get("activityType") or "",
            }

    return list(seen.values())


def _load_rag_rules(data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Load rules directly from region RAG rules file (e.g. thynk-rag-rules.json or ksa-rag-rules.json).

    These are flat rule objects (not wrapped in claim entries).
    Supports both standard schema (ruleId, shortMessage, longMessage)
    and simplified schema (rule_id, summary, rule_name).
    """
    rules = []
    for item in data:
        rule_id = (item.get("ruleId") or item.get("rule_id") or "").strip()
        if not rule_id:
            continue
        
        # Support shortMessage or summary or rule_name
        short_message = item.get("shortMessage") or item.get("summary") or item.get("rule_name") or ""
        long_message = item.get("longMessage") or item.get("summary") or ""
        package_name = item.get("packageName") or item.get("package") or item.get("category") or "unknown"
        object_type = item.get("objectType") or str(item.get("message_level", "claim")).lower()

        rules.append({
            "rule_id":       rule_id,
            "package_name":  package_name,
            "severity":      item.get("severity", "INFO").upper(),
            "object_type":   object_type,
            "short_message": short_message,
            "long_message":  long_message,
            "code":          item.get("code") or "",
            "activity_type": item.get("activityType") or "",
        })
    return rules


# ------------------------------------------------------------------ #
# Chunk builder — what gets embedded & searched
# ------------------------------------------------------------------ #

def _build_chunk(rule: Dict[str, Any]) -> str:
    """
    Build a rich text chunk for embedding.

    Combines structured metadata with natural language so the
    semantic search matches both technical queries ("R51 80061")
    and analyst language ("medical necessity mismatch lipid panel").
    """
    parts = [
        f"Rule ID: {rule['rule_id']}",
        f"Package: {rule['package_name']}",
        f"Severity: {rule['severity']}",
        f"Applies to: {rule['object_type']}",
    ]

    if rule["code"]:
        parts.append(f"Code: {rule['code']}")

    if rule["activity_type"]:
        parts.append(f"Activity type: {rule['activity_type']}")

    parts += [
        f"Issue: {rule['short_message']}",
        f"Detail: {rule['long_message']}",
    ]

    return "\n".join(parts)


# ------------------------------------------------------------------ #
# Main ingest function
# ------------------------------------------------------------------ #

# ------------------------------------------------------------------ #
# UAE: enriched rules file -> "uae_rag" collection
# ------------------------------------------------------------------ #

# Built by Thynk/jira_rule_extractor/build_enriched_rag_rules.py
_UAE_ENRICHED_PATH = Path(
    os.getenv("UAE_ENRICHED_RULES_PATH", str(_PROJECT_ROOT / "thynk_rules_rag_enriched.json"))
)


def _scalar(value: Any) -> Any:
    """ChromaDB metadata accepts str, int, float and bool only (no None, no lists)."""
    if value is None:
        return ""
    if isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value if v not in (None, ""))
    return json.dumps(value, ensure_ascii=False)


def _enriched_metadata(rule: Dict[str, Any]) -> Dict[str, Any]:
    """Flatten one enriched rule into ChromaDB metadata.

    Holds the filter fields, the messages the retrievers print, and the Jira
    documentation, so a search hit carries everything the agents need.
    """
    filters = rule.get("filters") or {}
    doc = rule.get("documentation") or {}
    medical = doc.get("medical") or {}
    logic = doc.get("subrule_logic") or {}
    codes = rule.get("codes") or {}
    scope = rule.get("payer_scope") or {}
    checks = rule.get("drl_checks")

    meta = {
        "rule_id":            rule["rule_id"],
        "rule_name":          rule.get("rule_name"),
        "title":              rule.get("rule_name"),
        "parent_rule_id":     rule.get("parent_rule_id"),
        "package_name":       rule.get("package_name"),
        "severity":           (rule.get("severity") or "").upper(),
        "object_type":        (rule.get("rule_level") or "").lower(),
        "denial_category":    rule.get("denial_category"),
        "short_message":      rule.get("short_message"),
        "long_message":       rule.get("long_message"),
        "rule_description":   rule.get("rule_description"),
        "condition_summary":  rule.get("condition_summary"),
        "code_groups":        rule.get("code_groups"),
        "activity_codes":     codes.get("activity_codes"),
        "diagnosis_codes":    codes.get("diagnosis_codes"),
        "code_ranges":        codes.get("code_ranges"),
        "payer_ids":          codes.get("payer_ids"),
        # filters
        "regulator":          filters.get("regulator"),
        "payer":              filters.get("payer"),
        "doc_status":         filters.get("doc_status"),
        "subrule_match":      filters.get("subrule_match"),
        "lifecycle_signal":   filters.get("lifecycle_signal"),
        "ticket_resolution":  filters.get("ticket_resolution"),
        "needs_review":       bool(filters.get("needs_review")),
        "has_related_tickets": bool(filters.get("has_related_tickets")),
        # payer / receiver scope from the rule's DRL condition (authoritative)
        "payer_scope":        scope.get("scope", "unknown"),
        "receiver_in":        scope.get("receiver_in"),
        "receiver_not_in":    scope.get("receiver_not_in"),
        "payer_in":           scope.get("payer_in"),
        "payer_not_in":       scope.get("payer_not_in"),
        # what the claim must contain for the DRL to fire, and where Thynk
        # runs it (rule_search.preconditions_status, orchestrator engine check)
        "has_drl":            checks is not None,
        "preconditions_json": json.dumps((checks or {}).get("preconditions") or {}),
        "engine_contexts":    (checks or {}).get("contexts"),
        "engine_history":     bool((checks or {}).get("uses_history")),
        # documentation
        "defining_ticket":    doc.get("defining_ticket"),
        "ticket_summary":     doc.get("ticket_summary"),
        "ticket_resolved":    doc.get("ticket_resolved"),
        "medical_text":       medical.get("text"),
        "medical_source":     medical.get("source"),
        "medical_category":   medical.get("primary_category"),
        "subrule_logic":      logic.get("text"),
        "related_tickets_json": json.dumps(doc.get("related_tickets") or [], ensure_ascii=False),
    }
    return {k: _scalar(v) for k, v in meta.items()}


def _run_enriched_ingest(region: str, path: Path) -> Dict[str, Any]:
    """Embed each enriched rule's embed_text and store it with its metadata."""
    from .embedder import Embedder
    from .rule_store import (
        _COLLECTION_NAMES, count_rules, delete_rules_not_in, upsert_rule_records,
    )

    if not path.exists():
        return {"status": "error", "detail": f"Enriched rules file not found: {path}", "ingested": 0}

    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)

    embed_field = data.get("embed_field", "embed_text")
    rules = [
        r for r in data.get("rules", [])
        if r.get("rule_id") and r["rule_id"] not in _EXCLUDED_RULE_IDS
    ]
    texts = [
        (r.get(embed_field) or r.get("retrieval_text") or r.get("short_message") or r["rule_id"]).strip()
        for r in rules
    ]
    logger.info("[Ingest] %d enriched rules from %s; embedding '%s'.", len(rules), path.name, embed_field)

    vectors = Embedder().embed_many(texts)

    ids, embeddings, documents, metadatas, failed = [], [], [], [], []
    for rule, text, vector in zip(rules, texts, vectors):
        if vector is None:
            failed.append(rule["rule_id"])
            continue
        ids.append(rule["rule_id"])
        embeddings.append(vector)
        documents.append(text)
        metadatas.append(_enriched_metadata(rule))

    count = upsert_rule_records(ids, embeddings, documents, metadatas, region=region)

    from .kb_service import invalidate_kb_cache
    from .rule_search import invalidate_code_index
    invalidate_code_index(region)
    invalidate_kb_cache(region)

    # Rules no longer in the file are removed, unless some embeddings failed:
    # then the previous copies are kept rather than deleting live rules.
    removed = 0
    if not failed:
        removed = delete_rules_not_in(ids, region=region)

    total = count_rules(region=region)
    logger.info(
        "[Ingest] '%s': upserted %d, failed %d, removed %d stale, total %d.",
        _COLLECTION_NAMES[region], count, len(failed), removed, total,
    )
    return {
        "status":         "ok" if count else "error",
        "region":         region,
        "collection":     _COLLECTION_NAMES[region],
        "source_file":    str(path),
        "embed_field":    embed_field,
        "ingested":       count,
        "failed":         failed,
        "removed_stale":  removed,
        "total_in_store": total,
        "from_claim_lookup": 0,
        "from_rag_file":     count,
    }


def run_ingest(region: str = "uae") -> Dict[str, Any]:
    """
    Execute full ingest pipeline for a specific region.

    UAE reads the enriched rules file into the "uae_rag" collection.
    KSA keeps the claim-lookup + RAG-rules merge below.

    Args:
        region: 'uae' or 'ksa'

    Returns a summary dict with counts and status.
    """
    region = region.lower()
    if region not in ("uae", "ksa"):
        raise ValueError(f"Invalid region: {region}. Must be 'uae' or 'ksa'.")

    if region == "uae":
        return _run_enriched_ingest(region, _UAE_ENRICHED_PATH)

    # Late import so this module can be loaded without DB connection
    from .embedder import Embedder
    from .rule_store import upsert_rules_batch, count_rules

    # Update paths based on region (supports both ksa-* and nphies-* naming)
    if region == "uae":
        _LOOKUP_PATH = _PROJECT_ROOT / "Thynk" / "uae" / "thynk-claimlookup.json"
        _RAG_RULES_PATH = _PROJECT_ROOT / "Thynk" / "uae" / "thynk-rag-rules.json"
    else:
        # KSA: support ksa-* with fallback to nphies-*
        _LOOKUP_PATH = _PROJECT_ROOT / "Thynk" / "ksa" / "ksa-claimlookup.json"
        if not _LOOKUP_PATH.exists():
            _LOOKUP_PATH = _PROJECT_ROOT / "Thynk" / "ksa" / "nphies-claimlookup.json"
        
        _RAG_RULES_PATH = _PROJECT_ROOT / "Thynk" / "ksa" / "ksa-rag-rules.json"
        if not _RAG_RULES_PATH.exists():
            _RAG_RULES_PATH = _PROJECT_ROOT / "Thynk" / "ksa" / "nphies-rag-rules.json"

    # ── Load claim lookup JSON ─────────────────────────────────
    claim_rules: List[Dict[str, Any]] = []
    if _LOOKUP_PATH.exists():
        with open(_LOOKUP_PATH, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, list):
            claim_rules = _extract_rules(raw)
            logger.info(
                "[Ingest] Extracted %d unique rules from claim lookup.", len(claim_rules)
            )
        else:
            logger.warning("[Ingest] Unexpected format in claim lookup — skipping.")
    else:
        logger.warning("[Ingest] Claim lookup file not found: %s", _LOOKUP_PATH)

    # ── Load RAG-specific rules JSON ───────────────────────────
    rag_rules: List[Dict[str, Any]] = []
    if _RAG_RULES_PATH.exists():
        with open(_RAG_RULES_PATH, "r", encoding="utf-8") as fh:
            raw_rag = json.load(fh)
        if isinstance(raw_rag, list):
            rag_rules = _load_rag_rules(raw_rag)
            logger.info(
                "[Ingest] Loaded %d rules from RAG rules file.", len(rag_rules)
            )
        else:
            logger.warning("[Ingest] Unexpected format in RAG rules file — skipping.")
    else:
        logger.info("[Ingest] No RAG rules file found at %s — skipping.", _RAG_RULES_PATH)

    # ── Merge — RAG file takes precedence on ruleId conflicts ──
    merged: Dict[str, Dict[str, Any]] = {}
    for rule in claim_rules:
        merged[rule["rule_id"]] = rule
    for rule in rag_rules:                    # overwrites on conflict
        merged[rule["rule_id"]] = rule

    # ── Apply exclusion list ───────────────────────────────────
    for excluded_id in _EXCLUDED_RULE_IDS:
        merged.pop(excluded_id, None)

    rules = list(merged.values())
    logger.info(
        "[Ingest] Total unique rules after merge: %d "
        "(claim lookup: %d, RAG file: %d)",
        len(rules), len(claim_rules), len(rag_rules),
    )

    if not rules:
        return {"status": "ok", "detail": "No rules found in either source.", "ingested": 0}

    # ── Embed ──────────────────────────────────────────────────
    embedder = Embedder()
    chunks   = [_build_chunk(r) for r in rules]

    logger.info("[Ingest] Embedding %d rule chunks…", len(chunks))
    vectors = embedder.embed_batch(chunks)

    # ── Prepare rows ───────────────────────────────────────────
    rows = []
    for rule, chunk, vector in zip(rules, chunks, vectors):
        rows.append({
            "rule_id":       rule["rule_id"],
            "package_name":  rule["package_name"],
            "severity":      rule["severity"],
            "object_type":   rule["object_type"],
            "title":         rule["short_message"][:120],   # short title
            "short_message": rule["short_message"],
            "long_message":  rule["long_message"],
            "chunk_text":    chunk,
            "embedding":     vector,
        })

    # ── Upsert ─────────────────────────────────────────────────
    count = upsert_rules_batch(rows, region=region)
    total = count_rules(region=region)

    logger.info(
        "[Ingest] Done for region '%s'. Upserted %d rules. Total in store: %d.",
        region.upper(), count, total
    )

    return {
        "status":          "ok",
        "region":          region,
        "ingested":        count,
        "total_in_store":  total,
        "from_claim_lookup": len(claim_rules),
        "from_rag_file":     len(rag_rules),
    }


# ------------------------------------------------------------------ #
# CLI entry point
# ------------------------------------------------------------------ #

if __name__ == "__main__":
    import argparse
    import os
    from pathlib import Path

    # Ensure .env is loaded when run directly
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    )

    # Parse command line arguments
    parser = argparse.ArgumentParser(description="Ingest rules into ChromaDB for a region")
    parser.add_argument(
        "--region",
        type=str,
        default="uae",
        choices=["uae", "ksa"],
        help="Region to ingest rules for (default: uae)"
    )
    args = parser.parse_args()

    result = run_ingest(region=args.region)
    print("\n" + "=" * 60)
    print(f"INGEST RESULT FOR {args.region.upper()}")
    print("=" * 60)
    print(json.dumps(result, indent=2))

    sys.exit(0 if result["status"] == "ok" else 1)
