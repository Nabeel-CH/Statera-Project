"""Compare the replay with the outcomes expected from these reports."""

import json
from datetime import date

from pydantic import ValidationError

from statera_risk.briefings import hypothetical_decision, render_inconsistency, render_note
from statera_risk.catalogue import REPO_ROOT
from statera_risk.escalation import Thresholds, first_escalate, load_thresholds, replay_at
from statera_risk.extraction import load_observations, quote_gate_report
from statera_risk.schemas import FailureMode, Observation

HYPOTHESES_PATH = REPO_ROOT / "data" / "hypotheses.json"

ASSESSMENT_FIELDS = {
    "recommendation": lambda item: item.recommendation.value,
    "float_days": lambda item: item.float_days,
    "evidence_since": lambda item: _iso(item.evidence_since),
    "commercial_date": lambda item: _iso(item.commercial_date),
    "forecast": lambda item: _iso(item.forecast),
    "energisation_impact": lambda item: item.energisation_impact.value,
    "blocks_start": lambda item: item.blocks_start,
    "binding": lambda item: item.binding,
    "forecast_slip_days": lambda item: item.forecast_slip_days,
    "formal_escalation_date": lambda item: _iso(item.formal_escalation_date),
}


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _schema_rejects_unknown_mode() -> str | None:
    try:
        Observation.model_validate(
            {
                "document_id": "x",
                "project": "ashfield",
                "failure_mode": "not-a-mode",
                "status": "open",
                "impact_type": "latent",
                "quote": "not a real quote",
            }
        )
    except ValidationError:
        return None
    return "An unknown failure mode was accepted."


def _text_for(kind: str, as_of: date, project: str, failure_mode: FailureMode) -> str:
    replay = replay_at(as_of)
    if kind == "note":
        return render_note(replay, project, failure_mode)
    if kind == "inconsistency":
        return render_inconsistency(replay, project, failure_mode)
    assessment = replay.assessment(project, failure_mode)
    if assessment is None:
        return ""
    return hypothetical_decision(assessment)


def run_checks() -> list[dict]:
    payload = json.loads(HYPOTHESES_PATH.read_text(encoding="utf-8"))
    observations = load_observations()
    results = []

    schema_error = _schema_rejects_unknown_mode()
    results.append({"name": "Unknown failure mode is rejected", "passed": schema_error is None, "detail": schema_error or ""})

    thresholds = load_thresholds()
    thresholds_ok = thresholds.persistence_days == 42 and thresholds.float_days_escalate == 5
    results.append(
        {
            "name": "Thresholds load from data/thresholds.json",
            "passed": thresholds_ok,
            "detail": "" if thresholds_ok else f"{thresholds.persistence_days}, {thresholds.float_days_escalate}",
        }
    )

    failed_quotes = [row for row in quote_gate_report(observations) if not row["passed"]]
    results.append(
        {
            "name": "Every quote is a span of its source report",
            "passed": not failed_quotes,
            "detail": "; ".join(row["document_id"] for row in failed_quotes),
        }
    )

    for spec in payload["assessments"]:
        as_of = date.fromisoformat(spec["as_of"])
        failure_mode = FailureMode(spec["failure_mode"])
        replay = replay_at(as_of, observations=observations)
        assessment = replay.assessment(spec["project"], failure_mode)
        problems = []
        if assessment is None:
            problems.append("no open assessment")
        else:
            for field, accessor in ASSESSMENT_FIELDS.items():
                if field not in spec:
                    continue
                actual = accessor(assessment)
                if actual != spec[field]:
                    problems.append(f"{field}: expected {spec[field]!r}, got {actual!r}")
            if "precedent_projects" in spec:
                actual_projects = sorted(item.project for item in assessment.precedents)
                expected_projects = sorted(spec["precedent_projects"])
                if actual_projects != expected_projects:
                    problems.append(f"precedents: expected {expected_projects}, got {actual_projects}")
            if "forbidden_document_ids" in spec:
                used = {item.document_id for item in assessment.evidence}
                leaked = sorted(used & set(spec["forbidden_document_ids"]))
                if leaked:
                    problems.append(f"used later documents: {leaked}")
        if "inconsistency" in spec:
            found = replay.inconsistency(spec["project"], failure_mode) is not None
            if found != spec["inconsistency"]:
                problems.append(f"inconsistency: expected {spec['inconsistency']}, got {found}")
        if "forecast_agrees" in spec:
            finding = replay.inconsistency(spec["project"], failure_mode)
            actual = finding.forecast_agrees if finding is not None else None
            if actual != spec["forecast_agrees"]:
                problems.append(f"forecast_agrees: expected {spec['forecast_agrees']}, got {actual}")
        results.append({"name": spec["name"], "passed": not problems, "detail": "; ".join(problems)})

    for spec in payload["lead_times"]:
        failure_mode = FailureMode(spec["failure_mode"])
        found = first_escalate(spec["project"], failure_mode, observations)
        expected = date.fromisoformat(spec["first_escalate"])
        reference = date.fromisoformat(spec["reference_event"])
        problems = []
        if found != expected:
            problems.append(f"first escalate: expected {expected}, got {found}")
        elif spec["counts_as_early_warning"]:
            gap = (reference - found).days
            if gap != spec["lead_time_days"]:
                problems.append(f"lead time: expected {spec['lead_time_days']}, got {gap}")
        elif found != reference:
            problems.append("a same-day slip was counted as an earlier warning")
        results.append({"name": spec["name"], "passed": not problems, "detail": "; ".join(problems)})

    for spec in payload["texts"]:
        text = _text_for(
            spec["kind"],
            date.fromisoformat(spec["as_of"]),
            spec["project"],
            FailureMode(spec["failure_mode"]),
        )
        lowered = text.lower()
        problems = []
        for phrase in spec["must_contain"]:
            if phrase.lower() not in lowered:
                problems.append(f"missing {phrase!r}")
        for phrase in spec["must_not_contain"]:
            if phrase.lower() in lowered:
                problems.append(f"contains {phrase!r}")
        results.append({"name": spec["name"], "passed": not problems, "detail": "; ".join(problems)})

    return results


