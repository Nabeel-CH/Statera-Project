"""Business view of the risk register. Calls the existing pipeline and does not reimplement it."""

from datetime import date, timedelta

import streamlit as st

from statera_risk.briefings import (
    LABELS,
    _impact_paragraph,
    _response_name,
    _why,
    human_date,
    project_name,
    render_note,
)
from statera_risk.catalogue import load_catalogue
from statera_risk.escalation import catalogue_dates, load_thresholds, replay_at
from statera_risk.extraction import load_observations
from statera_risk.schemas import FailureMode, Recommendation

DEFAULT_DATE = date(2025, 6, 25)
PRIORITY = {
    Recommendation.escalate: 0,
    Recommendation.review: 1,
    Recommendation.monitor: 2,
}
ASHFIELD_STAGES = (
    (date(2025, 3, 21), "21 March — first weekly"),
    (date(2025, 5, 16), "16 May — float at 4 days"),
    (date(2025, 6, 25), "25 June — board pack"),
    (date(2025, 7, 4), "4 July — forecast moves"),
)
OTHER_CASES = (
    (date(2025, 6, 13), "drumgarve", FailureMode.transformer_lead_time, "13 June — transformer"),
    (date(2025, 2, 7), "drumgarve", FailureMode.transformer_lead_time, "7 Feb — slip not raised"),
    (date(2025, 6, 13), "drumgarve", FailureMode.civils_info_late, "Condition 14"),
)
LEAD_TIME_DATES = {date(2025, 5, 16), date(2025, 7, 4)}


@st.cache_resource
def observations():
    return load_observations()


@st.cache_resource
def catalogue():
    return load_catalogue()


def assumed_dates() -> set[date]:
    return {document.entry.as_of for document in catalogue() if document.entry.as_of_source == "assumed"}


def date_label(day: date) -> str:
    label = human_date(day)
    if day in assumed_dates():
        return f"{label} (assumed)"
    return label


def action_for(recommendation: Recommendation) -> str:
    if recommendation == Recommendation.escalate:
        return "Decision within 5 working days: escalate, accept and replan, or keep under review."
    if recommendation == Recommendation.review:
        return "Decision within 5 working days: review, accept the position, or escalate."
    return "No decision required."


def ranked(replay):
    return sorted(
        replay.assessments,
        key=lambda item: (PRIORITY[item.recommendation], item.project, LABELS[item.failure_mode]),
    )


def jump(day: date, project: str, mode: FailureMode) -> None:
    st.session_state.as_of = day
    st.session_state.focus = (project, mode.value)
    st.session_state.page = "Historical replay"


def sidebar():
    st.sidebar.title("Risk register")
    page = st.sidebar.radio(
        "Page",
        ["Portfolio overview", "Project risk register", "Historical replay"],
        key="page",
    )
    dates = catalogue_dates()
    if "as_of" not in st.session_state or st.session_state.as_of not in dates:
        st.session_state.as_of = DEFAULT_DATE
    as_of = st.sidebar.selectbox("Assessment date", dates, format_func=date_label, key="as_of")
    if as_of == DEFAULT_DATE:
        st.sidebar.caption("Assumed date of the June board pack. The pack only says June 2025.")
    return page, as_of


