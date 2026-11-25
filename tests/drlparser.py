import re
import json
import sys
from pathlib import Path


class DRLParser:

    def extract_rules(self, text):
        pattern = r"rule\s+['\"](.*?)['\"].*?when(.*?)then(.*?)end"
        matches = re.findall(pattern, text, re.S)

        rules = []
        for name, when_block, then_block in matches:
            rules.append({
                "rule_name": name.strip(),
                "when": when_block.strip(),
                "then": then_block.strip()
            })

        return rules


    def parse_binding(self, line):

        match = re.search(r"(\$\w+)\s*:\s*(\w+)\((.*?)\)", line)

        if not match:
            return None

        variable = match.group(1)
        fact = match.group(2)
        conditions = match.group(3)

        return variable, fact, conditions


    def split_conditions(self, condition_string):

        if not condition_string:
            return []

        parts = re.split(r",(?=(?:[^()]*\([^()]*\))*[^()]*$)", condition_string)

        return [p.strip() for p in parts if p.strip()]


    def parse_when(self, when_text):

        facts = {}

        lines = [l.strip() for l in when_text.split("\n") if l.strip()]

        for line in lines:

            binding = self.parse_binding(line)

            if binding:
                variable, fact, conditions = binding

                facts[fact] = {
                    "bind": variable,
                    "conditions": self.split_conditions(conditions)
                }

                continue


            match = re.search(r"(\w+)\((.*?)\)", line)

            if match:
                fact = match.group(1)
                cond = match.group(2)

                if fact not in facts:
                    facts[fact] = {"conditions": []}

                facts[fact]["conditions"].extend(
                    self.split_conditions(cond)
                )


            if line.startswith("exists("):

                fact_match = re.search(r"exists\((\w+)\((.*?)\)\)", line)

                if fact_match:
                    fact = fact_match.group(1)
                    cond = fact_match.group(2)

                    facts[fact] = {
                        "exists": True,
                        "conditions": self.split_conditions(cond)
                    }

        return facts


    def parse_then(self, then_text):

        action = {}

        outcome_match = re.search(
            r"(\$\w+)\.addOutcome\((.*?)\)",
            then_text,
            re.S
        )

        if outcome_match:

            target = outcome_match.group(1)
            params = outcome_match.group(2)

            parts = [p.strip().strip('"') for p in params.split(",")]

            action = {
                "type": "addOutcome",
                "target": target
            }

            if len(parts) >= 1:
                action["severity"] = parts[0]

            if len(parts) >= 3:
                action["message_short"] = parts[2]

            if len(parts) >= 4:
                action["message_long"] = parts[3]

        else:
            action = {"raw_action": then_text.strip()}

        return action


    def convert_rule(self, rule):

        facts = self.parse_when(rule["when"])
        action = self.parse_then(rule["then"])

        description = action.get("message_short", "")

        return {
            "rule_name": rule["rule_name"],
            "facts": facts,
            "action": action,
            "description": description
        }


    def convert_file(self, path):
        try:
            text = Path(path).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = Path(path).read_text(encoding="cp1252")
        
        rules = self.extract_rules(text)
        json_rules = []
        for rule in rules:
            json_rules.append(self.convert_rule(rule))
        return json_rules


def main():

    if len(sys.argv) < 2:
        print("Usage:")
        print("python drl2json_parser.py input.drl [output.json]")
        sys.exit(1)

    input_path = Path(sys.argv[1])

    if not input_path.exists():
        print(f"File not found: {input_path}")
        sys.exit(1)

    if len(sys.argv) >= 3:
        output_path = Path(sys.argv[2])
    else:
        output_path = input_path.with_suffix(".json")

    parser = DRLParser()

    rules = parser.convert_file(input_path)

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(rules, f, indent=2)

    print(f"Converted {len(rules)} rules")
    print(f"Output file: {output_path}")


if __name__ == "__main__":
    main()