"""The twelve reports and the day each one became available."""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
REPORTS_DIR = REPO_ROOT / "sample_reports"


@dataclass(frozen=True)
class CatalogueEntry:
    id: str
    filename: str
    project: str
    doc_type: str
    as_of: date
    as_of_source: str
    as_of_note: str


@dataclass(frozen=True)
class Document:
    entry: CatalogueEntry
    path: Path
    text: str


ENTRIES: tuple[CatalogueEntry, ...] = (
    CatalogueEntry(
        id="netherwood-snags",
        filename="netherwood commissioning snags 2024.txt",
        project="netherwood",
        doc_type="commissioning",
        as_of=date(2024, 12, 31),
        as_of_source="assumed",
        as_of_note=(
            "Last day of December 2024. The document says December 2024 and gives no day."
        ),
    ),
    CatalogueEntry(
        id="netherwood-handover",
        filename="Netherwood handover pack - status.txt",
        project="netherwood",
        doc_type="handover",
        as_of=date(2025, 1, 20),
        as_of_source="stated",
        as_of_note="Status as at 20/01/2025",
    ),
    CatalogueEntry(
        id="netherwood-lessons",
        filename="netherwood_lessons_learned.md",
        project="netherwood",
        doc_type="lessons",
        as_of=date(2025, 2, 5),
        as_of_source="stated",
        as_of_note="Date: 5 February 2025",
    ),
    CatalogueEntry(
        id="drumgarve-transformer",
        filename="Drumgarve_transformer_leadtime_Feb2025.txt",
        project="drumgarve",
        doc_type="procurement",
        as_of=date(2025, 2, 7),
        as_of_source="stated",
        as_of_note="Date raised: 2025-02-07",
    ),
    CatalogueEntry(
        id="ashfield-wk12",
        filename="ASHFIELD_weekly_progress_wk12_2025.txt",
        project="ashfield",
        doc_type="weekly",
        as_of=date(2025, 3, 21),
        as_of_source="stated",
        as_of_note="Week ending: 21/03/2025",
    ),
    CatalogueEntry(
        id="ashfield-wk19",
        filename="ashfield_weekly_wk19.md",
        project="ashfield",
        doc_type="weekly",
        as_of=date(2025, 5, 16),
        as_of_source="stated",
        as_of_note="Week ending: 16 May 2025",
    ),
    CatalogueEntry(
        id="drumgarve-visit",
        filename="drumgarve_site_visit_2025-05-30.txt",
        project="drumgarve",
        doc_type="site_visit",
        as_of=date(2025, 5, 30),
        as_of_source="stated",
        as_of_note="30 May 2025",
    ),
    CatalogueEntry(
        id="drumgarve-planning",
        filename="drumgarve_planning_conditions.md",
        project="drumgarve",
        doc_type="planning",
        as_of=date(2025, 6, 12),
        as_of_source="stated",
        as_of_note="Date: 12 June 2025",
    ),
    CatalogueEntry(
        id="drumgarve-wk24",
        filename="drumgarve weekly wk24.txt",
        project="drumgarve",
        doc_type="weekly",
        as_of=date(2025, 6, 13),
        as_of_source="stated",
        as_of_note="week ending 13/06/2025",
    ),
    CatalogueEntry(
        id="ashfield-board-june",
        filename="ashfield_monthly_board_update_June.md",
        project="ashfield",
        doc_type="board",
        as_of=date(2025, 6, 25),
        as_of_source="assumed",
        as_of_note=(
            "25 June 2025. The pack only says June 2025, and it says the DNO date "
            "is not yet confirmed. The correspondence log dates that confirmation as 26 June."
        ),
    ),
    CatalogueEntry(
        id="ashfield-wk27",
        filename="ashfield-weekly-wk27.txt",
        project="ashfield",
        doc_type="weekly",
        as_of=date(2025, 7, 4),
        as_of_source="stated",
        as_of_note="week ending 04/07/2025",
    ),
    CatalogueEntry(
        id="ashfield-dno-log",
        filename="ASH_grid_correspondence_summary.txt",
        project="ashfield",
        doc_type="correspondence",
        as_of=date(2025, 7, 10),
        as_of_source="stated",
        as_of_note="Compiled 10/07/2025",
    ),
)


def load_catalogue() -> list[Document]:
    """The twelve reports, earliest first."""
    documents: list[Document] = []
    for entry in ENTRIES:
        path = REPORTS_DIR / entry.filename
        if not path.is_file():
            raise FileNotFoundError(f"Missing sample report for {entry.id}: {path}")
        documents.append(
            Document(
                entry=entry,
                path=path,
                text=path.read_text(encoding="utf-8"),
            )
        )
    documents.sort(key=lambda document: (document.entry.as_of, document.entry.id))
    if len(documents) != 12:
        raise RuntimeError(f"Expected 12 reports, loaded {len(documents)}")
    return documents


def format_catalogue_table(documents: list[Document]) -> str:
    headers = ("as_of", "source", "id", "project", "type", "note")
    rows = [
        (
            document.entry.as_of.isoformat(),
            document.entry.as_of_source,
            document.entry.id,
            document.entry.project,
            document.entry.doc_type,
            document.entry.as_of_note,
        )
        for document in documents
    ]
    widths = [
        max(len(headers[index]), *(len(row[index]) for row in rows))
        for index in range(len(headers))
    ]

    def render(values: tuple[str, ...]) -> str:
        return "  ".join(value.ljust(widths[index]) for index, value in enumerate(values))

    lines = [render(headers), render(tuple("-" * width for width in widths))]
    lines.extend(render(row) for row in rows)
    return "\n".join(lines)


def main() -> None:
    print(format_catalogue_table(load_catalogue()))


if __name__ == "__main__":
    main()
