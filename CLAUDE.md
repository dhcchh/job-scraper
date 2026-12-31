# Repository guidance

## Commands

```bash
uv sync --locked
uv run pytest
uv run jobscraper-validate-boards
uv run python -m jobscraper.board_health
uv run python -m jobscraper.main
uv run python -m jobscraper.publish
```

See [README.md](README.md) for setup, configuration and workflow behavior.
Classification rules are in [docs/rules.md](docs/rules.md) and the design
rationale is in [blog.md](blog.md). Edit the rules doc when you change a
keyword list, country set or location rule.

## Production writes

`JOBS_URL` and `JOBS_KEY` decide which database a run changes. With the live
site's values, `main.py` changes the live jobs and `publish.py` the live lists.

- Before a local run with them, confirm the checkout is clean, committed and
  pushed to `origin/main`. Check `git status` and `git log origin/main..HEAD`
  using a current remote reference.
- GitHub Actions dispatches can select another ref; use `main` for production.
- Actions runs share the `job-store` concurrency group. Local runs have no
  shared lock; do not overlap them with another run.
- Every scrape applies today's rules to every open posting, so a rule change
  needs no refresh. If it lets in jobs that have been open for a while, run
  Daily Scrape with `quiet` before the next scheduled one, or they are all
  announced in Telegram.
- Repository tests do not require live writes.

## Code map

- `board_config.py`: environment-independent TOML loading and static checks.
- `config.py`: application settings, validated boards, provider names and
  labels. The site's settings are required by the commands that use it, not
  at import time.
- `validate_boards.py`: static configuration and optional live endpoint checks.
- `board_health.py`: fetches every board and saves nothing.
- `job_boards/fetchers.py`: shared provider registry and per-board invocation.
- `job_boards/common/`: helpers shared by every client.
  - `http.py`: the shared session, retries and response validation.
  - `pagination.py`: complete-snapshot pagination strategies.
  - `jobs.py`: `Job` building: source label, seniority, identity, tags and
    the description allowlist. `jobs_from` tags a whole board, then drops the
    descriptions.
- `job_boards/*/client.py`: provider payloads to `Job` objects.
- `models.py`: `Job`, and date and text handling.
- `enrichment/`: role, seniority, region and office normalization, and the
  job tags that members see ([docs/tagging.md](docs/tagging.md)). Role
  categories only decide what is tracked, and tell tags what kind of job it is.
- `cli.py`: logging setup and the Actions step summary for entry points.
- `main.py`: one run: read, fetch, classify, save, summarize, publish, notify.
- `coverage.py`: offices and titles the rules don't know, for the summary.
- `telegram.py`, `alerts.py`: optional digest, announcements and operator DMs.
- `publish.py`: the open jobs, sent to the site as two lists.
- `store/`: the scraper's memory, a database reached through the site.
  - `records.py`: a stored job and its fields. The site's
    `worker/job-store.ts` has the same list in the same order.
  - `changes.py`: pure comparison of a run's postings with the stored jobs.
  - `holds.py`: the guard against sudden drops, and holds across runs.
  - `client.py`: reads and writes in pieces the site accepts.
- `changed_boards.py`: parsed TOML comparisons for CI selection.

## Invariants

- Posting identity is `(firm, job_id)`. Validate external IDs before using
  them. Missing or duplicate IDs invalidate a board snapshot; silently
  skipping them would allow false closures.
  Eightfold, through either API, is the one exception. Its pages can add
  up to the total but list one posting twice. That snapshot is partial:
  the daily scrape uses its distinct postings but closes none of the firm's
  jobs, and doesn't fail. Every other command treats the board as failed.
  A multi-token firm's jobs can close only when every token succeeds.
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
- Judge a sudden drop on a firm's whole footprint, before anything is saved.
  Add, update and close nothing for a held firm, so repeated runs keep the
  same baseline. `FORCE_PRUNE_FIRMS` overrides a hold for confirmed closures.
  - A partial drop is released automatically on the third different day it
    is held, if every job missing at the start is still missing.
  - Holds are stored between runs. A run that can't close a firm's jobs
    leaves its hold unchanged.
  - An empty feed, or one that would lose every open job, is never released
    automatically: it may be a pause or a provider migration.
- A job's `found` date can't be fetched again. It never changes while the job
  is open, and closed jobs are marked, not deleted.
- Close jobs last when a run needs several requests, so that a run that
  breaks off is safe to repeat.
- `MAX_CHANGED_JOBS` protects the members' database, which shares the daily
  write limit. Raise it only with that in mind.
- Text from a posting is untrusted. Escape it in Telegram HTML, and only send
  the site links to web pages.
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
- Greenhouse employment type is a seniority fallback.
- Description extraction remains limited to `FIRMS_NEEDING_DESCRIPTION`.
  Keep salary availability distinct from provider support: current clients
  extract Lever/Ashby salary; Greenhouse exposes optional structured ranges
  through its detail API, which this project does not currently request.
- An announced company is remembered even when it leaves the configuration,
  and `ONLY_FIRMS` must never limit which companies are remembered.
- The site finds the columns of `publish.py` by name: adding one is safe,
  removing or renaming one breaks the site's Jobs page. A new tag, seniority
  level or PAC country also needs adding to the site's `shared/jobs.ts`, and
  deploying there first. The site leaves out a tag it doesn't know.
- Never send the site's lists when the jobs weren't saved: they'd be old
  jobs with a new date, and the page couldn't warn that updates stopped.
- Announce only jobs that were saved as new in this run, after saving them.
  A transient failure is retried
  within the run; after that, failures are best effort and have no durable
  retry queue. A thread ID is optional; a token and destination
  chat ID enable each Telegram feature independently. Telegram errors must
  never include the request URL, which embeds the bot token.

## Tests and maintenance

Tests overwrite integration environment settings before importing config,
disable dotenv, and block unmocked requests. The `site` fixture stands in for
the site and keeps what it's sent; do not use production credentials in tests.
Cover failure behavior, including incomplete pagination and refused writes.

Keep provider enumeration in the shared registry and keyword matching in
`enrichment/keywords.py`. Build jobs with `common.jobs.build_job` rather than
repeating it in a client. Avoid repeating implementation walkthroughs or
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
