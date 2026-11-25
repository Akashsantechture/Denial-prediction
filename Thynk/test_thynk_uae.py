"""
THYNK UAE Staging Endpoint Tester

Install:
    pip install requests python-dotenv

Files:
    .env                  credentials/configuration (copy from .env.example)
    uae_claim.json        your UAE Header/Claim request payload

Examples:
    python test_thynk_uae.py --check
    python test_thynk_uae.py --login
    python test_thynk_uae.py --validate --claim uae_claim.json
    python test_thynk_uae.py --validate --claim uae_claim.json --no-query-params

The script never prints credentials or bearer tokens, and does not print
the patient claim body. It saves the raw validation response locally.
"""

import argparse
import json
import os
import socket
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

BASE_URL = os.getenv(
    "THYNK_UAE_BASE_URL",
    "https://stage-thynk-api.santechture.com"
).rstrip("/")
LOGIN_URL = BASE_URL + os.getenv(
    "THYNK_UAE_LOGIN_PATH",
    "/integration/services/auth/login"
)
VALIDATE_URL = BASE_URL + os.getenv(
    "THYNK_UAE_VALIDATE_PATH",
    "/integration/services/validate"
)

USERNAME = os.getenv("THYNK_UAE_USERNAME", "")
COMPANY_KEY = os.getenv("THYNK_UAE_COMPANY_KEY", "")
EXISTING_TOKEN = os.getenv("THYNK_UAE_TOKEN", "")
TIMEOUT = float(os.getenv("THYNK_TIMEOUT_SECONDS", "30"))
PARAMS_RAW = os.getenv("THYNK_UAE_VALIDATE_PARAMS", "{}")
RESPONSE_FILE = os.getenv(
    "THYNK_UAE_RESPONSE_FILE",
    "thynk_uae_validate_response.json"
)


def section(title):
    print("\n" + "=" * 68)
    print(title)
    print("=" * 68)


def parse_response(response):
    try:
        return response.json()
    except ValueError:
        return {"non_json_response": response.text[:3000]}


def redact(obj):
    secret_names = {"token", "access_token", "refresh_token", "password", "companykey"}
    if isinstance(obj, dict):
        return {
            key: "<REDACTED>" if key.lower() in secret_names else redact(value)
            for key, value in obj.items()
        }
    if isinstance(obj, list):
        return [redact(value) for value in obj]
    return obj


def check_connectivity():
    section("UAE STAGING CONNECTIVITY")
    host = urlparse(BASE_URL).hostname
    print("Base URL :", BASE_URL)
    print("Login    :", LOGIN_URL)
    print("Validate :", VALIDATE_URL)

    try:
        ip = socket.gethostbyname(host)
        print(f"[PASS] DNS: {host} -> {ip}")
    except OSError as exc:
        print(f"[FAIL] DNS lookup: {exc}")
        return False

    try:
        response = requests.get(BASE_URL, timeout=TIMEOUT, allow_redirects=True)
        print(f"[INFO] Root GET returned HTTP {response.status_code}.")
        print("[INFO] A root 401/403/404/405 does not necessarily mean the API is down.")
        return True
    except requests.exceptions.SSLError as exc:
        print(f"[FAIL] TLS error: {exc}")
    except requests.exceptions.Timeout:
        print("[FAIL] Connection timed out.")
    except requests.exceptions.ConnectionError as exc:
        print(f"[FAIL] Connection error: {exc}")
    except requests.RequestException as exc:
        print(f"[WARN] Probe error: {exc}")
    return False


def extract_token(body):
    if not isinstance(body, dict):
        return None

    data = body.get("data")
    candidates = [
        body.get("token"),
        body.get("access_token"),
    ]
    if isinstance(data, dict):
        candidates.extend([data.get("token"), data.get("access_token")])
        auth = data.get("auth")
        if isinstance(auth, dict):
            candidates.extend([auth.get("token"), auth.get("access_token")])

    for value in candidates:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def login(session):
    section("UAE LOGIN")
    if not USERNAME or not COMPANY_KEY:
        print("[FAIL] Set THYNK_UAE_USERNAME and THYNK_UAE_COMPANY_KEY in .env.")
        print("[NOTE] This script assumes the login body uses username/companyKey.")
        print("       Confirm this body schema with THYNK if UAE login differs.")
        return None

    payload = {"username": USERNAME, "companyKey": COMPANY_KEY}
    try:
        response = session.post(
            LOGIN_URL,
            json=payload,
            headers={"Accept": "application/json"},
            timeout=TIMEOUT
        )
    except requests.RequestException as exc:
        print(f"[FAIL] Login request error: {exc}")
        return None

    body = parse_response(response)
    print("HTTP status:", response.status_code)
    print(json.dumps(redact(body), indent=2, ensure_ascii=False)[:6000])

    if not response.ok:
        print("[FAIL] Login returned a non-2xx status.")
        return None

    token = extract_token(body)
    if not token:
        print("[FAIL] Login succeeded at HTTP level, but token field was not found.")
        print("[ACTION] Inspect the response structure and adjust extract_token().")
        return None

    print("[PASS] Bearer token received. Token value hidden.")
    return token


