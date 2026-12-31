# latest-job-scraper

Collects open postings from company career boards into a Google Sheet, filed by role and region, with optional Telegram alerts. The sheet is its only memory.

Each run: fetch → validate → classify → append/prune → notify → publish.

- Why it works this way, and what happens on failure: [blog.md](blog.md)
- How roles, regions and locations are decided: [docs/rules.md](docs/rules.md)
- Rules for working on the code: [CLAUDE.md](CLAUDE.md)

## What you get

Each posting is one row on a tab named `"{category} - {region}"`, such as `SWE/DE - PAC`. This is an invented example:

| Column | Example | Meaning |
| --- | --- | --- |
| `first_published` | 2026-11-03 | Date the provider published it; blank if unknown |
| `updated_at` | 2026-11-10 | Date the provider last updated it |
| `board` | Example | The firm name, part of the posting's identity |
| `title` | Senior Data Engineer | |
| `location` | Singapore | Offices joined with ` \| ` |
| `seniority` | Senior | `Unspecified` when no level matches |
| `company_type` | Fintech | Set per firm in `company_toml/` |
| `url` | Apply | A `HYPERLINK` formula to the posting |
| `salary` | | Lever and Ashby only |
| `department` | Data Platform | |
| `job_id` | 4821937 | The provider's ID, unique within the firm |
| `scraped_date` | 2026-11-12 | Date the scraper first saw it |
| `source` | Greenhouse | The provider |
| `description` | | Only for allowlisted firms |

A Telegram digest of new Singapore and Hong Kong roles looks like this. Each title links to its posting, and the last line links to the practice site, or to the sheet without one:

```text
📦 3 new SG/HK role(s)

Data
Example · Data Engineer (Singapore)

Software
Example · Backend Engineer (Singapore)
Other Firm · Software Engineer (Hong Kong | Tokyo, Japan)

Older roles are in the job tracker, open to every member of the group.
```

## Terms

- **Board:** one firm's careers feed on one provider, configured by an entry in `company_toml/`.
- **Firm:** the display name in that entry. It is stored in the `board` column.
- **Posting identity:** `(firm, job_id)`. This is how the scraper knows it has seen a posting.
- **Tab:** one sheet per role category and region, such as `SWE/DE - PAC`.
- **PAC / RoW:** Asia-Pacific, and the rest of the world.
- **Noise:** a posting whose title matches no role. It is dropped.
- **Prune:** deleting rows whose posting is no longer listed. Closed postings are deleted, not marked.
- **Prune guard:** holds back a firm whose feed is empty or has dropped sharply. A partial drop that stays the same for three days is released automatically. See [blog.md](blog.md).
- **Prune holds:** a hidden tab that remembers held firms between runs. It is created automatically.
- **Backfill:** refreshes existing rows in place and never moves them.
- **Full Refresh:** refreshes every row, then moves rows between tabs by the current rules.
- **Supported companies:** a reference tab listing every firm. It is created automatically.

## Job boards

- Greenhouse
- Lever
- Ashby
- SmartRecruiters
- Eightfold (its v2 API, or PCSX search for tenants on its newer careers site)
- Recruitee
- Amazon (amazon.jobs)
- Apple (jobs.apple.com)
- TikTok (lifeattiktok.com)
- ByteDance (joinbytedance.com)
- Oracle Recruiting Cloud
- Shopee (careers.shopee.sg)

Firms and tokens live in [`company_toml/`](company_toml/).

Not supported: Citadel, or any other board behind a Cloudflare challenge. They are not worth the time ([docs/cloudflare-challenges.md](docs/cloudflare-challenges.md)).

