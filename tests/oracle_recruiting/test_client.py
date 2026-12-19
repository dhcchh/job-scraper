"""Tests for oracle_recruiting.client using fake integrations.

Fixture requisitions and the site record are trimmed copies of real
recruitingCEJobRequisitions and recruitingCESites responses from Uber's and
Oracle's tenants (2026-12-19).
"""

import datetime

import pytest

from jobscraper.job_boards.common import http
from jobscraper.job_boards.common import jobs as common_jobs
from jobscraper.job_boards.oracle_recruiting import client
from tests.fakes import ErrorResponse, FakeResponse

_SCRAPED = datetime.date(2026, 12, 19)
_HOST = "iaziqy.fa.ocs.oraclecloud.com"
_TOKEN = f"{_HOST}/CX_1"
_SITE_URL = f"https://{_HOST}/hcmRestApi/resources/latest/recruitingCESites/CX_1"
_SEARCH_URL = f"https://{_HOST}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"


def _requisition(req_id, title="Senior Software Engineer", **fields):
    return {
        "Id": req_id,
        "Title": title,
        "PostedDate": "2026-12-19",
        "PostingEndDate": None,
        "Language": "US",
        "PrimaryLocationCountry": "US",
        "JobFamily": None,
        "Department": None,
        "ShortDescriptionStr": "",
        "PrimaryLocation": "New York City, NY, United States",
        "WorkplaceType": "",
        "ExternalQualificationsStr": None,
        "ExternalResponsibilitiesStr": None,
        "secondaryLocations": [],
        **fields,
    }


def _secondary(name, country_code):
    return {
        "RequisitionLocationId": 300001678290159,
        "GeographyId": 100000104121468,
        "Name": name,
        "CountryCode": country_code,
    }


def _search(requisitions, total=None, site="CX_1"):
    return {
        "items": [{
            "SearchId": 1,
            "Offset": 0,
            "Limit": 200,
            "SortBy": "POSTING_DATES_DESC",
            "TotalJobsCount": len(requisitions) if total is None else total,
            "SiteNumber": site,
            "requisitionList": requisitions,
        }],
        "count": 1,
        "hasMore": False,
    }


def _site(status="ORA_ACTIVE"):
    return {
        "SiteId": 100000124701931,
        "SiteName": "Uber",
        "SiteCode": "UberCareers",
        "StatusCode": status,
        "SiteNumber": "CX_1",
    }


def _finder(params):
    """Read the finder variables, such as {"offset": "0", "sortBy": ...}."""
    name, _, variables = params["finder"].partition(";")
    assert name == "findReqs"
    return dict(variable.split("=", 1) for variable in variables.split(","))


def _serve(monkeypatch, pages, site=None):
    """Answer the site check, then each search by (sortBy, offset).

    Returns the finder variables of each search request.
    """
    searches = []

    def fake_get(url, params=None, timeout=None):
        if url == _SITE_URL:
            assert params == {"onlyData": "true"}
            response = site if site is not None else FakeResponse(_site())
            return response
        assert url == _SEARCH_URL
        variables = _finder(params)
        searches.append(variables)
        page = pages[(variables["sortBy"], int(variables["offset"]))]
        return page if isinstance(page, ErrorResponse) else FakeResponse(page)

    monkeypatch.setattr(http._session, "get", fake_get)
    return searches


def _fetch(token=_TOKEN):
    return client.fetch_oracle_recruiting_jobs(token, "Uber", "Consumer/Marketplace", scraped_date=_SCRAPED)


def test_fetch_oracle_recruiting_jobs_parses_a_requisition(monkeypatch):
    requisition = _requisition(
        "302779",
        secondaryLocations=[_secondary("San Francisco, CA, United States", "US")],
    )
    requests_seen = []

    def fake_get(url, params=None, timeout=None):
        requests_seen.append((url, params))
        if url == _SITE_URL:
            return FakeResponse(_site())
        return FakeResponse(_search([requisition]))

    monkeypatch.setattr(http._session, "get", fake_get)

    [job] = _fetch()

    assert requests_seen == [
        (_SITE_URL, {"onlyData": "true"}),
        (_SEARCH_URL, {
            "onlyData": "true",
            "expand": "requisitionList.secondaryLocations",
            "finder": "findReqs;siteNumber=CX_1,limit=200,offset=0,sortBy=POSTING_DATES_DESC",
        }),
    ]
    assert job.board == "Uber"
    assert job.job_id == "302779"
    assert job.title == "Senior Software Engineer"
    assert job.location == "New York City, NY, United States | San Francisco, CA, United States"
    assert job.url == f"https://{_HOST}/hcmUI/CandidateExperience/en/sites/CX_1/job/302779"
    assert job.first_published == "2026-12-19"
    assert job.updated_at == ""
    assert job.department == ""
    assert job.source == "Oracle Recruiting"
    assert job.company_type == "Consumer/Marketplace"
    assert job.scraped_date == _SCRAPED


@pytest.mark.parametrize(
    ("name", "country_code", "location"),
    [
        ("Seoul, Korea, Republic of", "KR", "Seoul, South Korea"),
        ("Korea, Republic of", "KR", "South Korea"),
        ("Taiwan, Province of China", "TW", "Taiwan"),
        ("Taipei City, Taiwan", "TW", "Taipei City, Taiwan"),
        ("Ho Chi Minh City, Viet Nam", "VN", "Ho Chi Minh City, Vietnam"),
        ("Viet Nam", "VN", "Vietnam"),
        ("Singapore", "SG", "Singapore"),
    ],
)
def test_iso_country_names_are_rewritten_by_the_postings_country(
    monkeypatch, name, country_code, location
):
    requisition = _requisition(
        "1", PrimaryLocation=name, PrimaryLocationCountry=country_code
    )
    _serve(monkeypatch, {("POSTING_DATES_DESC", 0): _search([requisition])})

    [job] = _fetch()

    assert job.location == location


