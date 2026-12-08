
from .agent_schemas import GapAnalysisResult


class GapAnalyserAgent:

    def __init__(self, llm):
        self.agent = llm.with_structured_output(
            GapAnalysisResult
        )

    def run(
        self,
        claim_context,
        predictions,
        shap,
        retrieved_rules,
        matching_results
    ):

        prompt = f"""
You are a Healthcare Rule Gap Analysis Agent
specialized in UAE healthcare claims.

OBJECTIVE:
Identify denial-related business conditions that
are not adequately covered by the existing
Thynk knowledge base.

CLAIM:
{claim_context}

ML PREDICTIONS:
{predictions}

SHAP CONTRIBUTIONS:
{shap}

RETRIEVED KNOWLEDGE BASE RULES:
{retrieved_rules}

RULE MATCHING AGENT REPORT:
{matching_results}

ANALYSIS INSTRUCTIONS:

1. Analyze the predicted denial reason.
2. Examine important SHAP risk contributors.
3. Compare each risk against retrieved Thynk rules.
4. Identify conditions without applicable rule coverage.
5. Identify partially covered conditions.
6. Identify situations where missing claim information
   prevents a reliable conclusion.
7. Do not confuse retrieval failure with proof that
   a rule does not exist.
8. Never invent official UAE regulatory requirements.
9. Do not flag approved activities as denial violations.
10. Focus on actionable business conditions.

For every identified gap, explain:

- What condition is missing?
- Which claim fields are affected?
- Why could this condition cause denial?
- Why are existing rules insufficient?
- What evidence supports the gap?

Return structured output.
"""

        return self.agent.invoke(prompt)
