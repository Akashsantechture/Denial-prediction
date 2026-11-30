import json
import time
from pathlib import Path

from google import genai
from google.genai import types

from config import (
    GEMINI_API_KEY, GEMINI_MODEL, MAX_RETRIES,
    RETRY_BASE_SECONDS, REQUEST_TIMEOUT_MS
)

PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "rule_conversion_prompt.txt"


class GeminiRuleConverter:
    def __init__(self):
        if not GEMINI_API_KEY:
            raise RuntimeError(
                "GEMINI_API_KEY is missing. Add it to your .env file."
            )
        self.client = genai.Client(api_key=GEMINI_API_KEY)
        self.system_prompt = PROMPT_PATH.read_text(encoding="utf-8")

    def convert_rules(self, rules, package_name, dialect):
        """
        Convert a small list of extracted DRL rules into JSON.
        The caller should checkpoint the returned result immediately.
        """
        compact_input = []
        for index, rule in enumerate(rules, start=1):
            compact_input.append({
                "input_index": index,
                "package_name": package_name,
                "source_file": rule["source_file"],
                "dialect": dialect or "Unknown",
                "rule_name": rule["rule_name"],
                "rule_header": rule["rule_header"],
                "when_block": rule["when_block"],
                "then_block": rule["then_block"],
                "original_drl": rule["original_drl"]
            })

        user_prompt = (
            self.system_prompt
            + "\n\nINPUT RULES:\n"
            + json.dumps(compact_input, ensure_ascii=False)
        )

        last_error = None
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                response = self.client.models.generate_content(
                    model=GEMINI_MODEL,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.1,
                        max_output_tokens=8192,
                        http_options=types.HttpOptions(
                            timeout=REQUEST_TIMEOUT_MS
                        )
                    )
                )

                text = (response.text or "").strip()
                if not text:
                    raise ValueError("Gemini returned an empty response.")

                # JSON mode should return JSON; this also handles accidental fences.
                if text.startswith("```"):
                    text = text.split("\n", 1)[1]
                    if text.endswith("```"):
                        text = text[:-3].strip()

                parsed = json.loads(text)
                if isinstance(parsed, list):
                    output_rules = parsed
                else:
                    output_rules = parsed.get("rules")

                if not isinstance(output_rules, list):
                    raise ValueError("Response must contain a 'rules' array.")

                if len(output_rules) != len(rules):
                    raise ValueError(
                        f"Expected {len(rules)} rules, got {len(output_rules)}."
                    )

                # Ground identity/source metadata in Python, not Gemini.
                for source_rule, converted in zip(rules, output_rules):
                    converted["rule_name"] = source_rule["rule_name"]
                    converted["package_name"] = package_name
                    converted.setdefault("source", {})
                    converted["source"]["file"] = source_rule["source_file"]
                    converted["source"]["dialect"] = dialect or "Unknown"

                    # Keep exact source separately for audit/review.
                    converted["source"]["original_drl"] = source_rule["original_drl"]

                return output_rules

            except Exception as exc:
                last_error = exc
                if attempt < MAX_RETRIES:
                    time.sleep(RETRY_BASE_SECONDS * (2 ** (attempt - 1)))

        raise RuntimeError(
            f"Gemini conversion failed after {MAX_RETRIES} attempts: {last_error}"
        )
