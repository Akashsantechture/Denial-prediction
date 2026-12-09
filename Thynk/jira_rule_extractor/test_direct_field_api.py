
import os
import json
import requests

from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth

load_dotenv()

BASE_URL = os.getenv("JIRA_URL").rstrip("/")
EMAIL = os.getenv("JIRA_EMAIL")
TOKEN = os.getenv("JIRA_API_TOKEN")

ISSUE_KEY = "RULE-2051"

url = f"{BASE_URL}/rest/api/3/issue/{ISSUE_KEY}"

params = {
    "fields": (
        "summary,"
        "description,"
        "environment,"
        "customfield_10033,"
        "customfield_10035"
    )
}

response = requests.get(
    url,
    params=params,
    auth=HTTPBasicAuth(EMAIL, TOKEN),
    headers={"Accept": "application/json"},
    timeout=60
)

print("HTTP STATUS:", response.status_code)

response.raise_for_status()

data = response.json()
fields = data.get("fields", {})

for field_id in [
    "summary",
    "customfield_10033",
    "customfield_10035",
    "environment",
    "description"
]:

    print("\n" + "=" * 70)
    print("FIELD:", field_id)

    value = fields.get(field_id)

    print("TYPE:", type(value).__name__)
    print("CONTENT:")

    print(json.dumps(
        value,
        indent=4,
        ensure_ascii=False
    ))
