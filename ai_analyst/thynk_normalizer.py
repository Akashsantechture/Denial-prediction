def normalize_response(region: str, claim_id: str, raw):
    if not isinstance(raw, dict):
        return {"region": region, "status": "invalid_response", "claim_id": str(claim_id),
                "rule_count": 0, "rules": [], "error": {"message": "Non-object response"},
                "raw_response": raw}

    items = raw.get("data") if isinstance(raw.get("data"), list) else []
    code = raw.get("code")
    if code == -2002:
        status = "authentication_error"
    elif code == -2000:
        status = "provider_error"
    elif code == 1 or raw.get("success") is True:
        status = "success"
    else:
        status = "unknown"

    rules = []
    for x in items:
        if not isinstance(x, dict):
            continue
        rules.append({
            "rule_id": x.get("ruleId") or x.get("rule_id"),
            "severity": x.get("severity"),
            "short_message": x.get("shortMessage") or x.get("short_message"),
            "long_message": x.get("longMessage") or x.get("long_message"),
            "object_type": x.get("objectType") or x.get("object_type"),
            "object_id": x.get("objectId") or x.get("object_id"),
            "activity_type": x.get("activityType") or x.get("activity_type"),
            "code": x.get("code"),
            "package_name": x.get("packageName") or x.get("package_name"),
            "denial_codes": x.get("denialCodes") or x.get("denial_codes"),
            "reference_links": x.get("referenceLinks") or [],
            "code_descriptions": x.get("codeDescriptions") or [],
            "raw": x,
        })

    return {
        "region": region,
        "provider": "thynk",
        "source": "live_api",
        "status": status,
        "claim_id": str(claim_id),
        "rule_count": len(rules),
        "rules": rules,
        "error": None if status == "success" else {
            "code": code, "message": raw.get("message"),
            "log_id": raw.get("logId")
        },
        "provider_code": code,
        "provider_message": raw.get("message"),
        "provider_log_id": raw.get("logId"),
        "raw_response": raw,
    }
