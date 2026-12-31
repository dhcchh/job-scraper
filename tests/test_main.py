"""Tests for main using fake integrations."""

import datetime
from collections import Counter

import pytest

from jobscraper import main
from jobscraper.models import Job
from jobscraper.sheets import prune_holds
from jobscraper.sheets.writer import PrunePlan
from jobscraper.store.changes import Changes
from jobscraper.store.records import State
from jobscraper.store.update import Update


def _job(firm, job_id, title="Software Engineer", location="Remote"):
    return Job(firm, job_id, title, "Eng", location, "https://x", "", datetime.date(2026, 9, 12))


class _FakeSpreadsheet:
    title = "Test Sheet"
    url = "https://docs.google.com/spreadsheets/d/test-sheet-id"


def _patch_sheet_functions(monkeypatch, prune_calls, append_calls=None):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(main, "BOARD_RETRY_DELAY_SECONDS", 0)
    monkeypatch.setattr(main, "get_spreadsheet", lambda: _FakeSpreadsheet())
    monkeypatch.setattr(main, "get_worksheet", lambda spreadsheet, name: name)
    # Empty by default so a test that only cares about Greenhouse behavior
    # doesn't also fetch the real, committed company_toml/lever_boards.toml
    # / company_toml/ashby_boards.toml / company_toml/smartrecruiters_boards.toml
    # / company_toml/eightfold_boards.toml
    # / company_toml/recruitee_boards.toml / company_toml/amazon_boards.toml
    # / company_toml/apple_boards.toml / company_toml/tiktok_boards.toml
    # / company_toml/bytedance_boards.toml
    # / company_toml/eightfold_pcsx_boards.toml
    # / company_toml/oracle_recruiting_boards.toml
    # / company_toml/shopee_boards.toml
    # over the network -- a test exercising one of those loops overrides it
    # itself.
    monkeypatch.setattr(main.config, "LEVER_BOARDS", [])
    monkeypatch.setattr(main.config, "ASHBY_BOARDS", [])
    monkeypatch.setattr(main.config, "SMARTRECRUITERS_BOARDS", [])
    monkeypatch.setattr(main.config, "EIGHTFOLD_BOARDS", [])
    monkeypatch.setattr(main.config, "RECRUITEE_BOARDS", [])
    monkeypatch.setattr(main.config, "AMAZON_BOARDS", [])
    monkeypatch.setattr(main.config, "APPLE_BOARDS", [])
    monkeypatch.setattr(main.config, "TIKTOK_BOARDS", [])
    monkeypatch.setattr(main.config, "BYTEDANCE_BOARDS", [])
    monkeypatch.setattr(main.config, "EIGHTFOLD_PCSX_BOARDS", [])
    monkeypatch.setattr(main.config, "ORACLE_RECRUITING_BOARDS", [])
    monkeypatch.setattr(main.config, "SHOPEE_BOARDS", [])
    # main.run() always syncs the supported-company tab before fetching jobs.
    # Keep orchestration tests isolated from gspread and Telegram unless a
    # test explicitly replaces this mock to inspect the call.
    monkeypatch.setattr(main, "sync_and_announce", lambda spreadsheet: None)
    # No-op by default. A test that wants to inspect
    # what main.run() passed send_digest overrides this itself, after
    # calling _patch_sheet_functions.
    monkeypatch.setattr(main, "send_digest", lambda new_jobs, tracker_url: None)
    monkeypatch.setattr(main, "send_alerts", lambda jobs, spreadsheet_url: None)
    # No holds tab by default, so every hold is on its first day. A test of
    # holds across runs replaces both.
    monkeypatch.setattr(
        main.prune_holds, "load_holds", lambda spreadsheet: prune_holds.HoldsTab(None, {})
    )
    monkeypatch.setattr(
        main.prune_holds, "save_holds", lambda spreadsheet, tab, holds: None
    )

    def fake_append_jobs(worksheet, jobs, existing_keys=None):
        if append_calls is not None:
            append_calls.append((worksheet, jobs))
        return jobs  # simulate every job as newly appended

    def fake_plan_prune(worksheet, jobs, fetched_boards):
        prune_calls.append(fetched_boards)
        return PrunePlan(worksheet, {}, Counter(), frozenset())

    monkeypatch.setattr(main, "append_jobs", fake_append_jobs)
    monkeypatch.setattr(main, "plan_prune", fake_plan_prune)
    monkeypatch.setattr(main, "apply_prune", lambda plan, held_back: 0)
    monkeypatch.setattr(main.config, "FORCE_PRUNE_FIRMS", frozenset())


def test_run_syncs_supported_companies_before_fetching_jobs(monkeypatch):
    spreadsheet = _FakeSpreadsheet()
    events = []
    monkeypatch.setattr(
        main.config,
        "GREENHOUSE_BOARDS",
        [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}],
    )

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)
    monkeypatch.setattr(main, "get_spreadsheet", lambda: spreadsheet)
    monkeypatch.setattr(
        main,
        "sync_and_announce",
        lambda synced_spreadsheet: events.append(("sync", synced_spreadsheet)),
    )
    monkeypatch.setattr(
        main.fetchers,
        "fetch_greenhouse_jobs",
        lambda token, firm, company_type: events.append(("fetch", firm)) or [],
    )

    main.run()

    assert events == [("sync", spreadsheet), ("fetch", "Acme")]


