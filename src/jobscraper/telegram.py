"""Format and send optional Telegram notifications."""

import argparse
import html
import logging
import sys
import time
from collections.abc import Iterable

import requests

from jobscraper import config
from jobscraper.cli import configure_logging
from jobscraper.enrichment.classify_region import office_countries
from jobscraper.enrichment.classify_tags import AREAS, main_area
from jobscraper.models import Job

logger = logging.getLogger(__name__)

_SEND_MESSAGE_URL = "https://api.telegram.org/bot{token}/sendMessage"

# Digest sections, in message order: a data group's own first.
_DIGEST_AREAS = ("data", "ai", "software", "infrastructure", "trading")

# Role messages (the group digest and the DM alerts) only cover these.
SG_HK_COUNTRIES = frozenset({"Singapore", "Hong Kong"})

_MAX_MESSAGE_LEN = 3800

_MAX_SEND_ATTEMPTS = 3
_BACKOFF_SECONDS = 2.0
# Cap on Telegram's own retry_after, so a long throttle cannot stall a run.
_MAX_RETRY_AFTER_SECONDS = 60.0


def has_sg_hk_office(job: Job) -> bool:
    """Whether any of a posting's offices is in Singapore or Hong Kong."""
    return any(country in SG_HK_COUNTRIES for country in office_countries(job.location))


def build_digest_text(new_jobs: Iterable[Job], tracker_url: str) -> str | None:
    """List new SG/HK postings by area, or return None when there are none.

    A job with tags in several areas is listed once, under the first one.
    """
    entries: dict[str, list[str]] = {area: [] for area in _DIGEST_AREAS}
    for job in new_jobs:
        if has_sg_hk_office(job):
            entries[main_area(job.tags)].append(_format_entry(job))
    area_blocks = [
        f"<b>{_escape(AREAS[area])}</b>\n" + "\n".join(lines)
        for area, lines in entries.items()
        if lines
    ]
    if not area_blocks:
        return None

    total = sum(len(lines) for lines in entries.values())
    header = f"\U0001f4e6 {total} new SG/HK role(s)"
    footer = (
        "Older roles are in the "
        f'<a href="{_escape(tracker_url, quote=True)}">job tracker</a>, '
        "open to every member of the group."
    )
    return "\n\n".join([header, *area_blocks, footer])


def _format_entry(job: Job) -> str:
    """Format one posting as "Firm · title (location)", the title linked.

    One line each, so `_chunk` can split a long section between lines.
    """
    title = _escape(job.title)
    if job.url:
        title = f'<a href="{_escape(job.url, quote=True)}">{title}</a>'
    where = f" ({_escape(job.location)})" if job.location else ""
    return f"{_escape(job.board)} · {title}{where}"


def _escape(text: str, *, quote: bool = False) -> str:
    """Escape text for Telegram HTML."""
    return html.escape(text, quote=quote)


def _chunk(text: str, limit: int | None = None) -> list[str]:
    """Split text at section or line boundaries without exceeding `limit`."""
    if limit is None:
        limit = _MAX_MESSAGE_LEN
    if len(text) <= limit:
        return [text]

    chunks: list[str] = []
    current = ""
    for section in text.split("\n\n"):
        candidate = f"{current}\n\n{section}" if current else section
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(section) <= limit:
            current = section
            continue
        lines = section.split("\n")
        header_line = lines[0]
        for index, line in enumerate(lines):
            candidate = f"{current}\n{line}" if current else line
            if len(candidate) <= limit:
                current = candidate
                continue
            if current:
                chunks.append(current)
            if index == 0:
                current = line
                continue
            carried = f"{header_line}\n{line}"
            current = carried if len(carried) <= limit else line
    if current:
        chunks.append(current)
    return chunks


def send_digest(new_jobs: Iterable[Job], tracker_url: str) -> None:
    """Build and best-effort send the configured job digest."""
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        logger.debug("telegram digest: not configured, skipping")
        return

    text = build_digest_text(new_jobs, tracker_url)
    if text is None:
        logger.info("telegram digest: nothing new to report, skipping")
        return

    send_chunks(
        text, config.TELEGRAM_CHAT_ID, config.TELEGRAM_THREAD_ID, label="telegram digest"
    )


_TRACKER_EXPLAINER = (
    "<b>What's the job tracker?</b>\n"
    "Open roles at {total_firms} top-paying quant firms, big tech and leading "
    "startups, in one searchable list, refreshed daily."
)
_TRACKER_PITCH = (
    "\U0001f3c6 It's <b>open to every member</b> of the group: sign in with "
    "Telegram."
)


def build_new_companies_text(
    new_firms: dict[str, str], tracker_url: str, total_firms: int
) -> str | None:
    """Build the new-company announcement, or return None when empty."""
    if not new_firms:
        return None

    firms_by_type: dict[str, list[str]] = {}
    for firm, company_type in new_firms.items():
        firms_by_type.setdefault(company_type, []).append(firm)
    type_blocks = [
        f"<b>{_escape(company_type)}</b>\n"
        + "\n".join(_escape(firm) for firm in sorted(firms_by_type[company_type]))
        for company_type in sorted(firms_by_type)
    ]

    count = len(new_firms)
    noun = "company" if count == 1 else "companies"
    header = f"\U0001f195 {count} new {noun} added to the job tracker"
    link = f'<a href="{_escape(tracker_url, quote=True)}">See their open roles</a>'
    explainer = _TRACKER_EXPLAINER.format(total_firms=total_firms)
    return "\n\n".join([header, *type_blocks, explainer, _TRACKER_PITCH, link])


