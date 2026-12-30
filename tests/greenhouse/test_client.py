"""Tests for greenhouse.client -- JSON-to-Job parsing, no real HTTP calls."""

import datetime

import pytest

from jobscraper.job_boards.common import http
from jobscraper.job_boards.greenhouse import client
from tests.fakes import FakeResponse

_SAMPLE_RESPONSE = {
    "jobs": [
        {
            "id": 12345,
            "title": "Senior Backend Engineer",
            "updated_at": "2026-09-01T10:00:00-04:00",
            "first_published": "2026-06-15T08:00:00-04:00",
            "absolute_url": "https://boards.greenhouse.io/acme/jobs/12345",
            "location": {"name": "Remote"},
            "departments": [{"id": 1, "name": "Engineering"}],
        },
        {
            "id": 67890,
            "title": "No department or location",
            "updated_at": "2026-09-02T10:00:00-04:00",
            "absolute_url": "https://boards.greenhouse.io/acme/jobs/67890",
            "location": {},
            "departments": [],
        },
    ]
}


def test_fetch_greenhouse_jobs_parses_response(monkeypatch):
    captured = {}

    def fake_get(url, params=None, timeout=None):
        captured["url"] = url
        captured["params"] = params
        return FakeResponse(_SAMPLE_RESPONSE)

    monkeypatch.setattr(http._session, "get", fake_get)

    jobs = client.fetch_greenhouse_jobs(
        "acme", "Acme Corp", "Big Tech", scraped_date=datetime.date(2026, 9, 12)
    )

    assert captured["url"] == f"{client.BASE_URL}/acme/jobs"
    assert captured["params"] == {"content": "true"}
    assert len(jobs) == 2

    first, second = jobs
    assert first.board == "Acme Corp"  # firm name, not the "acme" board token
    assert first.job_id == "12345"
    assert first.department == "Engineering"
    assert first.location == "Remote"
    assert first.scraped_date == datetime.date(2026, 9, 12)
    assert first.seniority == "Senior"  # from "Senior Backend Engineer"
    assert first.company_type == "Big Tech"
    assert first.first_published == "2026-06-15"
    assert first.updated_at == "2026-09-01"
    assert first.salary is None  # salary extraction is not implemented for this client

    # Missing department/location degrade to "", not a crash.
    assert second.department == ""
    assert second.location == ""
    assert second.seniority == "Unspecified"
    assert second.first_published == ""  # missing from the raw job, not a crash


def test_fetch_greenhouse_jobs_populates_description_only_for_a_firm_needing_it(
    monkeypatch,
):
    response = {
        "jobs": [
            {
                "id": 1,
                "title": "Engineer",
                "updated_at": "",
                "absolute_url": "https://x/1",
                "location": {},
                "departments": [],
                "content": "&lt;p&gt;Do the thing.&lt;/p&gt;",
            }
        ]
    }
    monkeypatch.setattr(http._session, "get", lambda *a, **k: FakeResponse(response))

    (needed,) = client.fetch_greenhouse_jobs("qrt", "QRT", "Prop Trading/Hedge Fund")
    (not_needed,) = client.fetch_greenhouse_jobs("acme", "Acme Corp", "Big Tech")

    assert needed.description == "Do the thing."
    assert not_needed.description == ""  # not in FIRMS_NEEDING_DESCRIPTION


def test_links_to_the_posting_where_the_board_does_not(monkeypatch):
    monkeypatch.setattr(http._session, "get", lambda *a, **k: FakeResponse(_SAMPLE_RESPONSE))

    def link(token):
        return client.fetch_greenhouse_jobs(token, "Firm", "Prop Trading/Hedge Fund")[0].url

    assert link("acme") == "https://boards.greenhouse.io/acme/jobs/12345"
    assert link("quberesearchandtechnologies") == "https://www.qube-rt.com/careers/job?gh_jid=12345"
    assert link("squarepointcapital") == (
        "https://job-boards.greenhouse.io/embed/job_app?for=squarepointcapital&token=12345"
    )


def test_fetch_greenhouse_jobs_rejects_a_job_missing_id(monkeypatch):
    # A malformed record with no id at all must not cost the whole board's
    # otherwise-good postings for the day -- main.py treats any exception
    # from fetch_greenhouse_jobs as this entire board having failed to fetch.
    response = {
        "jobs": [
            {
                "title": "No id field",
                "updated_at": "",
                "absolute_url": "https://x/bad",
                "location": {},
                "departments": [],
            },
            {
                "id": 99,
                "title": "Software Engineer",
                "updated_at": "",
                "absolute_url": "https://x/99",
                "location": {},
                "departments": [],
            },
        ]
    }
    monkeypatch.setattr(
        http._session, "get", lambda *a, **k: FakeResponse(response)
    )

    with pytest.raises(http.IncompleteBoardResponse):
        client.fetch_greenhouse_jobs("acme", "Acme Corp", "Big Tech")


