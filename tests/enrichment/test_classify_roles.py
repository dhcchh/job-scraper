"""Tests for classify.classify_job -- keyword routing and the noise default."""

import dataclasses
import datetime

import pytest

from jobscraper.enrichment.classify_roles import classify_job
from jobscraper.models import Job

_TODAY = datetime.date(2026, 9, 12)


def _job(title, department="", company_type=""):
    return Job(
        "acme", "1", title, department, "Remote", "https://x", "", _TODAY,
        company_type=company_type,
    )


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Software Engineer", "SWE/DE"),
        ("Backend Engineer", "SWE/DE"),
        ("Data Engineer", "SWE/DE"),
        ("Analytics Engineer", "SWE/DE"),  # confirmed: DE/SWE, not DA/BI
        ("Data Warehouse Engineer - TikTok Live", "SWE/DE"),
        ("Data Development Engineer", "SWE/DE"),
        ("Quantitative Developer", "SWE/DE"),  # confirmed: SWE, not QT/QR
        ("Quant Developer", "SWE/DE"),  # bare "developer" wins over bare "quant"
        ("C++ Developer (Market Execution)", "SWE/DE"),
        ("Data Analyst", "DA/BI"),
        ("Business Analyst", "DA/BI"),
        ("BI Developer", "DA/BI"),  # "bi developer" wins over bare "developer"
        ("Data Scientist", "DS/ML/Algos"),
        ("Machine Learning Engineer", "DS/ML/Algos"),
        ("Algo Developer", "DS/ML/Algos"),  # confirmed: ML/Algo bucket, not SWE/DE
        ("Algorithm Engineer", "DS/ML/Algos"),
        ("Quantitative Trader", "QT/QR"),
        ("Quant Researcher", "QT/QR"),
        ("Quant Research Analyst", "QT/QR"),
        ("Quantitative Analyst", "QT/QR"),
        ("Quantitative Strategist", "QT/QR"),
        ("Front Office Pricing Modelling Quant", "QT/QR"),  # bare "quant"
        ("Market Microstructure Researcher", "QT/QR"),
        # "quantitative analytics" wins over QT/QR's bare "quantitative" --
        # at a non-trading firm this names a DS/analytics function, not a
        # trading desk (confirmed against a real Stripe posting).
        ("Treasury Finance AI and Quantitative Analytics, Americas", "DS/ML/Algos"),
        # Still correctly QT/QR when the words aren't the adjacent phrase.
        ("Quantitative Technologist - Treasury Analytics", "QT/QR"),
        ("Site Reliability Engineer", "SRE/DevOps"),
        ("Reliability Engineer", "SRE/DevOps"),
        ("DevOps Engineer", "SRE/DevOps"),
        ("Platform Engineer", "SRE/DevOps"),
        # Big-tech-style titling (validated against real Crypto
        # Exchange/Gaming/Fintech/big-tech board data): bare/reordered
        # "Engineer" phrases and engineering
        # management, deliberately excluding customer-facing "Solutions
        # Engineer"/"Support Engineer" (see the noise test below).
        ("Staff Engineer, Core Infrastructure", "SWE/DE"),
        ("Engineering Manager, Notifications", "SWE/DE"),
        ("Director of Engineering, Infrastructure", "SWE/DE"),
        ("Manager, Software Engineering - Billing", "SWE/DE"),
        # "Forward Deployed Engineer" is a real hands-on engineering role
        # (confirmed via OpenAI Deployment Co's live board, where every
        # posting uses exactly this bare title with no other keyword-bearing
        # qualifier) -- unlike "Solutions Engineer"/"Support Engineer" below,
        # which stay noise as genuinely pre-sales/support titles.
        ("Forward Deployed Engineer - US", "SWE/DE"),
        ("Forward Deployed Engineer", "SWE/DE"),
        # Palantir's own more specific "Forward Deployed <X> Engineer"
        # titles already route correctly via their own compound keyword
        # (confirmed against Palantir's live board) -- no keyword-list
        # change needed for these, just confirming they still work.
        ("Forward Deployed Software Engineer", "SWE/DE"),
        ("Forward Deployed AI Engineer", "DS/ML/Algos"),
        ("Forward Deployed Infrastructure Engineer - UK Government", "SRE/DevOps"),
        # Surfaced by the run summary's unmatched-titles report (2026-09-27):
        # all were noise before.
        ("Software Engineering Internship (C++ or Python) - Summer 2027", "SWE/DE"),
        ("Director, Software Engineering", "SWE/DE"),
        ("Intern, Software Development Engineer [PSET-Access-ENG]", "SWE/DE"),
        ("Sr SW Engineer", "SWE/DE"),
        ("Staff Fullstack Engineer, User Auth Experience", "SWE/DE"),
        ("Android Engineer, Terminal", "SWE/DE"),
        ("iOS Engineer, Government Products", "SWE/DE"),
        ("Senior Java Engineer", "SWE/DE"),
        ("Python Engineer | Python Performance", "SWE/DE"),
        ("Team Lead, Data Engineering", "SWE/DE"),
        ("Forward-Deployed Engineer", "SWE/DE"),
        ("Manager, Forward Deployed Engineering", "SWE/DE"),
        ("Data Science Intern", "DS/ML/Algos"),
        # Surfaced by a sweep of every board's unmatched titles (2026-10-17):
        # all were noise before.
        ("Staff Back-end Engineer (Rocket Pay)", "SWE/DE"),
        ("Sr. Staff Front-end Engineer  (Global Operations Technology)", "SWE/DE"),
        ("Front End Engineer, Marketing", "SWE/DE"),
        ("Server-Side Engineer (C++) - Pre-Trade Risk Technology", "SWE/DE"),
        ("Senior C++ Engineer - High Frequency Trading", "SWE/DE"),
        ("Kdb+ Engineer - Systematic Data Platform", "SWE/DE"),
        ("Product Engineer, Computer Use", "SWE/DE"),
        ("Growth Engineer", "SWE/DE"),
        ("Staff Web Engineer", "SWE/DE"),
        ("Blockchain Engineer - Binance Wallet", "SWE/DE"),
        ("Flutter Engineer (iOS)", "SWE/DE"),
        ("Tools & Compilers Research and Development", "SWE/DE"),
        ("Trading Engineer - Execution", "SWE/DE"),
        ("Research & Portfolio Management Engineering - Associate", "SWE/DE"),
        ("Senior Cloud Networking Engineer", "SWE/DE"),
        ("Director, Analytics Engineering", "SWE/DE"),
        ("Deep Learning Researcher | Trading Team", "DS/ML/Algos"),
        ("Member of Technical Staff, Post-Training", "DS/ML/Algos"),
        ("AI Scientist - Physics Models", "DS/ML/Algos"),
        ("LLM Scientist, AI for Science", "DS/ML/Algos"),
        ("Campus AI Researcher, PhD/Postdoc (Intern)", "DS/ML/Algos"),
        ("Research MLE (Training Optimization)", "DS/ML/Algos"),
        ("Inference Engineer, Robotics", "DS/ML/Algos"),
        ("AI Agent  Engineer", "DS/ML/Algos"),  # runs of spaces collapse
        ("Research Engineering Lead", "DS/ML/Algos"),
        ("Experienced Options Trader – Singapore Office", "QT/QR"),
        ("Graduate Trader", "QT/QR"),
        ("Systematic Trader", "QT/QR"),
        ("Futures & Options Trading Analyst Intern - Summer 2027", "QT/QR"),
        ("Trading Intern", "QT/QR"),
        ("Electronic Trader Analyst", "QT/QR"),
        ("Execution Trader", "QT/QR"),
        ("Linux Engineer", "SRE/DevOps"),
        ("Trading Desk Operations Engineer", "SRE/DevOps"),
        ("Systematic Production Support Engineer", "SRE/DevOps"),
        ("HPC Operations Engineer", "SRE/DevOps"),
        ("Network Operations Engineer (AWS)", "SRE/DevOps"),
        ("Senior Database Administrator (DBA), Infra", "SRE/DevOps"),
        ("Lead Database Engineer", "SRE/DevOps"),
        ("Cloud Infra Engineer", "SRE/DevOps"),
        ("2027 – Internship, Infrastructure Engineering", "SRE/DevOps"),
        ("Trading Infrastructure Specialist – Graduate Programme", "SRE/DevOps"),
        # Generic senior titles are a fallback after every category.
        ("Engineering Lead / Manager, KYC", "SWE/DE"),
        ("Engineering Director, Mobile (iOS/Android)", "SWE/DE"),
        ("Engineering Leader - Payments APAC", "SWE/DE"),
        ("Distinguished Engineer, Architecture & Engineering Excellence", "SWE/DE"),
        ("Principal Engineer, Authentication", "SWE/DE"),
        ("Member of Technical Staff - SDK", "SWE/DE"),
        ("2027 Engineering Summer Analyst", "SWE/DE"),
        ("Engineering Intern (Summer 2027)", "SWE/DE"),
        ("2027 Platform Engineering Intern", "SRE/DevOps"),
        ("Distinguished Engineer, Core DevOps", "SRE/DevOps"),
        ("Staff Engineer, Site Reliability", "SRE/DevOps"),
        ("Member of Technical Staff (AI Infrastructure Engineer)", "SRE/DevOps"),
        # So are bare "analytics" and "data analysis".
        ("Senior Manager, Data Analysis (Pricing)", "DA/BI"),
        ("Software Engineer, Data Analysis Platform", "SWE/DE"),
        ("Machine Learning Engineer, Data Analysis", "DS/ML/Algos"),
        ("Senior Product Analytics Manager - Online Platforms", "DA/BI"),
        ("Analyst (Supply Analytics, Bangkok-based, Relocation provided)", "DA/BI"),
        ("Portfolio Analytics Engineer - Vice President", "SWE/DE"),
        # Found dropped on 2027-01-01.
        ("Al Engineer, Large Language Model", "DS/ML/Algos"),
        ("[Cooperative Internship 2027] Data Internship BKK", "SWE/DE"),
        ("[Cooperative Internship 2027] Data Pipeline Intern BKK", "SWE/DE"),
        ("2027 Enterprise Data Intern", "SWE/DE"),
        ("Data Systems Team Lead", "SWE/DE"),
        ("Technology- Application Development, Summer Analyst, Singapore 2027", "SWE/DE"),
        ("Applications Development Senior Programmer Analyst (Wealth Technology)", "SWE/DE"),
        ("Apps Dev Tech Lead Analyst - C13 - HONG KONG", "SWE/DE"),
        ("FX Client Platforms Engineer - Java (Vice President)", "SWE/DE"),
        ("Manager I, Engineering - Error Tracking", "SWE/DE"),
        ("Manager II, Engineering", "SWE/DE"),
        ("[Summer Internship 2027] Infrastructure Internship BKK", "SRE/DevOps"),
    ],
)
def test_classify_job_routes_to_expected_category(title, expected):
    assert classify_job(_job(title)) == expected


