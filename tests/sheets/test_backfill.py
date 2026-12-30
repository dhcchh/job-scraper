"""Tests for sheets.backfill using fake integrations."""

from jobscraper.sheets import backfill


class _FakeWorksheet:
    def __init__(self, rows=None):
        self._rows = rows or []
        self.updated_with = None

    def get_all_values(self):
        return self._rows

    def get(self, range_name, value_render_option=None, pad_values=None, maintain_size=None):
        # Real Sheets FORMULA-rendered read of just the url column (see
        # backfill._url_formula_cells) -- a fake row's url cell already
        # holds either a plain legacy url or a literal "=HYPERLINK(...)"
        # string, so returning it as-is is exactly what a real formula-mode
        # read of either shape would return.
        header, *data_rows = self._rows
        url_index = header.index("url")
        return [[row[url_index]] if url_index < len(row) and row[url_index] else [] for row in data_rows]

    def update(self, values, range_name=None, value_input_option=None):
        self.updated_with = values


# Deliberately NOT in backfill's current column order -- exercises that a
# row is located by column name, not position, regardless of what order a
# tab's own header happens to be in.
_OLD_HEADER = [
    "job_id",
    "board",
    "seniority",
    "title",
    "company_type",
    "department",
    "location",
    "updated_at",
    "url",
    "scraped_date",
]


def _old_row(
    job_id="101",
    board="Acme",
    seniority="Unspecified",
    title="Junior Engineer",
    company_type="Big Tech",
    department="Eng",
    location="Remote",
    updated_at="2026-09-01T00:00:00Z",
    url="https://x/101",
    scraped_date="2026-09-01",
):
    return [
        job_id,
        board,
        seniority,
        title,
        company_type,
        department,
        location,
        updated_at,
        url,
        scraped_date,
    ]


def test_refresh_initializes_empty_sheet_header():
    worksheet = _FakeWorksheet([])
    backfill.refresh_worksheet(worksheet)
    assert worksheet.updated_with == [backfill.HEADER]


def test_refresh_migrates_header_only_sheet():
    worksheet = _FakeWorksheet([_OLD_HEADER])
    backfill.refresh_worksheet(worksheet)
    assert worksheet.updated_with == [backfill.HEADER]


def test_refresh_reorders_into_current_fields_order_and_recomputes_seniority():
    worksheet = _FakeWorksheet([_OLD_HEADER, _old_row()])

    backfill.refresh_worksheet(worksheet)

    header, row = worksheet.updated_with
    assert header == backfill.HEADER
    assert header == [
        "first_published",
        "updated_at",
        "board",
        "title",
        "location",
        "seniority",
        "company_type",
        "url",
        "salary",
        "department",
        "job_id",
        "scraped_date",
        "source",
        "description",
    ]
    assert row == [
        "",  # first_published: no such column in _OLD_HEADER, no override given
        "2026-09-01",
        "Acme",
        "Junior Engineer",
        "Remote",
        "Junior",  # recomputed from "Junior Engineer", was stale "Unspecified"
        "Big Tech",
        '=HYPERLINK("https://x/101", "Apply")',
        "",  # salary: no such column in _OLD_HEADER, no override given
        "Eng",
        "101",
        "2026-09-01",
        "",  # source: "Acme" isn't a real configured firm, no override given
        "",  # description: no such column in _OLD_HEADER, no override given
    ]


def test_refresh_escapes_legacy_formula_like_text():
    worksheet = _FakeWorksheet(
        [_OLD_HEADER, _old_row(title="=SUM(1,2)", department="+Finance")]
    )

    backfill.refresh_worksheet(worksheet)

    row = dict(zip(backfill.HEADER, worksheet.updated_with[1]))
    assert row["title"] == "'=SUM(1,2)"
    assert row["department"] == "'+Finance"
    assert row["url"] == '=HYPERLINK("https://x/101", "Apply")'


def test_refresh_recomputes_company_type_from_current_config(monkeypatch):
    monkeypatch.setattr(
        backfill.config,
        "GREENHOUSE_BOARDS",
        [{"token": "acme", "firm": "Acme", "company_type": "Prop Trading/Hedge Fund"}],
    )
    monkeypatch.setattr(backfill.config, "LEVER_BOARDS", [])
    monkeypatch.setattr(backfill.config, "ASHBY_BOARDS", [])
    worksheet = _FakeWorksheet([_OLD_HEADER, _old_row(company_type="Big Tech")])

    backfill.refresh_worksheet(worksheet)

    company_type_index = backfill.HEADER.index("company_type")
    _, row = worksheet.updated_with
    assert row[company_type_index] == "Prop Trading/Hedge Fund"