def test_fetch_greenhouse_jobs_builds_location_from_offices_not_the_raw_location_string(monkeypatch):
    # location.name is one free-text string a recruiter typed and can't be
    # safely split ("London, United Kingdom; New York, NY, United States");
    # offices is Greenhouse's own pre-split, per-office list -- that's what
    # should drive Job.location, normalized and " | "-joined.
    response = {
        "jobs": [
            {
                "id": 1,
                "title": "Software Engineer",
                "updated_at": "",
                "absolute_url": "https://x/1",
                "location": {"name": "London, United Kingdom; New York, NY, United States"},
                "departments": [],
                "offices": [
                    {"name": "London"},
                    {"name": "New York City"},  # normalizes to the same
                    {"name": "NYC"},            # city as the entry above --
                ],                              # must be de-duplicated
            }
        ]
    }
    monkeypatch.setattr(
        http._session, "get", lambda *a, **k: FakeResponse(response)
    )

    (job,) = client.fetch_greenhouse_jobs("acme", "Acme Corp", "Big Tech")

    assert job.location == "London, United Kingdom | New York, NY"


def test_fetch_greenhouse_jobs_falls_back_to_location_name_when_offices_missing(monkeypatch):
    response = {
        "jobs": [
            {
                "id": 1,
                "title": "Software Engineer",
                "updated_at": "",
                "absolute_url": "https://x/1",
                "location": {"name": "Bangalore"},
                "departments": [],
                "offices": [],
            }
        ]
    }
    monkeypatch.setattr(
        http._session, "get", lambda *a, **k: FakeResponse(response)
    )

    (job,) = client.fetch_greenhouse_jobs("acme", "Acme Corp", "Big Tech")

    assert job.location == "Bangalore, India"  # still normalized via the fallback


def _team_offices_response():
    return {
        "jobs": [
            {
                "id": 1,
                "title": "Software Engineer",
                "updated_at": "",
                "absolute_url": "https://x/1",
                "location": {"name": "Singapore"},
                "departments": [],
                "offices": [{"name": "MOE HQ"}, {"name": "SingPass"}],
            }
        ]
    }


def test_fetch_greenhouse_jobs_reads_location_name_for_a_board_whose_offices_are_teams(monkeypatch):
    # GovTech's offices[] holds teams/client agencies, not cities; the real
    # city is only in location.name. Without this its postings' location was
    # "MOE HQ | SingPass" and they all landed in RoW.
    monkeypatch.setattr(
        http._session, "get", lambda *a, **k: FakeResponse(_team_offices_response())
    )

    (job,) = client.fetch_greenhouse_jobs("govtech", "GovTech", "Government/Defense Tech")

    assert job.location == "Singapore"


def test_fetch_greenhouse_jobs_reads_location_name_for_twitch_placeholder_offices(monkeypatch):
    # Twitch lists the same "San Francisco, CA" office on every posting
    # whatever its real location, so a Sydney role would land in RoW.
    payload = {
        "jobs": [
            {
                "id": 2,
                "title": "Software Engineer",
                "updated_at": "",
                "absolute_url": "https://x/2",
                "location": {"name": "Sydney, Australia"},
                "departments": [],
                "offices": [{"name": "San Francisco, CA"}],
            }
        ]
    }
    monkeypatch.setattr(http._session, "get", lambda *a, **k: FakeResponse(payload))

    (job,) = client.fetch_greenhouse_jobs("twitch", "Twitch", "Gaming")

    assert job.location == "Sydney, Australia"


def test_fetch_greenhouse_jobs_reads_location_name_for_scaleai_placeholder_offices(monkeypatch):
    # Scale AI tags its remote fellowships with a "Remote (Growth only)"
    # office, which would replace the real country with "Growth only".
    payload = {
        "jobs": [
            {
                "id": 3,
                "title": "Machine Learning Fellow",
                "updated_at": "",
                "absolute_url": "https://x/3",
                "location": {"name": "United Kingdom"},
                "departments": [],
                "offices": [{"name": "Remote (Growth only)"}],
            }
        ]
    }
    monkeypatch.setattr(http._session, "get", lambda *a, **k: FakeResponse(payload))

    (job,) = client.fetch_greenhouse_jobs("scaleai", "Scale AI", "Applied AI Products")

    assert job.location == "United Kingdom"


