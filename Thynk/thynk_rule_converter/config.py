import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent
load_dotenv(ROOT_DIR / ".env")

# Use GEMINI_API_KEY in .env. Never hardcode the key in source code.
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

# Region of the rule set; written on every record so the RAG ingest can route
# it to the right collection (chroma_store_uae / chroma_store_ksa).
REGION = os.getenv("REGION", "uae").lower()

INPUT_ZIP = ROOT_DIR / "input" / "uae-rules.zip"
EXTRACTED_DIR = ROOT_DIR / "output" / "extracted_rules"
PACKAGE_JSON_DIR = ROOT_DIR / "output" / "package_json"
CHECKPOINT_DIR = ROOT_DIR / "output" / "checkpoints"
FINAL_JSON = ROOT_DIR / "output" / "thynk_rules_knowledge.json"
RAG_JSON = ROOT_DIR / "output" / "thynk_rules_rag.json"
REPORT_JSON = ROOT_DIR / "output" / "ingestion_report.json"
SCHEMA_PATH = ROOT_DIR / "schemas" / "thynk_rule_schema.json"

# Bump when the prompt or output structure changes. On resume, records made
# with an older version are converted again.
PROMPT_VERSION = os.getenv("PROMPT_VERSION", "v2-rag")

# One rule per request gives the most reliable output.
RULES_PER_REQUEST = int(os.getenv("RULES_PER_REQUEST", "1"))
# Parallel Gemini requests. Lower it if you hit rate limits (HTTP 429).
CONCURRENCY = int(os.getenv("CONCURRENCY", "8"))
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "6"))
RETRY_BASE_SECONDS = float(os.getenv("RETRY_BASE_SECONDS", "2"))
REQUEST_TIMEOUT_MS = int(os.getenv("REQUEST_TIMEOUT_MS", "180000"))
MAX_OUTPUT_TOKENS = int(os.getenv("MAX_OUTPUT_TOKENS", "16384"))
# Gemini 2.5 thinking budget. Thinking tokens share the output budget, so it is
# capped to keep room for the JSON. -1 = model default (dynamic).
THINKING_BUDGET = int(os.getenv("THINKING_BUDGET", "1024"))

# Packages are converted in this order (denial-driving packages first).
# Packages not listed run afterwards in alphabetical order.
PACKAGE_PRIORITY = [
    p.strip() for p in os.getenv(
        "PACKAGE_PRIORITY",
        "mnec_crosswalk,mnec_coding,authorization,analyzing,"
        "core_validation,billing_ge,billing_protocols,workflow",
    ).split(",") if p.strip()
]

# Denial categories the converter may assign. Keep these aligned with the
# labels of the denial-reason model so the RAG query and rules share words.
DENIAL_CATEGORIES = [
    c.strip() for c in os.getenv(
        "DENIAL_CATEGORIES",
        "Medical Necessity|Prior Authorization|Coding Error|"
        "Diagnosis-Procedure Mismatch|Duplicate / Bundling|"
        "Eligibility / Coverage|Payer Contract / Billing|Documentation|"
        "Clinician / Facility Credentialing|Data Validation|"
        "Workflow / Routing|Other",
    ).split("|") if c.strip()
]

# Files ending in .pkg are compiled artifacts and are intentionally ignored.
ALLOWED_SOURCE_SUFFIXES = {"", ".drl", ".txt"}
