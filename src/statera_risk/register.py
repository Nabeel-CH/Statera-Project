"""One issue per project and failure mode, using only documents up to a date."""

from datetime import date

from statera_risk.catalogue import load_catalogue
from statera_risk.extraction import load_observations
from statera_risk.schemas import Evidence, FailureMode, ImpactType, Observation, Status


class Issue:
    def __init__(self, project: str, failure_mode: FailureMode, observations: list[Observation], evidence: list[Evidence]):
        self.project = project
        self.failure_mode = failure_mode
        self.observations = observations
        self.evidence = evidence
        latest = observations[-1]
        self.status = latest.status
        self.impact_type = latest.impact_type
        self.binding = latest.binding
        self.forecast_moved = any(item.forecast_moved for item in observations)
        self.evidence_since = _earliest(item.evidence_since for item in observations)
        self.commercial_date = _latest(item.commercial_date for item in observations)
        self.formal_escalation_date = _latest(item.formal_escalation_date for item in observations)
        self.baseline = _latest(item.baseline for item in observations)
        self.forecast = _latest(item.forecast for item in observations)
        self.forecast_slip_days = _latest(item.forecast_slip_days for item in observations)
        self.float_days = _latest(item.float_days for item in observations)

    @property
    def blocks_start(self) -> bool:
        return self.impact_type == ImpactType.blocks_start

    def duration_on(self, as_of: date) -> int | None:
        started = self.evidence_since or self.evidence[0].as_of
        if started > as_of:
            return None
        return (as_of - started).days


def _earliest(values):
    present = [value for value in values if value is not None]
    return min(present) if present else None


def _latest(values):
    present = [value for value in values if value is not None]
    return present[-1] if present else None


def _documents_by_id():
    return {document.entry.id: document for document in load_catalogue()}


def visible_observations(as_of: date, observations: list[Observation] | None = None) -> list[Observation]:
    observations = load_observations() if observations is None else observations
    documents = _documents_by_id()
    visible = [
        observation
        for observation in observations
        if documents[observation.document_id].entry.as_of <= as_of
    ]
    visible.sort(key=lambda observation: (documents[observation.document_id].entry.as_of, observation.document_id))
    return visible


def issues_as_of(as_of: date, observations: list[Observation] | None = None) -> list[Issue]:
    documents = _documents_by_id()
    grouped: dict[tuple[str, FailureMode], list[Observation]] = {}
    for observation in visible_observations(as_of, observations):
        grouped.setdefault((observation.project, observation.failure_mode), []).append(observation)
    issues = []
    for (project, failure_mode), grouped_observations in grouped.items():
        evidence = [
            Evidence(
                document_id=observation.document_id,
                as_of=documents[observation.document_id].entry.as_of,
                text=observation.quote,
            )
            for observation in grouped_observations
        ]
        issues.append(Issue(project, failure_mode, grouped_observations, evidence))
    issues.sort(key=lambda issue: (issue.project, issue.failure_mode.value))
    return issues


def project_float(as_of: date, observations: list[Observation] | None = None) -> dict[str, tuple[date, int]]:
    """Latest float on each project, with the date of the document that stated it."""
    documents = _documents_by_id()
    latest: dict[str, tuple[date, int]] = {}
    for observation in visible_observations(as_of, observations):
        if observation.float_days is None:
            continue
        document_date = documents[observation.document_id].entry.as_of
        current = latest.get(observation.project)
        if current is None or document_date >= current[0]:
            latest[observation.project] = (document_date, observation.float_days)
    return latest


def open_issues(issues: list[Issue]) -> list[Issue]:
    return [issue for issue in issues if issue.status == Status.open]
