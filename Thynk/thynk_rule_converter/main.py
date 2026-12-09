import argparse
import json
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from config import (
    INPUT_ZIP, EXTRACTED_DIR, PACKAGE_JSON_DIR, CHECKPOINT_DIR, FINAL_JSON,
    RAG_JSON, REPORT_JSON, RULES_PER_REQUEST, CONCURRENCY, PACKAGE_PRIORITY,
    PROMPT_VERSION, GEMINI_MODEL, REGION,
)
from converter.zip_loader import load_drl_sources
from converter.drl_extractor import (
    extract_rules, extract_package_metadata, extract_functions, functions_used_by,
)

FAILED_BATCHES = CHECKPOINT_DIR / "failed_batches.jsonl"


def safe_filename(name):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name)


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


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


def latest_by_name(records):
    """Checkpoints are append-only; the last record for a rule name wins."""
    latest = {}
    for record in records:
        latest[record.get("rule_name")] = record
    return latest


def is_complete(record):
    """A checkpointed record is final if it used the current prompt and passed the schema."""
    if not record:
        return False
    if (record.get("conversion") or {}).get("prompt_version") != PROMPT_VERSION:
        return False
    return not (record.get("extraction_quality") or {}).get("validation_errors")


def package_order(sources):
    rank = {name: i for i, name in enumerate(PACKAGE_PRIORITY)}
    return sorted(
        sources,
        key=lambda s: (rank.get(s["package_name"], len(rank)), s["package_name"].lower()),
    )


def extract_all():
    """Split every DRL file into rules and attach each rule's helper functions."""
    sources = package_order(load_drl_sources())
    inventory = []
    packages = []

    for source in sources:
        metadata = extract_package_metadata(source["text"])
        functions = extract_functions(source["text"])
        rules = extract_rules(source["text"], source["package_name"], source["path"].name)

        for idx, rule in enumerate(rules, start=1):
            rule["rule_index_in_package"] = idx
            rule["dialect"] = rule.get("dialect") or metadata["dialect"] or "Unknown"
            rule["helper_functions"] = functions_used_by(rule["original_drl"], functions)

        package_out = EXTRACTED_DIR / f"{safe_filename(source['package_name'])}.json"
        write_json(package_out, {
            "package_name": source["package_name"],
            "source_file": source["path"].name,
            "metadata": metadata,
            "helper_functions": functions,
            "rule_count": len(rules),
            "rules": rules,
        })

        inventory.append({
            "package_name": source["package_name"],
            "source_file": source["path"].name,
            "declared_package": metadata["declared_package"],
            "dialect": metadata["dialect"],
            "rules_detected": len(rules),
            "helper_functions": len(functions),
            "rules_using_helpers": sum(1 for r in rules if r["helper_functions"]),
            "extracted_json": str(package_out),
        })
        packages.append({"source": source, "metadata": metadata, "rules": rules})
        print(f"[EXTRACT] {source['package_name']}: {len(rules)} rules, "
              f"{len(functions)} helper functions")

    total = sum(len(p["rules"]) for p in packages)
    write_json(EXTRACTED_DIR / "extraction_inventory.json", {
        "total_rules_detected": total,
        "packages": inventory,
    })
    print(f"\nExtracted {total} rules across {len(sources)} source files.")
    return packages, inventory


def rag_record(record):
    """Compact record for the RAG ingest: embed retrieval_text, filter on the rest."""
    retrieval = record.get("retrieval") or {}
    outcome = record.get("outcome") or {}
    return {
        "rule_id": record.get("rule_id"),
        "rule_name": record.get("rule_name"),
        "package_name": record.get("package_name"),
        "region": record.get("region"),
        "rule_level": record.get("rule_level"),
        "severity": record.get("severity"),
        "denial_category": retrieval.get("denial_category"),
        "short_message": outcome.get("short_message") or retrieval.get("short_message_template"),
        "long_message": outcome.get("long_message") or retrieval.get("long_message_template"),
        "rule_description": record.get("rule_description"),
        "condition_summary": record.get("condition_summary"),
        "retrieval_text": retrieval.get("retrieval_text"),
        "codes": retrieval.get("codes"),
        "code_groups": (record.get("dependencies") or {}).get("code_groups", []),
        "clinical_terms": retrieval.get("clinical_terms", []),
        "keywords": retrieval.get("keywords", []),
        "quality_status": (record.get("extraction_quality") or {}).get("status"),
    }


