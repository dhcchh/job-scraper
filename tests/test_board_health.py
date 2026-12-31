import os
import subprocess
import sys

from jobscraper import board_health, config


def test_board_health_imports_without_the_sites_settings():
    env = dict(os.environ, PYTHON_DOTENV_DISABLED="1")
    env.pop("JOBS_URL", None)
    env.pop("JOBS_KEY", None)
    result = subprocess.run([
        sys.executable, "-c",
        "from jobscraper import board_health, config; "
        "assert config.JOBS_URL == config.JOBS_KEY == ''",
    ], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_health_checks_only_fetch_boards(monkeypatch):
    board = {"firm": "Acme", "token": "acme", "company_type": "Tech"}
    calls = []
    monkeypatch.setattr(board_health.fetchers, "board_sources", lambda: [
        ("greenhouse", [board], lambda *a, **kw: calls.append((a, kw)) or [])
    ])
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert board_health.check()
    assert calls == [(("acme", "Acme", "Tech"), {})]


def test_unknown_firm_filter_fails_instead_of_reporting_success(monkeypatch):
    monkeypatch.setattr(config, "ONLY_FIRMS", frozenset({"not-configured"}))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert not board_health.check()
