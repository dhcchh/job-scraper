import datetime

import pytest

from jobscraper.models import (
    Job,
    normalize_job_id,
    normalize_date,
    strip_html,
)


def test_normalize_date():
    assert normalize_date("2026-09-09T05:54:53-04:00") == "2026-09-09"
    assert normalize_date("2026-06-01T00:00:00Z") == "2026-06-01"
    assert normalize_date("2026-09-12") == "2026-09-12"
    assert normalize_date(datetime.date(2026, 9, 12)) == "2026-09-12"
    assert normalize_date(datetime.datetime(2026, 9, 12, 14, 30)) == "2026-09-12"
    assert normalize_date("") == ""
    assert normalize_date(None) == ""


def test_strip_html_empty_is_empty_string():
    assert strip_html("") == ""


def test_strip_html_undoes_greenhouse_double_encoding():
    # Greenhouse's `content` field is HTML-entity-double-encoded -- the raw
    # JSON value literally contains "&lt;p&gt;", not "<p>" -- confirmed
    # against every board this project fetches.
    raw = "&lt;p&gt;Qube Research &amp;amp; Technologies is hiring.&lt;/p&gt;"
    assert strip_html(raw) == "Qube Research & Technologies is hiring."


def test_strip_html_converts_list_items_to_bullet_lines():
    raw = "<p>Responsibilities:</p><ul><li>Write code</li><li>Ship it</li></ul>"
    assert strip_html(raw) == "Responsibilities:\n\n- Write code\n- Ship it"


def test_strip_html_collapses_excess_blank_lines():
    raw = "<p>First.</p><p></p><p></p><p>Second.</p>"
    assert strip_html(raw) == "First.\n\nSecond."


@pytest.mark.parametrize("field", ["board", "job_id"])
@pytest.mark.parametrize("value", [None, "", "  ", "\t\n", "None", "null", 123, False])
def test_job_rejects_invalid_identity(field, value):
    values = dict(board="Acme", job_id="123", title="Engineer", department="",
                  location="", url="", updated_at="", scraped_date=datetime.date.today())
    values[field] = value
    with pytest.raises(ValueError, match=field):
        Job(**values)


@pytest.mark.parametrize("value", [None, "", " ", "None", "null", True, 1.2, [], {}])
def test_normalize_job_id_rejects_invalid_api_values(value):
    with pytest.raises(ValueError, match="job_id"):
        normalize_job_id(value)


@pytest.mark.parametrize("value, expected", [(123, "123"), (0, "0"), ("001", "001"), ("R-1", "R-1")])
def test_normalize_job_id_preserves_valid_ids(value, expected):
    assert normalize_job_id(value) == expected
