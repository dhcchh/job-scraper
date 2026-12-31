"""Tests for whole runs, against a stand-in for the site that keeps what it's sent."""

import dataclasses
import datetime

import pytest

from jobscraper import config, main
from jobscraper.job_boards.common.jobs import PartialSnapshot
from jobscraper.models import Job
from tests.fakes import SiteResponse
from tests.store.helpers import state

THURSDAY = datetime.date(2026, 12, 31)


def _job(job_id, firm="Acme", title="Software Engineer", location="Singapore", day=THURSDAY, **fields):
    return dataclasses.replace(
        Job(
            firm, job_id, title, "Eng", location, "https://x", "", day,
            company_type="Big Tech", source="Greenhouse", tags=("general-software",),
        ),
        **fields,
    )


# A list is never replaced with an empty one, so Zeta always has a job in each.
ALWAYS_OPEN = [_job("here", firm="Zeta"), _job("elsewhere", firm="Zeta", location="London, United Kingdom")]


@pytest.fixture
def run(site, monkeypatch, tmp_path):
    """Runs a scrape of `run.boards`: firm -> its postings, or the error its board gives.

    Zeta's board is always there. A list of answers is one for each of the firm's boards.
    """

    class Run:
        boards: dict = {}
        today = THURSDAY
        summary = ""
        digests, alerts, announced = [], [], []

        def __call__(self):
            answers = {}
            for firm, answer in {**self.boards, "Zeta": ALWAYS_OPEN}.items():
                several = isinstance(answer, tuple)
                for number, each in enumerate(answer if several else (answer,)):
                    answers[f"{firm}-{number}"] = (firm, each)

            def fetch(token, firm, company_type):
                answer = answers[token][1]
                answer = answer.pop(0) if isinstance(answer, _Then) else answer
                if isinstance(answer, Exception):
                    raise answer
                return [dataclasses.replace(job, scraped_date=self.today) for job in answer]

            monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", fetch)
            monkeypatch.setattr(config, "GREENHOUSE_BOARDS", [
                {"token": token, "firm": firm, "company_type": "Big Tech"}
                for token, (firm, _answer) in answers.items()
            ])
            monkeypatch.setattr(main, "_today", lambda: self.today)
            path = tmp_path / "summary.md"
            path.write_text("")
            monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(path))
            for sent in (self.digests, self.alerts, self.announced):
                sent.clear()
            try:
                main.run()
            finally:
                self.summary = path.read_text()

    for name, _label, _boards in config.board_sources():
        monkeypatch.setattr(config, f"{name.upper()}_BOARDS", [])
    monkeypatch.setattr(config, "FORCE_PRUNE_FIRMS", frozenset())
    monkeypatch.setattr(config, "QUIET", False)
    monkeypatch.setattr(main, "BOARD_RETRY_DELAY_SECONDS", 0)
    run = Run()
    monkeypatch.setattr(main, "send_digest", lambda jobs, tracker_url: run.digests.append((list(jobs), tracker_url)))
    monkeypatch.setattr(main, "send_alerts", lambda jobs, tracker_url: run.alerts.append(list(jobs)))
    monkeypatch.setattr(main, "send_new_companies", lambda firms, **kwargs: run.announced.append((firms, kwargs)))
    return run


class _Then(list):
    """One answer for each time a board is asked."""


def _start(site, *jobs, companies=("Acme", "Beta", "Zeta")):
    site.fill(state(*jobs, *ALWAYS_OPEN, companies={firm: "Big Tech" for firm in companies}))


def _open(site, firm="Acme"):
    return {job_id for company, job_id in site.open_jobs if company == firm}


def test_a_run_saves_what_changed_then_tells_the_site_and_telegram(site, run):
    _start(site, _job("1"), _job("2"), _job("3"))
    renamed = _job("2", title="Senior Software Engineer")
    noise = _job("5", title="Account Executive")
    run.boards = {"Acme": [_job("1"), renamed, _job("4"), noise]}
    run()

    assert _open(site) == {"1", "2", "4"}
    assert [job["title"] for job in site.lists["jobs/pac"] if job["id"] == "2"] == ["Senior Software Engineer"]
    assert {job["id"] for job in site.lists["jobs/pac"]} == {"1", "2", "4", "here"}
    assert run.digests == [([_job("4")], "https://site.example.com/jobs")]
    assert run.alerts == [[_job("4")]]
    assert run.announced == []
    for line in (
        "Job scraper run: success", "Boards fetched: 2/2", "Jobs fetched: 6 (1 filtered as noise, 0 excluded",
        "- Added: 1\n- Updated: 1\n- Closed: 1\n- Open now: 5\n", "Blank in open jobs: salary 5, posted 5",
    ):
        assert line in run.summary
    order = [path for _method, path, _data in site.requests]
    assert order == ["jobs", "rest", "changes", "jobs/pac", "jobs/row"]


