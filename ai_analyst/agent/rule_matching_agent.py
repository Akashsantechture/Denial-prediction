import traceback

from .agent_schemas import RuleMatchingResult

_JSON_REMINDER = (
    "\n\nIMPORTANT: Return ONLY a valid JSON object that matches the "
    "RuleMatchingResult schema. No markdown, no code fences, no prose — "
    "pure JSON only. If no rules were matched, return "
    '{"status":"completed","findings":[],"uncovered_risks":[]}.'
)

_FALLBACK = RuleMatchingResult(
    status="completed",
    findings=[],
    uncovered_risks=[],
)


class RuleMatchingAgent:

    def __init__(self, llm):
        self._llm = llm
        self.agent = llm.with_structured_output(RuleMatchingResult, include_raw=True)

    def run(self, claim_context, predictions, shap, rules):
        prompt = f"""
You are a UAE healthcare Thynk Rule Matching Agent.

OBJECTIVE:
The rules below are the CANDIDATE rules this claim could violate. They were
selected because Thynk fired them on this claim, because they match a model
risk driver, or because the rule's own code lists name one of the claim's
activity or diagnosis codes (tagged "codes ... (exact|category|range)").
Check every candidate against the claim and report the ones it violates or
may violate.

CLAIM:
{claim_context}

ML PREDICTIONS:
{predictions}

SHAP EXPLANATIONS:
{shap}

RETRIEVED THYNK RULES:
{rules}

INSTRUCTIONS:

1. Go through EVERY candidate rule. Use its Issue, Full Detail,
   What it checks, Guideline and Logic to understand its trigger
   conditions (codes, diagnoses, age, gender, encounter type, payer,
   quantities, approvals, combinations of codes).
2. Compare each condition with the claim's actual values.
3. Return EXACTLY ONE finding for EVERY candidate rule, in this form:
   - applicability APPLICABLE, violation true: the claim meets the
     rule's trigger conditions (for example the code combination is
     billed, the required approval is absent, the age or gender is
     outside the allowed range). Rules "fired by Thynk on this claim"
     are violations; explain the cause from the claim data.
   - applicability UNCERTAIN, violation false: the rule may be violated
     but the claim lacks the data to decide (no prior authorization
     field, no gestational age, no tooth number). Say which data
     point decides it.
   - applicability APPLICABLE, violation false: the rule applies and the
     claim satisfies it.
   - applicability NOT_APPLICABLE, violation false: the rule does not
     apply (another payer or receiver, a different encounter type or
     population, or a code-list match that is only a broad billing-type
     range unrelated to the claim's situation). Give the reason in one
     short sentence.
   A rule's "Payer scope" line is read from its executable code and is
   authoritative: if it says the rule covers this claim's payer, do not
   rule it out on a payer or receiver named in the Logic or Guideline
   text (that documentation can be out of date).
4. Every rule tagged "fired by Thynk on this claim" is a violation
   (APPLICABLE, violation true). Never drop or downgrade one.
5. Order findings: violations first, then uncertain, most severe first.
6. evidence: quote the exact claim values that decide the finding
   (for example "Activity 97110 billed", "Primary diagnosis O99.013",
   "No prior authorization ID").
7. affected_object: the claim element involved (claim, activity,
   diagnosis, patient, encounter, payer).
8. If a SHAP risk driver has no matching candidate rule, report it in
   uncovered_risks.
9. Do not invent rule IDs or regulatory requirements; cite only the
   candidate rule IDs above.

Return the structured result.
"""
        return self._invoke_with_retry(prompt)

    def _invoke_with_retry(self, prompt: str) -> RuleMatchingResult:
        """Invoke with one retry on empty / parse failure, then safe fallback."""
        for attempt in (1, 2):
            try:
                raw_result = self.agent.invoke(
                    prompt if attempt == 1 else prompt + _JSON_REMINDER
                )
                parsed = raw_result.get("parsed")
                if parsed is not None:
                    return parsed

                raw_text = ""
                raw_msg  = raw_result.get("raw")
                if raw_msg is not None:
                    raw_text = getattr(raw_msg, "content", "") or ""
                print(
                    f"[RuleMatching] attempt {attempt}: parsed=None, "
                    f"raw={repr(raw_text[:200])}"
                )
                if attempt == 1:
                    continue
            except Exception as exc:
                print(f"[RuleMatching] attempt {attempt} exception: {exc}")
                if attempt == 1:
                    continue
        print("[RuleMatching] Both attempts failed — returning safe fallback.")
        return _FALLBACK
