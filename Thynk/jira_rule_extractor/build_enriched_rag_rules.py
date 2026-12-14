"""
build_enriched_rag_rules.py

Enriches the Thynk RAG rules (converter output) with Jira documentation and
writes one file for RAG ingest at the project root:

    <project root>/thynk_rules_rag_enriched.json

Inputs
    Thynk/thynk_rule_converter/output/thynk_rules_rag.json        source rules
    Thynk/jira_rule_extractor/output/jira_closed_rules.json        raw Jira export
    Thynk/jira_rule_extractor/output/medical_documentation_classified.json

Matching (deterministic, no fuzzy matching)
    1. Defining ticket:   rule J248.xx  <->  Jira RULE-248
    2. Medical text:      Medical Documentation field (curated); if empty, the
                          ticket Description (fallback); else missing.
    3. Sub-rule logic:    the section of Technical Documentation (or, failing
                          that, comments) that names the exact sub-rule ID.
                          A family with one sub-rule takes the whole field.
    4. Related tickets:   other tickets whose text names this rule by ID
                          (J910, J910.04, J124_Emergency). ICD-10 look-alikes
                          such as J18.9 / J95.851 are rejected.
                          relation "amends":   the ticket has no rule of its own
                                               (often archived/merged into this one)
                          relation "mentions": the ticket defines another rule
    5. Regulator/payer:   whole-word match of the classifier's name lists over
                          ticket summary + medical text (descriptive only).
    6. Payer scope:       the receiver / payer IDs the rule's executable DRL
                          condition limits it to or excludes (drl_scope.py).
                          Authoritative: the Jira text can be out of date.

Per rule
    embed_text      retrieval_text + short guideline sentence + regulator/payer
    filters         flat scalar fields usable as vector-store metadata
    payer_scope     receiver_in / receiver_not_in / payer_in / payer_not_in
                    and scope ("all", "limited", "dynamic") from the DRL
    drl_checks      facts the claim must contain for the rule to fire
                    (activity / diagnosis codes, provider) and the Thynk
                    contexts it runs in (drl_preconditions.py); null when
                    the rule has no DRL
    documentation   full medical text, sub-rule logic, related tickets
"""

import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from classify_medical_documentation import PAYER_NAMES, REGULATOR_NAMES, classify_record
from drl_preconditions import engine_profile, extract_preconditions
from drl_scope import extract_scope, helper_id_lists

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parents[1]

RAG_FILE = PROJECT_ROOT / "Thynk" / "thynk_rule_converter" / "output" / "thynk_rules_rag.json"
JIRA_FILE = HERE / "output" / "jira_closed_rules.json"
CLASSIFIED_FILE = HERE / "output" / "medical_documentation_classified.json"
DRL_DIR = PROJECT_ROOT / "Thynk" / "thynk_rule_converter" / "output" / "extracted_rules"
OUTPUT_FILE = PROJECT_ROOT / "thynk_rules_rag_enriched.json"

MEDICAL_FIELD = "customfield_10033"
TECHNICAL_FIELD = "customfield_10035"

GUIDELINE_WORDS = 60          # words of guideline text added to embed_text
SUBRULE_LOGIC_CAP = 3000      # chars of sub-rule logic per rule
RELATED_TEXT_CAP = 1500       # chars of medical text per related ticket
MIN_SECTION_CHARS = 30        # shorter matched sections are ignored
MIN_FALLBACK_CHARS = 20

GUIDELINE_CUE = re.compile(
    r"as per|guideline|protocol|policy|circular|regulat|\bdha\b|\bdoh\b|\bhaad\b|"
    r"coverage|not covered|approval|ncci|\bicd|\bcpt|medically|clinical",
    re.IGNORECASE,
)
ICD_CONTEXT = re.compile(r"icd|diagnos|\bdx\b", re.IGNORECASE)
# Comments mix rule logic with deployment chatter; keep only logic-like sections.
LOGIC_CUE = re.compile(
    r"severity|receiverid|payerid|providerid|regulator|activity|encounter|"
    r"diagnosis|code\s*(?:in|==|=)|type\s*(?:==|=|is)|\bin\s*\(|==|!=|>=|<=",
    re.IGNORECASE,
)
MIN_SECTION_BODY_CHARS = 40   # section text beyond the sub-rule name itself


