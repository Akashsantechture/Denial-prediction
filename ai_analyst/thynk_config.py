import os

def region_config(region: str) -> dict:
    region = region.lower()
    if region == "uae":
        return {
            "base_url": os.getenv("THYNK_UAE_BASE_URL", "https://stage-thynk-api.santechture.com"),
            "login_path": os.getenv("THYNK_UAE_LOGIN_PATH", "/integration/services/auth/login"),
            "validate_path": os.getenv("THYNK_UAE_VALIDATE_PATH", "/pubintegration/services/validate/claim"),
            "username": os.getenv("THYNK_UAE_USERNAME", ""),
            "company_key": os.getenv("THYNK_UAE_COMPANY_KEY", ""),
            "token_ttl_seconds": int(os.getenv("THYNK_UAE_TOKEN_TTL_SECONDS") or "0") or None,
            "params": {
                "name": os.getenv("THYNK_UAE_VALIDATE_NAME", "ML-CLAIM"),
                "type": os.getenv("THYNK_UAE_VALIDATE_TYPE", "DOH"),
                "validationType": os.getenv("THYNK_UAE_VALIDATION_TYPE", "Submission"),
                "handleType": os.getenv("THYNK_UAE_HANDLE_TYPE", "API"),
            },
        }
    if region == "ksa":
        return {
            "base_url": os.getenv("THYNK_KSA_BASE_URL", "https://stage-thynk2-api.santechture.com/thynk-gateway"),
            "login_path": os.getenv("THYNK_KSA_LOGIN_PATH", "/auth-service/auth/login-by-key"),
            "validate_path": os.getenv("THYNK_KSA_VALIDATE_PATH", "/integration-service/api/v1/services/validate"),
            "username": os.getenv("THYNK_KSA_USERNAME", ""),
            "company_key": os.getenv("THYNK_KSA_COMPANY_KEY", ""),
            "token_ttl_seconds": int(os.getenv("THYNK_KSA_TOKEN_TTL_SECONDS", str(7 * 86400))),
            "params": {
                "name": os.getenv("THYNK_KSA_VALIDATE_NAME", "ML-CLAIM"),
                "type": os.getenv("THYNK_KSA_VALIDATE_TYPE", "CHI"),
                "validationType": os.getenv("THYNK_KSA_VALIDATION_TYPE", "SUBMISSION"),
                "resubmission": os.getenv("THYNK_KSA_RESUBMISSION", "false"),
                "actions": os.getenv("THYNK_KSA_ACTIONS", "false"),
                "showDenialCode": os.getenv("THYNK_KSA_SHOW_DENIAL_CODE", "true"),
                "ShowOnlyRulesWithDenialCode": os.getenv("THYNK_KSA_ONLY_RULES_WITH_DENIAL_CODE", "false"),
            },
        }
    raise ValueError("region must be 'uae' or 'ksa'")
