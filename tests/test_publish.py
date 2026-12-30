"""Tests for publish.py: what the practice site is sent, and when it isn't."""

import datetime
import gzip
import json
from types import SimpleNamespace

import pytest
import requests

from jobscraper import config, publish
from jobscraper.enrichment.classify_roles import CATEGORIES
from jobscraper.models import FIELDS, hyperlink_formula
from jobscraper.routing import JOB_TABS

_NOW = datetime.datetime(2026, 12, 30, 4, 0, tzinfo=datetime.timezone.utc)


def _row(job_id="1", **kwargs):
    values = dict.fromkeys(FIELDS, "")
    values |= {
        "board": "Acme", "job_id": job_id, "title": "Backend Engineer", "location": "Singapore",
        "seniority": "Unspecified", "company_type": "Fintech", "department": "Payments",
        "url": hyperlink_formula(f"https://example.com/{job_id}"), "scraped_date": "2026-12-19",
    }
    return [(values | kwargs)[field] for field in FIELDS]


class _Worksheet:
    def __init__(self, rows, header=FIELDS):
        self.values = [list(header), *rows] if header else []

    def get_all_values(self):
        url = FIELDS.index("url")
        # The sheet shows a link's label, not its address.
        rows = [[*row[:url], "Apply" if row[url] else "", *row[url + 1:]] for row in self.values[1:]]
        return [*self.values[:1], *rows]

    def get(self, _range, **_kwargs):
        return [[row[FIELDS.index("url")]] for row in self.values[1:]]


def _sheet(**tabs):
    """A sheet with one job on every tab, apart from the tabs given."""
    filled = {tab: _Worksheet([_row(f"job-{i}")]) for i, tab in enumerate(JOB_TABS)}
    filled |= tabs
    return SimpleNamespace(worksheet=filled.__getitem__)


def _read(*rows, tab="SWE/DE - PAC"):
    region = tab.rsplit(" - ")[1]
    found = publish.read_jobs(_sheet(**{tab: _Worksheet(rows)}))[region]
    return [job for job in found if not job["id"].startswith("job-")]


def test_every_category_has_a_role_on_the_site():
    assert set(publish.ROLES) == {category for category, _keywords in CATEGORIES}


def test_reads_every_tab_and_the_address_behind_each_link():
    jobs = publish.read_jobs(_sheet())
    assert {region: len(found) for region, found in jobs.items()} == {"PAC": 5, "RoW": 5}
    assert {job["role"] for job in jobs["PAC"]} == set(publish.ROLES.values())
    [job] = _read(_row("7", first_published="2026-12-01", salary="S$1"))
    assert job == {
        "id": "7", "company": "Acme", "title": "Backend Engineer", "location": "Singapore",
        "places": ["Singapore"], "level": "Unspecified", "type": "Fintech", "team": "Payments",
        "salary": "S$1", "url": "https://example.com/7", "posted": "2026-12-01",
        "found": "2026-12-19", "role": "software", "description": "",
    }
    assert set(job) == set(publish.COLUMNS)


def test_a_job_has_the_role_of_its_tab_whatever_its_title():
    [job] = _read(_row(title="Senior Data Engineer"))
    assert job["role"] == "software"
    [job] = _read(_row(title="Senior Data Engineer"), tab="DS/ML/Algos - RoW")
    assert job["role"] == "ai"


def test_sends_the_description_of_a_firm_that_has_one():
    [job] = _read(_row(board="QRT", description="What you'll do\n- Build R&D tools\n"))
    assert job["description"] == "What you'll do\n- Build R&D tools"


def test_cleans_text_and_drops_links_that_are_not_to_a_web_page():
    [job] = _read(_row(
        title="  R&amp;D \n Engineer", department="Data  &amp; AI", url=hyperlink_formula("javascript:alert(1)")
    ))
    assert (job["title"], job["team"], job["url"]) == ("R&D Engineer", "Data & AI", "")