# ------------------------------------------------------------------ #
# Atlassian Document Format -> plain text (keeps paragraph breaks)
# ------------------------------------------------------------------ #

_BLOCK_NODES = {
    "paragraph", "heading", "blockquote", "codeBlock", "panel",
    "tableRow", "bulletList", "orderedList", "mediaSingle", "rule",
}


def adf_to_text(node):
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(adf_to_text(n) for n in node)
    if not isinstance(node, dict):
        return ""

    node_type = node.get("type")
    attrs = node.get("attrs") or {}
    if node_type == "text":
        return node.get("text", "")
    if node_type == "hardBreak":
        return "\n"
    if node_type in ("mention", "emoji"):
        return str(attrs.get("text") or attrs.get("shortName") or "")
    if node_type in ("inlineCard", "blockCard"):
        return str(attrs.get("url") or "")

    inner = adf_to_text(node.get("content"))
    if node_type == "listItem":
        return "- " + inner.strip() + "\n"
    if node_type in ("tableCell", "tableHeader"):
        return inner.strip() + " | "
    if node_type in _BLOCK_NODES:
        return inner.rstrip() + "\n"
    return inner


def clean(text):
    lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in str(text or "").splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def one_line(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def named_entities(text, names):
    """Whole-word name match. The classifier's substring match tags "NAS"
    inside "nasal" and "Enet" inside "genetic"; this does not."""
    return sorted(
        n for n in names
        if re.search(r"(?<![A-Za-z])" + re.escape(n) + r"(?![A-Za-z])", text, re.IGNORECASE)
    )


def first_words(text, n):
    words = one_line(text).split(" ")
    snippet = " ".join(words[:n])
    return snippet + ("..." if len(words) > n else "")


def cap(text, limit):
    return text if len(text) <= limit else text[:limit].rstrip() + " ...[truncated]"


# ------------------------------------------------------------------ #
# Rule-ID helpers
# ------------------------------------------------------------------ #

def rule_base(rule_id):
    return int(re.match(r"J(\d+)", rule_id).group(1))


def id_pattern(rule_id):
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(rule_id) + r"(?!\d)")


def find_rule_references(text, rule_ids, bases):
    """Rule IDs or bases this text names. Returns {"J910.04", 910, ...}."""
    found = set()

    # Name form: J124_Emergency, J1908.01_Provisional_...
    for m in re.finditer(r"(?<![A-Za-z0-9.])J(\d{2,4})(?:\.(\d{1,2}))?_[A-Za-z]", text):
        base, sub = int(m.group(1)), m.group(2)
        if sub and f"J{m.group(1)}.{sub}" in rule_ids:
            found.add(f"J{m.group(1)}.{sub}")
        elif base in bases:
            found.add(base)

    # Dotted form, 3-4 digit base only (ICD-10 J codes have 2-digit bases).
    for m in re.finditer(r"(?<![A-Za-z0-9.])J(\d{3,4})\.(\d{1,2})(?![\d_])", text):
        exact = f"J{m.group(1)}.{m.group(2)}"
        if exact in rule_ids:
            found.add(exact)

    # Bare form: J910. A dotless ICD code (J189) is rejected by context.
    for m in re.finditer(r"(?<![A-Za-z0-9.])J(\d{3,4})(?![\d._])", text):
        base = int(m.group(1))
        if base not in bases:
            continue
        window = text[max(0, m.start() - 40): m.end() + 40]
        if len(m.group(1)) == 3 and ICD_CONTEXT.search(window):
            continue
        found.add(base)

    return found


