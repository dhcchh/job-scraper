"""Tests for bytedance.client using fake integrations.

Fixture rows are trimmed copies of real jobs.bytedance.com search rows
(`website-path: en`, 2026-12-13): a city entry without a parent chain, a
`publish_time` in epoch milliseconds, and a job subject named under
`name.en_us`.
"""

import datetime

import pytest

from jobscraper.job_boards.bytedance import client
from jobscraper.job_boards.common import http
from jobscraper.job_boards.tiktok import client as tiktok_client
from tests.fakes import ErrorResponse, FakeResponse

_SCRAPED = datetime.date(2026, 12, 13)

_SINGAPORE = {
    "code": "CT_163",
    "name": "新加坡",
    "en_name": "Singapore",
    "location_type": None,
    "i18n_name": "新加坡",
}


def _row(post_id, title, **fields):
    return {
        "id": post_id,
        "code": "A147015",
        "title": title,
        "city_info": _SINGAPORE,
        "job_category": {"id": "6704215862603155720", "en_name": "R&D"},
        "recruit_type": {"id": "101", "en_name": "Regular"},
        "job_subject": None,
        "publish_time": 1791450367069,
        "description": "Team Introduction\nThe Global Payment Treasury team provides the payment solution",
        "requirement": "Minimum Qualification(s):\n- 5+ years of experience in funding",
        **fields,
    }


class _CsrfResponse(FakeResponse):
    def __init__(self, payload, cookies):
        super().__init__(payload)
        self.cookies = cookies


def _search_payload(rows, count=None, code=0):
    return {
        "code": code,
        "message": "ok" if code == 0 else "site not exist",
        "data": {"job_post_list": rows, "count": len(rows) if count is None else count},
    }


def _serve(
    monkeypatch,
    rows,
    *,
    tiktok_rows=(),
    tiktok_code=0,
    csrf_body=None,
    csrf_cookies=None,
):
    """Answer the CSRF, ByteDance search and TikTok search POSTs; return them."""
    requests = []

    def fake_post(url, json=None, timeout=None, headers=None):
        requests.append((url, json, headers))
        if url == client._CSRF_URL:
            return _CsrfResponse(
                csrf_body if csrf_body is not None else {
                    "code": 0, "data": {"token": "tok+en="}, "message": "ok",
                },
                {"atsx-csrf-token": "tok%2Ben%3D"} if csrf_cookies is None else csrf_cookies,
            )
        if url == client._SEARCH_URL:
            return FakeResponse(_search_payload(rows))
        if url == tiktok_client._SEARCH_URL:
            return FakeResponse(_search_payload(list(tiktok_rows), code=tiktok_code))
        raise AssertionError(f"unexpected POST {url}")

    monkeypatch.setattr(http._session, "post", fake_post)
    return requests


def _fetch(token="CT_163"):
    return client.fetch_bytedance_jobs(
        token, "ByteDance", "Consumer Comms/Social", scraped_date=_SCRAPED
    )


def test_fetch_bytedance_jobs_parses_a_posting(monkeypatch):
    _serve(monkeypatch, [_row(
        "7694219690770548997", "Credit Funding Lead - Treasury - Global Payment - Singapore"
    )])

    [job] = _fetch()

    assert job.board == "ByteDance"
    assert job.job_id == "7694219690770548997"
    assert job.title == "Credit Funding Lead - Treasury - Global Payment - Singapore"
    # The city entry has no parent chain to name a country.
    assert job.location == "Singapore"
    assert job.url == "https://joinbytedance.com/search/7694219690770548997"
    assert job.department == "R&D"
    assert job.source == "ByteDance"
    assert job.company_type == "Consumer Comms/Social"
    # publish_time 1791450367069 ms is 2026-10-08 09:06:07 UTC.
    assert job.first_published == "2026-10-08"
    assert (job.updated_at, job.description) == ("", "")


def test_fetch_bytedance_jobs_sends_the_csrf_token_and_the_english_site(monkeypatch):
    requests = _serve(monkeypatch, [])

    assert _fetch("CT_163,CT_94") == []

    (csrf_url, csrf_body, _), (url, body, headers), (tiktok_url, tiktok_body, _) = requests
    assert (csrf_url, csrf_body) == (client._CSRF_URL, {})
    assert url == client._SEARCH_URL
    assert body["location_code_list"] == ["CT_163", "CT_94"]
    # The header carries the body's token; the cookie goes back as it was set.
    assert headers == {
        "website-path": "en",
        "x-csrf-token": "tok+en=",
        "Cookie": "atsx-csrf-token=tok%2Ben%3D",
    }
    assert tiktok_url == tiktok_client._SEARCH_URL
    assert tiktok_body["location_code_list"] == ["CT_163", "CT_94"]


def test_fetch_bytedance_jobs_leaves_postings_tiktok_lists_to_tiktok(monkeypatch, caplog):
    _serve(
        monkeypatch,
        [_row("1", "Backend Engineer"), _row("2", "Backend Engineer - TikTok Live")],
        tiktok_rows=[_row("2", "Backend Engineer - TikTok Live"), _row("3", "Data Engineer")],
    )

    with caplog.at_level("INFO"):
        jobs = _fetch()

    assert [job.job_id for job in jobs] == ["1"]
    assert "dropped 1 posting(s) TikTok's site also lists" in caplog.text


