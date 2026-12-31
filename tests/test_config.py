"""Tests for config using fake integrations."""

import pytest

from jobscraper import config
from jobscraper.config import _optional_int, _optional_set


def test_optional_int_parses_a_set_value(monkeypatch):
    monkeypatch.setenv("SOME_INT", "42")
    assert _optional_int("SOME_INT") == 42


def test_optional_int_none_when_unset(monkeypatch):
    monkeypatch.delenv("SOME_INT", raising=False)
    assert _optional_int("SOME_INT") is None


def test_optional_int_none_when_blank(monkeypatch):
    # A GitHub Actions secret that doesn't exist still shows up as "" in the
    # workflow's env block, not simply absent -- must not raise on int("").
    monkeypatch.setenv("SOME_INT", "")
    assert _optional_int("SOME_INT") is None


def test_optional_set_splits_and_trims(monkeypatch):
    monkeypatch.setenv("SOME_SET", " Acme, Beta Capital ,,")
    assert _optional_set("SOME_SET") == frozenset({"Acme", "Beta Capital"})


def test_optional_set_empty_when_unset(monkeypatch):
    monkeypatch.delenv("SOME_SET", raising=False)
    assert _optional_set("SOME_SET") == frozenset()


def test_only_commands_that_use_the_site_need_its_settings(monkeypatch):
    monkeypatch.setattr(config, "JOBS_URL", "")
    monkeypatch.setattr(config, "JOBS_KEY", "")
    with pytest.raises(ValueError, match="Missing required settings: JOBS_URL, JOBS_KEY"):
        config.require_site()


def test_members_are_sent_to_the_jobs_page(monkeypatch):
    monkeypatch.setattr(config, "JOBS_URL", "https://site.test")
    assert config.tracker_url() == "https://site.test/jobs"
