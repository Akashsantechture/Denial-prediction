THYNK DRL -> JSON CONVERTER
===========================

1. Copy these files into your existing thynk_rule_converter folder.
2. Put your ZIP at:
      input/uae-rules.zip
3. Create a virtual environment and install:
      pip install -r requirements.txt
4. Copy .env.example to .env and add your Gemini API key.
5. First run extraction only:
      python main.py --extract-only
   Review:
      output/extracted_rules/extraction_inventory.json
6. Test conversion on 20 rules:
      python main.py --limit 20
7. Inspect package JSON and checkpoint files.
8. If the sample is acceptable, run all remaining rules:
      python main.py
9. If interrupted, run python main.py again. It resumes from checkpoints.

OUTPUTS
-------
output/extracted_rules/       Extracted DRL blocks and inventory
output/checkpoints/           Incremental JSONL checkpoints
output/package_json/          Per-package JSON
output/thynk_rules_knowledge.json  Consolidated JSON
output/ingestion_report.json  Counts and quality summary

NOTES
-----
- .pkg files are ignored.
- The original DRL is retained in each record's source.original_drl
  for traceability. Remove it from the final file later if you do not
  want raw source included in the knowledge JSON.
- This is a first-pass lexical DRL rule splitter, not a complete Drools
  compiler. Review extraction_inventory.json and sample extracted rules.
- Start with --limit 20 and inspect output before processing all rules.
- Keep .env private; do not commit it to Git.
