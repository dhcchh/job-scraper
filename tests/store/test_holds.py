"""Tests for the guard against sudden drops, and for holds across runs."""

import datetime

from jobscraper.store.holds import Hold, review_holds, sudden_drops

DAY_1 = datetime.date(2026, 12, 8)
DAY_2 = datetime.date(2026, 12, 9)
DAY_3 = datetime.date(2026, 12, 10)
GONE = [f"g{n}" for n in range(10)]


def test_a_firm_whose_board_returned_nothing_is_flagged():
    # Even for one job: a board with zero postings of any kind is far
    # likelier broken than empty.
    assert sudden_drops({"acme": {"1"}}, {"acme": 1}, {}) == {
        "acme": "board returned 0 postings; would close all 1 open job(s)"
    }


def test_losing_most_jobs_is_flagged_and_ordinary_closures_are_not():
    missing = {"acme": GONE[:6], "beta": GONE[:5], "gamma": GONE[:4]}
    # Exactly half of beta's go, and gamma's are all of them but under five.
    counts = {"acme": 10, "beta": 10, "gamma": 4, "delta": 3}
    assert sudden_drops(missing, counts, {firm: 40 for firm in counts}) == {
        "acme": "would close 6 of 10 open job(s)"
    }


def _review(previous, gone, today, *, before=12, fetched=40):
    counts, listed, missing = {"Gemini": before}, {"Gemini": fetched}, {"Gemini": set(gone)}
    drops = sudden_drops(missing, counts, listed)
    return review_holds(previous, drops, missing, counts, listed, {"Gemini"}, today)


def test_a_partial_drop_is_held_on_its_first_day():
    review = _review({}, GONE, DAY_1)
    assert review.released == {}
    assert review.held_back == {
        "Gemini": "would close 10 of 12 open job(s); day 1 of 3 before automatic release"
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
        "Gemini": "would close 11 of 12 open job(s); the same jobs were missing on 3 days since 2026-12-08"
    }
    assert day_3.holds == {}  # its jobs are closed this run


def test_several_runs_in_one_day_count_as_one_day():
    review = _review({}, GONE, DAY_1)
    for _ in range(3):
        review = _review(review.holds, GONE, DAY_1)
    assert review.released == {}
    assert review.holds["Gemini"].days_held == 1


def test_a_hold_starts_again_when_a_missing_job_comes_back():
    day_1 = _review({}, GONE, DAY_1)
    day_2 = _review(day_1.holds, GONE[1:], DAY_2)
    assert day_2.holds["Gemini"] == Hold("Gemini", DAY_2, DAY_2, 1, frozenset(GONE[1:]))


def test_an_empty_feed_is_never_released():
    # Spotify's 0 postings on 2026-12-11 was a pause.
    review = _review({}, GONE, DAY_1, before=10, fetched=0)
    for today in (DAY_2, DAY_3, DAY_3 + datetime.timedelta(days=30)):
        review = _review(review.holds, GONE, today, before=10, fetched=0)
    assert review.released == {}
    assert review.held_back == {
        "Gemini": "board returned 0 postings; would close all 10 open job(s); held since 2026-12-08"
    }


def test_a_feed_that_would_lose_every_job_is_never_released():
    # Every ID changing at once is what a provider migration looks like.
    review = _review({}, GONE, DAY_1, before=10, fetched=25)
    for today in (DAY_2, DAY_3):
        review = _review(review.holds, GONE, today, before=10, fetched=25)
    assert review.released == {}
    assert review.holds["Gemini"].days_held == 3


def test_a_hold_goes_when_its_firm_recovers_and_stays_when_it_was_not_checked():
    kraken = Hold("Kraken", DAY_1, DAY_1, 1, frozenset({"k1"}))
    gemini = Hold("Gemini", DAY_1, DAY_1, 1, frozenset({"g1"}))
    # Kraken's board failed, or ONLY_FIRMS left it out.
    review = review_holds({"Kraken": kraken, "Gemini": gemini}, {}, {}, {}, {}, {"Gemini"}, DAY_2)
    assert review.holds == {"Kraken": kraken}
