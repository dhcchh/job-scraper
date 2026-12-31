"""Tests for publish.py: what the practice site is sent, and when it isn't."""

import datetime
import gzip
import json
from types import SimpleNamespace

import pytest
import requests

from jobscraper import config, publish
from jobscraper.store.records import State, StoredJob

_NOW = datetime.datetime(2026, 12, 30, 4, 0, tzinfo=datetime.timezone.utc)


def _job(job_id="1", **fields):
    values = {
        "company": "Acme", "id": job_id, "title": "Backend Engineer", "location": "Singapore",
        "team": "Payments", "level": "Unspecified", "type": "Fintech", "tags": "backend,low-latency",
        "salary": "", "url": f"https://example.com/{job_id}", "posted": "", "found": "2026-12-19",
        "source": "Greenhouse", "description": "",
    }
    return StoredJob(**(values | fields))


_ELSEWHERE = _job("elsewhere", location="London, United Kingdom")


def _site_job(**fields):
    [job] = publish.site_lists([_job(**fields), _ELSEWHERE])["PAC"]
    return job


def test_sorts_jobs_into_the_two_lists():
    jobs = publish.site_lists([_job("7", posted="2026-12-01", salary="S$1"), _ELSEWHERE])
    assert [job["id"] for job in jobs["RoW"]] == ["elsewhere"]
    assert jobs["PAC"] == [{
        "id": "7", "company": "Acme", "title": "Backend Engineer", "location": "Singapore",
        "places": ["Singapore"], "level": "Unspecified", "type": "Fintech", "team": "Payments",
        "salary": "S$1", "url": "https://example.com/7", "posted": "2026-12-01",
        "found": "2026-12-19", "tags": ["backend", "low-latency"], "description": "",
    }]
    assert set(jobs["PAC"][0]) == set(publish.COLUMNS)


def test_sends_the_description_of_a_firm_that_has_one():
    job = _site_job(company="QRT", description="What you'll do\n- Build R&D tools\n")
    assert job["description"] == "What you'll do\n- Build R&D tools"


def test_cleans_text_and_drops_links_that_are_not_to_a_web_page():
    job = _site_job(title="  R&amp;D \n Engineer", team="Data  &amp; AI", url="javascript:alert(1)")
    assert (job["title"], job["team"], job["url"]) == ("R&D Engineer", "Data & AI", "")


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


def test_refuses_to_send_a_region_without_jobs():
    with pytest.raises(RuntimeError, match="no jobs at all for PAC"):
        publish.site_lists([_ELSEWHERE])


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
    stored = [_job(str(i)) for i in range(5)] + [_ELSEWHERE]
    monkeypatch.setattr(publish.client, "read_state", lambda: State({job.key: job for job in stored}, {}, {}))
    return fake


def test_sends_both_lists_compressed(site):
    publish.run()
    assert [url for url, _ in site.requests] == ["https://site.test/api/jobs/pac", "https://site.test/api/jobs/row"]
    _, sent = site.requests[0]
    assert sent["params"] == {"jobs": 5}
    assert sent["headers"] == {"Authorization": "Bearer secret-key", "Content-Type": "application/gzip"}
    body = json.loads(gzip.decompress(sent["data"]))
    assert body["columns"] == list(publish.COLUMNS)
    assert len(body["rows"]) == 5 and all(len(row) == len(publish.COLUMNS) for row in body["rows"])
    assert datetime.datetime.fromisoformat(body["updated"]).tzinfo is not None


def test_says_what_is_missing_when_it_is_not_set_up(site, monkeypatch):
    for name in ("JOBS_URL", "JOBS_KEY"):
        with monkeypatch.context() as patch:
            patch.setattr(config, name, "")
            with pytest.raises(ValueError, match=f"Missing required settings: {name}"):
                publish.run()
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