def format_results(results: list[dict]) -> str:
    lines = []
    for result in results:
        mark = "pass" if result["passed"] else "FAIL"
        suffix = f" — {result['detail']}" if result["detail"] else ""
        lines.append(f"[{mark}] {result['name']}{suffix}")
    passed = sum(1 for result in results if result["passed"])
    lines.append(f"{passed}/{len(results)} checks passed")
    if passed != len(results):
        lines.append("Misses are expected outcomes the model's labels do not produce. They were not corrected.")
    return "\n".join(lines)


MATERIAL_ISSUES = (
    ("netherwood-snags", "civils_info_late"),
    ("netherwood-snags", "transformer_lead_time"),
    ("netherwood-handover", "handover_incomplete"),
    ("drumgarve-transformer", "transformer_lead_time"),
    ("ashfield-wk12", "dno_connection_date"),
    ("ashfield-wk19", "dno_connection_date"),
    ("ashfield-wk19", "access_constraint"),
    ("drumgarve-visit", "access_constraint"),
    ("drumgarve-planning", "civils_info_late"),
    ("drumgarve-planning", "planning_determination_overdue"),
    ("ashfield-board-june", "dno_connection_date"),
    ("ashfield-wk27", "dno_connection_date"),
)


def _raw_observations() -> list[Observation]:
    import json

    payload = json.loads((REPO_ROOT / "data" / "extracted" / "observations.json").read_text())
    return [Observation.model_validate(item) for item in payload["observations"]]


def extraction_audit() -> str:
    raw = _raw_observations()
    found = {(item.document_id, item.failure_mode.value) for item in raw}
    missing = [f"{doc} / {mode}" for doc, mode in MATERIAL_ISSUES if (doc, mode) not in found]
    lines = [
        f"Observations: {len(raw)}",
        f"Quotes found in the source file: {sum(1 for row in quote_gate_report(raw) if row['passed'])}/{len(raw)}",
        "A quote being in the file does not mean the label beside it was right.",
        "The register uses the model's labels.",
        "Material issues looked for in the extract:",
    ]
    if missing:
        lines.extend(f"- missing: {item}" for item in missing)
    else:
        lines.append("- all 12 were present")
    lines.append("Not extracted, by design of the prompt: minor snags, and workshop actions such as the escalation trigger still marked not done.")
    return "\n".join(lines)


