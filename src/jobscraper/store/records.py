"""What the database remembers between runs."""

import dataclasses

from jobscraper.models import Job, normalize_date
from jobscraper.sheets.prune_holds import Hold

Key = tuple[str, str]  # (company, id)


@dataclasses.dataclass(frozen=True, slots=True)
class StoredJob:
    """One open job. The site's `worker/job-store.ts` has the same fields, in this order."""

    company: str
    id: str
    title: str
    location: str
    team: str
    level: str
    type: str
    tags: str  # IDs from classify_tags, the main one first, joined with commas
    salary: str
    url: str
    posted: str
    found: str
    source: str
    description: str

    @classmethod
    def from_job(cls, job: Job) -> "StoredJob":
        return cls(
            company=job.board,
            id=job.job_id,
            title=job.title,
            location=job.location,
            team=job.department,
            level=job.seniority,
            type=job.company_type,
            tags=",".join(job.tags),
            salary=job.salary or "",
            url=job.url,
            posted=normalize_date(job.first_published),
            found=normalize_date(job.scraped_date),
            source=job.source,
            description=job.description,
        )

    @property
    def key(self) -> Key:
        return (self.company, self.id)


FIELDS: tuple[str, ...] = tuple(field.name for field in dataclasses.fields(StoredJob))


@dataclasses.dataclass(frozen=True, slots=True)
class State:
    """Everything a run needs to know about the runs before it."""

    jobs: dict[Key, StoredJob]  # open jobs only
    holds: dict[str, Hold]
    companies: dict[str, str]  # announced company -> its type
