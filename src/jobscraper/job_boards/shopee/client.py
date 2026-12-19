"""Shopee careers-site (careers.shopee.sg) client.

careers.shopee.sg lists Shopee's postings, SPX Express's and Monee's among
them, from Sea's own applicant tracking system. Its jobs page searches through
`https://ats.workatsea.com/ats/api/v1/user/job/list/`, an undocumented,
unauthenticated JSON endpoint; this client uses the same endpoint. Neither
host has a robots.txt. A board token lists Sea's city IDs, comma-separated:
"25" is Singapore.

- The search filters on `city_ids`, repeated once per city, and returns at
  most 1,000 postings a page: a larger `limit` answers "Param invalid".
- An unknown city ID is no error: the search ignores it. The site's
  metadata (`/user/meta/slice/`) lists every city, so a token city it
  doesn't list fails the board.
- The metadata names each city's country by its ISO code. Sea calls Taiwan
  "Taipei", which the region rules would read as no country.
- It names the departments and the employment levels too. The site asks
  with `from_career=true`, which leaves out departments that 77 of 2,477
  postings named (2026-12-19), so this client doesn't. "Internship", "Entry
  Level" or "Experienced (Team Lead)" is a seniority fallback for a title
  without one.
- An empty listing answers `null` for its jobs, which fails the board.
- A posting has no date. The `post_type` the site links to Monee's careers
  site had no postings on 2026-12-19.
"""

import datetime
import functools
import logging
from urllib.parse import quote, urlencode

from jobscraper.enrichment.normalize_location import normalize_office
from jobscraper.job_boards.common.http import IncompleteBoardResponse, get_with_retries
from jobscraper.job_boards.common.jobs import build_job, html_sections, jobs_from
from jobscraper.job_boards.common.pagination import paginate_with_retries
from jobscraper.models import Job

logger = logging.getLogger(__name__)

_PROVIDER = "shopee"
_API = "https://ats.workatsea.com/ats/api/v1"
_LIST_URL = f"{_API}/user/job/list/"
_META_URL = f"{_API}/user/meta/slice/"

# The metadata sections the site asks for by bit: FlatLocations (16),
# EmploymentLevelList (2048) and DeptList (1 << 18).
_META_FLAGS = 16 | 2048 | (1 << 18)

_PAGE_SIZE = 1000

_JOB_URL = "https://careers.shopee.sg/job-detail/{job_id}/1"
# The site sends a posting of this type to Monee's careers site instead.
_MONEE_POST_TYPE = 4
_MONEE_JOB_URL = "https://careers.monee.com/job-detail?id={job_id}&source_from=1"


def fetch_shopee_jobs(
    token: str,
    firm: str,
    company_type: str,
    *,
    scraped_date: datetime.date | None = None,
) -> list[Job]:
    """Fetch and normalize every open Shopee posting in the token's cities."""
    cities = token.split(",")
    meta = _fetch_meta(token, cities)
    raw_jobs = paginate_with_retries(
        _PROVIDER,
        token,
        f"{_LIST_URL}?{urlencode([('city_ids', city) for city in cities])}",
        cursor_param="offset",
        page_size_param="limit",
        page_size=_PAGE_SIZE,
        total_key="total_count",
        items_key="job_list",
        id_key="job_id",
        envelope_key="data",
    )
    in_scope = [raw for raw in raw_jobs if str(raw.get("city_id")) in cities]
    if len(in_scope) < len(raw_jobs):
        logger.info(
            "%s[%s]: dropped %d posting(s) outside the token's cities",
            _PROVIDER,
            token,
            len(raw_jobs) - len(in_scope),
        )
    return jobs_from(
        _PROVIDER,
        token,
        in_scope,
        functools.partial(_to_job, meta=meta),
        firm,
        company_type,
        scraped_date,
    )


class _Meta:
    """The offices, departments and employment levels the site names."""

    def __init__(self, payload: dict):
        # Each city's office, named with its country. Only these cities can
        # be searched, so every posting kept is in one of them.
        self.offices: dict[str, str] = {}
        for entry in _entries(payload, "flat_locations"):
            country = _text(entry.get("region_abbr")) or _text(entry.get("region_name"))
            if country:
                self.offices[str(entry.get("city_id"))] = normalize_office(
                    _text(entry.get("city_name")), country
                )
        self.departments = {
            str(entry.get("dept_id")): _text(entry.get("dept_name"))
            for entry in _entries(payload, "dept_list")
        }
        self.levels = {
            str(entry.get("employment_level_id")): _text(entry.get("default_text"))
            for entry in _entries(payload, "employment_level_list")
        }


def _fetch_meta(token: str, cities: list[str]) -> _Meta:
    response = get_with_retries(_PROVIDER, token, _META_URL, params={"flags": _META_FLAGS})
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("code") != 0:
        raise IncompleteBoardResponse(f"{_PROVIDER}[{token}]: metadata request failed")
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("flat_locations"), list):
        raise IncompleteBoardResponse(f"{_PROVIDER}[{token}]: metadata lists no cities")
    meta = _Meta(data)
    unknown = [city for city in cities if city not in meta.offices]
    if unknown:
        raise IncompleteBoardResponse(
            f"{_PROVIDER}[{token}]: Sea lists no city {', '.join(unknown)}"
        )
    return meta


def _entries(payload: dict, key: str) -> list[dict]:
    entries = payload.get(key)
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict)]


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _url(raw: dict) -> str:
    job_id = quote(str(raw["job_id"]), safe="")
    if raw.get("post_type") == _MONEE_POST_TYPE:
        return _MONEE_JOB_URL.format(job_id=job_id)
    return _JOB_URL.format(job_id=job_id)


def _to_job(
    raw: dict, firm: str, company_type: str, scraped_date: datetime.date, *, meta: _Meta
) -> Job:
    return build_job(
        _PROVIDER,
        firm,
        company_type,
        scraped_date,
        job_id=raw["job_id"],
        title=_text(raw.get("job_name")),
        location=meta.offices[str(raw["city_id"])],
        url=_url(raw),
        department=meta.departments.get(str(raw.get("department_id")), ""),
        employment_type=meta.levels.get(str(raw.get("employment_id")), ""),
        description=lambda: html_sections(
            raw, ("sub_team_description", "job_description", "requirements")
        ),
    )
