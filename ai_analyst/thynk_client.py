"""
ai_analyst/thynk_client.py
--------------------------
Bridge between the ThynkClient (live API) and the format
expected by analyst_service.py / the AI analyst.

Public function:
    validate(claim_intelligence, region) → same shape as thynk_lookup.find()
    or None on any failure.

The ThynkClient normalizer returns snake_case rules[].
The analyst expects the same camelCase shape as thynk_lookup._normalise().
This module converts between the two and handles all errors silently.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

from dotenv import load_dotenv

# Load ai_analyst/.env so credentials are available
_BASE_DIR = Path(__file__).resolve().parent
load_dotenv(dotenv_path=_BASE_DIR / ".env", override=True)

from .thynk_client_base import ThynkClient
from .thynk_lookup import _normalise, _SEVERITY_ORDER

logger = logging.getLogger(__name__)

# Per-region client instances — separate token caches, no cross-region interference
_clients: Dict[str, Any] = {}
_clients_lock = __import__('threading').Lock()


def _get_client(region: str) -> ThynkClient:
    with _clients_lock:
        if region not in _clients:
            _clients[region] = ThynkClient(timeout=30, refresh_buffer_seconds=60)
        return _clients[region]


def clear_token_cache(region: str = None) -> None:
    """Force clear cached tokens. Call if tokens have expired unexpectedly."""
    with _clients_lock:
        targets = [region] if region else list(_clients.keys())
        for r in targets:
            if r in _clients:
                _clients[r].tokens.clear()
                print(f"[ThynkClient] Token cache cleared for region: {r.upper()}")


def _fmt_dt(value: Any, with_time: bool = True) -> Optional[str]:
    """
    Return a date in Thynk's format ("DD/MM/YYYY HH:MM", or "DD/MM/YYYY"
    when with_time is False). Accepts that format already, or ISO
    "YYYY-MM-DD[ HH:MM[:SS]]". Returns None for empty or unreadable values.
    """
    if not value:
        return None
    from datetime import datetime as _dt
    text = str(value).strip()
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            parsed = _dt.strptime(text, fmt)
        except ValueError:
            continue
        return parsed.strftime("%d/%m/%Y %H:%M" if with_time else "%d/%m/%Y")
    logger.warning("[ThynkPayload] Unrecognised date format: %r", text)
    return None


def _uae_regulator(claim: Dict[str, Any]) -> Optional[str]:
    """
    UAE regulator for the Thynk 'type' parameter: the claim's 'regulator'
    field if set, else DHA for Dubai licences (DHA-...). None keeps the
    configured default (THYNK_UAE_VALIDATE_TYPE, DOH).
    """
    regulator = str(claim.get("regulator") or "").strip().upper()
    if regulator in ("DHA", "DOH"):
        return regulator
    licence = str(claim.get("provider_id") or claim.get("facility_id") or "").upper()
    if licence.startswith("DHA-"):
        return "DHA"
    return None


def _build_thynk_payload(claim_intelligence: Dict[str, Any], region: str) -> Dict[str, Any]:
    """
    Map internal claim intelligence to the Thynk API payload format.
    """
    claim = claim_intelligence.get("claim", claim_intelligence)

    line_items = claim.get("activities") or claim.get("services") or []
    claim_id   = str(claim.get("claim_id") or "")

    print(f"[ThynkPayload] region={region} claim_id={claim_id} line_items={len(line_items)}")
    if line_items:
        print(f"[ThynkPayload] first item keys={list(line_items[0].keys())}")

    from datetime import datetime as _dt
    _now = _dt.now().strftime("%d/%m/%Y %H:%M")

    if region == "ksa":
        # ── KSA payload — confirmed schema from ksathynkpayload.json ──────
        # Uses claims[].activity[] (NOT items[])
        # Diagnosis uses {type, code, id} format
        # Patient is a nested object with genderId (int)

        seen_dx_ksa = set()
        ksa_diagnoses = []
        for item in line_items:
            for dx in item.get("diagnoses", []):
                code = dx.get("diagnosis_code", "")
                if code and code not in seen_dx_ksa:
                    seen_dx_ksa.add(code)
                    dtype = dx.get("diagnosis_type", "Principal")
                    dtype = "Principal" if dtype.lower() in ("primary", "principal") else "Secondary"
                    ksa_diagnoses.append({
                        "type": dtype,
                        "code": code,
                        "id":   f"C{len(ksa_diagnoses)+1}",
                    })

        ksa_activities = []
        for idx_a, item in enumerate(line_items, 1):
            g = float(item.get("service_gross") or item.get("activity_gross") or 0.0)
            n = float(item.get("service_net") or item.get("activity_net") or g)
            ksa_activities.append({
                "id":                   str(idx_a),
                "activityId":           f"ACT-{claim_id}-{idx_a}",
                "idCaller":             idx_a,
                "start":                claim.get("encounter_start") or _now,
                "type":                 item.get("service_type") or item.get("activity_type") or 21,
                "code":                 item.get("service_code") or item.get("activity_code", ""),
                "quantity":             item.get("service_quantity") or item.get("activity_quantity") or 1,
                "list":                 g,
                "gross":                g,
                "net":                  n,
                "patientShare":         0.0,
                "providerNet":          n,
                "paymentAmount":        0.0,
                "copayment":            0.0,
                "deductible":           0.0,
                "clinician":            item.get("clinician_id") or claim.get("clinician_id") or "UNSPECIFIED",
                "orderingClinician":    item.get("clinician_id") or claim.get("clinician_id") or "UNSPECIFIED",
                "priorAuthorizationId": None,
                "denialCode":           None,
                "manualPrices":         False,
                "providerType":         3,
                "providerCode":         item.get("service_code") or item.get("activity_code", ""),
                "providerPatientShare": 0.0,
            })

        gender_str = str(claim.get("gender", "")).upper()
        gender_id  = 1 if gender_str in ("MALE", "M") else 2 if gender_str in ("FEMALE", "F") else 9

        return {
            "header": {
                "receiverId": claim.get("payer_id") or claim.get("receiver_id") or "UNSPECIFIED",
            },
            "claims": [{
                "id":           claim_id,
                "episodeId":    claim_id,
                "memberId":     claim.get("member_id") or "UNSPECIFIED",
                "payerId":      claim.get("payer_id") or "UNSPECIFIED",
                "providerId":   claim.get("provider_id") or "UNSPECIFIED",
                "gross":        float(claim.get("claim_gross") or 0.0),
                "patientShare": 0.0,
                "net":          float(claim.get("claim_net") or 0.0),
                "patient": {
                    "idCaller":       None,
                    "patientName":    "UNSPECIFIED",
                    "patientSurname": "UNSPECIFIED",
                    "genderId":       gender_id,
                    "passportId":     None,
                    "drivingLicense": None,
                    "dateOfBirth":    claim.get("date_of_birth") or "01/01/1990 00:00",
                    "emirateTypes":   None,
                    "patientInsurance": {
                        "idCaller":           None,
                        "planName":           claim.get("policy_name") or claim.get("payer_name") or None,
                        "networkName":        claim.get("network") or None,
                        "networkId":          None,
                        "startDate":          None,
                        "endDate":            None,
                        "grossPremium":       0,
                        "policyHolderTypeId": None,
                        "isExpired":          None,
                        "policyNumber":       None,
                        "verified":           None,
                        "admissionType":      None,
                        "isPending":          None,
                        "maternity":          None,
                        "dental":             "0",
                        "optical":            "0",
                        "relationTo":         None,
                        "insuranceLisence":   None,
                        "packageName":        None,
                    },
                },
                "encounter": {
                    "type":      1,
                    "patientId": claim.get("patient_id") or None,
                    "start":     claim.get("encounter_start") or _now,
                    "end":       claim.get("encounter_end") or _now,
                    "startType": 99,
                    "endType":   1,
                },
                "diagnosis": ksa_diagnoses,
                "activity":  ksa_activities,
            }],
        }

    # ── UAE payload — confirmed schema ────────────────────────────────
    # Real values are used when the claim carries them; the old placeholders
    # (current time, 0.0, empty string) are only fallbacks. Unknown values are
    # sent as None (JSON null), as in real Thynk claims, not "".
    enc_start = _fmt_dt(claim.get("encounter_start")) or _now
    enc_end   = _fmt_dt(claim.get("encounter_end")) or enc_start
    emirates_id = claim.get("emirates_id") or None

    # Build Diagnosis array from all unique diagnoses across activities
    seen_dx  = set()
    diagnoses = []
    for item in line_items:
        for dx in item.get("diagnoses", []):
            code = dx.get("diagnosis_code", "")
            if code and code not in seen_dx:
                seen_dx.add(code)
                dtype = dx.get("diagnosis_type", "Principal")
                # Normalise type to match Thynk expected values
                if dtype.lower() in ("primary", "principal"):
                    dtype = "Principal"
                else:
                    dtype = "Secondary"
                diagnoses.append({
                    "Type":   dtype,
                    "Code":   code,
                    "DxInfo": None,
                    "POA":    None,
                })

    # Build Activity array
    activities = []
    for idx, item in enumerate(line_items, 1):
        gross = float(item.get("activity_gross") or item.get("service_gross") or 0.0)
        net = item.get("activity_net", item.get("service_net"))
        net = gross if net is None else float(net)
        activities.append({
            "ID":                   str(item.get("activity_id") or f"{claim_id}||{idx}"),
            "Start":                _fmt_dt(item.get("activity_start")) or enc_start,
            "Type":                 int(item.get("activity_type") or 3),   # 3 = CPT default
            "Code":                 item.get("activity_code") or item.get("service_code", ""),
            "Quantity":             item.get("activity_quantity") or item.get("service_quantity", 1.0),
            "Net":                  net,
            "Gross":                gross,
            "PatientShare":         float(item.get("patient_share") or 0.0),
            "PaymentAmount":        0.0,
            "List":                 gross,
            "Clinician":            item.get("activity_clinician") or claim.get("clinician_id") or None,
            "PriorAuthorizationID": item.get("prior_auth_id") or None,
            "DenialCode":           None,
            "VAT":                  None,
            "VATPercent":           None,
            "Observation":          None,
            "Status":               None,
            "idCaller":             None,
            "orderingClinician":    None,
        })

    return {
        "Header": {
            "ReceiverID": claim.get("receiver_id") or claim.get("payer_id") or "",
        },
        "Claim": {
            "id":            None,
            "submissionId":  claim_id,
            "EpisodeID":     claim_id,
            "MemberID":      claim.get("member_id") or None,
            "PayerID":       claim.get("payer_id") or "",
            "ProviderID":    claim.get("provider_id") or claim.get("facility_id") or None,
            "EmiratesIDNumber": emirates_id,
            "Gross":         float(claim.get("claim_gross") or 0.0),
            "PatientShare":  0.0,
            "Net":           float(claim.get("claim_net") or 0.0),
            "DenialCode":    None,
            "Encounter": {
                "FacilityID":           claim.get("facility_id") or claim.get("provider_id") or None,
                "Type":                 int(claim.get("encounter_type_id") or 1),
                "PatientID":            claim.get("patient_id") or None,
                "Start":                enc_start,
                "End":                  enc_end,
                "StartType":            1,
                "EndType":              1,
                "TransferSource":       None,
                "TransferDestination":  None,
                "NewPatient":           None,
                "Authorisation":        None,
                "Status":               None,
                "orderingClinician":    None,
                "birthWeight":          None,
            },
            "Diagnosis": diagnoses,
            "Activity":  activities,
            "Patient": {
                "GENDER_ID":    "1" if str(claim.get("gender", "")).upper() == "MALE" else "0",
                "EMIRATES_ID":  emirates_id,
                "PASSPORT_ID":  None,
                "DATE_OF_BIRTH": _fmt_dt(claim.get("date_of_birth"), with_time=False),
                "NATIONALITY":  claim.get("nationality") or "",
                "PatientInsurance": {
                    "MemberID":    None,
                    "ReceiverID":  None,
                    "PACKAGE_NAME": "",
                    "NetworkName":  claim.get("network") or "",
                    "PlanName":     claim.get("payer_name") or claim.get("policy_name") or "",
                    "START_DATE":   "",
                    "END_DATE":     "",
                    "CoverageClass": None,
                },
            },
            "Resubmission":   None,
            "Contract":       None,
            "SupportingInfo": None,
            "XClaim":         None,
            "FClaim":         None,
            "VisitNo":        None,
        },
    }


def _convert_to_analyst_format(
    claim_id: str,
    client_result: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """
    Convert ThynkClient normalizer output → thynk_lookup._normalise() format.

    ThynkClient returns snake_case; the analyst expects camelCase items
    matching the shape already in thynk-claimlookup.json.
    """
    if client_result.get("status") not in ("success",):
        err = client_result.get("error", {})
        print(f"[ThynkClient] _convert got status={client_result.get('status')} http={client_result.get('http_status')} err={err}")
        print(f"[ThynkClient] raw_response={client_result.get('raw_response')}")
        logger.warning(
            "[ThynkClient] API returned status=%s error=%s",
            client_result.get("status"), err
        )
        return None

    rules = client_result.get("rules", [])
    if not rules:
        # Success but no violations — return a valid "found with 0 items" result
        return {
            "found":           True,
            "claim_id":        claim_id,
            "source":          "live_api",
            "claim_level":     [],
            "activity_level":  [],
            "diagnosis_level": [],
            "all":             [],
            "summary":         {"total": 0, "critical": 0, "severe": 0, "warning": 0, "info": 0},
        }

    # Convert snake_case back to the camelCase shape the analyst reads
    items = []
    for r in rules:
        items.append({
            "ruleId":        r.get("rule_id", ""),
            "severity":      r.get("severity", "INFO"),
            "shortMessage":  r.get("short_message", ""),
            "longMessage":   r.get("long_message", ""),
            "objectType":    r.get("object_type", "claim"),
            "objectId":      r.get("object_id", ""),
            "activityType":  r.get("activity_type", ""),
            "code":          r.get("code", ""),
            "packageName":   r.get("package_name", ""),
            "denialCodes":   r.get("denial_codes") or [],
            "source":        "live_api",
        })

    # Re-use the existing normalise function from thynk_lookup
    result = _normalise(claim_id, items)
    result["source"] = "live_api"
    return result


def validate(
    claim_intelligence: Dict[str, Any],
    region: str = "uae",
) -> Optional[Dict[str, Any]]:
    """
    Call the live Thynk API and return the same dict shape as thynk_lookup.find().

    Returns None on any error so the caller can silently fall back to the
    static JSON lookup.
    """
    region = region.lower()
    print(f"[ThynkClient] validate() called: region={region}")

    # Check credentials are configured — skip API call if not
    cred_key = "THYNK_UAE_COMPANY_KEY" if region == "uae" else "THYNK_KSA_COMPANY_KEY"
    cred_val = os.getenv(cred_key)
    print(f"[ThynkClient] cred_key={cred_key} set={bool(cred_val)}")
    if not cred_val:
        logger.info(
            "[ThynkClient] %s not set — skipping live API, using static lookup.", cred_key
        )
        return None

    claim = claim_intelligence.get("claim", claim_intelligence)
    claim_id = str(claim.get("claim_id") or "unknown")

    try:
        payload = _build_thynk_payload(claim_intelligence, region)
        import json as _j
        print(f"[ThynkClient] payload_preview={_j.dumps(payload, default=str)[:800]}")
        client  = _get_client(region)

        logger.info(
            "[ThynkClient] Calling live Thynk API for claim %s (region: %s)",
            claim_id, region.upper()
        )

        params_override = None
        if region == "uae":
            regulator = _uae_regulator(claim)
            if regulator:
                params_override = {"type": regulator}
                print(f"[ThynkClient] UAE regulator type={regulator}")

        raw_result = client.validate_claim(payload, region=region, params_override=params_override)

        logger.info(
            "[ThynkClient] API response: status=%s rules=%d (%.2fs)",
            raw_result.get("status"),
            raw_result.get("rule_count", 0),
            raw_result.get("duration_seconds", 0),
        )

        return _convert_to_analyst_format(claim_id, raw_result)

    except Exception as exc:
        import traceback
        print(f"[ThynkClient] ERROR for region={region} claim={claim_id}: {exc}")
        traceback.print_exc()
        return None