def test_refresh_recomputes_company_type_from_a_lever_or_ashby_board(monkeypatch):
    # backfill.py predates Lever/Ashby support and only ever looked up
    # company_type in GREENHOUSE_BOARDS -- a Lever- or Ashby-only firm's
    # company_type edit must be picked up too.
    monkeypatch.setattr(backfill.config, "GREENHOUSE_BOARDS", [])
    monkeypatch.setattr(
        backfill.config,
        "LEVER_BOARDS",
        [{"token": "acme", "firm": "Acme", "company_type": "Prop Trading/Hedge Fund"}],
    )
    monkeypatch.setattr(backfill.config, "ASHBY_BOARDS", [])
    worksheet = _FakeWorksheet([_OLD_HEADER, _old_row(company_type="Big Tech")])

    backfill.refresh_worksheet(worksheet)

    company_type_index = backfill.HEADER.index("company_type")
    _, row = worksheet.updated_with
    assert row[company_type_index] == "Prop Trading/Hedge Fund"


def test_refresh_leaves_company_type_alone_when_firm_not_in_config(monkeypatch):
    monkeypatch.setattr(backfill.config, "GREENHOUSE_BOARDS", [])
    monkeypatch.setattr(backfill.config, "LEVER_BOARDS", [])
    monkeypatch.setattr(backfill.config, "ASHBY_BOARDS", [])
    worksheet = _FakeWorksheet([_OLD_HEADER, _old_row(company_type="Big Tech")])

    backfill.refresh_worksheet(worksheet)

    company_type_index = backfill.HEADER.index("company_type")
    _, row = worksheet.updated_with
    assert row[company_type_index] == "Big Tech"  # unchanged, not blanked


def test_refresh_recomputes_source_from_current_config(monkeypatch):
    # "Acme" moved from Greenhouse to Lever -- its existing rows' stale
    # "Greenhouse" source cell must be corrected to "Lever".
    monkeypatch.setattr(backfill.config, "GREENHOUSE_BOARDS", [])
    monkeypatch.setattr(
        backfill.config,
        "LEVER_BOARDS",
        [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}],
    )
    monkeypatch.setattr(backfill.config, "ASHBY_BOARDS", [])
    header_with_source = _OLD_HEADER + ["source"]
    row_with_source = _old_row() + ["Greenhouse"]
    worksheet = _FakeWorksheet([header_with_source, row_with_source])

    backfill.refresh_worksheet(worksheet)

    source_index = backfill.HEADER.index("source")
    _, row = worksheet.updated_with
    assert row[source_index] == "Lever"


def test_refresh_leaves_source_alone_when_firm_not_in_config(monkeypatch):
    monkeypatch.setattr(backfill.config, "GREENHOUSE_BOARDS", [])
    monkeypatch.setattr(backfill.config, "LEVER_BOARDS", [])
    monkeypatch.setattr(backfill.config, "ASHBY_BOARDS", [])
    header_with_source = _OLD_HEADER + ["source"]
    row_with_source = _old_row() + ["Greenhouse"]
    worksheet = _FakeWorksheet([header_with_source, row_with_source])

    backfill.refresh_worksheet(worksheet)

    source_index = backfill.HEADER.index("source")
    _, row = worksheet.updated_with
    assert row[source_index] == "Greenhouse"  # unchanged, not blanked


def test_refresh_defaults_missing_trailing_cells_to_empty_string():
    # A row shorter than the header -- a normal shape (gspread/Sheets trims
    # trailing blank cells), not a malformed one.
    short_row = _old_row()[:-2]  # missing url, scraped_date
    worksheet = _FakeWorksheet([_OLD_HEADER, short_row])

    backfill.refresh_worksheet(worksheet)

    _, row = worksheet.updated_with
    url_index = backfill.HEADER.index("url")
    scraped_date_index = backfill.HEADER.index("scraped_date")
    assert row[url_index] == ""
    assert row[scraped_date_index] == ""


def test_refresh_wraps_a_legacy_plain_url_in_a_hyperlink_formula():
    worksheet = _FakeWorksheet([_OLD_HEADER, _old_row(url="https://x/101")])

    backfill.refresh_worksheet(worksheet)

    url_index = backfill.HEADER.index("url")
    _, row = worksheet.updated_with
    assert row[url_index] == '=HYPERLINK("https://x/101", "Apply")'


def test_refresh_preserves_the_real_url_behind_an_already_migrated_hyperlink_cell():
    # get_all_values() (FORMATTED) would return just the label "Apply" for
    # this cell -- only the FORMULA-rendered read backfill does specifically
    # for the url column recovers the real url it points to.
    already_migrated = '=HYPERLINK("https://x/101", "Apply")'
    worksheet = _FakeWorksheet([_OLD_HEADER, _old_row(url=already_migrated)])

    backfill.refresh_worksheet(worksheet)

    url_index = backfill.HEADER.index("url")
    _, row = worksheet.updated_with
    assert row[url_index] == already_migrated


