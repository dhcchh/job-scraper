"""Tests for sheets.supported_companies using fake integrations."""

from jobscraper.sheets import supported_companies


def _set_boards(
    monkeypatch,
    *,
    greenhouse=(),
    lever=(),
    ashby=(),
    smartrecruiters=(),
    eightfold=(),
    recruitee=(),
    amazon=(),
    apple=(),
    tiktok=(),
    bytedance=(),
    eightfold_pcsx=(),
    oracle_recruiting=(),
    shopee=(),
):
    monkeypatch.setattr(supported_companies.config, "GREENHOUSE_BOARDS", list(greenhouse))
    monkeypatch.setattr(supported_companies.config, "LEVER_BOARDS", list(lever))
    monkeypatch.setattr(supported_companies.config, "ASHBY_BOARDS", list(ashby))
    monkeypatch.setattr(supported_companies.config, "SMARTRECRUITERS_BOARDS", list(smartrecruiters))
    monkeypatch.setattr(supported_companies.config, "EIGHTFOLD_BOARDS", list(eightfold))
    monkeypatch.setattr(supported_companies.config, "RECRUITEE_BOARDS", list(recruitee))
    monkeypatch.setattr(supported_companies.config, "AMAZON_BOARDS", list(amazon))
    monkeypatch.setattr(supported_companies.config, "APPLE_BOARDS", list(apple))
    monkeypatch.setattr(supported_companies.config, "TIKTOK_BOARDS", list(tiktok))
    monkeypatch.setattr(supported_companies.config, "BYTEDANCE_BOARDS", list(bytedance))
    monkeypatch.setattr(supported_companies.config, "EIGHTFOLD_PCSX_BOARDS", list(eightfold_pcsx))
    monkeypatch.setattr(
        supported_companies.config, "ORACLE_RECRUITING_BOARDS", list(oracle_recruiting)
    )
    monkeypatch.setattr(supported_companies.config, "SHOPEE_BOARDS", list(shopee))


def _board(token, firm, company_type):
    return {"token": token, "firm": firm, "company_type": company_type}


def test_slugify_turns_mixed_case_and_punctuation_into_snake_case():
    assert supported_companies._slugify("AI Lab") == "ai_lab"
    assert supported_companies._slugify("Prop Trading/Hedge Fund") == "prop_trading_hedge_fund"
    assert (
        supported_companies._slugify("Consumer/Media & Entertainment")
        == "consumer_media_entertainment"
    )


def test_build_columns_dedupes_a_multi_token_firm(monkeypatch):
    _set_boards(
        monkeypatch,
        greenhouse=[
            _board("optiverneurips", "Optiver", "Prop Trading/Hedge Fund"),
            _board("optiverprivate", "Optiver", "Prop Trading/Hedge Fund"),
        ],
    )

    assert supported_companies.build_columns() == {"prop_trading_hedge_fund": ["Optiver"]}


def test_build_columns_groups_and_sorts_within_and_across_categories(monkeypatch):
    _set_boards(
        monkeypatch,
        greenhouse=[_board("anthropic", "Anthropic", "AI Lab")],
        lever=[_board("spotify", "Spotify", "Consumer/Media & Entertainment")],
        ashby=[_board("cohere", "Cohere", "AI Lab")],
        smartrecruiters=[_board("Grab", "Grab", "Consumer/Marketplace")],
        eightfold=[_board("mlp", "Millennium", "Prop Trading/Hedge Fund")],
        recruitee=[_board("visa", "Visa", "Fintech")],
    )

    assert supported_companies.build_columns() == {
        "ai_lab": ["Anthropic", "Cohere"],
        "consumer_marketplace": ["Grab"],
        "consumer_media_entertainment": ["Spotify"],
        "fintech": ["Visa"],
        "prop_trading_hedge_fund": ["Millennium"],
    }


def test_build_columns_empty_config_yields_no_columns(monkeypatch):
    _set_boards(monkeypatch)

    assert supported_companies.build_columns() == {}


def test_grid_pads_shorter_columns_to_the_tallest():
    columns = {
        "ai_lab": ["Anthropic", "Cohere", "OpenAI"],
        "gaming": ["Roblox"],
    }

    grid = supported_companies._grid(columns)

    assert grid == [
        ["ai_lab", "gaming"],
        ["Anthropic", "Roblox"],
        ["Cohere", ""],
        ["OpenAI", ""],
    ]


class _FakeWorksheet:
    def __init__(self, title, values=()):
        self.title = title
        self.values = [list(row) for row in values]
        self.cleared = False
        self.updated_with = None
        self.update_kwargs = None

    def get_all_values(self):
        return [list(row) for row in self.values]

    def clear(self):
        self.cleared = True
        self.values = []

    def update(self, range_name=None, values=None, value_input_option=None):
        self.values = [list(row) for row in values]
        self.updated_with = values
        self.update_kwargs = {
            "range_name": range_name,
            "value_input_option": value_input_option,
        }


