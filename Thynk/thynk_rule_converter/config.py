import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent
load_dotenv(ROOT_DIR / ".env")

# Use GEMINI_API_KEY in .env. Never hardcode the key in source code.
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

INPUT_ZIP = ROOT_DIR / "input" / "uae-rules.zip"
EXTRACTED_DIR = ROOT_DIR / "output" / "extracted_rules"
PACKAGE_JSON_DIR = ROOT_DIR / "output" / "package_json"
CHECKPOINT_DIR = ROOT_DIR / "output" / "checkpoints"
FINAL_JSON = ROOT_DIR / "output" / "thynk_rules_knowledge.json"
REPORT_JSON = ROOT_DIR / "output" / "ingestion_report.json"

# Start with 1 for maximum reliability. Increase to 2-3 after testing.
RULES_PER_REQUEST = int(os.getenv("RULES_PER_REQUEST", "1"))
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "4"))
RETRY_BASE_SECONDS = float(os.getenv("RETRY_BASE_SECONDS", "2"))
REQUEST_TIMEOUT_MS = int(os.getenv("REQUEST_TIMEOUT_MS", "120000"))

# Files ending in .pkg are compiled artifacts and are intentionally ignored.
ALLOWED_SOURCE_SUFFIXES = {"" , ".drl", ".txt"}
