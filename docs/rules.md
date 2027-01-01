# Classification rules

How a posting gets a kind, seniority, region, location, date, description and
salary. The code is the source of truth; this page describes what it does.

- Role keywords: [`classify_roles.py`](../src/jobscraper/enrichment/classify_roles.py)
- Seniority keywords: [`classify_seniority.py`](../src/jobscraper/enrichment/classify_seniority.py)
- Tags, which members see in place of roles: [tagging.md](tagging.md)
- Region and country sets: [`classify_region.py`](../src/jobscraper/enrichment/classify_region.py)
- Location cleanup: [`normalize_location.py`](../src/jobscraper/enrichment/normalize_location.py)
- Description allowlist: `FIRMS_NEEDING_DESCRIPTION` in [`models.py`](../src/jobscraper/models.py)

The next scrape applies a changed rule to every open posting. If the change
lets in jobs that have been open for a while, make that scrape a quiet one:
see [README](../README.md#after-changing-a-rule).

## Roles

A title keyword decides whether a posting is tracked, and which kind of job it
is. Members never see the kind. It tells the tag rules how many duties a tag
needs. The first match wins, in this order:

1. DS/ML/Algos
2. DA/BI
3. SWE/DE
4. QT/QR
5. SRE/DevOps

Anything unmatched is noise and is dropped, apart from the fallbacks below.

**Fallbacks**

- Generic senior engineering titles go to SWE/DE.
- A scientist named only by level, with at most a team after it, goes to
  DS/ML/Algos: "Scientist II, Tech", "Sr Staff Scientist - Mobility
  Marketplace". A scientist named by field ("RF Systems Scientist") doesn't.
- Bare "research" goes to QT/QR at `Prop Trading/Hedge Fund` firms.
- Bare "research" goes to DS/ML/Algos at `AI Lab` firms.
- Bare "analytics" and "data analysis" go to DA/BI: "Senior Manager, Data
  Analysis (Pricing)".
- Amazon's job family and Apple's teams, below.

**Noise**

- Recruiter titles.
- Solutions-architect titles.
- Legal-engineer titles.
- Developer-relations and developer-advocacy titles.
- Cybersecurity jobs, below.
- Leads of customer-facing engineering teams ("Sales Engineering Manager").
- Leads of hardware, manufacturing, mechanical and electrical engineering
  teams ("Hardware Engineering Manager").
- Business-systems and legal-systems engineers, who run enterprise
  applications rather than infrastructure ("Business Systems Engineer").
- Hardware, validation, robotics and vehicle systems engineers, who design
  physical products ("Hardware Systems Engineer", "Systems Engineer,
  Robotaxi").
- Hardware reliability engineers and hardware engineering managers
  ("Engineering Manager, Hardware Validation").
- Customer-facing application engineers ("Application Engineer - Technical
  Customer Lead").
- Traders who are not systematic: discretionary, sales, OTC, floor and
  financing traders.
- "Quant" or "quantitative" on a tax, accounting, UX research, product,
  program, project or operations title, where it describes the method or
  the team: "Tax Manager, Quantitative", "Senior Quantitative User
  Researcher".

**Cybersecurity jobs are noise.** What counts is the job the title names,
not its team.

- Dropped:
  - Security and cybersecurity engineers of any kind, their managers and
    leads, and security architects ("Application Security Engineer").
  - Security, threat and vulnerability researchers and research engineers.
  - Titles naming only a level, or matching only an Amazon job family or
    Apple team, when security is the one specialism: "Principal Engineer,
    Security", "Engineering Manager, Enterprise Security".
- Kept:
  - Software, data, ML, network, SRE and forward-deployed jobs on a security
    team: "Backend Engineer, Business Security", "Data Engineer
    (Cybersecurity)", "Security Software Engineer".
  - A second role after a slash: "Security Engineer / Research Engineer".
  - Level-only titles where security shares the team ("Engineering Manager,
    Platform & Security") or names the software being built ("Staff
    Engineer, Security Platform Development").

**Team names don't make a role.** An engineering or "developer" keyword on
a product, program, project, product-strategy, product-marketing,
technical-writer or service-delivery title names the team or the audience,
not the job:

- "Product Manager, Data Engineering"
- "Technical Program Manager, Engineering Excellence"
- "Product Strategy Lead - AI Developer Platform"

### Amazon only

These rules apply only when the posting's `source` is Amazon. Other firms
never see them.

- **Extra keywords** for Amazon's own titles:
  - SDE
  - SDM
  - Software Dev Engineer
  - Software Development
  - System Development Engineer
  - BIE
  - Applied Science
  - Research Science
- **Extra noise:**
  - Every data-centre role
  - Infrastructure Reliability & Quality
  - QA and SDET
  - Technicians
  - Delivery consultants
  - Physical security
  - Program, project and product managers
- **Job-family fallback:** an otherwise unmatched posting in the "Software
  Development" job family is SWE/DE. It runs last and never overrides a noise
  rule. It also skips a title that names a job outside software engineering:
  - A noise title from the list above
  - A product owner
  - A customer-facing engineer
  - A user researcher
  - A designer
  - A writer

### Apple only

These rules apply only when the posting's `source` is Apple. Other firms
never see them.

- **Extra keywords:**
  - Information Systems and Technology, which is all the IS&T internships
    name (SWE/DE)
  - Tools engineer (SWE/DE). At Apple "Developer Experience" is the Xcode
    team, so "Profiling Tools Engineer - Developer Experience" isn't
    developer relations.
  - AI research, AIML research, applied researcher and algorithms
    (DS/ML/Algos)
  - Data and reporting roles the shared analyst keywords miss (DA/BI):
    - Insights specialist
    - Technical analyst
    - Solutions analyst
    - Analytics developer, which beats the shared "developer" keyword
    - Applied Data Solutions, which is all its programme's internships name
  - Apple's other analysts stay noise: business and financial operations,
    policy, compliance and SAP functional analysts.
- **Extra noise:**
  - QA and SDET
  - Program, project and product managers, including EPMs and TPMs
  - Siri's language engineers and language experts
  - Electrical (EE), RF, mechanical product-design, tooling and chip
    physical-design roles. "EE&P" is an IS&T team, not electrical
    engineering.
  - Non-tech internships, below.
- **Internship guard:** Apple names each internship by its type ("Software
  PhD Internships", "Legal Internships"). An internship is noise when its
  title names a non-tech type, even if a keyword matches:
  - Hardware, chip, product-design and manufacturing types ("CAD Virtuoso
    Engineering Intern", "Home EE Design Intern")
  - Validation, verification and field-test types
  - Business, marketing, creative, finance, legal, MBA, sales, media, music,
    travel, sourcing, operations, program-management and Apple Services
    types
  - The guard doesn't apply when the title also names software, ML/AI, data
    science or computer vision work ("Software Engineering Intern – AI Tools
    for Hardware Engineering").
- **Team fallbacks:** Apple files each posting under its main team, kept in
  `department`. An otherwise unmatched posting is:
  - DS/ML/Algos in "Software and Services" when its title names a scientist
    ("Imaging Scientist").
  - SWE/DE in "Software and Services" when its title names an engineer, an
    architect, software or an internship.
  - SWE/DE in "Students" when its title names an engineer or software.
  - DS/ML/Algos in "Machine Learning and AI" when its title names an
    engineer, an architect, research, a scientist or an internship.
- The team fallbacks run last and skip the same titles as Amazon's
  job-family fallback. They also skip a title that names any of these:
  - Test, quality, validation or verification
  - Hardware, analog, circuits, silicon, SoC, manufacturing, mechanical or
    molding
  - A data centre
  - A lab, broadcast, regulatory, human-factors or technical-content
    engineer
  - A solution architect, who is customer-facing like the shared
    solutions-architect noise

### TikTok and ByteDance only

These rules apply only when the posting's `source` is TikTok or ByteDance.
Elsewhere, the two SWE/DE titles often name hardware jobs.

- R&D engineer and system architecture engineer (SWE/DE)
- Infra or infrastructure optimization engineer (SRE/DevOps)
- "Site Relibility", ByteDance's spelling (SRE/DevOps)

## Seniority

Seniority comes from the title and department. For Greenhouse, the
employment type is the fallback, so a metadata-only internship keeps its
level. For Shopee, the posting's employment level is: "Internship",
"Entry Level" (Graduate) or "Experienced (Team Lead)" (Lead). A posting with
no match is `Unspecified`.

"Member of Technical Staff" and "Member of Research Staff" name a job, not the
Staff level. Their level comes from the rest of the title, or a fallback:
"Senior Member of Technical Staff" is Senior.

The last fallback is the years of experience the description asks for:

- None is Graduate, 1 or 2 is Junior, 3 or more is Senior.
- The first requirement counts, and a range counts from its lower end.
- Years can be in words: "at least five years", "three (3) years".
- "Bachelor's degree, OR 3+ years" doesn't ask for the years. Nor does
  "the ten years of development that went into" a product.
- SmartRecruiters and Eightfold jobs have no description, so this never
  applies to them.
- On jobs without a level that Claude had labelled for another project, it was
  right on 137 of 146 in Singapore and 593 of 612 elsewhere. It covers a
  little over half of them.

The levels, checked in order: Director/VP/Head, Manager, Principal, Staff,
Lead, Senior, Mid, Junior, Intern, Graduate.

## Regions

- **PAC** (Asia-Pacific) is any of these:
  - Singapore
  - Hong Kong
  - Australia
  - Japan
  - South Korea
  - China
  - Taiwan
  - New Zealand
  - Thailand
  - A role listed for APAC or APJ
- One PAC office is enough to make a posting PAC.
- **Excluded:** a posting is dropped only if every office is in Vietnam,
  Malaysia, Indonesia, India, Armenia or Uruguay.
- **RoW** (rest of world) is everything else.

## Locations

- Each office is normalized separately.
- Offices are joined with ` | `.
- Provider country data is kept.
- A label splits on `/`, `;` or ` or ` only when every part names a known
  place.
- Free text is never split on commas.
- A remote annotation around a known place is dropped: "Remote - Singapore",
  "Remote Australia", "Taiwan (Remote)", "Singapore Remote" and "Bangalore -
  Remote" all name the place. A label naming no known place keeps its
  annotation ("Any Office or Remote").
- Unresolved offices of new jobs appear in the run summary.
- A few firms use the posting's location label instead of its office list:
  - GovTech: its office list names teams.
  - Twitch: every posting lists the same placeholder office.
  - Scale AI and Lyft: their office tags are placeholders or workspace names
    that disagree with the posting's real location.
- Amazon builds offices from its structured `locations` entries, because
  `normalized_location` ends in an ISO alpha-3 code. Each office uses the
  shared alpha-3 table first, then Amazon's country name.
- Apple lists each office as its own row. Rows are grouped by posting, and
  each office uses the alpha-3 code in `countryID` first, then Apple's
  country name.
- TikTok names one city per posting. Its country is the top of the city's
  parent chain (city, state, country).
- ByteDance names one city per posting too, but its city has no parent
  chain, so the location is the city alone.
- Eightfold PCSX uses each posting's `locations`, not its
  `standardizedLocations`: the standardized "Tokyo, Tokyo, JP" and a bare
  "SG" don't resolve to a country, so they would land in RoW.
- Oracle Recruiting uses the posting's primary location and its secondary
  locations. Each ends in an ISO 3166 country name. Three of them are
  rewritten by the office's country code before normalizing:
  - "Korea, Republic of" becomes "South Korea": "Seoul, Korea, Republic of"
    would otherwise land in RoW.
  - "Taiwan, Province of China" becomes "Taiwan", which would otherwise
    read "Province of China, Taiwan".
  - "Viet Nam" becomes "Vietnam", which a bare "Viet Nam" needs to be
    excluded.
- Shopee names one city per posting. Its country comes from the ISO code
  Sea's metadata gives the city's region, not the region's name: Sea calls
  Taiwan's region "Taipei", which doesn't resolve to a country.

## Dates

- Dates are written as `YYYY-MM-DD`.
- A date is blank when the provider gives none.
- TikTok gives none. Its first-published date is the UTC date its posting
  ID encodes: the ID's top 32 bits are the creation time in Unix seconds.
  On ByteDance's search, which shares the ID scheme and does give a publish
  time, 197 of 200 IDs matched it within a day (2026-11-21).
- ByteDance's first-published date is its `publish_time`, else the date its
  ID encodes.
- Eightfold PCSX's first-published date is its `postedTs`. It gives no
  update date.
- Oracle Recruiting's first-published date is its `PostedDate`. It gives no
  update date.
- Shopee gives none.

## Descriptions

- Only firms in `FIRMS_NEEDING_DESCRIPTION` get one: QRT and Squarepoint.
- Never from SmartRecruiters.
- Apple's is the search result's summary, not the full posting.
- TikTok's and ByteDance's is the posting's description followed by its
  requirements.
- Eightfold PCSX's search returns none.
- Oracle Recruiting's is the search result's short description,
  responsibilities and qualifications, where the tenant fills them in. Uber
  fills in none.
- Shopee's is the posting's team description, job description and
  requirements.

## Links

- A posting links to the address its board gives, apart from two Greenhouse
  boards whose links don't show the posting (checked 2026-12-31):
  - QRT's opens only the application form. It links to QRT's own site.
  - Squarepoint's opens a list of every opening. It links to Greenhouse's
    page for the posting.

## Salary

- Lever and Ashby only.
- TikTok's and ByteDance's listings have salary fields, but they were empty
  on every Singapore posting checked (2026-11-21 and 2026-12-13), so they
  aren't read.
- Greenhouse offers structured ranges through its
  [job-detail endpoint](https://docs.greenhouse.io/job-board.html#retrieve-a-job)
  (`pay_transparency=true`). This project doesn't call it. Per the Greenhouse
  docs; not verified.

## Text safety

- Text from a posting is stored as it came. HTML escapes and stray spaces are
  cleaned when the lists are sent.
- A link is only sent to the site if it starts with `http://` or `https://`.
- Telegram messages escape it, because they use HTML.
