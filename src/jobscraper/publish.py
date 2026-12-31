"""Send the open jobs to the practice site, which shows them to its members.

The daily run does this after it has updated the database (`store/`). As a
command, it reads the database and sends the same lists again. The site only
searches: which jobs are open, and when each was first seen, is decided here.

The site finds columns by name (`shared/jobs.ts` in its repository), so
adding one here is safe. Removing or renaming one isn't.
"""

import datetime
import gzip
import html
import json
import logging
import time
from collections.abc import Iterable

import requests

from jobscraper import config
from jobscraper.cli import configure_logging
from jobscraper.enrichment.classify_region import (
    _PAC_AREAS,
    REGIONS,
    classify_region,
    is_excluded,
    office_countries,
)
from jobscraper.store import client
from jobscraper.store.records import StoredJob

logger = logging.getLogger(__name__)

COLUMNS = (
    "id", "company", "title", "location", "places", "level", "type", "team",
    "salary", "url", "posted", "found", "tags", "description",
)

ASIA_PACIFIC = "Asia-Pacific"
ELSEWHERE = "Rest of the world"

# The site refuses a list over 1 MB, so say so well before that.
WARN_BYTES = 800_000
_RETRY_WAITS = (5, 20)
_TIMEOUT_SECONDS = 30


def site_lists(stored: Iterable[StoredJob]) -> dict[str, list[dict]]:
    """Sort the open jobs into the site's lists, by region.

    A region without jobs stops everything: the site keeps its last good
    list, which is better than an empty one.
    """
    jobs: dict[str, list[dict]] = {region: [] for region in REGIONS}
    for job in stored:
        jobs[classify_region(job.location)].append(_site_job(job))
    empty = [region for region, found in jobs.items() if not found]
    if empty:
        raise RuntimeError(f"no jobs at all for {', '.join(empty)}")
    return jobs


def _site_job(job: StoredJob) -> dict:
    return {
        "id": job.id,
        "company": job.company,
        "title": _clean(job.title),
        "location": _clean(job.location),
        "places": places(job.location),
        "level": job.level,
        "type": job.type,
        "team": _clean(job.team),
        "salary": _clean(job.salary),
        "url": job.url if job.url.startswith(("https://", "http://")) else "",
        "posted": job.posted,
        "found": job.found,
        "tags": job.tags.split(","),
        # Blank unless the firm is in FIRMS_NEEDING_DESCRIPTION.
        "description": job.description.strip(),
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


def publish(stored: Iterable[StoredJob]) -> None:
    """Send both lists, once both are ready."""
    jobs = site_lists(stored)
    updated = datetime.datetime.now(datetime.timezone.utc)
    for region, found in jobs.items():
        send(region, found, updated)


def run() -> None:
    config.require_site()
    publish(client.read_state().jobs.values())


if __name__ == "__main__":
    configure_logging()
    run()
