"""Validation tests for checked-in board configuration."""

import textwrap

import pytest

from jobscraper.board_config import PROVIDERS, load_all_boards, load_boards


def _write(tmp_path, filename, body):
    path = tmp_path / filename
    path.write_text(textwrap.dedent(body))
    return path


def test_checked_in_board_configuration_is_valid():
    boards_by_provider = load_all_boards()

    assert tuple(boards_by_provider) == PROVIDERS
    assert all(boards_by_provider.values())


def test_load_boards_rejects_duplicate_tokens_ignoring_case(tmp_path):
    path = _write(
        tmp_path,
        "greenhouse_boards.toml",
        """
        [[boards]]
        token = "acme"
        firm = "Acme"
        company_type = "Startup"

        [[boards]]
        token = "ACME"
        firm = "Other Acme"
        company_type = "Startup"
        """,
    )

    with pytest.raises(ValueError, match="duplicate token"):
        load_boards(path)


def test_load_boards_accepts_amazon_category_slugs_under_one_firm(tmp_path):
    path = _write(tmp_path, "amazon_boards.toml", '''
        [[boards]]
        token = "software-development"
        firm = "Amazon"
        company_type = "Consumer/Marketplace"

        [[boards]]
        token = "systems-quality-security-engineering"
        firm = "Amazon"
        company_type = "Consumer/Marketplace"
    ''')
    assert [board["token"] for board in load_boards(path)] == [
        "software-development",
        "systems-quality-security-engineering",
    ]


@pytest.mark.parametrize("token", ["SFTWR", "SFTWR,MLAI,STDNT/INTRN", "STDNT/INTRN"])
def test_load_boards_accepts_apple_team_codes(tmp_path, token):
    path = _write(tmp_path, "apple_boards.toml", f'''
        [[boards]]
        token = "{token}"
        firm = "Apple"
        company_type = "Consumer/Marketplace"
    ''')
    assert [board["token"] for board in load_boards(path)] == [token]


@pytest.mark.parametrize("token", ["CT_163", "CT_163,CT_94"])
def test_load_boards_accepts_tiktok_city_codes(tmp_path, token):
    path = _write(tmp_path, "tiktok_boards.toml", f'''
        [[boards]]
        token = "{token}"
        firm = "TikTok"
        company_type = "Consumer Comms/Social"
    ''')
    assert [board["token"] for board in load_boards(path)] == [token]


def test_load_boards_accepts_bytedance_city_codes(tmp_path):
    path = _write(tmp_path, "bytedance_boards.toml", '''
        [[boards]]
        token = "CT_163"
        firm = "ByteDance"
        company_type = "Consumer Comms/Social"
    ''')
    assert [board["token"] for board in load_boards(path)] == ["CT_163"]


@pytest.mark.parametrize(
    "token", ["paypal/paypal.com/Singapore", "morgan-stanley/careers.ms.co.uk/Hong Kong"]
)
def test_load_boards_accepts_eightfold_pcsx_tokens(tmp_path, token):
    path = _write(tmp_path, "eightfold_pcsx_boards.toml", f'''
        [[boards]]
        token = "{token}"
        firm = "PayPal"
        company_type = "Fintech"
    ''')
    assert [board["token"] for board in load_boards(path)] == [token]


@pytest.mark.parametrize(
    "token",
    ["iaziqy.fa.ocs.oraclecloud.com/CX_1", "eeho.fa.us2.oraclecloud.com/CX_45001"],
)
def test_load_boards_accepts_oracle_recruiting_tokens(tmp_path, token):
    path = _write(tmp_path, "oracle_recruiting_boards.toml", f'''
        [[boards]]
        token = "{token}"
        firm = "Uber"
        company_type = "Consumer/Marketplace"
    ''')
    assert [board["token"] for board in load_boards(path)] == [token]


@pytest.mark.parametrize("token", ["25", "25,31,29"])
def test_load_boards_accepts_shopee_city_ids(tmp_path, token):
    path = _write(tmp_path, "shopee_boards.toml", f'''
        [[boards]]
        token = "{token}"
        firm = "Shopee"
        company_type = "Consumer/Marketplace"
    ''')
    assert [board["token"] for board in load_boards(path)] == [token]


def test_load_boards_rejects_unknown_fields(tmp_path):
    path = _write(
        tmp_path,
        "greenhouse_boards.toml",
        """
        [[boards]]
        token = "acme"
        firm = "Acme"
        company_type = "Startup"
        notes = "hiring in Singapore"
        """,
    )

    with pytest.raises(ValueError, match="unsupported field.*notes"):
        load_boards(path)


