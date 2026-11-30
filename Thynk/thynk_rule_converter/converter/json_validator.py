REQUIRED_TOP_LEVEL = [
    "rule_id", "rule_name", "package_name", "rule_level", "severity",
    "rule_description", "conditions", "condition_summary",
    "trigger_explanation", "outcome", "dependencies",
    "extraction_quality", "source"
]


def validate_rule(record):
    errors = []

    if not isinstance(record, dict):
        return ["Rule output is not a JSON object."]

    for key in REQUIRED_TOP_LEVEL:
        if key not in record:
            errors.append(f"Missing top-level field: {key}")

    if record.get("rule_level") not in {
        "Activity", "Claim", "Diagnosis", "Patient", "Unknown"
    }:
        errors.append("Invalid rule_level.")

    conditions = record.get("conditions")
    if not isinstance(conditions, dict):
        errors.append("conditions must be an object.")
    elif not isinstance(conditions.get("groups"), list):
        errors.append("conditions.groups must be an array.")

    outcome = record.get("outcome")
    if not isinstance(outcome, dict):
        errors.append("outcome must be an object.")
    else:
        if outcome.get("target") not in {
            "Activity", "Claim", "Diagnosis", "Patient", "Unknown"
        }:
            errors.append("Invalid outcome.target.")

    dependencies = record.get("dependencies")
    if not isinstance(dependencies, dict):
        errors.append("dependencies must be an object.")
    elif not isinstance(dependencies.get("code_groups"), list):
        errors.append("dependencies.code_groups must be an array.")

    quality = record.get("extraction_quality")
    if not isinstance(quality, dict):
        errors.append("extraction_quality must be an object.")
    else:
        if not isinstance(quality.get("requires_review"), bool):
            errors.append("extraction_quality.requires_review must be boolean.")
        if not isinstance(quality.get("review_reasons"), list):
            errors.append("extraction_quality.review_reasons must be an array.")

    return errors
