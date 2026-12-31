"""Tests for copying the sheet and comparing it with the database."""

import dataclasses
import datetime

import pytest

from jobscraper.models import FIELDS, hyperlink_formula
from jobscraper.routing import JOB_TABS
from jobscraper.sheets import supported_companies
from jobscraper.sheets.prune_holds import HEADER, TAB_NAME
from jobscraper.store import client, sheet
from tests.store.helpers import job, state


class _Worksheet:
    def __init__(self, title, rows):
        self.title, self.rows = title, rows

    def get_all_values(self):
        return [["Apply" if cell.startswith("=HYPERLINK") else cell for cell in row] for row in self.rows]

    def get(self, _range, **_kwargs):
        return [[row[FIELDS.index("url")]] for row in self.rows[1:]]


class _Spreadsheet:
    def __init__(self, tabs):
        self.tabs = {title: _Worksheet(title, rows) for title, rows in tabs.items()}

    def worksheet(self, name):
        return self.tabs[name]

    def worksheets(self):
        return list(self.tabs.values())


def _row(job_id, **values):
    row = dict.fromkeys(FIELDS, "") | {
        "board": "Acme", "job_id": job_id, "title": "Data Engineer", "location": "Singapore",
        "seniority": "Senior", "company_type": "Fintech", "scraped_date": "2026-12-01",
        "url": hyperlink_formula(f"https://jobs.example.com/{job_id}"),
    }
    return [(row | values)[field] for field in FIELDS]


def _sheet(**tabs):
    return _Spreadsheet({
        **{tab: [list(FIELDS)] for tab in JOB_TABS},
        TAB_NAME: [HEADER, ["Acme", "2026-12-30", "2026-12-31", "2", '["7"]']],
        supported_companies.TAB_NAME: [["Fintech", "Bank"], ["Acme", "Gone Bank"]],
        **{tab: [list(FIELDS), *rows] for tab, rows in tabs.items()},
    })


def test_reads_jobs_holds_and_companies(monkeypatch):
    monkeypatch.setattr(sheet.config, "company_type_by_firm", lambda: {"Acme": "Payments"})
    read = sheet.read_sheet(_sheet(**{
        "SWE/DE - PAC": [_row("1"), [""] * len(FIELDS), _row("1", title="Old")],
        # A title that today's rules would drop.
        "DA/BI - RoW": [_row("2", title="Office Manager")],
    }))
    first, second = (read.jobs[("Acme", job_id)] for job_id in "12")
    assert len(read.jobs) == 2
    assert (first.key, first.title, first.level, first.found) == (("Acme", "1"), "Data Engineer", "Senior", "2026-12-01")
    assert (first.url, first.tags) == ("https://jobs.example.com/1", "data-engineering")
    assert (second.id, second.tags) == ("2", "data-analysis")
    assert read.holds["Acme"].missing_job_ids == {"7"}
    assert read.companies == {"Acme": "Payments", "Gone Bank": "Bank"}


@pytest.mark.parametrize("tab", [[], [list(FIELDS)[:-1]]])
def test_a_tab_without_its_columns_stops_the_copy(tab):
    broken = _sheet()
    broken.tabs["SWE/DE - PAC"].rows = tab
    with pytest.raises(RuntimeError, match="SWE/DE - PAC"):
        sheet.read_sheet(broken)


def test_a_row_without_a_first_seen_day_stops_the_copy():
    with pytest.raises(RuntimeError, match="row 2"):
        sheet.read_sheet(_sheet(**{"SWE/DE - PAC": [_row("1", scraped_date="")]}))


def test_compare_separates_problems_from_expected_updates():
    before = state(job("1"), job("2"), job("3"), companies={"Acme": "Fintech"})
    assert sheet.compare(before, before) == sheet.Comparison({}, {}, 3)

    earlier = datetime.date(2026, 12, 1)
    after = state(job("1", title="Data  Engineer "), job("2", title="Changed", tags=("bi",)), job("3", day=earlier), job("4"))
    comparison = sheet.compare(before, after)
    assert comparison.changed_fields == {"title": 1}
    assert comparison.problems == {
        "Open jobs only in the database": ["Acme 4"],
        "Different first-seen day": ["Acme 3"],
        "Different announced companies": ["Acme"],
    }
    assert "**Different first-seen day: 1.** Acme 3" in sheet.comparison_markdown(comparison)


def test_compare_reports_a_difference_as_a_warning_and_skips_without_the_site(monkeypatch, capsys):
    monkeypatch.setattr(sheet, "get_spreadsheet", lambda read_only: None)
    monkeypatch.setattr(sheet, "read_sheet", lambda spreadsheet: state(job("1")))
    monkeypatch.setattr(client, "read_state", lambda: state(job("1"), job("2")))
    assert sheet.run_compare() is True
    assert capsys.readouterr().out == ""

    monkeypatch.setattr(client, "is_configured", lambda: True)
    assert sheet.run_compare() is True
    assert "::warning::The database and the sheet differ: Open jobs only in the database: 1" in capsys.readouterr().out


def test_copy_checks_every_value_and_refuses_a_filled_database(monkeypatch):
    source = state(job("1"), job("2"))
    database = [state()]
    monkeypatch.setattr(sheet, "get_spreadsheet", lambda read_only: None)
    monkeypatch.setattr(sheet, "read_sheet", lambda spreadsheet: source)
    monkeypatch.setattr(client, "read_state", lambda: database[0])
    monkeypatch.setattr(client, "save_state", lambda new: database.__setitem__(0, new) or 2)
    assert sheet.run_copy() is True
    with pytest.raises(RuntimeError, match="already has jobs"):
        sheet.run_copy()

    database[0] = state()
    wrong = dataclasses.replace(source, jobs=state(job("1")).jobs)
    monkeypatch.setattr(client, "save_state", lambda new: database.__setitem__(0, wrong) or 1)
    assert sheet.run_copy() is False