def section_body(section, rule_id):
    """Section text with the sub-rule's name/ID line content removed."""
    body = re.sub(re.escape(rule_id) + r"[A-Za-z0-9_ ]*", "", section)
    return re.sub(r"[\s|:\-]+", " ", body).strip()


def segment_by_subrule(text, family_ids, require_logic=False):
    """Split text into sections that each name exactly one sub-rule ID."""
    if not text:
        return {}

    mentions = []
    for rid in family_ids:
        for m in id_pattern(rid).finditer(text):
            line_start = text.rfind("\n", 0, m.start()) + 1
            mentions.append((line_start, rid))

    # A line naming several sub-rules is a listing, not a section header.
    ids_per_line = defaultdict(set)
    for line_start, rid in mentions:
        ids_per_line[line_start].add(rid)
    boundaries = sorted(
        {(ls, rid) for ls, rid in mentions if len(ids_per_line[ls]) == 1}
    )

    sections = defaultdict(list)
    for i, (start, rid) in enumerate(boundaries):
        end = len(text)
        for later_start, later_rid in boundaries[i + 1:]:
            if later_rid != rid:
                end = later_start
                break
        section = text[start:end].strip()
        body = section_body(section, rid)
        if len(section) < MIN_SECTION_CHARS or len(body) < MIN_SECTION_BODY_CHARS:
            continue
        if require_logic and not LOGIC_CUE.search(body):
            continue
        if section not in sections[rid]:
            sections[rid].append(section)

    # Sections of one sub-rule can overlap; keep those not contained in another.
    result = {}
    for rid, parts in sections.items():
        kept = [p for p in parts if not any(p != q and p in q for q in parts)]
        result[rid] = cap("\n...\n".join(kept), SUBRULE_LOGIC_CAP)
    return result


# ------------------------------------------------------------------ #
# Load
# ------------------------------------------------------------------ #

def load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def build_tickets(jira_records, classified):
    tickets = {}
    for record in jira_records:
        key = record["key"]
        f = record["fields"]
        medical = clean(adf_to_text(f.get(MEDICAL_FIELD)))
        description = clean(adf_to_text(f.get("description")))
        technical = clean(adf_to_text(f.get(TECHNICAL_FIELD)))
        comments = "\n\n".join(
            clean(adf_to_text(c.get("body"))) for c in (f.get("comment") or {}).get("comments", [])
        )

        if medical:
            source, text = "medical_documentation", medical
        elif len(description) >= MIN_FALLBACK_CHARS:
            source, text = "description_fallback", description
        else:
            source, text = "missing", ""

        if key in classified:
            cls = classified[key]
        elif text:
            cls = classify_record({"key": key, "summary": f.get("summary"), "medical_documentation": text})
        else:
            cls = {}

        resolution = (f.get("resolution") or {}).get("name") or "Unresolved"
        tag_text = one_line(f.get("summary")) + "\n" + text
        tickets[key] = {
            "ticket_key": key,
            "number": int(key.split("-")[1]),
            "summary": one_line(f.get("summary")),
            "issue_type": (f.get("issuetype") or {}).get("name"),
            "resolution": resolution,
            "created": (f.get("created") or "")[:10],
            "resolved": (f.get("resolutiondate") or "")[:10],
            "medical_source": source,
            "medical_text": text,
            "description_text": description,
            "technical_text": technical,
            "regulators": named_entities(tag_text, REGULATOR_NAMES),
            "payers": named_entities(tag_text, PAYER_NAMES),
            "primary_category": cls.get("primary_category", "unclassified"),
            "lifecycle_signal": cls.get("lifecycle_status", "unknown"),
            "classifier_review_flag": bool(cls.get("requires_manual_review", False)),
            "_comments": comments,
        }
    return tickets


# ------------------------------------------------------------------ #
# Build
# ------------------------------------------------------------------ #

