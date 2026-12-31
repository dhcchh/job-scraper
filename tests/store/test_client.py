"""Tests for the client, against a stand-in for the site's worker/job-store.ts."""

import datetime

import pytest
import requests

from jobscraper.store import client
from jobscraper.store.holds import Hold
from jobscraper.store.records import State
from tests.fakes import SITE_KEY, SiteResponse
from tests.store.helpers import TODAY, job, plan, state

HOLDS = {
    "Acme": Hold("Acme", datetime.date(2026, 12, 29), TODAY, 2, frozenset({"1", "2"})),
    "Zeta": Hold("Zeta", TODAY, TODAY, 1, frozenset({"9"})),
}


def test_everything_comes_back_as_it_was_saved(site):
    before = state(job("0"), companies={"Acme": "Fintech"})
    site.fill(before)
    client.save_companies({"Zeta": "Bank"})
    changes = plan(before, [
        *(job(str(i), firm=f"Company {i % 7}") for i in range(1200)),
        job("odd", title='Größe "L" \\ 데이터\n— line two', description="a\r\nb\u2028c", salary="S$1"),
    ])
    changes.holds.update(HOLDS)
    client.save(changes)
    after = client.read_state()
    assert after.jobs == changes.applied_to(before).jobs and len(after.jobs) == 1201
    assert after.holds == HOLDS
    assert after.companies == {"Acme": "Fintech", "Zeta": "Bank"}


def test_a_normal_run_is_one_request(site):
    before = state(*(job(str(i)) for i in range(10)))
    site.fill(before)
    changes = plan(before, [job(str(i)) for i in range(1, 12)])
    client.save(changes)
    assert [request[:2] for request in site.requests] == [("POST", "changes")]
    assert client.read_state() == changes.applied_to(before)


def test_a_big_run_is_split_and_closes_jobs_last(site, monkeypatch):
    before = state(*(job(f"old {i}") for i in range(900)))
    site.fill(before)
    new = [job(f"new {i}", description="가" * 1000) for i in range(700)]
    changes = plan(before, new, forced={"Acme"})
    client.save(changes)
    pieces = [data.decode().split("\n") for _method, _path, data in site.requests]
    assert len(pieces) > 2 and all(len(data) < 1_000_000 for *_rest, data in site.requests)
    assert [bool(close) for _put, close, *_rest in pieces] == [False] * (len(pieces) - 1) + [True]
    assert client.read_state().jobs.keys() == {("Acme", j.job_id) for j in new}


def test_it_retries_when_the_site_is_briefly_down(site):
    site.failures["jobs"] = [SiteResponse(b"", 503), requests.ConnectionError("down")]
    assert client.read_state() == State({}, {}, {})


@pytest.mark.parametrize("failure, tries, shown", [
    (SiteResponse({"error": "Only the job scraper can use this."}, 401), 1, "HTTP 401 Only the job scraper"),
    (SiteResponse(b"<html>", 500), 3, "HTTP 500"),
    (requests.ConnectionError(f"Bearer {SITE_KEY}"), 3, "ConnectionError"),
])
def test_a_lasting_failure_stops_without_showing_the_key(site, caplog, failure, tries, shown):
    site.failures["jobs"] = [failure] * 5
    with pytest.raises(RuntimeError, match=shown) as error:
        client.read_state()
    assert len(site.requests) == tries
    assert SITE_KEY not in str(error.value) + caplog.text
