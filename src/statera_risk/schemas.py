"""Fields on an observation, and the assessment the rules produce."""

from datetime import date
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class FailureMode(str, Enum):
    dno_connection_date = "dno_connection_date"
    transformer_lead_time = "transformer_lead_time"
    civils_info_late = "civils_info_late"
    planning_determination_overdue = "planning_determination_overdue"
    access_constraint = "access_constraint"
    handover_incomplete = "handover_incomplete"
    commissioning_defect = "commissioning_defect"
    weather_delay = "weather_delay"
    other = "other"


class ImpactType(str, Enum):
    blocks_start = "blocks_start"
    moves_forecast = "moves_forecast"
    threatens_commercial_date = "threatens_commercial_date"
    latent = "latent"
    absorbed = "absorbed"


class Status(str, Enum):
    open = "open"
    resolved = "resolved"
    occurred = "occurred"


class Recommendation(str, Enum):
    monitor = "monitor"
    review = "review"
    escalate = "escalate"


class Severity(str, Enum):
    low = "low"
    material = "material"
    high = "high"


EXTERNAL_DEPENDENCIES = {
    FailureMode.dno_connection_date,
    FailureMode.transformer_lead_time,
    FailureMode.civils_info_late,
    FailureMode.planning_determination_overdue,
}


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    project: str
    failure_mode: FailureMode
    status: Status
    impact_type: ImpactType
    quote: str = Field(min_length=1)
    float_days: int | None = None
    baseline: date | None = None
    forecast: date | None = None
    forecast_moved: bool = False
    forecast_slip_days: int | None = None
    commercial_date: date | None = None
    evidence_since: date | None = None
    binding: bool = False
    stated_severity: Severity | None = None
    formal_escalation_date: date | None = None


class Evidence(BaseModel):
    document_id: str
    as_of: date
    text: str


class Precedent(BaseModel):
    project: str
    document_id: str
    as_of: date
    impact_type: ImpactType
    quote: str


class Assessment(BaseModel):
    as_of: date
    project: str
    failure_mode: FailureMode
    recommendation: Recommendation
    rules: list[str]
    impact_type: ImpactType
    energisation_impact: ImpactType
    blocks_start: bool
    status: Status
    duration_days: int | None
    float_days: int | None
    float_as_of: date | None = None
    baseline: date | None
    forecast: date | None
    forecast_moved: bool
    forecast_slip_days: int | None
    commercial_date: date | None
    evidence_since: date | None
    formal_escalation_date: date | None
    binding: bool
    precedents: list[Precedent]
    evidence: list[Evidence]

    @property
    def material(self) -> bool:
        return self.recommendation != Recommendation.monitor


class Inconsistency(BaseModel):
    as_of: date
    project: str
    failure_mode: FailureMode
    board_document_id: str
    board_quote: str
    stated_severity: Severity
    register_recommendation: Recommendation
    register_document_id: str
    register_quote: str
    forecast_on_board: date | None
    forecast_on_register: date | None
    forecast_agrees: bool
