import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path

from google import genai
from google.genai import types

from config import (
    GEMINI_API_KEY, GEMINI_MODEL, MAX_RETRIES, RETRY_BASE_SECONDS,
    REQUEST_TIMEOUT_MS, MAX_OUTPUT_TOKENS, THINKING_BUDGET, PROMPT_VERSION,
    DENIAL_CATEGORIES, REGION,
)
from converter.json_validator import (
    validate_rule, drop_ungrounded_codes, model_response_schema,
)

PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "rule_conversion_prompt.txt"


def _is_rate_limit(exc) -> bool:
    text = str(exc).lower()
    return "429" in text or "resource_exhausted" in text or "rate limit" in text


class GeminiRuleConverter:
    def __init__(self):
        if not GEMINI_API_KEY:
            raise RuntimeError(
                "GEMINI_API_KEY is missing. Add it to your .env file."
            )
        self.client = genai.Client(api_key=GEMINI_API_KEY)
        self.system_prompt = PROMPT_PATH.read_text(encoding="utf-8").replace(
            "{DENIAL_CATEGORIES}", "\n".join(f"- {c}" for c in DENIAL_CATEGORIES)
        )
        thinking = (
            types.ThinkingConfig(thinking_budget=THINKING_BUDGET)
            if THINKING_BUDGET >= 0 else None
        )
        self.generation_config = types.GenerateContentConfig(
            system_instruction=self.system_prompt,
            response_mime_type="application/json",
            response_json_schema=model_response_schema(),
            temperature=0.1,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            thinking_config=thinking,
            http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_MS),
        )

    def _call(self, compact_input, expected):
        """One Gemini request. Returns (rules, usage) or raises."""
        response = self.client.models.generate_content(
            model=GEMINI_MODEL,
            contents="INPUT RULES:\n" + json.dumps(compact_input, ensure_ascii=False),
            config=self.generation_config,
        )

        finish = None
        if response.candidates:
            finish = getattr(response.candidates[0], "finish_reason", None)
        if finish is not None and "MAX_TOKENS" in str(finish):
            raise ValueError("Gemini output was cut off (MAX_TOKENS).")

        text = (response.text or "").strip()
        if not text:
            raise ValueError(f"Gemini returned an empty response (finish={finish}).")
        if text.startswith("```"):
            text = text.split("\n", 1)[1]
            if text.endswith("```"):
                text = text[:-3].strip()

        parsed = json.loads(text)
        output_rules = parsed if isinstance(parsed, list) else parsed.get("rules")
        if not isinstance(output_rules, list):
            raise ValueError("Response must contain a 'rules' array.")
        if len(output_rules) != expected:
            raise ValueError(f"Expected {expected} rules, got {len(output_rules)}.")

        usage = response.usage_metadata
        tokens = {
            "input": getattr(usage, "prompt_token_count", 0) or 0,
            "output": getattr(usage, "candidates_token_count", 0) or 0,
            "thinking": getattr(usage, "thoughts_token_count", 0) or 0,
        }
        return output_rules, tokens

    def convert_rules(self, rules, package_name, package_dialect):
        """
        Convert a small list of extracted DRL rules into knowledge records.
        Each rule dict must carry its helper_functions ({name: source}).

        Retries on API errors, malformed output and schema-invalid output.
        If the output is still schema-invalid after the last attempt, the
        records are returned with validation_errors so the caller can save
        them as needs_review (a later --resume run retries them).

        Returns (records, tokens).
        """
        compact_input = [{
            "input_index": index,
            "package_name": package_name,
            "rule_id": rule.get("rule_id"),
            "rule_name": rule["rule_name"],
            "dialect": rule.get("dialect") or package_dialect or "Unknown",
            "original_drl": rule["original_drl"],
            "helper_functions": list(rule.get("helper_functions", {}).values()),
        } for index, rule in enumerate(rules, start=1)]

        last_error = None
        last_records = None
        total_tokens = {"input": 0, "output": 0, "thinking": 0}

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                output_rules, tokens = self._call(compact_input, len(rules))
                for k in total_tokens:
                    total_tokens[k] += tokens[k]

                records = [
                    self._finalise(source_rule, converted, package_name, package_dialect)
                    for source_rule, converted in zip(rules, output_rules)
                ]
                invalid = [r for r in records if r["extraction_quality"].get("validation_errors")]
                if not invalid:
                    return records, total_tokens

                last_records = records
                last_error = ValueError(
                    "Schema validation failed: "
                    + "; ".join(invalid[0]["extraction_quality"]["validation_errors"][:3])
                )
                # Schema errors get at most 2 retries; no long back-off needed.
                if attempt >= 3:
                    return records, total_tokens

            except Exception as exc:
                last_error = exc
                if attempt < MAX_RETRIES:
                    delay = RETRY_BASE_SECONDS * (2 ** (attempt - 1))
                    if _is_rate_limit(exc):
                        delay = max(delay, 15) * 2
                    time.sleep(min(delay, 120) + random.uniform(0, 1))

        if last_records is not None:
            return last_records, total_tokens
        raise RuntimeError(
            f"Gemini conversion failed after {MAX_RETRIES} attempts: {last_error}"
        )

    @staticmethod
    def _finalise(source_rule, converted, package_name, package_dialect):
        """Add system fields, ground codes and validate one record."""
        if not isinstance(converted, dict):
            converted = {}

        helpers = source_rule.get("helper_functions", {})
        record = {
            "rule_id": source_rule.get("rule_id"),
            "rule_name": source_rule["rule_name"],
            "package_name": package_name,
            "region": REGION,
        }
        record.update({k: v for k, v in converted.items() if k not in record})
        record["source"] = {
            "file": source_rule["source_file"],
            "dialect": source_rule.get("dialect") or package_dialect or "Unknown",
            "original_drl": source_rule["original_drl"],
            "helper_functions": sorted(helpers),
        }
        record["conversion"] = {
            "prompt_version": PROMPT_VERSION,
            "model": GEMINI_MODEL,
            "converted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }

        quality = record.get("extraction_quality")
        if not isinstance(quality, dict):
            quality = record["extraction_quality"] = {}
        quality.setdefault("requires_review", False)
        quality.setdefault("review_reasons", [])
        if not isinstance(quality["review_reasons"], list):
            quality["review_reasons"] = [str(quality["review_reasons"])]

        # A message with {placeholders} is dynamic: outcome keeps null (strict
        # rule), the template lives in retrieval.*_message_template.
        outcome = record.get("outcome")
        retrieval = record.get("retrieval")
        if isinstance(outcome, dict):
            for key in ("short_message", "long_message"):
                message = outcome.get(key)
                if isinstance(message, str) and "{" in message and "}" in message:
                    outcome[key] = None
                    if isinstance(retrieval, dict) and not retrieval.get(f"{key}_template"):
                        retrieval[f"{key}_template"] = message
                    quality["review_reasons"].append(
                        f"{key} is built dynamically; see retrieval.{key}_template."
                    )

        removed = drop_ungrounded_codes(
            record, source_rule["original_drl"] + "\n" + "\n".join(helpers.values())
        )
        if removed:
            quality["review_reasons"].append(
                "Removed codes not found in the DRL: " + ", ".join(removed)
            )

        quality["status"] = "needs_review"  # provisional; final value set below
        errors = validate_rule(record, DENIAL_CATEGORIES)
        quality["validation_errors"] = errors
        if errors:
            quality["requires_review"] = True
        quality["status"] = (
            "needs_review" if errors or quality.get("requires_review") else "schema_valid"
        )
        return record
