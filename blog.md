# How the job scraper works

The scraper reads open postings from company career boards, keeps the kinds of job it cares about, tags them by the work they involve, and shows them on a private site. It can also post new ones to Telegram.

**A database behind the site is its only memory:** what has been seen, when it was first seen, which firms are held back and which were announced. Most decisions below follow from that. Until 31 December 2026 the memory was a Google Sheet, with a tab for each role and region.

## The daily run

1. **Read the database.** Stop if the site can't be reached or no job is open. Remember newly configured firms and announce them.
2. **Fetch every board.** Boards are fetched concurrently (8 workers). A failed board is fetched once more after 60 seconds.
   - Eightfold also fetches its pages with up to 8 workers.
   - Amazon fetches its pages one at a time, each repeating the end of the last, so a posting added or closed mid-fetch can't shift another out of the snapshot.
   - Apple's pages can't overlap, and it reorders tied rows on every request. It fetches 4 pages at a time, refetches the pages around a repeated row, then rechecks the first page. A posting added or closed mid-fetch makes it fetch the whole board once more, then fail, rather than shift another out of the snapshot.
   - TikTok returns a city's whole listing in one request, so nothing can shift mid-fetch.
   - ByteDance does the same after fetching a CSRF token, then fetches TikTok's listing to leave TikTok's postings to TikTok.
   - Eightfold PCSX fetches its pages one at a time. A board searches one location, so it is a few pages.
   - Oracle Recruiting fetches 200-posting pages at fixed offsets, 4 at a time. Its total can count postings it never lists, so a listing short of its total is fetched again oldest first, and the shortfall is kept only if both orders list the same postings.
   - Shopee fetches Sea's city metadata, then its cities' listing in 1,000-posting pages, one at a time.
3. **Classify.** A title keyword decides whether to track a posting. A few fallbacks (generic senior titles, bare "research" or "analytics", Amazon's Software Development job family, Apple's software, machine-learning and student teams) cover titles without one, and the rest is noise. Drop it if every office is in an excluded country. Tags come from the title and the duties described ([docs/tagging.md](docs/tagging.md)).
4. **Compare.** Find what is new, changed or no longer listed. Run the guard against sudden drops, and release a partial drop held long enough. Nothing is written yet.
5. **Save.** One request saves all of a normal run or nothing. Firms held back are left as they were.
6. **Tell.** Write the run summary, send the site its two lists, send Telegram, then fail the run if any board failed or any firm was held back.

## Decisions, and why

**A posting is (firm, job ID).** IDs are only unique within a provider, and titles and locations change, so the ID is the one field trusted to stay put. Renaming a firm changes every key (see Known gap).

- TikTok and ByteDance post one job under several IDs, with near-identical titles and text. They keep only the oldest posting of each title, so the job is listed once.
- When the kept posting closes, the next oldest is added as new.

**Closed postings are marked, not deleted.** The site shows only what is open now. If one comes back, it counts as new, with a new first-seen day.

**A firm's jobs close together or not at all.** Jobs don't say which of a firm's boards they came from. If one of its boards fails, that board's jobs would look closed. Nothing closes unless every board succeeded.

**Every run updates every open posting.** Titles, tags and levels follow today's postings and today's rules, so there is nothing to refresh by hand. The first-seen day is the exception, because it can't be fetched again.

**A bad response fails the board.** A short page, an empty list or a missing ID looks just like "everything closed". Each fetch checks page counts against the reported total and needs a unique ID on every posting.

- One exception: Eightfold has listed a posting twice for hours at a time, the same ID on every refetch. Its PCSX search is treated the same way.
- Such a snapshot is partial: another posting may be missing. Its postings are used, but none of the firm's jobs close, and the run doesn't fail.
- Only the daily run uses it. Board Health and live validation treat the board as failed.

**Unsure means keep the job.** A stale job is clutter. A wrongly closed one returns as a new, announced posting.

**Every write can be repeated.** It says what a job should be, not what to add to it, so a request that may already have landed is safe to send again. A run too big for one request sends its jobs first and closes jobs last, so the next run finishes one that broke off.

**Save first, then announce.** A job that couldn't be saved isn't announced, because the next run finds it again. The other way round, it would be announced on every run.

**The site decides nothing.** It keeps what it's sent and hands members the lists. The free plan gives a request 10 ms of computing, so all the deciding happens here.

**Alerts are best effort.** A dropped connection, a 429 or a 5xx is tried up to three times within the run. Nothing records "not yet announced", so a send that still fails is never repeated by a later run. A connection can drop after Telegram accepted the message, so a retry can send it twice; that beats losing it. Errors omit the request URL, which contains the bot token.