def get_query_params():
    try:
        params = json.loads(PARAMS_RAW)
    except json.JSONDecodeError as exc:
        raise ValueError("THYNK_UAE_VALIDATE_PARAMS must be valid JSON.") from exc
    if not isinstance(params, dict):
        raise ValueError("THYNK_UAE_VALIDATE_PARAMS must be a JSON object.")
    return params


def validate(session, token, claim_file, include_params=True):
    section("UAE VALIDATE")
    claim_path = Path(claim_file)
    if not claim_path.is_file():
        print(f"[FAIL] Claim file not found: {claim_path}")
        return 2

    try:
        claim = json.loads(claim_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[FAIL] Cannot read claim JSON: {exc}")
        return 2

    if not isinstance(claim, dict):
        print("[FAIL] JSON root must be an object.")
        return 2

    if "Header" not in claim or "Claim" not in claim:
        print("[WARN] Expected UAE top-level keys are Header and Claim.")
        print("       Verify the payload schema and exact casing.")

    try:
        params = get_query_params() if include_params else {}
    except ValueError as exc:
        print("[FAIL]", exc)
        return 2

    headers = {
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json",
        "Accept": "application/json"
    }

    print("URL:", VALIDATE_URL)
    print("Query params:", json.dumps(params) if params else "(none)")
    print("Claim file:", claim_path)
    print("Top-level keys:", list(claim.keys()))
    print("[INFO] Patient data and full request body are not printed.")

    started = time.perf_counter()
    try:
        response = session.post(
            VALIDATE_URL,
            params=params,
            headers=headers,
            json=claim,
            timeout=TIMEOUT
        )
    except requests.exceptions.Timeout:
        print("[FAIL] Validate request timed out.")
        return 3
    except requests.exceptions.SSLError as exc:
        print("[FAIL] TLS error:", exc)
        return 3
    except requests.exceptions.ConnectionError as exc:
        print("[FAIL] Connection error:", exc)
        return 3
    except requests.RequestException as exc:
        print("[FAIL] Request error:", exc)
        return 3

    elapsed = time.perf_counter() - started
    result = parse_response(response)

    print("\nHTTP status:", response.status_code)
    print(f"Duration: {elapsed:.2f}s")
    print("Response:")
    print(json.dumps(redact(result), indent=2, ensure_ascii=False)[:12000])

    try:
        Path(RESPONSE_FILE).write_text(
            json.dumps(result, indent=2, ensure_ascii=False),
            encoding="utf-8"
        )
        print(f"\n[INFO] Response saved to {Path(RESPONSE_FILE).resolve()}")
    except OSError as exc:
        print("[WARN] Could not save response:", exc)

    if response.status_code == 401:
        print("[ACTION] Token rejected or expired. Login again.")
        return 4
    if response.status_code == 403:
        print("[ACTION] Check UAE account permissions, facility access and subscription.")
        return 4
    if response.status_code == 404:
        print("[ACTION] Verify the UAE validation path.")
        return 4
    if response.status_code == 429:
        print("[ACTION] Rate limited. Check Retry-After and THYNK rate limits.")
        return 4
    if response.status_code >= 500:
        print("[ACTION] Server-side HTTP error. Share the provider logId with THYNK.")
        return 4

    if isinstance(result, dict) and result.get("code") == -2000:
        print("[WARN] THYNK application error -2000.")
        print("[ACTION] This is not a successful validation result, even if HTTP is 200.")
        print("[ACTION] Give THYNK the logId from the response for backend investigation.")
        return 5

    if response.ok:
        print("[PASS] Validate endpoint returned 2xx.")
        print("[NOTE] Inspect response success/code/message to confirm validation completed.")
        return 0

    print("[FAIL] Validate endpoint returned non-2xx.")
    return 4


def main():
    parser = argparse.ArgumentParser(description="Test UAE THYNK staging endpoints.")
    parser.add_argument("--check", action="store_true", help="DNS/TLS connectivity probe.")
    parser.add_argument("--login", action="store_true", help="Test login only.")
    parser.add_argument("--validate", action="store_true", help="Login then validate a claim.")
    parser.add_argument("--claim", default="uae_claim.json", help="Path to UAE claim JSON.")
    parser.add_argument(
        "--no-query-params",
        action="store_true",
        help="Send validate request without query parameters."
    )
    parser.add_argument(
        "--use-existing-token",
        action="store_true",
        help="Use THYNK_UAE_TOKEN from .env instead of logging in."
    )
    args = parser.parse_args()

    if not (args.check or args.login or args.validate):
        parser.print_help()
        return 1

    if args.check:
        return 0 if check_connectivity() else 2

    with requests.Session() as session:
        session.headers.update({"User-Agent": "THYNK-UAE-Endpoint-Tester/1.0"})

        if args.login:
            return 0 if login(session) else 4

        if args.validate:
            token = EXISTING_TOKEN if args.use_existing_token else None
            if token:
                print("[INFO] Using token from environment; value hidden.")
            else:
                token = login(session)

            if not token:
                print("[FAIL] Cannot call validate without a bearer token.")
                return 4

            return validate(
                session,
                token,
                args.claim,
                include_params=not args.no_query_params
            )

    return 0


if __name__ == "__main__":
    sys.exit(main())
