"""The note a project manager or delivery director would read."""

from statera_risk.escalation import Replay, load_thresholds
from statera_risk.schemas import Assessment, FailureMode, ImpactType, Inconsistency, Recommendation

LABELS = {
    FailureMode.dno_connection_date: "DNO connection date",
    FailureMode.transformer_lead_time: "transformer lead time",
    FailureMode.civils_info_late: "civils information late",
    FailureMode.planning_determination_overdue: "planning determination overdue",
    FailureMode.access_constraint: "access constraint",
    FailureMode.handover_incomplete: "handover incomplete",
    FailureMode.commissioning_defect: "commissioning defect",
    FailureMode.weather_delay: "weather delay",
    FailureMode.other: "other",
}


def human_date(value) -> str:
    return value.strftime("%-d %B %Y")


def project_name(project: str) -> str:
    return project.capitalize()


def render_note(replay: Replay, project: str, failure_mode: FailureMode) -> str:
    assessment = replay.assessment(project, failure_mode)
    if assessment is None:
        return f"No open issue for {project_name(project)} / {LABELS[failure_mode]} on {human_date(replay.as_of)}."
    thresholds = load_thresholds()
    lines = [
        f"{project_name(project)} — {LABELS[failure_mode]}",
        f"As of {human_date(assessment.as_of)}",
        f"Recommendation: {_response_name(assessment.recommendation)}",
        "",
        _why(assessment, thresholds),
        "",
        _impact_paragraph(replay, assessment),
    ]
    if assessment.commercial_date is not None:
        lines.extend(["", f"Commercial date named against this issue: {human_date(assessment.commercial_date)}."])
    if assessment.formal_escalation_date is not None:
        lines.extend(
            [
                "",
                (
                    f"The reports already record a formal escalation on "
                    f"{human_date(assessment.formal_escalation_date)}."
                ),
            ]
        )
    if assessment.precedents:
        lines.extend(["", "Earlier project"])
        for precedent in assessment.precedents:
            lines.append(
                f"- {project_name(precedent.project)}, {human_date(precedent.as_of)}, "
                f"similar failure mode. The matcher does not confirm the same supplier "
                f"or contractor. {precedent.quote}"
            )
    else:
        lines.extend(["", "No earlier project in the register has this failure mode."])
    lines.extend(["", "Evidence"])
    for item in assessment.evidence:
        lines.append(f"- {item.document_id}, {human_date(item.as_of)}: {item.text}")
    if assessment.recommendation == Recommendation.escalate:
        lines.extend(["", "Decision required within 5 working days: escalate, accept and replan, or keep under review."])
    elif assessment.recommendation == Recommendation.review:
        lines.extend(["", "Decision required within 5 working days: record a review, accept the position, or escalate."])
    return "\n".join(lines)


def _response_name(recommendation: Recommendation) -> str:
    if recommendation == Recommendation.review:
        return "review required"
    return recommendation.value


def _why(assessment: Assessment, thresholds) -> str:
    parts = []
    if "contingency" in assessment.rules:
        stated = f", stated on {human_date(assessment.float_as_of)}" if assessment.float_as_of else ""
        parts.append(
            f"float is {assessment.float_days} days{stated}, inside the "
            f"{thresholds.float_days_escalate}-day threshold, and an external dependency is still unresolved"
        )
    if "persistence" in assessment.rules and assessment.duration_days is not None:
        parts.append(
            f"the issue has been unresolved for {assessment.duration_days} days, "
            f"past {thresholds.persistence_days}"
        )
    if "forecast_moved" in assessment.rules:
        slip = ""
        if assessment.forecast_slip_days is not None:
            slip = f" by {assessment.forecast_slip_days} days"
        parts.append(f"this issue has moved the energisation forecast{slip}")
    if parts:
        return "Because " + "; ".join(parts) + "."
    if assessment.blocks_start:
        return (
            "It has not met the float or persistence rule. "
            "It is flagged because it blocks the start on site."
        )
    if assessment.precedents:
        return (
            "It has not met an escalation rule. "
            "The same failure mode is already on file from an earlier project."
        )
    return "The issue is open and has not met an escalation threshold."


