"""Remember prune holds between runs, and release a partial drop that stays.

The prune guard holds a firm whose feed lost most of its tracked postings
at once, because a broken fetch looks the same as real closures. A broken
fetch rarely misses the same postings day after day. So a hold seen on
`RELEASE_AFTER_DAYS` different days, with every row missing at the start
still missing, is pruned without a manual `force_prune_firms` run.

Two kinds of hold are never released this way:

- A feed that returned no postings. It may be a pause (Spotify,
  2026-12-11) or a move to another provider.
- A feed that would lose every tracked row. A provider migration looks
  like this, because every posting gets a new ID.

The sheet is the scraper's only memory, so holds live in a hidden tab.
"""

import dataclasses
import datetime
import json
import logging
from collections import Counter
from collections.abc import Iterable, Mapping

import gspread

from jobscraper.sheets.writer import PrunePlan

logger = logging.getLogger(__name__)

TAB_NAME = "Prune holds"
HEADER = ["firm", "first_held", "last_held", "days_held", "missing_job_ids"]
RELEASE_AFTER_DAYS = 3

# Sheets' limit on the characters in one cell.
_MAX_CELL_CHARS = 50_000


@dataclasses.dataclass(frozen=True, slots=True)
class Hold:
    """One firm's prune hold, as of the latest run that held it.

    `missing_job_ids` is None when the IDs didn't fit in a cell. Such a
    hold restarts on every run, so it is never released automatically.
    """

    firm: str
    first_held: datetime.date
    last_held: datetime.date
    days_held: int
    missing_job_ids: frozenset[str] | None


@dataclasses.dataclass(frozen=True, slots=True)
class HoldsTab:
    """The holds read at the start of a run, and the tab they came from."""

    worksheet: gspread.Worksheet | None
    holds: dict[str, Hold]
    rows_used: int = 0


@dataclasses.dataclass(frozen=True, slots=True)
class Review:
    """What a run does with the firms the prune guard flagged."""

    holds: dict[str, Hold]  # what the tab remembers after this run
    held_back: dict[str, str]  # firm -> reason, still held this run
    released: dict[str, str]  # firm -> reason, pruned without force_prune_firms


def review_holds(
    previous: Mapping[str, Hold],
    tripped: Mapping[str, str],
    plans: Iterable[PrunePlan],
    fetched_counts: Mapping[str, int],
    evaluated: Iterable[str],
    today: datetime.date,
) -> Review:
    """Decide which flagged firms stay held, and what to remember.

    `tripped` maps each firm the prune guard flagged, less any forced, to
    its reason. `evaluated` names the firms whose rows this run could
    prune. The hold of any other firm is kept as it was, so a failed fetch
    or an `ONLY_FIRMS` run neither advances nor clears it.
    """
    missing: dict[str, set[str]] = {}
    closed: Counter[str] = Counter()
    tracked: Counter[str] = Counter()
    for plan in plans:
        for board, job_ids in plan.closed_job_ids.items():
            missing.setdefault(board, set()).update(job_ids)
        for board, rows in plan.closed_rows.items():
            closed[board] += len(rows)
        tracked.update(plan.tracked_counts)

    evaluated = set(evaluated) | tripped.keys()
    holds = {firm: hold for firm, hold in previous.items() if firm not in evaluated}
    held_back: dict[str, str] = {}
    released: dict[str, str] = {}
    for firm, reason in sorted(tripped.items()):
        hold = _advance(previous.get(firm), firm, frozenset(missing.get(firm, ())), today)
        partial = fetched_counts.get(firm, 0) > 0 and closed[firm] < tracked[firm]
        if partial and hold.days_held >= RELEASE_AFTER_DAYS:
            released[firm] = (
                f"{reason}; the same rows were missing on {hold.days_held} days "
                f"since {hold.first_held.isoformat()}"
            )
            continue
        holds[firm] = hold
        held_back[firm] = (
            f"{reason}; day {hold.days_held} of {RELEASE_AFTER_DAYS} before "
            "automatic release"
            if partial
            else f"{reason}; held since {hold.first_held.isoformat()}"
        )
    return Review(holds, held_back, released)