@pytest.mark.parametrize(
    ("filename", "token"),
    [
        ("greenhouse_boards.toml", "not a slug"),
        ("amazon_boards.toml", "Software-Development"),
        ("amazon_boards.toml", "software_development"),
        ("amazon_boards.toml", "software-development-"),
        ("apple_boards.toml", "sftwr"),
        ("apple_boards.toml", "SFTWR, MLAI"),
        ("apple_boards.toml", "SFTWR,"),
        ("apple_boards.toml", "STDNT/INTRN/X"),
        ("apple_boards.toml", "teamsAndSubTeams-SFTWR"),
        ("tiktok_boards.toml", "Singapore"),
        ("tiktok_boards.toml", "ct_163"),
        ("tiktok_boards.toml", "CT_163, CT_94"),
        ("tiktok_boards.toml", "CN_25"),
        ("bytedance_boards.toml", "Singapore"),
        ("eightfold_pcsx_boards.toml", "paypal"),
        ("eightfold_pcsx_boards.toml", "paypal/paypal.com"),
        ("eightfold_pcsx_boards.toml", "paypal/paypal/Singapore"),
        ("eightfold_pcsx_boards.toml", "PayPal/paypal.com/Singapore"),
        ("eightfold_pcsx_boards.toml", "paypal/paypal.com/Hong  Kong"),
        ("eightfold_pcsx_boards.toml", "paypal/paypal.com/Singapore/x"),
        ("eightfold_pcsx_boards.toml", "paypal/paypal.com/Singapore, SG"),
        ("oracle_recruiting_boards.toml", "iaziqy.fa.ocs.oraclecloud.com"),
        ("oracle_recruiting_boards.toml", "iaziqy.fa.ocs.oraclecloud.com/1"),
        ("oracle_recruiting_boards.toml", "iaziqy.fa.ocs.oraclecloud.com/cx_1"),
        ("oracle_recruiting_boards.toml", "iaziqy.fa.ocs.oraclecloud.com/CX_1/x"),
        ("oracle_recruiting_boards.toml", "jobs.example.com/CX_1"),
        ("oracle_recruiting_boards.toml", "oraclecloud.com.example.com/CX_1"),
        ("oracle_recruiting_boards.toml", "https://iaziqy.fa.ocs.oraclecloud.com/CX_1"),
        ("shopee_boards.toml", "Singapore"),
        ("shopee_boards.toml", "25,"),
        ("shopee_boards.toml", "25, 31"),
        ("shopee_boards.toml", "CT_163"),
    ],
)
def test_load_boards_rejects_malformed_provider_tokens(tmp_path, filename, token):
    path = _write(
        tmp_path,
        filename,
        f"""
        [[boards]]
        token = "{token}"
        firm = "Acme"
        company_type = "Startup"
        """,
    )

    with pytest.raises(ValueError, match="invalid token"):
        load_boards(path)


def test_load_boards_rejects_surrounding_whitespace(tmp_path):
    path = _write(
        tmp_path,
        "lever_boards.toml",
        """
        [[boards]]
        token = "acme"
        firm = " Acme"
        company_type = "Startup"
        """,
    )

    with pytest.raises(ValueError, match="surrounding whitespace"):
        load_boards(path)


def test_load_all_boards_rejects_inconsistent_company_type(tmp_path):
    for provider in PROVIDERS:
        _write(tmp_path, f"{provider}_boards.toml", "boards = []")
    _write(
        tmp_path,
        "greenhouse_boards.toml",
        """
        [[boards]]
        token = "acme"
        firm = "Acme"
        company_type = "Startup"
        """,
    )
    _write(
        tmp_path,
        "lever_boards.toml",
        """
        [[boards]]
        token = "acme-jobs"
        firm = "Acme"
        company_type = "Big Tech"
        """,
    )

    with pytest.raises(ValueError, match="uses company_type"):
        load_all_boards(tmp_path)


def test_load_boards_parses_token_firm_and_company_type(tmp_path):
    boards_file = tmp_path / "greenhouse_boards.toml"
    boards_file.write_text(
        """
        [[boards]]
        token = "acme"
        firm = "Acme Corp"
        company_type = "Big Tech"

        [[boards]]
        token = "beta"
        firm = "Beta Inc"
        company_type = "Startup"
        """
    )

    boards = load_boards(boards_file)

    assert boards == [
        {"token": "acme", "firm": "Acme Corp", "company_type": "Big Tech"},
        {"token": "beta", "firm": "Beta Inc", "company_type": "Startup"},
    ]


@pytest.mark.parametrize("missing_field", ["token", "firm", "company_type"])
def test_load_boards_raises_on_missing_field(tmp_path, missing_field):
    fields = {"token": "acme", "firm": "Acme Corp", "company_type": "Big Tech"}
    del fields[missing_field]

    boards_file = tmp_path / "greenhouse_boards.toml"
    entries = "\n".join(f'{key} = "{value}"' for key, value in fields.items())
    boards_file.write_text(f"[[boards]]\n{entries}\n")

    with pytest.raises(ValueError, match=missing_field):
        load_boards(boards_file)


def test_load_boards_error_identifies_entry_by_firm(tmp_path):
    boards_file = tmp_path / "greenhouse_boards.toml"
    boards_file.write_text(
        """
        [[boards]]
        token = "acme"
        firm = "Acme Corp"
        company_type = "Big Tech"

        [[boards]]
        token = "beta"
        firm = "Beta Inc"
        """
    )

    with pytest.raises(ValueError, match="Beta Inc"):
        load_boards(boards_file)
