
"""
classify_medical_documentation.py
=================================

Classifies Jira Medical Documentation records.

Input:
    output/medical_documentation_audit.json

Outputs:
    output/medical_documentation_classified.json
    output/medical_documentation_classified.csv
    output/medical_documentation_classification_report.json

No external API calls. No changes to source documentation.
"""

import json
import re
import csv
from pathlib import Path
from collections import Counter
from datetime import datetime


# ============================================================
# CONFIGURATION
# ============================================================

INPUT_FILE = Path("output/medical_documentation_audit.json")
OUTPUT_DIR = Path("output")

OUTPUT_JSON = OUTPUT_DIR / "medical_documentation_classified.json"
OUTPUT_CSV = OUTPUT_DIR / "medical_documentation_classified.csv"
OUTPUT_REPORT = OUTPUT_DIR / "medical_documentation_classification_report.json"

OUTPUT_DIR.mkdir(exist_ok=True)


# ============================================================
# KNOWLEDGE CATEGORIES
# ============================================================

CATEGORY_KEYWORDS = {
    "clinical_criteria": [
        "medical necessity", "medically necessary", "clinical criteria",
        "clinical condition", "diagnosis", "symptoms", "treatment",
        "disease", "disorder", "pregnancy", "patient condition",
        "medical history", "clinical indication"
    ],

    "coverage_and_exclusions": [
        "covered", "coverage", "not covered", "non-coverage",
        "policy exclusion", "general exclusion", "excluded",
        "benefit", "benefits", "insurance policy", "plan coverage"
    ],

    "billing_and_reimbursement": [
        "billing", "billed", "bill only", "claim submission",
        "reimbursement", "tariff", "gross amount", "net amount",
        "patient share", "shadow billing", "internal code"
    ],

    "coding_and_code_validation": [
        "cpt", "icd", "icd-10", "code group", "coding",
        "procedure code", "diagnosis code", "code validation",
        "modifier", "code combination", "crosswalk"
    ],

    "drug_and_medication": [
        "drug", "drugs", "medication", "medications",
        "pharmaceutical", "antibiotic", "prescription",
        "dosage", "medicine", "pharmacy"
    ],

    "investigation_and_observation": [
        "observation", "laboratory", "lab test", "test result",
        "value type", "measurement", "result value",
        "blood test", "reporting requirements", "unit of measurement"
    ],

    "provider_payer_network": [
        "payer", "receiver", "provider", "network",
        "tpa", "facility", "network name", "insurance company",
        "encounter type", "hospital"
    ],

    "authorization_and_approval": [
        "authorization", "pre-authorization", "prior authorization",
        "approval", "approval code", "approval validity",
        "requires approval", "referral"
    ],

    "operational_and_reporting": [
        "reporting requirements", "submission date",
        "transaction date", "effective date", "data entry",
        "observation field", "claim transaction", "mandatory reporting"
    ],

    "rule_lifecycle_and_maintenance": [
        "archived", "archive", "merged", "merge",
        "delete this rule", "deleted", "replacement rule",
        "replaced by", "superseded", "no rule needed",
        "rule created under", "please archive"
    ]
}


# ============================================================
# PAYER / REGULATOR DICTIONARIES
# Extend these as new names are discovered.
# ============================================================

PAYER_NAMES = [
    "Daman",
    "Thiqa",
    "NAS",
    "Nextcare",
    "Mednet",
    "Neuron",
    "Wapmed",
    "Whealth",
    "Al Madallah",
    "Al Khazna",
    "Oman Insurance",
    "Pentacare",
    "Globalnet",
    "Inayah",
    "Amity",
    "FMC TPA",
    "Aafiya",
    "Enet",
    "Vidal Medical Services"
]

REGULATOR_NAMES = [
    "DHA",
    "DOH",
    "HAAD",
    "DHP",
    "MOH",
    "NHRA",
    "NPHIES",
    "QCHP"
]


# ============================================================
# LIFECYCLE DETECTION
# ============================================================

LIFECYCLE_PATTERNS = {
    "archived": [
        r"\barchived\b",
        r"\barchive this rule\b",
        r"\bplease archive\b"
    ],

    "merged": [
        r"\bmerged with\b",
        r"\bhas been merged\b",
        r"\bmerged into\b"
    ],

    "deleted": [
        r"\bdelete this rule\b",
        r"\bplease delete\b",
        r"\bno rule needed\b",
        r"\bshould be deleted\b"
    ],

    "replaced": [
        r"\breplaced by\b",
        r"\breplacement rule\b",
        r"\bsuperseded by\b"
    ],

    "historical": [
        r"\bpreviously\b",
        r"\bold rule\b",
        r"\bcreated before\b",
        r"\beffective from\b"
    ]
}


