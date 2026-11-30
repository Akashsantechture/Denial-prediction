"""
ai_analyst/rag/retriever.py
---------------------------
High-level RAG retriever.

Takes a plain-text query, embeds it with Gemini, runs cosine
similarity search against ChromaDB, and returns a formatted
string block ready to be injected into the LLM prompt.

Query construction layers (richest signal wins):
  1. User message / question text
  2. Denied activity codes  (from prediction.activity_predictions)
  3. All activity codes      (even non-denied — broadens context)
  4. Primary + secondary diagnoses
  5. ICD clinical category   (e.g., "OBGYN", "Cardiology")
  6. Predicted denial reason labels (from reason model)
  7. Thynk fired rule short-messages + severity hints
  8. Top SHAP drivers         (feature names with positive contribution)
     — used as semantic anchors when Thynk silent or no denials

Usage:
    from ai_analyst.rag.retriever import Retriever

    retriever = Retriever()                    # init once at startup
    rules_block = retriever.query(
        "medical necessity diagnosis mismatch lipid panel",
        top_k=4,
    )
    # -> formatted string for LLM prompt injection
"""

from __future__ import annotations

import logging
from typing import List, Optional

from .embedder import Embedder
from .rule_store import similarity_search, count_rules

logger = logging.getLogger(__name__)

# Minimum similarity threshold — below this rules are too off-topic
_MIN_SIMILARITY = 0.40

# Human-readable expansion for model feature names -> clinical vocabulary.
# These translate XGBoost column names into words the embedding model understands,
# so SHAP drivers carry real semantic weight in the vector search.
_SHAP_FEATURE_LABELS: dict[str, str] = {
    "activity_code":          "procedure code medical necessity",
    "cpt_category":           "CPT procedure category",
    "icd_category":           "ICD diagnosis category clinical",
    "primary_diagnosis_code": "primary diagnosis ICD code",
    "length_of_stay":         "length of stay inpatient admission",
    "patient_age":            "patient age clinical appropriateness",
    "gender":                 "patient gender clinical appropriateness",
    "encounter_type":         "encounter type inpatient outpatient",
    "claim_gross":            "claim amount billing",
    "claim_net":              "net claim amount billing",
    "clinician_profession":   "clinician specialty provider type",
    "facility_type":          "facility type hospital clinic",
    "payer_classification":   "payer insurance classification",
    "payer_id":               "payer insurance company",
    "nationality":            "patient nationality",
    "payer_name":             "payer insurance plan",
    "network":                "insurance network",
}


