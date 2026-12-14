"""
ai_analyst/rag/claim_query.py
-----------------------------
One query builder for every rule-retrieval path (session summary, chat,
agent pipeline).

Design: the claim context and the prediction API's SHAP drivers lead the
search; Thynk only supports it.

  - Semantic text   : SHAP drivers phrased as "feature: claim value",
                      strongest first, then predicted denials, diagnoses
                      and the claim setting. An optional user question
                      goes first in chat.
  - Sub-queries     : one focused search per top SHAP driver (weighted by
                      its SHAP value), per predicted-denied activity, and
                      for the chat question, plus the blended text. The
                      retriever fuses them by weighted rank.
  - Thynk           : fired rules are NOT put in the search text (their
                      messages are near copies of the stored rules and
                      would dominate similarity). Their IDs are returned
                      separately, so the retriever can include a small,
                      fixed number of them by exact ID.
  - Exact codes     : activity and diagnosis codes, for an exact-code
                      lookup next to the semantic search.
  - Payer           : the claim's payer ID/name, used to boost payer-
                      specific rules (never to exclude rules).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

# Readable names for model features. Values come from the claim.
FEATURE_NAMES: Dict[str, str] = {
    "activity_code":          "activity code",
    "cpt_category":           "CPT procedure category",
    "icd_category":           "ICD clinical category",
    "primary_diagnosis_code": "primary diagnosis",
    "length_of_stay":         "length of stay (days)",
    "patient_age":            "patient age",
    "gender":                 "patient gender",
    "encounter_type":         "encounter type",
    "claim_gross":            "claim gross amount",
    "claim_net":              "claim net amount",
    "clinician_profession":   "clinician profession",
    "facility_type":          "facility type",
    "payer_classification":   "payer classification",
    "payer_id":               "payer ID",
    "nationality":            "patient nationality",
    "payer_name":             "payer",
    "network":                "insurance network",
    "receiver_id":            "receiver ID",
    "primary_diagnosis_category": "primary diagnosis category",
    "secondary_dx_count":     "number of secondary diagnoses",
}

PAYER_FEATURES = {"payer_id", "payer_name", "payer_classification", "network"}

# Claim-setting fields added when SHAP did not already name them.
SETTING_FIELDS = [
    "encounter_type", "payer_name", "facility_type",
    "clinician_profession", "patient_age", "gender",
]

SEVERITY_ORDER = {"CRITICAL": 0, "SEVERE": 1, "WARNING": 2, "INFO": 3}
RULE_ID_RE = re.compile(r"J\d+(?:\.\d+)?")
EMPTY_VALUES = {"", "nan", "none", "null", "unknown"}


@dataclass
class ClaimQuery:
    text: str
    thynk_rule_ids: List[str] = field(default_factory=list)
    denied_codes: List[str] = field(default_factory=list)
    activity_codes: List[str] = field(default_factory=list)
    diagnosis_codes: List[str] = field(default_factory=list)
    payer_values: List[str] = field(default_factory=list)
    receiver_id: str = ""
    payer_id: str = ""
    payer_name: str = ""
    provider_id: str = ""          # facility licence, for rule preconditions
    payer_is_driver: bool = False
    shap_drivers: List[str] = field(default_factory=list)
    # (label, text, weight): focused searches fused by weighted rank.
    sub_queries: List[Tuple[str, str, float]] = field(default_factory=list)


def _present(value: Any) -> bool:
    return value is not None and str(value).strip().lower() not in EMPTY_VALUES


def _unique(items: List[str]) -> List[str]:
    return list(dict.fromkeys(i for i in items if i))


# Features whose model input is a real number (not a target-encoded category),
# so the SHAP "value" field is readable when the claim lacks the field.
NUMERIC_FEATURES = {"patient_age", "length_of_stay", "claim_gross", "claim_net", "secondary_dx_count"}


def _secondary_dx(claim: Dict[str, Any]) -> List[str]:
    primary = str(claim.get("primary_diagnosis_code") or "")
    codes = []
    for act in claim.get("activities") or []:
        for diag in act.get("diagnoses") or []:
            code = str(diag.get("diagnosis_code") or "")
            if code and code != primary and (diag.get("diagnosis_type") or "").lower() != "principal":
                codes.append(code)
    return _unique(codes)


def _feature_value(feature: str, d: Dict[str, Any], claim: Dict[str, Any], activities: List[Dict[str, Any]]) -> str:
    """A readable claim value for a model feature. The model's own inputs are
    target-encoded numbers (e.g. activity_code = 0.56), which mean nothing to
    the rule search, so values come from the claim wherever possible."""
    if _present(claim.get(feature)):
        return str(claim[feature])
    denied = [a for a in activities if a.get("predicted_denial")] or activities
    if feature == "activity_code":
        return ", ".join(_unique([str(a.get("activity_code")) for a in denied if a.get("activity_code")])[:5])
    if feature == "cpt_category":
        return ", ".join(_unique([str(a.get("cpt_category")) for a in denied if a.get("cpt_category")])[:3])
    if feature in ("primary_diagnosis_category", "primary_diagnosis_code"):
        dx = claim.get("primary_diagnosis_code")
        cat = claim.get("icd_category")
        return f"{dx} ({cat})" if _present(dx) and _present(cat) else str(dx or cat or "")
    if feature == "secondary_dx_count":
        return str(len(_secondary_dx(claim)))
    if feature.startswith("secondary_"):
        return ", ".join(_secondary_dx(claim)[:5])
    if feature in NUMERIC_FEATURES and _present(d.get("value")):
        return str(d["value"])
    return ""


def _feature_name(feature: str) -> str:
    if feature in FEATURE_NAMES:
        return FEATURE_NAMES[feature]
    if feature.startswith("secondary_"):
        return "secondary diagnoses (" + feature[len("secondary_"):].replace("_", " ") + ")"
    return feature.replace("_", " ")


def _shap_phrases(
    shap: List[Dict[str, Any]],
    claim: Dict[str, Any],
    limit: int,
    activities: List[Dict[str, Any]] = (),
) -> List[tuple]:
    """Positive SHAP drivers as (feature, 'name: value'), strongest first."""
    drivers = sorted(
        (d for d in shap if (d.get("shap_value") or 0) > 0),
        key=lambda d: d.get("shap_value") or 0,
        reverse=True,
    )
    phrases = []
    for d in drivers[:limit]:
        feature = d.get("feature") or ""
        value = _feature_value(feature, d, claim, list(activities))
        name = _feature_name(feature)
        phrases.append((feature, f"{name}: {value}" if _present(value) else name))
    return phrases


def _thynk_rule_ids(claim_intelligence: Dict[str, Any], limit: int) -> List[str]:
    thynk = claim_intelligence.get("thynk_validation") or {}
    if not thynk.get("found"):
        return []
    items = sorted(
        thynk.get("all") or [],
        key=lambda i: SEVERITY_ORDER.get(str(i.get("severity", "INFO")).upper(), 9),
    )
    ids = []
    for item in items:
        match = RULE_ID_RE.search(str(item.get("ruleId") or ""))
        if match:
            ids.append(match.group(0))
    return _unique(ids)[:limit]


def build_claim_query(
    claim_intelligence: Dict[str, Any],
    user_message: str = "",
    max_shap: int = 5,
    max_thynk: int = 2,
) -> ClaimQuery:
    claim = claim_intelligence.get("claim") or {}
    prediction = claim_intelligence.get("prediction") or {}
    activities = prediction.get("activity_predictions") or []
    shap = claim_intelligence.get("top_shap_contributions") or []

    parts: List[str] = []
    if user_message and user_message.strip():
        parts.append(f"Question: {user_message.strip()}")

    # 1. SHAP drivers with the claim's values: the main signal.
    shap_phrases = _shap_phrases(shap, claim, max_shap, activities)
    if shap_phrases:
        parts.append("Denial risk drivers: " + "; ".join(p for _, p in shap_phrases))
    shap_features = {f for f, _ in shap_phrases}

    # 2. Predicted denials with their reasons.
    denied = [a for a in activities if a.get("predicted_denial") and a.get("activity_code")]
    denied_codes = _unique([str(a["activity_code"]) for a in denied])
    if denied:
        parts.append("Predicted denials: " + "; ".join(
            f"activity {a['activity_code']}"
            + (f" ({a['predicted_denial_reason']})" if a.get("predicted_denial_reason") else "")
            for a in denied
        ))

    activity_codes = _unique(
        denied_codes
        + [str(a["activity_code"]) for a in activities if a.get("activity_code")]
        + [str(a.get("activity_code")) for a in claim.get("activities") or [] if a.get("activity_code")]
    )
    other_codes = [c for c in activity_codes if c not in denied_codes]
    if other_codes:
        parts.append("Other billed activities: " + ", ".join(other_codes[:10]))

    # 3. Diagnoses.
    primary_dx = str(claim.get("primary_diagnosis_code") or "")
    secondary_dx = []
    for act in claim.get("activities") or []:
        for diag in act.get("diagnoses") or []:
            code = str(diag.get("diagnosis_code") or "")
            if code and code != primary_dx and (diag.get("diagnosis_type") or "").lower() != "principal":
                secondary_dx.append(code)
    secondary_dx = _unique(secondary_dx)
    if primary_dx and "primary_diagnosis_code" not in shap_features:
        parts.append(f"Primary diagnosis: {primary_dx}")
    if secondary_dx:
        parts.append("Secondary diagnoses: " + ", ".join(secondary_dx[:6]))
    if _present(claim.get("icd_category")) and "icd_category" not in shap_features:
        parts.append(f"Clinical category: {claim['icd_category']}")

    # 4. Claim setting not already named by SHAP.
    setting = [
        f"{FEATURE_NAMES.get(f, f)}: {claim[f]}"
        for f in SETTING_FIELDS
        if f not in shap_features and _present(claim.get(f))
    ]
    if setting:
        parts.append("Claim setting: " + "; ".join(setting))

    payer_values = _unique([
        str(claim[k]) for k in ("payer_id", "receiver_id", "payer_name") if _present(claim.get(k))
    ])

    # Focused sub-queries. One blended vector loses individual signals (a
    # newborn-age driver disappears behind payer and procedure words), so
    # each strong signal is also searched on its own and results are fused.
    all_dx = _unique([primary_dx] + secondary_dx)
    context = "; ".join(
        x for x in (
            f"diagnoses: {', '.join(all_dx[:4])}" if all_dx else "",
            f"encounter type: {claim['encounter_type']}" if _present(claim.get("encounter_type")) else "",
        ) if x
    )
    sub_queries: List[Tuple[str, str, float]] = []
    if user_message and user_message.strip():
        sub_queries.append(("question", f"{user_message.strip()} | {context}".strip(" |"), 1.2))
    max_shap = max((d.get("shap_value") or 0 for d in shap), default=0) or 1.0
    shap_by_feature = {d.get("feature"): d.get("shap_value") or 0 for d in shap}
    for feature, phrase in shap_phrases[:3]:
        weight = max(0.3, shap_by_feature.get(feature, 0) / max_shap)
        sub_queries.append((f"shap:{feature}", f"Denial risk driver: {phrase}. {context}".strip(), weight))
    for a in denied[:3]:
        others = [c for c in activity_codes if c != str(a["activity_code"])][:5]
        text = f"Predicted denial: activity {a['activity_code']}"
        if a.get("predicted_denial_reason"):
            text += f" ({a['predicted_denial_reason']})"
        if others:
            text += f". Billed with: {', '.join(others)}"
        sub_queries.append((f"denied:{a['activity_code']}", f"{text}. {context}".strip(), 1.0))
    full_text = " | ".join(parts) if parts else "Claim overview and compliance"
    sub_queries.append(("full", full_text, 0.6))

    return ClaimQuery(
        sub_queries=sub_queries,
        text=full_text,
        thynk_rule_ids=_thynk_rule_ids(claim_intelligence, max_thynk),
        denied_codes=denied_codes,
        activity_codes=activity_codes,
        diagnosis_codes=_unique([primary_dx] + secondary_dx),
        payer_values=payer_values,
        receiver_id=str(claim.get("receiver_id") or "").strip() if _present(claim.get("receiver_id")) else "",
        payer_id=str(claim.get("payer_id") or "").strip() if _present(claim.get("payer_id")) else "",
        payer_name=str(claim.get("payer_name") or "").strip() if _present(claim.get("payer_name")) else "",
        provider_id=next((str(claim[k]).strip() for k in ("provider_id", "facility_id")
                          if _present(claim.get(k))), ""),
        payer_is_driver=bool(shap_features & PAYER_FEATURES),
        shap_drivers=[p for _, p in shap_phrases],
    )