def test_refresh_normalizes_a_legacy_unsplit_single_location():
    # Written before location normalization existed -- one plain city name,
    # never split (no "|").
    worksheet = _FakeWorksheet([_OLD_HEADER, _old_row(location="Bangalore")])

    backfill.refresh_worksheet(worksheet)

    location_index = backfill.HEADER.index("location")
    _, row = worksheet.updated_with
    assert row[location_index] == "Bangalore, India"


def test_refresh_renormalizes_an_already_split_location_cell():
    # Split by an earlier run of this script -- re-normalizing picks up any
    # change to normalize_location.py's table since, and de-dupes.
    worksheet = _FakeWorksheet(
        [_OLD_HEADER, _old_row(location="Amsterdam office | NYC | New York City")]
    )

    backfill.refresh_worksheet(worksheet)

    location_index = backfill.HEADER.index("location")
    _, row = worksheet.updated_with
    assert row[location_index] == "Amsterdam, Netherlands | New York, NY"


def test_refresh_leaves_legacy_multi_location_string_alone():
    # Written before location normalization existed -- a multi-location
    # string with no "|" to split on and no offices data left to recover
    # it from. Must not be mangled by a naive comma-split.
    legacy = "Jersey, Montreal, Warsaw"
    worksheet = _FakeWorksheet([_OLD_HEADER, _old_row(location=legacy)])

    backfill.refresh_worksheet(worksheet)

    location_index = backfill.HEADER.index("location")
    _, row = worksheet.updated_with
    assert row[location_index] == legacy  # unchanged, not shredded


def test_refresh_uses_user_entered_input_option():
    worksheet = _FakeWorksheet([_OLD_HEADER, _old_row()])

    calls = {}
    original_update = worksheet.update

    def spy_update(values, range_name=None, value_input_option=None):
        calls["range_name"] = range_name
        calls["value_input_option"] = value_input_option
        return original_update(
            values, range_name=range_name, value_input_option=value_input_option
        )

    worksheet.update = spy_update

    backfill.refresh_worksheet(worksheet)

    assert calls["range_name"] == "A1"
    assert calls["value_input_option"] == "USER_ENTERED"


def test_refresh_all_refreshes_every_category_region_tab(monkeypatch):
    from jobscraper.enrichment.classify_region import REGIONS, tab_name
    from jobscraper.enrichment.classify_roles import CATEGORIES

    # No boards to re-fetch for location overrides -- keeps this test off
    # the network.
    monkeypatch.setattr(backfill.config, "GREENHOUSE_BOARDS", [])
    monkeypatch.setattr(backfill.config, "LEVER_BOARDS", [])
    monkeypatch.setattr(backfill.config, "ASHBY_BOARDS", [])
    monkeypatch.setattr(backfill.config, "SMARTRECRUITERS_BOARDS", [])
    monkeypatch.setattr(backfill.config, "EIGHTFOLD_BOARDS", [])
    monkeypatch.setattr(backfill.config, "RECRUITEE_BOARDS", [])
    monkeypatch.setattr(backfill.config, "AMAZON_BOARDS", [])
    monkeypatch.setattr(backfill.config, "APPLE_BOARDS", [])
    monkeypatch.setattr(backfill.config, "TIKTOK_BOARDS", [])
    monkeypatch.setattr(backfill.config, "BYTEDANCE_BOARDS", [])
    monkeypatch.setattr(backfill.config, "EIGHTFOLD_PCSX_BOARDS", [])
    monkeypatch.setattr(backfill.config, "ORACLE_RECRUITING_BOARDS", [])
    monkeypatch.setattr(backfill.config, "SHOPEE_BOARDS", [])
    monkeypatch.setattr(backfill, "get_spreadsheet", lambda: "SPREADSHEET")
    monkeypatch.setattr(backfill, "get_worksheet", lambda spreadsheet, name: name)

    refreshed = []
    monkeypatch.setattr(
        backfill,
        "refresh_worksheet",
        lambda worksheet, overrides=None: refreshed.append(worksheet),
    )

    backfill.refresh_all()

    assert refreshed == [
        tab_name(category, region)
        for category, _keywords in CATEGORIES
        for region in REGIONS
    ]