def test_run_fails_after_updating_succeeded_boards(monkeypatch):
    boards = [
        {"token": "good", "firm": "GoodCo", "company_type": "Big Tech"},
        {"token": "bad", "firm": "BadCo", "company_type": "Big Tech"},
    ]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)

    good_job = _job("GoodCo", "1")

    def fake_fetch_greenhouse_jobs(token, firm, company_type):
        if firm == "BadCo":
            raise RuntimeError("greenhouse down")
        return [good_job]

    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", fake_fetch_greenhouse_jobs)

    prune_calls: list[set[str]] = []
    append_calls: list[tuple] = []
    _patch_sheet_functions(monkeypatch, prune_calls, append_calls)

    with pytest.raises(
        RuntimeError,
        match=r"failed board fetches: BadCo \(greenhouse: RuntimeError: greenhouse down\)",
    ):
        main.run()

    assert prune_calls  # ran for every category
    assert all(fetched_boards == {"GoodCo"} for fetched_boards in prune_calls)

    # good_job's location ("Remote") isn't a PAC country -- lands in RoW.
    swe_jobs = next(
        jobs for worksheet, jobs in append_calls if worksheet == "SWE/DE - RoW"
    )
    assert swe_jobs == [good_job]


def test_run_routes_jobs_to_category_and_region_tabs(monkeypatch):
    boards = [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)

    pac_job = _job("Acme", "1", location="Singapore")
    row_job = _job("Acme", "2", location="London, United Kingdom")

    monkeypatch.setattr(
        main.fetchers, "fetch_greenhouse_jobs", lambda token, firm, company_type: [pac_job, row_job]
    )

    prune_calls: list[set[str]] = []
    append_calls: list[tuple] = []
    _patch_sheet_functions(monkeypatch, prune_calls, append_calls)

    main.run()

    pac_jobs = next(
        jobs for worksheet, jobs in append_calls if worksheet == "SWE/DE - PAC"
    )
    row_jobs = next(
        jobs for worksheet, jobs in append_calls if worksheet == "SWE/DE - RoW"
    )
    assert pac_jobs == [pac_job]
    assert row_jobs == [row_job]


def test_run_drops_a_job_wholly_in_an_excluded_country(monkeypatch):
    boards = [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)

    excluded_job = _job("Acme", "1", location="Hanoi, Vietnam")
    kept_job = _job("Acme", "2", location="Singapore")

    monkeypatch.setattr(
        main.fetchers,
        "fetch_greenhouse_jobs",
        lambda token, firm, company_type: [excluded_job, kept_job],
    )

    prune_calls: list[set[str]] = []
    append_calls: list[tuple] = []
    _patch_sheet_functions(monkeypatch, prune_calls, append_calls)

    main.run()

    all_appended = [job for _worksheet, jobs in append_calls for job in jobs]
    assert excluded_job not in all_appended
    assert kept_job in all_appended


def test_run_keeps_a_multi_location_job_pairing_an_excluded_country_with_pac(
    monkeypatch,
):
    boards = [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)

    # Vietnam alone would be excluded, but Singapore is a real, keepable
    # office on this same posting -- PAC-wins precedence, not dropped.
    mixed_job = _job("Acme", "1", location="Hanoi, Vietnam | Singapore")

    monkeypatch.setattr(
        main.fetchers, "fetch_greenhouse_jobs", lambda token, firm, company_type: [mixed_job]
    )

    prune_calls: list[set[str]] = []
    append_calls: list[tuple] = []
    _patch_sheet_functions(monkeypatch, prune_calls, append_calls)

    main.run()

    pac_jobs = next(
        jobs for worksheet, jobs in append_calls if worksheet == "SWE/DE - PAC"
    )
    assert pac_jobs == [mixed_job]


def test_run_fetches_and_merges_lever_boards_alongside_greenhouse(monkeypatch):
    monkeypatch.setattr(
        main.config,
        "GREENHOUSE_BOARDS",
        [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}],
    )

    gh_job = _job("Acme", "1", location="Singapore")
    lever_job = _job("Palantir", "2", location="London, United Kingdom")

    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda token, firm, company_type: [gh_job])
    monkeypatch.setattr(
        main.fetchers, "fetch_lever_jobs", lambda token, firm, company_type: [lever_job]
    )

    prune_calls: list[set[str]] = []
    append_calls: list[tuple] = []
    _patch_sheet_functions(monkeypatch, prune_calls, append_calls)
    # Override _patch_sheet_functions' empty-by-default LEVER_BOARDS -- this
    # test specifically exercises the Lever loop.
    monkeypatch.setattr(
        main.config,
        "LEVER_BOARDS",
        [{"token": "palantir", "firm": "Palantir", "company_type": "Data/Cloud Infrastructure"}],
    )

    main.run()

    assert all(fetched_boards == {"Acme", "Palantir"} for fetched_boards in prune_calls)
    pac_jobs = next(
        jobs for worksheet, jobs in append_calls if worksheet == "SWE/DE - PAC"
    )
    row_jobs = next(
        jobs for worksheet, jobs in append_calls if worksheet == "SWE/DE - RoW"
    )
    assert pac_jobs == [gh_job]
    assert row_jobs == [lever_job]


