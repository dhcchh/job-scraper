"""Tests for sheets.prune_holds using fake sheet objects."""

import datetime
import json
from collections import Counter

from jobscraper.sheets import prune_holds
from jobscraper.sheets.prune_holds import HEADER, Hold, HoldsTab, review_holds
from jobscraper.sheets.writer import PrunePlan

DAY_1 = datetime.date(2026, 12, 8)
DAY_2 = datetime.date(2026, 12, 9)
DAY_3 = datetime.date(2026, 12, 10)


def _plan(firm, closed_ids, tracked):
    """One tab where `firm` tracks `tracked` rows and `closed_ids` are gone."""
    return PrunePlan(
        "SWE/DE - PAC",
        {firm: list(range(1, len(closed_ids) + 1))},
        Counter({firm: tracked}),
        frozenset(),
        {firm: frozenset(closed_ids)},
    )


def _review(previous, closed_ids, today, *, firm="Gemini", tracked=12, fetched=40):
    reason = f"would prune {len(closed_ids)} of {tracked} tracked row(s)"
    return review_holds(
        previous,
        {firm: reason},
        [_plan(firm, closed_ids, tracked)],
        {firm: fetched},
        evaluated={firm},
        today=today,
    )


GONE = [f"g{n}" for n in range(10)]


def test_a_partial_drop_is_held_on_its_first_day():
    review = _review({}, GONE, DAY_1)

    assert review.released == {}
    assert review.held_back == {
        "Gemini": "would prune 10 of 12 tracked row(s); day 1 of 3 before "
        "automatic release"
    }
    assert review.holds == {"Gemini": Hold("Gemini", DAY_1, DAY_1, 1, frozenset(GONE))}


def test_a_partial_drop_is_released_on_its_third_day():
    day_1 = _review({}, GONE, DAY_1)
    day_2 = _review(day_1.holds, GONE, DAY_2)
    # A posting closing in the meantime doesn't restart the count.
    day_3 = _review(day_2.holds, [*GONE, "g10"], DAY_3)

    assert day_2.held_back["Gemini"].endswith("day 2 of 3 before automatic release")
    assert day_3.held_back == {}
    assert day_3.released == {
        "Gemini": "would prune 11 of 12 tracked row(s); the same rows were "
        "missing on 3 days since 2026-12-08"
    }
    assert day_3.holds == {}  # its rows are pruned this run


def test_several_runs_in_one_day_count_as_one_day():
    review = _review({}, GONE, DAY_1)
    for _ in range(3):
        review = _review(review.holds, GONE, DAY_1)

    assert review.released == {}
    assert review.holds["Gemini"].days_held == 1


def test_a_hold_starts_again_when_a_missing_row_comes_back():
    day_1 = _review({}, GONE, DAY_1)
    day_2 = _review(day_1.holds, GONE[1:], DAY_2)

    assert day_2.holds["Gemini"] == Hold(
        "Gemini", DAY_2, DAY_2, 1, frozenset(GONE[1:])
    )


def test_a_hold_whose_ids_were_not_stored_starts_again():
    unknown = {"Gemini": Hold("Gemini", DAY_1, DAY_2, 2, None)}

    review = _review(unknown, GONE, DAY_3)

    assert review.released == {}
    assert review.holds["Gemini"].days_held == 1


def test_an_empty_feed_is_never_released():
    # Spotify's 0 postings on 2026-12-11 was a pause.
    review = _review({}, GONE, DAY_1, tracked=10, fetched=0)
    for today in (DAY_2, DAY_3, DAY_3 + datetime.timedelta(days=30)):
        review = _review(review.holds, GONE, today, tracked=10, fetched=0)

    assert review.released == {}
    assert review.held_back == {
        "Gemini": "would prune 10 of 10 tracked row(s); held since 2026-12-08"
    }


def test_a_feed_that_would_lose_every_row_is_never_released():
    # Every ID changing at once is what a provider migration looks like.
    review = _review({}, GONE, DAY_1, tracked=10, fetched=25)
    for today in (DAY_2, DAY_3):
        review = _review(review.holds, GONE, today, tracked=10, fetched=25)

    assert review.released == {}
    assert review.holds["Gemini"].days_held == 3


def test_a_hold_counts_closed_rows_across_tabs():
    plans = [_plan("Gemini", GONE[:5], 6), _plan("Gemini", GONE[5:], 6)]
    previous = {"Gemini": Hold("Gemini", DAY_1, DAY_2, 2, frozenset(GONE))}

    review = review_holds(
        previous, {"Gemini": "reason"}, plans, {"Gemini": 40}, {"Gemini"}, DAY_3
    )

    assert set(review.released) == {"Gemini"}


def test_holds_of_firms_this_run_did_not_evaluate_are_kept_unchanged():
    kraken = Hold("Kraken", DAY_1, DAY_1, 1, frozenset({"k1"}))
    gemini = Hold("Gemini", DAY_1, DAY_1, 1, frozenset({"g1"}))

    # Kraken's board failed, or ONLY_FIRMS left it out; Gemini recovered.
    review = review_holds(
        {"Kraken": kraken, "Gemini": gemini}, {}, [], {}, evaluated={"Gemini"},
        today=DAY_2,
    )

    assert review.holds == {"Kraken": kraken}