def test_fetch_overrides_keys_by_board_and_job_id(monkeypatch):
    boards = [{"token": "acme", "firm": "Acme", "company_type": "Big Tech"}]
    monkeypatch.setattr(backfill.config, "GREENHOUSE_BOARDS", boards)
    monkeypatch.setattr(backfill.config, "LEVER_BOARDS", [])
    monkeypatch.setattr(backfill.config, "ASHBY_BOARDS", [])
    monkeypatch.setattr(backfill.config, "SMARTRECRUITERS_BOARDS", [])
    monkeypatch.setattr(backfill.config, "EIGHTFOLD_BOARDS", [])
    monkeypatch.setattr(backfill.config, "RECRUITEE_BOARDS", [])
    monkeypatch.setattr(backfill.config, "AMAZON_BOARDS", [])
    monkeypatch.setattr(backfill.config, "APPLE_BOARDS", [])
    monkeypatch.setattr(backfill.config, "TIKTOK_BOARDS", [])
    monkeypatch.setattr(backfill.config, "BYTEDANCE_BOARDS", [])
    monkeypatch.setattr(backfill.config, "EIGHTFOLD_PCSX_BOARDS", [])
    monkeypatch.setattr(backfill.config, "ORACLE_RECRUITING_BOARDS", [])
    monkeypatch.setattr(backfill.config, "SHOPEE_BOARDS", [])

    fetched = [_job_stub("Acme", "1", "Singapore"), _job_stub("Acme", "2", "London, United Kingdom")]
    monkeypatch.setattr(
        backfill.fetchers, "fetch_greenhouse_jobs", lambda token, firm, company_type: fetched
    )

    overrides = backfill._fetch_overrides()

    assert overrides == {
        ("Acme", "1"): fetched[0],
        ("Acme", "2"): fetched[1],
    }


def test_fetch_overrides_skips_a_board_that_fails(monkeypatch):
    boards = [
        {"token": "good", "firm": "GoodCo", "company_type": "Big Tech"},
        {"token": "bad", "firm": "BadCo", "company_type": "Big Tech"},
    ]
    monkeypatch.setattr(backfill.config, "GREENHOUSE_BOARDS", boards)
    monkeypatch.setattr(backfill.config, "LEVER_BOARDS", [])
    monkeypatch.setattr(backfill.config, "ASHBY_BOARDS", [])
    monkeypatch.setattr(backfill.config, "SMARTRECRUITERS_BOARDS", [])
    monkeypatch.setattr(backfill.config, "EIGHTFOLD_BOARDS", [])
    monkeypatch.setattr(backfill.config, "RECRUITEE_BOARDS", [])
    monkeypatch.setattr(backfill.config, "AMAZON_BOARDS", [])
    monkeypatch.setattr(backfill.config, "APPLE_BOARDS", [])
    monkeypatch.setattr(backfill.config, "TIKTOK_BOARDS", [])
    monkeypatch.setattr(backfill.config, "BYTEDANCE_BOARDS", [])
    monkeypatch.setattr(backfill.config, "EIGHTFOLD_PCSX_BOARDS", [])
    monkeypatch.setattr(backfill.config, "ORACLE_RECRUITING_BOARDS", [])
    monkeypatch.setattr(backfill.config, "SHOPEE_BOARDS", [])

    good_job = _job_stub("GoodCo", "1", "Singapore")

    def fake_fetch_greenhouse_jobs(token, firm, company_type):
        if firm == "BadCo":
            raise RuntimeError("greenhouse down")
        return [good_job]

    monkeypatch.setattr(backfill.fetchers, "fetch_greenhouse_jobs", fake_fetch_greenhouse_jobs)

    overrides = backfill._fetch_overrides()  # must not raise

    assert overrides == {("GoodCo", "1"): good_job}