@pytest.mark.parametrize(
    "title",
    [
        "Junior Discretionary Trader",
        "ETF Sales Trader",
        "OTC Trader - Digital Assets",
        "Floor Trader",
        "Repo Trader",
        "Equity Financing Trader, Asia Pacific",
        "Portfolio Finance Trader",
        "Trader Assistant (Working Student)",
        "Commodities Broker Trader",
        "Associate Head of Trader Education",
        "Customer Experience Representative, Active Trader",
        "Sales Execution Trader",
    ],
)
def test_classify_job_keeps_non_quant_traders_as_noise(title):
    assert classify_job(_job(title)) is None


@pytest.mark.parametrize(
    "title",
    [
        "Tax Manager, Quantitative",
        "Senior Quantitative User Researcher",
        "UX Quantitative Research Intern (USA)",
        "Sr Product Manager - Quantitative Growth",
        "Trading Desk Operations, Senior Associate to Director level - Quant Trading Team",
        "Quantitative Accounting Analyst",
    ],
)
def test_classify_job_keeps_quant_qualified_non_quant_jobs_as_noise(title):
    assert classify_job(_job(title)) is None


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Quantitative Researcher - Prediction Markets, Quant Trading", "QT/QR"),
        ("Quantitative Trader (D1 Liquidity)", "QT/QR"),
        # The veto removes only "quant" and "quantitative".
        ("Trading Operations Engineer, Quant Infrastructure", "SRE/DevOps"),
    ],
)
def test_quant_veto_leaves_quant_work_alone(title, expected):
    assert classify_job(_job(title)) == expected


@pytest.mark.parametrize(
    "title",
    [
        "Scientist II - Delivery Marketplace (Multiple Teams)",
        "Scientist II, Tech",
        "Senior Scientist - Mobility Marketplace (Multiple Teams)",
        "Sr Scientist, Tech - Science",
        "Sr Staff Scientist - Mobility Marketplace",
        "Staff Scientist, Marketplace (Multiple Teams)",
        "Sr. Principal Scientist, Stores Economics and Science",
        "Sr Scientist, Agentic AI, AWS Governance",
        "Scientist",
        "Senior Scientist",
        # The plural keyword, from Amazon Japan's new-grad postings.
        "【Class of 2028／Full-Time】Applied Scientists , Amazon Japan Store Tech",
    ],
)
def test_classify_job_routes_leveled_scientists_to_ds_ml(title):
    assert classify_job(_job(title)) == "DS/ML/Algos"


@pytest.mark.parametrize(
    "title",
    [
        "RF Systems Scientist, Leo Antenna Team",
        "Principal Audio Scientist, Fauna",
        "Senior Fabrication R&D Scientist, Center for Quantum Computing",
        "Language Measurement Scientist",
        "Scientist in Residence",
        "Scientists' Liaison",
    ],
)
def test_classify_job_keeps_scientists_named_by_field_as_noise(title):
    assert classify_job(_job(title)) is None


