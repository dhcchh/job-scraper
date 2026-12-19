"""Oracle Recruiting Cloud client.

A firm on Oracle Recruiting Cloud lists its postings on a candidate
experience site, `https://<host>/hcmUI/CandidateExperience/en/sites/<site>`.
The site searches through `recruitingCEJobRequisitions`, which Oracle's REST
reference documents but says is "only for Oracle internal use":
https://docs.oracle.com/en/cloud/saas/human-resources/farws/op-recruitingcejobrequisitions-get.html
It needs no sign-in. A board token names the tenant's host and its site
number: "iaziqy.fa.ocs.oraclecloud.com/CX_1".

- An unknown site number is no error: the search returns another site's
  postings. `recruitingCESites/<site>` answers 404 for one, so the site is
  checked there first, and an inactive site fails too.
- The search returns at most 200 postings a page, whatever `limit` asks for,
  and is paged by finder variables, not query parameters.
- `TotalJobsCount` can count postings the search never lists. Oracle's own
  site counted 3,436 and listed the same 3,434 in every sort order
  (2026-12-19). Such a posting keeps its place in the offsets, so its page
  comes back short and pages are fetched at fixed offsets. The paginator
  accepts the shortfall only when the oldest-first order lists the same
  postings as the newest-first one.
- The search result names no department, and its location names use ISO
  3166 country names.
"""

import datetime
import functools

import requests

from jobscraper.enrichment.normalize_location import normalize_locations
from jobscraper.job_boards.common.http import IncompleteBoardResponse, get_with_retries
from jobscraper.job_boards.common.jobs import build_job, html_sections, jobs_from
from jobscraper.job_boards.common.pagination import paginate_offsets
from jobscraper.models import Job, normalize_date

_PROVIDER = "oracle_recruiting"
_RESOURCES = "/hcmRestApi/resources/latest"

# The search ignores a larger `limit` (checked 2026-12-19).
_PAGE_SIZE = 200

# Four pages at a time keeps a pass short, so the total is less likely to
# change during it. A 3,400-posting site took about 65s one page at a time.
_PAGE_WORKERS = 4

_ORDERS = ("POSTING_DATES_DESC", "POSTING_DATES_ASC")

_ACTIVE_SITE = "ORA_ACTIVE"

# ISO 3166 names the region rules don't read, by the code the posting gives
# with them: "Seoul, Korea, Republic of" would otherwise land in RoW, and
# "Taiwan, Province of China" would read "Province of China, Taiwan".
_ISO_COUNTRY_NAMES = {
    "KR": ("Korea, Republic of", "South Korea"),
    "TW": ("Taiwan, Province of China", "Taiwan"),
    "VN": ("Viet Nam", "Vietnam"),
}


def fetch_oracle_recruiting_jobs(
    token: str,
    firm: str,
    company_type: str,
    *,
    scraped_date: datetime.date | None = None,
) -> list[Job]:
    """Fetch and normalize every open posting on the token's site."""
    host, site = token.split("/")
    base = f"https://{host}"
    _check_site(token, base, site)
    raw_jobs = paginate_offsets(
        _PROVIDER,
        token,
        functools.partial(_search_page, token, base, site),
        page_size=_PAGE_SIZE,
        orders=_ORDERS,
        total_key="TotalJobsCount",
        items_key="requisitionList",
        id_key="Id",
        workers=_PAGE_WORKERS,
    )
    return jobs_from(
        _PROVIDER,
        token,
        raw_jobs,
        functools.partial(_to_job, base=base, site=site),
        firm,
        company_type,
        scraped_date,
    )


def _check_site(token: str, base: str, site: str) -> None:
    """Fail unless the tenant has the site and it is active."""
    try:
        response = get_with_retries(
            _PROVIDER, token, f"{base}{_RESOURCES}/recruitingCESites/{site}",
            params={"onlyData": "true"},
        )
    except requests.exceptions.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            raise IncompleteBoardResponse(
                f"{_PROVIDER}[{token}]: the tenant has no site {site}"
            ) from exc
        raise
    payload = response.json()
    status = payload.get("StatusCode") if isinstance(payload, dict) else None
    if status != _ACTIVE_SITE:
        raise IncompleteBoardResponse(
            f"{_PROVIDER}[{token}]: site {site} is not active ({status!r})"
        )


def _search_page(token: str, base: str, site: str, offset: int, order: str) -> dict:
    response = get_with_retries(
        _PROVIDER,
        token,
        f"{base}{_RESOURCES}/recruitingCEJobRequisitions",
        params={
            "onlyData": "true",
            "expand": "requisitionList.secondaryLocations",
            "finder": (
                f"findReqs;siteNumber={site},limit={_PAGE_SIZE},"
                f"offset={offset},sortBy={order}"
            ),
        },
    )
    payload = response.json()
    searches = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(searches, list) or len(searches) != 1:
        raise IncompleteBoardResponse(f"{_PROVIDER}[{token}]: expected one search result")
    search = searches[0]
    if not isinstance(search, dict) or search.get("SiteNumber") != site:
        raise IncompleteBoardResponse(
            f"{_PROVIDER}[{token}]: the search answered for another site"
        )
    return search


def _office(name: object, country_code: object) -> str:
    """Rewrite an ISO country name the region rules don't read."""
    name = name.strip() if isinstance(name, str) else ""
    iso = _ISO_COUNTRY_NAMES.get(str(country_code or "").strip().upper())
    if iso is None:
        return name
    iso_name, common_name = iso
    if name.casefold() == iso_name.casefold():
        return common_name
    if name.casefold().endswith(f", {iso_name}".casefold()):
        return f"{name[: -len(iso_name)]}{common_name}"
    return name


def _location(raw: dict) -> str:
    offices = [_office(raw.get("PrimaryLocation"), raw.get("PrimaryLocationCountry"))]
    for secondary in raw.get("secondaryLocations") or []:
        if isinstance(secondary, dict):
            offices.append(_office(secondary.get("Name"), secondary.get("CountryCode")))
    return normalize_locations(offices)


def _to_job(
    raw: dict, firm: str, company_type: str, scraped_date: datetime.date, *,
    base: str, site: str,
) -> Job:
    return build_job(
        _PROVIDER,
        firm,
        company_type,
        scraped_date,
        job_id=raw["Id"],
        title=(raw.get("Title") or "").strip(),
        location=_location(raw),
        url=f"{base}/hcmUI/CandidateExperience/en/sites/{site}/job/{raw['Id']}",
        first_published=normalize_date(raw.get("PostedDate") or ""),
        description=lambda: html_sections(
            raw,
            ("ShortDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr"),
        ),
    )
