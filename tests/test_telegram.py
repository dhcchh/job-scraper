"""Tests for telegram using fake integrations."""

import datetime

import pytest

from jobscraper import telegram
from jobscraper.models import Job

_SHEET_URL = "https://docs.google.com/spreadsheets/d/test-sheet-id"


def _job(title, board="Acme", location="Singapore", url="https://example.com/1"):
    return Job(
        board, "1", title, "Eng", location, url, "", datetime.date(2026, 9, 12)
    )


def test_build_digest_text_is_none_when_every_category_is_empty():
    assert telegram.build_digest_text({}, _SHEET_URL) is None
    assert (
        telegram.build_digest_text(
            {"DA/BI": [], "SWE/DE": [], "DS/ML/Algos": []}, _SHEET_URL
        )
        is None
    )


def test_build_digest_text_includes_only_nonempty_categories_in_order():
    text = telegram.build_digest_text(
        {
            "SWE/DE": [_job("Software Engineer")],
            "DA/BI": [_job("Data Analyst")],
        },
        _SHEET_URL,
    )
    assert text is not None
    # DIGEST_CATEGORIES order, not insertion order.
    assert text.index("DA/BI") < text.index("SWE/DE")
    assert "DS/ML/Algos" not in text
    assert "2 new SG/HK role(s)" in text


def test_build_digest_text_lists_sre_devops_then_qt_qr_last():
    text = telegram.build_digest_text(
        {
            "QT/QR": [_job("Quant Trader")],
            "SRE/DevOps": [_job("Site Reliability Engineer")],
            "SWE/DE": [_job("Software Engineer")],
        },
        _SHEET_URL,
    )
    assert text is not None
    assert (
        text.index("<b>SWE/DE</b>")
        < text.index("<b>SRE/DevOps</b>")
        < text.index("<b>QT/QR</b>")
        < text.index("job tracker")
    )
    assert "3 new SG/HK role(s)" in text


def test_build_digest_text_leaves_out_categories_outside_the_digest():
    text = telegram.build_digest_text(
        {"Not A Category": [_job("Software Engineer")]}, _SHEET_URL
    )
    assert text is None


def test_build_digest_text_lists_each_posting_with_its_title_linked():
    text = telegram.build_digest_text(
        {
            "SWE/DE": [
                _job("Backend Engineer", board="Grab", url="https://grab.example/1"),
                _job("Frontend Engineer", board="Grab", url="https://grab.example/2"),
                _job("Support Engineer", board="Wise", location="Hong Kong"),
            ],
        },
        _SHEET_URL,
    )
    assert 'Grab · <a href="https://grab.example/1">Backend Engineer</a> (Singapore)' in text
    assert 'Grab · <a href="https://grab.example/2">Frontend Engineer</a> (Singapore)' in text
    assert "Wise · " in text and "Support Engineer</a> (Hong Kong)" in text
    # One shared "SWE/DE" header for all three postings, not repeated per line.
    assert text.count("SWE/DE") == 1


def test_build_digest_text_keeps_only_postings_with_a_sg_or_hk_office():
    text = telegram.build_digest_text(
        {
            "SWE/DE": [
                _job("Multi-office Engineer", location="Tokyo, Japan | Singapore"),
                _job("Tokyo Engineer", location="Tokyo, Japan"),
                _job("Jakarta Engineer", location="Jakarta, Indonesia"),
                _job("Unknown Engineer", location=""),
            ],
        },
        _SHEET_URL,
    )
    assert "1 new SG/HK role(s)" in text
    assert "Multi-office Engineer" in text
    assert "Tokyo Engineer" not in text
    assert "Jakarta Engineer" not in text
    assert "Unknown Engineer" not in text


def test_build_digest_text_is_none_when_no_posting_is_in_sg_or_hk():
    text = telegram.build_digest_text(
        {"DA/BI": [_job("Data Analyst", location="Sydney, Australia")]}, _SHEET_URL
    )
    assert text is None


def test_build_digest_text_shows_an_unlinked_title_when_the_url_is_blank():
    text = telegram.build_digest_text({"DA/BI": [_job("Data Analyst", url="")]}, _SHEET_URL)
    block = text.split("\n\n")[1]  # the DA/BI category block
    assert "Acme · Data Analyst (Singapore)" in block
    assert "<a " not in block