def test_fetch_bytedance_jobs_leaves_a_job_tiktok_lists_under_another_id(monkeypatch):
    _serve(
        monkeypatch,
        [
            _row("1", "Machine Learning Engineer - AI Search (ByteDance Singapore)"),
            _row("2", "Data Engineer"),
        ],
        tiktok_rows=[_row("9", "Machine Learning Engineer, AI Search")],
    )

    assert [job.job_id for job in _fetch()] == ["2"]


def test_fetch_bytedance_jobs_keeps_the_oldest_posting_of_a_reposted_title(monkeypatch):
    _serve(monkeypatch, [
        _row("7377999549892479282", "Site Reliability Engineer, ARK Large Model Platform (Singapore)"),
        _row("7378000795824326963", "Site Reliability Engineer - ARK Large Model Platform (Singapore)"),
    ])

    assert [job.job_id for job in _fetch()] == ["7377999549892479282"]


def test_fetch_bytedance_jobs_fails_when_tiktoks_listing_fails(monkeypatch):
    _serve(monkeypatch, [_row("1", "Backend Engineer")], tiktok_code=1001)

    with pytest.raises(http.IncompleteBoardResponse, match=r"tiktok\[CT_163\].*code 1001"):
        _fetch()


@pytest.mark.parametrize(
    ("csrf_body", "csrf_cookies"),
    [
        ({"code": 0, "data": {"token": "tok"}}, {}),
        ({"code": 0, "data": {}}, {"atsx-csrf-token": "tok"}),
        ({"code": 0, "data": None}, {"atsx-csrf-token": "tok"}),
        (["not", "an", "object"], {"atsx-csrf-token": "tok"}),
    ],
)
def test_fetch_bytedance_jobs_fails_without_a_csrf_token_or_cookie(
    monkeypatch, csrf_body, csrf_cookies
):
    requests = _serve(monkeypatch, [], csrf_body=csrf_body, csrf_cookies=csrf_cookies)

    with pytest.raises(http.IncompleteBoardResponse, match="CSRF"):
        _fetch()

    assert [url for url, _, _ in requests] == [client._CSRF_URL]


def test_fetch_bytedance_jobs_fails_when_the_list_is_short_of_its_count(monkeypatch):
    def fake_post(url, json=None, timeout=None, headers=None):
        if url == client._CSRF_URL:
            return _CsrfResponse({"data": {"token": "tok"}}, {"atsx-csrf-token": "tok"})
        return FakeResponse(_search_payload([_row("1", "Data Engineer")], count=2))

    monkeypatch.setattr(http._session, "post", fake_post)

    with pytest.raises(http.IncompleteBoardResponse, match=r"bytedance\[CT_163\]: 1 posting.*count 2"):
        _fetch()


def test_fetch_bytedance_jobs_raises_on_http_error(monkeypatch):
    # Without its CSRF cookie and header the search answers HTTP 405.
    def fake_post(url, json=None, timeout=None, headers=None):
        if url == client._CSRF_URL:
            return _CsrfResponse({"data": {"token": "tok"}}, {"atsx-csrf-token": "tok"})
        return ErrorResponse(405)

    monkeypatch.setattr(http._session, "post", fake_post)

    with pytest.raises(http.requests.HTTPError):
        _fetch()


@pytest.mark.parametrize("publish_time", [None, 0, "1791450367069", True])
def test_fetch_bytedance_jobs_falls_back_to_the_date_the_id_encodes(monkeypatch, publish_time):
    _serve(monkeypatch, [_row("7694219690770548997", "Data Engineer", publish_time=publish_time)])

    [job] = _fetch()

    # 7694219690770548997 >> 32 is 1791450123, 2026-10-08 09:02:03 UTC.
    assert job.first_published == "2026-10-08"


@pytest.mark.parametrize(
    ("subject", "seniority"),
    [
        ("Bachelor/Master Graduate - 2027 Start", "Graduate"),
        ("Undergraduate/Master Intern - 2027 Start", "Intern"),
    ],
)
def test_fetch_bytedance_jobs_reads_the_job_subject_for_seniority(monkeypatch, subject, seniority):
    _serve(monkeypatch, [_row(
        "1",
        "Backend Software Engineer (ByteCloud)",
        job_subject={
            "id": "7602165701485299973",
            "name": {"zh_cn": subject, "en_us": subject, "i18n": subject},
        },
    )])

    [job] = _fetch()

    assert job.seniority == seniority


def test_fetch_bytedance_jobs_keeps_the_description_for_an_allowlisted_firm(monkeypatch):
    from jobscraper.job_boards.common import jobs as common_jobs

    monkeypatch.setattr(common_jobs, "FIRMS_NEEDING_DESCRIPTION", frozenset({"ByteDance"}))
    _serve(monkeypatch, [_row("1", "Data Engineer")])

    [job] = _fetch()

    assert job.description == (
        "Team Introduction\nThe Global Payment Treasury team provides the payment solution\n\n"
        "Minimum Qualification(s):\n- 5+ years of experience in funding"
    )
