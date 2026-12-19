"""Tests for shopee.client using fake integrations.

Fixture postings and metadata are trimmed copies of real `/user/job/list/`
and `/user/meta/slice/` responses from Sea's applicant tracking system
(2026-12-19).
"""

import datetime

import pytest

from jobscraper.job_boards.common import http
from jobscraper.job_boards.common import jobs as common_jobs
from jobscraper.job_boards.shopee import client
from tests.fakes import ErrorResponse, FakeResponse

_SCRAPED = datetime.date(2026, 12, 19)
_API = "https://ats.workatsea.com/ats/api/v1"
_META_URL = f"{_API}/user/meta/slice/"
_LIST_URL = f"{_API}/user/job/list/"


def _posting(job_id="J02221764", title="Software Engineer, Agent Harness", **fields):
    return {
        "id": 138589,
        "job_id": job_id,
        "job_name": title,
        "department_id": 6,
        "employment_id": 2,
        "region_id": 24,
        "city_id": 25,
        "post_type": 2,
        "external_entity_id": 1,
        "job_type_id": 0,
        "job_description": "<ul><li>Build the agent harness</li></ul>",
        "requirements": "<ul><li>Bachelor’s degree or higher in Computer Science</li></ul>",
        "sub_team_description": "",
        "application_form_id": 17,
        **fields,
    }


def _location(region_id, region_name, region_abbr, city_id, city_name):
    return {
        "region_id": region_id,
        "region_name": region_name,
        "region_abbr": region_abbr,
        "default_region": 1,
        "career_value_region": 0,
        "city_id": city_id,
        "city_name": city_name,
        "city_abbr": city_name,
        "city_count": 1,
        "default_city": 1,
        "region_transify_key": f"region_{region_name.lower()}",
        "city_transify_key": f"city_{city_name.lower()}",
        "display_sites": [3, 1, 2, 4],
    }


def _level(level_id, text):
    return {
        "employment_level_id": level_id,
        "employment_type_name": text,
        "default_text": text,
        "transify_key": "employment_level",
        "default_level": 1,
    }


def _meta():
    return {
        "code": 0,
        "message": "success",
        "data": {
            "flat_locations": [
                _location(24, "Singapore", "SG", 25, "Singapore"),
                _location(28, "Taipei", "TW", 29, "Taipei"),
                _location(30, "Thailand", "TH", 31, "Bangkok"),
            ],
            "employment_level_list": [
                _level(4, "Internship"),
                _level(1, "Entry Level"),
                _level(2, "Experienced (Individual Contributor)"),
                _level(3, "Experienced (Team Lead)"),
            ],
            "dept_list": [
                {"dept_id": 6, "dept_name": "Engineering and Technology", "dept_desc": ""},
                {"dept_id": 100008, "dept_name": "Intern", "dept_desc": ""},
            ],
        },
    }


def _page(postings, total=None):
    return {
        "code": 0,
        "message": "success",
        "data": {
            "job_list": postings,
            "total_count": len(postings) if total is None else total,
        },
    }


def _serve(monkeypatch, pages, meta=None):
    """Answer the metadata request, then each search by its offset.

    Returns the URL and parameters of every request, in order.
    """
    seen = []

    def fake_get(url, params=None, timeout=None):
        seen.append((url, params))
        if url == _META_URL:
            response = meta if meta is not None else _meta()
            return response if isinstance(response, ErrorResponse) else FakeResponse(response)
        assert url.startswith(f"{_LIST_URL}?")
        return FakeResponse(pages[params["offset"]])

    monkeypatch.setattr(http._session, "get", fake_get)
    return seen


def _fetch(token="25"):
    return client.fetch_shopee_jobs(
        token, "Shopee", "Consumer/Marketplace", scraped_date=_SCRAPED
    )


def test_fetch_shopee_jobs_parses_a_posting(monkeypatch):
    seen = _serve(monkeypatch, {0: _page([_posting()])})

    [job] = _fetch()

    assert seen == [
        (_META_URL, {"flags": 16 | 2048 | (1 << 18)}),
        (f"{_LIST_URL}?city_ids=25", {"offset": 0, "limit": 1000}),
    ]
    assert job.board == "Shopee"
    assert job.job_id == "J02221764"
    assert job.title == "Software Engineer, Agent Harness"
    assert job.location == "Singapore"
    assert job.department == "Engineering and Technology"
    assert job.url == "https://careers.shopee.sg/job-detail/J02221764/1"
    assert job.first_published == ""
    assert job.updated_at == ""
    assert job.seniority == "Unspecified"
    assert job.source == "Shopee"
    assert job.company_type == "Consumer/Marketplace"
    assert job.scraped_date == _SCRAPED


def test_each_token_city_is_its_own_search_parameter(monkeypatch):
    seen = _serve(monkeypatch, {0: _page([
        _posting("J1", region_id=24, city_id=25),
        _posting("J2", region_id=28, city_id=29),
        _posting("J3", region_id=30, city_id=31),
    ])})

    jobs = _fetch("25,29,31")

    assert seen[1][0] == f"{_LIST_URL}?city_ids=25&city_ids=29&city_ids=31"
    # Sea names Taiwan "Taipei"; its country code says which country it is.
    assert [job.location for job in jobs] == [
        "Singapore", "Taipei, Taiwan", "Bangkok, Thailand",
    ]


def test_a_city_without_a_country_code_uses_its_region_name(monkeypatch):
    meta = _meta()
    meta["data"]["flat_locations"][2]["region_abbr"] = ""
    _serve(monkeypatch, {0: _page([_posting(region_id=30, city_id=31)])}, meta=meta)

    [job] = _fetch("31")

    assert job.location == "Bangkok, Thailand"


