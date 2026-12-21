from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from vibe_audit.contracts import (
    AgentResult,
    CoverageItem,
    DimensionScore,
    Evidence,
    FeatureAssessment,
    Finding,
    TestCaseResult,
)


def evidence(method):
    return Evidence(id=uuid4(), method=method, tool="t", summary="s", captured_at=datetime.now(UTC))


def finding(*cited, **overrides):
    base = {
        "id": uuid4(),
        "agent": "security",
        "rule": "r",
        "title": "t",
        "description": "d",
        "severity": "high",
        "verification": "verified",
        "confidence": 0.9,
        "observation": "static",
        "component": "c",
        "impact": "i",
        "recommendation": "r",
        "evidence_ids": [e.id for e in cited],
    }
    return Finding(**(base | overrides))


def result(items, **parts):
    coverage = [CoverageItem(check="c", performed=True)]
    return AgentResult(
        task_id=uuid4(), agent="security", evidence=items, coverage=coverage, **parts
    )


def test_tool_evidence_supports_a_verified_finding():
    e = evidence("static_analysis")
    assert result([e], findings=[finding(e)]).findings


@pytest.mark.parametrize("methods", [[], ["model_inference"]])
def test_verified_needs_deterministic_evidence(methods):
    items = [evidence(m) for m in methods]
    with pytest.raises(ValidationError, match="without deterministic evidence"):
        result(items, findings=[finding(*items)])


def test_a_model_opinion_never_makes_a_finding_verified():
    # Even next to a real measurement, citing a model's opinion keeps the finding a hypothesis.
    measured, opinion = evidence("runtime_observation"), evidence("model_inference")
    with pytest.raises(ValidationError, match="model's opinion"):
        result([measured, opinion], findings=[finding(measured, opinion, observation="runtime")])
    hypothesis = finding(
        measured, opinion, observation="runtime", verification="hypothesis", confidence=0.6
    )
    assert result([measured, opinion], findings=[hypothesis]).findings


def test_feature_assessments_cite_real_evidence():
    base = {"feature": "f", "requirement_id": None, "rationale": "r", "certainty": 0.5}
    stray = FeatureAssessment(
        **base, classification="optional", needs_user_confirmation=False, evidence_ids=[uuid4()]
    )
    with pytest.raises(ValidationError, match="unknown evidence"):
        result([], features=[stray])


def test_static_evidence_cannot_claim_runtime_traffic():
    e = evidence("static_analysis")
    with pytest.raises(ValidationError, match="runtime observation"):
        result([e], findings=[finding(e, observation="runtime")])


def test_evidence_must_exist():
    with pytest.raises(ValidationError, match="unknown evidence"):
        result([], findings=[finding(evidence("static_analysis"))])


def test_hypotheses_cannot_be_confident():
    with pytest.raises(ValidationError, match="hypothesis"):
        finding(verification="hypothesis", confidence=0.9)


def test_cvss_score_needs_its_vector():
    with pytest.raises(ValidationError, match="CVSS"):
        finding(cvss_score=9.8)


def case(status, **extra):
    return TestCaseResult(
        id=uuid4(), requirement_id=None, feature="f", expected="e", status=status, **extra
    )


def test_passing_must_be_earned_by_execution():
    with pytest.raises(ValidationError, match="evidence"):
        case("passed")
    with pytest.raises(ValidationError, match="reason"):
        case("not_tested")
    read_only = evidence("static_analysis")
    test = case("passed", actual="ok", evidence_ids=[read_only.id])
    with pytest.raises(ValidationError, match="never executed"):
        result([read_only], tests=[test])


def test_uncertain_removal_advice_asks_the_user():
    base = {"feature": "f", "requirement_id": None, "rationale": "r", "certainty": 0.5}
    with pytest.raises(ValidationError, match="confirmation"):
        FeatureAssessment(**base, classification="unnecessary", needs_user_confirmation=False)
    assert FeatureAssessment(**base, classification="optional", needs_user_confirmation=False)


def test_scores_are_withheld_rather_than_guessed():
    base = {"dimension": "network", "rules_version": "1"}
    with pytest.raises(ValidationError, match="reason"):
        DimensionScore(**base, coverage=0, value=None)
    with pytest.raises(ValidationError, match="coverage"):
        DimensionScore(**base, coverage=0, value=100)