def guideline_snippet(ticket):
    if not ticket or not ticket["medical_text"]:
        return ""
    if ticket["medical_source"] == "description_fallback" and not GUIDELINE_CUE.search(ticket["medical_text"]):
        return ""
    return first_words(ticket["medical_text"], GUIDELINE_WORDS)


def build_embed_text(rule, ticket):
    parts = [one_line(rule.get("retrieval_text") or rule.get("short_message") or rule["rule_name"])]
    snippet = guideline_snippet(ticket)
    if snippet:
        parts.append(f"Guideline: {snippet}")
    if ticket and ticket["regulators"]:
        parts.append("Regulator: " + ", ".join(ticket["regulators"]) + ".")
    if ticket and ticket["payers"]:
        parts.append("Payer: " + ", ".join(ticket["payers"]) + ".")
    return " ".join(parts)


def load_drl_facts():
    """rule_id -> (payer scope, drl checks), read from the rule's DRL condition."""
    scopes, checks = {}, {}
    for path in sorted(DRL_DIR.glob("*.json")):
        package = load_json(path)
        if "rules" not in package:
            continue
        helpers = helper_id_lists(package.get("helper_functions"))
        for drl_rule in package["rules"]:
            when = drl_rule.get("when_block")
            scopes[drl_rule["rule_id"]] = extract_scope(when, helper_lists=helpers)
            checks[drl_rule["rule_id"]] = {
                "preconditions": extract_preconditions(when),
                **engine_profile(when),
            }
    return scopes, checks