def test_build_digest_text_escapes_html_special_characters():
    text = telegram.build_digest_text(
        {
            "DA/BI": [
                _job(
                    "Data <Analyst>",
                    board="A&B <Co>",
                    location="R&D Centre, Singapore",
                    url='https://example.com/jobs?a=1&b="2"',
                )
            ]
        },
        _SHEET_URL,
    )
    assert "A&amp;B &lt;Co&gt;" in text
    assert "Data &lt;Analyst&gt;" in text
    assert "R&amp;D Centre, Singapore" in text
    assert 'href="https://example.com/jobs?a=1&amp;b=&quot;2&quot;"' in text
    assert "<Co>" not in text


def test_build_digest_text_ends_with_a_link_to_the_spreadsheet():
    text = telegram.build_digest_text({"DA/BI": [_job("Data Analyst")]}, _SHEET_URL)
    assert f'<a href="{_SHEET_URL}">' in text.split("\n\n")[-1]


def test_build_digest_text_escapes_quotes_in_the_sheet_url():
    url = 'https://example.com/sheet?x="y"'
    text = telegram.build_digest_text({"DA/BI": [_job("Data Analyst")]}, url)
    assert 'href="https://example.com/sheet?x=&quot;y&quot;"' in text


def test_chunk_returns_whole_text_when_under_limit():
    assert telegram._chunk("short text", limit=100) == ["short text"]


def test_chunk_splits_on_section_boundaries_without_breaking_a_section():
    text = "header\n\nsection one\nline\n\nsection two\nline"
    chunks = telegram._chunk(text, limit=20)
    assert len(chunks) > 1
    for chunk in chunks:
        assert len(chunk) <= 20
    # No section's lines got separated from each other.
    assert "section one\nline" in "\n\n".join(chunks)
    assert "section two\nline" in "\n\n".join(chunks)


def test_chunk_splits_a_single_oversized_section_line_by_line():
    text = "a" * 5 + "\n" + "b" * 5 + "\n" + "c" * 5
    chunks = telegram._chunk(text, limit=6)
    assert chunks == ["aaaaa", "bbbbb", "ccccc"]


def test_chunk_carries_a_section_header_into_every_continuation_chunk():
    """A section's first line (e.g. build_digest_text's "<b>Category</b>"
    header) must survive into every chunk the rest of that section gets
    split into -- otherwise a continuation chunk carries none of the
    context explaining what its lines are about."""
    lines = "\n".join(f"item {i}" for i in range(10))
    text = f"<b>Header</b>\n{lines}"
    chunks = telegram._chunk(text, limit=30)
    assert len(chunks) > 1
    for chunk in chunks:
        assert "<b>Header</b>" in chunk
        assert len(chunk) <= 30


def test_build_digest_text_and_chunk_keep_every_message_self_describing():
    """End-to-end reproduction of a busy category: enough postings that
    _chunk must split the category block line by line. Every resulting chunk of that block must still name the category,
    matching test_chunk_carries_a_section_header_into_every_continuation_chunk
    but through the real build_digest_text output."""
    jobs = [_job(f"Role {i}", board=f"Firm {i}") for i in range(50)]
    text = telegram.build_digest_text({"DA/BI": jobs}, _SHEET_URL)
    chunks = telegram._chunk(text, limit=200)
    assert len(chunks) > 1
    body_chunks = [c for c in chunks if "Firm" in c]
    assert len(body_chunks) > 1  # actually exercises the split, not a fluke
    for chunk in body_chunks:
        assert "DA/BI" in chunk


def test_chunk_splits_cleanly_at_section_boundaries_across_categories():
    """Several categories that are each individually small but together
    exceed the limit should split at the "\\n\\n" section boundaries between
    them, never falling into the line-by-line fallback -- each category's
    header and its lines should always land in the same chunk."""
    text = telegram.build_digest_text(
        {
            "DA/BI": [_job("Data Analyst", board="Acme", location="Singapore")],
            "DS/ML/Algos": [_job("Data Scientist", board="Beta", location="Singapore")],
            "SWE/DE": [_job("Engineer", board="Gamma", location="Hong Kong")],
        },
        _SHEET_URL,
    )
    chunks = telegram._chunk(text, limit=150)
    assert len(chunks) > 1
    for category, firm in [
        ("DA/BI", "Acme"),
        ("DS/ML/Algos", "Beta"),
        ("SWE/DE", "Gamma"),
    ]:
        matches = [c for c in chunks if category in c and firm in c]
        assert len(matches) == 1, f"{category}/{firm} should share exactly one chunk"


