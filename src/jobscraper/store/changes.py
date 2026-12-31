"""Decide what one run changes in the database. Pure: nothing here reads or writes."""

import dataclasses
import datetime
from collections import Counter
from collections.abc import Collection, Mapping

from jobscraper.models import Job
from jobscraper.store.holds import Hold, review_holds, sudden_drops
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
    tracked: Mapping[Key, Job],
    fetched_counts: Mapping[str, int],
    closable: Collection[str],
    today: datetime.date,
    forced: Collection[str] = (),
) -> Changes:
    """Compare a run's postings with the stored jobs.

    `tracked` are the postings that belong here, and `fetched_counts` how
    many each firm listed in all. `closable` are the firms whose every board
    answered in full. Only their jobs can close, because a posting missing
    from a failed or partial board proves nothing. A firm that lost most of
    its jobs at once is held, unless it's `forced`: none of its jobs are
    added, updated or closed.
    """
    missing: dict[str, set[str]] = {}
    for firm, job_id in state.jobs.keys() - tracked.keys():
        if firm in closable:
            missing.setdefault(firm, set()).add(job_id)
    open_counts = Counter(firm for firm, _job_id in state.jobs)
    drops = {
        firm: reason
        for firm, reason in sudden_drops(missing, open_counts, fetched_counts).items()
        if firm not in forced
    }
    review = review_holds(
        state.holds, drops, missing, open_counts, fetched_counts, closable, today
    )

    added, updated = [], []
    for key, job in tracked.items():
        if key[0] in review.held_back:
            continue
        new, stored = StoredJob.from_job(job), state.jobs.get(key)
        if stored is None:
            added.append(new)
            continue
        new = dataclasses.replace(new, found=stored.found)
        if new != stored:
            updated.append(new)
    closed = [
        (firm, job_id)
        for firm, job_ids in sorted(missing.items())
        if firm not in review.held_back
        for job_id in sorted(job_ids)
    ]

    total = len(added) + len(updated) + len(closed)
    if total > MAX_CHANGED_JOBS:
        raise RuntimeError(
            f"{total} jobs would change, over the limit of {MAX_CHANGED_JOBS}; "
            "nothing was saved"
        )
    return Changes(
        added, updated, closed, review.holds, review.held_back, review.released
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