def test_a_city_without_a_country_is_not_searchable(monkeypatch):
    meta = _meta()
    meta["data"]["flat_locations"][2].update(region_abbr="", region_name="")
    seen = _serve(monkeypatch, {}, meta=meta)

    with pytest.raises(http.IncompleteBoardResponse, match="no city 31"):
        _fetch("31")
    assert [url for url, _params in seen] == [_META_URL]


def test_a_token_city_the_metadata_does_not_list_fails_before_any_search(monkeypatch):
    seen = _serve(monkeypatch, {})

    with pytest.raises(http.IncompleteBoardResponse, match="no city 99999"):
        _fetch("25,99999")
    assert [url for url, _params in seen] == [_META_URL]


@pytest.mark.parametrize(
    "meta",
    [
        {"code": 150010001, "message": "Param invalid", "data": {}},
        {"code": 0, "message": "success", "data": {}},
        {"code": 0, "message": "success", "data": None},
        [],
    ],
)
def test_a_failed_metadata_request_fails_the_board(monkeypatch, meta):
    _serve(monkeypatch, {}, meta=meta)

    with pytest.raises(http.IncompleteBoardResponse):
        _fetch()


def test_pages_are_fetched_by_offset(monkeypatch):
    monkeypatch.setattr(client, "_PAGE_SIZE", 2)
    seen = _serve(monkeypatch, {
        0: _page([_posting("J1"), _posting("J2")], total=3),
        2: _page([_posting("J3")], total=3),
    })

    jobs = _fetch()

    assert [job.job_id for job in jobs] == ["J1", "J2", "J3"]
    assert [params for _url, params in seen[1:]] == [
        {"offset": 0, "limit": 2},
        {"offset": 2, "limit": 2},
    ]


def test_an_empty_listing_fails_the_board(monkeypatch):
    # The search answers `null` for an empty list; a city with no postings
    # can't be told from a broken search.
    _serve(monkeypatch, {0: {"code": 0, "message": "success",
                             "data": {"job_list": None, "total_count": 0}}})

    with pytest.raises(http.IncompleteBoardResponse, match="invalid jobs list"):
        _fetch()


def test_an_error_code_fails_the_board(monkeypatch):
    _serve(monkeypatch, {0: {"code": 150010001, "message": "Param invalid", "data": {}}})

    with pytest.raises(http.IncompleteBoardResponse, match="total_count"):
        _fetch()


def test_a_listing_short_of_its_total_fails_the_board(monkeypatch):
    monkeypatch.setattr(client, "_PAGE_SIZE", 2)
    _serve(monkeypatch, {
        0: _page([_posting("J1"), _posting("J2")], total=4),
        2: _page([], total=4),
    })

    with pytest.raises(http.IncompleteBoardResponse):
        _fetch()


def test_a_posting_without_a_job_id_fails_the_board(monkeypatch):
    posting = _posting()
    del posting["job_id"]
    _serve(monkeypatch, {0: _page([posting])})

    with pytest.raises(http.IncompleteBoardResponse, match="job_id"):
        _fetch()


def test_a_repeated_job_id_fails_the_board(monkeypatch):
    _serve(monkeypatch, {0: _page([_posting("J1"), _posting("J1")])})

    with pytest.raises(http.RepeatedIds):
        _fetch()


def test_a_posting_outside_the_token_cities_is_dropped(monkeypatch):
    _serve(monkeypatch, {0: _page([
        _posting("J1"),
        _posting("J2", region_id=30, city_id=31),
    ])})

    jobs = _fetch("25")

    assert [job.job_id for job in jobs] == ["J1"]


@pytest.mark.parametrize(
    ("title", "employment_id", "department_id", "seniority"),
    [
        ("Backend Engineer", 4, 6, "Intern"),
        ("Data Analyst", 1, 6, "Graduate"),
        ("Engineering Manager", 3, 6, "Manager"),
        ("Backend Engineer", 3, 6, "Lead"),
        ("Backend Engineer", 2, 6, "Unspecified"),
        ("Senior Backend Engineer", 4, 6, "Senior"),
        ("Backend Engineer", 2, 100008, "Intern"),
    ],
)
def test_seniority_falls_back_to_the_employment_level(
    monkeypatch, title, employment_id, department_id, seniority
):
    _serve(monkeypatch, {0: _page([
        _posting(title=title, employment_id=employment_id, department_id=department_id),
    ])})

    [job] = _fetch()

    assert job.seniority == seniority


def test_an_unknown_department_or_level_is_left_blank(monkeypatch):
    _serve(monkeypatch, {0: _page([_posting(department_id=999, employment_id=999)])})

    [job] = _fetch()

    assert job.department == ""
    assert job.seniority == "Unspecified"


def test_a_monee_posting_links_to_monees_careers_site(monkeypatch):
    _serve(monkeypatch, {0: _page([_posting("J02200001", post_type=4)])})

    [job] = _fetch()

    assert job.url == "https://careers.monee.com/job-detail?id=J02200001&source_from=1"


def test_a_description_is_read_only_for_a_firm_needing_one(monkeypatch):
    posting = _posting(sub_team_description="<p>The team builds the harness.</p>")
    _serve(monkeypatch, {0: _page([posting])})

    [job] = _fetch()
    assert job.description == ""

    monkeypatch.setattr(common_jobs, "FIRMS_NEEDING_DESCRIPTION", frozenset({"Shopee"}))
    [job] = _fetch()

    assert job.description.split("\n\n") == [
        "The team builds the harness.",
        "- Build the agent harness",
        "- Bachelor’s degree or higher in Computer Science",
    ]

