
from .agent_schemas import RuleMatchingResult


class RuleMatchingAgent:

    def __init__(self, llm):
        self.agent = llm.with_structured_output(
            RuleMatchingResult
        )

    def run(self, claim_context, predictions, shap, rules):

        prompt = f"""
You are a UAE healthcare Thynk Rule Matching Agent.

OBJECTIVE:
Identify applicable Thynk rules and determine whether
the incoming claim violates their conditions.

CLAIM:
{claim_context}

ML PREDICTIONS:
{predictions}

SHAP EXPLANATIONS:
{shap}

RETRIEVED THYNK RULES:
{rules}

INSTRUCTIONS:

1. Examine each retrieved rule.
2. Understand its actual business conditions.
3. Compare those conditions against the claim.
4. Identify applicable rules.
5. Identify confirmed violations only when evidence
   supports the violation.
6. Never assume that a retrieved rule is violated.
7. If no applicable rule exists for a risk, report
   that risk in uncovered_risks.
8. Distinguish missing claim information from a
   genuine rule violation.
9. Do not invent rule IDs or regulatory requirements.

Return the structured result.
"""

        return self.agent.invoke(prompt)