class _FakeWorksheet:
    def __init__(self, title, rows=(), row_count=100):
        self.title = title
        self.rows = [list(row) for row in rows]
        self.row_count = row_count
        self.hidden = False
        self.updates = []

    def get_all_values(self):
        return [list(row) for row in self.rows]

    def hide(self):
        self.hidden = True

    def add_rows(self, count):
        self.row_count += count

    def update(self, range_name=None, values=None, value_input_option=None):
        assert range_name == "A1"
        assert len(values) <= self.row_count
        self.updates.append((values, value_input_option))
        self.rows = [list(row) for row in values]


class _FakeSpreadsheet:
    def __init__(self, worksheets=()):
        self._worksheets = list(worksheets)

    def worksheets(self):
        return self._worksheets

    def add_worksheet(self, title, rows, cols):
        worksheet = _FakeWorksheet(title, row_count=rows)
        self._worksheets.append(worksheet)
        return worksheet


def test_holds_round_trip_through_a_new_hidden_tab():
    spreadsheet = _FakeSpreadsheet([_FakeWorksheet("SWE/DE - PAC")])
    holds = {
        "Kraken": Hold("Kraken", DAY_1, DAY_2, 2, frozenset({"=1+1", "0042"})),
        "Gemini": Hold("Gemini", DAY_2, DAY_2, 1, frozenset({"g1"})),
    }

    prune_holds.save_holds(spreadsheet, prune_holds.load_holds(spreadsheet), holds)

    tab = spreadsheet.worksheets()[-1]
    assert tab.title == "Prune holds"
    assert tab.hidden
    [(values, value_input_option)] = tab.updates
    assert value_input_option == "RAW"  # job IDs stay literal text
    assert values == [
        HEADER,
        ["Gemini", "2026-12-09", "2026-12-09", "1", '["g1"]'],
        ["Kraken", "2026-12-08", "2026-12-09", "2", '["0042", "=1+1"]'],
    ]
    assert prune_holds.load_holds(spreadsheet).holds == holds


def test_save_blanks_the_rows_of_holds_that_ended():
    tab = _FakeWorksheet("Prune holds", [
        HEADER,
        ["Gemini", "2026-12-08", "2026-12-08", "1", '["g1"]'],
        ["Kraken", "2026-12-08", "2026-12-08", "1", '["k1"]'],
    ])
    spreadsheet = _FakeSpreadsheet([tab])
    loaded = prune_holds.load_holds(spreadsheet)

    prune_holds.save_holds(spreadsheet, loaded, {"Kraken": loaded.holds["Kraken"]})

    assert tab.rows == [
        HEADER,
        ["Kraken", "2026-12-08", "2026-12-08", "1", '["k1"]'],
        [""] * len(HEADER),
    ]


def test_save_skips_the_write_when_nothing_changed():
    tab = _FakeWorksheet("Prune holds", [
        HEADER, ["Gemini", "2026-12-08", "2026-12-08", "1", '["g1"]'],
    ])
    spreadsheet = _FakeSpreadsheet([tab])
    loaded = prune_holds.load_holds(spreadsheet)

    prune_holds.save_holds(spreadsheet, loaded, dict(loaded.holds))
    prune_holds.save_holds(_FakeSpreadsheet(), HoldsTab(None, {}), {})

    assert tab.updates == []


def test_save_grows_the_tab_when_it_is_too_short():
    tab = _FakeWorksheet("Prune holds", [HEADER], row_count=1)
    spreadsheet = _FakeSpreadsheet([tab])
    holds = {f"Firm {n}": Hold(f"Firm {n}", DAY_1, DAY_1, 1, frozenset({"1"})) for n in range(3)}

    prune_holds.save_holds(spreadsheet, prune_holds.load_holds(spreadsheet), holds)

    assert tab.row_count == 4
    assert len(tab.rows) == 4


def test_load_skips_an_unreadable_row_and_keeps_the_rest(caplog):
    tab = _FakeWorksheet("Prune holds", [
        HEADER,
        ["Gemini", "2026-12-08", "2026-12-09", "two", '["g1"]'],
        ["", "", "", "", ""],
        ["Kraken", "2026-12-08", "2026-12-08", "1", '["k1"]'],
        ["Spotify", "2026-12-08", "2026-12-08", "1", "not json"],
    ])

    holds = prune_holds.load_holds(_FakeSpreadsheet([tab])).holds

    assert list(holds) == ["Kraken"]
    assert "row 2 is unreadable" in caplog.text
    assert "row 5 is unreadable" in caplog.text


def test_load_ignores_a_tab_with_another_header():
    tab = _FakeWorksheet("Prune holds", [["firm", "days"], ["Gemini", "2"]])

    loaded = prune_holds.load_holds(_FakeSpreadsheet([tab]))

    assert loaded.holds == {}
    assert loaded.rows_used == 2


def test_too_many_missing_ids_are_stored_as_unknown(monkeypatch, caplog):
    monkeypatch.setattr(prune_holds, "_MAX_CELL_CHARS", 20)
    spreadsheet = _FakeSpreadsheet()
    ids = frozenset(str(n) for n in range(10))
    assert len(json.dumps(sorted(ids))) > 20

    prune_holds.save_holds(
        spreadsheet, HoldsTab(None, {}), {"Amazon": Hold("Amazon", DAY_1, DAY_1, 1, ids)}
    )

    assert prune_holds.load_holds(spreadsheet).holds["Amazon"].missing_job_ids is None
    assert "can't be released automatically" in caplog.text