def test_fetch_overrides_merges_every_board_type(monkeypatch):
    # backfill.py predates Lever/Ashby/SmartRecruiters/Eightfold/Recruitee
    # support and only ever re-fetched GREENHOUSE_BOARDS -- a row sourced
    # from any other provider must get the same fresh-data override a
    # Greenhouse-sourced row already did.
    monkeypatch.setattr(
        backfill.config,
        "GREENHOUSE_BOARDS",
        [{"token": "gh", "firm": "GreenhouseCo", "company_type": "Big Tech"}],
    )
    monkeypatch.setattr(
        backfill.config,
        "LEVER_BOARDS",
        [{"token": "lv", "firm": "LeverCo", "company_type": "Big Tech"}],
    )
    monkeypatch.setattr(
        backfill.config,
        "ASHBY_BOARDS",
        [{"token": "as", "firm": "AshbyCo", "company_type": "Big Tech"}],
    )
    monkeypatch.setattr(
        backfill.config,
        "SMARTRECRUITERS_BOARDS",
        [{"token": "sr", "firm": "SmartRecruitersCo", "company_type": "Big Tech"}],
    )
    monkeypatch.setattr(
        backfill.config,
        "EIGHTFOLD_BOARDS",
        [{"token": "ef", "firm": "EightfoldCo", "company_type": "Big Tech"}],
    )
    monkeypatch.setattr(
        backfill.config,
        "RECRUITEE_BOARDS",
        [{"token": "rc", "firm": "RecruiteeCo", "company_type": "Big Tech"}],
    )
    monkeypatch.setattr(
        backfill.config,
        "AMAZON_BOARDS",
        [{"token": "software-development", "firm": "AmazonCo", "company_type": "Big Tech"}],
    )
    monkeypatch.setattr(
        backfill.config,
        "APPLE_BOARDS",
        [{"token": "SFTWR,MLAI", "firm": "AppleCo", "company_type": "Big Tech"}],
    )
    monkeypatch.setattr(
        backfill.config,
        "TIKTOK_BOARDS",
        [{"token": "CT_163", "firm": "TikTokCo", "company_type": "Big Tech"}],
    )
    monkeypatch.setattr(
        backfill.config,
        "BYTEDANCE_BOARDS",
        [{"token": "CT_163", "firm": "ByteDanceCo", "company_type": "Big Tech"}],
    )
    monkeypatch.setattr(
        backfill.config,
        "EIGHTFOLD_PCSX_BOARDS",
        [{"token": "pp/pp.com/Singapore", "firm": "PcsxCo", "company_type": "Big Tech"}],
    )
    monkeypatch.setattr(
        backfill.config,
        "ORACLE_RECRUITING_BOARDS",
        [{"token": "x.oraclecloud.com/CX_1", "firm": "OracleCo", "company_type": "Big Tech"}],
    )
    monkeypatch.setattr(
        backfill.config,
        "SHOPEE_BOARDS",
        [{"token": "25", "firm": "ShopeeCo", "company_type": "Consumer/Marketplace"}],
    )

    gh_job = _job_stub("GreenhouseCo", "1", "Singapore")
    lever_job = _job_stub("LeverCo", "2", "London, United Kingdom")
    ashby_job = _job_stub("AshbyCo", "3", "Sydney, Australia")
    smartrecruiters_job = _job_stub("SmartRecruitersCo", "4", "Beijing, China")
    eightfold_job = _job_stub("EightfoldCo", "5", "Tokyo, Japan")
    recruitee_job = _job_stub("RecruiteeCo", "7", "Singapore")
    amazon_job = _job_stub("AmazonCo", "8", "Seattle, United States")
    apple_job = _job_stub("AppleCo", "9", "Cupertino, United States")
    tiktok_job = _job_stub("TikTokCo", "10", "Singapore")
    bytedance_job = _job_stub("ByteDanceCo", "11", "Singapore")
    pcsx_job = _job_stub("PcsxCo", "12", "Singapore")
    oracle_job = _job_stub("OracleCo", "13", "Taipei, Taiwan")
    shopee_job = _job_stub("ShopeeCo", "14", "Bangkok, Thailand")

    monkeypatch.setattr(backfill.fetchers, "fetch_greenhouse_jobs", lambda token, firm, company_type: [gh_job])
    monkeypatch.setattr(
        backfill.fetchers, "fetch_lever_jobs", lambda token, firm, company_type: [lever_job]
    )
    monkeypatch.setattr(
        backfill.fetchers, "fetch_ashby_jobs", lambda token, firm, company_type: [ashby_job]
    )
    monkeypatch.setattr(
        backfill.fetchers,
        "fetch_smartrecruiters_jobs",
        lambda token, firm, company_type: [smartrecruiters_job],
    )
    monkeypatch.setattr(
        backfill.fetchers,
        "fetch_eightfold_jobs",
        lambda token, firm, company_type: [eightfold_job],
    )
    monkeypatch.setattr(
        backfill.fetchers,
        "fetch_recruitee_jobs",
        lambda token, firm, company_type: [recruitee_job],
    )
    monkeypatch.setattr(
        backfill.fetchers,
        "fetch_amazon_jobs",
        lambda token, firm, company_type: [amazon_job],
    )
    monkeypatch.setattr(
        backfill.fetchers,
        "fetch_apple_jobs",
        lambda token, firm, company_type: [apple_job],
    )
    monkeypatch.setattr(
        backfill.fetchers,
        "fetch_tiktok_jobs",
        lambda token, firm, company_type: [tiktok_job],
    )
    monkeypatch.setattr(
        backfill.fetchers,
        "fetch_bytedance_jobs",
        lambda token, firm, company_type: [bytedance_job],
    )
    monkeypatch.setattr(
        backfill.fetchers,
        "fetch_eightfold_pcsx_jobs",
        lambda token, firm, company_type: [pcsx_job],
    )
    monkeypatch.setattr(
        backfill.fetchers,
        "fetch_oracle_recruiting_jobs",
        lambda token, firm, company_type: [oracle_job],
    )
    monkeypatch.setattr(
        backfill.fetchers,
        "fetch_shopee_jobs",
        lambda token, firm, company_type: [shopee_job],
    )

    overrides = backfill._fetch_overrides()

    assert overrides == {
        ("GreenhouseCo", "1"): gh_job,
        ("LeverCo", "2"): lever_job,
        ("AshbyCo", "3"): ashby_job,
        ("SmartRecruitersCo", "4"): smartrecruiters_job,
        ("EightfoldCo", "5"): eightfold_job,
        ("RecruiteeCo", "7"): recruitee_job,
        ("AmazonCo", "8"): amazon_job,
        ("AppleCo", "9"): apple_job,
        ("TikTokCo", "10"): tiktok_job,
        ("ByteDanceCo", "11"): bytedance_job,
        ("PcsxCo", "12"): pcsx_job,
        ("OracleCo", "13"): oracle_job,
        ("ShopeeCo", "14"): shopee_job,
    }