def test_the_same_postings_again_change_and_announce_nothing(site, run):
    _start(site, _job("1", day=datetime.date(2026, 9, 1)))
    run.boards = {"Acme": [_job("1")]}
    before = dict(site.jobs)
    run()
    assert site.jobs == before  # with the day it was first found
    assert run.digests == [([], "https://site.example.com/jobs")]


def test_every_provider_is_fetched_and_merged(site, run, monkeypatch):
    names = [name for name, _label, _boards in config.board_sources()]
    _start(site, companies=("Zeta", *names))
    run.boards = {}
    for name in names:
        if name == "greenhouse":
            continue  # `run` uses it for Zeta
        monkeypatch.setattr(config, f"{name.upper()}_BOARDS", [{"token": "t", "firm": name, "company_type": "Big Tech"}])
        monkeypatch.setattr(main.fetchers, f"fetch_{name}_jobs", lambda token, firm, company_type: [_job("1", firm=firm)])
    run()
    assert {firm for firm, _job_id in site.open_jobs} == {"Zeta", *names} - {"greenhouse"}


def test_a_job_wholly_in_an_excluded_country_is_left_out(site, run):
    _start(site)
    run.boards = {"Acme": [
        _job("1", location="Hanoi, Vietnam"),
        _job("2", location="Hanoi, Vietnam | Singapore"),
    ]}
    run()
    assert _open(site) == {"2"}
    assert "1 excluded by country" in run.summary


def test_a_posting_that_no_longer_belongs_closes_and_a_repeated_one_is_added_once(site, run):
    _start(site, _job("1"), _job("2"), _job("3"))
    run.boards = {"Acme": [
        _job("1"), _job("2", title="Recruiter"), _job("3", location="Hanoi, Vietnam"), _job("4"), _job("4"),
    ]}
    run()
    assert _open(site) == {"1", "4"}
    assert [job.job_id for job in run.digests[0][0]] == ["4"]


def test_a_failed_board_closes_nothing_and_the_others_carry_on(site, run):
    _start(site, _job("1"), _job("1", firm="Beta"))
    run.boards = {"Acme": RuntimeError("greenhouse down"), "Beta": [_job("2", firm="Beta")]}
    with pytest.raises(RuntimeError, match=r"failed board fetches: Acme \(greenhouse: RuntimeError: greenhouse down\)"):
        run()
    assert (_open(site), _open(site, "Beta")) == ({"1"}, {"2"})
    assert [job.job_id for job in run.digests[0][0]] == ["2"]
    assert "jobs/pac" in site.lists
    assert "Job scraper run: partial failure" in run.summary
    assert "Boards fetched: 2/3 -- failed: Acme" in run.summary
    assert "### Failed boards" in run.summary


def test_a_firm_with_one_failed_board_adds_jobs_but_closes_none(site, run):
    _start(site, _job("1"))
    run.boards = {"Acme": ([_job("2")], RuntimeError("first"), ValueError("second"))}
    with pytest.raises(RuntimeError, match=r"Acme \(greenhouse: RuntimeError: first; greenhouse: ValueError: second\)"):
        run()
    assert _open(site) == {"1", "2"}


def test_a_failed_board_is_tried_once_more(site, run):
    _start(site)
    run.boards = {"Acme": _Then([RuntimeError("a glitch"), [_job("1")]])}
    run()
    assert _open(site) == {"1"}


def test_a_partial_snapshot_adds_jobs_but_closes_none_and_is_not_a_failure(site, run):
    _start(site, _job("1"))
    run.boards = {"Acme": PartialSnapshot("duplicate id: 3", [_job("2")])}
    run()
    assert _open(site) == {"1", "2"}
    assert "Job scraper run: success" in run.summary
    assert "Boards fetched: 1/2 -- partial: Acme" in run.summary
    assert "- Acme: greenhouse: PartialSnapshot: duplicate id: 3" in run.summary


def test_an_empty_board_is_held_until_forced(site, run, monkeypatch):
    _start(site, _job("1"), _job("2"))
    run.boards = {"Acme": []}
    with pytest.raises(RuntimeError, match=r"held back: Acme \(board returned 0 postings; would close all 2 open"):
        run()
    assert _open(site) == {"1", "2"}
    assert "- Closed: 0 -- held back for: Acme" in run.summary
    assert "### Held back" in run.summary

    monkeypatch.setattr(config, "FORCE_PRUNE_FIRMS", frozenset({"Acme"}))
    run()
    assert (_open(site), site.holds) == (set(), [])


def test_a_drop_is_released_on_its_third_day(site, run):
    _start(site, *(_job(str(n)) for n in range(12)))
    # The held firm's new posting waits too, or a retry would raise the count it's judged by.
    run.boards = {"Acme": [_job("0"), _job("1"), _job("new")]}
    for day, runs in ((0, 2), (1, 1)):
        run.today = THURSDAY + datetime.timedelta(days=day)
        for _ in range(runs):
            with pytest.raises(RuntimeError, match=rf"would close 10 of 12 open job\(s\); day {day + 1} of 3"):
                run()
            assert len(_open(site)) == 12
            assert run.digests[0][0] == []
    run.today = THURSDAY + datetime.timedelta(days=2)
    run()
    assert (_open(site), site.holds) == ({"0", "1", "new"}, [])
    assert "### Released automatically" in run.summary
    assert "the same jobs were missing on 3 days since 2026-12-31" in run.summary