@pytest.mark.parametrize(
    "title",
    [
        "Technical Support Engineering Leader, Singapore",
        "Dedicated Support Engineering Lead",
        "Solutions Engineering Lead",
        "Systems Engineering Lead, New Product Initiatives",
        # Live postings that matched "engineering manager" (2026-10-17).
        "Technical Solutions Engineering Manager",
        "Pre-sales Engineering Manager (Retail & CPG)",
        "Senior Field Engineering Manager - Japan",
        "Sales Engineering Manager, APJ",
        "Systems Engineering Manager",
        "Staff Silicon Product Engineer",
        "Data Center Infrastructure Engineering Program Manager",
        "Senior Product Manager - Interactive Analytics",
        "Product Manager, Data Analysis",
        "Principal, Strategic Finance & Analytics, Acquisition",
        "Advisory Solution Consultant - Data & Analytics",
    ],
)
def test_classify_job_keeps_new_keywords_off_non_engineering_titles(title):
    assert classify_job(_job(title)) is None


@pytest.mark.parametrize(
    "title",
    [
        # Live postings that matched an engineering keyword (2026-12-13).
        "Technical Program Manager, Engineering Excellence",
        "Senior Product Manager, Engineering Acceleration",
        "Product Manager, Software Engineering Productivity",
        "Product Strategy Lead - AI Developer Platform",
        "Developer Product Marketing Manager, Agentic",
        "Hardware Engineering Manager",
        "Data Center - Manufacturing Engineering Manager",
        "Business Systems Engineer",
        "Staff Business Systems Engineer – Tax Technology",
        "Systems Engineer II - R&D Business Systems",
        "Senior Systems Engineer, Legal Systems",
        "Hardware Systems Engineer, Signal Integrity",
        "Staff Validation Systems Engineer, AI Validation",
        "Systems Engineer, Robotaxi",
        "Systems Engineer - Robotics",
        "Senior Systems Engineer, Vehicle Security",
        "Hardware Reliability Engineer Technical Lead",
        "Engineering Manager, Hardware Validation",
        "Application Engineer - Technical Customer Lead",
    ],
)
def test_classify_job_keeps_team_and_hardware_titles_as_noise(title):
    assert classify_job(_job(title)) is None


@pytest.mark.parametrize(
    ("title", "category"),
    [
        ("Manager, Engineering", "SWE/DE"),
        ("Manager, Software Engineering - Payments", "SWE/DE"),
        ("Software Engineer, Business Systems", "SWE/DE"),
        ("Senior Firmware Engineer, FPGA", "SWE/DE"),
        ("Senior Systems Engineer, Virtualization", "SRE/DevOps"),
        ("Machine Learning Engineer, Hardware Engineering Tools", "DS/ML/Algos"),
        ("Site Reliability Engineer, Hardware Fleet", "SRE/DevOps"),
        ("Engineering Manager, Release Validation", "SWE/DE"),
        ("Senior AI Application Engineer, Creator Tools", "SWE/DE"),
        ("Analytics Lead, Full Stack", "DA/BI"),
    ],
)
def test_team_and_hardware_vetoes_leave_real_engineering_titles(title, category):
    assert classify_job(_job(title)) == category


@pytest.mark.parametrize(
    "title",
    [
        "2027 Research Summer Analyst",
        "Global Stock Selection Research – Technical Signals",
        "Senior Member of Research Staff, Optimization",
        "Campus Crypto Researcher (Intern)",
        "Portfolio Researcher",
        "VIE in Research",
    ],
)
def test_classify_job_routes_bare_research_at_trading_firms_to_qt_qr(title):
    assert classify_job(_job(title, company_type="Prop Trading/Hedge Fund")) == "QT/QR"
    # The same title elsewhere is too ambiguous to keep.
    assert classify_job(_job(title, company_type="Fintech")) is None


@pytest.mark.parametrize(
    "title", ["Researcher, Alignment", "Research, General Agents", "Research Intern"]
)
def test_classify_job_routes_bare_research_at_ai_labs_to_ds_ml(title):
    assert classify_job(_job(title, company_type="AI Lab")) == "DS/ML/Algos"


@pytest.mark.parametrize(
    "title,company_type",
    [
        ("Fundamental Researcher - Canvas", "Prop Trading/Hedge Fund"),
        ("Equity Research Analyst, China Industrials", "Prop Trading/Hedge Fund"),
        ("Macro Research Analyst", "Prop Trading/Hedge Fund"),
        ("Client Investment Research Associate", "Prop Trading/Hedge Fund"),
        ("Corporate Access & Research Coordinator", "Prop Trading/Hedge Fund"),
        ("Research Data Expert", "Prop Trading/Hedge Fund"),
        ("Research Economist, Economic Research", "AI Lab"),
        ("Research Program Manager, Governance", "AI Lab"),
        ("User Experience Researcher, Platform", "AI Lab"),
        ("Market Research Lead, ChatGPT", "AI Lab"),
        ("Research Counsel", "AI Lab"),
    ],
)
def test_classify_job_keeps_non_technical_research_as_noise(title, company_type):
    assert classify_job(_job(title, company_type=company_type)) is None


def test_classify_job_ignores_department():
    # Department is deliberately excluded from matching: some boards' department
    # field is a broad org-unit label, not a reliable per-role signal -- e.g. a
    # real "Business Development Manager" posting sat under a department
    # literally named "Quant Management". Matching department too would have
    # wrongly routed it into QT/QR.
    job = _job("Business Development Manager", department="Quant Management")
    assert classify_job(job) is None

    job = _job("Generalist", department="Quantitative Research")
    assert classify_job(job) is None


@pytest.mark.parametrize(
    "title",
    [
        "HR Business Partner",
        "Staff Accountant",
        "Technical Recruiter",
        "Office Manager",
        "Executive Assistant",
        # Customer-facing "Engineer" titles stay noise deliberately -- these
        # are pre-sales/support roles, not the hands-on-code or
        # engineering-management scope SWE/DE was expanded to cover. Unlike
        # "Forward Deployed Engineer" (see the routing test above), neither
        # of these names a hands-on delivery/engineering role.
        "Solutions Engineer, Privy",
        "Senior Support Engineer (GovOps)",
    ],
)
def test_classify_job_returns_none_for_noise(title):
    assert classify_job(_job(title)) is None


def test_classify_job_does_not_match_substring_inside_a_longer_word():
    # "engineer" inside "engineering" must not satisfy the whole-word match --
    # a recruiter for an engineering team is noise, not a job for SWE/DE.
    assert classify_job(_job("Data Engineering Recruiter")) is None


def test_classify_job_vetoes_recruiter_titles_even_with_a_real_keyword():
    # A "Recruiter" title must never route anywhere, regardless of what else
    # it mentions -- both are real postings that were wrongly landing in a
    # category via a bare "quant"/"machine learning" match before this veto.
    assert classify_job(_job("Lead Technical Recruiter (Quant Engineering)")) is None
    assert classify_job(
        _job("Campus Recruiter, Machine Learning and Quantitative Research")
    ) is None


def test_classify_job_does_not_veto_recruiting_as_a_department_qualifier():
    # "Recruiting" (not "recruiter") can trail a genuine IC title as a
    # department-style qualifier -- must not be swept up by the same veto.
    assert classify_job(_job("People Research Scientist, Recruiting")) == "DS/ML/Algos"