def _impact_paragraph(replay: Replay, assessment: Assessment) -> str:
    if assessment.blocks_start and assessment.energisation_impact == ImpactType.latent:
        binding = [
            LABELS[item.failure_mode]
            for item in replay.assessments
            if item.project == assessment.project and item.binding
        ]
        named = binding[0] if binding else "another issue"
        return (
            f"This blocks the start on site. It is latent for energisation because "
            f"{named} is stated as the binding constraint. "
            f"This note does not claim a further energisation slip."
        )
    forecast = human_date(assessment.forecast) if assessment.forecast else "no exact day stated"
    sentences = [f"Energisation forecast on the register: {forecast}."]
    if assessment.energisation_impact == ImpactType.latent:
        sentences.append("It has not moved the energisation date.")
    elif assessment.energisation_impact == ImpactType.moves_forecast:
        if assessment.evidence and assessment.evidence[0].as_of == assessment.as_of:
            sentences.append(
                "This document is the one that records the forecast move. "
                "There is no earlier warning in the register."
            )
        elif assessment.forecast_slip_days:
            sentences.append(
                f"The latest report moves the forecast by {assessment.forecast_slip_days} days."
            )
        else:
            sentences.append("The forecast move is already on the register.")
    elif assessment.energisation_impact == ImpactType.absorbed:
        sentences.append("The document records the delay as absorbed within float.")
    return " ".join(sentences)


def render_inconsistency(replay: Replay, project: str, failure_mode: FailureMode) -> str:
    finding = replay.inconsistency(project, failure_mode)
    if finding is None:
        return (
            f"No board inconsistency for {project_name(project)} / "
            f"{LABELS[failure_mode]} on {human_date(replay.as_of)}."
        )
    return _inconsistency_text(finding)


def _inconsistency_text(finding: Inconsistency) -> str:
    if finding.forecast_agrees:
        forecast_line = (
            f"The pack's energisation forecast of {human_date(finding.forecast_on_board)} "
            f"matches the weeklies."
        )
    elif finding.forecast_on_board is None:
        forecast_line = "The pack states no energisation forecast against this issue."
    else:
        register = (
            human_date(finding.forecast_on_register)
            if finding.forecast_on_register
            else "the register has no forecast"
        )
        forecast_line = (
            f"The pack's forecast of {human_date(finding.forecast_on_board)} "
            f"does not match the register ({register})."
        )
    return "\n".join(
        [
            f"{project_name(finding.project)} board pack — inconsistency",
            f"As of {human_date(finding.as_of)}",
            f"Issue: {LABELS[finding.failure_mode]}",
            "",
            forecast_line,
            (
                f"The pack calls the issue {finding.stated_severity.value} risk. "
                f"The register recommendation is {_response_name(finding.register_recommendation)}."
            ),
            "Review the pack before it goes out. This check does not rewrite it.",
            "",
            "Board evidence",
            f"- {finding.board_document_id}: {finding.board_quote}",
            "",
            "Register evidence",
            f"- {finding.register_document_id}: {finding.register_quote}",
        ]
    )


def render_portfolio(replay: Replay) -> str:
    lines = [f"Portfolio on {human_date(replay.as_of)}", ""]
    material = [item for item in replay.assessments if item.material]
    if not material and not replay.inconsistencies:
        lines.append("Nothing on the register needs a decision today.")
        return "\n".join(lines)
    if replay.inconsistencies:
        lines.append("Board inconsistencies")
        for finding in replay.inconsistencies:
            lines.append(
                f"- {project_name(finding.project)} / {LABELS[finding.failure_mode]}: "
                f"pack says {finding.stated_severity.value}, register says "
                f"{finding.register_recommendation.value}"
            )
        lines.append("")
    lines.append("Open items that need a look")
    for item in material:
        precedent = ""
        if item.precedents:
            names = ", ".join(project_name(precedent.project) for precedent in item.precedents)
            precedent = f"; precedent {names}"
        lines.append(
            f"- {project_name(item.project)} / {LABELS[item.failure_mode]}: "
            f"{_response_name(item.recommendation)}, energisation {item.energisation_impact.value}"
            f"{precedent}"
        )
    return "\n".join(lines)


def hypothetical_decision(assessment: Assessment) -> str:
    thresholds = load_thresholds()
    return "\n".join(
        [
            "Decision record — hypothetical",
            "",
            (
                f"This shows the decision the note would have asked for on "
                f"{human_date(assessment.as_of)}. It is not what the project team recorded, "
                f"and it is not used as the historical escalation date."
            ),
            "",
            f"Project: {project_name(assessment.project)}",
            f"Issue: {LABELS[assessment.failure_mode]}",
            "Decision: escalate",
            "Owner: project delivery",
            "Deadline: 5 working days",
            f"Rationale: {_why(assessment, thresholds)}",
        ]
    )
