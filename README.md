# latest-job-scraper

Collects open postings from company career boards into a database, tags them by the work they involve, and shows them on a private site, with optional Telegram alerts.

Each run: read the database → fetch → validate → classify and tag → save what changed → send the lists → notify.

- Why it works this way, and what happens on failure: [blog.md](blog.md)
- How tags are decided: [docs/tagging.md](docs/tagging.md)
- How levels, regions, locations and what to track are decided: [docs/rules.md](docs/rules.md)
- Rules for working on the code: [CLAUDE.md](CLAUDE.md)

## What you get

Each open posting is one job. This is an invented example:

| Field | Example | Meaning |
| --- | --- | --- |
| `company` | Example | The firm name, part of the posting's identity |
| `id` | 4821937 | The provider's ID, unique within the firm |
| `title` | Senior Data Engineer | |
| `location` | Singapore | Offices joined with ` \| ` |
| `team` | Data Platform | The provider's department |
| `level` | Senior | `Unspecified` when nothing gives one |
| `type` | Fintech | Set per firm in `company_toml/` |
| `tags` | data-engineering,data-platform | What the job works on, the main one first |
| `salary` | | Lever and Ashby only |
| `url` | https://… | The posting |
| `posted` | 2026-11-03 | Date the provider published it; blank if unknown |
| `found` | 2026-11-12 | Date the scraper first saw it |
| `source` | Greenhouse | The provider |
| `description` | | Only for allowlisted firms |

A Telegram digest of new Singapore and Hong Kong roles looks like this. Each title links to its posting, and the last line links to the site:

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
- **Firm:** the display name in that entry. It is a job's `company`.
- **Posting identity:** `(firm, job_id)`. This is how the scraper knows it has seen a posting.
- **PAC / RoW:** Asia-Pacific, and the rest of the world.
- **Noise:** a posting whose title matches no role this tracks. It is dropped.
- **Closed:** a posting that is no longer listed. It stays in the database, marked with the day, and leaves the site.
- **Held back:** a firm whose feed is empty or has dropped sharply, so none of its jobs change. A partial drop that stays the same for three days is released automatically. See [blog.md](blog.md).
- **Quiet run:** a run that saves new jobs without announcing them.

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