class Retriever:
    """
    Embed a query and retrieve semantically similar Thynk rules.

    Region-aware: searches within the specified region's rule collection.
    Each retriever instance is bound to a specific region (UAE or KSA).
    """

    def __init__(self, region: str = "uae") -> None:
        """
        Initialize retriever for a specific region.

        Args:
            region: 'uae' or 'ksa' - determines which rule collection to search
        """
        self._embedder = Embedder()
        self._region = region.lower()

        total = count_rules(region=self._region)
        logger.info(
            "[Retriever] Ready for region '%s'. Rule store contains %d indexed rules.",
            self._region.upper(), total
        )

    # ------------------------------------------------------------------ #
    # Main entry point
    # ------------------------------------------------------------------ #

    def query(
        self,
        query_text: str,
        top_k: int = 4,
        min_similarity: float = _MIN_SIMILARITY,
    ) -> Optional[str]:
        """
        Retrieve relevant Thynk rules for a query string.

        Args:
            query_text:     The user question or claim context to search against.
            top_k:          Maximum number of rules to retrieve.
            min_similarity: Filter out rules below this cosine similarity.

        Returns:
            A formatted string block for LLM prompt injection,
            or None if no relevant rules are found.
        """
        if not query_text or not query_text.strip():
            return None

        try:
            # Embed the query
            query_vec = self._embedder.embed(query_text)

            # Search ChromaDB (region-specific collection)
            results = similarity_search(query_vec, region=self._region, top_k=top_k)

            # Filter by minimum similarity
            relevant = [r for r in results if r["similarity"] >= min_similarity]

            if not relevant:
                logger.info(
                    "[Retriever] No rules above threshold %.2f for query: %s",
                    min_similarity, query_text[:80],
                )
                return None

            logger.info(
                "[Retriever] Retrieved %d relevant rules (top sim=%.3f).",
                len(relevant), relevant[0]["similarity"],
            )

            return self._format(relevant)

        except Exception as exc:
            logger.warning("[Retriever] Query failed silently: %s", exc)
            return None

    # ------------------------------------------------------------------ #
    # Build query string from claim context + user question
    # ------------------------------------------------------------------ #

    @staticmethod
    def build_query(user_message: str, claim_intelligence: dict) -> str:
        """
        Construct a rich semantic query from the user's message combined with
        all available claim signals, ordered from most specific to least:

          Layer 1 — User intent (the question itself)
          Layer 2 — Denied activity codes + all activity codes
          Layer 3 — Diagnosis codes (primary + per-activity secondaries)
          Layer 4 — ICD clinical category (e.g. OBGYN, Cardiology)
          Layer 5 — Predicted denial reason labels from the reason model
          Layer 6 — Thynk fired rules (short-messages + severity hints)
          Layer 7 — Top SHAP drivers (expanded to clinical vocabulary)
                     Used when Thynk is silent or no activities are denied.
        """
        parts = [user_message.strip()]

        # ── Layer 2: Activity codes ───────────────────────────────────────
        activities = claim_intelligence.get("prediction", {}).get("activity_predictions", [])

        denied_codes = [
            a["activity_code"]
            for a in activities
            if a.get("predicted_denial") and a.get("activity_code")
        ]
        if denied_codes:
            parts.append("Denied activity codes: " + ", ".join(denied_codes))

        # Include all codes (even approved) for broader semantic context.
        # Duplicate with denied list is fine — embedding model handles repetition.
        all_codes = [
            a["activity_code"]
            for a in activities
            if a.get("activity_code")
        ]
        non_denied_codes = [c for c in all_codes if c not in denied_codes]
        if non_denied_codes:
            parts.append("Other billed codes: " + ", ".join(non_denied_codes))

        # ── Layer 3: Diagnosis codes ──────────────────────────────────────
        claim_info = claim_intelligence.get("claim", {})
        dx = claim_info.get("primary_diagnosis_code", "")
        if dx:
            parts.append(f"Primary diagnosis: {dx}")

        # Collect unique secondary diagnosis codes from all activity line items
        sec_dx_seen: set[str] = set()
        sec_dx_list: list[str] = []
        for act_data in claim_info.get("activities", []):
            for diag in act_data.get("diagnoses", []):
                code = diag.get("diagnosis_code", "")
                dtype = (diag.get("diagnosis_type") or "").lower()
                if code and code != dx and code not in sec_dx_seen and dtype != "principal":
                    sec_dx_seen.add(code)
                    sec_dx_list.append(code)
        if sec_dx_list:
            parts.append("Secondary diagnoses: " + ", ".join(sec_dx_list[:6]))

        # ── Layer 4: ICD clinical category ───────────────────────────────
        icd_category = claim_info.get("icd_category", "")
        if icd_category and icd_category not in ("Unknown", ""):
            parts.append(f"Clinical category: {icd_category}")

        # ── Layer 5: Predicted denial reason labels ───────────────────────
        # The reason model's output labels are human-readable denial categories
        # (e.g. "Medical Necessity", "Duplicate Claim") — strong semantic anchors.
        reason_labels: list[str] = []
        for act in activities:
            if act.get("predicted_denial") and act.get("predicted_denial_reason"):
                label = act["predicted_denial_reason"]
                if label and label not in reason_labels:
                    reason_labels.append(label)
        if reason_labels:
            parts.append("Predicted denial reasons: " + ", ".join(reason_labels))

        # ── Layer 6: Thynk fired rules ────────────────────────────────────
        thynk = claim_intelligence.get("thynk_validation")
        if thynk and thynk.get("found"):
            summary = thynk.get("summary", {})
            if summary.get("critical", 0):
                parts.append("Thynk flagged CRITICAL compliance issues")
            if summary.get("severe", 0):
                parts.append("Thynk flagged SEVERE coding or medical necessity issues")
            if summary.get("warning", 0):
                parts.append("Thynk flagged WARNING compliance issues")
            # Include short-messages of fired rules as direct semantic anchors
            for item in thynk.get("all", [])[:5]:
                msg = item.get("shortMessage", "")
                if msg:
                    parts.append(msg)

        # ── Layer 7: SHAP drivers (fallback + enrichment) ─────────────────
        # This is the key improvement: when Thynk is silent or no activities
        # are denied, the SHAP top drivers are the ONLY claim-specific signal.
        # We expand raw feature names to clinical vocabulary so the embedding
        # model can find semantically relevant rules.
        shap_contribs = claim_intelligence.get("top_shap_contributions", [])
        denial_drivers = [
            d for d in shap_contribs
            if d.get("shap_value", 0) > 0           # positive = pushes toward denial
        ]

        if denial_drivers:
            # Always include top SHAP feature names (expanded to medical language)
            top_labels = []
            for driver in denial_drivers[:3]:
                feature = driver.get("feature", "")
                label = _SHAP_FEATURE_LABELS.get(feature, feature.replace("_", " "))
                if label:
                    top_labels.append(label)
            if top_labels:
                parts.append("Model risk factors: " + ", ".join(top_labels))

            # If Thynk didn't fire AND no denials, escalate SHAP signal further:
            # include more drivers and append the direction context.
            thynk_silent = not (thynk and thynk.get("found"))
            if thynk_silent and not denied_codes:
                extended_labels = []
                for driver in denial_drivers[:5]:
                    feature = driver.get("feature", "")
                    label = _SHAP_FEATURE_LABELS.get(feature, feature.replace("_", " "))
                    val = driver.get("shap_value", 0)
                    if label:
                        extended_labels.append(f"{label} (impact {val:+.3f})")
                if extended_labels:
                    parts.append(
                        "Top denial risk drivers (no Thynk/model denial signal): "
                        + "; ".join(extended_labels)
                    )

        logger.debug("[Retriever] build_query parts=%d  denied=%d  thynk=%s  shap_drivers=%d",
                     len(parts), len(denied_codes),
                     "fired" if (thynk and thynk.get("found")) else "silent",
                     len(denial_drivers))

        return " | ".join(parts)

    # ------------------------------------------------------------------ #
    # Format results for LLM prompt
    # ------------------------------------------------------------------ #

    @staticmethod
    def _format(rules: List[dict]) -> str:
        lines = [
            "============================================================",
            "RETRIEVED RULEBOOK CONTEXT",
            "============================================================",
            "The following regulatory compliance and payer rules are semantically relevant to the",
            "current question and claim context. Use them to provide",
            "detailed rule-level explanations and fix recommendations.",
            "The longMessage contains accepted diagnoses, conditions, and fix instructions —",
            "use it fully when building recommendations. Cross-reference with claim diagnoses.",
            "Only cite rule IDs that appear below.",
            "",
        ]

        for i, rule in enumerate(rules, 1):
            lines += [
                f"--- Rule {i} (similarity {rule['similarity']:.2f}) ---",
                f"Rule ID      : {rule['rule_id']}",
                f"Package      : {rule['package_name']}",
                f"Severity     : {rule['severity']}",
                f"Applies to   : {rule['object_type']}",
                f"Issue        : {rule['short_message']}",
                f"Full Detail  : {rule['long_message']}",
                "",
            ]

        lines.append("============================================================")
        return "\n".join(lines)
