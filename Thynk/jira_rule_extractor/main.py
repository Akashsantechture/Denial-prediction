
import os
import json
import time
import requests
import pandas as pd

from pathlib import Path
from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth

load_dotenv()

# ---------------- CONFIGURATION ----------------

JIRA_URL = os.getenv("JIRA_URL").rstrip("/")
JIRA_EMAIL = os.getenv("JIRA_EMAIL")
JIRA_API_TOKEN = os.getenv("JIRA_API_TOKEN")

PROJECT_KEY = os.getenv("JIRA_PROJECT_KEY", "RULE")
STATUS = os.getenv("JIRA_STATUS", "Closed")

OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(exist_ok=True)

SEARCH_URL = f"{JIRA_URL}/rest/api/3/search/jql"
FIELDS_URL = f"{JIRA_URL}/rest/api/3/field"

SESSION = requests.Session()
SESSION.auth = HTTPBasicAuth(JIRA_EMAIL, JIRA_API_TOKEN)
SESSION.headers.update({
    "Accept": "application/json",
    "Content-Type": "application/json"
})


# ---------------- API REQUEST ----------------

def api_get(url):
    response = SESSION.get(url, timeout=60)
    response.raise_for_status()
    return response.json()


def api_post(url, payload):
    for attempt in range(5):
        response = SESSION.post(
            url,
            json=payload,
            timeout=120
        )

        if response.status_code == 429:
            wait = int(response.headers.get("Retry-After", 5))
            print(f"Rate limited. Waiting {wait}s...")
            time.sleep(wait)
            continue

        response.raise_for_status()
        return response.json()

    raise RuntimeError("Maximum retries exceeded")


# ---------------- FIELD MAPPING ----------------

def extract_field_mapping():

    print("\nFetching Jira field definitions...")

    fields = api_get(FIELDS_URL)

    mapping = {}

    for field in fields:
        mapping[field["id"]] = field.get("name", field["id"])

    output_file = OUTPUT_DIR / "jira_field_mapping.json"

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(mapping, f, indent=4, ensure_ascii=False)

    print(f"Total available fields: {len(mapping)}")

    for field_id, field_name in mapping.items():
        if any(word in field_name.lower() for word in [
            "medical",
            "technical",
            "environment",
            "documentation"
        ]):
            print(f"{field_name} -> {field_id}")

    return mapping


# ---------------- TICKET EXTRACTION ----------------

def extract_closed_tickets():

    jql = (
        f'project = "{PROJECT_KEY}" '
        f'AND status = "{STATUS}" '
        f'ORDER BY created DESC'
    )

    print("\nJQL:", jql)

    all_issues = []
    next_page_token = None

    while True:

        payload = {
            "jql": jql,
            "maxResults": 100,
            "fields": ["*all"]
        }

        if next_page_token:
            payload["nextPageToken"] = next_page_token

        data = api_post(SEARCH_URL, payload)

        issues = data.get("issues", [])

        all_issues.extend(issues)

        print(
            f"Retrieved {len(issues)} issues | "
            f"Total: {len(all_issues)}"
        )

        next_page_token = data.get("nextPageToken")

        if not next_page_token:
            break

    return all_issues


# ---------------- EXPORT ----------------

def export_results(issues, field_mapping):

    json_path = OUTPUT_DIR / "jira_closed_rules.json"

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(issues, f, indent=4, ensure_ascii=False)

    rows = []

    for issue in issues:

        fields = issue.get("fields", {})

        row = {
            "issue_id": issue.get("id"),
            "issue_key": issue.get("key"),
            "summary": fields.get("summary"),
            "status": (
                fields.get("status") or {}
            ).get("name"),
            "resolution": (
                fields.get("resolution") or {}
            ).get("name"),
            "created": fields.get("created"),
            "updated": fields.get("updated"),
        }

        # Include every returned field using
        # its Jira display name.

        for field_id, value in fields.items():

            field_name = field_mapping.get(
                field_id, field_id
            )

            row[field_name] = json.dumps(
                value,
                ensure_ascii=False
            ) if isinstance(value, (dict, list)) else value

        rows.append(row)

    df = pd.DataFrame(rows)

    csv_path = OUTPUT_DIR / "jira_closed_rules.csv"

    df.to_csv(csv_path, index=False, encoding="utf-8-sig")

    print("\n========== EXTRACTION COMPLETE ==========")
    print("Total closed tickets:", len(issues))
    print("JSON:", json_path)
    print("CSV:", csv_path)
    print("=========================================")


# ---------------- MAIN ----------------

if __name__ == "__main__":

    if not all([JIRA_URL, JIRA_EMAIL, JIRA_API_TOKEN]):
        raise ValueError("Missing Jira credentials in .env")

    field_mapping = extract_field_mapping()

    issues = extract_closed_tickets()

    export_results(issues, field_mapping)
