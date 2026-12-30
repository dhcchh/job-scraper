"""Send the open jobs to the practice site, which shows them to its members.

Runs after a command has written to the sheet, reads the sheet, and never
changes it. The site only searches: which jobs are open, and when each was
first seen, is still decided here. Disabled unless JOBS_URL and JOBS_KEY are
set.

The site finds columns by name (`shared/jobs.ts` in its repository), so
adding one here is safe. Removing or renaming one isn't.
"""

import datetime
import gzip
import html
import json
import logging
import time

import gspread
import requests

from jobscraper import config
from jobscraper.alerts import _is_data_engineering_title
from jobscraper.cli import configure_logging
from jobscraper.enrichment.classify_region import (
    _PAC_AREAS,
    REGIONS,
    classify_region,
    is_excluded,
    office_countries,
    tab_name,
)
from jobscraper.enrichment.classify_roles import CATEGORIES
from jobscraper.models import FIELDS
from jobscraper.quality import validate_rows
from jobscraper.sheets.backfill import (
    _extract_url,
    _read_row_values,
    _tab_rows_for_refresh,
)
from jobscraper.sheets.writer import get_spreadsheet, get_worksheet

logger = logging.getLogger(__name__)

# The site's name for each category. Data engineering, which the sheet keeps
# with other roles, is a role of its own there.
ROLES = {
    "DS/ML/Algos": "ai",
    "DA/BI": "analysis",
    "SWE/DE": "software",
    "QT/QR": "quant",
    "SRE/DevOps": "sre",
}
DATA_ENGINEERING = "data-engineering"

COLUMNS = (
    "id", "company", "title", "location", "places", "level", "type", "team",
    "salary", "url", "posted", "found", "role",
)

ASIA_PACIFIC = "Asia-Pacific"
ELSEWHERE = "Rest of the world"

# The site refuses a list over 1 MB, so say so well before that.
WARN_BYTES = 800_000
_RETRY_WAITS = (5, 20)
_TIMEOUT_SECONDS = 30


def read_jobs(spreadsheet: gspread.Spreadsheet) -> dict[str, list[dict]]:
    """Read every job tab into the site's lists, by region.

    A missing, empty or damaged tab stops everything: the site keeps its
    last good list, which is better than one with a role missing.
    """
    jobs: dict[str, list[dict]] = {region: [] for region in REGIONS}
    seen: set[tuple[str, str]] = set()
    for category, _keywords in CATEGORIES:
        for region in REGIONS:
            tab = tab_name(category, region)
            loaded = _tab_rows_for_refresh(get_worksheet(spreadsheet, tab))
            if loaded is None or None in loaded[1].values():
                raise RuntimeError(f"{tab!r} is empty or is missing a column")
            data_rows, index, url_cells = loaded
            rows = [_read_row_values(row, index) for row in data_rows]
            validate_rows([[row[field] for field in FIELDS] for row in rows])
            for row, url_cell in zip(rows, url_cells):
                key = (row["board"], row["job_id"])
                # A blank row, or one that a refresh hasn't moved off its old tab.
                if not all(key) or key in seen:
                    continue
                seen.add(key)
                jobs[region].append(_site_job(row, _extract_url(url_cell), category))
    empty = [region for region, found in jobs.items() if not found]
    if empty:
        raise RuntimeError(f"no jobs at all for {', '.join(empty)}")
    return jobs


def _site_job(row: dict[str, str], url: str, category: str) -> dict:
    title = _clean(row["title"])
    return {
        "id": row["job_id"],
        "company": row["board"],
        "title": title,
        "location": _clean(row["location"]),
        "places": places(row["location"]),
        "level": row["seniority"],
        "type": row["company_type"],
        "team": _clean(row["department"]),
        "salary": _clean(row["salary"]),
        "url": url if url.startswith(("https://", "http://")) else "",
        "posted": row["first_published"],
        "found": row["scraped_date"],
        "role": DATA_ENGINEERING if _is_data_engineering_title(title) else ROLES[category],
    }


def _clean(text: str) -> str:
    """Undo HTML escapes such as `&amp;`, and stray spaces and line breaks."""
    return " ".join(html.unescape(text).split())


def places(location: str) -> list[str]:
    """Name the Asia-Pacific countries of a job's offices, and whether it has others.

    An office in an excluded country isn't a reason to show the job anywhere.
    """
    found = []
    for office in location.split(" | "):
        if is_excluded(office):
            continue
        if classify_region(office) != "PAC":
            found.append(ELSEWHERE)
            continue
        [country] = office_countries(office)
        found.append(ASIA_PACIFIC if country in _PAC_AREAS else country)
    return list(dict.fromkeys(found)) or [ELSEWHERE]


def build_body(jobs: list[dict], updated: datetime.datetime) -> bytes:
    """Compress a list. The site passes it on as it is, to save its computing time."""
    body = {
        "updated": updated.isoformat(timespec="seconds"),
        "columns": COLUMNS,
        "rows": [[job[name] for name in COLUMNS] for job in jobs],
    }
    text = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    return gzip.compress(text.encode(), mtime=0)


def send(region: str, jobs: list[dict], updated: datetime.datetime) -> None:
    """Replace one of the site's lists, retrying if the site is briefly down.

    Errors never include the request, whose headers hold the key.
    """
    body = build_body(jobs, updated)
    if len(body) > WARN_BYTES:
        logger.warning("publish: the %s list is %d bytes; the site stops at 1 MB", region, len(body))
    for wait in (*_RETRY_WAITS, None):
        try:
            response = requests.put(
                f"{config.JOBS_URL}/api/jobs/{region.lower()}",
                params={"jobs": len(jobs)},
                data=body,
                headers={
                    "Authorization": f"Bearer {config.JOBS_KEY}",
                    "Content-Type": "application/gzip",
                },
                timeout=_TIMEOUT_SECONDS,
            )
            status = response.status_code
            if status == 200:
                logger.info("publish: sent %d %s job(s), %d bytes", len(jobs), region, len(body))
                return
            problem, retry = f"HTTP {status}", status >= 500 or status == 429
        except requests.RequestException as exc:
            problem, retry = type(exc).__name__, True
        if not retry or wait is None:
            raise RuntimeError(f"the site didn't take the {region} list: {problem}")
        logger.warning("publish: %s, retrying in %ds", problem, wait)
        time.sleep(wait)


def publish() -> None:
    if not config.JOBS_URL or not config.JOBS_KEY:
        logger.info("publish: not configured, skipping")
        return
    # Both lists are read and checked before either is sent.
    jobs = read_jobs(get_spreadsheet(read_only=True))
    updated = datetime.datetime.now(datetime.timezone.utc)
    for region, found in jobs.items():
        send(region, found, updated)


if __name__ == "__main__":
    configure_logging()
    publish()