def apply_style() -> None:
    st.markdown(
        """
        <style>
        html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stHeader"] {
            background-color: #0b0d10 !important;
            color: #f4f4f5 !important;
        }
        [data-testid="stSidebar"] { background-color: #12151a !important; }
        h1, h2, h3, p, li, label, .stMarkdown, [data-testid="stMetricValue"], [data-testid="stMetricLabel"] {
            color: #f4f4f5 !important;
        }
        div[data-testid="stMetric"] {
            background: #161a1f;
            border: 1px solid #2a3140;
            padding: 0.4rem 0.6rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def badge(recommendation: Recommendation) -> str:
    colours = {
        Recommendation.escalate: ("#fecaca", "#7f1d1d"),
        Recommendation.review: ("#fde68a", "#78350f"),
        Recommendation.monitor: ("#e4e4e7", "#27272a"),
    }
    foreground, background = colours[recommendation]
    return (
        f"<span style='background:{background};color:{foreground};padding:2px 8px;"
        f"border-radius:4px'>{_response_name(recommendation)}</span>"
    )


def page_portfolio(replay, thresholds) -> None:
    st.header("What needs a decision?")
    st.caption(f"As of {date_label(replay.as_of)}.")
    rows = ranked(replay)
    attention = [item for item in rows if item.recommendation != Recommendation.monitor]
    monitors = [item for item in rows if item.recommendation == Recommendation.monitor]
    left, mid, right = st.columns(3)
    left.metric("Escalate", sum(item.recommendation == Recommendation.escalate for item in rows))
    mid.metric("Review required", sum(item.recommendation == Recommendation.review for item in rows))
    right.metric("Board inconsistencies", len(replay.inconsistencies))

    if replay.inconsistencies:
        finding = replay.inconsistencies[0]
        st.subheader("Board pack")
        st.markdown(
            f"{project_name(finding.project)} — {LABELS[finding.failure_mode]} "
            + badge(finding.register_recommendation),
            unsafe_allow_html=True,
        )
        st.write("The pack calls this low risk. The weeklies support an escalation.")
        with st.expander("Quotations"):
            st.write(finding.board_quote)
            st.caption("Board pack")
            st.write(finding.register_quote)
            st.caption("Weekly already on the register")

    for item in attention:
        with st.container(border=True):
            st.markdown(
                f"**{project_name(item.project)} — {LABELS[item.failure_mode]}** " + badge(item.recommendation),
                unsafe_allow_html=True,
            )
            st.write(_why(item, thresholds))
            st.write(action_for(item.recommendation))
    if monitors:
        with st.expander(f"{len(monitors)} issues only being monitored"):
            for item in monitors:
                st.write(f"{project_name(item.project)} — {LABELS[item.failure_mode]}")


def page_register(replay, as_of: date, thresholds) -> None:
    st.header("Why was this flagged?")
    rows = ranked(replay)
    if not rows:
        st.write("No open issues on this date.")
        return
    labels = [f"{project_name(item.project)} — {LABELS[item.failure_mode]}" for item in rows]
    focus = st.session_state.get("focus")
    index = 0
    if focus:
        for position, item in enumerate(rows):
            if (item.project, item.failure_mode.value) == focus:
                index = position
                break
    choice = st.selectbox("Issue", range(len(rows)), index=index, format_func=lambda position: labels[position])
    assessment = rows[choice]
    st.markdown(badge(assessment.recommendation), unsafe_allow_html=True)
    if assessment.float_days is None:
        st.write("Float: not stated.")
    else:
        stated = f", stated {human_date(assessment.float_as_of)}" if assessment.float_as_of else ""
        st.write(f"Float: {assessment.float_days} days{stated}.")
    if assessment.forecast:
        st.write(f"Forecast: {human_date(assessment.forecast)}.")
    st.write(_why(assessment, thresholds))
    st.write(_impact_paragraph(replay, assessment))
    st.write(action_for(assessment.recommendation))

    st.subheader("Evidence")
    for item in assessment.evidence:
        with st.expander(f"{human_date(item.as_of)} — {item.document_id}"):
            st.write(item.text)
    if assessment.precedents:
        st.subheader("Earlier project")
        for item in assessment.precedents:
            st.write(
                f"{project_name(item.project)}, {human_date(item.as_of)}. "
                "Similar failure. The matcher has not confirmed the same supplier or contractor."
            )
            st.caption(item.quote)

    if assessment.recommendation == Recommendation.monitor:
        return
    st.subheader("Demonstration decision")
    st.caption("Hypothetical. Not a historical action, and not used by the replay.")
    key = f"{assessment.project}:{assessment.failure_mode.value}:{as_of.isoformat()}"
    saved = st.session_state.setdefault("decisions", {})
    with st.form(key):
        choice = st.radio("Decision", ["Escalate", "Accept and replan", "Continue monitoring"])
        owner = st.text_input("Owner", value="Project delivery")
        rationale = st.text_area("Rationale")
        submitted = st.form_submit_button("Save")
    if submitted:
        saved[key] = {"decision": choice, "owner": owner, "rationale": rationale}
    if key in saved:
        record = saved[key]
        st.success(f"Saved for this demonstration: {record['decision']}, {record['owner']}.")


def lead_time() -> None:
    mode = FailureMode.dno_connection_date
    stored = observations()
    thresholds = load_thresholds()
    first = None
    for day in catalogue_dates():
        assessment = replay_at(day, thresholds, stored).assessment("ashfield", mode)
        if assessment is not None and assessment.recommendation == Recommendation.escalate:
            first = day
            break
    formal_dates = [
        item.formal_escalation_date
        for item in stored
        if item.project == "ashfield"
        and item.failure_mode == mode
        and item.formal_escalation_date is not None
    ]
    formal = formal_dates[-1] if formal_dates else None
    if first is None or formal is None:
        return
    gap = (formal - first).days
    st.metric("Potential intervention time", f"{gap} days")
    st.caption(
        f"From the first escalation on {human_date(first)} to the formal escalation date "
        f"extracted from the July weekly, {human_date(formal)}. This is not days of delay avoided. "
        "The model marked that July issue as already over, so it is not on the open register that day."
    )


def page_replay(replay) -> None:
    st.header("How the picture changed")
    st.caption("Each date uses only the reports available that day.")
    columns = st.columns(4)
    for column, (day, label) in zip(columns, ASHFIELD_STAGES):
        column.button(
            label,
            on_click=jump,
            args=(day, "ashfield", FailureMode.dno_connection_date),
            use_container_width=True,
        )
    columns = st.columns(3)
    for column, (day, project, mode, label) in zip(columns, OTHER_CASES):
        column.button(label, on_click=jump, args=(day, project, mode), use_container_width=True)

    focus = st.session_state.get("focus", ("ashfield", FailureMode.dno_connection_date.value))
    project, mode_value = focus
    mode = FailureMode(mode_value)
    st.subheader(f"{project_name(project)} — {LABELS[mode]}")
    st.caption(date_label(replay.as_of))
    assessment = replay.assessment(project, mode)
    missed = {
        ("drumgarve", FailureMode.transformer_lead_time, date(2025, 2, 7)),
        ("ashfield", FailureMode.dno_connection_date, date(2025, 7, 4)),
    }
    if assessment is None and (project, mode, replay.as_of) in missed:
        st.write(
            "The model marked this as already over, so it is not on the open register. "
            "That label was left as the model wrote it."
        )
    elif assessment is None:
        st.write("This issue is not open in the reports available on this date.")
    else:
        st.markdown(badge(assessment.recommendation), unsafe_allow_html=True)
        st.write(render_note(replay, project, mode))
    if replay.inconsistencies and project == "ashfield":
        finding = replay.inconsistencies[0]
        st.subheader("Board pack")
        st.write("The pack calls the DNO date low risk. The weeklies support an escalation.")
        with st.expander("Quotations"):
            st.write(finding.board_quote)
            st.write(finding.register_quote)
    if replay.as_of in LEAD_TIME_DATES and project == "ashfield" and mode == FailureMode.dno_connection_date:
        lead_time()


def main() -> None:
    st.set_page_config(page_title="Project risk register", layout="wide")
    apply_style()
    page, as_of = sidebar()
    thresholds = load_thresholds()
    replay = replay_at(as_of, thresholds, observations())
    if page == "Portfolio overview":
        page_portfolio(replay, thresholds)
    elif page == "Project risk register":
        page_register(replay, as_of, thresholds)
    else:
        page_replay(replay)


if __name__ == "__main__":
    main()