def test_refresh_prefers_a_location_override_over_best_effort_renormalization():
    # "Chicago, New York City" is a legacy, never-split multi-location cell
    # best-effort re-normalization can't safely fix (see
    # test_refresh_leaves_legacy_multi_location_string_alone) -- a fresh
    # override for this exact (board, job_id) fixes it directly.
    worksheet = _FakeWorksheet(
        [_OLD_HEADER, _old_row(board="Acme", job_id="1", location="Chicago, New York City")]
    )

    backfill.refresh_worksheet(
        worksheet,
        overrides={("Acme", "1"): _job_stub("Acme", "1", "Chicago, IL | New York, NY")},
    )

    location_index = backfill.HEADER.index("location")
    _, row = worksheet.updated_with
    assert row[location_index] == "Chicago, IL | New York, NY"


def test_refresh_falls_back_to_best_effort_when_no_override_for_that_row():
    worksheet = _FakeWorksheet(
        [_OLD_HEADER, _old_row(board="Acme", job_id="1", location="Bangalore")]
    )

    # Override map has entries, just none for ("Acme", "1") -- e.g. that
    # posting has since closed and dropped out of the fresh fetch.
    backfill.refresh_worksheet(
        worksheet, overrides={("OtherCo", "9"): _job_stub("OtherCo", "9", "Singapore")}
    )

    location_index = backfill.HEADER.index("location")
    _, row = worksheet.updated_with
    assert row[location_index] == "Bangalore, India"


def test_refresh_fills_in_first_published_for_a_header_that_predates_the_column():
    # _OLD_HEADER/_old_row have no first_published column at all -- the
    # "column added after rows already existed" shape, not just a reorder.
    worksheet = _FakeWorksheet(
        [_OLD_HEADER, _old_row(board="Acme", job_id="1")]
    )

    backfill.refresh_worksheet(
        worksheet,
        overrides={
            ("Acme", "1"): _job_stub(
                "Acme", "1", "Remote", first_published="2026-06-01T00:00:00Z"
            )
        },
    )

    header, row = worksheet.updated_with
    assert "first_published" in header
    assert row[header.index("first_published")] == "2026-06-01"


def test_refresh_leaves_first_published_unchanged_when_no_override_for_that_row():
    # Already-migrated row (has a real first_published value) whose posting
    # has since closed -- no override available, so it must not be blanked.
    header_with_fp = _OLD_HEADER + ["first_published"]
    row_with_fp = _old_row(board="Acme", job_id="1") + ["2026-05-01T00:00:00Z"]
    worksheet = _FakeWorksheet([header_with_fp, row_with_fp])

    backfill.refresh_worksheet(worksheet, overrides={})

    header, row = worksheet.updated_with
    assert row[header.index("first_published")] == "2026-05-01"


_A_FIRM_NEEDING_DESCRIPTION = "QRT"  # in FIRMS_NEEDING_DESCRIPTION


def test_refresh_fills_in_description_for_a_header_that_predates_the_column():
    # Same "column added after rows already existed" shape as
    # first_published above -- _OLD_HEADER/_old_row have no description
    # column at all. Firm must be in FIRMS_NEEDING_DESCRIPTION, or this
    # would just get blanked instead (see
    # test_refresh_blanks_description_for_a_firm_not_needing_it).
    worksheet = _FakeWorksheet(
        [_OLD_HEADER, _old_row(board=_A_FIRM_NEEDING_DESCRIPTION, job_id="1")]
    )

    backfill.refresh_worksheet(
        worksheet,
        overrides={
            (_A_FIRM_NEEDING_DESCRIPTION, "1"): _job_stub(
                _A_FIRM_NEEDING_DESCRIPTION, "1", "Remote", description="Do the thing."
            )
        },
    )

    header, row = worksheet.updated_with
    assert "description" in header
    assert row[header.index("description")] == "Do the thing."