class _FakeSpreadsheet:
    url = "https://docs.google.com/spreadsheets/d/test-sheet-id"

    def __init__(self, worksheets=()):
        self._worksheets = list(worksheets)
        self.added = None

    def worksheets(self):
        return self._worksheets

    def add_worksheet(self, title, rows, cols):
        new = _FakeWorksheet(title)
        self._worksheets.append(new)
        self.added = new
        return new


def test_sync_supported_companies_writes_wide_grid_to_existing_tab(monkeypatch):
    _set_boards(
        monkeypatch,
        greenhouse=[
            _board("anthropic", "Anthropic", "AI Lab"),
            _board("cohere-gh", "Cohere", "AI Lab"),
        ],
        lever=[_board("spotify", "Spotify", "Consumer/Media & Entertainment")],
    )
    worksheet = _FakeWorksheet("Supported companies")
    spreadsheet = _FakeSpreadsheet([worksheet])

    new_firms = supported_companies.sync_supported_companies(spreadsheet)

    assert new_firms == {}  # the tab listed nothing before -- see the bootstrap test below
    assert worksheet.cleared is False
    assert worksheet.updated_with == [
        ["ai_lab", "consumer_media_entertainment"],
        ["Anthropic", "Spotify"],
        ["Cohere", ""],
    ]
    assert worksheet.update_kwargs == {
        "range_name": "A1",
        "value_input_option": "USER_ENTERED",
    }
    assert spreadsheet.added is None  # reused the existing tab, didn't create a new one


def test_sync_supported_companies_escapes_formula_like_firm_names(monkeypatch):
    _set_boards(monkeypatch, greenhouse=[_board("bad", "=1+1", "Big Tech")])
    worksheet = _FakeWorksheet("Supported companies")

    supported_companies.sync_supported_companies(_FakeSpreadsheet([worksheet]))

    assert worksheet.updated_with == [["big_tech"], ["'=1+1"]]


def test_sync_supported_companies_matches_tab_name_case_and_whitespace_insensitively(monkeypatch):
    _set_boards(monkeypatch, greenhouse=[_board("anthropic", "Anthropic", "AI Lab")])
    worksheet = _FakeWorksheet(" supported companies ")
    spreadsheet = _FakeSpreadsheet([worksheet])

    supported_companies.sync_supported_companies(spreadsheet)

    assert worksheet.updated_with == [["ai_lab"], ["Anthropic"]]
    assert spreadsheet.added is None


def test_sync_supported_companies_creates_the_tab_when_missing(monkeypatch):
    _set_boards(monkeypatch, greenhouse=[_board("anthropic", "Anthropic", "AI Lab")])
    spreadsheet = _FakeSpreadsheet([])

    supported_companies.sync_supported_companies(spreadsheet)

    assert spreadsheet.added is not None
    assert spreadsheet.added.title == "Supported companies"
    assert spreadsheet.added.values == [["ai_lab"], ["Anthropic"]]


def test_sync_supported_companies_handles_no_configured_firms(monkeypatch):
    _set_boards(monkeypatch)
    worksheet = _FakeWorksheet("Supported companies")
    spreadsheet = _FakeSpreadsheet([worksheet])

    new_firms = supported_companies.sync_supported_companies(spreadsheet)

    assert new_firms == {}
    assert worksheet.cleared is False
    assert worksheet.updated_with is None  # nothing to write


def test_sync_supported_companies_keeps_firms_missing_from_config(monkeypatch):
    # A run whose config lists only some firms (e.g. filtered to one new
    # firm) must add to the tab, never wipe the others.
    _set_boards(monkeypatch, lever=[_board("wintermute", "Wintermute", "Prop Trading/Hedge Fund")])
    worksheet = _FakeWorksheet(
        "Supported companies",
        [["ai_lab", "prop_trading_hedge_fund"], ["Anthropic", "Optiver"], ["Cohere", ""]],
    )

    new_firms = supported_companies.sync_supported_companies(_FakeSpreadsheet([worksheet]))

    assert new_firms == {"Wintermute": "Prop Trading/Hedge Fund"}
    assert worksheet.cleared is False
    assert worksheet.values == [
        ["ai_lab", "prop_trading_hedge_fund"],
        ["Anthropic", "Optiver"],
        ["Cohere", "Wintermute"],
    ]


