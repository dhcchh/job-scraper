"""Copy the sheet into the database, and compare the two while both are kept.

    python -m jobscraper.store.sheet copy     # once, into an empty database
    python -m jobscraper.store.sheet compare  # after every scrape

Neither changes the sheet. This module goes when the sheet does.
"""

import argparse
import dataclasses
import datetime
import logging
from collections import Counter

import gspread

from jobscraper import config
from jobscraper.cli import configure_logging, write_step_summary
from jobscraper.enrichment.classify_region import REGIONS, tab_name
from jobscraper.enrichment.classify_roles import CATEGORIES
from jobscraper.enrichment.classify_tags import FALLBACK, tag_board
from jobscraper.models import Job, normalize_date
from jobscraper.sheets import prune_holds
from jobscraper.sheets.backfill import (
    _extract_url,
    _read_row_values,
    _tab_rows_for_refresh,
)
from jobscraper.sheets.supported_companies import (
    _get_or_create_worksheet,
    _listed_columns,
)
from jobscraper.sheets.writer import get_spreadsheet, get_worksheet
from jobscraper.store import client
from jobscraper.store.records import State, StoredJob

logger = logging.getLogger(__name__)

_EXAMPLES = 10


def read_sheet(spreadsheet: gspread.Spreadsheet) -> State:
    """Read everything the sheet remembers, in the database's shape.

    The sheet has no tags. A job gets those its title names, and the next
    scrape adds the rest.
    """
    jobs: dict[tuple[str, str], StoredJob] = {}
    for category, _keywords in CATEGORIES:
        for region in REGIONS:
            tab = tab_name(category, region)
            loaded = _tab_rows_for_refresh(get_worksheet(spreadsheet, tab))
            if loaded is None or None in loaded[1].values():
                raise RuntimeError(f"{tab!r} is empty or is missing a column")
            data_rows, index, url_cells = loaded
            for number, (row, url_cell) in enumerate(zip(data_rows, url_cells), 2):
                values = _read_row_values(row, index)
                if not values["board"].strip() or not values["job_id"].strip():
                    continue
                try:
                    job = _stored_job(values, _extract_url(url_cell), category)
                except ValueError as exc:
                    raise RuntimeError(f"{tab!r} row {number}: {exc}") from exc
                # A refresh may not have moved a row off its old tab yet.
                jobs.setdefault(job.key, job)
    return State(
        jobs,
        prune_holds.load_holds(spreadsheet).holds,
        _companies(spreadsheet),
    )


def _stored_job(values: dict[str, str], url: str, category: str) -> StoredJob:
    job = Job(
        board=values["board"],
        job_id=values["job_id"],
        title=values["title"],
        department=values["department"],
        location=values["location"],
        url=url,
        updated_at="",
        scraped_date=datetime.date.fromisoformat(normalize_date(values["scraped_date"])),
        seniority=values["seniority"],
        company_type=values["company_type"],
        first_published=values["first_published"],
        source=values["source"],
        description=values["description"],
        salary=values["salary"],
    )
    [tags] = tag_board([job])
    return StoredJob.from_job(
        # A row that today's rules would drop is still tracked until a scrape says so.
        dataclasses.replace(job, tags=tags or (FALLBACK[category],))
    )


def _companies(spreadsheet: gspread.Spreadsheet) -> dict[str, str]:
    """Read the announced companies, with today's type for those still configured."""
    listed = _listed_columns(
        _get_or_create_worksheet(spreadsheet, cols=1).get_all_values()
    )
    configured = config.company_type_by_firm()
    return {
        firm: configured.get(firm, slug) for slug, firms in listed.items() for firm in firms
    }


@dataclasses.dataclass(frozen=True, slots=True)
class Comparison:
    """How the database differs from the sheet."""

    # What the two must agree on: which jobs are open, when each was first
    # seen, which firms are held and which were announced.
    problems: dict[str, list[str]]
    # The scrape updates jobs in the database but not in the sheet, so these
    # are expected between two refreshes of the sheet.
    changed_fields: dict[str, int]
    jobs: int