def test_refresh_takes_the_link_of_a_posting_that_is_still_open():
    rows = [_old_row(board="Acme", job_id=job_id, url=f"https://old/{job_id}") for job_id in ("1", "2")]
    worksheet = _FakeWorksheet([_OLD_HEADER, *rows])

    backfill.refresh_worksheet(
        worksheet,
        overrides={("Acme", "1"): _job_stub("Acme", "1", "Remote")},
    )

    header, *updated = worksheet.updated_with
    links = [row[header.index("url")] for row in updated]
    assert links == ['=HYPERLINK("https://x", "Apply")', '=HYPERLINK("https://old/2", "Apply")']


def test_refresh_leaves_description_unchanged_when_no_override_for_that_row():
    # Already-migrated row (has real description text) whose posting has
    # since closed -- no override available, so it must not be blanked.
    header_with_desc = _OLD_HEADER + ["description"]
    row_with_desc = (
        _old_row(board=_A_FIRM_NEEDING_DESCRIPTION, job_id="1") + ["Existing JD text."]
    )
    worksheet = _FakeWorksheet([header_with_desc, row_with_desc])

    backfill.refresh_worksheet(worksheet, overrides={})

    header, row = worksheet.updated_with
    assert row[header.index("description")] == "Existing JD text."


def test_refresh_overwrites_stale_description_when_fresh_differs():
    # Unlike first_published, description overwrites a non-empty existing
    # value too -- a JD can be legitimately edited after this project first
    # saw it, and the fresh re-fetch is the only way to pick that up.
    header_with_desc = _OLD_HEADER + ["description"]
    row_with_desc = (
        _old_row(board=_A_FIRM_NEEDING_DESCRIPTION, job_id="1") + ["Stale JD text."]
    )
    worksheet = _FakeWorksheet([header_with_desc, row_with_desc])

    backfill.refresh_worksheet(
        worksheet,
        overrides={
            (_A_FIRM_NEEDING_DESCRIPTION, "1"): _job_stub(
                _A_FIRM_NEEDING_DESCRIPTION, "1", "Remote", description="Updated JD text."
            )
        },
    )

    header, row = worksheet.updated_with
    assert row[header.index("description")] == "Updated JD text."


def test_refresh_blanks_description_for_a_firm_not_needing_it():
    # "Acme" isn't in FIRMS_NEEDING_DESCRIPTION -- its rows must have
    # description cleared unconditionally, even with no overrides at all
    # (e.g. a firm dropped from FIRMS_NEEDING_DESCRIPTION after this
    # project's earlier blanket rollout of the column).
    header_with_desc = _OLD_HEADER + ["description"]
    row_with_desc = _old_row(board="Acme", job_id="1") + ["Stale JD text."]
    worksheet = _FakeWorksheet([header_with_desc, row_with_desc])

    backfill.refresh_worksheet(worksheet, overrides={})

    header, row = worksheet.updated_with
    assert row[header.index("description")] == ""


def test_refresh_leaves_description_empty_for_a_firm_not_needing_it():
    worksheet = _FakeWorksheet([_OLD_HEADER, _old_row(board="Acme", job_id="1")])

    backfill.refresh_worksheet(worksheet)

    header, row = worksheet.updated_with
    assert row[header.index("description")] == ""


def _job_stub(board, job_id, location, first_published="", description="", salary=None):
    from datetime import date

    from jobscraper.models import Job

    return Job(
        board,
        job_id,
        "Title",
        "Dept",
        location,
        "https://x",
        "",
        date(2026, 9, 12),
        first_published=first_published,
        description=description,
        salary=salary,
    )


def test_refresh_fills_in_salary_for_a_header_that_predates_the_column():
    # Same "column added after rows already existed" shape as
    # first_published/description above -- _OLD_HEADER/_old_row have no
    # salary column at all.
    worksheet = _FakeWorksheet([_OLD_HEADER, _old_row(board="Acme", job_id="1")])

    backfill.refresh_worksheet(
        worksheet,
        overrides={
            ("Acme", "1"): _job_stub("Acme", "1", "Remote", salary="USD 55,000-65,000/year")
        },
    )

    header, row = worksheet.updated_with
    assert "salary" in header
    assert row[header.index("salary")] == "USD 55,000-65,000/year"


def test_refresh_leaves_salary_unchanged_when_no_override_for_that_row():
    # Already-migrated row (has a real salary value) whose posting has since
    # closed -- no override available, so it must not be blanked.
    header_with_salary = _OLD_HEADER + ["salary"]
    row_with_salary = _old_row(board="Acme", job_id="1") + ["USD 55,000-65,000/year"]
    worksheet = _FakeWorksheet([header_with_salary, row_with_salary])

    backfill.refresh_worksheet(worksheet, overrides={})

    header, row = worksheet.updated_with
    assert row[header.index("salary")] == "USD 55,000-65,000/year"