def test_run_fetches_and_merges_ashby_boards_alongside_greenhouse(monkeypatch):
    monkeypatch.setattr(
        main.config,
        "GREENHOUSE_BOARDS",
        [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}],
    )

    gh_job = _job("Acme", "1", location="Singapore")
    ashby_job = _job("OpenAI", "2", location="London, United Kingdom")

    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda token, firm, company_type: [gh_job])
    monkeypatch.setattr(
        main.fetchers, "fetch_ashby_jobs", lambda token, firm, company_type: [ashby_job]
    )

    prune_calls: list[set[str]] = []
    append_calls: list[tuple] = []
    _patch_sheet_functions(monkeypatch, prune_calls, append_calls)
    # Override _patch_sheet_functions' empty-by-default ASHBY_BOARDS -- this
    # test specifically exercises the Ashby loop.
    monkeypatch.setattr(
        main.config,
        "ASHBY_BOARDS",
        [{"token": "openai", "firm": "OpenAI", "company_type": "AI Lab"}],
    )

    main.run()

    assert all(fetched_boards == {"Acme", "OpenAI"} for fetched_boards in prune_calls)
    pac_jobs = next(
        jobs for worksheet, jobs in append_calls if worksheet == "SWE/DE - PAC"
    )
    row_jobs = next(
        jobs for worksheet, jobs in append_calls if worksheet == "SWE/DE - RoW"
    )
    assert pac_jobs == [gh_job]
    assert row_jobs == [ashby_job]


def test_run_fetches_and_merges_smartrecruiters_boards_alongside_greenhouse(
    monkeypatch,
):
    monkeypatch.setattr(
        main.config,
        "GREENHOUSE_BOARDS",
        [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}],
    )

    gh_job = _job("Acme", "1", location="Singapore")
    sr_job = _job("Grab", "2", location="London, United Kingdom")

    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda token, firm, company_type: [gh_job])
    monkeypatch.setattr(
        main.fetchers, "fetch_smartrecruiters_jobs", lambda token, firm, company_type: [sr_job]
    )

    prune_calls: list[set[str]] = []
    append_calls: list[tuple] = []
    _patch_sheet_functions(monkeypatch, prune_calls, append_calls)
    # Override _patch_sheet_functions' empty-by-default SMARTRECRUITERS_BOARDS
    # -- this test specifically exercises the SmartRecruiters loop.
    monkeypatch.setattr(
        main.config,
        "SMARTRECRUITERS_BOARDS",
        [{"token": "Grab", "firm": "Grab", "company_type": "Consumer/Marketplace"}],
    )

    main.run()

    assert all(fetched_boards == {"Acme", "Grab"} for fetched_boards in prune_calls)
    pac_jobs = next(
        jobs for worksheet, jobs in append_calls if worksheet == "SWE/DE - PAC"
    )
    row_jobs = next(
        jobs for worksheet, jobs in append_calls if worksheet == "SWE/DE - RoW"
    )
    assert pac_jobs == [gh_job]
    assert row_jobs == [sr_job]


def test_run_treats_a_failed_smartrecruiters_board_like_a_failed_greenhouse_board(
    monkeypatch,
):
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", [])

    def fake_fetch_smartrecruiters_jobs(token, firm, company_type):
        raise RuntimeError("smartrecruiters down")

    monkeypatch.setattr(main.fetchers, "fetch_smartrecruiters_jobs", fake_fetch_smartrecruiters_jobs)

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)
    # Override _patch_sheet_functions' empty-by-default SMARTRECRUITERS_BOARDS
    # -- this test specifically exercises the SmartRecruiters loop's failure
    # handling.
    monkeypatch.setattr(
        main.config,
        "SMARTRECRUITERS_BOARDS",
        [{"token": "bad", "firm": "BadCo", "company_type": "Big Tech"}],
    )

    with pytest.raises(RuntimeError, match="BadCo"):
        main.run()

    assert prune_calls
    assert all(fetched_boards == set() for fetched_boards in prune_calls)


def test_run_fetches_and_merges_eightfold_boards_alongside_greenhouse(monkeypatch):
    monkeypatch.setattr(
        main.config,
        "GREENHOUSE_BOARDS",
        [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}],
    )

    gh_job = _job("Acme", "1", location="Singapore")
    ef_job = _job("Millennium", "2", location="London, United Kingdom")

    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda token, firm, company_type: [gh_job])
    monkeypatch.setattr(
        main.fetchers, "fetch_eightfold_jobs", lambda token, firm, company_type: [ef_job]
    )

    prune_calls: list[set[str]] = []
    append_calls: list[tuple] = []
    _patch_sheet_functions(monkeypatch, prune_calls, append_calls)
    # Override _patch_sheet_functions' empty-by-default EIGHTFOLD_BOARDS --
    # this test specifically exercises the Eightfold loop.
    monkeypatch.setattr(
        main.config,
        "EIGHTFOLD_BOARDS",
        [{"token": "mlp", "firm": "Millennium", "company_type": "Prop Trading/Hedge Fund"}],
    )

    main.run()

    assert all(fetched_boards == {"Acme", "Millennium"} for fetched_boards in prune_calls)
    pac_jobs = next(
        jobs for worksheet, jobs in append_calls if worksheet == "SWE/DE - PAC"
    )
    row_jobs = next(
        jobs for worksheet, jobs in append_calls if worksheet == "SWE/DE - RoW"
    )
    assert pac_jobs == [gh_job]
    assert row_jobs == [ef_job]


