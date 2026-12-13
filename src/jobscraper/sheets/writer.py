"""Google Sheets access, formatting, append, and pruning helpers."""

import dataclasses
import json
import logging
import time
from collections import Counter
from collections.abc import Iterable, Mapping

import gspread
import requests
from google.oauth2.service_account import Credentials
from gspread.exceptions import APIError

from jobscraper import config
from jobscraper.models import DATE_FIELDS, FIELDS, Job
from jobscraper.quality import validate_rows

logger = logging.getLogger(__name__)

_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
_READ_ONLY_SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]

HEADER = list(FIELDS)
_BOARD_INDEX = HEADER.index("board")
_JOB_ID_INDEX = HEADER.index("job_id")

# A board that "succeeds" but has quietly broken (a WAF page parsed as an
# empty list, a pagination or job_id change) looks just like a firm closing
# most of its postings at once, so pruning that much needs a human's say-so.
PRUNE_GUARD_MAX_FRACTION = 0.5
PRUNE_GUARD_MIN_ROWS = 5


def _check_expected_title(spreadsheet: gspread.Spreadsheet) -> None:
    """Reject a spreadsheet whose configured title does not match."""
    if config.GOOGLE_SHEET_TITLE and spreadsheet.title != config.GOOGLE_SHEET_TITLE:
        raise RuntimeError(
            f"GOOGLE_SHEET_ID resolved to spreadsheet {spreadsheet.title!r}, "
            f"but GOOGLE_SHEET_TITLE expects {config.GOOGLE_SHEET_TITLE!r} -- "
            "refusing to write to what looks like the wrong spreadsheet"
        )


# Seconds to wait before each retry of a request Sheets rejected for quota.
_QUOTA_RETRY_WAITS = (10, 20, 40, 60)
# Seconds to wait before each retry of a read that failed transiently. Sheets
# 5xx responses can be HTML error pages, which gspread reports as code -1.
_READ_RETRY_WAITS = (5, 15, 30)
_TRANSIENT_STATUSES = frozenset({500, 502, 503, 504})
_TRANSIENT_CONNECTION_ERRORS = (
    requests.exceptions.ConnectionError,
    requests.exceptions.ChunkedEncodingError,
    requests.exceptions.Timeout,
)


class _RetryingHTTPClient(gspread.HTTPClient):
    """Retry quota rejections, and transient 5xx or connection failures of reads.

    Writes are not retried after a 5xx or a dropped connection: an append
    may already have landed, and retrying could duplicate rows.
    """

    def request(self, method, *args, **kwargs):
        quota_waits = iter(_QUOTA_RETRY_WAITS)
        read_waits = iter(_READ_RETRY_WAITS if method.lower() == "get" else ())
        while True:
            try:
                return super().request(method, *args, **kwargs)
            except APIError as err:
                status = getattr(err.response, "status_code", None) or err.code
                if status == 429:
                    wait = next(quota_waits, None)
                    reason = "quota hit"
                elif status in _TRANSIENT_STATUSES:
                    wait = next(read_waits, None)
                    reason = f"read failed with HTTP {status}"
                else:
                    raise
                if wait is None:
                    raise
            except _TRANSIENT_CONNECTION_ERRORS as err:
                wait = next(read_waits, None)
                if wait is None:
                    raise
                reason = f"read failed ({type(err).__name__})"
            logger.warning("sheets %s, retrying in %ds", reason, wait)
            time.sleep(wait)


def get_spreadsheet(*, read_only: bool = False) -> gspread.Spreadsheet:
    """Open and validate the configured spreadsheet."""
    config.require_sheet_credentials()
    info = json.loads(config.GOOGLE_SERVICE_ACCOUNT_JSON)
    credentials = Credentials.from_service_account_info(
        info, scopes=_READ_ONLY_SCOPES if read_only else _SCOPES
    )
    client = gspread.authorize(credentials, http_client=_RetryingHTTPClient)
    spreadsheet = client.open_by_key(config.GOOGLE_SHEET_ID)
    _check_expected_title(spreadsheet)
    return spreadsheet


def get_worksheet(spreadsheet: gspread.Spreadsheet, name: str) -> gspread.Worksheet:
    """Return a named worksheet."""
    return spreadsheet.worksheet(name)


_DATE_FORMAT = {"numberFormat": {"type": "DATE", "pattern": "yyyy-mm-dd"}}


