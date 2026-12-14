"""
drl_preconditions.py

Reads, from a Thynk rule's executable DRL condition (the "when" block), the
facts a claim must contain for the rule to fire at all, so a rule whose
preconditions the claim cannot meet is never shown as "violated".

    pre = extract_preconditions(when_block)
    {
      "activity_any_of":  [["84466"], ["83550"]],  # each group: the claim needs
                                                   # an activity with one of
                                                   # these codes (all groups)
      "diagnosis_any_of": [],                      # same, for diagnosis codes
      "provider_any_of":  [["DHA-F-0881837"]],     # facility / provider licence
    }
    profile = engine_profile(when_block)
    {
      "contexts":     ["Auditing", "Billing", ...],  # Thynk validation contexts
                                                     # the rule runs in ([] = any)
      "uses_history": False,                         # reads the patient's other
                                                     # claims (XClaim, FActivity...)
    }

Only conditions that are certain are kept. A requirement is taken from a fact
pattern only when the pattern is required as such: at the top level of the
condition or inside exists(...), never under not(...), accumulate(...),
forall(...) or an "or". Inside the pattern, only a code / provider test that
compares with fixed strings counts:

    code == "X"           code in ("X", "Y")      code.equals("X")
    "X".equals(code)      code.startsWith("X")    ("X*" = prefix)
    code == "X" || code == "Y"                     ($c:code bindings too)

Anything else (CodeGroup lookups, variables, negations) adds no requirement,
so the check can only make a rule "unknown", never wrongly "unmet".
"""

import re

_LINE_COMMENT = re.compile(r"//[^\n]*")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_STRING = re.compile(r'"([^"]*)"')

# Fact type -> (requirement key, field holding the code / licence).
FACTS = {
    "Activity": ("activity_any_of", "code"),
    "Diagnosis": ("diagnosis_any_of", "code"),
    "Claim": ("provider_any_of", "providerID"),
    "Facility": ("provider_any_of", "license"),
}
_PATTERN = re.compile(r"(?:\$\w+\s*:\s*)?\b(" + "|".join(FACTS) + r")\s*\(")

# Facts holding the patient's other claims (history) or resubmission data.
HISTORY_FACTS = re.compile(
    r"\b(?:X|F)(?:Claim|Activity|Encounter|Diagnosis|Observation)\s*\(|\bResubmission\s*\("
)
_CONTEXT = re.compile(r"\bContext\s*\.\s*(\w+)")


def _clean(when_block):
    text = _BLOCK_COMMENT.sub("", when_block or "")
    return _LINE_COMMENT.sub("", text)


def _parens(text):
    """Match every "(" outside string literals with its ")".

    Returns (close, enclosing): close[pos] is the matching ")" and
    enclosing[pos] the words before the "(" around it, outermost first.
    """
    stack, close, enclosing = [], {}, {}
    in_str = False
    for i, ch in enumerate(text):
        if ch == '"' and (i == 0 or text[i - 1] != "\\"):
            in_str = not in_str
        elif in_str:
            continue
        elif ch == "(":
            word = re.search(r"(\w*)\s*$", text[max(0, i - 40):i]).group(1)
            enclosing[i] = [w for _, w in stack]
            stack.append((i, word))
        elif ch == ")" and stack:
            j, _ = stack.pop()
            close[j] = i
    return close, enclosing


def _split_top(text, separators):
    """Split at separators that sit outside parentheses and strings."""
    parts, depth, in_str, start, i = [], 0, False, 0, 0
    while i < len(text):
        ch = text[i]
        if ch == '"' and (i == 0 or text[i - 1] != "\\"):
            in_str = not in_str
        elif not in_str:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif depth == 0:
                sep = next((s for s in separators if text.startswith(s, i)), None)
                if sep:
                    parts.append(text[start:i])
                    i += len(sep)
                    start = i
                    continue
        i += 1
    parts.append(text[start:])
    return [p.strip() for p in parts if p.strip()]


def _unwrap(text):
    text = text.strip()
    while text.startswith("(") and text.endswith(")"):
        close, _ = _parens(text)
        if close.get(0) != len(text) - 1:
            break
        text = text[1:-1].strip()
    return text


def _literal_values(disjunct, names):
    """The fixed strings a single test compares the field with, else None."""
    f = "(?:" + "|".join(re.escape(n) for n in names) + ")"
    d = _unwrap(disjunct)
    for pattern, prefix in (
        (rf'^{f}\s*==\s*"([^"]+)"$', False),
        (rf'^"([^"]+)"\s*==\s*{f}$', False),
        (rf'^{f}\s*\.\s*equals\(\s*"([^"]+)"\s*\)$', False),
        (rf'^"([^"]+)"\s*\.\s*equals\(\s*{f}\s*\)$', False),
        (rf'^{f}\s*\.\s*startsWith\(\s*"([^"]+)"\s*\)$', True),
    ):
        m = re.match(pattern, d)
        if m:
            return [m.group(1).strip() + ("*" if prefix else "")]
    m = re.match(rf"^{f}\s+in\s*\((.*)\)$", d, re.DOTALL)
    if m and re.fullmatch(r'\s*"[^"]+"(\s*,\s*"[^"]+")*\s*', m.group(1)):
        return [v.strip() for v in _STRING.findall(m.group(1))]
    return None


def _pattern_requirement(body, field):
    """Codes one fact pattern requires, from its first fixed-string test."""
    names = [field] + ["$" + v for v in re.findall(r"\$(\w+)\s*:\s*" + field + r"\b", body)]
    for constraint in _split_top(body, (",", "&&")):
        disjuncts = _split_top(_unwrap(constraint), ("||",))
        values = []
        for d in disjuncts:
            got = _literal_values(d, names)
            if got is None:
                values = None
                break
            values += got
        if values:
            return sorted(set(values))
    return None


def _has_top_level_or(text):
    for m in re.finditer(r"\bor\b", text):
        before = text[:m.start()]
        if before.count("(") == before.count(")") and before.count('"') % 2 == 0:
            return True
    return False


def extract_preconditions(when_block):
    text = _clean(when_block)
    result = {"activity_any_of": [], "diagnosis_any_of": [], "provider_any_of": []}
    if _has_top_level_or(text):
        return result                      # alternatives: nothing is certain
    close, enclosing = _parens(text)

    for m in _PATTERN.finditer(text):
        open_pos = m.end() - 1
        if open_pos not in close or open_pos not in enclosing:
            continue                       # inside a string, or unbalanced
        if any(w != "exists" for w in enclosing[open_pos]):
            continue                       # under not / accumulate / forall ...
        if re.search(r"(\bnot|\bor|\band|\|\||&&|!)\s*$", text[:m.start()]):
            continue
        if re.match(r"\s*(\bor\b|\|\|)", text[close[open_pos] + 1:]):
            continue
        key, field = FACTS[m.group(1)]
        values = _pattern_requirement(text[open_pos + 1:close[open_pos]], field)
        if values and values not in result[key]:
            result[key].append(values)
    return result


def engine_profile(when_block):
    text = _clean(when_block)
    return {
        "contexts": sorted(set(_CONTEXT.findall(text))),
        "uses_history": bool(HISTORY_FACTS.search(text)),
    }