def test_run_treats_a_failed_eightfold_board_like_a_failed_greenhouse_board(monkeypatch):
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", [])

    def fake_fetch_eightfold_jobs(token, firm, company_type):
        raise RuntimeError("eightfold down")

    monkeypatch.setattr(main.fetchers, "fetch_eightfold_jobs", fake_fetch_eightfold_jobs)

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)
    # Override _patch_sheet_functions' empty-by-default EIGHTFOLD_BOARDS --
    # this test specifically exercises the Eightfold loop's failure handling.
    monkeypatch.setattr(
        main.config,
        "EIGHTFOLD_BOARDS",
        [{"token": "bad", "firm": "BadCo", "company_type": "Big Tech"}],
    )

    with pytest.raises(RuntimeError, match="BadCo"):
        main.run()

    assert prune_calls
    assert all(fetched_boards == set() for fetched_boards in prune_calls)


def test_run_treats_a_failed_ashby_board_like_a_failed_greenhouse_board(monkeypatch):
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", [])

    def fake_fetch_ashby_jobs(token, firm, company_type):
        raise RuntimeError("ashby down")

    monkeypatch.setattr(main.fetchers, "fetch_ashby_jobs", fake_fetch_ashby_jobs)

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)
    # Override _patch_sheet_functions' empty-by-default ASHBY_BOARDS -- this
    # test specifically exercises the Ashby loop's failure handling.
    monkeypatch.setattr(
        main.config,
        "ASHBY_BOARDS",
        [{"token": "bad", "firm": "BadCo", "company_type": "Big Tech"}],
    )

    with pytest.raises(RuntimeError, match="BadCo"):
        main.run()

    assert prune_calls
    assert all(fetched_boards == set() for fetched_boards in prune_calls)


def test_run_treats_a_failed_lever_board_like_a_failed_greenhouse_board(monkeypatch):
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", [])

    def fake_fetch_lever_jobs(token, firm, company_type):
        raise RuntimeError("lever down")

    monkeypatch.setattr(main.fetchers, "fetch_lever_jobs", fake_fetch_lever_jobs)

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)
    # Override _patch_sheet_functions' empty-by-default LEVER_BOARDS -- this
    # test specifically exercises the Lever loop's failure handling.
    monkeypatch.setattr(
        main.config,
        "LEVER_BOARDS",
        [{"token": "bad", "firm": "BadCo", "company_type": "Big Tech"}],
    )

    with pytest.raises(RuntimeError, match="BadCo"):
        main.run()

    assert prune_calls
    assert all(fetched_boards == set() for fetched_boards in prune_calls)


def test_run_excludes_firm_from_prune_if_any_of_its_boards_failed(monkeypatch):
    """A firm can have several board tokens -- if only one fails,
    the firm as a whole must still be excluded from fetched_boards, or the
    failed token's still-open postings would look closed and get pruned."""
    boards = [
        {"token": "optiver1", "firm": "Optiver", "company_type": "Prop Trading/Hedge Fund"},
        {"token": "optiver2", "firm": "Optiver", "company_type": "Prop Trading/Hedge Fund"},
    ]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)

    def fake_fetch_greenhouse_jobs(token, firm, company_type):
        if token == "optiver2":
            raise RuntimeError("greenhouse down")
        return [_job("Optiver", "1")]

    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", fake_fetch_greenhouse_jobs)

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)

    with pytest.raises(RuntimeError, match="Optiver"):
        main.run()

    assert prune_calls
    assert all(fetched_boards == set() for fetched_boards in prune_calls)


def test_run_completes_when_every_board_fails(monkeypatch):
    boards = [{"token": "bad", "firm": "BadCo", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)

    def fake_fetch_greenhouse_jobs(token, firm, company_type):
        raise RuntimeError("greenhouse down")

    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", fake_fetch_greenhouse_jobs)

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)

    with pytest.raises(RuntimeError, match="BadCo"):
        main.run()

    assert prune_calls
    assert all(fetched_boards == set() for fetched_boards in prune_calls)


def _patch_stale_rows(monkeypatch, firm, row_count):
    """Give `firm` row_count tracked rows on one tab, none of them still open,
    and capture what apply_prune was told to hold back."""

    def fake_plan_prune(worksheet, jobs, fetched_boards):
        if worksheet != "SWE/DE - RoW" or firm not in fetched_boards:
            return PrunePlan(worksheet, {}, Counter(), frozenset())
        return PrunePlan(
            worksheet,
            {firm: list(range(1, row_count + 1))},
            Counter({firm: row_count}),
            frozenset(),
        )

    apply_calls = []

    def fake_apply_prune(plan, held_back):
        apply_calls.append((plan.worksheet, dict(held_back)))
        return sum(
            len(rows) for board, rows in plan.closed_rows.items() if board not in held_back
        )

    monkeypatch.setattr(main, "plan_prune", fake_plan_prune)
    monkeypatch.setattr(main, "apply_prune", fake_apply_prune)
    return apply_calls


def test_run_holds_back_prune_for_a_board_that_returned_nothing(monkeypatch, tmp_path):
    boards = [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)
    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda token, firm, company_type: [])

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)
    apply_calls = _patch_stale_rows(monkeypatch, "Acme", 12)
    monkeypatch.setattr(main, "_today", lambda: datetime.date(2026, 12, 8))
    summary_path = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_path))

    with pytest.raises(
        RuntimeError,
        match=r"prune held back for: Acme \(board returned 0 postings; "
        r"would prune all 12 tracked row\(s\); held since 2026-12-08\)",
    ):
        main.run()

    assert apply_calls  # every tab still gets its (possibly empty) prune
    assert all("Acme" in held_back for _worksheet, held_back in apply_calls)
    content = summary_path.read_text()
    assert "Job scraper run: partial failure" in content
    assert "Pruned: 0 closed posting(s) -- held back for: Acme" in content
    assert (
        "- Acme: board returned 0 postings; would prune all 12 tracked row(s)"
        in content
    )