def test_classify_job_does_not_veto_recruiting_as_a_leading_qualifier():
    # Same veto-avoidance as above, opposite word order: "Recruiting" can
    # also lead a genuine IC title, naming the org the role supports rather
    # than being the role itself -- confirmed on Anthropic's live Greenhouse
    # board ("Recruiting Analytics Data Engineer", department "People", a
    # real data engineer role, not a recruiter).
    assert classify_job(
        _job("Recruiting Analytics Data Engineer", department="People")
    ) == "SWE/DE"


def test_classify_job_vetoes_legal_engineer_titles():
    # Confirmed on Harvey's live Ashby board: a legal engineer is a lawyer in
    # a customer-facing solutions role; this one matched "engineering manager".
    assert classify_job(_job("Legal Engineering Manager, APAC")) is None
    assert classify_job(_job("Head of Legal Engineering, EMEA")) is None
    assert classify_job(_job("Legal Engineer, Product Specialist")) is None


def test_classify_job_vetoes_solutions_architect_even_with_a_real_keyword():
    # Confirmed on Cloudflare's live Greenhouse board: both titles matched
    # SWE/DE's bare "developer" keyword via their own trailing "(Developer
    # Platform)" team/product name, not because the role is a developer
    # role -- a Solutions Architect title must never route anywhere,
    # regardless of what else it mentions.
    assert classify_job(
        _job("Principal Solutions Architect, APJC (Developer Platform) - Mandarin Speaking")
    ) is None
    assert classify_job(
        _job("Senior Solutions Architect, APJC (Developer Platform) - India Market")
    ) is None
    assert classify_job(_job("Partner Solutions Architect- Service Providers")) is None
    # "Architecture", not just "Architect", is caught by the same veto --
    # confirmed on GitLab's live board ("Manager, Solutions Architecture -
    # East", "Senior Manager, Solutions Architecture, AI & Developer
    # Platform").
    assert classify_job(_job("Manager, Solutions Architecture - East")) is None
    assert classify_job(
        _job("Senior Manager, Solutions Architecture, AI & Developer Platform")
    ) is None


@pytest.mark.parametrize(
    "title",
    [
        "Sr. Product Manager, Data Engineering",
        "Sr. Technical Program Manager, Data Engineering",
        "Data Engineering Solutions Specialist",
        "Product Owner - Data Engineer Platform",
    ],
)
def test_classify_job_keeps_de_for_proper_data_engineering_roles(title):
    # A data-engineering keyword on a PM/pre-sales title names the team.
    assert classify_job(_job(title)) is None


@pytest.mark.parametrize(
    "title",
    [
        "Manager, Data Engineering",  # manages the engineers -- a DE role
        "Data Engineer - Analyst",
        "Technology Associate Programme - Data Engineering",
    ],
)
def test_classify_job_still_routes_real_data_engineering_roles(title):
    assert classify_job(_job(title)) == "SWE/DE"


def test_de_veto_leaves_other_keywords_alone():
    # Only the DE keywords are skipped; another category's keyword still counts.
    title = "Technical Program Manager, Data Engineering & Machine Learning"
    assert classify_job(_job(title)) == "DS/ML/Algos"


@pytest.mark.parametrize(
    "title",
    [
        # Live postings that matched the bare "developer" keyword (2026-10-17):
        # "Developer" names the audience or team, not the job.
        "Developer Advocate",
        "Senior Developer Relations Manager – Cloud Provider AI Factory",
        "Developer Relations Engineer",
        "Senior Developer Success Engineer - West",
        "Developer Support Engineer",
        "Developer Marketing Lead, APAC",
        "Developer Engagement Lead",
        "Senior Social Media Manager, Developer Community",
        "Technical Producer II - VALORANT, Developer Experience",
        "Business Developer",
        "Senior Curriculum Developer & Instructor",
        "Product Manager - Developer Experience",
        "Principal Technical Product Manager - VALORANT, Developer Tooling",
        "Social Media Lead, Developer Audience",
        "Developer GTM Strategy Manager, Technical Programs",
        "Developer/Agency Commercial Lead",
        "Powered Land Developer, Development & Power Projects",
    ],
)
def test_classify_job_keeps_developer_audience_titles_as_noise(title):
    assert classify_job(_job(title)) is None


@pytest.mark.parametrize(
    "title",
    [
        "Developer Experience Engineer, Cyber",  # builds internal tooling
        "Software Engineer, Developer Experience",
        "Senior Back-end Engineer (Developer Experience)",
        "Low Latency C++ Developer",
        "Developer Productivity",
    ],
)
def test_classify_job_still_routes_real_developer_titles(title):
    assert classify_job(_job(title)) == "SWE/DE"


@pytest.mark.parametrize(
    "title",
    [
        "Projects - Data Intern, SBS (Spring 2027)",
        "Client Platforms Engineer Intern - Summer 2027",
        "Principal Product Marketing Manager, Application Development",
        "Technical Program Manager II, Engineering Excellence",
        "Manager I, Engineering – Runtime Security Sensor",
        "Senior Account Executive App Dev, APAC",
    ],
)
def test_classify_job_keeps_lookalikes_of_new_keywords_as_noise(title):
    assert classify_job(_job(title)) is None


@pytest.mark.parametrize("source", ["TikTok", "ByteDance"])
@pytest.mark.parametrize(
    "title,expected",
    [
        ("R&D Engineer, Training Infrastructure", "SWE/DE"),
        ("Recommendation System Architecture Engineer", "SWE/DE"),
        ("AI Infra Optimization Engineer Graduate", "SRE/DevOps"),
        ("AI Infrastructure Optimization Engineer Intern", "SRE/DevOps"),
        ("Cloud Site Relibility Engineer - DCS", "SRE/DevOps"),
    ],
)
def test_classify_job_applies_bytedance_rules_only_to_bytedance_and_tiktok(
    title, expected, source
):
    job = _job(title)
    assert classify_job(job) is None
    assert classify_job(dataclasses.replace(job, source=source)) == expected


def _amazon_job(title, department=""):
    return Job(
        "Amazon", "1", title, department, "Seattle, United States", "https://x", "", _TODAY,
        company_type="Consumer/Marketplace", source="Amazon",
    )


