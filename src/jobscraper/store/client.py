"""Read and write the database through the practice site.

The scraper has no access to Cloudflare itself: a token there can't be
limited to one database, so it would reach the members' data too. The site
accepts these requests with JOBS_KEY (`worker/job-store.ts` in its
repository).
"""

import datetime
import gzip
import json
import logging
import time
from collections.abc import Iterable, Mapping, Sequence

import requests

from jobscraper import config
from jobscraper.sheets.prune_holds import Hold
from jobscraper.store.changes import Changes
from jobscraper.store.records import FIELDS, State, StoredJob

logger = logging.getLogger(__name__)

# The site's page size. In pieces of 500 jobs it stays within the 10 ms of
# computing that the free plan allows for a request.
PIECE = 500
# It refuses a request over 1 MB, and full descriptions are long.
MAX_PIECE_BYTES = 800_000
_RETRY_WAITS = (5, 20)
_TIMEOUT_SECONDS = 30


def is_configured() -> bool:
    return bool(config.JOBS_URL and config.JOBS_KEY)


def read_state() -> State:
    """Read the open jobs, the holds and the announced companies."""
    jobs: dict[tuple[str, str], StoredJob] = {}
    after: dict[str, str] = {}
    while True:
        rows = _request("GET", "jobs", params=after).json()
        for row in rows:
            job = StoredJob(**dict(zip(FIELDS, row, strict=True)))
            jobs[job.key] = job
        if len(rows) < PIECE:
            break
        after = {"company": rows[-1][0], "id": rows[-1][1]}
    rest = _request("GET", "rest").json()
    return State(
        jobs,
        {row[0]: _read_hold(row) for row in rest["holds"]},
        dict(rest["companies"]),
    )


def save(changes: Changes) -> int:
    """Save a run's changes, and return how many rows the database wrote.

    A normal run fits in one request, which saves all of it or nothing. A
    bigger one sends its jobs first and closes jobs last. Every write can be
    repeated safely, so a run that breaks off is finished by the next one.
    """
    pieces = _pieces([*changes.added, *changes.updated])
    # Many closed jobs could push the last piece over the site's limit.
    fits = len(changes.closed) <= PIECE
    last = pieces.pop() if pieces and fits else []
    written = sum(_send(put=piece) for piece in pieces)
    return written + _send(put=last, close=changes.closed, holds=changes.holds)


def save_state(state: State) -> int:
    """Fill the database from another store."""
    written = sum(_send(put=piece) for piece in _pieces(list(state.jobs.values())))
    return written + _send(holds=state.holds, companies=state.companies)


def save_companies(companies: Mapping[str, str]) -> int:
    """Remember companies as announced, or change their type."""
    return _send(companies=companies)


def save_backup(state: State, day: datetime.date) -> None:
    """Keep a copy of what can't be fetched again."""
    copy = {
        "found": [[*job.key, job.found] for job in state.jobs.values()],
        "holds": [_hold_row(hold) for hold in state.holds.values()],
        "companies": list(state.companies.items()),
    }
    _request("PUT", f"backups/{day.isoformat()}", data=gzip.compress(_json(copy).encode(), mtime=0))


def _pieces(jobs: Sequence[StoredJob]) -> list[list[StoredJob]]:
    """Split jobs into requests the site accepts."""
    pieces: list[list[StoredJob]] = []
    size = 0
    for job in jobs:
        job_size = len(_json(_row(job)).encode()) + 1
        if not pieces or len(pieces[-1]) == PIECE or size + job_size > MAX_PIECE_BYTES:
            pieces.append([])
            size = 0
        pieces[-1].append(job)
        size += job_size
    return pieces


def _send(
    *,
    put: Iterable[StoredJob] = (),
    close: Iterable[tuple[str, str]] = (),
    holds: Mapping[str, Hold] | None = None,
    companies: Mapping[str, str] | None = None,
) -> int:
    """Send one set of changes. An empty line leaves that part as it is."""
    lines = (
        _json([_row(job) for job in put]) if put else "",
        _json(list(close)) if close else "",
        _json([_hold_row(hold) for hold in holds.values()]) if holds is not None else "",
        _json(list(companies.items())) if companies else "",
    )
    return _request("POST", "changes", data="\n".join(lines).encode()).json()["written"]


def _json(value: object) -> str:
    # Line breaks inside a value are escaped, so each list stays on one line.
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _row(job: StoredJob) -> list[str]:
    return [getattr(job, name) for name in FIELDS]


def _hold_row(hold: Hold) -> list[object]:
    return [
        hold.firm,
        hold.first_held.isoformat(),
        hold.last_held.isoformat(),
        hold.days_held,
        _json(sorted(hold.missing_job_ids or ())),
    ]


def _read_hold(row: list) -> Hold:
    firm, first_held, last_held, days_held, missing = row
    return Hold(
        firm,
        datetime.date.fromisoformat(first_held),
        datetime.date.fromisoformat(last_held),
        days_held,
        # No IDs means they weren't known, which starts the hold again.
        frozenset(json.loads(missing)) or None,
    )


def _request(method: str, path: str, **kwargs) -> requests.Response:
    """Call the site, retrying if it's briefly down.

    Errors never include the request, whose headers hold the key.
    """
    problem = ""
    for wait in (*_RETRY_WAITS, None):
        try:
            response = requests.request(
                method,
                f"{config.JOBS_URL}/api/job-store/{path}",
                headers={
                    "Authorization": f"Bearer {config.JOBS_KEY}",
                    "Content-Type": "application/json",
                },
                timeout=_TIMEOUT_SECONDS,
                **kwargs,
            )
            status = response.status_code
            if status == 200:
                return response
            problem = f"HTTP {status} {_reason(response)}".strip()
            retry = status >= 500 or status == 429
        except requests.RequestException as exc:
            problem, retry = type(exc).__name__, True
        if not retry or wait is None:
            break
        logger.warning("database: %s, retrying in %ds", problem, wait)
        time.sleep(wait)
    raise RuntimeError(f"the database didn't take {method} {path}: {problem}")


def _reason(response: requests.Response) -> str:
    try:
        return str(response.json()["error"])
    except (ValueError, KeyError, TypeError):
        return ""