def test_send_digest_noop_when_not_configured(monkeypatch):
    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", None)
    monkeypatch.setattr(telegram.config, "TELEGRAM_CHAT_ID", 123)

    def fail(*args, **kwargs):
        raise AssertionError("must not call requests.post when unconfigured")

    monkeypatch.setattr(telegram.requests, "post", fail)
    telegram.send_digest(
        {"DA/BI": [_job("Data Analyst")]}, spreadsheet_url=_SHEET_URL
    )  # must not raise


def test_send_digest_noop_when_nothing_new(monkeypatch):
    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(telegram.config, "TELEGRAM_CHAT_ID", 123)

    def fail(*args, **kwargs):
        raise AssertionError("must not call requests.post with nothing new")

    monkeypatch.setattr(telegram.requests, "post", fail)
    telegram.send_digest({"DA/BI": []}, spreadsheet_url=_SHEET_URL)  # must not raise


def test_send_digest_posts_with_chat_and_thread_and_html_parse_mode(monkeypatch):
    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "secret-token")
    monkeypatch.setattr(telegram.config, "TELEGRAM_CHAT_ID", -100123)
    monkeypatch.setattr(telegram.config, "TELEGRAM_THREAD_ID", 42)

    calls = []

    class _FakeResponse:
        def raise_for_status(self):
            pass

    def fake_post(url, json, timeout):
        calls.append((url, json, timeout))
        return _FakeResponse()

    monkeypatch.setattr(telegram.requests, "post", fake_post)

    telegram.send_digest({"DA/BI": [_job("Data Analyst")]}, spreadsheet_url=_SHEET_URL)

    assert len(calls) == 1
    url, payload, timeout = calls[0]
    assert url == "https://api.telegram.org/botsecret-token/sendMessage"
    assert payload["chat_id"] == -100123
    assert payload["message_thread_id"] == 42
    assert payload["parse_mode"] == "HTML"
    assert "DA/BI" in payload["text"]
    assert _SHEET_URL in payload["text"]


def test_send_digest_omits_thread_id_when_unset(monkeypatch):
    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(telegram.config, "TELEGRAM_CHAT_ID", 123)
    monkeypatch.setattr(telegram.config, "TELEGRAM_THREAD_ID", None)

    calls = []

    class _FakeResponse:
        def raise_for_status(self):
            pass

    def fake_post(url, json, timeout):
        calls.append(json)
        return _FakeResponse()

    monkeypatch.setattr(telegram.requests, "post", fake_post)

    telegram.send_digest({"DA/BI": [_job("Data Analyst")]}, spreadsheet_url=_SHEET_URL)

    assert "message_thread_id" not in calls[0]


def test_send_digest_swallows_a_send_failure(monkeypatch):
    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(telegram.config, "TELEGRAM_CHAT_ID", 123)

    def fake_post(url, json, timeout):
        raise ConnectionError("network down")

    monkeypatch.setattr(telegram.requests, "post", fake_post)

    telegram.send_digest(
        {"DA/BI": [_job("Data Analyst")]}, spreadsheet_url=_SHEET_URL
    )  # must not raise


def test_send_digest_sends_multiple_messages_when_over_the_limit(monkeypatch):
    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(telegram.config, "TELEGRAM_CHAT_ID", 123)
    monkeypatch.setattr(telegram, "_MAX_MESSAGE_LEN", 200)

    many_jobs = [_job(f"Role {i}", board=f"Firm {i}") for i in range(30)]

    calls = []

    class _FakeResponse:
        def raise_for_status(self):
            pass

    def fake_post(url, json, timeout):
        calls.append(json["text"])
        return _FakeResponse()

    monkeypatch.setattr(telegram.requests, "post", fake_post)

    telegram.send_digest({"DA/BI": many_jobs}, spreadsheet_url=_SHEET_URL)

    assert len(calls) > 1
    for text in calls:
        assert len(text) <= 200