def test_run_prunes_a_held_back_firm_when_forced(monkeypatch):
    boards = [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)
    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda token, firm, company_type: [])

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)
    apply_calls = _patch_stale_rows(monkeypatch, "Acme", 12)
    monkeypatch.setattr(main.config, "FORCE_PRUNE_FIRMS", frozenset({"Acme"}))

    main.run()  # no held-back prune left to fail on

    assert all(held_back == {} for _worksheet, held_back in apply_calls)


def test_run_logs_spreadsheet_identity_at_startup(monkeypatch, caplog):
    # Guards against a GOOGLE_SHEET_ID that's drifted between .env and the
    # CI secret -- the log line is the only way such a mismatch becomes
    # visible.
    boards = [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)
    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda token, firm, company_type: [])

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)

    with caplog.at_level("INFO"):
        main.run()

    assert _FakeSpreadsheet.title in caplog.text
    assert _FakeSpreadsheet.url in caplog.text


def test_run_writes_job_summary_when_github_step_summary_is_set(monkeypatch, tmp_path):
    boards = [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)
    job = _job("Acme", "1", location="Singapore")
    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda token, firm, company_type: [job])

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)

    summary_path = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_path))

    main.run()

    content = summary_path.read_text()
    assert "Job scraper run: success" in content
    assert _FakeSpreadsheet.title in content
    assert "Boards fetched: 1/1" in content
    assert "SWE/DE - PAC" in content  # job's Singapore location -> PAC tab


def test_run_reports_unplaced_locations_and_titles_in_summary(monkeypatch, tmp_path):
    boards = [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)
    jobs = [
        _job("Acme", "1", location="Japan-Osaka"),  # routed, country unreadable
        _job("Acme", "2", title="Sales Engineer"),  # noise
        _job("Acme", "3", title="Account Executive"),  # noise, no watched word
    ]
    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda token, firm, company_type: jobs)

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)
    summary_path = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_path))

    main.run()

    content = summary_path.read_text()
    assert "| Japan-Osaka | 1 | Acme | PAC: Japan |" in content
    assert "| Sales Engineer | 1 | 1 | Sales Engineer (Acme) |" in content
    assert "Account Executive" not in content


def test_run_writes_partial_summary_before_failing(monkeypatch, tmp_path):
    boards = [
        {"token": "good", "firm": "GoodCo", "company_type": "Big Tech"},
        {"token": "bad", "firm": "BadCo", "company_type": "Big Tech"},
    ]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)

    def fake_fetch_greenhouse_jobs(token, firm, company_type):
        if token == "bad":
            raise RuntimeError("greenhouse down")
        return [_job("GoodCo", "1", location="Singapore")]

    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", fake_fetch_greenhouse_jobs)
    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)

    summary_path = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_path))

    with pytest.raises(RuntimeError, match="BadCo"):
        main.run()

    content = summary_path.read_text()
    assert "Job scraper run: partial failure" in content
    assert "Boards fetched: 1/2 -- failed: BadCo" in content
    assert "### Failed boards" in content
    assert "- BadCo: greenhouse: RuntimeError: greenhouse down" in content


def test_run_retries_a_failed_board_before_giving_up_on_it(monkeypatch):
    boards = [{"token": "flaky", "firm": "Flaky", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)
    calls = []

    def fake_fetch_greenhouse_jobs(token, firm, company_type):
        calls.append(firm)
        if len(calls) == 1:
            raise RuntimeError("duplicate id: 1")
        return [_job("Flaky", "1")]

    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", fake_fetch_greenhouse_jobs)
    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)

    main.run()  # the retry succeeded, so nothing is left to fail on

    assert calls == ["Flaky", "Flaky"]
    assert all(fetched_boards == {"Flaky"} for fetched_boards in prune_calls)


def test_run_names_every_failed_token_of_a_firm(monkeypatch):
    boards = [
        {"token": "one", "firm": "Optiver", "company_type": "Prop Trading"},
        {"token": "two", "firm": "Optiver", "company_type": "Prop Trading"},
    ]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)

    def fake_fetch_greenhouse_jobs(token, firm, company_type):
        raise RuntimeError(f"{token} down")

    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", fake_fetch_greenhouse_jobs)
    _patch_sheet_functions(monkeypatch, [])

    with pytest.raises(RuntimeError) as excinfo:
        main.run()

    assert "RuntimeError: one down" in str(excinfo.value)
    assert "RuntimeError: two down" in str(excinfo.value)


def test_run_skips_job_summary_without_github_step_summary(monkeypatch):
    boards = [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)
    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda token, firm, company_type: [])

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)

    main.run()  # GITHUB_STEP_SUMMARY unset -- must not raise or write anywhere