The jobs are kept by a separate, private site, behind `/api/job-store` ([Database](#database)). In `.env`, set `JOBS_URL` to its address and `JOBS_KEY` to its key.

- **With the live site's values, a local run changes the live jobs.** Use a copy of the site on your computer to try things.
- **An empty database** is only filled by a run with `QUIET=true`. Otherwise every open posting would be announced as new.
- Board health, board validation and the tests need neither.

Keep credentials in `.env` or Actions secrets. Board tokens are public config in `company_toml/`.

## Commands

```bash
uv run pytest
uv run jobscraper-validate-boards                       # static board checks
uv run python -m jobscraper.board_health                # fetch boards; saves nothing
uv run python -m jobscraper.main                        # daily run
uv run python -m jobscraper.publish                     # send the site its lists again
uv run python -m jobscraper.telegram --check            # test Telegram destinations
uv run python -m jobscraper.alerts --check              # test the DM, plus one live sample
```

Tests block unmocked HTTP and need no credentials.

Three environment variables change a run:

- `ONLY_FIRMS` (comma-separated) limits board health and the daily run.
- `FORCE_PRUNE_FIRMS` (comma-separated) lets a held firm's jobs close, once you know that it's real. It also closes the jobs of a firm that is no longer configured.
- `QUIET=true` saves new jobs without announcing them.

### Before a local run against the live site

- Check that `git status` is clean.
- Fetch, then check that `git log origin/main..HEAD` is empty. The checkout must match what is pushed.
- Use `main`. When dispatching an Actions workflow, select `main` too.
- Don't overlap another run. Local runs share no lock with each other or with Actions.

## After changing a rule

Every scrape applies today's rules to every open posting, so nothing has to be refreshed.

| You changed | What the next scrape does | Do this |
| --- | --- | --- |
| Tags, levels, locations or descriptions | Updates the jobs, which keep their first-seen day | Nothing |
| Which titles or countries count, so that more jobs do | Adds them as new, and announces them | Run Daily Scrape with **quiet** ticked before the next scheduled one |
| Which titles or countries count, so that fewer do | Closes the rest | Nothing. A firm that would lose more than half of its jobs is held back |

A posting whose board failed, or that has closed, keeps what it had.

## Rules in brief

The full rules are in [docs/rules.md](docs/rules.md).

- **What to track:** a title keyword decides. An unmatched title is noise.
- **Tags:** from the title, then from the duties the posting describes ([docs/tagging.md](docs/tagging.md)).
- **Levels:** from the title and department, then Greenhouse's employment type, then the years of experience asked for.
- **Regions:** one PAC office makes a posting PAC. It is dropped only if every office is in an excluded country. Everything else is RoW.
- **Dates:** `YYYY-MM-DD`, blank when the provider gives none.
- **Descriptions and salary:** descriptions only for allowlisted firms; salary from Lever and Ashby only.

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

## The site

Members search the jobs on a separate, private site. `publish.py` sends it every open job, as one compressed list for each region.

- Each run sends the lists right after it saves the jobs, even if some boards failed.
- They include the descriptions, which only allowlisted firms have.
- It sends nothing if the jobs couldn't be saved, or if a region has no jobs. The site then keeps its last lists and says how old they are.

## Database

The scraper's memory is a Cloudflare D1 database behind the site, with three tables:

| Table | Holds |
| --- | --- |
| `jobs` | One row per firm and posting ID, with the [fields above](#what-you-get) and `closed`, the day it was no longer listed |
| `holds` | Firms held back: since when, on how many days, and which postings were missing |
| `companies` | Firms already announced, with their type |

The site's repository has the table definitions, and a page listing what both projects must agree on (`docs/database.md`).

- **Access:** through the site, with `JOBS_URL` and `JOBS_KEY`. The scraper has no Cloudflare token.
- **A run that can't read it** stops before fetching anything.
- **A run that can't save** ends red and announces nothing. The next one finds the same jobs again.
- **Limit:** a run that would change over 15,000 jobs saves nothing.
- **Backup:** Cloudflare can put the database back to any moment in the last 7 days. On Sundays, the first-seen days, holds and announced companies are also copied to the site's KV store, and kept for eight weeks.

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
  - A job TikTok's site also lists, under the same ID or the same title, is left to the TikTok board, so it isn't listed twice.
  - The board also fetches TikTok's listing for its cities, and fails if it can't.
  - Reposts of one title are collapsed as on TikTok.
- **Eightfold PCSX:** for an Eightfold tenant whose `/api/apply/v2/jobs` answers 403 "Not authorized for PCSX".
  - The token is the tenant's eightfold.ai subdomain, its careers domain and one location, separated by slashes: `"paypal/paypal.com/Singapore"`.
  - Take the domain from the `domain=` parameter the careers page sends.
  - Only postings with an office naming the location are kept.
  - Its jobs' `source` is Eightfold, as for the v2 API.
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

**Removing a firm** leaves its jobs open, because nothing closes the jobs of a firm that is no longer fetched. Run Daily Scrape once with `force_prune_firms` set to its name.

**Do not rename a `firm` casually.** It is part of every job's identity. See [Known gap](blog.md#known-gap-renaming-a-firm).

## GitHub Actions

| Workflow | Trigger | Purpose |
| --- | --- | --- |
| Tests | Push to main, PRs | Validate config, run `pytest` |
| Validate Changed Boards (PR) | PR touching board TOML | Fetch changed entries |
| Board Health Check | Sundays 17:00 UTC, manual | Fetch every board |
| Daily Scrape | Board TOML push to main, five times a day from an outside timer, manual | Run `pytest`, scrape, save, notify |
| Telegram DM Check | Manual | Test DM, live sample |

Daily Scrape:

- It runs at 08:00, 11:00, 15:00, 19:00 and 23:00 Singapore time (00:00, 03:00, 07:00, 11:00 and 15:00 UTC).
  - Most Singapore and Hong Kong roles are posted between 09:00 and 21:00 Singapore time, so a typical one is picked up within two hours.
  - Each run sends only what is new since the last one, and sends no digest when nothing is.
- A timer outside GitHub starts it, because GitHub starts scheduled runs hours late. See [Starting the scrape on time](#starting-the-scrape-on-time).
- GitHub's own schedule, at 18:23 UTC, is the fallback. It skips itself if a manual or outside-started run began in the last 20 hours.
- On a TOML push it fetches only added or modified firms. A removal-only push scrapes nothing.
- A manual run takes `force_prune_firms` and `quiet`.
- The `job-store` concurrency group makes sure that Actions never overlaps two runs.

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
  - Before adding it, dispatch Board Health on a branch that adds it. That run fetches every board from Actions and saves nothing.
  - An outage after it's added fails its board, and the daily run with it, until the host recovers.
- A lock shared by local and Actions runs.
- Remove `updated_at` from `Job`. Nothing has stored it since the database replaced the Google Sheet.
- Numeric seniority such as Engineer II.
- Limits: the free plan's daily database writes, and the site's 1 MB for each list. The larger list was 0.57 MB with 12,767 jobs on 2026-12-31.