def format_tab(worksheet: gspread.Worksheet) -> None:
    """Apply every managed format to a tab in one write.

    That's `yyyy-mm-dd` date columns, a clipped description column (so a
    long JD doesn't blow up its row's height), a frozen header row, and the
    basic filter. One batch rather than a call each keeps a ten-tab refresh
    well under Sheets' 60-writes-per-minute quota.
    """
    if not _has_client(worksheet):
        return
    metadata = _sheet_metadata(worksheet)
    requests = [
        *(_repeat_cell(worksheet, name, _DATE_FORMAT) for name in DATE_FIELDS),
        _repeat_cell(worksheet, "description", {"wrapStrategy": "CLIP"}),
        *_freeze_header_requests(worksheet, metadata),
        *_filter_requests(worksheet, metadata),
    ]
    worksheet.client.batch_update(worksheet.spreadsheet_id, {"requests": requests})


def set_basic_filter(worksheet: gspread.Worksheet) -> None:
    """Apply a basic filter over all managed columns, in one write."""
    if not _has_client(worksheet):
        return
    worksheet.client.batch_update(
        worksheet.spreadsheet_id,
        {"requests": _filter_requests(worksheet, _sheet_metadata(worksheet))},
    )


def _has_client(worksheet: gspread.Worksheet) -> bool:
    return hasattr(worksheet, "client") and hasattr(worksheet, "spreadsheet_id")


def _repeat_cell(worksheet: gspread.Worksheet, field: str, cell_format: dict) -> dict:
    """Format one managed column below the header, wherever `FIELDS` puts it."""
    column = FIELDS.index(field)
    return {
        "repeatCell": {
            "range": {
                "sheetId": worksheet.id,
                "startRowIndex": 1,
                "startColumnIndex": column,
                "endColumnIndex": column + 1,
            },
            "cell": {"userEnteredFormat": cell_format},
            "fields": "userEnteredFormat(%s)" % ",".join(cell_format),
        }
    }


def _freeze_header_requests(worksheet: gspread.Worksheet, metadata: dict) -> list[dict]:
    """Freeze the header row, unless it's the only row: Sheets rejects that."""
    row_count = metadata["properties"].get("gridProperties", {}).get("rowCount", 0)
    if row_count < 2:
        return []
    return [
        {
            "updateSheetProperties": {
                "properties": {
                    "sheetId": worksheet.id,
                    "gridProperties": {"frozenRowCount": 1},
                },
                "fields": "gridProperties.frozenRowCount",
            }
        }
    ]


def _filter_requests(worksheet: gspread.Worksheet, metadata: dict) -> list[dict]:
    """Set the basic filter, and stretch saved filter views to match it."""
    grid_range = {
        "sheetId": worksheet.id,
        "startRowIndex": 0,
        "startColumnIndex": 0,
        "endColumnIndex": len(FIELDS),
    }
    basic_filter = {**metadata.get("basicFilter", {}), "range": grid_range}
    return [
        {"setBasicFilter": {"filter": basic_filter}},
        *(
            {
                "updateFilterView": {
                    "filter": {"filterViewId": view_id, "range": grid_range},
                    "fields": "range",
                }
            }
            for view_id in (view["filterViewId"] for view in metadata.get("filterViews", []))
        ),
    ]


def _sheet_metadata(worksheet: gspread.Worksheet) -> dict:
    """Read existing filters; fail before replacing settings we could not read."""
    metadata = worksheet.client.fetch_sheet_metadata(
        worksheet.spreadsheet_id, params={"includeGridData": "false"}
    )
    return next(
        item for item in metadata["sheets"]
        if item["properties"]["sheetId"] == worksheet.id
    )


def append_jobs(
    worksheet: gspread.Worksheet,
    jobs: list[Job],
    existing_keys: Iterable[tuple[str, str]],
) -> list[Job]:
    """Append jobs not already tracked by `(board, job_id)`.

    `existing_keys` comes from the tab's `PrunePlan`, whose read also
    checked the header.
    """
    if not jobs:
        logger.info("no jobs to append")
        return []

    existing = set(existing_keys)
    new_jobs = []
    for job in jobs:
        key = (job.board, job.job_id)
        if key not in existing:
            new_jobs.append(job)
            existing.add(key)
    skipped = len(jobs) - len(new_jobs)

    if not new_jobs:
        logger.info("no new jobs to append (%d already tracked)", skipped)
        return []

    rows = [job.to_row() for job in new_jobs]
    validate_rows(rows)
    # With a filter on, Sheets appends after the last visible row. The default
    # OVERWRITE would then write over the hidden rows below it.
    worksheet.append_rows(
        rows, value_input_option="USER_ENTERED", insert_data_option="INSERT_ROWS"
    )
    set_basic_filter(worksheet)
    logger.info(
        "appended %d new row(s), skipped %d already-tracked", len(rows), skipped
    )
    return new_jobs