def build_outputs(packages, inventory, run_stats):
    """Rebuild package, final, RAG and report files from all checkpoints."""
    merged = []
    report_packages = []
    for package in packages:
        name = package["source"]["package_name"]
        checkpoint = CHECKPOINT_DIR / f"{safe_filename(name)}.jsonl"
        latest = latest_by_name(read_jsonl(checkpoint))
        # Keep source order; ignore checkpoint entries for rules no longer in the DRL.
        records = [latest[r["rule_name"]] for r in package["rules"] if r["rule_name"] in latest]
        merged.extend(records)

        write_json(PACKAGE_JSON_DIR / f"{safe_filename(name)}.json", {
            "package_name": name,
            "source_file": package["source"]["path"].name,
            "rules_detected": len(package["rules"]),
            "rules_converted": len(records),
            "rules": records,
        })
        report_packages.append({
            "package_name": name,
            "source_rules": len(package["rules"]),
            "converted_current_prompt": sum(1 for r in records if is_complete(r)),
            "converted_any_version": len(records),
        })

    write_json(FINAL_JSON, {
        "source": "THYNK Drools DRL packages",
        "region": REGION,
        "prompt_version": PROMPT_VERSION,
        "total_rules": len(merged),
        "rules": merged,
    })
    write_json(RAG_JSON, {
        "source": "THYNK Drools DRL packages",
        "region": REGION,
        "prompt_version": PROMPT_VERSION,
        "embed_field": "retrieval_text",
        "total_rules": len(merged),
        "rules": [rag_record(r) for r in merged],
    })

    quality = Counter((r.get("extraction_quality") or {}).get("status", "unknown") for r in merged)
    categories = Counter((r.get("retrieval") or {}).get("denial_category", "missing") for r in merged)
    write_json(REPORT_JSON, {
        "input_zip": str(INPUT_ZIP),
        "region": REGION,
        "model": GEMINI_MODEL,
        "prompt_version": PROMPT_VERSION,
        "total_rules_detected": sum(len(p["rules"]) for p in packages),
        "converted_rule_count": len(merged),
        "converted_current_prompt": sum(1 for r in merged if is_complete(r)),
        "quality_status_counts": dict(quality),
        "denial_category_counts": dict(categories.most_common()),
        "packages": report_packages,
        "extraction": inventory,
        "last_run": run_stats,
        "failed_batches_file": str(FAILED_BATCHES),
        "final_json": str(FINAL_JSON),
        "rag_json": str(RAG_JSON),
    })
    return merged