def compare(sheet: State, database: State) -> Comparison:
    both = sheet.jobs.keys() & database.jobs.keys()
    problems = {
        "Open jobs only in the sheet": _names(sheet.jobs.keys() - database.jobs.keys()),
        "Open jobs only in the database": _names(database.jobs.keys() - sheet.jobs.keys()),
        "Different first-seen day": _names(
            key for key in both if sheet.jobs[key].found != database.jobs[key].found
        ),
        "Different holds": sorted(
            firm
            for firm in sheet.holds.keys() | database.holds.keys()
            if sheet.holds.get(firm) != database.holds.get(firm)
        ),
        "Different announced companies": sorted(
            sheet.companies.keys() ^ database.companies.keys()
        ),
    }
    changed = Counter(
        field.name
        for key in both
        for field in dataclasses.fields(StoredJob)
        if field.name not in ("found", "tags")
        and _plain(getattr(sheet.jobs[key], field.name))
        != _plain(getattr(database.jobs[key], field.name))
    )
    return Comparison(
        {name: found for name, found in problems.items() if found},
        dict(changed.most_common()),
        len(both),
    )


def _plain(text: str) -> str:
    """Ignore spacing, which a sheet's cells don't keep exactly."""
    return " ".join(text.split())


def _names(keys) -> list[str]:
    return sorted(f"{company} {job_id}" for company, job_id in keys)


def comparison_markdown(comparison: Comparison) -> str:
    lines = ["\n### Database and sheet", ""]
    lines.append(f"{comparison.jobs} open jobs are in both.")
    for name, found in comparison.problems.items():
        more = f", and {len(found) - _EXAMPLES} more" if len(found) > _EXAMPLES else ""
        lines.append(f"- **{name}: {len(found)}.** {', '.join(found[:_EXAMPLES])}{more}")
    if comparison.changed_fields:
        counts = ", ".join(f"{name} {n}" for name, n in comparison.changed_fields.items())
        lines.append(f"- Newer in the database, as expected: {counts}.")
    return "\n".join(lines) + "\n"


def run_copy() -> bool:
    """Fill the empty database from the sheet, read it back, and compare."""
    if client.read_state().jobs:
        raise RuntimeError("the database already has jobs; refusing to copy over them")
    sheet = read_sheet(get_spreadsheet(read_only=True))
    if not sheet.jobs:
        raise RuntimeError("the sheet has no jobs")
    logger.info("copy: %d job(s), %d row(s) written", len(sheet.jobs), client.save_state(sheet))
    database = client.read_state()
    if database == sheet:
        logger.info("copy: every value matches the sheet")
        write_step_summary(f"## Copied {len(sheet.jobs)} jobs\n\nEvery value matches the sheet.\n")
        return True
    markdown = comparison_markdown(compare(sheet, database))
    write_step_summary("## The copy doesn't match the sheet\n" + markdown)
    logger.error("copy: the database doesn't match the sheet\n%s", markdown)
    return False


def run_compare() -> bool:
    """Report differences without failing the scrape that came before."""
    if not client.is_configured():
        logger.info("compare: the database is not configured, skipping")
        return True
    comparison = compare(read_sheet(get_spreadsheet(read_only=True)), client.read_state())
    markdown = comparison_markdown(comparison)
    write_step_summary(markdown)
    logger.info("compare:%s", markdown)
    if comparison.problems:
        # Shows as a warning on the run's page in GitHub Actions.
        print("::warning::The database and the sheet differ: " + "; ".join(
            f"{name}: {len(found)}" for name, found in comparison.problems.items()
        ))
    return True


if __name__ == "__main__":
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("command", choices=("copy", "compare"))
    command = parser.parse_args().command
    raise SystemExit(0 if {"copy": run_copy, "compare": run_compare}[command]() else 1)
