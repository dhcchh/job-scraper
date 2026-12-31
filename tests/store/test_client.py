"""Tests for the client, against a stand-in for the site's worker/job-store.ts."""

import datetime
import gzip
import json
from urllib.parse import urlsplit

import pytest
import requests

from jobscraper import config
from jobscraper.sheets.prune_holds import Hold
from jobscraper.store import client, update
from jobscraper.store.changes import plan_changes
from jobscraper.store.records import FIELDS, State
from tests.store.helpers import TODAY, job, state

KEY = "k" * 40


class _Response:
    def __init__(self, body, status=200):
        self.status_code, self._body = status, body

    def json(self):
        if isinstance(self._body, bytes):
            raise ValueError("not JSON")
        return json.loads(json.dumps(self._body))


class _Site:
    """Keeps rows the way the site does. `failures` are answers to give first."""

    def __init__(self):
        self.jobs, self.closed, self.holds, self.companies, self.backups = {}, set(), [], {}, {}
        self.requests, self.failures = [], []

    def request(self, method, url, *, headers, timeout, params=None, data=None):
        assert headers["Authorization"] == f"Bearer {KEY}"
        assert headers["Content-Type"] == "application/json"  # or the site takes it for a form
        assert timeout
        path = urlsplit(url).path.removeprefix("/api/job-store/")
        self.requests.append((method, path, data))
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            return failure
        if path == "jobs":
            after = ((params or {}).get("company", ""), (params or {}).get("id", ""))
            rows = [row for key, row in sorted(self.jobs.items()) if key > after and key not in self.closed]
            return _Response(rows[:500])
        if path == "rest":
            return _Response({"holds": self.holds, "companies": list(self.companies.items())})
        if path.startswith("backups/"):
            self.backups[path.removeprefix("backups/")] = json.loads(gzip.decompress(data))
            return _Response({"ok": True})
        assert len(data) <= 1_000_000
        put, close, holds, companies = data.decode().split("\n")
        for row in json.loads(put or "[]"):
            assert len(row) == len(FIELDS)
            self.jobs[(row[0], row[1])] = row
        self.closed |= {tuple(key) for key in json.loads(close or "[]")}
        if holds:
            self.holds = json.loads(holds)
        self.companies |= dict(json.loads(companies or "[]"))
        return _Response({"written": len(json.loads(put or "[]"))})


@pytest.fixture
def site(monkeypatch):
    site = _Site()
    monkeypatch.setattr(config, "JOBS_URL", "https://site.example.com")
    monkeypatch.setattr(config, "JOBS_KEY", KEY)
    monkeypatch.setattr(client.requests, "request", site.request)
    monkeypatch.setattr(client.time, "sleep", lambda seconds: None)
    return site


HOLDS = {
    "Acme": Hold("Acme", datetime.date(2026, 12, 29), TODAY, 2, frozenset({"1", "2"})),
    "Zeta": Hold("Zeta", TODAY, TODAY, 1, None),
}


def test_a_state_comes_back_as_it_was_saved(site):
    before = state(
        *(job(str(i), firm=f"Company {i % 7}") for i in range(1200)),
        job("odd", title='Größe "L" \\ 데이터\n— line two', description="a\r\nb\u2028c", salary="S$1"),
        holds=HOLDS, companies={"Acme": "Fintech", "Zeta": "Bank"},
    )
    client.save_state(before)
    assert client.read_state() == before


def test_a_normal_run_is_one_request(site):
    before = state(*(job(str(i)) for i in range(10)))
    client.save_state(before)
    site.requests.clear()
    changes = plan_changes(before, [job(str(i)) for i in range(1, 12)], {"Acme"}, TODAY)
    client.save(changes)
    assert [request[:2] for request in site.requests] == [("POST", "changes")]
    assert client.read_state() == changes.applied_to(before)


def test_a_big_run_is_split_and_closes_jobs_last(site, monkeypatch):
    before = state(*(job(f"old {i}") for i in range(900)))
    client.save_state(before)
    site.requests.clear()
    new = [job(f"new {i}", description="가" * 1000) for i in range(700)]
    changes = plan_changes(before, new, {"Acme"}, TODAY, forced={"Acme"})
    client.save(changes)
    pieces = [data.decode().split("\n") for _method, _path, data in site.requests]
    assert len(pieces) > 2 and all(len(data) < 1_000_000 for *_rest, data in site.requests)
    assert [bool(close) for _put, close, *_rest in pieces] == [False] * (len(pieces) - 1) + [True]
    assert client.read_state().jobs.keys() == {("Acme", j.job_id) for j in new}


def test_it_retries_when_the_site_is_briefly_down(site):
    site.failures = [_Response(b"", 503), requests.ConnectionError("down")]
    assert client.read_state() == State({}, {}, {})


@pytest.mark.parametrize("failure, tries, shown", [
    (_Response({"error": "Only the job scraper can use this."}, 401), 1, "HTTP 401 Only the job scraper"),
    (_Response(b"<html>", 500), 3, "HTTP 500"),
    (requests.ConnectionError(f"Bearer {KEY}"), 3, "ConnectionError"),
])
def test_a_lasting_failure_stops_without_showing_the_key(site, caplog, failure, tries, shown):
    site.failures = [failure] * 5
    with pytest.raises(RuntimeError, match=shown) as error:
        client.read_state()
    assert len(site.requests) == tries
    assert KEY not in str(error.value) + caplog.text


def test_update_store_saves_a_run_and_backs_up_on_sundays(site, monkeypatch):
    monkeypatch.setattr(config, "company_type_by_firm", lambda: {"Acme": "Fintech"})
    monkeypatch.setattr(config, "FORCE_PRUNE_FIRMS", frozenset())
    client.save_state(state(job("1"), job("2")))
    sunday = datetime.date(2027, 1, 3)
    done = update.update_store([job("1"), job("3", day=sunday)], {"Acme"}, sunday)
    assert "1 added, 0 updated, 1 closed." in update.summary_markdown(done.changes)
    assert client.read_state().jobs == done.state.jobs
    assert client.read_state().companies == {"Acme": "Fintech"}
    [(day, backup)] = site.backups.items()
    assert day == "2027-01-03"
    assert backup["found"] == [["Acme", "1", "2026-12-31"], ["Acme", "3", "2027-01-03"]]

    site.requests.clear()
    update.update_store([job("1"), job("3")], {"Acme"}, sunday + datetime.timedelta(days=1))
    assert [path for _method, path, _data in site.requests] == ["jobs", "rest", "changes"]


def test_without_the_site_nothing_happens(monkeypatch):
    monkeypatch.setattr(config, "JOBS_KEY", "")
    assert update.update_store([job()], {"Acme"}, TODAY) is None