## Setup

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --locked
cp .env.example .env
```

1. Enable the Sheets API, create a service account, and share the spreadsheet with its `client_email` as Editor.
2. In `.env`, set `GOOGLE_SHEET_ID` and `GOOGLE_SERVICE_ACCOUNT_JSON` (the whole key on one line).
   - Optional `GOOGLE_SHEET_TITLE` makes every run refuse a spreadsheet with a different title.
3. Create ten tabs named `"{category} - {region}"`:
   - Categories: DS/ML/Algos, DA/BI, SWE/DE, QT/QR, SRE/DevOps.
   - Regions: PAC, RoW.
   - Example: `SWE/DE - PAC`.
4. Give each tab the header from the table above, in this order ([`models.FIELDS`](src/jobscraper/models.py)):
   - `first_published, updated_at, board, title, location, seniority, company_type, url, salary, department, job_id, scraped_date, source, description`
   - Backfill or Full Refresh can write it to an empty tab.

The **Supported companies** tab only adds or recategorizes firms and never drops one. An empty tab is filled without announcements.

The hidden **Prune holds** tab is created the first time a firm is held back. Leave it alone: deleting it only restarts the count toward each automatic release.

Keep credentials in `.env` or Actions secrets. Board tokens are public config in `company_toml/`.

## Commands

```bash
uv run pytest
uv run jobscraper-validate-boards                       # static board checks
uv run python -m jobscraper.board_health                # fetch boards; no sheet access
uv run python -m jobscraper.main                        # daily run
uv run python -m jobscraper.sheets.backfill             # refresh rows in place
uv run python -m jobscraper.sheets.full_refresh         # refresh and move rows between tabs
uv run python -m jobscraper.sheets.supported_companies  # sync firms, announce
uv run python -m jobscraper.sheets.audit                # read-only sheet audit
uv run python -m jobscraper.publish                     # send the database's jobs to the practice site again
uv run python -m jobscraper.store.sheet compare         # compare the database with the sheet; writes nothing
uv run python -m jobscraper.telegram --check            # test Telegram destinations
uv run python -m jobscraper.alerts --check              # test the DM, plus one live sample
```

Tests block unmocked HTTP and need no credentials.

Two environment variables narrow or override a run:

- `ONLY_FIRMS` (comma-separated) limits board health and the daily run. It doesn't limit Backfill, Full Refresh or the Supported companies tab.
- `FORCE_PRUNE_FIRMS` overrides the prune guard for confirmed closures. See [blog.md](blog.md).

### Before writing to the production sheet

- Check that `git status` is clean.
- Fetch, then check that `git log origin/main..HEAD` is empty. The checkout must match what is pushed.
- Use `main`. Scheduled runs use it, and local schema changes must use the same code. When dispatching an Actions workflow, select `main` too.
- Don't overlap writers. Local runs share no lock with each other or with Actions.

## Which refresh to run

| You changed | Run | Why |
| --- | --- | --- |
| Seniority rules only | Backfill | Rewrites in place; never moves rows. |
| Role keywords, region or country rules, location mapping | Full Refresh, before the next daily run | Moves rows, keeps first-seen dates, no re-announcements. |
| Descriptions, allowlist, salary, column layout, formatting | Full Refresh | Project rule. Backfill also rewrites these, but tab by tab. |

Backfill:

- Clears descriptions of firms not on the allowlist.
- Blanks salary a live posting no longer has.
- Updates the link of a posting that is still open.
- Leaves rows whose posting closed, or whose board failed, as they were.

Full Refresh does the same, then:

- Routes rows by the current rules.
- Removes cross-tab duplicates.
- Drops rows the daily run would no longer route.
- Silently adds open postings that now route and aren't tracked yet.
- Never deletes a row only because its board stopped listing it.

## Rules in brief

The full rules are in [docs/rules.md](docs/rules.md).

- **Roles:** the first matching title keyword wins: DS/ML/Algos, DA/BI, SWE/DE, QT/QR, SRE/DevOps. An unmatched title is noise.
- **Seniority:** from the title and department, then Greenhouse's employment type.
- **Regions:** one PAC office makes a posting PAC. It is dropped only if every office is in an excluded country. Everything else is RoW.
- **Dates:** `YYYY-MM-DD`, blank when the provider gives none.
- **Descriptions and salary:** descriptions only for allowlisted firms; salary from Lever and Ashby only.
- **Text safety:** external text stays literal. Only the `url` column is a formula.

## Telegram

Each destination is optional. All need `TELEGRAM_BOT_TOKEN` plus their own chat ID.

| Message | Required | Optional topic |
| --- | --- | --- |
| Each new posting with a Singapore or Hong Kong office, by area (the one its first tag is in), its title linked to the posting | `TELEGRAM_CHAT_ID` | `TELEGRAM_THREAD_ID` |
| Newly added firms, by company type | `TELEGRAM_COMPANIES_CHAT_ID` | `TELEGRAM_COMPANIES_THREAD_ID` |
| One message per new SG/HK data-engineering posting | `TELEGRAM_DM_CHAT_ID` | none |

For the DM:

- The recipient must press Start on the bot first.
- Each message has an apply link, plus a description only for an allowlisted firm.
- At most 15 go out per run, then an overflow notice.

## Practice site

Members search the jobs on a separate, private site. `publish.py` sends it every open job in the [database](#database), as one compressed list for each region.

- It needs `JOBS_URL`, the site's address, and `JOBS_KEY`, which the site has too. Without both, it does nothing.
- Members see a job's [tags](docs/tagging.md) and level. The old role is still sent, so that the site can go back to its previous version.
- It includes the descriptions, which only allowlisted firms have.
- The daily run sends the lists right after it updates the database, even if some boards failed. Backfill and Full Refresh only change the sheet, so they don't.
- It sends nothing if the database couldn't be updated, or if a region has no jobs. The site then keeps its last lists and says how old they are.

## Database

A Cloudflare D1 database will replace the sheet. Until then, every scrape writes to both. The sheet decides what is announced in Telegram, and the site shows the database.

- **Access:** through the practice site, with the same `JOBS_URL` and `JOBS_KEY`. The scraper has no Cloudflare token.
- **Same rules as the sheet** for which jobs to track, close and hold back. Two things differ:
  - Each scrape also updates jobs that changed, so it never needs Backfill or Full Refresh.
  - Closed jobs are marked closed, not deleted.
- **Tags** are only stored here, not in the sheet. See [docs/tagging.md](docs/tagging.md).
- **To fill it the first time:** run **Copy Sheet to Database** in Actions, before the next scrape. It refuses a database that already has jobs.
- **After each scrape,** the run's summary lists the differences from the sheet. Different open jobs, first-seen days, holds or announced companies also show as a warning.
- **If the database can't be updated,** the run ends red, but the sheet and digest are already done. The site keeps its last lists, and the next run catches up.
- **Limit:** a run that would change over 15,000 jobs saves nothing.
- **Backup:** on Sundays, the first-seen days, holds and announced companies are copied to the site's KV store, and kept for eight weeks.

## Adding or changing a board

Add an entry to `company_toml/<provider>_boards.toml`. The provider is one of `greenhouse`, `lever`, `ashby`, `smartrecruiters`, `eightfold`, `eightfold_pcsx`, `recruitee`, `amazon`, `apple`, `tiktok`, `bytedance`, `oracle_recruiting` or `shopee`.

```toml
[[boards]]
token = "example"
firm = "Example"
company_type = "Fintech"
```

- Take the token from the firm's real careers site.
- A firm in two files must use the same spelling and `company_type`.
- **Amazon:** tokens are amazon.jobs category slugs, such as `"software-development"`, all under the firm `Amazon`.
  - A slug the site doesn't recognise fails the board.
  - A recognised category may be empty.
  - A category with 10,000 or more postings fails on its first page, because the endpoint stops there.
- **Apple:** the token lists jobs.apple.com team codes, separated by commas. A code can name one sub-team after a slash: `"SFTWR,MLAI,STDNT/INTRN"`.
  - Keep all of Apple in one board. A posting listed under two teams comes back once; two boards would fetch it twice under one ID.
  - A team or sub-team the site doesn't list fails the board, and so does an empty search.
  - The codes are listed at `https://jobs.apple.com/api/v1/refData/teamsofinterest`.