# Real amazon.jobs titles (2026-11-08) that only Amazon's keywords match.
_AMAZON_ONLY_TITLES = [
    ("Software Dev Engineer II, Finance Technology", "SWE/DE"),
    ("SDE II", "SWE/DE"),
    ("Software Development Manager", "SWE/DE"),
    ("Manager, Software Development, Private Brands", "SWE/DE"),
    # Level suffixes fuse onto the abbreviation.
    ("SDE2, Amazon Business - External Integrations", "SWE/DE"),
    ("SDEII - Amazon Linux, EC2 OS - Amazon Linux", "SWE/DE"),
    ("Sr. eSDE - BSPLinux, HW Compute Group", "SWE/DE"),
    ("Sr SDM, AWS Governance", "SWE/DE"),
    # "Engineer" is abbreviated, pluralised, misspelled or left out.
    ("Software Dev Eng, Digital Twin, Amazon Leo", "SWE/DE"),
    ("Software Development Engr II, AWS Kumo - US, AWS Kumo Gaia", "SWE/DE"),
    ("【Class of 2028 & 2029／Internship】Software Development Engineers , Amazon International Stores", "SWE/DE"),
    ("Software Development II", "SWE/DE"),
    ("Software Development Graduate, AWS, 2027 Sydney", "SWE/DE"),
    ("Software Devevelopment Manager, AWS Tax Engine, AWS Invoicing", "SWE/DE"),
    # Management levels precede or replace the function.
    ("Manager III, Software Development, Price Memory", "SWE/DE"),
    ("Sr Manager, Software Dev, Elastic Container Service", "SWE/DE"),
    ("Director, Software Development - Language Foundations, Amazon SW Builder Experience", "SWE/DE"),
    ("Network Dev Engineer II, Corporate Network Core Engineering", "SWE/DE"),
    ("System Development Engineer, ESCAPE", "SRE/DevOps"),
    ("Sr. Systems Development Engineer, Region Services", "SRE/DevOps"),
    ("SysDev Engineer, Amazon Leo", "SRE/DevOps"),
    ("Sr. Manager, Applied Science, Sponsored Products and Brands", "DS/ML/Algos"),
    ("2027 Research Science Internship - United States, PhD Student Science Recruiting", "DS/ML/Algos"),
    ("BIE II, Tax", "DA/BI"),
    ("Business Intel Engineer III, Strategic Initiatives", "DA/BI"),
]


@pytest.mark.parametrize("title,expected", _AMAZON_ONLY_TITLES + [
    # Shared keywords still apply to Amazon jobs.
    ("Software Development Engineer, Prime Video", "SWE/DE"),
    ("Applied Scientist III, AWS Account Management and Governance", "DS/ML/Algos"),
    ("Data Scientist, Leo Customer Terminal", "DS/ML/Algos"),
    ("Business Intelligence Engineer, Amazon Ads", "DA/BI"),
    ("Data Engineer II, Sales Data Services (SDS)", "SWE/DE"),
    # "DCSX" is Devices Sales & Customer Experience, not a data centre.
    ("Software Development Manager, Devices Sales & Customer Experience (DCSX)", "SWE/DE"),
])
def test_classify_job_routes_amazon_titles(title, expected):
    assert classify_job(_amazon_job(title)) == expected


@pytest.mark.parametrize("title", [
    # Data centre, software roles included.
    "Software Development Engineer II, Data Center Software (DC BRIDGE)",
    "Senior Applied Scientist, Amazon Global Data Center Ops Central Insight and Analytics Team",
    "Business Intelligence Engineer, Data Center Capacity Delivery Tooling",
    "Software Development Engineer, Inter Datacenter Network Engineering",
    "Sr. Software Development Engineer, DC Console",
    # The bare "software development" keyword doesn't outrank the noise rules.
    "Manager, Software Development - Data Center Systems, DC Console",
    "Network Development Engineer, Data Center Life Cycle( DCLC)",
    "Optical Network Development Engineer, DCNE",
    "Network Dev Engineer III, InterDC services",
    "Optical Network Development Engineer, DRES",
    "DCOSE Manager, Data Center Operations Support Engineering, ADC-DCOSE",
    "Data Center Engineering Technician, DCEO",
    # Infrastructure Reliability & Quality.
    "Sr. Infrastructure Reliability Engineer, Infrastructure Reliability & Quality",
    "Sr. Hardware Reliability Engineer, Infrastructure Reliability & Quality",
    "Infra Quality Engineer, IRQ (Infrastructure Reliability & Quality)",
    # QA and SDET.
    "Software Engineer in Test , Graviton Team",
    "Software Development Engineer in Test II",
    "SDET, Alexa Shopping",
    "Quality Assurance Engineer II, Amazon Leo",
    "Sr Software Quality Engineering Manager, Quality Team",
    "Software Tester Apprentice (24-month fixed term contract)",
    # Customer-facing, physical security and program management.
    "Delivery Consultant - AI/ML, AWS Professional Services",
    "Senior Delivery Consultant- DevOps, AWS Professional Services",
    "Physical Security Engineer (Design) , Data Center Engineering",
    "Program Manager, Software Development Tools",
    "Senior Technical Program Manager, Leo Commerce TPM",
    "Sr. TPM, Verification Services",
])
def test_classify_job_keeps_amazon_noise_titles_as_noise(title):
    assert classify_job(_amazon_job(title)) is None


@pytest.mark.parametrize("title,expected", [
    (title, None) for title, _category in _AMAZON_ONLY_TITLES
] + [
    # Amazon's noise rules don't apply to other providers either.
    ("Software Development Engineer II, Data Center Software (DC BRIDGE)", "SWE/DE"),
    ("Software Engineer in Test , Graviton Team", "SWE/DE"),
    ("Delivery Consultant - AI/ML, AWS Professional Services", "DS/ML/Algos"),
])
def test_classify_job_applies_amazon_rules_only_to_amazon(title, expected):
    assert classify_job(_job(title)) == expected


# Real amazon.jobs titles (2026-11-08) filed under the "Software Development"
# job family that name neither "software" nor "engineer" in a way any title
# keyword matches.
_AMAZON_FAMILY_TITLES = [
    "Kernel / Hypervisor Engineer, Firecracker",
    "Senior Kernel/Hypervisor Engineer, EC2 Core Compute",
    "Application Builder, Mobile Applications",
    "Tech Lead Eng, AWS Transform, Agentic AI",
    "Programmer/Analyst II, Ship With Amazon",
    "Desenvolvedor de Software II, IES LATECH & GIS",
    "软件开发工程师, 上海, (New graduate or Entry-level Engineer, 0-2 Years)",
]


@pytest.mark.parametrize("title", _AMAZON_FAMILY_TITLES)
def test_classify_job_routes_amazon_software_development_family_to_swe(title):
    assert classify_job(_amazon_job(title, "Software Development")) == "SWE/DE"


@pytest.mark.parametrize("title", _AMAZON_FAMILY_TITLES)
def test_classify_job_needs_the_software_development_family_for_these_titles(title):
    assert classify_job(_amazon_job(title)) is None
    assert classify_job(_amazon_job(title, "Professional Services")) is None


@pytest.mark.parametrize("title,expected", [
    # A title keyword for a more specific category outranks the job family.
    ("Applied Scientist II, Alexa AI", "DS/ML/Algos"),
    ("Business Intelligence Engineer, Amazon Ads", "DA/BI"),
    ("System Development Engineer, ESCAPE", "SRE/DevOps"),
])
def test_classify_job_lets_amazon_title_keywords_outrank_the_family(title, expected):
    assert classify_job(_amazon_job(title, "Software Development")) == expected


@pytest.mark.parametrize("title", [
    "Software Development Engineer II, Data Center Software (DC BRIDGE)",
    "Kernel Engineer, Data Center Operating Systems",
    "SDET - Audio, SSG",
    "Software Dev. Engineer in Test, Conversational shopping",
    "Delivery Consultant - AI/ML, AWS Professional Services",
])
def test_classify_job_lets_amazon_noise_outrank_the_family(title):
    assert classify_job(_amazon_job(title, "Software Development")) is None


