"""Jobs and stored states shared by the store tests."""

import datetime
from collections import Counter

from jobscraper.models import Job
from jobscraper.store.changes import plan_changes
from jobscraper.store.records import State, StoredJob

TODAY = datetime.date(2026, 12, 31)


def job(job_id="1", firm="Acme", title="Data Engineer", location="Singapore", day=TODAY, **fields):
    values = {
        "department": "Payments", "url": f"https://jobs.example.com/{job_id}", "updated_at": "",
        "seniority": "Unspecified", "company_type": "Fintech", "source": "Greenhouse",
        "tags": ("data-engineering",),
    }
    return Job(board=firm, job_id=job_id, title=title, location=location, scraped_date=day, **{**values, **fields})


def state(*jobs, holds=None, companies=None):
    stored = [StoredJob.from_job(j) for j in jobs]
    return State({j.key: j for j in stored}, holds or {}, companies or {})


def plan(before, postings, firms=("Acme",), today=TODAY, noise=(), **kwargs):
    """Plan a run whose boards listed `postings`, and `noise` that isn't tracked."""
    tracked = {(j.board, j.job_id): j for j in postings}
    counts = Counter(j.board for j in (*postings, *noise))
    return plan_changes(before, tracked, counts, set(firms), today, **kwargs)
