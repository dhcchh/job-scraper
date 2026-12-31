"""Decide what one run changes in the database. Pure: nothing here reads or writes."""

import dataclasses
import datetime
from collections import Counter
from collections.abc import Collection, Iterable, Mapping

from jobscraper.models import Job
from jobscraper.routing import route_job
from jobscraper.sheets.prune_holds import Hold, review_holds
from jobscraper.sheets.writer import PrunePlan, held_back_prunes
from jobscraper.store.records import Key, State, StoredJob

# The free plan's 100,000 writes a day are shared with the members' data, so
# a rule gone wrong must not use them up. Changing every job once fits.
MAX_CHANGED_JOBS = 15_000


@dataclasses.dataclass(frozen=True, slots=True)
class Changes:
    """What to write, and why some firms were left alone."""

    added: list[StoredJob]
    updated: list[StoredJob]
    closed: list[Key]
    holds: dict[str, Hold]
    held_back: dict[str, str]  # firm -> reason
    released: dict[str, str]  # firm -> reason

    def applied_to(self, state: State) -> State:
        """Return what the database holds once these changes are saved."""
        closed = set(self.closed)
        jobs = {key: job for key, job in state.jobs.items() if key not in closed}
        jobs.update((job.key, job) for job in (*self.updated, *self.added))
        return State(jobs, self.holds, state.companies)


def plan_changes(
    state: State,
    fetched: Iterable[Job],
    fetched_firms: Collection[str],
    today: datetime.date,
    forced: Collection[str] = (),
) -> Changes:
    """Compare a run's postings with the stored jobs.

    `fetched_firms` are those whose every board answered in full. Only their
    jobs can close, because a posting missing from a failed or partial board
    proves nothing. A firm that lost most of its jobs at once is held: none
    of its jobs are added, updated or closed.
    """
    if not state.jobs:
        raise RuntimeError("the database has no jobs; copy the sheet into it first")

    fetched = list(fetched)
    current: dict[Key, StoredJob] = {}
    for job in fetched:
        if route_job(job).tab is not None:
            current.setdefault((job.board, job.job_id), StoredJob.from_job(job))

    missing = [
        key for key in state.jobs if key[0] in fetched_firms and key not in current
    ]
    plan = _prune_plan(state, missing)
    counts = Counter(job.board for job in fetched)
    tripped = {
        firm: reason
        for firm, reason in held_back_prunes([plan], counts).items()
        if firm not in forced
    }
    review = review_holds(state.holds, tripped, [plan], counts, fetched_firms, today)

    added, updated = [], []
    for key, job in current.items():
        if key[0] in review.held_back:
            continue
        stored = state.jobs.get(key)
        if stored is None:
            added.append(job)
            continue
        job = dataclasses.replace(job, found=stored.found)
        if job != stored:
            updated.append(job)
    closed = [key for key in missing if key[0] not in review.held_back]

    total = len(added) + len(updated) + len(closed)
    if total > MAX_CHANGED_JOBS:
        raise RuntimeError(
            f"{total} jobs would change, over the limit of {MAX_CHANGED_JOBS}; "
            "nothing was saved"
        )
    return Changes(
        added, updated, closed, review.holds, review.held_back, review.released
    )


def _prune_plan(state: State, missing: Iterable[Key]) -> PrunePlan:
    """Describe the missing jobs the way the sheet's guard and holds expect."""
    job_ids: dict[str, set[str]] = {}
    for firm, job_id in missing:
        job_ids.setdefault(firm, set()).add(job_id)
    return PrunePlan(
        worksheet=None,
        closed_rows={firm: list(range(len(ids))) for firm, ids in job_ids.items()},
        tracked_counts=Counter(firm for firm, _job_id in state.jobs),
        keys=frozenset(state.jobs),
        closed_job_ids={firm: frozenset(ids) for firm, ids in job_ids.items()},
    )


def changed_fields(changes: Changes, state: State) -> Mapping[str, int]:
    """Count which fields the updated jobs changed, to spot one that never settles."""
    counts: Counter[str] = Counter()
    for job in changes.updated:
        before = state.jobs[job.key]
        counts.update(
            field.name
            for field in dataclasses.fields(StoredJob)
            if getattr(job, field.name) != getattr(before, field.name)
        )
    return dict(counts.most_common())