def test_build_summary_markdown_reports_failure_and_per_tab_counts():
    markdown = main._build_summary_markdown(
        spreadsheet_title="Test Sheet",
        spreadsheet_url="https://example.com/sheet",
        succeeded_entries=1,
        failed_firms={"BadCo": "eightfold: IncompleteBoardResponse: duplicate id: 42"},
        total_boards=2,
        total_jobs=10,
        noise_count=3,
        excluded_count=2,
        tab_stats={"SWE/DE - PAC": (2, 1, 0), "SWE/DE - RoW": (5, 4, 1)},
    )

    assert "## Job scraper run: partial failure" in markdown
    assert "[Test Sheet](https://example.com/sheet)" in markdown
    assert "Boards fetched: 1/2 -- failed: BadCo" in markdown
    assert "### Failed boards" in markdown
    assert "- BadCo: eightfold: IncompleteBoardResponse: duplicate id: 42" in markdown
    assert "Jobs fetched: 10 (3 filtered as noise, 2 excluded by country)" in markdown
    assert "Appended: 5 new row(s)" in markdown
    assert "Pruned: 1 closed posting(s)" in markdown
    assert "| SWE/DE - PAC | 2 | 1 | 0 |" in markdown
    assert "| SWE/DE - RoW | 5 | 4 | 1 |" in markdown


def test_build_summary_markdown_lists_held_back_prunes():
    markdown = main._build_summary_markdown(
        spreadsheet_title="Test Sheet",
        spreadsheet_url="https://example.com/sheet",
        succeeded_entries=1,
        failed_firms={},
        total_boards=1,
        total_jobs=1,
        noise_count=0,
        excluded_count=0,
        tab_stats={"SWE/DE - PAC": (1, 0, 0)},
        held_back={"GoodCo": "would prune 9 of 10 tracked row(s)"},
    )

    assert "## Job scraper run: partial failure" in markdown
    assert "Pruned: 0 closed posting(s) -- held back for: GoodCo" in markdown
    assert "### Prune held back" in markdown
    assert "`force_prune_firms`" in markdown
    assert "- GoodCo: would prune 9 of 10 tracked row(s)" in markdown


def test_build_summary_markdown_reports_success_when_nothing_failed():
    markdown = main._build_summary_markdown(
        spreadsheet_title="Test Sheet",
        spreadsheet_url="https://example.com/sheet",
        succeeded_entries=1,
        failed_firms={},
        total_boards=1,
        total_jobs=1,
        noise_count=0,
        excluded_count=0,
        tab_stats={},
    )

    assert "## Job scraper run: success" in markdown
    assert "Boards fetched: 1/1" in markdown
    assert "-- failed" not in markdown


def test_run_sends_telegram_digest_with_newly_appended_pac_jobs(monkeypatch):
    boards = [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)

    da_bi_job = _job("Acme", "1", title="Data Analyst", location="Singapore")
    # A real SWE/DE posting, but RoW -- must NOT show up in the digest, which
    # is PAC-only (see telegram.py).
    swe_row_job = _job(
        "Acme", "2", title="Software Engineer", location="London, United Kingdom"
    )
    monkeypatch.setattr(
        main.fetchers,
        "fetch_greenhouse_jobs",
        lambda token, firm, company_type: [da_bi_job, swe_row_job],
    )

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)

    digest_calls = []
    monkeypatch.setattr(
        main,
        "send_digest",
        lambda new_jobs, tracker_url: digest_calls.append(new_jobs),
    )

    main.run()

    (new_jobs,) = digest_calls
    assert new_jobs == [da_bi_job]


def test_run_passes_every_new_pac_row_to_send_alerts(monkeypatch):
    # A data-engineering title can land on any category's tab ("ML Data
    # Engineer" goes to DS/ML/Algos), so alerts see all new PAC rows.
    boards = [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)
    ml_de = _job("Acme", "1", title="ML Data Engineer", location="Singapore")
    swe_de = _job("Acme", "2", title="Data Engineer", location="Hong Kong")
    row_de = _job("Acme", "3", title="Data Engineer", location="London, United Kingdom")
    monkeypatch.setattr(
        main.fetchers,
        "fetch_greenhouse_jobs",
        lambda token, firm, company_type: [ml_de, swe_de, row_de],
    )
    _patch_sheet_functions(monkeypatch, [])
    alert_calls = []
    monkeypatch.setattr(
        main, "send_alerts", lambda jobs, spreadsheet_url: alert_calls.append(jobs)
    )

    main.run()

    (jobs,) = alert_calls
    assert sorted(job.job_id for job in jobs) == ["1", "2"]


def test_run_excludes_deliberately_excluded_countries_from_pac_digest(monkeypatch):
    # Regression test: Vietnam (and the other Southeast Asian countries in
    # classify_region._EXCLUDED_COUNTRIES) previously counted as PAC, so
    # postings from Grab/WorldQuant/etc. in Hanoi/Ho Chi Minh City/Kuala
    # Lumpur/... were showing up in the PAC-only Telegram digest.
    boards = [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)

    vietnam_job = _job(
        "Acme", "1", title="Software Engineer", location="Hanoi, Vietnam"
    )
    malaysia_job = _job(
        "Acme", "2", title="Software Engineer", location="Kuala Lumpur, Malaysia"
    )
    monkeypatch.setattr(
        main.fetchers,
        "fetch_greenhouse_jobs",
        lambda token, firm, company_type: [vietnam_job, malaysia_job],
    )

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)

    digest_calls = []
    monkeypatch.setattr(
        main,
        "send_digest",
        lambda new_jobs, tracker_url: digest_calls.append(new_jobs),
    )

    main.run()

    (new_jobs,) = digest_calls
    assert new_jobs == []


