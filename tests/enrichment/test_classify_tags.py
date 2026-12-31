"""Tests for classify_tags -- title tags, duties, and what isn't a duty."""

import datetime

import pytest

from jobscraper.enrichment.classify_roles import CATEGORIES, classify_job
from jobscraper.enrichment.classify_tags import FALLBACK, TAGS, main_area, tag_board
from jobscraper.models import Job

_TODAY = datetime.date(2026, 12, 31)
_TRADING = "Prop Trading/Hedge Fund"


def _job(title, description="", company_type="", location="Singapore", job_id="1"):
    return Job(
        "acme", job_id, title, "", location, "https://x", "", _TODAY,
        company_type=company_type, description=description,
    )


def _tags(title, description="", **kwargs):
    [tags] = tag_board([_job(title, description, **kwargs)])
    return set(tags)


def test_tag_ids_and_names_are_unique():
    assert len({tag.id for tag in TAGS}) == len({tag.name for tag in TAGS}) == len(TAGS)


def test_every_kind_of_job_has_a_fallback_tag():
    assert set(FALLBACK) == {category for category, _keywords in CATEGORIES}
    assert set(FALLBACK.values()) <= {tag.id for tag in TAGS}


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Backend Engineer", {"backend"}),
        ("Software Developer - Java", {"backend"}),
        ("Full Stack Engineer", {"backend", "frontend"}),
        ("Senior UI Software Engineer", {"frontend"}),
        ("React Native Developer", {"mobile"}),
        ("FPGA Engineer", {"embedded"}),
        ("Software Engineer, Security", {"security"}),
        ("Forward Deployed Engineer", {"forward-deployed"}),
        ("Software Engineer - Build Platform", {"developer-tools"}),
        ("Data Engineer", {"data-engineering"}),
        ("Data Warehouse Engineer", {"data-engineering"}),
        ("Backend Engineer, Data Infrastructure", {"backend", "data-platform", "cloud"}),
        ("Data Scientist", {"data-science"}),
        ("Business Intelligence Analyst", {"data-analysis", "bi"}),
        ("Machine Learning Engineer", {"machine-learning"}),
        ("AI Engineer", {"llm"}),
        ("Machine Learning Engineer, Recommendation", {"machine-learning", "search-recommendation"}),
        ("AI Inference Engineer", {"ml-infrastructure"}),
        ("Quantitative Researcher", {"quant-research"}),
        ("Quant Developer", {"quant-development"}),
        ("Quantitative Trader", {"trading"}),
        ("Software Engineer, Trading Systems", {"trading-systems"}),
        ("Low Latency C++ Developer", {"low-latency"}),
        ("DevOps Engineer", {"cloud"}),
        ("Site Reliability Engineer", {"reliability"}),
        ("Network Engineer", {"networking"}),
        ("Database Administrator", {"databases"}),
    ],
)
def test_title_names_the_tags(title, expected):
    assert _tags(title) == expected


@pytest.mark.parametrize(
    "title,expected",
    [
        # Statistical inference, factory software and physical systems.
        ("Data Scientist, Causal Inference", {"data-science", "experimentation"}),
        ("Software Engineer, Manufacturing Execution Systems", {"general-software"}),
        ("Systems Engineer (Cyber-Physical Strategy)", {"general-infrastructure"}),
        # "Analyst" is a grade at banks, and quant analysts do quant research.
        ("Applications Developer Technology Lead Analyst", {"general-software"}),
        ("Quantitative Analyst", {"quant-research"}),
        ("FPGA Engineer, Center for Quantum Computing", {"embedded"}),
    ],
)
def test_title_look_alikes(title, expected):
    assert _tags(title) == expected


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Software Engineer", "general-software"),
        ("Systems Engineer", "general-infrastructure"),
        ("Product Analyst", "data-analysis"),
    ],
)
def test_a_plain_title_still_gets_one_tag(title, expected):
    assert _tags(title) == {expected}


def test_untracked_jobs_get_no_tags():
    assert tag_board(
        [_job("Recruiter"), _job("Data Engineer", location="Bengaluru, India")]
    ) == [(), ()]


# --- Duties


@pytest.mark.parametrize(
    "duty",
    [
        "- Build and maintain ETL pipelines that feed the sales reports.",
        "Design the data models and data marts behind our dashboards",
        "- Own the Airflow DAGs for the logistics metrics",
        "- 데이터 파이프라인 구축 및 운영 업무를 담당합니다 (일일 배치 포함)",
    ],
)
def test_one_clear_duty_makes_an_analyst_data_engineering(duty):
    assert "data-engineering" in _tags("Data Analyst", duty)


