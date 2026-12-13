"""TikTok careers-site (lifeattiktok.com) client.

lifeattiktok.com has no documented API. Its search page posts to
`api.lifeattiktok.com/api/v1/public/supplier/search/job/posts`, an
unauthenticated JSON endpoint that answers HTTP 400 unless the request
carries a `website-path: tiktok` header; this client uses the same endpoint.
A board token lists the site's city codes, comma-separated: "CT_163" is
Singapore.

One request returns the whole listing. The endpoint honours a page size far
above any city's postings (1,823 rows in one response, checked 2026-11-21),
so there is no paging for a posting added mid-fetch to shift. A list shorter
than the response's `count` fails the board.

Each posting names one city. The listing has no date of its own, so the
first-published date is the creation time the posting ID encodes. Its salary
fields were empty on every Singapore posting checked.

The site posts one job under several IDs and requisition codes, with
near-identical titles and descriptions: 32 repeats among 323 tracked
Singapore postings (2026-12-13). Only the oldest posting of each title is
kept (`collapse_reposts`).

ByteDance's careers site runs on the same system, with the same search and
posting fields and the same reposting, so its client reuses
`search_city_postings`, `collapse_reposts` and `posting_fields`.
"""

import datetime
import logging
import re

from jobscraper.enrichment.normalize_location import normalize_office
from jobscraper.job_boards.common.http import (
    IncompleteBoardResponse,
    post_with_retries,
    require_job_list,
)
from jobscraper.job_boards.common.jobs import build_job, jobs_from
from jobscraper.models import Job, normalize_date

logger = logging.getLogger(__name__)

_SEARCH_URL = "https://api.lifeattiktok.com/api/v1/public/supplier/search/job/posts"
_HEADERS = {"website-path": "tiktok"}
_JOB_URL = "https://lifeattiktok.com/search/{id}"

# Far above any city's postings, so one response is the whole listing.
_LIMIT = 3000

# A city_info parent chain runs city -> state -> country.
_COUNTRY_LEVEL = 1

# A posting ID's top 32 bits are its creation time in Unix seconds. ByteDance's
# own search shares the ID scheme and also returns `publish_time`: 197 of 200
# of its IDs fell within a day of it, and all 200 within 5.2 days (2026-11-21).
_ID_TIME_SHIFT = 32
# ByteDance was founded in 2012, so an earlier date means the ID isn't one.
_EARLIEST_ID_DATE = datetime.date(2012, 1, 1)


def fetch_tiktok_jobs(
    token: str,
    firm: str,
    company_type: str,
    *,
    scraped_date: datetime.date | None = None,
) -> list[Job]:
    """Fetch and normalize every open TikTok posting in the token's cities."""
    raw_jobs = collapse_reposts("tiktok", token, fetch_tiktok_postings(token))
    return jobs_from("tiktok", token, raw_jobs, _to_job, firm, company_type, scraped_date)


def fetch_tiktok_postings(token: str) -> list[dict]:
    """Return lifeattiktok.com's raw postings in the token's cities, reposts
    included."""
    return search_city_postings("tiktok", token, _SEARCH_URL, headers=_HEADERS)


def search_city_postings(
    source: str, token: str, url: str, *, headers: dict[str, str]
) -> list[dict]:
    """Return the postings a city search lists in the token's cities.

    An error code, a list shorter than its `count`, or a missing or repeated
    ID fails the board. A posting outside the token's cities is dropped.
    """
    cities = token.split(",")
    response = post_with_retries(
        source,
        token,
        url,
        json={"location_code_list": cities, "keyword": "", "limit": _LIMIT, "offset": 0},
        headers=headers,
    )
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("code") != 0:
        raise IncompleteBoardResponse(
            f"{source}[{token}]: search failed: {_describe(payload)}"
        )
    data = payload.get("data")
    raw_jobs = require_job_list(data, source, token, key="job_post_list")
    count = data.get("count")
    if isinstance(count, bool) or not isinstance(count, int) or count != len(raw_jobs):
        raise IncompleteBoardResponse(
            f"{source}[{token}]: {len(raw_jobs)} posting(s) returned of count {count!r}"
        )
    in_scope = [raw for raw in raw_jobs if _city_code(raw) in cities]
    if len(in_scope) < len(raw_jobs):
        logger.info(
            "%s[%s]: dropped %d posting(s) outside the token's cities",
            source,
            token,
            len(raw_jobs) - len(in_scope),
        )
    return in_scope