def test_skips_blank_rows_and_a_job_that_is_on_two_tabs():
    jobs = publish.read_jobs(_sheet(**{
        "SWE/DE - PAC": _Worksheet([_row("same"), [""] * len(FIELDS)]),
        "SRE/DevOps - RoW": _Worksheet([_row("same"), _row("other")]),
    }))
    ids = [job["id"] for found in jobs.values() for job in found]
    assert ids.count("same") == 1 and "" not in ids and "other" in ids


@pytest.mark.parametrize("location, expected", [
    ("Singapore", ["Singapore"]),
    ("New York, NY, United States | Singapore | Tokyo, Japan | London, United Kingdom",
     ["Rest of the world", "Singapore", "Japan"]),
    ("APAC", ["Asia-Pacific"]),
    ("Bengaluru, India | Hong Kong", ["Hong Kong"]),
    ("Remote", ["Rest of the world"]),
    ("", ["Rest of the world"]),
])
def test_places(location, expected):
    assert publish.places(location) == expected


@pytest.mark.parametrize("tab, message", [
    (_Worksheet([], header=()), "is empty or is missing a column"),
    (_Worksheet([], header=FIELDS[:-1]), "is empty or is missing a column"),
    (_Worksheet([_row("1"), _row("1")]), "duplicate key"),
])
def test_a_damaged_tab_stops_everything(tab, message):
    with pytest.raises((RuntimeError, ValueError), match=message):
        publish.read_jobs(_sheet(**{"DA/BI - RoW": tab}))


def test_refuses_to_send_a_region_without_jobs():
    empty = {tab: _Worksheet([]) for tab in JOB_TABS if tab.endswith("PAC")}
    with pytest.raises(RuntimeError, match="no jobs at all for PAC"):
        publish.read_jobs(_sheet(**empty))


@pytest.fixture
def site(monkeypatch):
    """A site that gives the next answer in `answers`, or 200 when there are none left."""
    fake = SimpleNamespace(answers=[], requests=[], waits=[])

    def put(url, **kwargs):
        fake.requests.append((url, kwargs))
        answer = fake.answers.pop(0) if fake.answers else 200
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(status_code=answer)

    monkeypatch.setattr(config, "JOBS_URL", "https://site.test")
    monkeypatch.setattr(config, "JOBS_KEY", "secret-key")
    monkeypatch.setattr(publish.requests, "put", put)
    monkeypatch.setattr(publish.time, "sleep", fake.waits.append)
    monkeypatch.setattr(publish, "get_spreadsheet", lambda *, read_only: _sheet() if read_only else None)
    return fake


def test_sends_both_lists_compressed(site):
    publish.publish()
    assert [url for url, _ in site.requests] == ["https://site.test/api/jobs/pac", "https://site.test/api/jobs/row"]
    _, sent = site.requests[0]
    assert sent["params"] == {"jobs": 5}
    assert sent["headers"] == {"Authorization": "Bearer secret-key", "Content-Type": "application/gzip"}
    body = json.loads(gzip.decompress(sent["data"]))
    assert body["columns"] == list(publish.COLUMNS)
    assert len(body["rows"]) == 5 and all(len(row) == len(publish.COLUMNS) for row in body["rows"])
    assert datetime.datetime.fromisoformat(body["updated"]).tzinfo is not None


def test_does_nothing_until_it_is_set_up(site, monkeypatch):
    for name in ("JOBS_URL", "JOBS_KEY"):
        with monkeypatch.context() as patch:
            patch.setattr(config, name, "")
            publish.publish()
    assert site.requests == []


def test_retries_when_the_site_is_down(site):
    site.answers = [503, requests.ConnectionError("secret-key")]
    publish.send("PAC", [], _NOW)
    assert len(site.requests) == 3 and site.waits == [5, 20]


@pytest.mark.parametrize("answers, tries, problem", [
    ([401], 1, "HTTP 401"),
    ([400], 1, "HTTP 400"),
    ([500, 500, 500], 3, "HTTP 500"),
    ([requests.Timeout("secret-key")] * 3, 3, "Timeout"),
])
def test_gives_up_without_showing_the_key(site, answers, tries, problem):
    site.answers = list(answers)
    with pytest.raises(RuntimeError, match=problem) as error:
        publish.send("RoW", [], _NOW)
    assert len(site.requests) == tries
    assert "secret-key" not in str(error.value)
