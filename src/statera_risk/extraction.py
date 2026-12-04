"""Ask the model for observations. Keep a quote only when it is in the source."""

import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone

from pydantic import ValidationError

from statera_risk.catalogue import REPO_ROOT, Document, load_catalogue
from statera_risk.schemas import FailureMode, ImpactType, Observation, Status

CACHE_PATH = REPO_ROOT / "data" / "extracted" / "observations.json"
DEFAULT_MODEL = "gpt-4.1"

FAILURE_MODES = [mode.value for mode in FailureMode]
IMPACT_TYPES = [impact.value for impact in ImpactType]
STATUSES = [status.value for status in Status]

SYSTEM_PROMPT = """You extract structured observations from a single project report for a battery-storage construction portfolio.

Rules:
- Use only the text of this document. Do not assume facts from other projects or later events.
- Every observation needs a quote copied as a contiguous span of the document. Do not paraphrase, do not use ellipses, and do not join sentences that are not next to each other.
- Copy the words as printed. You may include markdown characters such as asterisks if they sit inside the span.
- One observation per distinct issue. Skip agreed management actions, workshop actions, and minor snags the document does not tie to the programme, a supplier, a contractor, planning, or handover.
- status "occurred" is only for a document looking back at a site that has already been energised. A forecast that has just moved, on a project still being built, is "open". An item the document says was absorbed or closed uses status "resolved".
- forecast_moved is true only on the issue this document says has moved the energisation forecast. Do not copy that flag onto other issues in the same document.
- Copy float_days, baseline, and forecast onto each observation when the document states them as programme context. Dates must be full days in ISO format (YYYY-MM-DD). If the document gives only a month, leave the date null. UK dates are day/month/year.
- forecast_slip_days is the number of days the document itself states the forecast has slipped, otherwise null.
- commercial_date is set only when the document ties that commercial date to this specific issue. A date mentioned as general programme context, while the issue is described as low risk, stays null.
- evidence_since is a date the document says the issue has been open, unanswered, or chasing since. Do not invent one from the document's own date.
- binding is true only when this document uses the word binding for this issue. "Blocking" means the start cannot happen. It does not mean binding.
- stated_severity is "low" when the document calls the issue low risk or says there are no material concerns. Otherwise null.
- formal_escalation_date is set only when the document says a formal escalation was made and gives the day.
- impact_type:
  - blocks_start: the quote says work cannot start, the start is blocked, or the start was pushed. "May affect" and a delivery difficulty that does not stop the start are latent.
  - A swept path, or information the civils contractor has not provided, is civils_info_late. A submission sitting with the council past its determination period is planning_determination_overdue.
  - moves_forecast: this issue has moved the energisation forecast.
  - threatens_commercial_date: this issue is described as putting a capacity-market or trading date at risk, and the forecast has not yet moved.
  - latent: recorded, and not currently moving the energisation date.
  - absorbed: the document says the delay was absorbed within float.
- If an issue blocks the start but the same document says a different issue is binding, keep this issue as blocks_start and set binding true only on the binding issue.
"""


def collapse(text: str) -> str:
    return " ".join(text.replace("*", "").replace("`", "").split())


def quote_in_source(quote: str, source: str) -> bool:
    return collapse(quote) in collapse(source)


def _api_key() -> str:
    key = os.environ.get("LLM_API_KEY", "").strip()
    if key:
        return key
    env_path = REPO_ROOT / ".env"
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("LLM_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError("LLM_API_KEY is not set. The cache can still be loaded without it.")


def _model_name() -> str:
    return os.environ.get("LLM_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def _response_schema() -> dict:
    nullable_date = {"anyOf": [{"type": "string"}, {"type": "null"}]}
    nullable_int = {"anyOf": [{"type": "integer"}, {"type": "null"}]}
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["observations"],
        "properties": {
            "observations": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "failure_mode",
                        "status",
                        "impact_type",
                        "quote",
                        "float_days",
                        "baseline",
                        "forecast",
                        "forecast_moved",
                        "forecast_slip_days",
                        "commercial_date",
                        "evidence_since",
                        "binding",
                        "stated_severity",
                        "formal_escalation_date",
                    ],
                    "properties": {
                        "failure_mode": {"type": "string", "enum": FAILURE_MODES},
                        "status": {"type": "string", "enum": STATUSES},
                        "impact_type": {"type": "string", "enum": IMPACT_TYPES},
                        "quote": {"type": "string"},
                        "float_days": nullable_int,
                        "baseline": nullable_date,
                        "forecast": nullable_date,
                        "forecast_moved": {"type": "boolean"},
                        "forecast_slip_days": nullable_int,
                        "commercial_date": nullable_date,
                        "evidence_since": nullable_date,
                        "binding": {"type": "boolean"},
                        "stated_severity": {
                            "anyOf": [
                                {"type": "string", "enum": ["low", "material", "high"]},
                                {"type": "null"},
                            ]
                        },
                        "formal_escalation_date": nullable_date,
                    },
                },
            }
        },
    }


