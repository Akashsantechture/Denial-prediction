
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
        gap_report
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
before claim submission.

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