def test_sync_supported_companies_moves_a_recategorized_firm_and_blanks_stale_cells(monkeypatch):
    _set_boards(monkeypatch, greenhouse=[_board("stripe", "Stripe", "Fintech")])
    worksheet = _FakeWorksheet(
        "Supported companies",
        [["big_tech", "fintech"], ["Google", ""], ["Stripe", ""]],
    )

    supported_companies.sync_supported_companies(_FakeSpreadsheet([worksheet]))

    assert worksheet.values == [
        ["big_tech", "fintech"],
        ["Google", "Stripe"],
        ["", ""],  # Stripe's old cell, blanked rather than left behind
    ]


def test_sync_supported_companies_skips_the_write_when_nothing_changed(monkeypatch):
    _set_boards(monkeypatch, greenhouse=[_board("anthropic", "Anthropic", "AI Lab")])
    worksheet = _FakeWorksheet("Supported companies", [["ai_lab"], ["Anthropic"]])

    supported_companies.sync_supported_companies(_FakeSpreadsheet([worksheet]))

    assert worksheet.updated_with is None


def test_sync_supported_companies_returns_firms_the_tab_did_not_list_yet(monkeypatch):
    _set_boards(
        monkeypatch,
        greenhouse=[
            _board("anthropic", "Anthropic", "AI Lab"),
            _board("optiverneurips", "Optiver", "Prop Trading/Hedge Fund"),
            _board("optiverprivate", "Optiver", "Prop Trading/Hedge Fund"),
        ],
        recruitee=[_board("visa", "Visa", "Fintech")],
    )
    worksheet = _FakeWorksheet(
        "Supported companies",
        [
            ["ai_lab", "gaming"],
            ["Anthropic", "Roblox"],  # Roblox since removed from config
        ],
    )

    new_firms = supported_companies.sync_supported_companies(_FakeSpreadsheet([worksheet]))

    assert new_firms == {
        "Optiver": "Prop Trading/Hedge Fund",  # once, despite two tokens
        "Visa": "Fintech",
    }


def test_sync_supported_companies_ignores_header_slugs_and_blank_padding(monkeypatch):
    # A header cell (a company_type slug) or the "" padding of a shorter
    # column must never count as a listed firm.
    _set_boards(
        monkeypatch,
        greenhouse=[
            _board("anthropic", "Anthropic", "AI Lab"),
            _board("cohere", "Cohere", "AI Lab"),
        ],
    )
    worksheet = _FakeWorksheet(
        "Supported companies",
        [["ai_lab", "fintech"], ["Anthropic", "Stripe"], [" Cohere ", ""]],
    )

    assert supported_companies.sync_supported_companies(_FakeSpreadsheet([worksheet])) == {}


def test_sync_supported_companies_announces_nothing_when_the_tab_listed_no_firms(monkeypatch):
    # First-time setup (or a tab that's only ever had a header): every
    # configured firm is missing from it, but none of them is newly added.
    _set_boards(monkeypatch, greenhouse=[_board("anthropic", "Anthropic", "AI Lab")])
    worksheet = _FakeWorksheet("Supported companies", [["ai_lab"]])

    assert supported_companies.sync_supported_companies(_FakeSpreadsheet([worksheet])) == {}
    assert worksheet.updated_with == [["ai_lab"], ["Anthropic"]]


def test_sync_supported_companies_announces_nothing_for_a_newly_created_tab(monkeypatch):
    _set_boards(monkeypatch, greenhouse=[_board("anthropic", "Anthropic", "AI Lab")])

    assert supported_companies.sync_supported_companies(_FakeSpreadsheet([])) == {}


def test_sync_and_announce_counts_every_configured_firm_at_send_time(monkeypatch):
    # The "N top-paying ..." count in the announcement must follow the
    # *_boards.toml files, not a stored number someone has to bump by hand.
    _set_boards(
        monkeypatch,
        greenhouse=[
            _board("anthropic", "Anthropic", "AI Lab"),
            _board("optiverneurips", "Optiver", "Prop Trading/Hedge Fund"),
            _board("optiverprivate", "Optiver", "Prop Trading/Hedge Fund"),
        ],
        recruitee=[_board("visa", "Visa", "Fintech")],
    )
    worksheet = _FakeWorksheet("Supported companies", [["ai_lab"], ["Anthropic"]])
    spreadsheet = _FakeSpreadsheet([worksheet])
    calls = []
    monkeypatch.setattr(
        supported_companies,
        "send_new_companies",
        lambda new_firms, spreadsheet_url, total_firms: calls.append(
            (new_firms, spreadsheet_url, total_firms)
        ),
    )

    supported_companies.sync_and_announce(spreadsheet)

    assert calls == [
        (
            {"Optiver": "Prop Trading/Hedge Fund", "Visa": "Fintech"},
            _FakeSpreadsheet.url,
            3,  # Anthropic, Optiver (two tokens, one firm), Visa
        )
    ]
