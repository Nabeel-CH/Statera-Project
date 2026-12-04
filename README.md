# Project risk register

Weekly project reports already contain the warnings. They are written by different people, in different formats, and nothing turns a repeated issue into a decision.

This is a replay of twelve reports from three battery-storage projects: Ashfield, Drumgarve, and Netherwood. A cached model extract pulls a quote and a few fields from each report. Fixed rules then return monitor, review required, or escalate. A later report cannot change what the register knew on an earlier day.

On these reports the pipeline shows three things:

- Ashfield's DNO date is monitored on 21 March and escalates on 16 May, while the forecast is still 14 November. The formal escalation in the July weekly is 3 July, 48 days later.
- The June board pack calls that issue low risk. The weeklies support an escalation.
- On 13 June the Drumgarve transformer carries a similar failure from Netherwood. The matcher has not confirmed it is the same supplier.

Some model labels are wrong and were left as written. The February transformer slip and the 4 July Ashfield weekly are marked already over, so they are not on the open register. Condition 14 is marked as binding the programme.

## What we built

A small Python pipeline and a Streamlit app with three pages.

- **Portfolio overview.** What needs a decision on the selected date. Opens on 25 June 2025, the assumed date of the June board pack.
- **Project risk register.** One issue: the float and when it was stated, the quotations, any earlier project, and a demonstration decision. That decision is hypothetical and is not used by the replay.
- **Historical replay.** Buttons for the Ashfield dates, the Drumgarve transformer, the February slip the model did not raise, and condition 14.

The model does not choose escalate or review. The rules do. They use two thresholds in `data/thresholds.json`: review after 42 days open, and escalate when float is 5 days or fewer and an external dependency is still unresolved, or when that issue has moved the forecast. The thresholds are proposals, not Statera policy.

The app reads a saved extract. It does not call a model and does not need an API key.

## How to run it

From this folder:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -e .
.venv/bin/streamlit run app.py
```

Streamlit prints a local URL, usually http://localhost:8501. Open that in a browser.

The checks, without the app:

```bash
.venv/bin/python -m statera_risk.evaluation
```

12 of 19 match the handwritten expected outcomes. That is the current result, not a broken run. The misses are labels the model wrote, and they were not corrected.

## Folder tree

```
.
├── app.py
├── pyproject.toml
├── requirements.txt
├── README.md
├── Nabeel PRESENTATION.pdf
├── .gitignore
├── .streamlit
│   └── config.toml
├── data
│   ├── hypotheses.json
│   ├── thresholds.json
│   └── extracted
│       └── observations.json
├── sample_reports/
└── src
    └── statera_risk
        ├── __init__.py
        ├── briefings.py
        ├── catalogue.py
        ├── escalation.py
        ├── evaluation.py
        ├── extraction.py
        ├── register.py
        └── schemas.py
```

| Path | What it is for |
|---|---|
| `app.py` | The Streamlit app |
| `Nabeel PRESENTATION.pdf` | The five-slide deck |
| `.streamlit/config.toml` | Dark theme |
| `data/thresholds.json` | 42 days, and float of 5 days |
| `data/hypotheses.json` | Expected outcomes the checks compare against |
| `data/extracted/observations.json` | Cached gpt-4.1 extract. Quotes and labels as the model wrote them |
| `sample_reports/` | The twelve source reports, unchanged |
| `catalogue.py` | The twelve reports and the day each one became available |
| `schemas.py` | Allowed fields. Escalate is not a field the model can set |
| `extraction.py` | Loads the cache and checks each quote is in the source file |
| `register.py` | One issue per project and failure mode, up to a chosen date |
| `escalation.py` | Thresholds, precedents, the board check, and monitor, review, or escalate |
| `briefings.py` | The note and the portfolio text |
| `evaluation.py` | The checks, the baseline, and the threshold comparison |
