"""Load environment variables and job-board configuration."""

import os

from dotenv import load_dotenv

from jobscraper.board_config import (
    DEFAULT_BOARD_DIR,
    PROVIDER_LABELS,
    PROVIDERS,
    load_all_boards,
)

load_dotenv()


_BOARDS = load_all_boards(DEFAULT_BOARD_DIR)


GREENHOUSE_BOARDS = _BOARDS["greenhouse"]
LEVER_BOARDS = _BOARDS["lever"]
ASHBY_BOARDS = _BOARDS["ashby"]
SMARTRECRUITERS_BOARDS = _BOARDS["smartrecruiters"]
EIGHTFOLD_BOARDS = _BOARDS["eightfold"]
EIGHTFOLD_PCSX_BOARDS = _BOARDS["eightfold_pcsx"]
RECRUITEE_BOARDS = _BOARDS["recruitee"]
AMAZON_BOARDS = _BOARDS["amazon"]
APPLE_BOARDS = _BOARDS["apple"]
TIKTOK_BOARDS = _BOARDS["tiktok"]
BYTEDANCE_BOARDS = _BOARDS["bytedance"]
ORACLE_RECRUITING_BOARDS = _BOARDS["oracle_recruiting"]
SHOPEE_BOARDS = _BOARDS["shopee"]


def board_sources() -> list[tuple[str, str, list[dict]]]:
    """Read the configured provider lists, including runtime overrides."""
    return [
        (name, PROVIDER_LABELS[name], globals()[f"{name.upper()}_BOARDS"])
        for name in PROVIDERS
    ]


def company_type_by_firm() -> dict[str, str]:
    """Map each configured firm to its company type."""
    return {
        board["firm"]: board["company_type"]
        for _name, _label, boards in board_sources()
        for board in boards
    }


def require_site() -> None:
    """Check the site's settings, only for commands that read or change its jobs."""
    missing = [name for name in ("JOBS_URL", "JOBS_KEY") if not globals()[name]]
    if missing:
        raise ValueError("Missing required settings: " + ", ".join(missing))


def _optional_int(name: str) -> int | None:
    """Read an optional integer, treating a blank secret as unset."""
    val = os.environ.get(name)
    return int(val) if val else None


TELEGRAM_BOT_TOKEN: str | None = os.environ.get("TELEGRAM_BOT_TOKEN") or None
TELEGRAM_CHAT_ID: int | None = _optional_int("TELEGRAM_CHAT_ID")
TELEGRAM_THREAD_ID: int | None = _optional_int("TELEGRAM_THREAD_ID")

TELEGRAM_COMPANIES_CHAT_ID: int | None = _optional_int("TELEGRAM_COMPANIES_CHAT_ID")
TELEGRAM_COMPANIES_THREAD_ID: int | None = _optional_int("TELEGRAM_COMPANIES_THREAD_ID")

# A private chat with the operator (their numeric user id) for alerts.py's
# per-role DMs; the user must have pressed Start on the bot first.
TELEGRAM_DM_CHAT_ID: int | None = _optional_int("TELEGRAM_DM_CHAT_ID")


# The practice site, which shows the jobs to members and keeps them in a
# database for this project (store/), and the key that lets it in.
JOBS_URL: str = os.environ.get("JOBS_URL", "").rstrip("/")
JOBS_KEY: str = os.environ.get("JOBS_KEY", "")


def tracker_url() -> str:
    """Where members look through the jobs."""
    return f"{JOBS_URL}/jobs"


def _optional_set(name: str) -> frozenset[str]:
    """Read an optional comma-separated list, ignoring blank entries."""
    items = os.environ.get(name, "").split(",")
    return frozenset(item.strip() for item in items if item.strip())


# Firms whose jobs may all close in this run, after confirming that it's real.
# It lets a held firm through (store.holds.sudden_drops), and closes the jobs
# of one that's no longer configured.
FORCE_PRUNE_FIRMS: frozenset[str] = _optional_set("FORCE_PRUNE_FIRMS")

# Save new jobs without announcing them: after a rule change that lets in jobs
# that have been open for a while, or to fill an empty database.
QUIET: bool = os.environ.get("QUIET", "").strip().lower() in ("1", "true", "yes")

# When non-empty, only fetch jobs for these firms (all others are
# skipped). Used by the daily-scrape workflow on TOML pushes to run only the
# firms with added or modified board entries.
ONLY_FIRMS: frozenset[str] = _optional_set("ONLY_FIRMS")


def is_selected(firm: str) -> bool:
    """Whether `ONLY_FIRMS` lets this run fetch a firm; unset selects all."""
    return not ONLY_FIRMS or firm in ONLY_FIRMS