def main():
    rag = load_json(RAG_FILE)
    payer_scopes, drl_checks = load_drl_facts()
    rules = rag["rules"]
    jira_records = load_json(JIRA_FILE)
    classified = {r["ticket_key"]: r for r in load_json(CLASSIFIED_FILE)}

    rule_ids = {r["rule_id"] for r in rules}
    families = defaultdict(list)
    for r in rules:
        families[rule_base(r["rule_id"])].append(r["rule_id"])
    bases = set(families)

    tickets = build_tickets(jira_records, classified)
    by_number = {t["number"]: t for t in tickets.values()}

    # Sub-rule logic for each family, from its defining ticket.
    subrule_logic = {}
    for base, family in families.items():
        ticket = by_number.get(base)
        if not ticket:
            for rid in family:
                subrule_logic[rid] = ("", "no_ticket")
            continue
        if len(family) == 1:
            text = ticket["technical_text"]
            subrule_logic[family[0]] = (cap(text, SUBRULE_LOGIC_CAP), "single_subrule") if text else ("", "none")
            continue
        from_tech = segment_by_subrule(ticket["technical_text"], family)
        from_comments = segment_by_subrule(ticket["_comments"], family, require_logic=True)
        for rid in family:
            if rid in from_tech:
                subrule_logic[rid] = (from_tech[rid], "exact_id")
            elif rid in from_comments:
                subrule_logic[rid] = (from_comments[rid], "exact_id_comments")
            else:
                subrule_logic[rid] = ("", "inherited")

    # Related tickets: other tickets naming a rule or family by ID.
    related = defaultdict(dict)
    for ticket in tickets.values():
        text = "\n".join([ticket["summary"], ticket["medical_text"], ticket["description_text"], ticket["technical_text"]])
        relation = "mentions" if ticket["number"] in bases else "amends"
        for ref in find_rule_references(text, rule_ids, bases):
            targets = [ref] if isinstance(ref, str) else families[ref]
            if rule_base(targets[0]) == ticket["number"]:
                continue
            for rid in targets:
                related[rid][ticket["ticket_key"]] = {
                    "ticket_key": ticket["ticket_key"],
                    "relation": relation,
                    "summary": ticket["summary"],
                    "resolution": ticket["resolution"],
                    "resolved": ticket["resolved"],
                    "medical_source": ticket["medical_source"],
                    "medical_text": cap(ticket["medical_text"], RELATED_TEXT_CAP),
                    "lifecycle_signal": ticket["lifecycle_signal"],
                    "matched_on": ref if isinstance(ref, str) else f"J{ref}",
                }

    enriched = []
    stats = Counter()
    for rule in rules:
        rid = rule["rule_id"]
        base = rule_base(rid)
        ticket = by_number.get(base)
        logic_text, logic_match = subrule_logic[rid]
        related_list = sorted(related[rid].values(), key=lambda x: (x["relation"], x["resolved"]), reverse=True)

        if ticket is None:
            doc_status = "no_ticket"
        else:
            doc_status = {"medical_documentation": "curated",
                          "description_fallback": "fallback",
                          "missing": "missing"}[ticket["medical_source"]]

        needs_review = bool(ticket) and (
            ticket["classifier_review_flag"] or ticket["resolution"] != "Fixed"
        )

        record = dict(rule)
        record["parent_rule_id"] = f"J{base}"
        record["embed_text"] = build_embed_text(rule, ticket)
        record["filters"] = {
            "package_name": rule.get("package_name", ""),
            "severity": rule.get("severity", ""),
            "denial_category": rule.get("denial_category", ""),
            "regulator": ", ".join(ticket["regulators"]) if ticket else "",
            "payer": ", ".join(ticket["payers"]) if ticket else "",
            "doc_status": doc_status,
            "subrule_match": logic_match,
            "lifecycle_signal": ticket["lifecycle_signal"] if ticket else "unknown",
            "ticket_resolution": ticket["resolution"] if ticket else "",
            "needs_review": needs_review,
            "has_related_tickets": bool(related_list),
        }
        scope = payer_scopes.get(rid) or {"scope": "unknown"}
        record["payer_scope"] = scope
        record["drl_checks"] = drl_checks.get(rid)
        record["documentation"] = {
            "defining_ticket": ticket["ticket_key"] if ticket else None,
            "ticket_summary": ticket["summary"] if ticket else None,
            "ticket_resolved": ticket["resolved"] if ticket else None,
            "medical": {
                "text": ticket["medical_text"] if ticket else "",
                "source": ticket["medical_source"] if ticket else "no_ticket",
                "scope": "ticket",
                "primary_category": ticket["primary_category"] if ticket else None,
            },
            "subrule_logic": {"text": logic_text, "match": logic_match},
            "related_tickets": related_list,
        }
        enriched.append(record)

        stats[f"doc_status.{doc_status}"] += 1
        stats[f"subrule_match.{logic_match}"] += 1
        stats["guideline_in_embed_text"] += "Guideline:" in record["embed_text"]
        stats["with_related_tickets"] += bool(related_list)
        stats["needs_review"] += needs_review
        stats[f"payer_scope.{scope['scope']}"] += 1
        check = drl_checks.get(rid)
        stats["drl_checks.with_preconditions"] += bool(check and any(check["preconditions"].values()))
        stats["drl_checks.uses_history"] += bool(check and check["uses_history"])
        stats["drl_checks.missing"] += check is None

    output = {
        "source": rag.get("source"),
        "region": rag.get("region"),
        "prompt_version": rag.get("prompt_version"),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "inputs": {
            "rules": str(RAG_FILE.relative_to(PROJECT_ROOT)),
            "jira_export": str(JIRA_FILE.relative_to(PROJECT_ROOT)),
            "classified_documentation": str(CLASSIFIED_FILE.relative_to(PROJECT_ROOT)),
            "drl_rules": str(DRL_DIR.relative_to(PROJECT_ROOT)),
        },
        "embed_field": "embed_text",
        "id_field": "rule_id",
        "metadata_field": "filters",
        "total_rules": len(enriched),
        "stats": dict(sorted(stats.items())),
        "rules": enriched,
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as fh:
        json.dump(output, fh, ensure_ascii=False, indent=1)

    print(f"Wrote {len(enriched)} rules to {OUTPUT_FILE}")
    for k, v in sorted(stats.items()):
        print(f"  {k:40} {v}")


if __name__ == "__main__":
    main()