- **TikTok:** the token lists lifeattiktok.com city codes, separated by commas. `"CT_163"` is Singapore.
  - Only postings in the listed cities are kept.
  - One request returns a city's whole listing. A response shorter than its own count fails the board.
  - The site posts one job under several IDs. Only the oldest posting of each title is kept. Case, punctuation, word order, the city and an "Open" after it don't count.
- **ByteDance:** the token lists city codes, as TikTok's does. `"CT_163"` is Singapore.
  - A job TikTok's site also lists, under the same ID or the same title, is left to the TikTok board, so it isn't in the sheet twice.
  - The board also fetches TikTok's listing for its cities, and fails if it can't.
  - Reposts of one title are collapsed as on TikTok.
- **Eightfold PCSX:** for an Eightfold tenant whose `/api/apply/v2/jobs` answers 403 "Not authorized for PCSX".
  - The token is the tenant's eightfold.ai subdomain, its careers domain and one location, separated by slashes: `"paypal/paypal.com/Singapore"`.
  - Take the domain from the `domain=` parameter the careers page sends.
  - Only postings with an office naming the location are kept.
  - The source column says Eightfold, as for the v2 API.
- **Oracle Recruiting:** the token is the tenant's oraclecloud.com host and its candidate experience site number, separated by a slash: `"iaziqy.fa.ocs.oraclecloud.com/CX_1"`.
  - Take both from a job link on the firm's careers site: `https://<host>/hcmUI/CandidateExperience/en/sites/<site>/...`.
  - A tenant's sites are listed at `https://<host>/hcmRestApi/resources/latest/recruitingCESites?onlyData=true`. Use the one whose `StatusCode` is `ORA_ACTIVE`.
  - A site the tenant doesn't have, or an inactive one, fails the board. The search itself would answer an unknown site number with another site's postings.
  - The search can count postings it never lists. A shortfall is accepted only when the oldest-first order lists the same postings.