@pytest.mark.parametrize("title", _AMAZON_FAMILY_TITLES)
def test_classify_job_reads_the_family_only_for_amazon(title):
    # Another provider's "Software Development" department is just a label.
    assert classify_job(_job(title, "Software Development")) is None


@pytest.mark.parametrize("title", [
    # A veto removed one of the title's keywords.
    "Developer Advocate, AWS",
    "Developer Relations Engineer, Amazon Q",
    "Sales Engineering Manager, AWS",
    "Support Engineering Manager, AWS Support",
    "Hardware Product Engineer, Project Kuiper",
    "Product Owner, Data Engineering",
    # A non-engineering role or a customer-facing engineering team.
    "Product Owner, Payments",
    "Solutions Engineering Lead, AWS",
    "Service Delivery Manager, AWS Managed Services",
    "Technical Writer, AWS SDKs",
    # A customer-facing engineer, researcher, designer or writer.
    "Cloud Support Engineer, AWS Support",
    "Sr. Solutions Engineer, AWS Industries",
    "UX Researcher, Alexa",
    "User Experience Researcher II, Prime Video",
    "Content Designer, AWS Console",
])
def test_classify_job_keeps_non_software_titles_out_of_the_amazon_family(title):
    # The job family is the weakest signal; it never overrides the title.
    assert classify_job(_amazon_job(title, "Software Development")) is None


@pytest.mark.parametrize("title", [
    # Amazon's bare phrases name the team on these titles, and "SDM" is
    # Service Delivery Manager.
    "Product Owner, Software Development Tools",
    "Technical Writer, Software Development Kits",
    "Service Delivery Manager (SDM), AWS Managed Services",
    "Product Owners, Software Dev Productivity",
])
def test_classify_job_treats_amazon_bare_phrases_as_team_names_on_non_engineering_titles(title):
    assert classify_job(_amazon_job(title)) is None
    assert classify_job(_amazon_job(title, "Software Development")) is None


@pytest.mark.parametrize("title", [
    "Software Development Engineer, Washington DC",
    "Software Development Engineer - TS/SCI, Washington, DC",
    "SDE II, Washington,DC",
    "Sr. SDE, AWS ProServe Federal, Washington DC Metro",
])
def test_classify_job_reads_washington_dc_as_the_city_not_a_data_centre(title):
    assert classify_job(_amazon_job(title)) == "SWE/DE"


@pytest.mark.parametrize("title", [
    # Plural and hyphenated forms of Amazon's noise.
    "Senior Program Managers, Builder Tools",
    "Network Technicians, Infrastructure",
    "Delivery Consultants - AWS Professional Services",
    "Data-Center Software Engineer",
    "Software Engineer, Data-Centre Automation",
    "SDETs, Alexa Shopping",
    "Software Testers, Kindle",
    "TPMs, Builder Tools",
])
def test_classify_job_keeps_plural_and_hyphenated_amazon_noise_as_noise(title):
    assert classify_job(_amazon_job(title)) is None
    assert classify_job(_amazon_job(title, "Software Development")) is None


@pytest.mark.parametrize("title", [
    "Technical Writer, Developer Documentation",
    "Technical Writer, Data Engineering Platform",
    "Product Managers, Data Engineering",
    "Service Delivery Manager, Platform Engineering",
])
def test_classify_job_doesnt_match_team_keywords_on_non_engineering_titles(title):
    assert classify_job(_job(title)) is None


@pytest.mark.parametrize("title", [
    "Software Development Manager, Devices",  # "Manager" alone isn't a veto
    "Kernel Engineer, Hardware Platforms",  # hardware names the team here
    "Programmer/Analyst II, Customer Service Technology",
])
def test_classify_job_still_routes_amazon_family_titles_without_a_non_software_role(title):
    assert classify_job(_amazon_job(title, "Software Development")) == "SWE/DE"


_SOFTWARE = "Software and Services"
_MLAI = "Machine Learning and AI"
_STUDENTS = "Students"


def _apple_job(title, department=_SOFTWARE):
    return Job(
        "Apple", "1", title, department, "Cupertino, United States", "https://x", "", _TODAY,
        company_type="Consumer/Marketplace", source="Apple",
    )


# Real jobs.apple.com titles (2026-11-16) that no keyword matches, routed by
# the team Apple files them under.
_APPLE_TEAM_TITLES = [
    ("Swift Engineer, Find My", _SOFTWARE, "SWE/DE"),
    ("Linux Kernel Engineer", _SOFTWARE, "SWE/DE"),
    ("Camera Software Frameworks Engineer", _SOFTWARE, "SWE/DE"),
    ("RealityKit Spatial UI Rendering Engineer", _SOFTWARE, "SWE/DE"),
    ("Senior GenAI Engineer, Apple Cloud AI", _SOFTWARE, "SWE/DE"),
    ("Software Architect - Payments", _SOFTWARE, "SWE/DE"),
    ("Principal Data Architect, PostgreSQL Database - Ai & Data Platforms (AiDP)", _SOFTWARE, "SWE/DE"),
    ("Privacy Architect", _SOFTWARE, "SWE/DE"),
    ("Systems Architect, Retail and Marcom Engineering", _SOFTWARE, "SWE/DE"),
    ("Internship - Cellular Protocol", _SOFTWARE, "SWE/DE"),
    ("Imaging Scientist, Camera and Photos", _SOFTWARE, "DS/ML/Algos"),
    ("Senior Motion Scientist - Sensing & Connectivity", _SOFTWARE, "DS/ML/Algos"),
    ("Speech Scientist / Engineer (Interspeech 2022)", _SOFTWARE, "DS/ML/Algos"),
    ("Camera Software (Intern)", _STUDENTS, "SWE/DE"),
    ("Software PhD Internships", _STUDENTS, "SWE/DE"),
    ("Internship - Framebuffer Driver Engineer", _STUDENTS, "SWE/DE"),
    ("CVML Engineer - 3D Reconstruction", _MLAI, "DS/ML/Algos"),
    ("Sr Software Architect Perception Systems", _MLAI, "DS/ML/Algos"),
    ("AIML - Lead Researcher, Foundation Models", _MLAI, "DS/ML/Algos"),
    ("Senior Research Lead", _MLAI, "DS/ML/Algos"),
    ("Internship - Reasoning and agentic capabilities of LLMs", _MLAI, "DS/ML/Algos"),
]


@pytest.mark.parametrize("title,department,expected", _APPLE_TEAM_TITLES)
def test_classify_job_routes_apple_titles_by_team(title, department, expected):
    assert classify_job(_apple_job(title, department)) == expected


@pytest.mark.parametrize("title,department,_expected", _APPLE_TEAM_TITLES)
def test_classify_job_needs_the_apple_team_for_these_titles(title, department, _expected):
    assert classify_job(_apple_job(title, "Hardware")) is None
    # Another provider's department of the same name is just a label.
    assert classify_job(_job(title, department)) is None


