import argparse
import json
import re
from collections import Counter
from pathlib import Path

from config import (
    INPUT_ZIP, EXTRACTED_DIR, PACKAGE_JSON_DIR, CHECKPOINT_DIR,
    FINAL_JSON, REPORT_JSON, RULES_PER_REQUEST
)
from converter.zip_loader import load_drl_sources
from converter.drl_extractor import extract_rules, extract_package_metadata
from converter.gemini_converter import GeminiRuleConverter
from converter.json_validator import validate_rule


def safe_filename(name):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name)


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


def append_jsonl(path: Path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_jsonl(path: Path):
    records = []
    if not path.exists():
        return records
    with path.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                print(f"[WARN] Skipping invalid checkpoint line {line_no}: {path}")
    return records


def extract_all():
    sources = load_drl_sources()
    inventory = []
    all_extracted = []

    for source in sources:
        metadata = extract_package_metadata(source["text"])
        rules = extract_rules(
            source["text"],
            source["package_name"],
            source["path"].name
        )

        for idx, rule in enumerate(rules, start=1):
            rule["rule_index_in_package"] = idx
            rule["dialect"] = metadata["dialect"] or "Unknown"

        package_out = EXTRACTED_DIR / f"{safe_filename(source['package_name'])}.json"
        write_json(package_out, {
            "package_name": source["package_name"],
            "source_file": source["path"].name,
            "metadata": metadata,
            "rule_count": len(rules),
            "rules": rules
        })

        inventory.append({
            "package_name": source["package_name"],
            "source_file": source["path"].name,
            "declared_package": metadata["declared_package"],
            "dialect": metadata["dialect"],
            "rules_detected": len(rules),
            "extracted_json": str(package_out)
        })
        all_extracted.extend(rules)

        print(f"[EXTRACT] {source['package_name']}: {len(rules)} rules")

    write_json(EXTRACTED_DIR / "extraction_inventory.json", {
        "total_rules_detected": len(all_extracted),
        "packages": inventory
    })
    print(f"\nExtracted {len(all_extracted)} rules across {len(sources)} source files.")
    return sources, inventory


def convert_all(resume=True, limit=None):
    sources, inventory = extract_all()
    converter = GeminiRuleConverter()

    PACKAGE_JSON_DIR.mkdir(parents=True, exist_ok=True)
    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)

    total_converted = []
    report_packages = []
    global_limit = limit

    for source in sources:
        package = source["package_name"]
        metadata = extract_package_metadata(source["text"])
        rules = extract_rules(source["text"], package, source["path"].name)

        checkpoint = CHECKPOINT_DIR / f"{safe_filename(package)}.jsonl"
        existing = read_jsonl(checkpoint) if resume else []

        # Resume by source rule name; rule_name is grounded in the DRL.
        completed_names = {r.get("rule_name") for r in existing}
        pending = [r for r in rules if r["rule_name"] not in completed_names]

        if global_limit is not None:
            pending = pending[:global_limit]

        print(
            f"\n[CONVERT] {package}: {len(existing)} already checkpointed, "
            f"{len(pending)} remaining in this run"
        )

        converted_this_package = list(existing)
        batch_size = max(1, RULES_PER_REQUEST)

        for start in range(0, len(pending), batch_size):
            batch = pending[start:start + batch_size]
            try:
                converted = converter.convert_rules(
                    batch, package, metadata["dialect"]
                )
                valid_records = []
                for record in converted:
                    errors = validate_rule(record)
                    if errors:
                        record.setdefault("extraction_quality", {})
                        record["extraction_quality"]["status"] = "needs_review"
                        record["extraction_quality"]["requires_review"] = True
                        record["extraction_quality"].setdefault("review_reasons", [])
                        record["extraction_quality"]["review_reasons"].extend(errors)
                    else:
                        record["extraction_quality"]["status"] = (
                            "needs_review"
                            if record["extraction_quality"].get("requires_review")
                            else "schema_valid"
                        )
                    valid_records.append(record)

                append_jsonl(checkpoint, valid_records)
                converted_this_package.extend(valid_records)
                print(
                    f"  [OK] {min(start + batch_size, len(pending))}/"
                    f"{len(pending)} pending rules processed"
                )

            except Exception as exc:
                # Do not lose previous work. Record the failed batch for retry.
                failure_path = CHECKPOINT_DIR / "failed_batches.jsonl"
                append_jsonl(failure_path, [{
                    "package_name": package,
                    "source_file": source["path"].name,
                    "rule_names": [r["rule_name"] for r in batch],
                    "error": str(exc)
                }])
                print(f"  [ERROR] {package} batch {start}: {exc}")
                print("  Checkpoint preserved. Rerun with --resume to retry.")
                continue

        package_json = PACKAGE_JSON_DIR / f"{safe_filename(package)}.json"
        write_json(package_json, {
            "package_name": package,
            "source_file": source["path"].name,
            "rules_converted": len(converted_this_package),
            "rules": converted_this_package
        })

        total_converted.extend(converted_this_package)
        report_packages.append({
            "package_name": package,
            "source_rules": len(rules),
            "converted_records": len(converted_this_package),
            "pending_at_start": len(pending),
            "checkpoint": str(checkpoint),
            "output": str(package_json)
        })

        if global_limit is not None:
            global_limit = max(0, global_limit - len(pending))
            if global_limit == 0:
                break

    # Rebuild final output from all package checkpoints, including earlier runs.
    merged = []
    for source in sources:
        checkpoint = CHECKPOINT_DIR / f"{safe_filename(source['package_name'])}.jsonl"
        merged.extend(read_jsonl(checkpoint))

    # De-duplicate by package + rule_name, keeping latest record.
    dedup = {}
    for record in merged:
        key = (record.get("package_name"), record.get("rule_name"))
        dedup[key] = record
    merged = list(dedup.values())

    write_json(FINAL_JSON, {
        "source": "THYNK Drools DRL packages",
        "total_rules": len(merged),
        "rules": merged
    })

    quality_counts = Counter(
        r.get("extraction_quality", {}).get("status", "unknown")
        for r in merged
    )
    report = {
        "input_zip": str(INPUT_ZIP),
        "packages": inventory,
        "converted_rule_count": len(merged),
        "quality_status_counts": dict(quality_counts),
        "failed_batches_file": str(CHECKPOINT_DIR / "failed_batches.jsonl"),
        "final_json": str(FINAL_JSON)
    }
    write_json(REPORT_JSON, report)

    print("\n========== COMPLETE ==========")
    print(f"Converted records: {len(merged)}")
    print(f"Final JSON: {FINAL_JSON}")
    print(f"Report: {REPORT_JSON}")


def main():
    parser = argparse.ArgumentParser(
        description="Convert THYNK Drools DRL packages into structured JSON using Gemini."
    )
    parser.add_argument("--extract-only", action="store_true",
                        help="Only extract and count DRL rules; do not call Gemini.")
    parser.add_argument("--no-resume", action="store_true",
                        help="Ignore existing checkpoints and reconvert.")
    parser.add_argument("--limit", type=int, default=None,
                        help="Convert at most N pending rules for a test run.")
    args = parser.parse_args()

    if args.extract_only:
        extract_all()
    else:
        convert_all(resume=not args.no_resume, limit=args.limit)


if __name__ == "__main__":
    main()