def test_a_firm_that_is_no_longer_configured_closes_when_named(site, run, monkeypatch):
    _start(site, _job("1", firm="Gone"), _job("2", firm="Gone"))
    run()
    assert _open(site, "Gone") == {"1", "2"}
    monkeypatch.setattr(config, "FORCE_PRUNE_FIRMS", frozenset({"Gone"}))
    run()
    assert _open(site, "Gone") == set()


def test_a_new_company_is_announced_once_and_one_that_left_is_remembered(site, run):
    _start(site, companies=("Zeta", "Gone"))
    run.boards = {"Acme": [_job("1")]}
    run()
    assert run.announced == [({"Acme": "Big Tech"}, {"tracker_url": "https://site.example.com/jobs", "total_firms": 2})]
    assert site.companies == {"Zeta": "Big Tech", "Gone": "Big Tech", "Acme": "Big Tech"}
    run()
    assert run.announced == []


def test_a_company_whose_type_changed_is_saved_but_not_announced(site, run):
    _start(site)
    site.companies["Zeta"] = "Bank"
    run()
    assert (site.companies["Zeta"], run.announced) == ("Big Tech", [])


def test_a_quiet_run_saves_new_jobs_without_announcing_them(site, run, monkeypatch):
    _start(site)
    run.boards = {"Acme": [_job("1")]}
    monkeypatch.setattr(config, "QUIET", True)
    run()
    assert (_open(site), run.digests, run.alerts) == ({"1"}, [], [])
    assert {job["id"] for job in site.lists["jobs/pac"]} == {"1", "here"}


def test_an_empty_database_is_only_filled_by_a_quiet_run(site, run, monkeypatch):
    run.boards = {"Acme": [_job("1")]}
    with pytest.raises(RuntimeError, match="no open jobs"):
        run()
    assert site.jobs == {}
    monkeypatch.setattr(config, "QUIET", True)
    run()
    assert _open(site) == {"1"}
    assert run.announced == []  # every company is new here, which isn't news
    assert site.companies.keys() == {"Acme", "Zeta"}


def test_nothing_is_fetched_without_the_site(site, run, monkeypatch):
    monkeypatch.setattr(main, "_fetch_boards", lambda: pytest.fail("fetched"))
    site.failures["jobs"] = [SiteResponse({"error": "Only the job scraper can use this."}, 401)]
    with pytest.raises(RuntimeError, match="HTTP 401"):
        run()
    monkeypatch.setattr(config, "JOBS_KEY", "")
    with pytest.raises(ValueError, match="JOBS_KEY"):
        run()


def test_jobs_that_were_not_saved_are_not_announced(site, run):
    _start(site)
    run.boards = {"Acme": [_job("1")]}
    site.failures["changes"] = [SiteResponse({"error": "Nothing was saved"}, 400)]
    with pytest.raises(RuntimeError, match="Nothing was saved"):
        run()
    assert (run.digests, site.lists) == ([], {})
    run()  # the next run finds them again
    assert [job.job_id for job in run.digests[0][0]] == ["1"]


def test_a_list_the_site_refuses_ends_red_after_the_messages(site, run):
    _start(site)
    run.boards = {"Acme": [_job("1")]}
    site.failures["jobs/pac"] = [SiteResponse({}, 400)]
    with pytest.raises(RuntimeError, match="site or backup not updated: the site didn't take the PAC list: HTTP 400"):
        run()
    assert _open(site) == {"1"}
    assert [job.job_id for job in run.digests[0][0]] == ["1"]


def test_what_cannot_be_fetched_again_is_backed_up_on_sundays(site, run):
    _start(site, _job("1"))
    run.boards = {"Acme": [_job("1"), _job("2")]}
    run()
    assert site.backups == {}
    run.today = datetime.date(2027, 1, 3)
    run.boards = {"Acme": [_job("1"), _job("2"), _job("3")]}
    run()
    [(day, backup)] = site.backups.items()
    assert day == "2027-01-03"
    assert {(job_id, found) for _firm, job_id, found in backup["found"]} == {
        ("1", "2026-12-31"), ("2", "2026-12-31"), ("3", "2027-01-03"),
        ("here", "2026-12-31"), ("elsewhere", "2026-12-31"),
    }
    assert ["Acme", "Big Tech"] in backup["companies"]


def test_the_summary_lists_places_and_titles_the_rules_do_not_know(site, run):
    _start(site)
    run.boards = {"Acme": [_job("1"), _job("2", location="Japan-Osaka"), _job("3", title="Sales Engineer")]}
    run()
    assert "| Japan-Osaka | 1 | Acme | PAC: Japan |" in run.summary
    assert "| Sales Engineer | 1 | 1 | Sales Engineer (Acme) |" in run.summary
