# Repository guidance

## Commands

```bash
uv sync --locked
uv run pytest
uv run jobscraper-validate-boards
uv run python -m jobscraper.board_health
uv run python -m jobscraper.main
uv run python -m jobscraper.sheets.backfill
uv run python -m jobscraper.sheets.full_refresh
uv run python -m jobscraper.sheets.supported_companies
uv run python -m jobscraper.sheets.audit
uv run python -m jobscraper.publish
uv run python -m jobscraper.store.sheet compare
```

See [README.md](README.md) for setup, configuration and workflow behavior.
Classification rules are in [docs/rules.md](docs/rules.md) and the design
rationale is in [blog.md](blog.md). Edit the rules doc when you change a
keyword list, country set or location rule.

## Production writes

Before running a local command against the production sheet, confirm the
checkout is clean, committed and pushed to `origin/main`. Check `git status`
and `git log origin/main..HEAD` using a current remote reference. Local
schema migrations must use the same code as scheduled production runs.
The same goes for the database: a local run with `JOBS_URL` and `JOBS_KEY`
set writes to it.
GitHub Actions dispatches can select another ref; use `main` for production.

The four sheet-writing workflows share `sheet-write` concurrency. Local
runs have no shared lock; do not overlap them with another writer.

After deploying changes to descriptions, their allowlist, schema or
formatting, run Full Refresh to update existing rows. After seniority-only
changes, Backfill is sufficient. For category or region changes, run Full
Refresh before the next daily scrape to preserve first-seen dates and avoid
notifications for moved rows and for open postings the change newly
matches, which Full Refresh adds silently. The database needs no refresh:
every scrape updates its jobs. Repository tests do not require
live writes.

## Code map

- `board_config.py`: environment-independent TOML loading and static checks.
- `config.py`: application settings, validated boards, provider names and
  labels. Sheet credentials are required when opening a sheet, not at import
  time.
- `validate_boards.py`: static configuration and optional live endpoint checks.
- `board_health.py`: fetches every board without opening the sheet.
- `job_boards/fetchers.py`: shared provider registry and per-board invocation.
- `job_boards/common/`: helpers shared by every client.
  - `http.py`: the shared session, retries and response validation.
  - `pagination.py`: complete-snapshot pagination strategies.
  - `jobs.py`: `Job` building: source label, seniority, identity, tags and
    the description allowlist. `jobs_from` tags a whole board, then drops the
    descriptions.
- `job_boards/*/client.py`: provider payloads to `Job` objects.
- `models.py`: `Job`, `FIELDS`, date/text handling and URL formulas.
- `enrichment/`: role, seniority, region and office normalization, and the
  job tags that members see ([docs/tagging.md](docs/tagging.md)). Role
  categories only sort the sheet, and tell tags what kind of job it is.
- `routing.py`: the managed job tabs and the one rule that puts a job on a
  tab, shared by the scrape, Full Refresh, Backfill and the audit.
- `cli.py`: logging setup and the Actions step summary for entry points.
- `main.py`: fetch, classify, guard, append, prune, summarize and notify.
- `sheets/writer.py`: sheet access, schema checks, filters and prune planning.
- `sheets/prune_holds.py`: prune holds remembered across runs, and their
  automatic release.
- `sheets/backfill.py`: shared row recomputation and in-place refresh.
- `sheets/full_refresh.py`: atomic data replacement and rerouting across tabs.
- `sheets/supported_companies.py`: additive firm reference and announcements.
- `sheets/audit.py`, `quality.py`, `coverage.py`: structural checks and gaps.
- `telegram.py`, `alerts.py`: optional digest, announcements and operator DMs.
- `publish.py`: the database's jobs, sent to the practice site that members
  use. `main.py` calls it once the database is updated.
- `store/`: the database that will replace the sheet, reached through the
  practice site. Every scrape writes to both.
  - `records.py`: a stored job and its fields. The site's
    `worker/job-store.ts` has the same list in the same order.
  - `changes.py`: pure comparison of a run's postings with the stored jobs.
  - `client.py`: reads and writes in pieces the site accepts.
  - `update.py`: one run, called by `main.py` after the sheet is done.
  - `sheet.py`: the first copy, and the comparison after each scrape.
- `changed_boards.py`: parsed TOML comparisons for CI selection.

## Invariants