# ============================================================
# EXTRACTION HELPERS
# ============================================================

def normalize_text(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def find_keyword_matches(text, keyword_dictionary):
    """
    Return categories whose keywords occur in the documentation.
    """
    lower_text = text.lower()
    results = []

    for category, keywords in keyword_dictionary.items():
        matched = [
            keyword for keyword in keywords
            if keyword.lower() in lower_text
        ]

        if matched:
            results.append({
                "category": category,
                "matched_keywords": matched,
                "match_count": len(matched)
            })

    return sorted(
        results,
        key=lambda item: item["match_count"],
        reverse=True
    )


def extract_named_entities(text, names):
    lower_text = text.lower()
    found = []

    for name in names:
        if name.lower() in lower_text:
            found.append(name)

    return sorted(set(found))


def extract_rule_references(text):
    """
    Examples:
        J412
        J2051.01
        J412_EM_Established
        J333_Authorization_End_Date
    """
    pattern = r"\bJ\d{2,5}(?:\.\d+)?(?:_[A-Za-z0-9.-]+)*\b"

    return sorted(set(re.findall(pattern, text, re.IGNORECASE)))


def extract_cpt_codes(text):
    """
    Conservative extraction: only five-digit codes explicitly
    appearing near a CPT label.
    """
    pattern = (
        r"\bCPT\b"
        r"[^.\n]{0,80}?"
        r"\b(\d{5})\b"
    )

    return sorted(set(re.findall(pattern, text, re.IGNORECASE)))


def extract_icd_references(text):
    """
    Extract ICD-like references appearing near ICD labels.
    This is candidate extraction, not code-set validation.
    """
    pattern = (
        r"\bICD(?:-10)?\b"
        r"[^.\n]{0,100}?"
        r"\b([A-Z]\d{2}(?:\.\d{1,4})?)\b"
    )

    return sorted(set(
        code.upper()
        for code in re.findall(pattern, text, re.IGNORECASE)
    ))


def extract_dates(text):
    patterns = [
        r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b",
        r"\b\d{4}-\d{2}-\d{2}\b",
        r"\b(?:January|February|March|April|May|June|July|"
        r"August|September|October|November|December)"
        r"\s+\d{1,2},?\s+\d{4}\b",
        r"\b\d{1,2}(?:st|nd|rd|th)?\s+"
        r"(?:January|February|March|April|May|June|July|"
        r"August|September|October|November|December)"
        r"\s+\d{4}\b"
    ]

    results = []

    for pattern in patterns:
        results.extend(
            re.findall(pattern, text, re.IGNORECASE)
        )

    return sorted(set(results))


def detect_lifecycle(text):
    lower_text = text.lower()
    detected = []

    for status, patterns in LIFECYCLE_PATTERNS.items():
        for pattern in patterns:
            if re.search(pattern, lower_text):
                detected.append({
                    "status": status,
                    "matched_phrase": re.search(
                        pattern, lower_text
                    ).group(0)
                })

    # Priority is a classification convenience, not proof
    # that the ticket's rule is currently in this state.
    priority = [
        "archived",
        "deleted",
        "replaced",
        "merged",
        "historical"
    ]

    statuses = {item["status"] for item in detected}

    primary_status = next(
        (status for status in priority if status in statuses),
        "unknown"
    )

    return primary_status, detected


# ============================================================
# MAIN CLASSIFIER
# ============================================================

def classify_record(record):

    original_text = record.get("medical_documentation", "")
    text = normalize_text(original_text)

    categories = find_keyword_matches(
        text,
        CATEGORY_KEYWORDS
    )

    primary_category = (
        categories[0]["category"]
        if categories
        else "unclassified"
    )

    lifecycle_status, lifecycle_evidence = detect_lifecycle(text)

    payer_names = extract_named_entities(
        text,
        PAYER_NAMES
    )

    regulators = extract_named_entities(
        text,
        REGULATOR_NAMES
    )

    rule_references = extract_rule_references(text)

    cpt_codes = extract_cpt_codes(text)

    icd_candidates = extract_icd_references(text)

    dates = extract_dates(text)

    return {
        "ticket_key": record.get("key"),
        "summary": record.get("summary"),

        # Preserve the original source text.
        "medical_documentation": original_text,

        # Classification
        "primary_category": primary_category,
        "all_categories": categories,

        # Extracted metadata
        "payer_names": payer_names,
        "regulators": regulators,
        "rule_references": rule_references,
        "cpt_code_candidates": cpt_codes,
        "icd_code_candidates": icd_candidates,
        "mentioned_dates": dates,

        # Lifecycle
        "lifecycle_status": lifecycle_status,
        "lifecycle_evidence": lifecycle_evidence,

        # Review flags
        "requires_manual_review": (
            primary_category == "unclassified"
            or lifecycle_status != "unknown"
        ),

        "content_length": len(original_text)
    }


# ============================================================
# LOAD AND PROCESS
# ============================================================

def main():

    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            f"Input file not found: {INPUT_FILE}"
        )

    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        records = json.load(f)

    print("=" * 65)
    print("JIRA MEDICAL DOCUMENTATION CLASSIFIER")
    print("=" * 65)

    print("Input records:", len(records))

    classified = [
        classify_record(record)
        for record in records
    ]

    # --------------------------------------------------------
    # Category report (multi-label counts)
    # --------------------------------------------------------

    category_counts = Counter()
    primary_category_counts = Counter()
    lifecycle_counts = Counter()
    payer_counts = Counter()
    regulator_counts = Counter()

    for record in classified:

        primary_category_counts[
            record["primary_category"]
        ] += 1

        lifecycle_counts[
            record["lifecycle_status"]
        ] += 1

        for category in record["all_categories"]:
            category_counts[category["category"]] += 1

        payer_counts.update(record["payer_names"])
        regulator_counts.update(record["regulators"])

    report = {
        "generated_at": datetime.now().isoformat(),
        "total_records": len(classified),

        "primary_category_distribution":
            dict(primary_category_counts),

        "multi_label_category_distribution":
            dict(category_counts),

        "lifecycle_distribution":
            dict(lifecycle_counts),

        "payer_distribution":
            dict(payer_counts.most_common()),

        "regulator_distribution":
            dict(regulator_counts.most_common()),

        "manual_review_count": sum(
            1 for r in classified
            if r["requires_manual_review"]
        )
    }

    # --------------------------------------------------------
    # Save JSON
    # --------------------------------------------------------

    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(
            classified,
            f,
            indent=2,
            ensure_ascii=False
        )

    with open(OUTPUT_REPORT, "w", encoding="utf-8") as f:
        json.dump(
            report,
            f,
            indent=2,
            ensure_ascii=False
        )

    # --------------------------------------------------------
    # Save CSV
    # --------------------------------------------------------

    csv_fields = [
        "ticket_key",
        "summary",
        "primary_category",
        "all_categories",
        "payer_names",
        "regulators",
        "rule_references",
        "cpt_code_candidates",
        "icd_code_candidates",
        "mentioned_dates",
        "lifecycle_status",
        "lifecycle_evidence",
        "requires_manual_review",
        "content_length",
        "medical_documentation"
    ]

    with open(
        OUTPUT_CSV,
        "w",
        encoding="utf-8-sig",
        newline=""
    ) as f:

        writer = csv.DictWriter(
            f,
            fieldnames=csv_fields
        )

        writer.writeheader()

        for record in classified:
            row = record.copy()

            for field in [
                "all_categories",
                "payer_names",
                "regulators",
                "rule_references",
                "cpt_code_candidates",
                "icd_code_candidates",
                "mentioned_dates",
                "lifecycle_evidence"
            ]:
                row[field] = json.dumps(
                    row[field],
                    ensure_ascii=False
                )

            writer.writerow(row)

    # --------------------------------------------------------
    # Print summary
    # --------------------------------------------------------

    print("\nPRIMARY CATEGORY DISTRIBUTION")
    print("-" * 50)

    for category, count in primary_category_counts.most_common():
        percentage = count / len(classified) * 100

        print(
            f"{category:35} {count:5} ({percentage:.1f}%)"
        )

    print("\nLIFECYCLE DISTRIBUTION")
    print("-" * 50)

    for status, count in lifecycle_counts.most_common():
        print(f"{status:25} {count:5}")

    print("\nTOP PAYERS")
    print("-" * 50)

    for name, count in payer_counts.most_common(15):
        print(f"{name:30} {count:5}")

    print("\nTOP REGULATORS")
    print("-" * 50)

    for name, count in regulator_counts.most_common():
        print(f"{name:30} {count:5}")

    print("\nMANUAL REVIEW REQUIRED:",
          report["manual_review_count"])

    print("\nOUTPUT FILES")
    print("-" * 50)
    print(OUTPUT_JSON)
    print(OUTPUT_CSV)
    print(OUTPUT_REPORT)

    print("\nClassification completed.")


if __name__ == "__main__":
    main()
