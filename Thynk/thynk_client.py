
# import os
# import requests
# from dotenv import load_dotenv

# load_dotenv()

# BASE_URL = "https://stage-thynk2-api.santechture.com/thynk-gateway"

# LOGIN_URL = f"{BASE_URL}/auth-service/auth/login-by-key"

# VALIDATE_URL = (
#     f"{BASE_URL}/integration-service/api/v1/services/validate"
# )

# def login():
#     payload = {
#         "username": os.getenv("THYNK_USERNAME"),
#         "companyKey": os.getenv("THYNK_COMPANY_KEY")
#     }

#     response = requests.post(
#         LOGIN_URL,
#         json=payload,
#         timeout=30
#     )

#     print("Login status:", response.status_code)
#     response.raise_for_status()

#     result = response.json()
#     # print("Login response:", result)

#     # Check the response structure before extracting token.
#     print("Login response keys:", list(result.keys()))

#     token = result["data"]["auth"]["token"]
    

#     print("Authentication successful!")
#     return token


# import json
# from pathlib import Path

# def validate_claim(token, claim_payload):

#     params = {
#         "name": "KSA_TEST_CLAIM",
#         "type": "CHI",
#         "handleType": "API",
#         "validationType": "SUBMISSION",
#         "resubmission": "false",
#         "actions": "false",
#         "showDenialCode": "true",
#         "ShowOnlyRulesWithDenialCode": "false"
#     }

#     headers = {
#         "Authorization": f"Bearer {token}",
#         "Content-Type": "application/json"
#     }

#     response = requests.post(
#         VALIDATE_URL,
#         params=params,
#         headers=headers,
#         json=claim_payload,
#         timeout=120
#     )

#     print("Validate status:", response.status_code)

#     try:
#         result = response.json()
#     except ValueError:
#         print("Non-JSON response:", response.text[:2000])
#         response.raise_for_status()
#         return None

#     if not response.ok:
#         print(json.dumps(result, indent=4))
#         response.raise_for_status()

#     print("\nTHYNK VALIDATION RESPONSE")
#     print(json.dumps(result, indent=4))

#     return result



# if __name__ == "__main__":
#     token = login()
#     print("Token received:", bool(token))
#     with open("Thynk/test_claim.json", "r") as f:
#         claim_payload = json.load(f)

#     result = validate_claim(token, claim_payload)

#     print("\nClaim validation completed!")

#----------------------------------------------------------------------------------------------------------------------------------------



import os
import json
import requests

from pathlib import Path
from dotenv import load_dotenv


# ============================================================
# CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR.parent / ".env")

BASE_URL = (
    "https://stage-thynk2-api.santechture.com/thynk-gateway"
)

LOGIN_URL = f"{BASE_URL}/auth-service/auth/login-by-key"

VALIDATE_URL = (
    f"{BASE_URL}/integration-service/api/v1/services/validate"
)

CLAIM_FILE = BASE_DIR / "test_claim.json"
RESPONSE_FILE = BASE_DIR / "thynk_response.json"

# Optional: configure only after confirming the correct
# facilityId with the THYNK team.
CONFIGURED_FACILITY_ID = os.getenv("THYNK_FACILITY_ID")


# ============================================================
# HTTP SESSION
# ============================================================

session = requests.Session()

session.headers.update({
    "Content-Type": "application/json"
})


# ============================================================
# LOGIN
# ============================================================

def login():

    username = os.getenv("THYNK_USERNAME")
    company_key = os.getenv("THYNK_COMPANY_KEY")

    if not username or not company_key:
        raise ValueError(
            "THYNK_USERNAME or THYNK_COMPANY_KEY missing in .env"
        )

    payload = {
        "username": username,
        "companyKey": company_key
    }

    try:
        response = session.post(
            LOGIN_URL,
            json=payload,
            timeout=30
        )

        print(f"\n[LOGIN] HTTP Status: {response.status_code}")

        response.raise_for_status()

        result = response.json()

        if result.get("code") != 1:
            raise RuntimeError(
                f"THYNK authentication failed: "
                f"{result.get('message')}"
            )

        auth = result.get("data", {}).get("auth", {})
        token = auth.get("token")

        if not token:
            raise RuntimeError(
                "Authentication succeeded but no token was returned."
            )

        print("[LOGIN] Authentication successful!")

        # Display account and facility information.
        user = result.get("data", {}).get("user", {})

        print(f"[ACCOUNT] Company: {user.get('company_name')}")

        subscriptions = user.get("subscriptions", [])

        print("\n[SUBSCRIPTIONS] Available facilities:")

        for subscription in subscriptions:

            print(
                f"\nPackage: {subscription.get('package_name')}"
            )

            for facility in subscription.get("facilities", []):

                print(
                    f"  Code: {facility.get('facilityCode')} | "
                    f"Name: {facility.get('facilityName')} | "
                    f"Facility ID: {facility.get('facilityId')}"
                )

        return token, subscriptions

    except requests.RequestException as error:
        raise RuntimeError(
            f"Login request failed: {error}"
        ) from error