def _blank_to_none(value):
    if value == "":
        return None
    if isinstance(value, dict):
        return {key: _blank_to_none(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_blank_to_none(item) for item in value]
    return value


def _call_model(document: Document, rejected: list[str]) -> list[dict]:
    correction = ""
    if rejected:
        correction = (
            "\n\nThese quotes were rejected because they are not contiguous spans of the "
            "document. Replace each one with text copied from the document, or drop the "
            f"observation:\n- " + "\n- ".join(rejected)
        )
    user = (
        f"Document id: {document.entry.id}\n"
        f"Project: {document.entry.project}\n"
        f"Document type: {document.entry.doc_type}\n"
        f"As-of date already assigned from the document header: {document.entry.as_of.isoformat()}\n\n"
        f"DOCUMENT:\n{document.text}"
        f"{correction}"
    )
    body = {
        "model": _model_name(),
        "temperature": 0,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "report_observations",
                "strict": True,
                "schema": _response_schema(),
            },
        },
    }
    payload = _post_chat(body, document.entry.id)
    content = payload["choices"][0]["message"]["content"]
    parsed = _blank_to_none(json.loads(content))
    return parsed["observations"]


def _post_chat(body: dict, document_id: str) -> dict:
    def send(payload: dict) -> dict:
        request = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {_api_key()}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.loads(response.read().decode("utf-8"))

    try:
        return send(body)
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:500]
        if error.code == 400 and "temperature" in detail and "temperature" in body:
            retried = dict(body)
            retried.pop("temperature", None)
            try:
                return send(retried)
            except urllib.error.HTTPError as second:
                detail = second.read().decode("utf-8", errors="replace")[:500]
                raise RuntimeError(
                    f"Model call failed for {document_id}: {second.code} {detail}"
                ) from second
        raise RuntimeError(f"Model call failed for {document_id}: {error.code} {detail}") from error


def _coerce_item(item: dict) -> dict:
    for field in ("baseline", "forecast", "commercial_date", "evidence_since", "formal_escalation_date"):
        value = item.get(field)
        if isinstance(value, str) and "/" in value:
            day, month, year = value.split("/")
            item[field] = f"{int(year):04d}-{int(month):02d}-{int(day):02d}"
    if isinstance(item.get("float_days"), float):
        item["float_days"] = int(item["float_days"])
    return item


def _validate_document(document: Document, raw_items: list[dict]) -> tuple[list[Observation], list[str]]:
    accepted: list[Observation] = []
    rejected: list[str] = []
    for item in raw_items:
        item = _coerce_item(dict(item))
        item["document_id"] = document.entry.id
        item["project"] = document.entry.project
        try:
            observation = Observation.model_validate(item)
        except ValidationError as error:
            rejected.append(f"{item.get('quote', '')[:80]} ({error.error_count()} validation errors)")
            continue
        if not quote_in_source(observation.quote, document.text):
            rejected.append(observation.quote)
            continue
        accepted.append(observation)
    return accepted, rejected


def extract_document(document: Document) -> tuple[list[dict], list[Observation]]:
    raw_items = _call_model(document, [])
    accepted, rejected = _validate_document(document, raw_items)
    if rejected:
        retried = _call_model(document, rejected)
        accepted, rejected = _validate_document(document, retried)
        raw_items = retried
    if rejected:
        raise RuntimeError(
            f"{document.entry.id} still has {len(rejected)} quote(s) that are not in the source."
        )
    raw_tagged = []
    for item in raw_items:
        tagged = dict(item)
        tagged["document_id"] = document.entry.id
        tagged["project"] = document.entry.project
        raw_tagged.append(tagged)
    return raw_tagged, accepted


def extract_all() -> list[Observation]:
    accepted_all: list[Observation] = []
    for document in load_catalogue():
        _raw, accepted = extract_document(document)
        accepted_all.extend(accepted)
        print(f"{document.entry.id}: {len(accepted)} observations")
    _write_cache(accepted_all, _model_name())
    return accepted_all


def _write_cache(observations: list[Observation], model: str) -> None:
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "model": model,
        "extracted_at": datetime.now(timezone.utc).isoformat(),
        "observations": [observation.model_dump(mode="json") for observation in observations],
    }
    CACHE_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def cache_metadata() -> dict:
    if not CACHE_PATH.is_file():
        return {}
    payload = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    return {"model": payload.get("model"), "extracted_at": payload.get("extracted_at")}


def load_observations() -> list[Observation]:
    """Load the saved model output. Phrase rules are not applied."""
    if not CACHE_PATH.is_file():
        raise RuntimeError(
            "No extraction cache at data/extracted/observations.json. "
            "Run python -m statera_risk.extraction --refresh once."
        )
    payload = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    observations = [Observation.model_validate(item) for item in payload["observations"]]
    _assert_quotes(observations)
    return observations


def _assert_quotes(observations: list[Observation]) -> None:
    documents = {document.entry.id: document for document in load_catalogue()}
    failures = []
    for observation in observations:
        source = documents[observation.document_id].text
        if not quote_in_source(observation.quote, source):
            failures.append(f"{observation.document_id}: {observation.quote[:80]}")
    if failures:
        detail = "\n".join(failures)
        raise RuntimeError(f"Quote gate failed:\n{detail}")


def quote_gate_report(observations: list[Observation] | None = None) -> list[dict]:
    observations = load_observations() if observations is None else observations
    documents = {document.entry.id: document for document in load_catalogue()}
    return [
        {
            "document_id": observation.document_id,
            "failure_mode": observation.failure_mode.value,
            "passed": quote_in_source(
                observation.quote, documents[observation.document_id].text
            ),
        }
        for observation in observations
    ]


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Extract observations into the checked cache.")
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Call the model and replace the cache.",
    )
    args = parser.parse_args()
    if args.refresh:
        observations = extract_all()
    else:
        observations = load_observations()
    report = quote_gate_report(observations)
    failed = [row for row in report if not row["passed"]]
    print(f"{len(report)} observations, {len(failed)} failed the quote gate")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
