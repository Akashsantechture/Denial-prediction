
from typing import Optional, Literal
from pydantic import BaseModel, Field


class RuleFinding(BaseModel):
    rule_id: str
    rule_name: Optional[str] = None
    applicability: Literal["APPLICABLE", "NOT_APPLICABLE", "UNCERTAIN"]
    violation: bool
    severity: Optional[str] = None
    affected_object: Optional[str] = None
    evidence: list[str] = Field(default_factory=list)
    explanation: str


class RuleMatchingResult(BaseModel):
    status: str
    findings: list[RuleFinding] = Field(default_factory=list)
    uncovered_risks: list[str] = Field(default_factory=list)


class GapFinding(BaseModel):
    condition: str
    affected_fields: list[str] = Field(default_factory=list)
    risk_reason: str
    related_prediction: Optional[str] = None
    existing_rule_coverage: Literal[
        "NO_APPLICABLE_RULE_FOUND",
        "PARTIAL_COVERAGE",
        "INSUFFICIENT_EVIDENCE"
    ]
    evidence: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)


class GapAnalysisResult(BaseModel):
    status: str
    gaps: list[GapFinding] = Field(default_factory=list)
    analysis_summary: str


class ProposedCondition(BaseModel):
    condition_name: str
    business_problem: str

    trigger_fields: list[str]
    proposed_condition_logic: str

    expected_violation: str
    recommended_fix: str

    severity: Literal["HIGH", "MEDIUM", "LOW"]

    validation_examples: list[str] = Field(
        default_factory=list
    )

    evidence: list[str] = Field(default_factory=list)

    source_status: Literal[
        "OFFICIAL_SOURCE_VERIFIED",
        "BUSINESS_PROPOSAL_ONLY",
        "REQUIRES_REGULATORY_REVIEW"
    ]


class SMEAgentResult(BaseModel):
    overall_summary: str
    confirmed_violations: list[str] = Field(default_factory=list)
    uncovered_conditions: list[ProposedCondition] = Field(
        default_factory=list
    )
    corrective_actions: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    approval_status: Literal[
        "READY_FOR_SME_REVIEW",
        "NEEDS_MORE_EVIDENCE",
        "NO_NEW_CONDITION_REQUIRED"
    ]