def collapse_reposts(source: str, token: str, raw_jobs: list[dict]) -> list[dict]:
    """Keep the oldest posting of each title, in listing order.

    A posting ID grows with its creation time, so the oldest has the
    smallest ID, and it stays the one kept for as long as it is open. A
    posting without a title is always kept.
    """
    oldest: dict[frozenset[str], dict] = {}
    for raw in sorted(raw_jobs, key=_id_order):
        oldest.setdefault(title_key(raw), raw)
    kept = [raw for raw in raw_jobs if not title_key(raw) or oldest[title_key(raw)] is raw]
    if len(kept) < len(raw_jobs):
        logger.info(
            "%s[%s]: dropped %d repost(s) of a title already listed",
            source,
            token,
            len(raw_jobs) - len(kept),
        )
    return kept


def title_key(raw: dict) -> frozenset[str]:
    """A posting's title as a set of words, to recognise one job posted twice.

    Case, punctuation, word order and repeated phrases don't count, and
    neither do the posting's city, "Open" right after it, or "ByteDance":
    "Data Analyst - Global Payment - Singapore Open - Global Payment" and
    "Data Analyst - Global Payment - Singapore" are one job.
    """
    city = _words(_name(raw.get("city_info")))
    title = (raw.get("title") or "").casefold()
    if city:
        title = re.sub(r"\b" + r"\s+".join(map(re.escape, city)) + r"\s+open\b", " ", title)
    return frozenset(set(_words(title)) - set(city) - {"bytedance"})


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9+#]+", text.casefold())


def _id_order(raw: dict) -> tuple[int, str]:
    """Order numeric ID strings by value: a shorter one is smaller."""
    post_id = str(raw["id"])
    return len(post_id), post_id


def _describe(payload: object) -> str:
    if not isinstance(payload, dict):
        return "response is not an object"
    return f"code {payload.get('code')!r}, message {payload.get('message')!r}"


def _city_code(raw: dict) -> str | None:
    return (raw.get("city_info") or {}).get("code")


def _to_job(
    raw: dict, firm: str, company_type: str, scraped_date: datetime.date
) -> Job:
    return build_job(
        "tiktok",
        firm,
        company_type,
        scraped_date,
        **posting_fields(raw),
        url=_JOB_URL.format(id=raw["id"]),
        first_published=id_created_date(raw["id"], scraped_date),
    )


def posting_fields(raw: dict) -> dict:
    """The `build_job` fields a posting gives the same way on both sites."""
    return {
        "job_id": raw["id"],
        "title": (raw.get("title") or "").strip(),
        "department": _name(raw.get("job_category")),
        "location": _location(raw.get("city_info") or {}),
        # "Intern", or "Regular" with a subject such as "Bachelor/Master
        # Graduate - 2027 Start": a seniority fallback for a title without one.
        "employment_type": " ".join(
            name
            for name in (_name(raw.get("recruit_type")), _name(raw.get("job_subject")))
            if name
        ),
        "description": lambda: "\n\n".join(
            text.strip()
            for text in (raw.get("description"), raw.get("requirement"))
            if text and text.strip()
        ),
    }


def id_created_date(post_id: object, scraped_date: datetime.date) -> str:
    """The UTC date a posting ID encodes, or "" if it encodes no plausible one."""
    try:
        seconds = int(str(post_id)) >> _ID_TIME_SHIFT
        created = datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).date()
    except (ValueError, OverflowError, OSError):
        return ""
    if not _EARLIEST_ID_DATE <= created <= scraped_date + datetime.timedelta(days=1):
        return ""
    return normalize_date(created)


def _name(entry: object) -> str:
    """An entry's English name: `en_name`, or `name.en_us` on ByteDance's
    job subjects."""
    if not isinstance(entry, dict):
        return ""
    name = entry.get("en_name")
    if not name and isinstance(entry.get("name"), dict):
        name = entry["name"].get("en_us")
    return name.strip() if isinstance(name, str) else ""


def _location(city_info: dict) -> str:
    """Name the city and the country at the top of its parent chain.

    ByteDance's city entries have no parent chain, so they name the city
    alone.
    """
    country = ""
    node = city_info.get("parent")
    while isinstance(node, dict):
        if node.get("location_type") == _COUNTRY_LEVEL:
            country = _name(node)
            break
        node = node.get("parent")
    return normalize_office(_name(city_info), country)
