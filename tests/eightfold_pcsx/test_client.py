"""Tests for eightfold_pcsx.client using fake integrations.

Fixture positions are trimmed copies of real paypal.eightfold.ai PCSX search
results (2026-12-13), which nest each page under `data`.
"""

import datetime

import pytest

from jobscraper.job_boards.common import http
from jobscraper.job_boards.common.jobs import PartialSnapshot
from jobscraper.job_boards.eightfold_pcsx import client
from tests.fakes import ErrorResponse, FakeResponse

_SCRAPED = datetime.date(2026, 12, 13)
_TOKEN = "paypal/paypal.com/Singapore"


def _position(position_id, name="Staff Software Engineer", **fields):
    return {
        "id": position_id,
        "displayJobId": "R0138606",
        "name": name,
        "locations": ["Central Singapore, Singapore"],
        "standardizedLocations": ["Singapore, SG"],
        "postedTs": 1793750400,
        "department": "Software Engineering",
        "creationTs": 1792713600,
        "isHot": 0,
        "workLocationOption": "onsite",
        "atsJobId": "R0138606",
        "positionUrl": f"/careers/job/{position_id}",
        **fields,
    }


def _envelope(positions, count=None):
    return {
        "status": 200,
        "error": None,
        "data": {
            "positions": positions,
            "count": len(positions) if count is None else count,
            "sortBy": "timestamp",
        },
        "metadata": None,
    }


def _serve(monkeypatch, pages):
    """Answer each page by its `start`; return the (url, params) of each GET."""
    requests = []

    def fake_get(url, params=None, timeout=None):
        requests.append((url, params))
        page = pages[params["start"]]
        return page if isinstance(page, ErrorResponse) else FakeResponse(page)

    monkeypatch.setattr(http._session, "get", fake_get)
    return requests


def _fetch(token=_TOKEN):
    return client.fetch_eightfold_pcsx_jobs(token, "PayPal", "Fintech", scraped_date=_SCRAPED)


def test_fetch_eightfold_pcsx_jobs_parses_a_position(monkeypatch):
    requests = _serve(monkeypatch, {0: _envelope([_position(274923258343)])})

    [job] = _fetch()

    [(url, params)] = requests
    assert url == (
        "https://paypal.eightfold.ai/api/pcsx/search"
        "?domain=paypal.com&location=Singapore&sort_by=timestamp"
    )
    assert params == {"start": 0, "num": 10}
    assert job.board == "PayPal"
    assert job.job_id == "274923258343"
    assert job.title == "Staff Software Engineer"
    assert job.department == "Software Engineering"
    assert job.location == "Central Singapore, Singapore"
    assert job.url == "https://paypal.eightfold.ai/careers/job/274923258343"
    # postedTs 1793750400 is 2026-11-04 00:00 UTC; there is no update date.
    assert (job.first_published, job.updated_at) == ("2026-11-04", "")
    assert job.source == "Eightfold"
    assert job.company_type == "Fintech"
    assert job.seniority == "Staff"


def test_fetch_eightfold_pcsx_jobs_fetches_every_page_in_turn(monkeypatch):
    first = [_position(id_) for id_ in range(1, 11)]
    requests = _serve(monkeypatch, {
        0: _envelope(first, count=12),
        10: _envelope([_position(11), _position(12)], count=12),
    })

    jobs = _fetch()

    assert [job.job_id for job in jobs] == [str(id_) for id_ in range(1, 13)]
    assert [params["start"] for _, params in requests] == [0, 10]


def test_fetch_eightfold_pcsx_jobs_drops_a_position_outside_the_location(monkeypatch, caplog):
    _serve(monkeypatch, {0: _envelope([
        _position(1),
        _position(2, locations=["Remote - Singapore", "Bangalore, Karnataka, India"]),
        _position(3, locations=["San Jose, California, United States of America"]),
        _position(4, locations=[]),
    ])})

    with caplog.at_level("INFO"):
        jobs = _fetch()

    assert [job.job_id for job in jobs] == ["1", "2"]
    assert jobs[1].location == "Singapore | Bangalore, India"
    assert "dropped 2 posting(s) outside Singapore" in caplog.text


def test_fetch_eightfold_pcsx_jobs_builds_a_url_without_a_position_path(monkeypatch):
    _serve(monkeypatch, {0: _envelope([_position(7, positionUrl=None)])})

    [job] = _fetch()

    assert job.url == "https://paypal.eightfold.ai/careers/job/7"


def test_fetch_eightfold_pcsx_jobs_keeps_a_repeated_snapshot_as_partial(monkeypatch):
    first = [_position(id_) for id_ in range(1, 11)]
    _serve(monkeypatch, {
        0: _envelope(first, count=12),
        10: _envelope(
            [_position(10), _position(11, locations=["Berlin, Berlin, Germany"])], count=12
        ),
    })

    with pytest.raises(PartialSnapshot) as excinfo:
        _fetch()

    # Each ID once, and still only the postings in the location.
    assert [job.job_id for job in excinfo.value.jobs] == [str(id_) for id_ in range(1, 11)]


@pytest.mark.parametrize(
    "payload",
    [
        {"status": 500, "error": "internal", "data": None},
        {"status": 200, "data": {"positions": [_position(1)]}},
    ],
)
def test_fetch_eightfold_pcsx_jobs_fails_a_malformed_response(monkeypatch, payload):
    _serve(monkeypatch, {0: payload})

    with pytest.raises(http.IncompleteBoardResponse):
        _fetch()


def test_fetch_eightfold_pcsx_jobs_fails_when_pages_fall_short_of_the_count(monkeypatch):
    _serve(monkeypatch, {0: _envelope([_position(1)], count=3), 1: _envelope([], count=3)})

    with pytest.raises(http.IncompleteBoardResponse, match="empty page"):
        _fetch()


def test_fetch_eightfold_pcsx_jobs_raises_on_http_error(monkeypatch):
    # The v2 API's answer to a PCSX tenant, had the search refused too.
    _serve(monkeypatch, {0: ErrorResponse(403)})

    with pytest.raises(http.requests.HTTPError):
        _fetch()
