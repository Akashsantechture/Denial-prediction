import re
from pathlib import Path


def _lex_identifiers(text: str):
    """
    Return identifier tokens with source offsets, while ignoring:
      - single/double quoted strings
      - // line comments
      - /* block comments */
    This avoids treating 'end' or 'rule' inside comments/messages as syntax.
    """
    tokens = []
    i, n = 0, len(text)

    while i < n:
        ch = text[i]

        # Line comment
        if text.startswith("//", i):
            j = text.find("\n", i + 2)
            i = n if j == -1 else j + 1
            continue

        # Block comment
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j == -1 else j + 2
            continue

        # Quoted strings (including escaped quotes)
        if ch in ("'", '"'):
            quote = ch
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == quote:
                    i += 1
                    break
                i += 1
            continue

        if ch.isalpha() or ch == "_":
            start = i
            i += 1
            while i < n and (text[i].isalnum() or text[i] in "_$"):
                i += 1
            tokens.append((text[start:i], start, i))
            continue

        i += 1

    return tokens


# DRL allows single or double quotes: dialect 'mvel' / dialect "java".
_DIALECT_RE = re.compile(r'^\s*dialect\s+["\']([^"\']+)["\']', re.MULTILINE | re.IGNORECASE)

# Rule names start with their THYNK ID, e.g. "J384.03_Maternity_..." -> "J384.03".
_RULE_ID_RE = re.compile(r'^([A-Za-z]{0,4}\d+(?:\.\d+)*)(?=[_\s-]|$)')


def extract_rule_id(rule_name: str):
    """Return the ID prefix of a rule name, or None if it has none."""
    match = _RULE_ID_RE.match(rule_name.strip())
    return match.group(1) if match else None


def _skip_string_or_comment(text: str, i: int) -> int:
    """If text[i] starts a string or comment, return the index after it."""
    if text.startswith("//", i):
        j = text.find("\n", i + 2)
        return len(text) if j == -1 else j + 1
    if text.startswith("/*", i):
        j = text.find("*/", i + 2)
        return len(text) if j == -1 else j + 2
    if text[i] in ("'", '"'):
        quote, i = text[i], i + 1
        while i < len(text):
            if text[i] == "\\":
                i += 2
                continue
            if text[i] == quote:
                return i + 1
            i += 1
        return i
    return -1


_FUNCTION_RE = re.compile(
    r'^[ \t]*function\s+[\w<>\[\].,\s]+?\s+(\w+)\s*\(', re.MULTILINE
)


def extract_functions(text: str):
    """
    Return {function_name: full_source} for every DRL `function` block,
    matching braces while ignoring strings and comments.
    """
    functions = {}
    for match in _FUNCTION_RE.finditer(text):
        name = match.group(1)
        i = text.find("{", match.end())
        if i == -1:
            continue
        depth, j = 0, i
        while j < len(text):
            skipped = _skip_string_or_comment(text, j)
            if skipped != -1:
                j = skipped
                continue
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    functions[name] = text[match.start():j + 1].strip()
                    break
            j += 1
    return functions


def functions_used_by(rule_drl: str, functions: dict):
    """Return {name: source} for the helper functions a rule calls."""
    return {
        name: source for name, source in functions.items()
        if re.search(r'(?<![\w.])' + re.escape(name) + r'\s*\(', rule_drl)
    }


def _extract_rule_name(rule_header: str, fallback: str):
    # Common DRL form: rule "Rule Name"
    match = re.search(r'\brule\s+(?:"((?:\\.|[^"])*)"|\'((?:\\.|[^\'])*)\'|([^\s]+))',
                      rule_header, flags=re.IGNORECASE)
    if not match:
        return fallback
    return next((g for g in match.groups() if g is not None), fallback)


def extract_rules(text: str, package_name: str, source_file: str):
    """
    Extract rule blocks using lexical keyword positions.
    Returns records containing the complete source block and WHEN/THEN text.
    """
    tokens = _lex_identifiers(text)
    rule_tokens = [
        (idx, tok) for idx, tok in enumerate(tokens)
        if tok[0].lower() == "rule"
    ]

    rules = []
    for position, (token_index, rule_token) in enumerate(rule_tokens):
        next_rule_start = (
            rule_tokens[position + 1][1][1]
            if position + 1 < len(rule_tokens)
            else len(text)
        )

        # Find the first WHEN, THEN, END after this rule and before next rule.
        when_tok = then_tok = end_tok = None
        for token in tokens[token_index + 1:]:
            word, start, end = token
            if start >= next_rule_start:
                break
            lower = word.lower()
            if when_tok is None and lower == "when":
                when_tok = token
            elif when_tok is not None and then_tok is None and lower == "then":
                then_tok = token
            elif then_tok is not None and lower == "end":
                end_tok = token
                break

        if not (when_tok and then_tok and end_tok):
            continue

        rule_start = rule_token[1]
        rule_end = end_tok[2]
        header = text[rule_start:when_tok[1]]
        when_text = text[when_tok[2]:then_tok[1]].strip()
        then_text = text[then_tok[2]:end_tok[1]].strip()
        full_block = text[rule_start:rule_end].strip()

        if not when_text or not then_text:
            continue

        rule_name = _extract_rule_name(header, f"unnamed_rule_{len(rules)+1}")
        dialect_match = _DIALECT_RE.search(header)

        rules.append({
            "package_name": package_name,
            "source_file": source_file,
            "rule_name": rule_name,
            "rule_id": extract_rule_id(rule_name),
            "dialect": dialect_match.group(1) if dialect_match else None,
            "rule_header": header.strip(),
            "when_block": when_text,
            "then_block": then_text,
            "original_drl": full_block,
            "source_start": rule_start,
            "source_end": rule_end
        })

    return rules


def extract_package_metadata(text: str):
    package_match = re.search(
        r'^\s*package\s+([A-Za-z0-9_.]+)',
        text,
        flags=re.MULTILINE
    )
    # Package dialect = first dialect declaration in the file (package-level or
    # the first rule's). Each rule also carries its own dialect.
    dialect_match = _DIALECT_RE.search(text)
    return {
        "declared_package": package_match.group(1) if package_match else None,
        "dialect": dialect_match.group(1) if dialect_match else None
    }