## What happens when things go wrong

| Situation | What happens |
| --- | --- |
| Timeout, connection error, 5xx or 429 from a board | Up to 3 attempts, waiting 2 s then 4 s. A 429's `Retry-After` seconds replace the wait (max 60 s). Requests time out at 30 s. Other 4xx fail at once. |
| A board still fails | Failed boards are refetched once, 60 s later (Daily Scrape only). If it fails again, the firm's jobs stay and the run ends red after everything else finishes. |
| Malformed data, missing or duplicate IDs | The board fails. A paged feed short of its total is retried whole once; parallel page fetches fall back to one at a time. |
| An Eightfold feed lists a posting twice, every time | Retried like a failure. If it still repeats, the postings are used and none of the firm's jobs close. The run doesn't fail; the summary lists it under Partial snapshots. The weekly Board Health Check fails on it, so a board that keeps doing it shows up there. |
| A firm has several boards, one fails | Nothing of that firm closes. Boards that worked still add and update. |
| Empty feed or mass drop | The guard holds the firm: nothing is added, updated or closed, and the run ends red. It trips if the feed returned 0 postings (noise included) while jobs are open, or if at least 5 jobs and more than half of the firm's would close. Exactly half passes. A partial drop is released automatically on the third different day it is held, if every job missing on the first day is still missing (more may close meanwhile). An empty feed, or one that would lose every job, stays held. To release it, rerun Daily Scrape with `force_prune_firms` (comma-separated), or set `FORCE_PRUNE_FIRMS` locally. A board stuck at 0 may have changed provider, which changes every ID: probe other providers first. |
| Same posting seen again with an edited title | The job is updated and keeps its first-seen day. |
| A posting closes, then reopens | Marked closed on the next successful run, then new again, with a new first-seen day and another announcement. One fetch that misses it does the same. |
| A rule change lets in more jobs | The next scrape adds and announces all of them, however old. Run Daily Scrape with `quiet` ticked first. |
| A rule change drops jobs | They close on the next scrape, and count toward the guard. |
| The site is down at the start | Three attempts, waiting 5 s then 20 s. Then the run stops before fetching anything. |
| Saving fails | Nothing is announced, and the site keeps its last lists. The next run finds the same changes. |
| The site refuses a list | The jobs are saved and announced, and the run ends red. The site keeps its last list, says how old it is, and gets a new one with the next run. |
| A bug would change most jobs | A run that would change over 15,000 jobs saves nothing, because the daily write limit is shared with the members' database. |
| Two runs at once | Actions queues them. A local run has no lock: each would compare with what the other is changing. |
| GitHub starts the scheduled run hours late | A timer outside GitHub starts it five times a day. GitHub's schedule, at 18:23 UTC, is the fallback: it skips itself if a manual or outside-started run began in the last 20 hours. If the outside job doesn't fire, the run is late but still happens. A second run on the same day is harmless: it adds only what's new, and holds count days, not runs. |
| Telegram fails | Tried up to three times, then logged, run not failed. A failed chunk skips the rest of its message. A lost company announcement is not repeated: the firm is already remembered. |

## Known gap: renaming a firm

Changing `firm` in a board file changes every posting's identity, and nothing moves the stored jobs.

- **Old jobs** keep the old name and stay open, because that name is never fetched again. `force_prune_firms` with the old name closes them.
- **New postings** all look unseen, so the next run adds and announces them, with new first-seen days. The new name is announced as a new company.

Cheapest safe fix: before pushing the TOML change (a push triggers a scrape), change the name in the database, from the site's folder. No script or test covers it, and it hasn't been tried on the live database.

```sh
npx wrangler d1 execute JOBS_DB --remote --command "UPDATE jobs SET company = 'New' WHERE company = 'Old'; UPDATE companies SET name = 'New' WHERE name = 'Old'"
```

If the firm is in `FIRMS_NEEDING_DESCRIPTION`, rename it there too, or its descriptions are dropped.

## Where the rules live

- `enrichment/`: which titles count, tags, levels, country sets, location cleanup.
- `store/holds.py`: when a drop is held back, and how long before its automatic release.
- `store/changes.py`: what a run adds, updates and closes.
- `job_boards/common/http.py`, `common/pagination.py` and `fetchers.py`: board retries, pagination checks, worker counts.
- `models.py` and `main.py`: the description allowlist, the daily run's order.