- **Shopee:** the token lists city IDs from Sea's applicant tracking system, separated by commas. `"25"` is Singapore.
  - The IDs, with each city's open postings, are listed at `https://ats.workatsea.com/ats/api/v1/user/city/job_count/`.
  - A city the site's metadata doesn't list fails the board. The search itself ignores an unknown city.
  - Only postings in the listed cities are kept, and an empty listing fails the board.
- **Eightfold, Amazon, Apple, TikTok, ByteDance and Shopee:** the endpoints are undocumented. Oracle documents its search but marks it for Oracle's internal use. Validate each tenant, category, team, city or location first.

Then check it:

```bash
uv run jobscraper-validate-boards
uv run jobscraper-validate-boards --live --provider greenhouse --firm Example
ONLY_FIRMS=Example uv run python -m jobscraper.board_health
```

- Static validation rejects unknown or missing fields, stray whitespace, bad or duplicate tokens and inconsistent firm metadata.
- `--live` also fetches the board. An empty one fails unless you pass `--allow-empty`.
- The built package bundles board files, so rebuild after changes.

Removing a board leaves its rows and Supported companies entry behind, because nothing prunes a firm that is no longer fetched.

**Do not rename a `firm` casually.** It is part of every row's identity. See [Known gap](blog.md#known-gap-renaming-a-firm).

## GitHub Actions

| Workflow | Trigger | Purpose |
| --- | --- | --- |
| Tests | Push to main, PRs | Validate config, run `pytest` |
| Validate Changed Boards (PR) | PR touching board TOML | Fetch changed entries |
| Board Health Check | Sundays 17:00 UTC, manual | Fetch every board |
| Daily Scrape (Append) | Board TOML push to main, five times a day from an outside timer, manual | Scrape, notify, audit |
| Backfill (Refresh Existing Rows) | Manual | Refresh in place, audit |
| Full Refresh (Rebuild) | Manual | Refresh and reroute, audit |
| Sync Supported Companies | Manual | Sync firms, announce additions |
| Copy Sheet to Database | Manual, once | Fill the empty database, check every value |
| Telegram DM Check | Manual | Test DM, live sample |