def test_refresh_overwrites_stale_salary_when_fresh_differs():
    # Unlike first_published, salary overwrites a non-empty existing value
    # too -- a pay range can be legitimately edited (or its disclosure
    # removed) after this project first saw it.
    header_with_salary = _OLD_HEADER + ["salary"]
    row_with_salary = _old_row(board="Acme", job_id="1") + ["USD 50,000-60,000/year"]
    worksheet = _FakeWorksheet([header_with_salary, row_with_salary])

    backfill.refresh_worksheet(
        worksheet,
        overrides={
            ("Acme", "1"): _job_stub("Acme", "1", "Remote", salary="USD 55,000-65,000/year")
        },
    )

    header, row = worksheet.updated_with
    assert row[header.index("salary")] == "USD 55,000-65,000/year"


def test_refresh_blanks_salary_when_fresh_override_no_longer_has_one():
    # Unlike description (gated to a firm allowlist), a fresh override with
    # salary is None -- e.g. the board stopped disclosing it -- blanks a
    # stale, previously-populated cell rather than leaving it stuck.
    header_with_salary = _OLD_HEADER + ["salary"]
    row_with_salary = _old_row(board="Acme", job_id="1") + ["USD 50,000-60,000/year"]
    worksheet = _FakeWorksheet([header_with_salary, row_with_salary])

    backfill.refresh_worksheet(
        worksheet, overrides={("Acme", "1"): _job_stub("Acme", "1", "Remote", salary=None)}
    )

    header, row = worksheet.updated_with
    assert row[header.index("salary")] == ""


def _job_stub_with_seniority(board, job_id, seniority):
    from datetime import date

    from jobscraper.models import Job

    return Job(
        board,
        job_id,
        "Data Engineer",
        "Software Engineering",
        "New York, NY",
        "https://x",
        "",
        date(2026, 9, 12),
        seniority=seniority,
    )


def test_refresh_takes_seniority_from_the_override_for_a_still_open_posting():
    # The row's own title/department say nothing about level -- the fresh
    # re-fetch does, because the board stated it in metadata the sheet has
    # no column for (see greenhouse.client._employment_type). Without this,
    # every backfill would reset the row to "Unspecified".
    worksheet = _FakeWorksheet(
        [_OLD_HEADER, _old_row(board="Acme", job_id="1", title="Data Engineer")]
    )

    backfill.refresh_worksheet(
        worksheet, overrides={("Acme", "1"): _job_stub_with_seniority("Acme", "1", "Intern")}
    )

    seniority_index = backfill.HEADER.index("seniority")
    _, row = worksheet.updated_with
    assert row[seniority_index] == "Intern"


def test_refresh_recomputes_seniority_from_the_row_when_the_posting_has_closed():
    # No override for this (board, job_id) -- a closed posting is gone from
    # its board's API, so the row's own text is all that's left.
    worksheet = _FakeWorksheet(
        [_OLD_HEADER, _old_row(board="Acme", job_id="1", title="Senior Data Engineer")]
    )

    backfill.refresh_worksheet(
        worksheet,
        overrides={("OtherCo", "9"): _job_stub_with_seniority("OtherCo", "9", "Intern")},
    )

    seniority_index = backfill.HEADER.index("seniority")
    _, row = worksheet.updated_with
    assert row[seniority_index] == "Senior"


def test_refresh_takes_title_department_and_updated_at_from_an_open_posting():
    # The posting was retitled since the row was written. Seniority already
    # comes from the fresh posting, so the title must too, or the row would
    # read "Senior ..." under a "Staff" level.
    from datetime import date

    from jobscraper.models import Job

    worksheet = _FakeWorksheet(
        [_OLD_HEADER, _old_row(board="Acme", job_id="1", title="Senior Data Engineer")]
    )
    fresh = Job(
        "Acme", "1", "Staff Data Engineer", "Data Platform", "Remote", "https://x",
        "2026-10-16", date(2026, 10, 17), seniority="Staff",
    )

    backfill.refresh_worksheet(worksheet, overrides={("Acme", "1"): fresh})

    header, row = worksheet.updated_with
    values = dict(zip(header, row))
    assert values["title"] == "Staff Data Engineer"
    assert values["seniority"] == "Staff"
    assert values["department"] == "Data Platform"
    assert values["updated_at"] == "2026-10-16"


def test_refresh_keeps_updated_at_when_the_provider_reports_none():
    worksheet = _FakeWorksheet([_OLD_HEADER, _old_row(board="Acme", job_id="1")])

    backfill.refresh_worksheet(
        worksheet, overrides={("Acme", "1"): _job_stub("Acme", "1", "Remote")}
    )

    header, row = worksheet.updated_with
    assert row[header.index("updated_at")] == "2026-09-01"