def convert_all(resume=True, limit=None, only_packages=None, workers=CONCURRENCY):
    from converter.gemini_converter import GeminiRuleConverter

    packages, inventory = extract_all()
    if only_packages:
        unknown = set(only_packages) - {p["source"]["package_name"] for p in packages}
        if unknown:
            raise SystemExit(f"Unknown package(s): {sorted(unknown)}")

    converter = GeminiRuleConverter()
    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
    PACKAGE_JSON_DIR.mkdir(parents=True, exist_ok=True)
    FAILED_BATCHES.unlink(missing_ok=True)  # only this run's failures are listed

    # Build the work list in package priority order.
    jobs = []
    for package in packages:
        name = package["source"]["package_name"]
        if only_packages and name not in only_packages:
            continue
        checkpoint = CHECKPOINT_DIR / f"{safe_filename(name)}.jsonl"
        if not resume:
            checkpoint.unlink(missing_ok=True)
        latest = latest_by_name(read_jsonl(checkpoint)) if resume else {}
        pending = [r for r in package["rules"] if not is_complete(latest.get(r["rule_name"]))]
        print(f"[PLAN] {name}: {len(package['rules']) - len(pending)} done, {len(pending)} to convert")
        batch_size = max(1, RULES_PER_REQUEST)
        for start in range(0, len(pending), batch_size):
            jobs.append((package, checkpoint, pending[start:start + batch_size]))

    if limit is not None:
        kept, count = [], 0
        for job in jobs:
            if count >= limit:
                break
            kept.append(job)
            count += len(job[2])
        jobs = kept

    total_rules = sum(len(j[2]) for j in jobs)
    print(f"\n[RUN] {total_rules} rules in {len(jobs)} requests, {workers} parallel workers, "
          f"model {GEMINI_MODEL}, prompt {PROMPT_VERSION}\n")

    lock = threading.Lock()
    stats = {"done": 0, "failed": 0, "needs_review": 0,
             "tokens": {"input": 0, "output": 0, "thinking": 0}}
    started = time.time()

    def work(job):
        package, checkpoint, batch = job
        name = package["source"]["package_name"]
        records, tokens = converter.convert_rules(batch, name, package["metadata"]["dialect"])
        return package, checkpoint, batch, records, tokens

    def progress():
        elapsed = time.time() - started
        finished = stats["done"] + stats["failed"]
        rate = finished / elapsed if elapsed else 0
        eta = (total_rules - finished) / rate if rate else 0
        return (f"{finished}/{total_rules} rules | {stats['failed']} failed | "
                f"{stats['needs_review']} needs_review | {elapsed/60:.1f} min elapsed | "
                f"{rate*60:.1f} rules/min | ETA {eta/60:.0f} min")

    try:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = {pool.submit(work, job): job for job in jobs}
            for future in as_completed(futures):
                package, checkpoint, batch = futures[future]
                try:
                    _, _, _, records, tokens = future.result()
                    with lock:
                        append_jsonl(checkpoint, records)
                        stats["done"] += len(records)
                        stats["needs_review"] += sum(
                            1 for r in records
                            if r["extraction_quality"]["status"] == "needs_review"
                        )
                        for k in stats["tokens"]:
                            stats["tokens"][k] += tokens[k]
                except Exception as exc:
                    with lock:
                        stats["failed"] += len(batch)
                        append_jsonl(FAILED_BATCHES, [{
                            "package_name": package["source"]["package_name"],
                            "rule_names": [r["rule_name"] for r in batch],
                            "error": str(exc)[:500],
                        }])
                    print(f"  [ERROR] {[r['rule_name'] for r in batch]}: {str(exc)[:200]}")

                finished = stats["done"] + stats["failed"]
                if finished % 10 == 0 or finished == total_rules:
                    print(f"  [PROGRESS] {progress()}", flush=True)
    except KeyboardInterrupt:
        print("\n[STOP] Interrupted. Finished rules are checkpointed; rerun to resume.")

    run_stats = {
        "rules_attempted": total_rules,
        "rules_converted": stats["done"],
        "rules_failed": stats["failed"],
        "needs_review": stats["needs_review"],
        "minutes": round((time.time() - started) / 60, 2),
        "workers": workers,
        "tokens": stats["tokens"],
    }
    merged = build_outputs(packages, inventory, run_stats)

    print("\n========== COMPLETE ==========")
    print(progress())
    print(f"Tokens: {stats['tokens']}")
    print(f"Records in final JSON: {len(merged)}")
    print(f"Final JSON: {FINAL_JSON}")
    print(f"RAG JSON:   {RAG_JSON}")
    print(f"Report:     {REPORT_JSON}")
    if stats["failed"]:
        print(f"Failed batches: {FAILED_BATCHES} (rerun to retry)")


def main():
    parser = argparse.ArgumentParser(
        description="Convert THYNK Drools DRL packages into RAG-ready JSON using Gemini."
    )
    parser.add_argument("--extract-only", action="store_true",
                        help="Only extract and count DRL rules; do not call Gemini.")
    parser.add_argument("--no-resume", action="store_true",
                        help="Delete checkpoints of the selected packages and reconvert.")
    parser.add_argument("--limit", type=int, default=None,
                        help="Convert at most N pending rules (test run).")
    parser.add_argument("--packages", default=None,
                        help="Comma-separated package names to convert (default: all).")
    parser.add_argument("--workers", type=int, default=CONCURRENCY,
                        help=f"Parallel Gemini requests (default {CONCURRENCY}).")
    args = parser.parse_args()

    if args.extract_only:
        extract_all()
        return
    only = [p.strip() for p in args.packages.split(",")] if args.packages else None
    convert_all(resume=not args.no_resume, limit=args.limit,
                only_packages=only, workers=args.workers)


if __name__ == "__main__":
    main()