def test_run_sends_telegram_digest_even_on_partial_failure(monkeypatch):
    # The digest must still report what a successful board actually
    # appended, even though the run as a whole fails and raises below --
    # see main.run()'s comment on why send_digest isn't gated on
    # failed_firms.
    boards = [
        {"token": "good", "firm": "GoodCo", "company_type": "Big Tech"},
        {"token": "bad", "firm": "BadCo", "company_type": "Big Tech"},
    ]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)

    good_job = _job("GoodCo", "1", title="Data Analyst", location="Singapore")

    def fake_fetch_greenhouse_jobs(token, firm, company_type):
        if firm == "BadCo":
            raise RuntimeError("greenhouse down")
        return [good_job]

    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", fake_fetch_greenhouse_jobs)

    prune_calls: list[set[str]] = []
    _patch_sheet_functions(monkeypatch, prune_calls)

    digest_calls = []
    monkeypatch.setattr(
        main,
        "send_digest",
        lambda new_jobs, tracker_url: digest_calls.append(new_jobs),
    )

    with pytest.raises(RuntimeError, match="BadCo"):
        main.run()

    (new_jobs,) = digest_calls
    assert new_jobs == [good_job]


def test_repeated_held_back_runs_do_not_append_replacement_ids(monkeypatch):
    from jobscraper.models import FIELDS
    from jobscraper.sheets import writer

    class Worksheet:
        def __init__(self, title, jobs=()):
            self.title = title
            self.rows = [list(FIELDS)] + [job.to_row() for job in jobs]

        def get_all_values(self):
            return self.rows

        def append_rows(self, rows, **kwargs):
            self.rows.extend(rows)

    _patch_sheet_functions(monkeypatch, [])
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", [
        {"token": "acme", "firm": "Acme", "company_type": "Tech"}
    ])
    old = [_job("Acme", f"old-{i}", title="Software Engineer", location="Singapore") for i in range(6)]
    new = [_job("Acme", f"new-{i}", title="Software Engineer", location="Singapore") for i in range(6)]
    worksheets = {tab: Worksheet(tab) for tab in main.JOB_TABS}
    worksheets["SWE/DE - PAC"] = Worksheet("SWE/DE - PAC", old)
    monkeypatch.setattr(main, "get_worksheet", lambda _, name: worksheets[name])
    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda *a: new)
    monkeypatch.setattr(main, "append_jobs", writer.append_jobs)
    monkeypatch.setattr(main, "plan_prune", writer.plan_prune)
    monkeypatch.setattr(main, "apply_prune", writer.apply_prune)

    for _ in range(2):
        with pytest.raises(RuntimeError, match="prune held back for: Acme"):
            main.run()
        assert worksheets["SWE/DE - PAC"].rows == [list(FIELDS)] + [job.to_row() for job in old]


def test_summary_counts_each_successful_token_for_the_same_firm(monkeypatch):
    _patch_sheet_functions(monkeypatch, [])
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", [
        {"token": token, "firm": "Acme", "company_type": "Tech"} for token in ("one", "two")
    ])
    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda *a: [])
    summaries = []
    monkeypatch.setattr(main, "write_step_summary", summaries.append)
    main.run()
    assert "Boards fetched: 2/2" in summaries[0]


def test_failed_board_preserves_existing_rows_while_other_firms_continue(monkeypatch):
    from jobscraper.models import FIELDS
    from jobscraper.sheets import writer

    class Worksheet:
        def __init__(self, title, jobs=()):
            self.title = title
            self.rows = [list(FIELDS)] + [job.to_row() for job in jobs]

        def get_all_values(self):
            return self.rows

        def append_rows(self, rows, **kwargs):
            self.rows.extend(rows)

    _patch_sheet_functions(monkeypatch, [])
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", [
        {"token": "good", "firm": "GoodCo", "company_type": "Big Tech"},
    ])
    monkeypatch.setattr(main.config, "LEVER_BOARDS", [
        {"token": "blocked", "firm": "BlockedCo", "company_type": "Prop Trading/Hedge Fund"},
    ])
    old = _job("BlockedCo", "software-engineer", location="Singapore")
    new = _job("GoodCo", "new", location="Singapore")
    worksheets = {tab: Worksheet(tab) for tab in main.JOB_TABS}
    worksheets["SWE/DE - PAC"] = Worksheet("SWE/DE - PAC", [old])
    monkeypatch.setattr(main, "get_worksheet", lambda _, name: worksheets[name])
    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda *a: [new])

    def blocked(*args):
        raise RuntimeError("board unavailable")

    monkeypatch.setattr(main.fetchers, "fetch_lever_jobs", blocked)
    monkeypatch.setattr(main, "append_jobs", writer.append_jobs)
    monkeypatch.setattr(main, "plan_prune", writer.plan_prune)
    monkeypatch.setattr(main, "apply_prune", writer.apply_prune)

    with pytest.raises(RuntimeError, match="failed board fetches: BlockedCo"):
        main.run()
    assert worksheets["SWE/DE - PAC"].rows == [list(FIELDS), old.to_row(), new.to_row()]


def test_run_rereads_only_the_tabs_that_got_appends(monkeypatch):
    boards = [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)
    monkeypatch.setattr(
        main.fetchers,
        "fetch_greenhouse_jobs",
        lambda token, firm, company_type: [_job("Acme", "1", location="Singapore")],
    )
    _patch_sheet_functions(monkeypatch, [])
    planned = []

    def fake_plan_prune(worksheet, jobs, fetched_boards):
        planned.append(worksheet)
        return PrunePlan(worksheet, {}, Counter(), frozenset())

    monkeypatch.setattr(main, "plan_prune", fake_plan_prune)

    main.run()

    expected = Counter(main.JOB_TABS)
    expected["SWE/DE - PAC"] += 1  # its append may have moved rows
    assert Counter(planned) == expected