def test_send_digest_stops_after_a_failed_chunk(monkeypatch):
    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(telegram.config, "TELEGRAM_CHAT_ID", 123)
    monkeypatch.setattr(telegram, "_MAX_MESSAGE_LEN", 200)

    many_jobs = [_job(f"Role {i}", board=f"Firm {i}") for i in range(30)]

    calls = []

    def fake_post(url, json, timeout):
        calls.append(json["text"])
        raise ConnectionError("network down")

    monkeypatch.setattr(telegram.requests, "post", fake_post)

    telegram.send_digest({"DA/BI": many_jobs}, spreadsheet_url=_SHEET_URL)  # must not raise

    assert len(calls) == 1  # stopped after the first failure, no retry storm


def test_check_connection_reports_not_configured_without_calling_post(
    monkeypatch, capsys
):
    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", None)
    monkeypatch.setattr(telegram.config, "TELEGRAM_CHAT_ID", 123)

    def fail(*args, **kwargs):
        raise AssertionError("must not call requests.post when unconfigured")

    monkeypatch.setattr(telegram.requests, "post", fail)

    assert telegram.check_connection() is False
    assert "Not configured" in capsys.readouterr().out


def test_check_connection_sends_and_reports_success(monkeypatch, capsys):
    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(telegram.config, "TELEGRAM_CHAT_ID", -100123)
    monkeypatch.setattr(telegram.config, "TELEGRAM_THREAD_ID", 42)

    calls = []

    class _FakeResponse:
        def raise_for_status(self):
            pass

    def fake_post(url, json, timeout):
        calls.append(json)
        return _FakeResponse()

    monkeypatch.setattr(telegram.requests, "post", fake_post)

    assert telegram.check_connection() is True
    assert len(calls) == 1
    assert calls[0]["chat_id"] == -100123
    assert calls[0]["message_thread_id"] == 42
    out = capsys.readouterr().out
    assert "Sent OK" in out
    assert "-100123" in out
    assert "42" in out


def test_check_connection_reports_a_send_failure_without_raising(monkeypatch, capsys):
    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(telegram.config, "TELEGRAM_CHAT_ID", 123)

    def fake_post(url, json, timeout):
        raise ConnectionError("network down")

    monkeypatch.setattr(telegram.requests, "post", fake_post)

    assert telegram.check_connection() is False  # not swallowed like send_digest
    assert "Failed to send" in capsys.readouterr().out


def test_check_connection_also_tests_the_new_companies_destination_when_set(
    monkeypatch, capsys
):
    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(telegram.config, "TELEGRAM_CHAT_ID", -100123)
    monkeypatch.setattr(telegram.config, "TELEGRAM_THREAD_ID", 2)
    monkeypatch.setattr(telegram.config, "TELEGRAM_COMPANIES_CHAT_ID", -100123)
    monkeypatch.setattr(telegram.config, "TELEGRAM_COMPANIES_THREAD_ID", 10985)

    calls = []

    class _FakeResponse:
        def raise_for_status(self):
            pass

    def fake_post(url, json, timeout):
        calls.append(json)
        if json["message_thread_id"] == 10985:
            raise ConnectionError("topic closed")
        return _FakeResponse()

    monkeypatch.setattr(telegram.requests, "post", fake_post)

    assert telegram.check_connection() is False  # either destination failing fails it
    assert [c["message_thread_id"] for c in calls] == [2, 10985]
    out = capsys.readouterr().out
    assert "Sent OK (digest)" in out
    assert "Failed to send (new companies, chat -100123, thread 10985)" in out


def test_build_new_companies_text_is_none_when_no_firm_was_added():
    assert telegram.build_new_companies_text({}, _SHEET_URL, 90) is None


