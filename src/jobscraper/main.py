"""Fetch the configured boards, save what changed, and tell the site and Telegram."""

import dataclasses
import datetime
import logging
from collections import Counter
from collections.abc import Collection, Iterable, Mapping

from jobscraper import config
from jobscraper.alerts import send_alerts
from jobscraper.cli import configure_logging, write_step_summary
from jobscraper.coverage import coverage_markdown, unmatched_titles, unresolved_locations
from jobscraper.enrichment.classify_region import is_excluded
from jobscraper.enrichment.classify_roles import classify_job
from jobscraper.job_boards import fetchers
from jobscraper.models import Job
from jobscraper.publish import publish
from jobscraper.store import client
from jobscraper.store.changes import Changes, changed_fields, plan_changes
from jobscraper.store.holds import RELEASE_AFTER_DAYS
from jobscraper.store.records import Key, StoredJob
from jobscraper.telegram import send_digest, send_new_companies

logger = logging.getLogger(__name__)

# Pause before refetching the boards that failed. Millennium's Eightfold
# duplicate-ID failure on 2026-10-17 cleared on a run three minutes later.
BOARD_RETRY_DELAY_SECONDS = 60

_BACKUP_WEEKDAY = 6  # Sunday


@dataclasses.dataclass(slots=True)
class Fetched:
    """What the boards answered."""

    total_boards: int
    jobs: list[Job] = dataclasses.field(default_factory=list)
    answered_boards: int = 0
    answered: set[str] = dataclasses.field(default_factory=set)
    failed: dict[str, str] = dataclasses.field(default_factory=dict)  # firm -> reason
    partial: dict[str, str] = dataclasses.field(default_factory=dict)  # firm -> reason

    @property
    def complete_firms(self) -> set[str]:
        """Any failed or partial token makes that firm's jobs unsafe to close."""
        return self.answered - self.failed.keys() - self.partial.keys()


def run() -> None:
    config.require_site()
    # First, so that a run that can't save anything stops before it fetches.
    state = client.read_state()
    logger.info("database: %d open job(s)", len(state.jobs))
    if not state.jobs and not config.QUIET:
        raise RuntimeError(
            "the database has no open jobs, so every posting would be announced "
            "as new. If that's expected, run again with QUIET=true"
        )
    companies = _announce_companies(state.companies)
    state = dataclasses.replace(state, companies=companies)

    fetched = _fetch_boards()
    tracked, noise, excluded_count = _sort_out(fetched.jobs)
    today = _today()
    changes = plan_changes(
        state,
        tracked,
        Counter(job.board for job in fetched.jobs),
        # A firm that's no longer configured is never fetched, so its jobs
        # only close when it's named here.
        fetched.complete_firms | (config.FORCE_PRUNE_FIRMS - config.company_type_by_firm().keys()),
        today,
        forced=config.FORCE_PRUNE_FIRMS,
    )
    for firm, reason in changes.released.items():
        logger.warning("released automatically: %s: %s", firm, reason)
    for firm, reason in changes.held_back.items():
        logger.warning("held back: %s: %s", firm, reason)
    # If this fails, nothing is announced, because the next run finds the
    # same jobs again.
    written = client.save(changes)
    logger.info(
        "database: %d added, %d updated %s, %d closed; %d row(s) written",
        len(changes.added),
        len(changes.updated),
        changed_fields(changes, state),
        len(changes.closed),
        written,
    )
    state = changes.applied_to(state)

    new_jobs = [tracked[job.key] for job in changes.added]
    write_step_summary(
        _summary_markdown(fetched, changes, len(noise), excluded_count, state.jobs.values())
        + coverage_markdown(unresolved_locations(new_jobs), unmatched_titles(noise))
    )

    problems = []
    # The jobs are saved. If this fails, the site keeps its last lists and
    # says how old they are, and the next run sends them again.
    try:
        publish(state.jobs.values())
        if today.weekday() == _BACKUP_WEEKDAY:
            client.save_backup(state, today)
    except Exception as exc:
        logger.exception("site or backup: not updated")
        problems.append(f"site or backup not updated: {exc}")
    # After the site, so that members who follow the link find the new jobs.
    if config.QUIET:
        logger.info("quiet: %d new job(s) not announced", len(new_jobs))
    else:
        send_digest(new_jobs, tracker_url=config.tracker_url())
        send_alerts(new_jobs, tracker_url=config.tracker_url())
    if fetched.failed:
        problems.append("failed board fetches: " + _with_reasons(fetched.failed))
    if changes.held_back:
        problems.append("held back: " + _with_reasons(changes.held_back))
    if problems:
        raise RuntimeError("scrape completed with " + "; ".join(problems))


def _today() -> datetime.date:
    return datetime.date.today()


def _with_reasons(reasons: Mapping[str, str]) -> str:
    return ", ".join(f"{firm} ({reason})" for firm, reason in sorted(reasons.items()))


def _announce_companies(announced: Mapping[str, str]) -> dict[str, str]:
    """Save and announce the configured firms that weren't covered before.

    Returns every announced firm, including those no longer configured. They
    are saved first: a lost message is better than one on every run.
    """
    configured = config.company_type_by_firm()
    changed = {
        firm: company_type
        for firm, company_type in configured.items()
        if announced.get(firm) != company_type
    }
    if changed:
        client.save_companies(changed)
    new = {firm: kind for firm, kind in changed.items() if firm not in announced}
    # In an empty database every firm is new, which isn't news.
    if announced and new:
        logger.info("companies: newly added: %s", ", ".join(sorted(new)))
        send_new_companies(
            new, tracker_url=config.tracker_url(), total_firms=len(configured)
        )
    return {**announced, **changed}