@pytest.mark.parametrize("title,expected", [
    ("2027 Apple Internship - Information Systems and Technology", "SWE/DE"),
    ("AI Research Intern - Foundation Models & Multimodal Intelligence", "DS/ML/Algos"),
    ("Internship - AIML Research", "DS/ML/Algos"),
    ("Senior Applied Researcher", "DS/ML/Algos"),
    ("Director of Algorithms, Ads Engineering", "DS/ML/Algos"),
    # "Developer Experience" is Apple's Xcode team, not developer relations.
    ("Profiling Tools Engineer (Xcode Instruments) - Developer Experience", "SWE/DE"),
    ("Site Reliabilitly Engineer - ASE Security", "SRE/DevOps"),  # Apple's typo
    # Apple's data and reporting roles.
    ("Storefront Insights Specialist", "DA/BI"),
    ("Technical Analyst - Insight Team", "DA/BI"),
    ("Supply Chain Solutions Analyst", "DA/BI"),
    ("Applied Data Solutions Program, Internships – Summer 2027", "DA/BI"),
])
def test_classify_job_routes_apple_keyword_titles_in_any_team(title, expected):
    assert classify_job(_apple_job(title, _STUDENTS)) == expected
    assert classify_job(_job(title)) is None


def test_classify_job_puts_apple_analytics_developers_in_da_bi():
    title = "Business Analytics Developer, People Analytics"
    assert classify_job(_apple_job(title)) == "DA/BI"
    # Elsewhere the shared "developer" keyword still makes it SWE/DE.
    assert classify_job(_job(title)) == "SWE/DE"


@pytest.mark.parametrize("title", [
    # QA and SDET, as for Amazon.
    "Software Development Engineer in Test, Creativity Apps (SDET)",
    "Senior Software Developer in Test - Embedded Sensors QE, Core OS",
    "Senior Software Engineer (SDET), Infrastructure Services",
    "Software QE Engineering Manager",
    "Distinguished Engineer – Quality Engineering & Performance, Wallet, Payments & Commerce",
    # Engineering program, project and product managers.
    "Software Engineering Program Manager - visionOS",
    "Engineering Program Manager – Machine Learning Features",
    "EPM Manager, Cloud Infrastructure Engineering Program Management, Apple Services Engineering",
    "Senior Product Manager - Apple Cloud AI/ML",
    # Siri's linguists.
    "Language Engineer (Finnish), Global Siri",
    "Siri Language Engineer (Vietnamese)",
    # Electrical, RF, mechanical-design and chip physical-design work.
    "iPad System EE - Hardware Engineering Intern",
    "RFHW Systems Engineer Intern - Shanghai or Shenzhen",
    "Product Design Engineering Intern-Watch",
    "Tooling Engineering Intern - iPhone",
    "CAD Engineer - Static Timing Analysis & Physical Design",
])
def test_classify_job_keeps_apple_noise_titles_as_noise(title):
    assert classify_job(_apple_job(title)) is None


@pytest.mark.parametrize("title,expected", [
    # Apple's noise doesn't reach other providers.
    ("Software Development Engineer in Test, Creativity Apps (SDET)", "SWE/DE"),
    ("Engineering Program Manager – Machine Learning Features", "DS/ML/Algos"),
    ("RFHW Systems Engineer Intern - Shanghai or Shenzhen", "SRE/DevOps"),
])
def test_classify_job_applies_apple_noise_only_to_apple(title, expected):
    assert classify_job(_job(title)) == expected


# Live cybersecurity postings (2026-12-31), which SWE/DE or DS/ML/Algos used
# to take.
@pytest.mark.parametrize("title", [
    "Cybersecurity Engineer",
    "Cyber Security Engineer",
    "Lead, Cybersecurity Engineer, Singpass",
    "Senior Security Engineer, Detection and Response",
    "Network Security  Engineer",  # runs of spaces collapse
    "Staff Application Security Engineer",
    "Security Engineer (SOC Analyst) - Digital Bank",
    "Staff + Software Security Engineer, Labs",
    "Cloud Infrastructure and Security Engineer (Contract)",
    "Security Engineering Manager, Stores AppSec",
    "Platform Security Engineering Lead, Defense",
    "Security Researcher",
    "Senior Security Research Engineer",
    "Threat Research Engineer, Security Factory: Threat Research",
    "Vulnerability Research Engineer",
    # The team doesn't make it another role.
    "Security Engineer, Forward Deployed Engineering, AWS Forward Deployed Engineering",
    "Security Engineer, Machine Learning Platform",
    # Titles naming a level, with security as the only specialism.
    "Member of Technical Staff (Offensive Security Engineer)",
    "Member of Technical Staff, Cloud & Infrastructure Security",
    "Principal Engineer, Security",
    "Staff/Senior Staff Engineer, Offensive Security",
    "Engineering Manager, Enterprise Security",
    "Engineering Manager, Security (Cloud, Infrastructure & Application Security)",
    "Threat Detection and Response Engineering Manager",
])
@pytest.mark.parametrize("company_type", ["", "AI Lab", "Prop Trading/Hedge Fund"])
def test_classify_job_keeps_cybersecurity_jobs_as_noise(title, company_type):
    assert classify_job(_job(title, company_type=company_type)) is None


@pytest.mark.parametrize("title,expected", [
    # A software, data, ML or infrastructure job on a security team.
    ("Backend Engineer - Business Security (2027 Graduate)", "SWE/DE"),
    ("Staff Back-end Engineer (Security Service Engineering)", "SWE/DE"),
    ("Senior Software Engineering Manager, Security Engineering", "SWE/DE"),
    ("Cyber Security Software Engineer (Linux)", "SWE/DE"),
    ("Security Software Developer", "SWE/DE"),
    ("Member of Technical Staff (Software Engineer, Security)", "SWE/DE"),
    ("DevOps Software Engineer - Security Research, SEAR", "SWE/DE"),
    ("Data Engineer (Cybersecurity)", "SWE/DE"),
    ("Security Analytics Engineer - TikTok Shop", "SWE/DE"),
    ("Forward Deployed Engineer - Cybersecurity - SGP", "SWE/DE"),
    ("Network Engineer, Security", "SWE/DE"),
    ("Senior Java Engineer - Security - Elasticsearch", "SWE/DE"),
    ("Senior Machine Learning Engineer, TikTok BRIC Account Security (Singapore)", "DS/ML/Algos"),
    ("Research Engineer, Cybersecurity RL", "DS/ML/Algos"),
    ("Site Reliability Engineer, Security", "SRE/DevOps"),
    # A second role after a slash.
    ("Security Engineer / Research Engineer, RL Security", "DS/ML/Algos"),
    # Security shares the team, or names the software being built.
    ("Senior Engineering Manager, Platform & Security", "SWE/DE"),
    ("Senior Member of Technical Staff, Safety and Security for Agents", "SWE/DE"),
    ("Staff Engineer, Security Platform Development", "SWE/DE"),
    ("Engineering Manager, Cybersecurity Products", "SWE/DE"),
    # Securities are not security.
    ("Principal FPGA Engineer-Institutional Securities Technology", "SWE/DE"),
    ("Engineering Manager, Securities Lending", "SWE/DE"),
])
def test_classify_job_keeps_other_jobs_on_security_teams(title, expected):
    assert classify_job(_job(title)) == expected