def test_build_new_companies_text_groups_firms_under_sorted_company_type_headers():
    text = telegram.build_new_companies_text(
        {"Visa": "Fintech", "Cohere": "AI Lab", "Adyen": "Fintech"}, _SHEET_URL, 90
    )

    assert text == (
        "\U0001f195 3 new companies added to the job tracker\n\n"
        "<b>AI Lab</b>\nCohere\n\n"
        "<b>Fintech</b>\nAdyen\nVisa\n\n"
        f"{telegram._TRACKER_EXPLAINER.format(total_firms=90)}\n\n"
        f"{telegram._TRACKER_PITCH}\n\n"
        f'Already unlocked? <a href="{_SHEET_URL}">See their open roles</a>'
    )


def test_build_new_companies_text_explains_the_tracker_and_how_to_get_access():
    text = telegram.build_new_companies_text({"Visa": "Fintech"}, _SHEET_URL, 91)
    assert "What's the job tracker?" in text
    assert "at 91 top-paying quant firms" in text
    assert "30,000 points" in text
    assert "unlock" in text


def test_build_new_companies_text_uses_the_singular_for_one_firm():
    text = telegram.build_new_companies_text({"Visa": "Fintech"}, _SHEET_URL, 90)
    assert text.startswith("\U0001f195 1 new company added to the job tracker\n")


def test_build_new_companies_text_escapes_html_special_characters():
    text = telegram.build_new_companies_text(
        {"A&B <Co>": "Consumer/Media & Entertainment"}, 'https://example.com/?x="y"', 90
    )
    assert "A&amp;B &lt;Co&gt;" in text
    assert "<b>Consumer/Media &amp; Entertainment</b>" in text
    assert 'href="https://example.com/?x=&quot;y&quot;"' in text


def test_send_new_companies_noop_without_its_own_chat_even_if_the_digest_is_set(monkeypatch):
    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(telegram.config, "TELEGRAM_CHAT_ID", 123)
    monkeypatch.setattr(telegram.config, "TELEGRAM_COMPANIES_CHAT_ID", None)

    def fail(*args, **kwargs):
        raise AssertionError("must not call requests.post when unconfigured")

    monkeypatch.setattr(telegram.requests, "post", fail)
    telegram.send_new_companies({"Visa": "Fintech"}, spreadsheet_url=_SHEET_URL, total_firms=90)


def test_send_new_companies_noop_when_no_firm_was_added(monkeypatch):
    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(telegram.config, "TELEGRAM_COMPANIES_CHAT_ID", 123)

    def fail(*args, **kwargs):
        raise AssertionError("must not call requests.post with nothing new")

    monkeypatch.setattr(telegram.requests, "post", fail)
    telegram.send_new_companies({}, spreadsheet_url=_SHEET_URL, total_firms=90)


def test_send_new_companies_posts_to_its_own_chat_and_thread(monkeypatch):
    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "secret-token")
    monkeypatch.setattr(telegram.config, "TELEGRAM_CHAT_ID", -100999)
    monkeypatch.setattr(telegram.config, "TELEGRAM_THREAD_ID", 2)
    monkeypatch.setattr(telegram.config, "TELEGRAM_COMPANIES_CHAT_ID", -100123)
    monkeypatch.setattr(telegram.config, "TELEGRAM_COMPANIES_THREAD_ID", 10985)

    calls = []

    class _FakeResponse:
        def raise_for_status(self):
            pass

    def fake_post(url, json, timeout):
        calls.append((url, json))
        return _FakeResponse()

    monkeypatch.setattr(telegram.requests, "post", fake_post)

    telegram.send_new_companies({"Visa": "Fintech"}, spreadsheet_url=_SHEET_URL, total_firms=90)

    ((url, payload),) = calls
    assert url == "https://api.telegram.org/botsecret-token/sendMessage"
    assert payload["chat_id"] == -100123
    assert payload["message_thread_id"] == 10985
    assert payload["parse_mode"] == "HTML"
    assert "Visa" in payload["text"]


def test_send_new_companies_swallows_a_send_failure(monkeypatch):
    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(telegram.config, "TELEGRAM_COMPANIES_CHAT_ID", 123)

    def fake_post(url, json, timeout):
        raise ConnectionError("network down")

    monkeypatch.setattr(telegram.requests, "post", fake_post)

    telegram.send_new_companies({"Visa": "Fintech"}, spreadsheet_url=_SHEET_URL, total_firms=90)  # must not raise


