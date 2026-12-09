
from .agent_schemas import SMEAgentResult


class SMEAgent:

    def __init__(self, llm):
        self.agent = llm.with_structured_output(
            SMEAgentResult
        )

    def run(
        self,
        claim_context,
        predictions,
        shap,
        matching_report,
        gap_report,
        rules=None,
    ):

        prompt = f"""
You are the MAIN SME INTELLIGENCE AGENT for
a UAE healthcare Revenue Cycle Management system.

You supervise two specialized agents:

1. Rule Matching Agent
2. Gap Analysis Agent

YOUR MAIN RESPONSIBILITY:

Convert their findings into actionable SME
recommendations and propose NEW BUSINESS CONDITIONS
when the existing Thynk knowledge base does not
adequately cover a particular condition.

CLAIM:
{claim_context}

ML PREDICTIONS:
{predictions}

SHAP EXPLANATIONS:
{shap}

RULE MATCHING REPORT:
{matching_report}

GAP ANALYSIS REPORT:
{gap_report}

RETRIEVED KNOWLEDGE BASE RULES:
(each has a message, a Guideline = the regulator/payer documentation behind
the rule, and Logic = its exact firing conditions; "source": "thynk_fired"
means Thynk actually triggered it on this claim)
{rules if rules else "None retrieved."}

YOUR WORKFLOW:

STEP 1 - CONSOLIDATION

Combine findings from both agents.
Remove duplicate findings.
Identify confirmed violations separately
from uncovered conditions.

STEP 2 - NEW CONDITION GENERATION

For each genuine knowledge gap, propose:

- A meaningful condition name.
- The business problem.
- Required claim fields.
- Trigger condition logic.
- Expected violation.
- Recommended corrective fix.
- Severity.
- Example validation scenarios.

STEP 3 - CORRECTIVE RECOMMENDATIONS

Provide practical actions to resolve the issue
before claim submission. Each corrective action MUST:
- Name the exact activity code(s) or claim field it applies to.
- Say exactly what to change or attach: which document and what it
  must state, which diagnosis to add or remove, which approval or
  prior-authorisation number to obtain, which value or time interval
  to correct. Never write only "review", "ensure" or "verify".
- End with the source in brackets: the rule ID it comes from, e.g.
  "(Rule J1155.02)", or "(Model: SHAP driver <feature>)" when no rule
  applies.
- Use the rule's Guideline and Logic when a retrieved rule covers the
  activity; compare its conditions with the claim values given above.
Order actions by priority: Thynk-fired CRITICAL/SEVERE rules first,
then predicted denials covered by a knowledge-base rule, then
model-only risks.

STEP 4 - EVIDENCE VALIDATION

Do not invent UAE regulations or Thynk rule IDs.
Do not present an AI-generated condition as an
official regulatory requirement.

If no authoritative source verifies the proposed
condition, mark it BUSINESS_PROPOSAL_ONLY or
REQUIRES_REGULATORY_REVIEW.

STEP 5 - DECISION

If a genuine uncovered condition exists,
recommend a new condition.

If evidence is insufficient, request more information.

If existing rules already cover the condition,
do not create duplicate conditions.

IMPORTANT:

You are allowed to propose new business validation
conditions, but you are NOT authorized to publish
them directly into the production Thynk knowledge base.

All proposed conditions require human SME approval.

Return structured output.
"""

        return self.agent.invoke(prompt)