Daily Scrape:

- It runs at 08:00, 11:00, 15:00, 19:00 and 23:00 Singapore time (00:00, 03:00, 07:00, 11:00 and 15:00 UTC).
  - Most Singapore and Hong Kong roles are posted between 09:00 and 21:00 Singapore time, so a typical one is picked up within two hours.
  - Each run sends only what is new since the last one, and sends no digest when nothing is.
- A timer outside GitHub starts it, because GitHub starts scheduled runs hours late. See [Starting the scrape on time](#starting-the-scrape-on-time).
- GitHub's own schedule, at 18:23 UTC, is the fallback. It skips itself if a manual or outside-started run began in the last 20 hours.
- On a TOML push it fetches only added or modified firms. A removal-only push scrapes nothing.
- A manual run takes `force_prune_firms`.

The four sheet writers (Daily Scrape, Backfill, Full Refresh and Sync Supported Companies):

- Run `pytest` first.
- Share the `sheet-write` concurrency group, so Actions never overlaps them. Copy Sheet to Database is in it too.

The audit:

- Runs after the first three writers, even after a failure, and keeps `data-quality.json` for 14 days.
- Fails on broken keys or headers.
- Treats blank metadata and cross-tab duplicates as advisory.
- Repairs nothing.

### Starting the scrape on time

GitHub has started the scheduled run 2 to 23 hours late. A cron job on any always-on machine starts it on time instead:

1. Create a fine-grained personal access token for this repository only, with the repository permission **Actions: Read and write**.
2. On the machine, save it as a header file only you can read:

   ```bash
   mkdir -p ~/.config/job-scraper
   read -rsp 'Token: ' token && (umask 077; printf 'Authorization: Bearer %s\n' "$token" > ~/.config/job-scraper/auth-header); unset token
   ```

3. Check that `date` prints UTC, then add this line with `crontab -e`, replacing `OWNER/REPO`:

   ```
   0 0,3,7,11,15 * * * curl -fsS -X POST -H @$HOME/.config/job-scraper/auth-header -H "Accept: application/vnd.github+json" -d '{"ref":"main"}' https://api.github.com/repos/OWNER/REPO/actions/workflows/daily-scrape.yml/dispatches >> $HOME/job-scraper-start.log 2>&1 || echo "$(date -u) start failed" >> $HOME/job-scraper-start.log
   ```

If the token expires or the machine is down, the fallback schedule runs instead, once a day and hours late. In the Actions list, a run started by the cron job shows `workflow_dispatch`, and a fallback run shows `schedule`.

## Backlog

- Dedicated integrations (X already runs through SmartRecruiters). Endpoint notes for Google: [docs/google-apple.md](docs/google-apple.md).
  - Gojek
  - Shopify
  - Zoom
  - Meta
  - Google
  - The Trade Desk
  - Atlassian
- JPMorgan, on Oracle Recruiting (`jpmc.fa.oraclecloud.com/CX_1001`). Not added yet:
  - Its host answered 503 "Unplanned Outage" pages for about a day (2026-12-18 to 2026-12-19), then recovered.
  - Unlike the other Oracle tenants, it sits on its own front end, so a fetch that works locally doesn't show GitHub Actions can reach it.
  - Before adding it, dispatch Board Health on a branch that adds it. That run fetches every board from Actions without opening the sheet.
  - An outage after it's added fails its board, and the daily run with it, until the host recovers.
- A lock shared by local and Actions writers.
- Numeric seniority such as Engineer II.
- Limits: Sheets quotas, full-tab reads, provider rate limits and the cell cap bound scale. No capacity is measured.
