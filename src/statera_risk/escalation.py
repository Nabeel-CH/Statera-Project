"""Decide watch or escalate from the thresholds and the documents visible on a date."""

import json
from datetime import date

from pydantic import BaseModel, ConfigDict

from statera_risk.catalogue import REPO_ROOT, load_catalogue
from statera_risk.extraction import load_observations
from statera_risk.register import Issue, issues_as_of, open_issues, project_float
from statera_risk.schemas import (
    EXTERNAL_DEPENDENCIES,
    Assessment,
    FailureMode,
    ImpactType,
    Inconsistency,
    Observation,
    Precedent,
    Recommendation,
    Severity,
)

THRESHOLDS_PATH = REPO_ROOT / "data" / "thresholds.json"


class Thresholds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    persistence_days: int
    float_days_escalate: int


def load_thresholds() -> Thresholds:
    payload = json.loads(THRESHOLDS_PATH.read_text(encoding="utf-8"))
    return Thresholds.model_validate(payload)


def precedents_for(issue: Issue, as_of: date, observations: list[Observation]) -> list[Precedent]:
    """Same failure mode on an earlier project. A match is not an escalation."""
    if issue.failure_mode == FailureMode.other:
        return []
    first_seen = issue.evidence[0].as_of
    documents = {document.entry.id: document for document in load_catalogue()}
    earliest: dict[str, Precedent] = {}
    for observation in observations:
        if observation.failure_mode != issue.failure_mode or observation.project == issue.project:
            continue
        document = documents[observation.document_id]
        if document.entry.as_of > as_of or document.entry.as_of >= first_seen:
            continue
        candidate = Precedent(
            project=observation.project,
            document_id=observation.document_id,
            as_of=document.entry.as_of,
            impact_type=observation.impact_type,
            quote=observation.quote,
        )
        current = earliest.get(observation.project)
        if current is None or candidate.as_of < current.as_of:
            earliest[observation.project] = candidate
    return sorted(earliest.values(), key=lambda precedent: precedent.as_of)


def find_inconsistencies(
    as_of: date,
    assessments: list[Assessment],
    observations: list[Observation],
) -> list[Inconsistency]:
    """A board pack that calls an escalated issue low risk."""
    documents = {document.entry.id: document for document in load_catalogue()}
    by_issue = {(item.project, item.failure_mode): item for item in assessments}
    findings = []
    for observation in observations:
        document = documents[observation.document_id]
        if document.entry.as_of > as_of or document.entry.doc_type != "board":
            continue
        if observation.stated_severity not in {Severity.low}:
            continue
        assessment = by_issue.get((observation.project, observation.failure_mode))
        if assessment is None or assessment.recommendation != Recommendation.escalate:
            continue
        board_forecast = observation.forecast
        if board_forecast is None:
            for other in observations:
                if other.document_id == observation.document_id and other.forecast is not None:
                    board_forecast = other.forecast
                    break
        forecast_agrees = (
            board_forecast is not None
            and assessment.forecast is not None
            and board_forecast == assessment.forecast
        )
        findings.append(
            Inconsistency(
                as_of=as_of,
                project=observation.project,
                failure_mode=observation.failure_mode,
                board_document_id=observation.document_id,
                board_quote=observation.quote,
                stated_severity=observation.stated_severity,
                register_recommendation=assessment.recommendation,
                register_document_id=assessment.evidence[-1].document_id,
                register_quote=assessment.evidence[-1].text,
                forecast_on_board=board_forecast,
                forecast_on_register=assessment.forecast,
                forecast_agrees=forecast_agrees,
            )
        )
    return findings


class Replay:
    def __init__(self, as_of: date, assessments: list[Assessment], inconsistencies: list[Inconsistency]):
        self.as_of = as_of
        self.assessments = assessments
        self.inconsistencies = inconsistencies

    def assessment(self, project: str, failure_mode: FailureMode) -> Assessment | None:
        for item in self.assessments:
            if item.project == project and item.failure_mode == failure_mode:
                return item
        return None

    def inconsistency(self, project: str, failure_mode: FailureMode) -> Inconsistency | None:
        for item in self.inconsistencies:
            if item.project == project and item.failure_mode == failure_mode:
                return item
        return None


def _slip_days(issue: Issue) -> int | None:
    if issue.forecast_slip_days is not None:
        return issue.forecast_slip_days
    if issue.baseline is not None and issue.forecast is not None and issue.forecast > issue.baseline:
        return (issue.forecast - issue.baseline).days
    return None