def test_send_failure_reports_telegrams_description_without_the_token(monkeypatch):
    import requests

    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "secret-token")

    response = requests.Response()
    response.status_code = 400
    response.reason = "Bad Request"
    response.url = "https://api.telegram.org/botsecret-token/sendMessage"
    response._content = b'{"ok": false, "description": "Bad Request: can\'t parse entities"}'
    monkeypatch.setattr(telegram.requests, "post", lambda url, json, timeout: response)

    with pytest.raises(telegram.TelegramError) as caught:
        telegram._send_message("<b>", 123, None)

    assert str(caught.value) == "HTTP 400: Bad Request: can't parse entities"
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_send_failure_redacts_the_token_from_a_connection_error(monkeypatch):
    import requests

    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "secret-token")

    def fake_post(url, json, timeout):
        raise requests.exceptions.ConnectionError(
            "Max retries exceeded with url: /botsecret-token/sendMessage"
        )

    monkeypatch.setattr(telegram.requests, "post", fake_post)
    monkeypatch.setattr(telegram.time, "sleep", lambda seconds: None)

    with pytest.raises(telegram.TelegramError) as caught:
        telegram._send_message("hi", 123, None)

    assert "secret-token" not in str(caught.value)
    assert str(caught.value) == (
        "ConnectionError: Max retries exceeded with url: /bot<token>/sendMessage"
    )


def _telegram_response(status, body=b"{}"):
    import requests

    response = requests.Response()
    response.status_code = status
    response.reason = "reason"
    response._content = body
    return response


def _script_posts(monkeypatch, outcomes):
    """Answer each post with the next outcome; return the waits between them."""
    remaining = list(outcomes)
    waits = []

    def fake_post(url, json, timeout):
        outcome = remaining.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(telegram.config, "TELEGRAM_BOT_TOKEN", "secret-token")
    monkeypatch.setattr(telegram.requests, "post", fake_post)
    monkeypatch.setattr(telegram.time, "sleep", waits.append)
    return remaining, waits


def test_send_retries_a_dropped_connection_without_logging_the_token(monkeypatch, caplog):
    import requests

    dropped = requests.exceptions.ConnectionError("reset: /botsecret-token/sendMessage")
    remaining, waits = _script_posts(monkeypatch, [dropped, _telegram_response(200)])

    with caplog.at_level("INFO"):
        assert telegram.send_chunks("hi", 123, None, label="alerts")

    assert remaining == [] and waits == [2.0]
    assert "attempt 1/3 failed" in caplog.text
    assert "secret-token" not in caplog.text


def test_send_gives_up_after_three_attempts(monkeypatch):
    import requests

    outcomes = [
        requests.exceptions.ReadTimeout("slow"),
        _telegram_response(502),
        requests.exceptions.ConnectionError("reset"),
        _telegram_response(200),
    ]
    remaining, waits = _script_posts(monkeypatch, outcomes)

    assert not telegram.send_chunks("hi", 123, None, label="alerts")
    assert len(remaining) == 1 and waits == [2.0, 4.0]


@pytest.mark.parametrize(
    ("body", "expected_waits"),
    [
        (b'{"ok": false, "parameters": {"retry_after": 7}}', [7.0]),
        (b'{"ok": false}', [2.0]),
        (b"not json", [2.0]),
    ],
)
def test_send_waits_as_long_as_telegram_asks(monkeypatch, body, expected_waits):
    remaining, waits = _script_posts(
        monkeypatch, [_telegram_response(429, body), _telegram_response(200)]
    )

    telegram._send_message("hi", 123, None)

    assert remaining == [] and waits == expected_waits


@pytest.mark.parametrize(
    "response",
    [
        _telegram_response(400),
        _telegram_response(403),
        _telegram_response(429, b'{"parameters": {"retry_after": 3600}}'),
    ],
)
def test_send_does_not_retry_a_rejection_or_a_long_throttle(monkeypatch, response):
    remaining, waits = _script_posts(monkeypatch, [response, _telegram_response(200)])

    with pytest.raises(telegram.TelegramError):
        telegram._send_message("hi", 123, None)

    assert len(remaining) == 1 and waits == []
