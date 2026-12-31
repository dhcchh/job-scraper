"""Tests for what a run changes in the database."""

import dataclasses
import datetime

import pytest

from jobscraper.store import changes as store_changes
from jobscraper.store.changes import changed_fields, plan_changes
from tests.store.helpers import TODAY, job, state

EARLIER = datetime.date(2026, 12, 1)


def _plan(before, fetched, firms=("Acme",), today=TODAY, **kwargs):
    return plan_changes(before, fetched, set(firms), today, **kwargs)


def test_the_same_postings_again_change_nothing():
    jobs = [job(str(i), day=EARLIER) for i in range(3)]
    plan = _plan(state(*jobs), [dataclasses.replace(j, scraped_date=TODAY) for j in jobs])
    assert (plan.added, plan.updated, plan.closed, plan.holds) == ([], [], [], {})


def test_new_changed_and_missing_postings():
    before = state(job("1", day=EARLIER), job("2", day=EARLIER), job("3", day=EARLIER))
    plan = _plan(before, [job("1"), job("2", title="Senior Data Engineer"), job("4")])
    assert [j.id for j in plan.added] == ["4"]
    assert [(j.id, j.title, j.found) for j in plan.updated] == [("2", "Senior Data Engineer", "2026-12-01")]
    assert plan.closed == [("Acme", "3")]
    assert changed_fields(plan, before) == {"title": 1}

    after = plan.applied_to(before)
    assert {key[1]: j.found for key, j in after.jobs.items()} == {"1": "2026-12-01", "2": "2026-12-01", "4": "2026-12-31"}


def test_a_firm_that_failed_or_answered_partly_closes_nothing():
    before = state(job("1"), job("2"), job("1", firm="Zeta"))
    # Acme's postings are from a partial answer: they still update and add.
    plan = _plan(before, [job("1", title="Data Platform Engineer"), job("9")], firms=())
    assert plan.closed == []
    assert ([j.id for j in plan.added], [j.id for j in plan.updated]) == (["9"], ["1"])


def test_a_posting_that_no_longer_belongs_is_closed_and_a_repeated_one_added_once():
    before = state(job("1"), job("2"), job("3"))
    fetched = [job("1"), job("2", title="Recruiter", tags=()), job("3", location="Hanoi, Vietnam"), job("4"), job("4")]
    plan = _plan(before, fetched)
    assert sorted(plan.closed) == [("Acme", "2"), ("Acme", "3")]
    assert [j.id for j in plan.added] == ["4"]


def test_a_sudden_drop_is_held_for_three_days_and_then_released():
    before = state(*(job(str(i)) for i in range(20)), job("1", firm="Zeta"), job("2", firm="Zeta"))
    fetched = [job("0", title="Senior Data Engineer"), job("new"), job("1", firm="Zeta")]
    for day in (0, 1):
        plan = _plan(before, fetched, ("Acme", "Zeta"), TODAY + datetime.timedelta(days=day))
        assert plan.held_back.keys() == {"Acme"}
        assert (plan.added, plan.updated, plan.closed) == ([], [], [("Zeta", "2")])  # other firms carry on
        assert plan.holds["Acme"].days_held == day + 1
        before = dataclasses.replace(before, holds=plan.holds)
    plan = _plan(before, fetched, ("Acme", "Zeta"), TODAY + datetime.timedelta(days=2))
    assert plan.released.keys() == {"Acme"}
    assert (len(plan.closed), plan.holds) == (20, {})  # 19 of Acme's and one of Zeta's


def test_an_empty_board_is_held_until_forced():
    before = state(job("1"), job("2"))
    assert _plan(before, []).held_back.keys() == {"Acme"}
    forced = _plan(before, [], forced={"Acme"})
    assert (len(forced.closed), forced.held_back) == (2, {})


def test_a_hold_is_kept_when_its_firm_was_not_fetched():
    before = state(*(job(str(i)) for i in range(20)))
    held = dataclasses.replace(before, holds=_plan(before, [job("0")]).holds)
    assert _plan(held, [], firms=()).holds == held.holds


def test_an_empty_database_or_too_many_changes_stop_the_run(monkeypatch):
    with pytest.raises(RuntimeError, match="copy the sheet"):
        _plan(state(), [job()])
    monkeypatch.setattr(store_changes, "MAX_CHANGED_JOBS", 2)
    _plan(state(job("0")), [job("0"), job("1"), job("2")])
    with pytest.raises(RuntimeError, match="3 jobs would change"):
        _plan(state(job("0")), [job("0"), job("1"), job("2"), job("3")])