def test_fetch_greenhouse_jobs_reads_location_name_for_lyft_workspace_offices(monkeypatch):
    # Lyft's offices[] names workspaces ("Toronto Coworking") and often
    # disagrees with the posting's real location.
    payload = {
        "jobs": [
            {
                "id": 4,
                "title": "Software Engineer",
                "updated_at": "",
                "absolute_url": "https://x/4",
                "location": {"name": "Toronto, Canada"},
                "departments": [],
                "offices": [{"name": "Toronto Coworking"}, {"name": "San Francisco Office"}],
            }
        ]
    }
    monkeypatch.setattr(http._session, "get", lambda *a, **k: FakeResponse(payload))

    (job,) = client.fetch_greenhouse_jobs("lyft", "Lyft", "Consumer/Marketplace")

    assert job.location == "Toronto, Canada"


def test_fetch_greenhouse_jobs_still_uses_offices_for_every_other_board(monkeypatch):
    # Opt-in per board only: location.name is free text that often
    # disagrees with offices on other boards, so they keep using offices.
    monkeypatch.setattr(
        http._session, "get", lambda *a, **k: FakeResponse(_team_offices_response())
    )

    (job,) = client.fetch_greenhouse_jobs("acme", "Acme Corp", "Big Tech")

    assert job.location == "MOE HQ | SingPass"


def test_fetch_greenhouse_jobs_raises_on_http_error(monkeypatch):
    # A persistent failure must propagate out of fetch_greenhouse_jobs --
    # main.py is what decides that means "skip this board", not this client.
    # The retry/backoff policy itself is job_boards.common.http.get_with_retries'
    # own behavior -- see tests/job_boards/test_http.py, not duplicated here.
    class _FailingResponse:
        def raise_for_status(self):
            raise http.requests.HTTPError("boom")

    monkeypatch.setattr(http._session, "get", lambda *a, **k: _FailingResponse())

    with pytest.raises(http.requests.HTTPError):
        client.fetch_greenhouse_jobs("acme", "Acme Corp", "Big Tech")


_METADATA_RESPONSE = {
    "jobs": [
        {
            # Jane Street's real shape: an internship whose title says
            # nothing about it at all -- only the "Employment Type"
            # metadata field does.
            "id": 1,
            "title": "Data Engineer",
            "departments": [{"name": "Software Engineering"}],
            "metadata": [
                {"name": "Event Date", "value": None, "value_type": "date"},
                {"name": "Employment Type", "value": "Summer Internship"},
                # A field whose value would match a LEVELS keyword but
                # isn't an employment type -- must be ignored entirely.
                {"name": "Job Profile", "value": "Technical Program Manager"},
            ],
        },
        {
            # Same board, a full-time req: "Full-Time: Experienced" carries
            # no level wording, so this stays Unspecified.
            "id": 2,
            "title": "Data Engineer",
            "metadata": [{"name": "employment type ", "value": "Full-Time: Experienced"}],
        },
        {
            # Unset/multi-select metadata values (null, list) and a board
            # with no metadata at all must all degrade to "", not raise.
            "id": 3,
            "title": "Data Engineer",
            "metadata": [{"name": "Employment Type", "value": None}],
        },
        {"id": 4, "title": "Data Engineer"},
    ]
}


def test_fetch_greenhouse_jobs_reads_seniority_from_employment_type_metadata(monkeypatch):
    monkeypatch.setattr(
        http._session,
        "get",
        lambda url, params=None, timeout=None: FakeResponse(_METADATA_RESPONSE),
    )

    intern, experienced, null_value, no_metadata = client.fetch_greenhouse_jobs(
        "acme", "Acme Corp", "Prop Trading/Hedge Fund"
    )

    assert intern.seniority == "Intern"
    # Matched case/whitespace-insensitively, and not read as any level.
    assert experienced.seniority == "Unspecified"
    assert null_value.seniority == "Unspecified"
    assert no_metadata.seniority == "Unspecified"


@pytest.mark.parametrize("job_id", [None, "", "  ", False, [], {}])
def test_fetch_rejects_invalid_id(monkeypatch, job_id):
    monkeypatch.setattr(
        http._session, "get",
        lambda *a, **k: FakeResponse({"jobs": [{"id": job_id}]}),
    )
    with pytest.raises(ValueError, match="job_id"):
        client.fetch_greenhouse_jobs("acme", "Acme Corp", "Big Tech")
