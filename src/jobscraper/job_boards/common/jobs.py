"""Build `Job` objects the same way in every provider client."""

import dataclasses
import datetime
import logging
from collections.abc import Callable, Iterable

from jobscraper.board_config import PROVIDER_LABELS
from jobscraper.enrichment.classify_seniority import classify_seniority
from jobscraper.enrichment.classify_tags import tag_board
from jobscraper.job_boards.common.http import IncompleteBoardResponse, RepeatedIds
from jobscraper.models import (
    FIRMS_NEEDING_DESCRIPTION,
    Job,
    normalize_job_id,
    strip_html,
)

logger = logging.getLogger(__name__)

# A client's converter: (raw posting, firm, company_type, scraped_date).
ToJob = Callable[[dict, str, str, datetime.date], Job]


class PartialSnapshot(IncompleteBoardResponse):
    """A board's postings from a snapshot that may be missing some.

    The daily scrape appends `jobs` but prunes none of the firm's rows.
    Every other command treats the board as failed.
    """

    def __init__(self, message: str, jobs: list[Job]):
        super().__init__(message)
        self.jobs = jobs


def jobs_or_partial(
    provider: str,
    token: str,
    fetch_raw: Callable[[], list[dict]],
    to_job: ToJob,
    firm: str,
    company_type: str,
    scraped_date: datetime.date | None,
) -> list[Job]:
    """Convert a board's postings, raising `PartialSnapshot` on a repeated ID."""
    try:
        raw_jobs = fetch_raw()
    except RepeatedIds as exc:
        jobs = jobs_from(
            provider, token, exc.items, to_job, firm, company_type, scraped_date
        )
        raise PartialSnapshot(str(exc), jobs) from exc
    return jobs_from(provider, token, raw_jobs, to_job, firm, company_type, scraped_date)


def build_job(
    provider: str,
    firm: str,
    company_type: str,
    scraped_date: datetime.date,
    *,
    job_id: object,
    title: str,
    location: str,
    url: str,
    department: str = "",
    updated_at: str = "",
    first_published: str = "",
    employment_type: str = "",
    salary: str | None = None,
    description: Callable[[], str] | None = None,
) -> Job:
    """Build one posting, deriving the fields no provider reads differently.

    The source label, the seniority and the posting identity come from here.
    The description is read for the seniority and the tags, and `jobs_from`
    then drops it for any firm not in `FIRMS_NEEDING_DESCRIPTION`.
    """
    text = description() if description is not None else ""
    return Job(
        board=firm,
        job_id=normalize_job_id(job_id),
        title=title,
        department=department,
        location=location,
        url=url,
        updated_at=updated_at,
        first_published=first_published,
        scraped_date=scraped_date,
        seniority=classify_seniority(title, department, employment_type, text),
        company_type=company_type,
        source=PROVIDER_LABELS[provider],
        description=text,
        salary=salary,
    )


def jobs_from(
    provider: str,
    token: str,
    raw_jobs: Iterable[dict],
    to_job: ToJob,
    firm: str,
    company_type: str,
    scraped_date: datetime.date | None,
) -> list[Job]:
    """Convert and tag one board's raw postings, dated today unless told otherwise.

    Tagging needs the whole board with its descriptions, so it happens here,
    before they are dropped.
    """
    if scraped_date is None:
        scraped_date = datetime.date.today()
    jobs = [to_job(raw, firm, company_type, scraped_date) for raw in raw_jobs]
    logger.info("%s[%s]: fetched %d jobs", provider, token, len(jobs))
    return [
        dataclasses.replace(
            job,
            tags=tags,
            description=job.description if firm in FIRMS_NEEDING_DESCRIPTION else "",
        )
        for job, tags in zip(jobs, tag_board(jobs))
    ]


def html_sections(raw: dict, fields: Iterable[str]) -> str:
    """Join the named HTML fields as plain-text paragraphs, skipping empty ones."""
    parts = (strip_html(raw.get(field) or "") for field in fields)
    return "\n\n".join(part for part in parts if part)
