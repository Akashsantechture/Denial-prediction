
# import json
# from collections import Counter

# FILE_PATH = "output/jira_closed_rules.json"

# FIELDS = {
#     "customfield_10033": "Medical Documentation",
#     "customfield_10035": "Technical Documentation",
#     "environment": "Environment",
#     "description": "Description"
# }

# with open(FILE_PATH, "r", encoding="utf-8") as f:
#     tickets = json.load(f)


# def has_value(value):
#     if value is None:
#         return False

#     if isinstance(value, str):
#         return bool(value.strip())

#     if isinstance(value, (dict, list)):
#         return bool(value)

#     return True


# print("\n========== JIRA FIELD PROFILE ==========")
# print("Total tickets:", len(tickets))

# for field_id, field_name in FIELDS.items():

#     populated = []
#     empty = 0

#     for ticket in tickets:
#         fields = ticket.get("fields", {})
#         value = fields.get(field_id)

#         if has_value(value):
#             populated.append(ticket.get("key"))
#         else:
#             empty += 1

#     print(f"\n{field_name}")
#     print("Field ID:", field_id)
#     print("Populated:", len(populated))
#     print("Empty:", empty)

#     print("Sample populated tickets:", populated[:10])

# print("\n========== DESCRIPTION STRUCTURE ==========")

# description_types = Counter()

# for ticket in tickets:
#     description = ticket.get("fields", {}).get("description")

#     if description is None:
#         description_types["NULL"] += 1
#     elif isinstance(description, dict):
#         description_types[description.get("type", "UNKNOWN")] += 1
#     else:
#         description_types[type(description).__name__] += 1

# print(description_types)



# import json
# from collections import Counter

# INPUT_FILE = "output/jira_closed_rules.json"

# FIELD_ID = "customfield_10033"

# def extract_text(value):
#     """Extract readable text from Jira ADF or ordinary values."""
#     if value is None:
#         return ""

#     if isinstance(value, str):
#         return value.strip()

#     if isinstance(value, list):
#         return "\n".join(
#             filter(None, (extract_text(item) for item in value))
#         )

#     if isinstance(value, dict):
#         if "errorMessage" in value:
#             return ""

#         if value.get("type") == "text":
#             return value.get("text", "").strip()

#         if value.get("type") == "hardBreak":
#             return "\n"

#         return extract_text(value.get("content", []))

#     return str(value).strip()


# with open(INPUT_FILE, "r", encoding="utf-8") as f:
#     tickets = json.load(f)

# stats = Counter()
# populated_tickets = []
# empty_tickets = []
# error_tickets = []

# for ticket in tickets:
#     key = ticket.get("key")
#     fields = ticket.get("fields", {})
#     value = fields.get(FIELD_ID)

#     if value is None:
#         stats["NULL"] += 1
#         empty_tickets.append(key)
#         continue

#     if isinstance(value, dict) and "errorMessage" in value:
#         stats["ERROR_OBJECT"] += 1
#         error_tickets.append(key)
#         continue

#     text = extract_text(value)

#     if not text:
#         stats["NO_EXTRACTABLE_TEXT"] += 1
#         empty_tickets.append(key)
#         continue

#     stats["HAS_TEXT"] += 1

#     populated_tickets.append({
#         "key": key,
#         "summary": fields.get("summary"),
#         "value_type": type(value).__name__,
#         "content_length": len(text),
#         "medical_documentation": text
#     })

# print("\nMEDICAL DOCUMENTATION AUDIT")
# print("=" * 55)
# print("Total tickets:", len(tickets))

# for category, count in stats.items():
#     print(f"{category}: {count}")

# print("\nSample populated tickets:")
# for ticket in populated_tickets[:10]:
#     print(
#         ticket["key"],
#         "|",
#         ticket["summary"],
#         "|",
#         ticket["content_length"],
#         "characters"
#     )

# with open("output/medical_documentation_audit.json",
#           "w", encoding="utf-8") as f:
#     json.dump(populated_tickets, f, indent=2, ensure_ascii=False)

# with open("output/medical_documentation_empty.json",
#           "w", encoding="utf-8") as f:
#     json.dump(empty_tickets, f, indent=2, ensure_ascii=False)

# print("\nSaved:")
# print("output/medical_documentation_audit.json")
# print("output/medical_documentation_empty.json")



import json
import re
from collections import Counter

INPUT_FILE = "output/medical_documentation_audit.json"

with open(INPUT_FILE, "r", encoding="utf-8") as f:
    records = json.load(f)

lengths = [r["content_length"] for r in records]

print("=" * 60)
print("MEDICAL DOCUMENTATION CONTENT PROFILE")
print("=" * 60)

print("Total records:", len(records))
print("Minimum length:", min(lengths))
print("Maximum length:", max(lengths))
print("Average length:", round(sum(lengths) / len(lengths), 2))

length_buckets = {
    "1-100": 0,
    "101-250": 0,
    "251-500": 0,
    "501-1000": 0,
    "1001+": 0
}

for length in lengths:
    if length <= 100:
        length_buckets["1-100"] += 1
    elif length <= 250:
        length_buckets["101-250"] += 1
    elif length <= 500:
        length_buckets["251-500"] += 1
    elif length <= 1000:
        length_buckets["501-1000"] += 1
    else:
        length_buckets["1001+"] += 1

print("\nCONTENT LENGTH DISTRIBUTION")
for bucket, count in length_buckets.items():
    print(f"{bucket}: {count}")

# Frequent words for initial terminology exploration
stopwords = {
    "the", "and", "for", "with", "from", "this", "that",
    "are", "was", "were", "has", "have", "not", "only",
    "all", "any", "can", "should", "must", "into", "its",
    "their", "which", "who", "when", "where", "under",
    "rule", "medical", "documentation"
}

word_counts = Counter()

for record in records:
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9_-]{2,}", 
                       record["medical_documentation"].lower())
    word_counts.update(w for w in words if w not in stopwords)

print("\nTOP 40 TERMS")
for word, count in word_counts.most_common(40):
    print(f"{word}: {count}")

print("\nSAMPLE LONGER DOCUMENTATION")
for record in sorted(
    records,
    key=lambda r: r["content_length"],
    reverse=True
)[:10]:
    print("\n", record["key"], "|", record["summary"])
    print(record["medical_documentation"])

