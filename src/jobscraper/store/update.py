"""Bring the database up to date with one run's postings."""

import datetime
import logging
from collections.abc import Collection, Iterable

from jobscraper import config
from jobscraper.models import Job
from jobscraper.store import client
from jobscraper.store.changes import Changes, changed_fields, plan_changes

logger = logging.getLogger(__name__)

_BACKUP_WEEKDAY = 6  # Sunday


def update_store(
    fetched: Iterable[Job], fetched_firms: Collection[str], today: datetime.date
) -> Changes | None:
    """Save what changed, or do nothing where the site isn't configured."""
    if not client.is_configured():
        logger.info("database: not configured, skipping")
        return None
    state = client.read_state()
    changes = plan_changes(
        state, fetched, fetched_firms, today, forced=config.FORCE_PRUNE_FIRMS
    )
    written = client.save(changes)
    # The sheet's own sync announces new companies. This only remembers them.
    companies = {
        firm: company_type
        for firm, company_type in config.company_type_by_firm().items()
        if state.companies.get(firm) != company_type
    }
    if companies:
        written += client.save_companies(companies)
    logger.info(
        "database: %d added, %d updated %s, %d closed; %d row(s) written",
        len(changes.added),
        len(changes.updated),
        changed_fields(changes, state),
        len(changes.closed),
        written,
    )
    if today.weekday() == _BACKUP_WEEKDAY:
        client.save_backup(changes.applied_to(state), today)
    return changes


def summary_markdown(changes: Changes | None) -> str:
    if changes is None:
        return ""
    return (
        "\n### Database\n\n"
        f"{len(changes.added)} added, {len(changes.updated)} updated, "
        f"{len(changes.closed)} closed"
        + (f", held back for {', '.join(changes.held_back)}" if changes.held_back else "")
        + ".\n"
    )
