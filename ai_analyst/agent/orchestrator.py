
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

    def retrieve_rules(self, query):

        docs = self.retriever.invoke(query)

        return self.serialize_docs(docs)

    def run(self, claim_context, predictions, shap, claim_intelligence=None):

        # 1-2. Retrieve Thynk knowledge.
        # With the claim, use the shared claim query (rag/claim_query.py):
        # SHAP drivers with claim values lead, Thynk fired rules support.
        if claim_intelligence is not None and hasattr(self.retriever, "retrieve_for_claim"):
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