def test_an_iso_name_is_left_alone_under_another_country_code(monkeypatch):
    requisition = _requisition("1", PrimaryLocation="Viet Nam", PrimaryLocationCountry="US")
    _serve(monkeypatch, {("POSTING_DATES_DESC", 0): _search([requisition])})

    [job] = _fetch()

    assert job.location == "Viet Nam"


def test_secondary_offices_use_their_own_country_codes(monkeypatch):
    requisition = _requisition(
        "1",
        PrimaryLocation="Tokyo, Japan",
        PrimaryLocationCountry="JP",
        secondaryLocations=[_secondary("Seoul, Korea, Republic of", "KR")],
    )
    _serve(monkeypatch, {("POSTING_DATES_DESC", 0): _search([requisition])})

    [job] = _fetch()

    assert job.location == "Tokyo, Japan | Seoul, South Korea"


def test_pages_are_fetched_at_fixed_offsets(monkeypatch):
    monkeypatch.setattr(client, "_PAGE_SIZE", 2)
    searches = _serve(monkeypatch, {
        ("POSTING_DATES_DESC", 0): _search([_requisition("1"), _requisition("2")], total=5),
        ("POSTING_DATES_DESC", 2): _search([_requisition("3"), _requisition("4")], total=5),
        ("POSTING_DATES_DESC", 4): _search([_requisition("5")], total=5),
    })

    jobs = _fetch()

    assert [job.job_id for job in jobs] == ["1", "2", "3", "4", "5"]
    assert sorted(int(search["offset"]) for search in searches) == [0, 2, 4]
    assert {search["limit"] for search in searches} == {"2"}


def test_a_count_with_unlisted_postings_is_accepted_when_both_orders_agree(monkeypatch):
    # Oracle's site counted postings it never listed; the page holding one
    # comes back short, and the next page still starts at the next offset.
    monkeypatch.setattr(client, "_PAGE_SIZE", 2)
    searches = _serve(monkeypatch, {
        ("POSTING_DATES_DESC", 0): _search([_requisition("1")], total=4),
        ("POSTING_DATES_DESC", 2): _search([_requisition("3"), _requisition("4")], total=4),
        ("POSTING_DATES_ASC", 0): _search([_requisition("4"), _requisition("3")], total=4),
        ("POSTING_DATES_ASC", 2): _search([_requisition("1")], total=4),
    })

    jobs = _fetch()

    assert [job.job_id for job in jobs] == ["1", "3", "4"]
    assert {search["sortBy"] for search in searches} == {"POSTING_DATES_DESC", "POSTING_DATES_ASC"}


def test_a_shortfall_the_other_order_disagrees_with_fails_the_board(monkeypatch):
    monkeypatch.setattr(client, "_PAGE_SIZE", 2)
    _serve(monkeypatch, {
        ("POSTING_DATES_DESC", 0): _search([_requisition("1")], total=3),
        ("POSTING_DATES_DESC", 2): _search([_requisition("3")], total=3),
        ("POSTING_DATES_ASC", 0): _search([_requisition("3"), _requisition("2")], total=3),
        ("POSTING_DATES_ASC", 2): _search([], total=3),
    })

    with pytest.raises(http.IncompleteBoardResponse, match="different item"):
        _fetch()


def test_an_unknown_site_fails_before_any_search(monkeypatch):
    searches = _serve(monkeypatch, {}, site=ErrorResponse(404))

    with pytest.raises(http.IncompleteBoardResponse, match="no site CX_1"):
        _fetch()
    assert searches == []


def test_an_inactive_site_fails(monkeypatch):
    searches = _serve(monkeypatch, {}, site=FakeResponse(_site("ORA_INACTIVE")))

    with pytest.raises(http.IncompleteBoardResponse, match="not active"):
        _fetch()
    assert searches == []


def test_a_search_answering_for_another_site_fails(monkeypatch):
    _serve(monkeypatch, {
        ("POSTING_DATES_DESC", 0): _search([_requisition("1")], site="CX_2"),
    })

    with pytest.raises(http.IncompleteBoardResponse, match="another site"):
        _fetch()


@pytest.mark.parametrize("payload", [{}, {"items": []}, {"items": [{}, {}]}, []])
def test_a_malformed_search_response_fails(monkeypatch, payload):
    _serve(monkeypatch, {("POSTING_DATES_DESC", 0): payload})

    with pytest.raises(http.IncompleteBoardResponse):
        _fetch()


def test_a_requisition_without_an_id_fails(monkeypatch):
    requisition = _requisition("1")
    del requisition["Id"]
    _serve(monkeypatch, {("POSTING_DATES_DESC", 0): _search([requisition])})

    with pytest.raises(http.IncompleteBoardResponse, match="Id"):
        _fetch()


def test_a_description_is_read_only_for_a_firm_needing_one(monkeypatch):
    requisition = _requisition(
        "1",
        ShortDescriptionStr="<p>Builds databases.</p>",
        ExternalResponsibilitiesStr="<ul><li>Ship code</li></ul>",
    )
    _serve(monkeypatch, {("POSTING_DATES_DESC", 0): _search([requisition])})
    monkeypatch.setattr(common_jobs, "FIRMS_NEEDING_DESCRIPTION", frozenset({"Uber"}))

    [job] = _fetch()

    assert "Builds databases." in job.description
    assert "Ship code" in job.description
