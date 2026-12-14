"""
drl_scope.py

Reads a Thynk rule's payer / receiver scope from its executable DRL
condition (the "when" block), not from the Jira documentation, which can be
out of date (J1723.01's documentation names receiver TPA029; its DRL has no
receiver condition at all).

    scope = extract_scope(when_block, helper_functions)
    {
      "receiver_in":     ["A001", "INS026"],   # rule fires only for these
      "receiver_not_in": [],                   # rule never fires for these
      "payer_in":        [],
      "payer_not_in":    [],
      "scope":           "limited" | "all" | "dynamic",
    }

"dynamic" means the DRL compares the payer or receiver with something only
known at run time (a database value, another field, a prefix test), so the
scope cannot be read statically and the rule must never be filtered out.

Understood forms (field = receiverID or payerID, or a variable bound to it):
    field == "X"             field != "X"
    field in ("X", "Y")      field not in ("X", "Y")
    field.equals("X")        !field.equals("X")    "X".equals(field)
    IsDamanThiqa(field)      !IsDamanThiqa(field)  (helper holding fixed IDs)
    not Header(...)          (inverts the conditions on that line)
    field != null            (null guard, ignored)
"""

import re

FIELDS = {"receiverID": "receiver", "payerID": "payer"}

_STRING = re.compile(r'"([^"]*)"')
_LINE_COMMENT = re.compile(r"//[^\n]*")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)


def helper_id_lists(helper_functions):
    """Helper name -> IDs, for helpers that only test a fixed list of
    strings (IsDamanThiqa). Helpers with other logic are left out."""
    lists = {}
    for name, body in (helper_functions or {}).items():
        if not name.startswith("Is"):
            continue
        inner = body.split("{", 1)[-1]
        ids = re.findall(r'"([^"]+)"\s*\.equals\(\s*\w+\s*\)', inner)
        ids += re.findall(r'\w+\s*\.equals\(\s*"([^"]+)"\s*\)', inner)
        # Only a pure list test qualifies: no other calls or branching.
        residue = re.sub(r'"[^"]*"\s*\.equals\(\s*\w+\s*\)|\w+\s*\.equals\(\s*"[^"]*"\s*\)', "", inner)
        if ids and not re.search(r"\b(if|for|while|substring|startsWith|contains|asList|DB)\b", residue):
            lists[name] = sorted(set(ids))
    return lists


def _bindings(text):
    """Variable name -> field, from "$r : receiverID" style bindings."""
    out = {}
    for var, field in re.findall(r"\$(\w+)\s*:\s*(receiverID|payerID)\b", text):
        out["$" + var] = FIELDS[field]
    return out


def extract_scope(when_block, helper_functions=None, helper_lists=None):
    text = _BLOCK_COMMENT.sub("", when_block or "")
    text = _LINE_COMMENT.sub("", text)
    if helper_lists is None:
        helper_lists = helper_id_lists(helper_functions)

    names = dict(FIELDS)
    names.update(_bindings(text))       # "$receiverID" -> receiver, "$r" -> receiver
    alternatives = sorted(names, key=len, reverse=True)
    token_re = re.compile(
        r"(?<![\w$])(" + "|".join(re.escape(n) for n in alternatives) + r")(?!\w)"
    )

    sets = {k: set() for k in ("receiver_in", "receiver_not_in", "payer_in", "payer_not_in")}
    dynamic = False
    seen_any = False

    for line in text.splitlines():
        negated = bool(re.match(r"\s*not\b", line))
        for m in token_re.finditer(line):
            field = names[m.group(1)]
            before = line[:m.start()]
            after = line[m.end():]

            # Binding sites: "$r : receiverID" (either side of the colon).
            if re.match(r"\s*:", after) or re.search(r":\s*$", before):
                continue
            if re.match(r"\s*!=\s*null\b", after) or re.match(r"\s*==\s*null\b", after):
                continue

            seen_any = True
            include = exclude = None
            helper = re.search(r"(!?)\s*(\w+)\(\s*$", before)

            if mm := re.match(r'\s*==\s*"([^"]*)"', after):
                include = [mm.group(1)]
            elif mm := re.match(r'\s*!=\s*"([^"]*)"', after):
                exclude = [mm.group(1)]
            elif mm := re.match(r"\s+not\s+in\s*\(([^)]*)\)", after):
                exclude = _STRING.findall(mm.group(1))
            elif mm := re.match(r"\s+in\s*\(([^)]*)\)", after):
                include = _STRING.findall(mm.group(1))
            elif mm := re.match(r'\s*\.equals\(\s*"([^"]*)"\s*\)', after):
                ids = [mm.group(1)]
                include, exclude = (None, ids) if re.search(r"!\s*$", before) else (ids, None)
            elif mm := re.search(r'(!?)\s*"([^"]*)"\s*\.equals\(\s*$', before):
                ids = [mm.group(2)]
                include, exclude = (None, ids) if mm.group(1) else (ids, None)
            elif helper and helper.group(2) in helper_lists and re.match(r"\s*\)", after):
                ids = helper_lists[helper.group(2)]
                include, exclude = (None, ids) if helper.group(1) else (ids, None)
            else:
                dynamic = True
                continue

            if negated:
                include, exclude = exclude, include
            if include:
                sets[f"{field}_in"].update(include)
            if exclude:
                sets[f"{field}_not_in"].update(exclude)

    result = {k: sorted(v) for k, v in sets.items()}
    if dynamic:
        result["scope"] = "dynamic"
    elif any(result.values()):
        result["scope"] = "limited"
    else:
        result["scope"] = "all"
    result["has_payer_condition"] = seen_any or dynamic
    return result