@pytest.mark.parametrize("title,department", [
    ("Sr Security Operations (SecOps) Engineer", _SOFTWARE),
    ("Platform Security Certification Engineer", _SOFTWARE),
    ("Information Security Internship Program (FY27 Summer Intake)", _SOFTWARE),
    ("2027 Apple Internship - Information Systems and Technology (Security)", _SOFTWARE),
    ("Cellular Baseband Security Research Intern", _SOFTWARE),
    ("Offensive Security Researcher, SEAR", _SOFTWARE),
    ("Offensive Security Research Manager", _SOFTWARE),
    ("Vulnerability Researcher", _SOFTWARE),
    ("Senior Security Engineer, Data Center Network", _SOFTWARE),
    ("AI Security Architect - ARC, AIS", _MLAI),
    ("Sr Security Incident Response Engineer, AIS", _MLAI),
])
def test_apple_teams_dont_route_cybersecurity_jobs(title, department):
    assert classify_job(_apple_job(title, department)) is None


@pytest.mark.parametrize("title", [
    "Security Engineer, AWS Security",
    "Agentic Engineer - Security, US Amazon Dedicated Cloud Security",
])
def test_amazon_job_family_doesnt_route_cybersecurity_jobs(title):
    assert classify_job(_amazon_job(title, "Software Development")) is None


@pytest.mark.parametrize("title,expected", [
    # "EE&P" is an IS&T team, not electrical engineering.
    ("Frontend Engineer, EE&P - IS&T Early Career", "SWE/DE"),
    # A keyword routes a title the team fallback would refuse.
    ("Pre-Silicon ML and Compute Framework Engineer, Graphics, Games and ML", "DS/ML/Algos"),
    ("Engineering Intern (AI/ML & Automation) for Hardware - Shanghai", "DS/ML/Algos"),
    ("Software Engineering Intern – AI Tools for Hardware Engineering", "SWE/DE"),
])
def test_classify_job_keeps_apple_keyword_titles_near_its_noise(title, expected):
    assert classify_job(_apple_job(title)) == expected


@pytest.mark.parametrize("title,department", [
    # Test, validation, hardware and data-centre work gets no team fallback.
    ("Wireless Testing Engineer", _SOFTWARE),
    ("Modem Validation Engineer, Wireless Technologies & Ecosystems", _SOFTWARE),
    ("Formal Verification Engineer", _STUDENTS),
    ("Hardware System Integration Engineer Intern - AirPods", _STUDENTS),
    ("Manufacturing Design Engineer - Intern", _STUDENTS),
    ("Pre-Silicon Engineer", _MLAI),
    ("Data Center Engineer", _SOFTWARE),
    # Nor do these engineers listed under the software team.
    ("Lab Engineer, Device Services Infrastructure", _SOFTWARE),
    ("IS&T Services Broadcast Engineer, Employee Experience & Productivity", _SOFTWARE),
    ("Senior Manager, Services Regulatory Engineering China", _SOFTWARE),
    ("Human Factors Engineer, AIML Data Operations", _SOFTWARE),
    ("Technical Content Engineer, Claris", _SOFTWARE),
    # The shared vetoes still apply: customer-facing engineers, team names.
    ("Software Application Support Engineer (Java)", _SOFTWARE),
    ("CDN Solutions Engineer", _SOFTWARE),
    ("Technical Partner Engineer - Apple Home, Wireless Technologies & Ecosystems", _SOFTWARE),
    ("Technical Release Manager, Retail and Marcom Engineering", _SOFTWARE),
    # Solution architects are customer-facing; SoC architects are chip work.
    ("Senior Solution Architect, Traffic Infrastructure ASE", _SOFTWARE),
    ("Solution Architect- Customer Engagement", _SOFTWARE),
    ("SoC Security Architect - Platform Architecture", _SOFTWARE),
    ("Data Center Network Architect", _SOFTWARE),
    # Apple's analysts outside data and reporting work.
    ("Business & Financial Operations Analyst - AIML", _SOFTWARE),
    ("Senior Business Operations Analyst, Enterprise Technology Services", _SOFTWARE),
    ("Policy and Compliance Analyst - Apple Ads", _SOFTWARE),
    ("Privacy Compliance Analyst", _SOFTWARE),
    ("Engineering Project Manager (SAP Retail Payments Analyst), IS&T Enterprise Systems", _SOFTWARE),
    # A title that names no engineer, software, research or internship.
    ("App Store Editor (Contract)", _SOFTWARE),
    ("Apple Music Intern", _STUDENTS),
    ("Intern Opportunities at Apple (General) - October 2026 to September 2027", _STUDENTS),
    ("Aesthetics Science Manager, Look Development", _SOFTWARE),
    ("AIML Data Operations - Team Lead", _MLAI),
])
def test_classify_job_keeps_non_software_titles_out_of_apple_teams(title, department):
    assert classify_job(_apple_job(title, department)) is None


# Real Apple internships (2026-11-16) whose titles name a non-tech type.
_APPLE_NON_TECH_INTERNSHIPS = [
    # A shared keyword ("engineering intern") would route this one.
    "CAD Virtuoso Engineering Intern",
    "Hardware Undergrad Engineering Internships",
    "Product Design PhD Internships",
    "Operations Manufacturing Design Undergrad Internships",
    "Home EE Design Intern",
    "PMU Silicon Validation Intern (m/f/d)",
    "GPU Internships - Architecture Validation, Performance Modelling & Platform Architecture",
    "Business, Marketing & Creative Masters Internships",
    "App Store Marketing Intern",
    "Apple Media Products Intern",
    "Internship - Apple Services - France",
    "Legal Internships",
    "MBA Internships",
    "Apple Finance Intern (GBS R2R) - Shanghai",
]


@pytest.mark.parametrize("title", _APPLE_NON_TECH_INTERNSHIPS)
@pytest.mark.parametrize("department", [_SOFTWARE, _STUDENTS, _MLAI])
def test_classify_job_guards_apple_internships_of_a_non_tech_type(title, department):
    assert classify_job(_apple_job(title, department)) is None


def test_classify_job_guards_internships_for_apple_only():
    assert classify_job(_job("CAD Virtuoso Engineering Intern")) == "SWE/DE"


@pytest.mark.parametrize("title,expected", [
    # A non-tech type next to software or ML/AI work stays tech.
    ("Software Engineering Intern – AI Tools for Hardware Engineering", "SWE/DE"),
    ("Engineering Intern (AI/ML & Automation) for Hardware - Shanghai", "DS/ML/Algos"),
    ("Wireless Software & AI/ML Engineer Intern - Beijing", "DS/ML/Algos"),
    ("AI/ML Internship: Self-Improving AI Agents for Cybersecurity, SEAR", "DS/ML/Algos"),
    ("Machine Learning and Artificial Intelligence PhD Internships", "DS/ML/Algos"),
    ("Software Undergrad Engineering Internships", "SWE/DE"),
    # The guard needs an internship: "International" and "Internal" aren't.
    ("International Engineering Lead - Intelligence Features", "SWE/DE"),
    ("Software Engineer, Internal Tools - Media, Graphics & Compute Tech", "SWE/DE"),
])
def test_classify_job_keeps_apple_tech_internships(title, expected):
    assert classify_job(_apple_job(title, _STUDENTS)) == expected