- `FIELDS`, `Job.to_row()` and sheet headers must agree. Daily operations
  reject missing or mismatched headers. Backfill migrates existing empty
  tabs too. Job tabs must already exist; the company-reference tab and the
  hidden Prune holds tab are created automatically.
- Posting identity is `(firm, job_id)`. Validate external IDs before using
  them. Missing or duplicate IDs invalidate a board snapshot; silently
  skipping them would allow false closures.
  Eightfold, through either API, is the one exception. Its pages can add
  up to the total but list one posting twice. That snapshot is partial:
  the daily scrape appends its distinct postings but prunes none of the
  firm's rows, and doesn't fail. Every other command treats the board as
  failed.
  A multi-token firm is eligible for pruning only when every token succeeds.
  TikTok and ByteDance post one job under several IDs. Their clients keep
  the oldest posting of each title (`tiktok.client.title_key`), and
  ByteDance drops a job TikTok lists under the same ID or title.
  Apple reorders tied rows across its pages, so a row repeated on two pages
  is repaired by refetching them, not rejected. The distinct rows must still
  reach the total, and the first page is rechecked for postings added
  mid-fetch.
  Oracle Recruiting's total can count postings its search never lists. A
  listing short of its total is accepted only when the oldest-first order
  lists the same postings (`pagination.paginate_offsets`).
- Plan the prune guard across all job tabs before any job append. Hold both
  appends and prunes for flagged firms so repeated runs keep the same
  baseline. `FORCE_PRUNE_FIRMS` overrides a hold for confirmed closures.
  - A partial drop is released automatically on the third different day it
    is held, if every row missing at the start is still missing.
  - The hidden Prune holds tab remembers holds between runs. A run that
    can't prune a firm leaves its hold unchanged.
  - An empty feed, or one that would lose every tracked row, is never
    released automatically: it may be a pause or a provider migration.
- The database follows the same prune guard and holds. It adds, updates and
  closes nothing for a held firm.
  - A job's `found` date never changes while it's open, and closed jobs are
    marked, not deleted.
  - Close jobs last when a run needs several requests, so that a run that
    breaks off is safe to repeat.
  - `MAX_CHANGED_JOBS` protects the members' database, which shares the daily
    write limit. Raise it only with that in mind.
- Full Refresh builds and validates every row before one Sheets batch commits
  the data and grid sizes. Keep those writes atomic across tabs. Formatting
  follows separately. Do not add per-tab destructive writes to the commit loop.
- Preserve basic-filter criteria and sort settings, changing their range
  only. If metadata cannot be read, fail without replacing the filter.
  Appends use `INSERT_ROWS`: with a filter on, Sheets appends after the
  last visible row and would otherwise overwrite the hidden rows below it.
- External text must remain literal. Full Refresh uses typed cell values;
  other writes escape formula-like text. Only generated URL formulas are
  intentional formulas. Dates use ISO display formatting.
- Preserve provider country information. Normalize separate offices and join
  with ` | `; do not split an ambiguous free-text office list on commas.
  - GovTech, Twitch, Scale AI and Lyft explicitly use the posting's location
    label, not its office list. GovTech's offices name teams, Twitch lists
    the same placeholder office on every posting, and Scale AI and Lyft tag
    placeholders or workspace names that disagree with the real location.
  - Amazon builds offices from its structured `locations` entries, because
    `normalized_location` ends in an ISO alpha-3 code. Each office uses the
    shared alpha-3 table first, then Amazon's country name, whose own forms
    for China and Hong Kong the region rules don't recognize.
  - Apple returns one row per office. Group rows by `positionId`; each
    office uses the alpha-3 code in `countryID`, then Apple's country name.
  - TikTok names one city per posting. Its country is the top of the
    city's parent chain.
  - ByteDance shares TikTok's search and posting fields, but its city has
    no parent chain, so it names the city alone.
  - Eightfold PCSX reads `locations`, not `standardizedLocations`, whose
    "Tokyo, Tokyo, JP" and bare "SG" don't resolve to a country.
  - Oracle Recruiting rewrites the ISO names "Korea, Republic of", "Taiwan,
    Province of China" and "Viet Nam" by each office's country code, which
    the region rules otherwise misread.
  - Shopee names one city per posting, with its country by the ISO code in
    Sea's city metadata: Sea calls Taiwan's region "Taipei".