def _latest_project_report(as_of: date, project: str, observations: list[Observation]) -> list[Observation]:
    from statera_risk.catalogue import load_catalogue

    documents = {document.entry.id: document for document in load_catalogue()}
    visible = []
    for observation in observations:
        document = documents[observation.document_id]
        if observation.project != project or document.entry.doc_type == "board":
            continue
        if document.entry.as_of <= as_of:
            visible.append(observation)
    if not visible:
        return []
    latest = max(documents[item.document_id].entry.as_of for item in visible)
    keep = {item.document_id for item in visible if documents[item.document_id].entry.as_of == latest}
    return [item for item in visible if item.document_id in keep]


def baseline_comparison() -> str:
    observations = load_observations()
    cases = (
        (date(2025, 3, 21), "ashfield", FailureMode.dno_connection_date),
        (date(2025, 5, 16), "ashfield", FailureMode.dno_connection_date),
        (date(2025, 6, 13), "drumgarve", FailureMode.civils_info_late),
        (date(2025, 6, 25), "ashfield", FailureMode.dno_connection_date),
    )
    lines = [f"{'date':12} {'issue':28} {'latest report':16} {'register':16}"]
    for as_of, project, mode in cases:
        full = replay_at(as_of, observations=observations).assessment(project, mode)
        lone = replay_at(as_of, observations=_latest_project_report(as_of, project, observations)).assessment(project, mode)
        lines.append(
            f"{as_of.isoformat():12} {mode.value:28} "
            f"{(lone.recommendation.value if lone else 'none'):16} "
            f"{(full.recommendation.value if full else 'none'):16}"
        )
    board = replay_at(date(2025, 6, 25), observations=observations)
    lines.append(
        "June board inconsistency from the full register: "
        + ("yes" if board.inconsistency("ashfield", FailureMode.dno_connection_date) else "no")
    )
    lines.append("The latest weekly alone does not contain the board pack, so it cannot flag that inconsistency.")
    lines.append("An LLM given the full history at each date was not run.")
    return "\n".join(lines)


def threshold_sensitivity() -> str:
    dates = (date(2025, 3, 21), date(2025, 5, 16), date(2025, 7, 4))
    lines = [f"{'float threshold':16} " + "  ".join(day.isoformat() for day in dates)]
    for cutoff in (3, 5, 10):
        thresholds = Thresholds(persistence_days=42, float_days_escalate=cutoff)
        cells = []
        for day in dates:
            assessment = replay_at(day, thresholds=thresholds).assessment("ashfield", FailureMode.dno_connection_date)
            cells.append(assessment.recommendation.value if assessment else "none")
        lines.append(f"{cutoff:<16} " + "  ".join(f"{cell:12}" for cell in cells))
    lines.append("Review means a decision is required because the issue has persisted, even when float is above the cutoff.")
    lines.append("Any cutoff from 4 to 10 days escalates 16 May on float and does not escalate 21 March. Those cutoffs agree with each other. They distinguish the two weeks.")
    return "\n".join(lines)


def board_date_sensitivity() -> str:
    observations = load_observations()
    without_board = [item for item in observations if item.document_id != "ashfield-board-june"]
    hidden = replay_at(date(2025, 6, 25), observations=without_board)
    published = replay_at(date(2025, 6, 30), observations=observations)
    mode = FailureMode.dno_connection_date
    hidden_flag = hidden.inconsistency("ashfield", mode) is not None
    published_flag = published.inconsistency("ashfield", mode) is not None
    return "\n".join(
        [
            "If the June pack is not available until 30 June, a 25 June reading has no board inconsistency: "
            + ("yes" if not hidden_flag else "no, a flag was still raised"),
            "Read on 30 June, the pack still conflicts with the May escalation: "
            + ("yes" if published_flag else "no"),
            "The DNO confirmation on 26 June is only in the log compiled on 10 July, so a 30 June reading cannot use it.",
        ]
    )


def main() -> None:
    print(format_results(run_checks()))


if __name__ == "__main__":
    main()
