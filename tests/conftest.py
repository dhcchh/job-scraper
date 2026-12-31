"""Isolate tests from local credentials and block unmocked HTTP requests."""

import os

import pytest
import requests

os.environ.update({
    "PYTHON_DOTENV_DISABLED": "1",
    "TELEGRAM_BOT_TOKEN": "",
    "TELEGRAM_CHAT_ID": "",
    "TELEGRAM_THREAD_ID": "",
    "TELEGRAM_COMPANIES_CHAT_ID": "",
    "TELEGRAM_COMPANIES_THREAD_ID": "",
    "TELEGRAM_DM_CHAT_ID": "",
    "JOBS_URL": "",
    "JOBS_KEY": "",
    "ONLY_FIRMS": "",
    "FORCE_PRUNE_FIRMS": "",
    "QUIET": "",
})


@pytest.fixture(autouse=True)
def block_unmocked_http(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("Test attempted an unmocked HTTP request")

    monkeypatch.setattr(requests.sessions.Session, "request", fail)


@pytest.fixture
def site(monkeypatch):
    """The practice site, with an empty database behind it."""
    from jobscraper import config, publish
    from jobscraper.store import client
    from tests.fakes import SITE_KEY, SITE_URL, FakeSite

    fake = FakeSite()
    monkeypatch.setattr(config, "JOBS_URL", SITE_URL)
    monkeypatch.setattr(config, "JOBS_KEY", SITE_KEY)
    monkeypatch.setattr(requests, "request", fake.request)
    monkeypatch.setattr(requests, "put", lambda url, **kwargs: fake.request("PUT", url, **kwargs))
    for module in (client, publish):
        monkeypatch.setattr(module.time, "sleep", lambda seconds: None)
    return fake