- Region decisions live in `classify_region.py`; keep its country sets
  disjoint. Exclude a posting only if every office is excluded. Unknown
  locations remain visible in coverage reports.
- Role category precedence is intentional. Full rules: [docs/rules.md](docs/rules.md).
  - Noise titles: recruiter, solutions-architect, legal-engineer, developer
    relations/advocacy, leads of customer-facing or hardware engineering
    teams ("Sales Engineering Manager", "Hardware Engineering Manager"),
    business- or legal-systems engineers, and hardware, validation,
    robotics or vehicle systems engineers.
  - Cybersecurity jobs are noise: security engineers, researchers and
    architects, and level-only titles whose one specialism is security. A
    software, data or ML job on a security team keeps its category.
  - Engineering or developer keywords alone do not make a product, program,
    project, product-strategy, product-marketing, technical-writer or
    service-delivery-manager title an engineering role.
  - QT/QR excludes discretionary, sales, OTC, floor and financing traders,
    and "quant" on tax, accounting, UX research, product, program, project
    or operations titles.
  - A scientist titled by level alone ("Scientist II", "Sr Staff
    Scientist, Tech") is DS/ML/Algos, after every keyword.
  - Bare research titles depend on `company_type`.
  - Amazon's own keywords and noise apply only when `source` is Amazon. The
    noise covers every data-centre role, Infrastructure Reliability &
    Quality, QA and SDET, delivery consultants and program managers.
  - Amazon's "Software Development" job-family fallback runs last. It never
    overrides a veto or a title naming a non-software job.
  - Apple's own keywords, noise and team fallbacks apply only when `source`
    is Apple. Its team fallbacks also need the title to name the job, and
    skip test, hardware and data-centre titles. Its internship guard makes
    a non-tech internship type noise unless the title also names software,
    ML/AI or security work.
  - Every caller of `classify_job` must set `company_type`, `source` and
    `department`.
  - Keep provider-specific rules out of the shared lists, so other firms are
    unaffected.
- Greenhouse employment type is a seniority fallback. Refresh open jobs from
  current board data so metadata-only internships retain their level.
- Description extraction remains limited to `FIRMS_NEEDING_DESCRIPTION`.
  Keep salary availability distinct from provider support: current clients
  extract Lever/Ashby salary; Greenhouse exposes optional structured ranges
  through its detail API, which this project does not currently request.
- Supported companies retains existing firms absent from configuration.
  `ONLY_FIRMS` must never reduce that reference tab to the scrape subset.
- The site finds the columns of `publish.py` by name: adding one is safe,
  removing or renaming one breaks the site's Jobs page. A new tag, seniority
  level or PAC country also needs adding to the site's `shared/jobs.ts`, and
  deploying there first. The site leaves out a tag it doesn't know.
- Never send the site's lists when the database wasn't updated: they'd be old
  jobs with a new date, and the page couldn't warn that updates stopped.
- Notifications use newly appended rows. A transient failure is retried
  within the run; after that, failures are best effort and have no durable
  retry queue. A thread ID is optional; a token and destination
  chat ID enable each Telegram feature independently. Telegram errors must
  never include the request URL, which embeds the bot token.

## Tests and maintenance

Tests overwrite integration environment settings before importing config,
disable dotenv, and block unmocked requests. Use fake responses and sheet
objects; do not use production credentials in tests. Cover failure behavior,
including incomplete pagination and rejection of atomic writes.

Keep provider enumeration in the shared registry and keyword matching in
`enrichment/keywords.py`. Build jobs with `common.jobs.build_job` and route
them with `routing.route_job` rather than repeating either in a client or a
command. Avoid repeating implementation walkthroughs or
live board counts in documentation. Add new provider fixtures with actual
response fields and record API limitations precisely, with official sources
where available. There is no configured formatter or linter.

When writing documentation, don't write one long paragraph, especially when
listing items or features. Use bullets, or split the text over several lines.

The README Backlog lists the remaining enhancements. They are outside the
current implementation.

Do not build or propose an integration for a job board behind a Cloudflare
challenge (HTTP 403 with a `cf-mitigated: challenge` header). Citadel was
removed for this reason. Details and how to recognise one:
[docs/cloudflare-challenges.md](docs/cloudflare-challenges.md).
