"""Hold back a firm whose jobs vanish all at once, and release a drop that stays.

A broken fetch looks the same as real closures. But it rarely misses the
same postings day after day. So a hold seen on `RELEASE_AFTER_DAYS`
different days, with every job missing at the start still missing, is let
through without a manual `force_prune_firms` run.

Two kinds of hold are never released this way:

- A feed that returned no postings. It may be a pause (Spotify,
  2026-12-11) or a move to another provider.
- A feed that would lose every open job. A provider migration looks like
  this, because every posting gets a new ID.
"""

import dataclasses
import datetime
from collections.abc import Collection, Mapping

# More than half of a firm's open jobs going at once, and at least five, is
# held. So is any firm whose feed is empty.
GUARD_MAX_FRACTION = 0.5
GUARD_MIN_JOBS = 5
RELEASE_AFTER_DAYS = 3


@dataclasses.dataclass(frozen=True, slots=True)
class Hold:
    """One firm's hold, as of the latest run that held it."""

    firm: str
    first_held: datetime.date
    last_held: datetime.date
    days_held: int
    missing_job_ids: frozenset[str]


@dataclasses.dataclass(frozen=True, slots=True)
class Review:
    """What a run does with the firms the guard flagged."""

    holds: dict[str, Hold]  # what the database remembers after this run
    held_back: dict[str, str]  # firm -> reason, still held this run
    released: dict[str, str]  # firm -> reason, let through by itself


def sudden_drops(
    missing: Mapping[str, Collection[str]],
    open_counts: Mapping[str, int],
    fetched_counts: Mapping[str, int],
) -> dict[str, str]:
    """Return firm -> reason for each firm whose closures look like a broken fetch.

    `fetched_counts` includes postings that aren't tracked: a board without
    a single posting of any kind is far likelier broken than empty.
    """
    drops = {}
    for firm, job_ids in sorted(missing.items()):
        before = open_counts[firm]
        if fetched_counts.get(firm, 0) == 0:
            drops[firm] = f"board returned 0 postings; would close all {len(job_ids)} open job(s)"
        elif len(job_ids) >= GUARD_MIN_JOBS and len(job_ids) > GUARD_MAX_FRACTION * before:
            drops[firm] = f"would close {len(job_ids)} of {before} open job(s)"
    return drops


def review_holds(
    previous: Mapping[str, Hold],
    drops: Mapping[str, str],
    missing: Mapping[str, Collection[str]],
    open_counts: Mapping[str, int],
    fetched_counts: Mapping[str, int],
    evaluated: Collection[str],
    today: datetime.date,
) -> Review:
    """Decide which flagged firms stay held, and what to remember.

    `drops` maps each firm the guard flagged, less any forced, to its
    reason. `evaluated` names the firms whose jobs this run could close. The
    hold of any other firm is kept as it was, so a failed fetch or an
    `ONLY_FIRMS` run neither advances nor clears it.
    """
    evaluated = set(evaluated) | drops.keys()
    holds = {firm: hold for firm, hold in previous.items() if firm not in evaluated}
    held_back: dict[str, str] = {}
    released: dict[str, str] = {}
    for firm, reason in sorted(drops.items()):
        gone = frozenset(missing[firm])
        hold = _advance(previous.get(firm), firm, gone, today)
        partial = fetched_counts.get(firm, 0) > 0 and len(gone) < open_counts[firm]
        if partial and hold.days_held >= RELEASE_AFTER_DAYS:
            released[firm] = (
                f"{reason}; the same jobs were missing on {hold.days_held} days "
                f"since {hold.first_held.isoformat()}"
            )
            continue
        holds[firm] = hold
        held_back[firm] = (
            f"{reason}; day {hold.days_held} of {RELEASE_AFTER_DAYS} before "
            "automatic release"
            if partial
            else f"{reason}; held since {hold.first_held.isoformat()}"
        )
    return Review(holds, held_back, released)


def _advance(
    before: Hold | None, firm: str, missing: frozenset[str], today: datetime.date
) -> Hold:
    """Count another day, or start again if a missing job came back."""
    if before is None or not before.missing_job_ids <= missing:
        return Hold(firm, today, today, 1, missing)
    new_day = today > before.last_held
    return Hold(
        firm,
        before.first_held,
        today if new_day else before.last_held,
        before.days_held + int(new_day),
        missing,
    )