# ============================================================
# FACILITY VALIDATION
# ============================================================

def get_encounter(claim):

    encounter = claim.get("encounter")

    if isinstance(encounter, list):
        return encounter[0] if encounter else {}

    return encounter if isinstance(encounter, dict) else {}


def check_facilities(payload, subscriptions):

    claims = payload.get("claims", [])

    if not isinstance(claims, list) or not claims:
        raise ValueError(
            "Invalid payload: claims must be a non-empty array."
        )

    available_facilities = {}

    for subscription in subscriptions:

        for facility in subscription.get("facilities", []):

            facility_id = facility.get("facilityId")
            facility_code = facility.get("facilityCode")

            if facility_id is not None:
                available_facilities[str(facility_id)] = facility

            if facility_code:
                available_facilities[str(facility_code)] = facility

    print("\n[FACILITY CHECK]")

    for claim in claims:

        encounter = get_encounter(claim)

        facility_id = encounter.get("facilityId")

        # Allow optional configuration through .env.
        if not facility_id and CONFIGURED_FACILITY_ID:

            encounter["facilityId"] = CONFIGURED_FACILITY_ID
            facility_id = CONFIGURED_FACILITY_ID

            print(
                f"[INFO] Configured facility ID: {facility_id}"
            )

        if not facility_id:

            print(
                f"[ERROR] Claim {claim.get('id')} "
                "has no facilityId."
            )

            print("Available facilities:")

            for facility in available_facilities.values():

                print(
                    f"  {facility.get('facilityCode')} - "
                    f"{facility.get('facilityName')} "
                    f"(ID: {facility.get('facilityId')})"
                )

            raise ValueError(
                "Missing facilityId. Configure the correct "
                "THYNK facility ID in .env."
            )

        if str(facility_id) not in available_facilities:

            raise ValueError(
                f"Facility '{facility_id}' is not listed "
                "in your account subscriptions. "
                "Check the correct facility ID with THYNK."
            )

        facility = available_facilities[str(facility_id)]

        print(
            f"[SUCCESS] Claim: {claim.get('id')} | "
            f"Facility: {facility.get('facilityName')}"
        )

    return payload


# ============================================================
# VALIDATE CLAIM
# ============================================================

def validate_claim(token, payload):

    params = {
        "name": "KSA_TEST_CLAIM",
        "type": "CHI",
        "handleType": "API",
        "validationType": "SUBMISSION",
        "resubmission": "false",
        "actions": "false",
        "showDenialCode": "true",
        "ShowOnlyRulesWithDenialCode": "false"
    }

    headers = {
        "Authorization": f"Bearer {token}"
    }

    print("\n[VALIDATE] Submitting claim to THYNK...")

    try:

        response = session.post(
            VALIDATE_URL,
            params=params,
            headers=headers,
            json=payload,
            timeout=120
        )

        print(
            f"[VALIDATE] HTTP Status: {response.status_code}"
        )

        try:
            result = response.json()

        except ValueError:

            print("[ERROR] API returned a non-JSON response.")
            print(response.text[:2000])

            return None

        if not response.ok:

            print("\n[VALIDATION FAILED]")

            print(
                json.dumps(
                    result,
                    indent=4,
                    ensure_ascii=False
                )
            )

            return None

        print("\n[VALIDATION SUCCESSFUL]")

        with open(
            RESPONSE_FILE,
            "w",
            encoding="utf-8"
        ) as file:

            json.dump(
                result,
                file,
                indent=4,
                ensure_ascii=False
            )

        print(f"[OUTPUT] Response saved: {RESPONSE_FILE}")

        return result

    except requests.Timeout:

        print("[ERROR] THYNK API request timed out.")
        return None

    except requests.RequestException as error:

        print(f"[ERROR] Request failed: {error}")
        return None


# ============================================================
# MAIN
# ============================================================

def main():

    print("=" * 55)
    print("THYNK API CLIENT")
    print("=" * 55)

    # 1. Authenticate
    token, subscriptions = login()

    # 2. Load claim payload
    if not CLAIM_FILE.exists():
        raise FileNotFoundError(
            f"Claim JSON not found: {CLAIM_FILE}"
        )

    with open(
        CLAIM_FILE,
        "r",
        encoding="utf-8"
    ) as file:

        payload = json.load(file)

    # 3. Validate payload structure
    if "header" not in payload:
        raise ValueError("Missing header in claim payload.")

    if not payload["header"].get("receiverId"):
        raise ValueError("Missing header.receiverId.")

    # 4. Check facility subscription
    payload = check_facilities(
        payload,
        subscriptions
    )

    # 5. Submit claim
    result = validate_claim(
        token,
        payload
    )

    if result is not None:
        print("\n[COMPLETE] THYNK validation finished.")

    else:
        print("\n[COMPLETE] Validation was unsuccessful.")


if __name__ == "__main__":

    try:
        main()

    except (ValueError, RuntimeError, FileNotFoundError) as error:

        print(f"\n[ERROR] {error}")

    except requests.RequestException as error:

        print(f"\n[NETWORK ERROR] {error}")
