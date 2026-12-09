
import json

FILE_PATH = "output/jira_closed_rules.json"

TARGET_KEY = "RULE-2052"

TARGET_FIELDS = {
    "customfield_10033": "Medical Documentation",
    "customfield_10035": "Technical Documentation",
    "environment": "Environment",
    "description": "Description"
}

with open(FILE_PATH, "r", encoding="utf-8") as f:
    tickets = json.load(f)

ticket = next(
    (t for t in tickets if t.get("key") == TARGET_KEY),
    None
)

if not ticket:
    print("Ticket not found:", TARGET_KEY)
    raise SystemExit(1)

fields = ticket.get("fields", {})

print("\nTICKET:", TARGET_KEY)

for field_id, field_name in TARGET_FIELDS.items():

    value = fields.get(field_id)

    print("\n" + "=" * 60)
    print("FIELD:", field_name)
    print("FIELD ID:", field_id)
    print("VALUE TYPE:", type(value).__name__)
    print("VALUE:")

    print(json.dumps(
        value,
        indent=4,
        ensure_ascii=False
    ))

    if field_id not in fields:
        print("FIELD NOT RETURNED BY API")
