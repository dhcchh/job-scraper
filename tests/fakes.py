"""Fakes shared by the tests."""

import gzip
import json
from urllib.parse import urlsplit

import requests

SITE_URL = "https://site.example.com"
SITE_KEY = "k" * 40


class FakeResponse:
    """A successful JSON response from a job-board endpoint."""

    def __init__(self, payload=None):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class ErrorResponse:
    """A fake response that raises an HTTPError carrying the given status."""

    def __init__(self, status_code, headers=None):
        self._status_code = status_code
        self.headers = headers or {}

    @property
    def status_code(self):
        return self._status_code

    def raise_for_status(self):
        error = requests.HTTPError(f"{self._status_code} error")
        error.response = self
        raise error


class SiteResponse:
    def __init__(self, body, status=200):
        self.status_code, self._body = status, body

    def json(self):
        if isinstance(self._body, bytes):
            raise ValueError("not JSON")
        return json.loads(json.dumps(self._body))


class FakeSite:
    """Stands in for the site: keeps jobs as its worker/job-store.ts does, and the lists it's sent.

    `failures` maps a path to the answers it gives first.
    """

    def __init__(self):
        self.jobs, self.closed, self.holds, self.companies = {}, set(), [], {}
        self.backups, self.lists = {}, {}
        self.requests, self.failures = [], {}

    @property
    def open_jobs(self):
        return {key: row for key, row in self.jobs.items() if key not in self.closed}

    def fill(self, state):
        """Start with a state, as if earlier runs had saved it."""
        from jobscraper.store.client import _hold_row, _row

        self.jobs = {key: _row(job) for key, job in state.jobs.items()}
        self.holds = [_hold_row(hold) for hold in state.holds.values()]
        self.companies = dict(state.companies)

    def request(self, method, url, *, headers, timeout, params=None, data=None):
        assert headers["Authorization"] == f"Bearer {SITE_KEY}"
        assert timeout
        assert len(data or b"") <= 1_000_000
        path = urlsplit(url).path.removeprefix("/api/").removeprefix("job-store/")
        self.requests.append((method, path, data))
        if self.failures.get(path):
            failure = self.failures[path].pop(0)
            if isinstance(failure, Exception):
                raise failure
            return failure
        if path in ("jobs/pac", "jobs/row"):
            body = json.loads(gzip.decompress(data))
            self.lists[path] = [dict(zip(body["columns"], row)) for row in body["rows"]]
            return SiteResponse({"ok": True})
        assert headers["Content-Type"] == "application/json"  # or the site takes it for a form
        if path == "jobs":
            after = ((params or {}).get("company", ""), (params or {}).get("id", ""))
            return SiteResponse([row for key, row in sorted(self.open_jobs.items()) if key > after][:500])
        if path == "rest":
            return SiteResponse({"holds": self.holds, "companies": list(self.companies.items())})
        if path.startswith("backups/"):
            self.backups[path.removeprefix("backups/")] = json.loads(gzip.decompress(data))
            return SiteResponse({"ok": True})
        put, close, holds, companies = data.decode().split("\n")
        for row in json.loads(put or "[]"):
            self.jobs[(row[0], row[1])] = row
            self.closed.discard((row[0], row[1]))
        self.closed |= {tuple(key) for key in json.loads(close or "[]")}
        if holds:
            self.holds = json.loads(holds)
        self.companies |= dict(json.loads(companies or "[]"))
        return SiteResponse({"written": len(json.loads(put or "[]"))})
