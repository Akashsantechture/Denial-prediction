
import json

from .rule_matching_agent import RuleMatchingAgent
from .gap_analyser_agent import GapAnalyserAgent
from .sme_agent import SMEAgent


class SMEOrchestrator:

    def __init__(self, llm, retriever):

        self.retriever = retriever

        self.rule_agent = RuleMatchingAgent(llm)
        self.gap_agent = GapAnalyserAgent(llm)
        self.sme_agent = SMEAgent(llm)

    @classmethod
    def from_config(cls, region="uae", provider=None, model=None, top_k=6):
        """
        Build the orchestrator with the configured LangChain chat model
        (see llm_factory.py) and the Thynk rule retriever for a region.
        """
        from .llm_factory import get_chat_model
        from .thynk_retriever import ThynkRuleRetriever

        llm = get_chat_model(provider=provider, model=model)
        retriever = ThynkRuleRetriever(region=region, top_k=top_k)
        return cls(llm, retriever)

    @staticmethod
    def serialize_docs(docs):

        output = []

        for doc in docs:
            output.append({
                "content": doc.page_content,
                "metadata": doc.metadata
            })

        return output

    @staticmethod
    def _ensure_fired_rules(matching_result, rules):
        """Every rule Thynk fired is a confirmed violation. If the model left
        one out, add it from the rule's own message so it is never lost."""
        from .agent_schemas import RuleFinding

        fired_note = "Fired by the Thynk rule engine on this claim"
        reported = {f.rule_id: f for f in matching_result.findings}
        for rule in rules:
            meta = rule.get("metadata") or {}
            rule_id = meta.get("rule_id")
            if meta.get("source") != "thynk_fired" or not rule_id:
                continue
            message = meta.get("short_message") or meta.get("long_message") or meta.get("title") or ""
            if "{" in message or "$" in message:   # unfilled template: prefer the full message
                message = meta.get("long_message") or meta.get("title") or message
            finding = reported.get(rule_id)
            if finding is not None:
                if not finding.violation:
                    # The model argued the claim passes a rule Thynk fired:
                    # its reasoning contradicts the engine, so show the
                    # rule's own message instead.
                    finding.explanation = message or fired_note + "."
                    finding.evidence = [fired_note] + [e for e in finding.evidence if e != fired_note][:1]
                finding.applicability, finding.violation = "APPLICABLE", True
                continue
            matching_result.findings.append(RuleFinding(
                rule_id=rule_id,
                rule_name=meta.get("rule_name"),
                applicability="APPLICABLE",
                violation=True,
                severity=meta.get("severity"),
                affected_object=meta.get("object_type") or None,
                evidence=[fired_note],
                explanation=message or fired_note + ".",
            ))
        return matching_result

    def _check_against_engine(self, matching_result, rules, claim_intelligence):
        """A knowledge-base rule may only stay "violated" if the facts agree.

        1. Preconditions: the rule's DRL needs codes / a provider the claim
           does not have -> NOT_APPLICABLE (it cannot fire).
        2. Engine: Thynk ran on this claim, the rule is in its rule set and
           runs in the validation context used, yet it did not fire -> the
           claim passes it. Rules that read the patient's other claims
           (history) become UNCERTAIN instead: the engine saw only this claim.
        Rules without a DRL keep the model's verdict.
        """
        from ..rag.claim_query import RULE_ID_RE, build_claim_query
        from ..rag.rule_search import preconditions_status
        from ..thynk_config import region_config

        if not claim_intelligence:
            return matching_result
        meta_by_id = {(r.get("metadata") or {}).get("rule_id"): r.get("metadata") or {} for r in rules}
        cq = build_claim_query(claim_intelligence)

        thynk = claim_intelligence.get("thynk_validation") or {}
        engine_ran = bool(thynk.get("found"))
        fired = set()
        for item in thynk.get("all") or []:
            m = RULE_ID_RE.search(str(item.get("ruleId") or ""))
            if m:
                fired.add(m.group(0))
        region = getattr(self.retriever, "region", "uae")
        context = str(region_config(region)["params"].get("validationType") or "").lower()

        for f in matching_result.findings:
            meta = meta_by_id.get(f.rule_id)
            if not f.violation or meta is None or meta.get("source") == "thynk_fired":
                continue
            if f.rule_id in fired:
                continue
            status, reason = preconditions_status(meta, cq)
            if status == "unmet":
                f.applicability, f.violation = "NOT_APPLICABLE", False
                f.explanation = f"Cannot fire on this claim: the {reason}."
                f.evidence = [reason[:1].upper() + reason[1:] + " [rule code]"]
                continue
            if not (engine_ran and meta.get("has_drl")):
                continue
            contexts = [c.strip().lower() for c in str(meta.get("engine_contexts") or "").split(",") if c.strip()]
            if contexts and context not in contexts:
                continue                    # the engine never runs it in this context
            note = "Not fired by the Thynk rule engine on this claim"
            if meta.get("engine_history"):
                f.applicability, f.violation = "UNCERTAIN", False
                f.explanation = (
                    "Thynk did not fire this rule on this claim, but the rule also checks the "
                    "patient's other claims, which this check cannot see. "
                    + (f.explanation or "")
                ).strip()
                f.evidence = [note] + [e for e in f.evidence if e != note][:2]
            else:
                f.applicability, f.violation = "APPLICABLE", False
                f.explanation = (
                    "The Thynk rule engine evaluated this rule on the claim and it did not fire, "
                    "so the claim passes it."
                )
                f.evidence = [note]
        return matching_result

    def retrieve_rules(self, query):

        docs = self.retriever.invoke(query)

        return self.serialize_docs(docs)

    def run(self, claim_context, predictions, shap, claim_intelligence=None):

        # 1-2. Retrieve Thynk knowledge.
        # With the claim, use the shared claim query (rag/claim_query.py):
        # SHAP drivers with claim values lead, Thynk fired rules support.
        # The agents get the rules this claim could violate (every Thynk-fired
        # rule, the best rule per SHAP driver, rules naming the claim's codes),
        # not just the rules nearest in meaning.
        if claim_intelligence is not None and hasattr(self.retriever, "retrieve_candidates_for_claim"):
            rules = self.serialize_docs(self.retriever.retrieve_candidates_for_claim(claim_intelligence))
        elif claim_intelligence is not None and hasattr(self.retriever, "retrieve_for_claim"):
            rules = self.serialize_docs(self.retriever.retrieve_for_claim(claim_intelligence))
        else:
            retrieval_query = f"""
            UAE healthcare claim analysis.

            Claim context:
            {claim_context}

            Predicted denial:
            {predictions}

            Important SHAP contributors:
            {shap}

            Find relevant Thynk rules covering the
            claim conditions, denial reasons and risk factors.
            """
            rules = self.retrieve_rules(retrieval_query)

        # 3. Rule Matching Agent
        matching_result = self.rule_agent.run(
            claim_context,
            predictions,
            shap,
            rules
        )

        matching_result = self._ensure_fired_rules(matching_result, rules)
        matching_result = self._check_against_engine(matching_result, rules, claim_intelligence)

        # 4. Gap Analysis Agent
        gap_result = self.gap_agent.run(
            claim_context,
            predictions,
            shap,
            rules,
            matching_result.model_dump()
        )

        # 5. Main SME Agent
        sme_result = self.sme_agent.run(
            claim_context,
            predictions,
            shap,
            matching_result.model_dump(),
            gap_result.model_dump(),
            rules,
        )

        # 6. Consolidated report
        return {
            "status": "completed",

            "knowledge_base": {
                "retrieved_rules_count": len(rules),
                "retrieved_rules": rules
            },

            "rule_matching": matching_result.model_dump(),

            "gap_analysis": gap_result.model_dump(),

            "sme_analysis": sme_result.model_dump(),

            "new_conditions_status": "PENDING_SME_APPROVAL"
            if sme_result.uncovered_conditions
            else "NO_NEW_CONDITIONS"
        }
