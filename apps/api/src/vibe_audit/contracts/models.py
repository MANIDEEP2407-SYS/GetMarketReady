from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

HYPOTHESIS_MAX_CONFIDENCE = 0.6
CERTAIN_ENOUGH = 0.8

Text = Annotated[str, Field(min_length=1)]
Unit = Annotated[float, Field(ge=0, le=1)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AgentId(StrEnum):
    NETWORK = "network"
    SECURITY = "security"
    FUNCTIONAL = "functional"
    PRODUCT = "product"


class EvidenceMethod(StrEnum):
    STATIC_ANALYSIS = "static_analysis"  # a tool or parser read the source
    RUNTIME_OBSERVATION = "runtime_observation"  # captured from a running target
    TEST_EXECUTION = "test_execution"  # a test ran and its outcome was recorded
    MODEL_INFERENCE = "model_inference"  # a language model's reasoning


DETERMINISTIC = frozenset(EvidenceMethod) - {EvidenceMethod.MODEL_INFERENCE}
AT_RUNTIME = frozenset({EvidenceMethod.RUNTIME_OBSERVATION, EvidenceMethod.TEST_EXECUTION})


class Observation(StrEnum):
    STATIC = "static"
    RUNTIME = "runtime"


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFORMATIONAL = "informational"


class Verification(StrEnum):
    VERIFIED = "verified"
    HYPOTHESIS = "hypothesis"
    DISPUTED = "disputed"
    REFUTED = "refuted"


class TestStatus(StrEnum):
    __test__ = False

    PASSED = "passed"
    FAILED = "failed"
    PARTIAL = "partially_passed"
    NOT_IMPLEMENTED = "not_implemented"
    BLOCKED = "blocked"
    NOT_TESTED = "not_tested"


class FeatureClass(StrEnum):
    ESSENTIAL = "essential"
    VALUABLE = "valuable"
    OPTIONAL = "optional"
    REDUNDANT = "redundant"
    UNNECESSARY = "unnecessary"
    HARMFUL = "harmful"


class Budget(Contract):
    max_seconds: Annotated[int, Field(gt=0)]
    max_model_tokens: Annotated[int, Field(ge=0)]
    max_tool_calls: Annotated[int, Field(ge=0)]


class AgentTask(Contract):
    id: UUID
    audit_id: UUID
    agent: AgentId
    objective: Text
    inputs: dict[str, Any] = {}
    allowed_tools: list[str]
    active_testing_hosts: list[str] = []
    budget: Budget


class Evidence(Contract):
    id: UUID
    method: EvidenceMethod
    tool: Text
    tool_version: str | None = None
    summary: Text
    location: str | None = None
    artifact_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    captured_at: datetime


class Finding(Contract):
    id: UUID
    agent: AgentId
    rule: Text
    title: Text
    description: Text
    severity: Severity
    verification: Verification
    confidence: Unit
    observation: Observation
    component: Text
    impact: Text
    recommendation: Text
    reproduction: str | None = None
    evidence_ids: list[UUID] = []
    cvss_score: Annotated[float, Field(ge=0, le=10)] | None = None
    cvss_vector: Annotated[str, Field(pattern=r"^CVSS:(3\.[01]|4\.0)/")] | None = None

    @model_validator(mode="after")
    def _consistent(self) -> "Finding":
        if (self.cvss_score is None) != (self.cvss_vector is None):
            raise ValueError("a CVSS score and its vector must be given together")
        if (
            self.verification is Verification.HYPOTHESIS
            and self.confidence > HYPOTHESIS_MAX_CONFIDENCE
        ):
            raise ValueError(f"a hypothesis cannot exceed {HYPOTHESIS_MAX_CONFIDENCE} confidence")
        return self


class CoverageItem(Contract):
    check: Text
    performed: bool
    reason: str | None = None

    @model_validator(mode="after")
    def _explained(self) -> "CoverageItem":
        if not self.performed and not self.reason:
            raise ValueError("a check that was not performed needs a reason")
        return self


class TestCaseResult(Contract):
    __test__ = False

    id: UUID
    requirement_id: UUID | None
    feature: Text
    expected: Text
    actual: str | None = None
    status: TestStatus
    reason: str | None = None
    evidence_ids: list[UUID] = []

    @model_validator(mode="after")
    def _earned(self) -> "TestCaseResult":
        if self.status in (TestStatus.PASSED, TestStatus.FAILED, TestStatus.PARTIAL):
            if not self.evidence_ids or not self.actual:
                raise ValueError(f"'{self.status}' needs an observed result and evidence")
        elif not self.reason:
            raise ValueError(f"'{self.status}' needs a reason")
        return self


class FeatureAssessment(Contract):
    feature: Text
    requirement_id: UUID | None
    classification: FeatureClass
    rationale: Text
    certainty: Unit
    needs_user_confirmation: bool
    evidence_ids: list[UUID] = []

    @model_validator(mode="after")
    def _cautious(self) -> "FeatureAssessment":
        negative = self.classification in (
            FeatureClass.REDUNDANT,
            FeatureClass.UNNECESSARY,
            FeatureClass.HARMFUL,
        )
        if negative and self.certainty < CERTAIN_ENOUGH and not self.needs_user_confirmation:
            raise ValueError("an uncertain negative classification needs user confirmation")
        return self


class AgentResult(Contract):
    task_id: UUID
    agent: AgentId
    evidence: list[Evidence] = []
    findings: list[Finding] = []
    tests: list[TestCaseResult] = []
    features: list[FeatureAssessment] = []
    coverage: list[CoverageItem]
    errors: list[str] = []

    @model_validator(mode="after")
    def _grounded(self) -> "AgentResult":
        methods = {e.id: e.method for e in self.evidence}

        def cited(ids: list[UUID], owner: str) -> set[EvidenceMethod]:
            if unknown := [i for i in ids if i not in methods]:
                raise ValueError(f"{owner} cites unknown evidence {unknown[0]}")
            return {methods[i] for i in ids}

        for finding in self.findings:
            used = cited(finding.evidence_ids, f"finding '{finding.title}'")
            if finding.verification is Verification.VERIFIED and not used & DETERMINISTIC:
                raise ValueError(f"'{finding.title}' is verified without deterministic evidence")
            if (
                finding.verification is Verification.VERIFIED
                and EvidenceMethod.MODEL_INFERENCE in used
            ):
                raise ValueError(f"'{finding.title}' is verified but rests on a model's opinion")
            if finding.observation is Observation.RUNTIME and not used & AT_RUNTIME:
                raise ValueError(f"'{finding.title}' claims runtime observation without any")
        for feature in self.features:
            cited(feature.evidence_ids, f"assessment of '{feature.feature}'")
        for test in self.tests:
            used = cited(test.evidence_ids, f"test '{test.expected}'")
            if test.evidence_ids and not used & AT_RUNTIME:
                raise ValueError(f"test '{test.expected}' has a result but was never executed")
        return self


class Deduction(Contract):
    finding_id: UUID
    points: Annotated[float, Field(gt=0)]
    reason: Text


class DimensionScore(Contract):
    dimension: AgentId
    rules_version: Text
    coverage: Unit
    value: Annotated[float, Field(ge=0, le=100)] | None
    withheld_reason: str | None = None
    deductions: list[Deduction] = []

    @model_validator(mode="after")
    def _honest(self) -> "DimensionScore":
        if self.value is None and not self.withheld_reason:
            raise ValueError("a withheld score needs a reason")
        if self.value is not None and self.coverage == 0:
            raise ValueError("a score needs coverage above zero")
        return self


class Relation(StrEnum):
    CORROBORATES = "corroborates"  # independent evidence agrees
    CONTRADICTS = "contradicts"  # independent evidence disagrees


class Reconciliation(Contract):
    """The Chief agent's view of one finding after comparing it with other evidence."""

    finding_id: UUID
    relation: Relation
    related_finding_id: UUID | None = None
    outcome: Verification  # the finding's verification after reconciliation
    note: Text
    evidence_ids: list[UUID] = []


class Readiness(Contract):
    """Overall readiness: a weighted mean of the scored dimensions, then capped by gates."""

    rules_version: Text
    value: Annotated[float, Field(ge=0, le=100)] | None
    withheld_reason: str | None = None
    provisional: bool
    caps: list[Text] = []  # each gate that applies, in words

    @model_validator(mode="after")
    def _honest(self) -> "Readiness":
        if self.value is None and not self.withheld_reason:
            raise ValueError("a withheld readiness needs a reason")
        return self


class SummaryClaim(Contract):
    """One sentence of the report summary and the findings it rests on."""

    text: Text
    finding_ids: Annotated[list[UUID], Field(min_length=1)]


class ChiefResult(Contract):
    """What the Chief agent adds to an audit. Everything must point at existing findings and
    evidence; reconciliation can lower a finding's standing but never raise it."""

    findings: dict[UUID, Verification]  # every finding in the audit and its verification
    evidence: frozenset[UUID]
    reconciliations: list[Reconciliation] = []
    scores: list["DimensionScore"] = []
    readiness: Readiness
    claims: list[SummaryClaim] = []

    @model_validator(mode="after")
    def _grounded(self) -> "ChiefResult":
        def known(finding_id: UUID, owner: str) -> Verification:
            if finding_id not in self.findings:
                raise ValueError(f"{owner} cites unknown finding {finding_id}")
            return self.findings[finding_id]

        rank = {
            Verification.VERIFIED: 3,
            Verification.HYPOTHESIS: 2,
            Verification.DISPUTED: 1,
            Verification.REFUTED: 0,
        }
        for r in self.reconciliations:
            before = known(r.finding_id, "a reconciliation")
            if r.related_finding_id is not None:
                known(r.related_finding_id, "a reconciliation")
            if unknown := [e for e in r.evidence_ids if e not in self.evidence]:
                raise ValueError(f"a reconciliation cites unknown evidence {unknown[0]}")
            if r.relation is Relation.CONTRADICTS and not (r.evidence_ids or r.related_finding_id):
                raise ValueError("a contradiction must cite the evidence that contradicts")
            if rank[r.outcome] > rank[before]:
                raise ValueError("reconciliation cannot raise a finding's standing")
        for score in self.scores:
            for d in score.deductions:
                if known(d.finding_id, "a deduction") is not Verification.VERIFIED:
                    raise ValueError("only verified findings may lower a score")
        for claim in self.claims:
            for finding_id in claim.finding_ids:
                known(finding_id, "a summary claim")
        return self