def send_new_companies(
    new_firms: dict[str, str], tracker_url: str, total_firms: int
) -> None:
    """Best-effort announce newly added firms."""
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_COMPANIES_CHAT_ID:
        logger.debug("telegram new companies: not configured, skipping")
        return

    text = build_new_companies_text(new_firms, tracker_url, total_firms)
    if text is None:
        logger.info("telegram new companies: no new firms, skipping")
        return

    send_chunks(
        text,
        config.TELEGRAM_COMPANIES_CHAT_ID,
        config.TELEGRAM_COMPANIES_THREAD_ID,
        label="telegram new companies",
    )


def send_chunks(
    text: str, chat_id: int, thread_id: int | None, *, label: str
) -> bool:
    """Send chunks in order, stopping and logging on failure."""
    chunks = _chunk(text)
    for index, chunk in enumerate(chunks, start=1):
        try:
            _send_message(chunk, chat_id, thread_id)
        except Exception:
            logger.exception(
                "%s: failed to send message %d/%d, skipping the rest",
                label,
                index,
                len(chunks),
            )
            return False
    logger.info("%s: sent in %d message(s)", label, len(chunks))
    return True


class TelegramError(RuntimeError):
    """A failed Telegram request, described without the bot token."""


def _send_message(text: str, chat_id: int, thread_id: int | None) -> None:
    """Send one message, retrying dropped connections, 429s and 5xx errors.

    A connection can drop after Telegram accepted the message, so a retry can
    send it twice. That is better than losing it: nothing sends it later.
    """
    url = _SEND_MESSAGE_URL.format(token=config.TELEGRAM_BOT_TOKEN)
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if thread_id is not None:
        payload["message_thread_id"] = thread_id
    for attempt in range(1, _MAX_SEND_ATTEMPTS + 1):
        try:
            response = requests.post(url, json=payload, timeout=15)
            response.raise_for_status()
            return
        except requests.RequestException as exc:
            # requests puts the URL, and so the token, in its messages; drop the
            # original from the traceback too.
            failure = _describe_failure(exc)
            delay = _retry_delay(exc, attempt)
            if delay is None:
                raise TelegramError(failure) from None
        logger.warning(
            "telegram: attempt %d/%d failed (%s), retrying in %.0fs",
            attempt,
            _MAX_SEND_ATTEMPTS,
            failure,
            delay,
        )
        time.sleep(delay)


def _retry_delay(exc: requests.RequestException, attempt: int) -> float | None:
    """Seconds to wait before the next attempt, or None to give up."""
    if attempt >= _MAX_SEND_ATTEMPTS:
        return None
    backoff = _BACKOFF_SECONDS * 2 ** (attempt - 1)
    response = exc.response
    if response is None:
        transient = isinstance(exc, (requests.ConnectionError, requests.Timeout))
        return backoff if transient else None
    if response.status_code == 429:
        try:
            wait = float(response.json()["parameters"]["retry_after"])
        except (ValueError, KeyError, TypeError):
            return backoff
        return max(wait, backoff) if wait <= _MAX_RETRY_AFTER_SECONDS else None
    return backoff if response.status_code >= 500 else None


def _describe_failure(exc: requests.RequestException) -> str:
    """Telegram's own error description when it sent one, token redacted."""
    response = exc.response
    if response is None:
        text = f"{type(exc).__name__}: {exc}"
    else:
        try:
            body = response.json()
        except ValueError:
            body = None
        description = body.get("description") if isinstance(body, dict) else None
        text = f"HTTP {response.status_code}: {description or response.reason}"
    token = config.TELEGRAM_BOT_TOKEN
    return text.replace(token, "<token>") if token else text


def check_connection() -> bool:
    """Send a test message and report whether Telegram accepted it."""
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        print(
            "Not configured: set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env"
        )
        return False

    destinations = [("digest", config.TELEGRAM_CHAT_ID, config.TELEGRAM_THREAD_ID)]
    if config.TELEGRAM_COMPANIES_CHAT_ID:
        destinations.append(
            (
                "new companies",
                config.TELEGRAM_COMPANIES_CHAT_ID,
                config.TELEGRAM_COMPANIES_THREAD_ID,
            )
        )
    if config.TELEGRAM_DM_CHAT_ID:
        destinations.append(("role alerts DM", config.TELEGRAM_DM_CHAT_ID, None))

    ok = True
    for name, chat_id, thread_id in destinations:
        where = f"chat {chat_id}"
        if thread_id is not None:
            where += f", thread {thread_id}"
        try:
            _send_message(
                f"✅ latest-job-scraper: test message from `--check` ({name}) -- "
                "if you can see this, the bot can reach this chat.",
                chat_id,
                thread_id,
            )
        except Exception as exc:
            print(f"Failed to send ({name}, {where}): {exc}")
            ok = False
            continue
        print(f"Sent OK ({name}) to {where}.")
    return ok


if __name__ == "__main__":
    configure_logging()
    parser = argparse.ArgumentParser(
        description="Optional Telegram digest for latest-job-scraper. "
        "This module has no standalone run mode of its own -- main.py calls "
        "send_digest() directly -- only --check is available here."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help=(
            "Send a one-off test message to verify TELEGRAM_BOT_TOKEN/"
            "TELEGRAM_CHAT_ID actually work, without waiting for real new "
            "postings."
        ),
    )
    args = parser.parse_args()
    if not args.check:
        parser.print_help()
        sys.exit(1)
    sys.exit(0 if check_connection() else 1)
