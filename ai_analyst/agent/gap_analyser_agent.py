import json
import traceback

from .agent_schemas import GapAnalysisResult

_JSON_REMINDER = (
    "\n\nIMPORTANT: Return ONLY a valid JSON object that matches the "
    "GapAnalysisResult schema. No markdown, no code fences, no prose — "
    "pure JSON only. If you have no gaps to report, return "
    '{"status":"completed","gaps":[],"analysis_summary":"No gaps identified."}.'
)

_FALLBACK = GapAnalysisResult(
    status="completed",
    gaps=[],
    analysis_summary="Gap analysis could not be completed due to a parsing error.",
)


class GapAnalyserAgent:

    def __init__(self, llm):
        self._llm = llm
        self.agent = llm.with_structured_output(GapAnalysisResult, include_raw=True)

    def run(
        self,
        claim_context,
        predictions,
        shap,
        retrieved_rules,
        matching_results,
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
        return self._invoke_with_retry(prompt)

    def _invoke_with_retry(self, prompt: str) -> GapAnalysisResult:
        """Invoke with one retry on empty / parse failure, then safe fallback."""
        for attempt in (1, 2):
            try:
                raw_result = self.agent.invoke(
                    prompt if attempt == 1 else prompt + _JSON_REMINDER
                )
                parsed = raw_result.get("parsed")
                if parsed is not None:
                    return parsed

                # parsed is None — LLM returned something the parser could not handle
                raw_text = ""
                raw_msg  = raw_result.get("raw")
                if raw_msg is not None:
                    raw_text = getattr(raw_msg, "content", "") or ""
                print(
                    f"[GapAnalyser] attempt {attempt}: parsed=None, "
                    f"raw={repr(raw_text[:200])}"
                )
                if attempt == 1:
                    continue    # retry with JSON reminder
            except Exception as exc:
                print(f"[GapAnalyser] attempt {attempt} exception: {exc}")
                if attempt == 1:
                    continue
        print("[GapAnalyser] Both attempts failed — returning safe fallback.")
        return _FALLBACK