def _response(rules: list[str], blocks_start: bool, has_precedent: bool) -> Recommendation:
    if "forecast_moved" in rules or "contingency" in rules:
        return Recommendation.escalate
    if "persistence" in rules or blocks_start or has_precedent:
        return Recommendation.review
    return Recommendation.monitor


def _assess_issue(
    issue: Issue,
    as_of: date,
    thresholds: Thresholds,
    float_days: int | None,
    float_as_of: date | None,
    binding_modes: set[FailureMode],
    observations: list[Observation],
) -> Assessment:
    duration = issue.duration_on(as_of)
    precedents = precedents_for(issue, as_of, observations)
    rules: list[str] = []
    moved = issue.forecast_moved and issue.impact_type == ImpactType.moves_forecast
    low_float = (
        float_days is not None
        and float_days <= thresholds.float_days_escalate
        and issue.failure_mode in EXTERNAL_DEPENDENCIES
    )
    persistent = duration is not None and duration >= thresholds.persistence_days
    if moved:
        rules.append("forecast_moved")
    if low_float:
        rules.append("contingency")
    if persistent:
        rules.append("persistence")
    if not rules:
        rules.append("open")

    recommendation = _response(rules, issue.blocks_start, bool(precedents))

    if binding_modes and issue.failure_mode not in binding_modes:
        energisation_impact = ImpactType.latent
        if "forecast_moved" in rules and "contingency" not in rules:
            rules = [rule for rule in rules if rule != "forecast_moved"] or ["open"]
            recommendation = _response(rules, issue.blocks_start, bool(precedents))
    else:
        energisation_impact = issue.impact_type

    return Assessment(
        as_of=as_of,
        project=issue.project,
        failure_mode=issue.failure_mode,
        recommendation=recommendation,
        rules=rules,
        impact_type=issue.impact_type,
        energisation_impact=energisation_impact,
        blocks_start=issue.blocks_start,
        status=issue.status,
        duration_days=duration,
        float_days=float_days,
        float_as_of=float_as_of,
        baseline=issue.baseline,
        forecast=issue.forecast,
        forecast_moved=issue.forecast_moved and issue.impact_type == ImpactType.moves_forecast,
        forecast_slip_days=_slip_days(issue) if issue.impact_type == ImpactType.moves_forecast else None,
        commercial_date=issue.commercial_date,
        evidence_since=issue.evidence_since,
        formal_escalation_date=issue.formal_escalation_date,
        binding=issue.binding,
        precedents=precedents,
        evidence=issue.evidence,
    )


def replay_at(
    as_of: date,
    thresholds: Thresholds | None = None,
    observations: list[Observation] | None = None,
) -> Replay:
    thresholds = load_thresholds() if thresholds is None else thresholds
    observations = load_observations() if observations is None else observations
    documents = {document.entry.id: document for document in load_catalogue()}
    programme = [
        observation
        for observation in observations
        if documents[observation.document_id].entry.doc_type != "board"
    ]
    issues = open_issues(issues_as_of(as_of, programme))
    floats = project_float(as_of, programme)
    binding_by_project: dict[str, set[FailureMode]] = {}
    for issue in issues:
        if issue.binding:
            binding_by_project.setdefault(issue.project, set()).add(issue.failure_mode)

    assessments = [
        _assess_issue(
            issue,
            as_of,
            thresholds,
            floats[issue.project][1] if issue.project in floats else None,
            floats[issue.project][0] if issue.project in floats else None,
            binding_by_project.get(issue.project, set()),
            programme,
        )
        for issue in issues
    ]
    return Replay(
        as_of=as_of,
        assessments=assessments,
        inconsistencies=find_inconsistencies(as_of, assessments, observations),
    )


def catalogue_dates() -> list[date]:
    return sorted({document.entry.as_of for document in load_catalogue()})


def first_escalate(
    project: str,
    failure_mode: FailureMode,
    observations: list[Observation] | None = None,
) -> date | None:
    observations = load_observations() if observations is None else observations
    for as_of in catalogue_dates():
        replay = replay_at(as_of, observations=observations)
        assessment = replay.assessment(project, failure_mode)
        if assessment is not None and assessment.recommendation == Recommendation.escalate:
            return as_of
    return None