def test_run_appends_a_partial_snapshot_but_prunes_none_of_its_firm(
    monkeypatch, tmp_path
):
    from jobscraper.job_boards.common.jobs import PartialSnapshot

    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", [
        {"token": "acme", "firm": "Acme", "company_type": "Big Tech"},
    ])
    prune_calls: list[set[str]] = []
    append_calls: list = []
    _patch_sheet_functions(monkeypatch, prune_calls, append_calls)
    monkeypatch.setattr(main.config, "EIGHTFOLD_BOARDS", [
        {"token": "mlp", "firm": "Millennium", "company_type": "Prop Trading/Hedge Fund"},
    ])
    kept = _job("Millennium", "1", location="Singapore")

    def partial(*args):
        raise PartialSnapshot("duplicate id: 2", [kept])

    monkeypatch.setattr(main.fetchers, "fetch_eightfold_jobs", partial)
    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda *a: [])
    summary_path = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_path))

    main.run()  # a partial snapshot doesn't fail the run

    assert ("SWE/DE - PAC", [kept]) in append_calls
    assert all(fetched == {"Acme"} for fetched in prune_calls)
    content = summary_path.read_text()
    assert "Job scraper run: success" in content
    assert "Boards fetched: 1/2 -- partial: Millennium" in content
    assert "### Partial snapshots" in content
    assert "- Millennium: eightfold: PartialSnapshot: duplicate id: 2" in content


def test_run_releases_a_partial_drop_on_its_third_day(monkeypatch, tmp_path):
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", [
        {"token": "gemini", "firm": "Gemini", "company_type": "Crypto"},
    ])
    still_open = [_job("Gemini", f"open-{n}") for n in range(2)]
    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda *a: still_open)
    _patch_sheet_functions(monkeypatch, [])
    gone = frozenset(f"gone-{n}" for n in range(10))

    def fake_plan_prune(worksheet, jobs, fetched_boards):
        if worksheet != "SWE/DE - RoW" or "Gemini" not in fetched_boards:
            return PrunePlan(worksheet, {}, Counter(), frozenset())
        return PrunePlan(
            worksheet,
            {"Gemini": list(range(1, 11))},
            Counter({"Gemini": 12}),
            frozenset(),
            {"Gemini": gone},
        )

    apply_calls = []

    def fake_apply_prune(plan, held_back):
        apply_calls.append(set(held_back))
        return sum(
            len(rows) for board, rows in plan.closed_rows.items() if board not in held_back
        )

    # The holds tab, kept between runs.
    stored = [prune_holds.HoldsTab(None, {})]
    monkeypatch.setattr(main, "plan_prune", fake_plan_prune)
    monkeypatch.setattr(main, "apply_prune", fake_apply_prune)
    monkeypatch.setattr(main.prune_holds, "load_holds", lambda spreadsheet: stored[-1])
    monkeypatch.setattr(
        main.prune_holds,
        "save_holds",
        lambda spreadsheet, tab, holds: stored.append(
            prune_holds.HoldsTab(None, dict(holds))
        ),
    )
    summary_path = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_path))

    for day, morning_and_evening in ((8, 2), (9, 1)):
        monkeypatch.setattr(main, "_today", lambda day=day: datetime.date(2026, 12, day))
        for _ in range(morning_and_evening):
            with pytest.raises(
                RuntimeError,
                match=rf"Gemini \(would prune 10 of 12 tracked row\(s\); day "
                rf"{day - 7} of 3 before automatic release\)",
            ):
                main.run()

    monkeypatch.setattr(main, "_today", lambda: datetime.date(2026, 12, 10))
    apply_calls.clear()
    main.run()

    assert all(held_back == set() for held_back in apply_calls)
    assert stored[-1].holds == {}
    content = summary_path.read_text()
    assert "Job scraper run: success" in content
    assert "Pruned: 10 closed posting(s)" in content
    assert "### Prune released automatically" in content
    assert (
        "- Gemini: would prune 10 of 12 tracked row(s); the same rows were "
        "missing on 3 days since 2026-12-08"
    ) in content


def test_run_updates_the_database_then_the_site_after_the_sheet(monkeypatch):
    boards = [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}]
    monkeypatch.setattr(main.config, "GREENHOUSE_BOARDS", boards)
    posting = _job("Acme", "1", location="Singapore")
    monkeypatch.setattr(main.fetchers, "fetch_greenhouse_jobs", lambda token, firm, company_type: [posting])
    prune_calls: list[set[str]] = []
    append_calls: list[tuple] = []
    _patch_sheet_functions(monkeypatch, prune_calls, append_calls)
    updates, published = [], []

    def update_store(jobs, firms, today):
        assert append_calls  # the sheet comes first
        updates.append((list(jobs), set(firms)))
        changes = Changes([], [], [], {}, {}, {})
        return Update(changes, State({("Acme", "1"): "a stored job"}, {}, {}))

    monkeypatch.setattr(main, "update_store", update_store)
    monkeypatch.setattr(main, "publish", lambda jobs: published.append(list(jobs)))
    main.run()
    assert updates == [([posting], {"Acme"})]
    assert published == [["a stored job"]]

    def fail(jobs, firms, today):
        raise RuntimeError("the site is down")

    monkeypatch.setattr(main, "update_store", fail)
    append_calls.clear()
    with pytest.raises(RuntimeError, match="database or site not updated: the site is down"):
        main.run()
    assert append_calls
    assert len(published) == 1  # nothing old is sent as if it were new