@dataclasses.dataclass(frozen=True, slots=True)
class PrunePlan:
    """One tab's closed rows, found before any tab is pruned."""

    worksheet: gspread.Worksheet
    closed_rows: dict[str, list[int]]  # board -> 1-based data row indexes
    tracked_counts: Counter[str]  # board -> rows in the tab, closed or not
    keys: frozenset[tuple[str, str]]  # (board, job_id) of every row in the tab
    # board -> job_ids of its closed rows, which a prune hold remembers.
    closed_job_ids: Mapping[str, frozenset[str]] = dataclasses.field(
        default_factory=dict
    )


def plan_prune(
    worksheet: gspread.Worksheet,
    current_jobs: list[Job],
    fetched_boards: set[str],
) -> PrunePlan:
    """Find rows confirmed absent from successfully fetched boards."""
    closed_rows: dict[str, list[int]] = {}
    closed_job_ids: dict[str, set[str]] = {}
    tracked_counts: Counter[str] = Counter()
    keys: set[tuple[str, str]] = set()
    all_values = worksheet.get_all_values()
    if not all_values:
        _check_header(worksheet, [])

    header, *data_rows = all_values
    _check_header(worksheet, header)
    current_keys = {(job.board, job.job_id) for job in current_jobs}
    for row_index, row in enumerate(data_rows, start=1):
        key = _row_key(row)
        if key is None:
            continue  # can't confirm closure -- leave it alone
        board, job_id = key
        keys.add(key)
        tracked_counts[board] += 1
        if board in fetched_boards and key not in current_keys:
            closed_rows.setdefault(board, []).append(row_index)
            closed_job_ids.setdefault(board, set()).add(job_id)
    return PrunePlan(
        worksheet,
        closed_rows,
        tracked_counts,
        frozenset(keys),
        {board: frozenset(ids) for board, ids in closed_job_ids.items()},
    )


def held_back_prunes(
    plans: Iterable[PrunePlan],
    fetched_counts: Mapping[str, int],
) -> dict[str, str]:
    """Return firm -> reason for each firm whose prune looks like a broken fetch.

    Plans must be collected before appending. Held-back firms are not
    appended either, so retrying cannot inflate their tracked baseline.
    """
    closed: Counter[str] = Counter()
    tracked: Counter[str] = Counter()
    for plan in plans:
        for board, rows in plan.closed_rows.items():
            closed[board] += len(rows)
        tracked.update(plan.tracked_counts)

    held_back = {}
    for firm, closed_count in sorted(closed.items()):
        previously_tracked = tracked[firm]
        if fetched_counts.get(firm, 0) == 0:
            held_back[firm] = (
                f"board returned 0 postings; would prune all {closed_count} "
                "tracked row(s)"
            )
        elif (
            closed_count >= PRUNE_GUARD_MIN_ROWS
            and closed_count > PRUNE_GUARD_MAX_FRACTION * previously_tracked
        ):
            held_back[firm] = (
                f"would prune {closed_count} of {previously_tracked} tracked row(s)"
            )
    return held_back


def apply_prune(plan: PrunePlan, held_back: Iterable[str] = ()) -> int:
    """Delete a plan's closed rows, except those of held-back firms."""
    held_back = set(held_back)
    closed_row_indexes = sorted(
        row_index
        for board, row_indexes in plan.closed_rows.items()
        if board not in held_back
        for row_index in row_indexes
    )
    pruned_count = len(closed_row_indexes)
    if pruned_count == 0:
        logger.info("prune: no closed postings")
        return 0

    worksheet = plan.worksheet
    # Delete bottom-up so one request cannot shift a later row index.
    requests = [
        {
            "deleteDimension": {
                "range": {
                    "sheetId": worksheet.id,
                    "dimension": "ROWS",
                    "startIndex": row_index,
                    "endIndex": row_index + 1,
                }
            }
        }
        for row_index in reversed(closed_row_indexes)
    ]
    worksheet.client.batch_update(worksheet.spreadsheet_id, {"requests": requests})
    set_basic_filter(worksheet)
    logger.info("prune: removed %d closed posting(s)", pruned_count)
    return pruned_count


def _check_header(worksheet: gspread.Worksheet, header: list[str]) -> None:
    """Require managed columns in FIELDS order; tolerate extra trailing columns."""
    if header[: len(HEADER)] != HEADER:
        raise RuntimeError(
            f"{worksheet.title!r}: sheet header {header!r} doesn't start with "
            f"this code's FIELDS {HEADER!r} -- refusing to append or prune. "
            "The sheet was likely migrated by code this checkout doesn't have "
            "(or vice versa): push that code, or rerun sheets.backfill from a "
            "pushed checkout."
        )


def _row_key(row: list[str]) -> tuple[str, str] | None:
    """Read a row's `(board, job_id)`, returning None for a short row."""
    try:
        return (row[_BOARD_INDEX], row[_JOB_ID_INDEX])
    except IndexError:
        return None