def _advance(
    before: Hold | None, firm: str, missing: frozenset[str], today: datetime.date
) -> Hold:
    """Count another day, or start again if a missing row came back."""
    if (
        before is None
        or before.missing_job_ids is None
        or not before.missing_job_ids <= missing
    ):
        return Hold(firm, today, today, 1, missing)
    new_day = today > before.last_held
    return Hold(
        firm,
        before.first_held,
        today if new_day else before.last_held,
        before.days_held + int(new_day),
        missing,
    )


def load_holds(spreadsheet: gspread.Spreadsheet) -> HoldsTab:
    """Read the holds tab. An unreadable row only restarts that firm's hold."""
    worksheet = _find_worksheet(spreadsheet)
    if worksheet is None:
        return HoldsTab(None, {})
    rows = worksheet.get_all_values()
    if rows and rows[0][: len(HEADER)] != HEADER:
        logger.warning(
            "%r: header %r isn't %r, so every hold starts again",
            TAB_NAME,
            rows[0],
            HEADER,
        )
        return HoldsTab(worksheet, {}, len(rows))
    holds: dict[str, Hold] = {}
    for number, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        try:
            hold = _parse_row(row)
        except ValueError as exc:
            logger.warning(
                "%r row %d is unreadable (%s), so its hold starts again",
                TAB_NAME,
                number,
                exc,
            )
            continue
        holds[hold.firm] = hold
    return HoldsTab(worksheet, holds, len(rows))


def save_holds(
    spreadsheet: gspread.Spreadsheet, tab: HoldsTab, holds: Mapping[str, Hold]
) -> None:
    """Rewrite the holds tab in one write, creating it hidden if needed."""
    if dict(holds) == tab.holds:
        return
    rows = [HEADER, *(_to_row(hold) for _firm, hold in sorted(holds.items()))]
    worksheet = tab.worksheet
    if worksheet is None:
        worksheet = spreadsheet.add_worksheet(
            title=TAB_NAME, rows=max(len(rows), 20), cols=len(HEADER)
        )
        worksheet.hide()
    # Blank the rows of holds that ended, in the same write.
    rows += [[""] * len(HEADER)] * (tab.rows_used - len(rows))
    if len(rows) > worksheet.row_count:
        worksheet.add_rows(len(rows) - worksheet.row_count)
    worksheet.update(range_name="A1", values=rows, value_input_option="RAW")
    logger.info("prune holds: %d firm(s) held", len(holds))


def _find_worksheet(spreadsheet: gspread.Spreadsheet) -> gspread.Worksheet | None:
    target = TAB_NAME.casefold()
    for worksheet in spreadsheet.worksheets():
        if worksheet.title.strip().casefold() == target:
            return worksheet
    return None


def _parse_row(row: list[str]) -> Hold:
    firm, first_held, last_held, days_held, missing = (
        [*row, *[""] * len(HEADER)][: len(HEADER)]
    )
    if not firm.strip():
        raise ValueError("no firm")
    days = int(days_held)
    if days < 1:
        raise ValueError(f"days_held {days} is below 1")
    job_ids = None
    if missing.strip():
        parsed = json.loads(missing)
        if not isinstance(parsed, list) or not all(isinstance(i, str) for i in parsed):
            raise ValueError("missing_job_ids isn't a list of strings")
        job_ids = frozenset(parsed)
    return Hold(
        firm.strip(),
        datetime.date.fromisoformat(first_held),
        datetime.date.fromisoformat(last_held),
        days,
        job_ids,
    )


def _to_row(hold: Hold) -> list[str]:
    missing = ""
    if hold.missing_job_ids is not None:
        missing = json.dumps(sorted(hold.missing_job_ids))
        if len(missing) > _MAX_CELL_CHARS:
            logger.warning(
                "%s: %d missing job IDs don't fit in a cell, so its hold "
                "can't be released automatically",
                hold.firm,
                len(hold.missing_job_ids),
            )
            missing = ""
    return [
        hold.firm,
        hold.first_held.isoformat(),
        hold.last_held.isoformat(),
        str(hold.days_held),
        missing,
    ]
