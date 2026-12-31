# Job tags

Tags say what a job works on. They replace the five role categories on the
practice site and in Telegram.

- The scrape tags every board while it still has the descriptions, and stores
  the tags in the [database](../README.md#database).
- Members choose an area and any of its tags on the site.
- The Telegram digest lists a job once, under the area of its first tag.
- Only the sheet still goes by role, until the database replaces it.

- Rules: [`classify_tags.py`](../src/jobscraper/enrichment/classify_tags.py)
- Tests: `tests/enrichment/test_classify_tags.py`

## Decided

- Every tracked job gets one or more of 30 tags, in five areas.
- One clear duty is enough to tag an analyst's job Data Engineering.
- `classify_job` still decides which jobs are tracked. Its category is also
  the *kind* of job that sets how many duties a tag needs.
- Descriptions are read during the scrape and not stored, as now.
- Keyword rules, not a model or an LLM. See [Why rules](#why-rules).

## How a job gets a tag

1. **Its title names it:** "Backend Engineer, Data Platform" gets Backend and
   Data Platform.
2. **Or enough of its duties do.** A duty is a sentence in which a doing verb
   (build, design, maintain, own...) leads to the thing built.
   Tags from the title come first, in the order the title names them.
3. **Or nothing else applies:** General Software, General Infrastructure, Data
   Analysis, Machine Learning or Quant Research, by the kind of job.

These sentences are never duties:

- Requirements: "3 years' experience with...", "Familiar with...", "is a plus".
- Another team's work: "Work closely with data engineers to...".
- Team or company blurb: "Our platform team builds...", "We build...".
- Boilerplate: a sentence in 3 or more of a firm's postings, across 2 or more
  kinds of job. Tower Research's put "FPGA" on its traders.
- Look-alikes, listed with each tag: sales pipelines, testing pipelines, an
  API's data model, "runs on Kubernetes".

| Duties needed | Tags |
| --- | --- |
| 1 | Backend, Frontend, Trading Systems, Experimentation, Vision & Speech, Blockchain (2 for quant jobs) |
| 1 or 2 | Data Engineering: 1 for analysts, 2 for others |
| | BI & Dashboards: 1 for analysts, 2 for DS/ML/Algos |
| | Search & Recommendation: 1 for DS/ML/Algos, 2 for software |
| | ML Infrastructure: 1 for SRE/DevOps, 2 for DS/ML/Algos |
| | Databases & Storage: 1 for SRE/DevOps, 2 for software |
| 1, at trading firms only | Low Latency |
| 2 | LLMs & Agents, Cloud & Platform |
| Title only | All the others |

## The trial

Run on 2026-12-31 on all 161 boards: 34,507 postings, 12,766 of them tracked.
Open Asia-Pacific jobs, with Singapore in brackets:

| Area | Jobs | Tags |
| --- | ---: | --- |
| Software | 921 (613) | Backend 376 (275), General Software 316 (204), Frontend 110 (69), Mobile 62 (46), Forward Deployed 62 (16), Security 51 (41), Blockchain 25 (17), Developer Tools 21 (11), Embedded & FPGA 6 (1) |
| Data | 480 (279) | Data Analysis 163 (72), Data Engineering 130 (87), Data Science 116 (72), Data Platform 106 (78), BI & Dashboards 100 (56), Experimentation 22 (13) |
| AI | 519 (365) | Machine Learning 280 (203), LLMs & Agents 188 (129), Search & Recommendation 127 (116), ML Infrastructure 60 (34), Vision & Speech 55 (41) |
| Trading | 311 (133) | Quant Research 109 (41), Trading Systems 93 (47), Trading 72 (30), Quant Development 40 (16), Low Latency 39 (15) |
| Infrastructure | 388 (223) | Cloud & Platform 198 (138), Reliability 127 (70), Networking 52 (25), Databases & Storage 52 (33), General Infrastructure 26 (4) |

- **Duties:** 7 to 12 random matches per tag were read, from postings outside
  Asia-Pacific that the rules weren't tuned on. A tag had to be right 9 times
  in 10. Eight of the 14 tags failed at first, were tightened, and passed on
  new samples.
- **Data engineering:** 16 of 17 analyst jobs labelled by hand as real data
  engineering are found. 23 Asia-Pacific analyst jobs get the tag, 9 in
  Singapore.
- **Whole jobs:** 3 of 100 random jobs had a wrong tag, each from a title
  pattern that is now fixed.
- One person read the samples, so expect some mistakes that these missed.

**Known gaps**

- 342 Asia-Pacific jobs (208 in Singapore) get only a General tag. A third of
  the Singapore ones are GovTech's, whose postings describe the agency more
  than the work.
- An engineer's job that names all its data work in one sentence is missed.
  Counting two data terms in a sentence was tried: about half of the 20 jobs
  it added were wrong.
- SmartRecruiters, Eightfold and Eightfold PCSX list no descriptions, and
  Oracle Recruiting's are mostly short. Their jobs mostly get title tags.

## Why rules

- A small text model trained on job titles found 14 of the 17 data
  engineering analysts and wrongly tagged 59 others. The first draft of these
  rules found 16, with 7 wrong.
- An LLM would add an API key, a cost and results that are harder to test.

## Not planned yet

- **Tech stack** (Python, Spark...). Finding the words is easy, but most
  mentions are one option in a list ("Go, Python, Java or C++"): 75% of the
  mentions of Go and 60% of Python's, in a rough check. A filter would mostly
  show jobs where the tech is optional.
- **Work setup** (remote, hybrid, contract). Ashby and Lever give it as a
  field, Greenhouse only for some firms, and the others weren't checked.
  Don't use Ashby's `isRemote`: it is true on many hybrid jobs.
- **Business area** (payments, risk, logistics) and who can apply.

## Changing the tags

- Add or edit a tag in `TAGS`, with a test for each new pattern.
- Read at least 10 random matches from postings you didn't tune on. If fewer
  than 9 in 10 are right, make the tag title only.
- The practice site's `shared/jobs.ts` has the same IDs, names, areas and
  order. Add a new tag there first, and deploy it.