def _fetch_boards() -> Fetched:
    """Fetch every selected board, and note which firms can't be trusted whole."""
    sources = fetchers.selected_board_sources()
    fetched = Fetched(sum(len(boards) for _source, boards, _fetch in sources))
    for result in fetchers.fetch_boards(
        sources, retry_failed_after=BOARD_RETRY_DELAY_SECONDS
    ):
        firm = result.board["firm"]
        if result.partial:
            logger.warning(
                "%s[%s]: incomplete snapshot (%s); using its %d posting(s) but "
                "closing none of the firm's jobs",
                result.source,
                firm,
                result.error,
                len(result.jobs),
            )
            _note(fetched.partial, firm, result)
            fetched.jobs.extend(result.jobs)
        elif result.error is not None:
            logger.error(
                "%s[%s]: failed to fetch after retries, skipping this "
                "board for the rest of the run",
                result.source,
                firm,
                exc_info=result.error,
            )
            _note(fetched.failed, firm, result)
        else:
            fetched.jobs.extend(result.jobs)
            fetched.answered.add(firm)
            fetched.answered_boards += 1
    logger.info(
        "fetched %d jobs total across %d/%d board(s)%s%s",
        len(fetched.jobs),
        fetched.answered_boards,
        fetched.total_boards,
        _named(" -- failed: ", fetched.failed),
        _named(" -- partial: ", fetched.partial),
    )
    return fetched


def _note(reasons: dict[str, str], firm: str, result: fetchers.BoardFetch) -> None:
    """Add a board's error to its firm's, which may have several boards."""
    reason = f"{result.source}: {fetchers.describe_error(result.error)}"
    reasons[firm] = f"{reasons[firm]}; {reason}" if firm in reasons else reason


def _sort_out(jobs: Iterable[Job]) -> tuple[dict[Key, Job], list[Job], int]:
    """Split postings into those to track, noise, and how many are excluded by country."""
    tracked: dict[Key, Job] = {}
    noise: list[Job] = []
    excluded = 0
    for job in jobs:
        if classify_job(job) is None:
            noise.append(job)
        elif is_excluded(job.location):
            excluded += 1
        else:
            tracked.setdefault((job.board, job.job_id), job)
    logger.info(
        "tracking %d job(s), filtered %d as noise, %d as excluded-country",
        len(tracked),
        len(noise),
        excluded,
    )
    return tracked, noise, excluded


def _named(label: str, firms: Collection[str]) -> str:
    return label + ", ".join(sorted(firms)) if firms else ""


def _summary_markdown(
    fetched: Fetched,
    changes: Changes,
    noise_count: int,
    excluded_count: int,
    open_jobs: Collection[StoredJob],
) -> str:
    """Build the GitHub Actions run summary."""
    blank = Counter(
        field.name
        for job in open_jobs
        for field in dataclasses.fields(StoredJob)
        # Most firms' descriptions are never kept.
        if field.name != "description" and not getattr(job, field.name).strip()
    )
    lines = [
        "## Job scraper run: "
        + ("partial failure" if fetched.failed or changes.held_back else "success"),
        "",
        f"- Boards fetched: {fetched.answered_boards}/{fetched.total_boards}"
        + _named(" -- failed: ", fetched.failed)
        + _named(" -- partial: ", fetched.partial),
        f"- Jobs fetched: {len(fetched.jobs)} ({noise_count} filtered as noise, "
        f"{excluded_count} excluded by country)",
        f"- Added: {len(changes.added)}",
        f"- Updated: {len(changes.updated)}",
        f"- Closed: {len(changes.closed)}" + _named(" -- held back for: ", changes.held_back),
        f"- Open now: {len(open_jobs)}",
        "- Blank in open jobs: "
        + (", ".join(f"{name} {count}" for name, count in blank.most_common()) or "nothing"),
    ]
    sections = (
        (
            "Failed boards",
            "These boards failed again on a delayed retry. Their firms' jobs were "
            "kept, and nothing was closed for them. A one-off failure usually "
            "clears on the next run. If a board fails several runs in a row, check "
            "its token and whether the firm changed provider.",
            fetched.failed,
        ),
        (
            "Held back",
            "Nothing was added, updated or closed for these firms: the drop looks "
            "more like a broken fetch than real closures. A board that keeps "
            "returning 0 postings may have moved to another provider or stopped "
            "listing jobs. If the closures are real, rerun Daily Scrape with "
            "`force_prune_firms` set to the firm name(s).",
            changes.held_back,
        ),
        (
            "Released automatically",
            f"These firms were held back on {RELEASE_AFTER_DAYS} different days with "
            "the same jobs missing each time, so the drop was treated as real: "
            "those jobs were closed and new postings added.",
            changes.released,
        ),
        (
            "Partial snapshots",
            "These boards listed a posting twice, so another posting may be "
            "missing. Their postings were used, but none of their firms' jobs were "
            "closed. This doesn't fail the run. The weekly Board Health Check still "
            "fails on it, so a board that keeps doing this shows up there.",
            fetched.partial,
        ),
    )
    for title, explanation, reasons in sections:
        if reasons:
            lines += ["", f"### {title}", "", explanation, ""]
            lines += [f"- {firm}: {reason}" for firm, reason in sorted(reasons.items())]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    configure_logging()
    run()