def test_an_engineer_needs_two_data_duties():
    first = "- Build data pipelines for the order events."
    second = "- Maintain the data warehouse used by finance."
    assert "data-engineering" not in _tags("Software Engineer", first)
    assert "data-engineering" in _tags("Software Engineer", f"{first}\n{second}")


@pytest.mark.parametrize(
    "sentence",
    [
        # What the candidate should bring
        "3+ years building ETL pipelines in a similar role",
        "Experience designing data warehouses is a plus",
        "- Familiar with tools used to build data pipelines",
        "- You have designed and built data pipelines at scale",
        # Another team's work, and the team's or company's own blurb
        "- Work closely with data engineers to build data pipelines",
        "- Cross-team work: Partner with engineering teams to build data pipelines",
        "Our platform team builds the data warehouse for every market.",
        "We build data pipelines that move billions of events.",
        # Other pipelines, and an application's own data model
        "- Manage the sales pipelines for your region with the data team",
        "- Build automated testing pipelines for the mobile app",
        "- Design APIs and data models for the booking flow",
        # A tool that's named without anything being done to it
        "The data warehouse is Snowflake, with dbt on top of it.",
    ],
)
def test_sentences_that_are_not_data_engineering_duties(sentence):
    assert "data-engineering" not in _tags("Data Analyst", sentence)


def test_running_on_kubernetes_is_not_a_cloud_duty():
    text = (
        "- Services built in Go and running on Kubernetes clusters.\n"
        "- Build the API that runs on our cloud infrastructure."
    )
    assert "cloud" not in _tags("Software Engineer", text)


def test_model_experiments_are_not_experimentation():
    assert "experimentation" not in _tags(
        "Research Scientist", "- Design and run experiments on new model architectures."
    )
    assert "experimentation" in _tags(
        "Data Scientist", "- Design and run A/B tests on the checkout page."
    )


def test_low_latency_duties_count_only_at_trading_firms():
    text = "- Build low-latency services that handle orders.\n- Optimize latency-critical code."
    assert "low-latency" in _tags("Software Engineer", text, company_type=_TRADING)
    assert "low-latency" not in _tags("Software Engineer", text, company_type="Big Tech")


def test_a_sentence_repeated_across_kinds_of_job_is_boilerplate():
    # Tower Research's company text put FPGA on its traders.
    text = "Engineers here build ETL pipelines, from research to production."
    titles = ["Data Analyst", "Quantitative Trader", "Software Engineer"]
    jobs = [_job(title, text, job_id=str(i)) for i, title in enumerate(titles)]
    assert "data-engineering" not in tag_board(jobs)[0]
    # The same sentence on one kind of job is that job's duty, however often.
    jobs = [_job("Data Analyst", text, job_id=str(i)) for i in range(3)]
    assert all("data-engineering" in tags for tags in tag_board(jobs))


def test_untracked_postings_help_to_find_boilerplate():
    text = "Engineers here build ETL pipelines, from research to production."
    titles = ["Data Analyst", "Recruiter", "Office Manager"]
    jobs = [_job(title, text, job_id=str(i)) for i, title in enumerate(titles)]
    assert tag_board(jobs) == [("data-analysis",), (), ()]


def test_title_tags_are_in_the_order_the_title_names_them():
    [tags] = tag_board([_job("Machine Learning Engineer, Backend")])
    assert tags == ("machine-learning", "backend")
    [tags] = tag_board([_job("Full Stack Engineer, Data Platform")])
    assert tags == ("backend", "frontend", "data-platform")
    assert main_area(tags) == "software"


def test_title_tags_come_before_duty_tags():
    [tags] = tag_board(
        [_job("Data Scientist, LLM Agents", "- Design and run A/B tests on the assistant.")]
    )
    assert tags == ("data-science", "llm", "experimentation")


def test_every_tracked_title_gets_a_tag():
    titles = [keyword for _category, keywords in CATEGORIES for keyword in keywords]
    jobs = [_job(title, job_id=str(i)) for i, title in enumerate(titles)]
    for job, tags in zip(jobs, tag_board(jobs)):
        assert bool(tags) == (classify_job(job) is not None), job.title
