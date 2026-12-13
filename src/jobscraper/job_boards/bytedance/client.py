"""ByteDance careers-site (joinbytedance.com) client.

joinbytedance.com is ByteDance's English careers site. Its listing comes
from `jobs.bytedance.com/api/v1/search/job/posts`, the system behind
lifeattiktok.com too: the same city search, city codes and posting fields,
so the search and the fields are TikTok's (`tiktok.client`). This endpoint
has no documentation either. It differs in two ways:

- It wants a CSRF token. POST `/api/v1/csrf/token` returns one in its body
  and sets it as the `atsx-csrf-token` cookie, and the search must send both
  (the cookie and the `x-csrf-token` header); either alone gets HTTP 405.
- The `website-path: en` header picks the English site's listing. Without
  it the endpoint answers with another portal's listing, which has no
  internships (282 Singapore postings against 428, 2026-12-13).

A board token lists city codes, as TikTok's does: "CT_163" is Singapore.
Each posting's `publish_time`, in epoch milliseconds, is its first-published
date. Its city entry has no parent chain, so the location names the city
alone.

TikTok's site lists some of the same jobs: 6 of 428 Singapore postings
under the same IDs, and 21 more tracked ones under other IDs but the same
title and near-identical text (2026-12-13). They stay TikTok's: this board
fetches TikTok's listing for its cities and drops a posting that shares an
ID or a title (`tiktok.client.title_key`) with one there, so no job is in
the sheet twice. If that listing can't be fetched, the board fails rather
than guess. Like TikTok's, the site posts one job under several IDs, and
only the oldest posting of each title is kept (36 repeats among 227 tracked
Singapore postings).
"""

import datetime
import logging

from jobscraper.job_boards.common.http import IncompleteBoardResponse, post_with_retries
from jobscraper.job_boards.common.jobs import build_job, jobs_from
from jobscraper.job_boards.tiktok.client import (
    collapse_reposts,
    fetch_tiktok_postings,
    id_created_date,
    posting_fields,
    search_city_postings,
    title_key,
)
from jobscraper.models import Job, normalize_date, normalize_job_id

logger = logging.getLogger(__name__)

_CSRF_URL = "https://jobs.bytedance.com/api/v1/csrf/token"
_SEARCH_URL = "https://jobs.bytedance.com/api/v1/search/job/posts"
_CSRF_COOKIE = "atsx-csrf-token"
_WEBSITE_PATH = "en"
_JOB_URL = "https://joinbytedance.com/search/{id}"


def fetch_bytedance_jobs(
    token: str,
    firm: str,
    company_type: str,
    *,
    scraped_date: datetime.date | None = None,
) -> list[Job]:
    """Fetch and normalize every open ByteDance posting in the token's cities."""
    headers = {"website-path": _WEBSITE_PATH, **_csrf_headers(token)}
    raw_jobs = search_city_postings("bytedance", token, _SEARCH_URL, headers=headers)
    tiktok = fetch_tiktok_postings(token)
    tiktok_ids = {normalize_job_id(raw["id"]) for raw in tiktok}
    tiktok_titles = {title_key(raw) for raw in tiktok} - {frozenset()}
    kept = [
        raw
        for raw in raw_jobs
        if normalize_job_id(raw["id"]) not in tiktok_ids
        and title_key(raw) not in tiktok_titles
    ]
    if len(kept) < len(raw_jobs):
        logger.info(
            "bytedance[%s]: dropped %d posting(s) TikTok's site also lists",
            token,
            len(raw_jobs) - len(kept),
        )
    kept = collapse_reposts("bytedance", token, kept)
    return jobs_from("bytedance", token, kept, _to_job, firm, company_type, scraped_date)


def _csrf_headers(token: str) -> dict[str, str]:
    """Ask for a CSRF token; return the headers that send it with the search."""
    response = post_with_retries("bytedance", token, _CSRF_URL, json={})
    payload = response.json()
    data = payload.get("data") if isinstance(payload, dict) else None
    csrf = data.get("token") if isinstance(data, dict) else None
    cookie = response.cookies.get(_CSRF_COOKIE)
    if not isinstance(csrf, str) or not csrf or not cookie:
        raise IncompleteBoardResponse(
            f"bytedance[{token}]: the CSRF response had no token or no cookie"
        )
    return {"x-csrf-token": csrf, "Cookie": f"{_CSRF_COOKIE}={cookie}"}


def _to_job(
    raw: dict, firm: str, company_type: str, scraped_date: datetime.date
) -> Job:
    return build_job(
        "bytedance",
        firm,
        company_type,
        scraped_date,
        **posting_fields(raw),
        url=_JOB_URL.format(id=raw["id"]),
        first_published=_published_date(raw, scraped_date),
    )


def _published_date(raw: dict, scraped_date: datetime.date) -> str:
    """The UTC date of `publish_time`, else the date the posting ID encodes."""
    millis = raw.get("publish_time")
    if isinstance(millis, int) and not isinstance(millis, bool) and millis > 0:
        try:
            published = datetime.datetime.fromtimestamp(
                millis / 1000, datetime.timezone.utc
            ).date()
        except (OverflowError, OSError, ValueError):
            pass
        else:
            return normalize_date(published)
    return id_created_date(raw["id"], scraped_date)
