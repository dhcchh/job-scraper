"""Eightfold PCSX search client.

Some Eightfold tenants have moved to PCSX, Eightfold's newer careers site.
Their `/api/apply/v2/jobs`, which `eightfold.client` reads, answers HTTP 403
"Not authorized for PCSX" (PayPal, NVIDIA, Micron and Morgan Stanley among
them, 2026-12-13). Their careers page searches through
`https://<subdomain>.eightfold.ai/api/pcsx/search` instead, which robots.txt
allows. It is undocumented. It needs the tenant's careers `domain` and
returns 10 postings a page, whatever page size is asked for.

A board token names the tenant's eightfold.ai subdomain, its careers domain
and one location to search, separated by slashes:
"paypal/paypal.com/Singapore". A search for a location is a distance search
that may add remote postings, so a posting none of whose offices names the
location is dropped.

Pages are fetched one at a time, newest first. PCSX has answered HTTP 429
"Please try again later" to a handful of quick requests on some tenants, and
a search for one location is a few pages. A snapshot whose pages repeat a
posting is partial, as for the v2 API.
"""

import datetime
import functools
import logging
from urllib.parse import urlencode

from jobscraper.enrichment.normalize_location import normalize_locations
from jobscraper.job_boards.common.http import RepeatedIds
from jobscraper.job_boards.common.jobs import build_job, jobs_or_partial
from jobscraper.job_boards.common.pagination import paginate_with_retries
from jobscraper.job_boards.eightfold.client import epoch_date
from jobscraper.models import Job

logger = logging.getLogger(__name__)

_PAGE_SIZE = 10


def fetch_eightfold_pcsx_jobs(
    token: str,
    firm: str,
    company_type: str,
    *,
    scraped_date: datetime.date | None = None,
) -> list[Job]:
    """Fetch and normalize every open posting in the token's location."""
    subdomain, domain, location = token.split("/")
    site = f"https://{subdomain}.eightfold.ai"
    query = urlencode({"domain": domain, "location": location, "sort_by": "timestamp"})
    url = f"{site}/api/pcsx/search?{query}"

    def fetch_raw() -> list[dict]:
        try:
            raw_jobs = paginate_with_retries(
                "eightfold_pcsx",
                token,
                url,
                cursor_param="start",
                page_size_param="num",
                page_size=_PAGE_SIZE,
                total_key="count",
                items_key="positions",
                envelope_key="data",
            )
        except RepeatedIds as exc:
            raise RepeatedIds(str(exc), _in_location(exc.items, token, location)) from exc
        return _in_location(raw_jobs, token, location)

    return jobs_or_partial(
        "eightfold_pcsx",
        token,
        fetch_raw,
        functools.partial(_to_job, site=site),
        firm,
        company_type,
        scraped_date,
    )


def _in_location(raw_jobs: list[dict], token: str, location: str) -> list[dict]:
    """Keep the postings with an office naming the location."""
    wanted = location.casefold()
    kept = [
        raw
        for raw in raw_jobs
        if any(wanted in str(office).casefold() for office in raw.get("locations") or [])
    ]
    if len(kept) < len(raw_jobs):
        logger.info(
            "eightfold_pcsx[%s]: dropped %d posting(s) outside %s",
            token,
            len(raw_jobs) - len(kept),
            location,
        )
    return kept


def _to_job(
    raw: dict, firm: str, company_type: str, scraped_date: datetime.date, *, site: str
) -> Job:
    path = raw.get("positionUrl")
    return build_job(
        "eightfold_pcsx",
        firm,
        company_type,
        scraped_date,
        job_id=raw["id"],
        title=(raw.get("name") or "").strip(),
        department=(raw.get("department") or "").strip(),
        # `standardizedLocations` would be shorter, but its "Tokyo, Tokyo, JP"
        # and bare "SG" don't resolve to a country.
        location=normalize_locations(raw.get("locations") or []),
        url=(
            f"{site}{path}"
            if isinstance(path, str) and path.startswith("/")
            else f"{site}/careers/job/{raw['id']}"
        ),
        first_published=epoch_date(raw.get("postedTs")),
    )
