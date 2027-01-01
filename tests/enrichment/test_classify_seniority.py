"""Tests for seniority.classify_seniority -- keyword tiers and tie-breaks."""

import pytest

from jobscraper.enrichment.classify_seniority import classify_seniority, years_asked


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Software Engineer Intern", "Intern"),
        ("2027 - Internship, Data Engineering", "Intern"),
        ("Graduate Software Developer", "Graduate"),
        ("Entry Level Data Analyst", "Graduate"),
        ("Junior Software Developer (C++)", "Junior"),
        ("Mid-Level Backend Engineer", "Mid"),
        ("Senior Backend Engineer", "Senior"),
        ("Sr. Data Engineer", "Senior"),
        ("Staff Software Engineer", "Staff"),
        ("Principal Engineer", "Principal"),
        ("Lead Database Engineer", "Lead"),
        ("Engineering Manager", "Manager"),
        ("Director of Engineering", "Director/VP/Head"),
        ("VP, Data Science", "Director/VP/Head"),
        ("Head of Data Engineering", "Director/VP/Head"),
        ("Software Engineer", "Unspecified"),
        ("Quantitative Researcher – HFT Futures/Equities", "Unspecified"),
    ],
)
def test_classify_seniority_routes_to_expected_level(title, expected):
    assert classify_seniority(title) == expected


def test_classify_seniority_compound_title_resolves_to_higher_tier():
    # "Senior Manager" and "Senior Staff Engineer" should resolve to the
    # more senior/specific tier, not plain Senior.
    assert classify_seniority("Senior Manager, Data Engineering") == "Manager"
    assert classify_seniority("Senior Staff Engineer") == "Staff"


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Member of Technical Staff", "Unspecified"),
        ("Member of Research Staff", "Unspecified"),
        ("Member of Technical Staff (New Grad)", "Graduate"),
        ("Senior Member of Technical Staff", "Senior"),
        ("Principal Member of Technical Staff", "Principal"),
        ("Member of Technical Staff, Staff Engineer", "Staff"),
    ],
)
def test_classify_seniority_reads_member_of_staff_as_a_job_not_a_level(title, expected):
    assert classify_seniority(title) == expected


def test_classify_seniority_reads_the_years_asked_of_a_member_of_technical_staff():
    asked = "5+ years of software experience"
    assert (
        classify_seniority("Member of Technical Staff", description=asked) == "Senior"
    )
    # NVIDIA's department.
    assert (
        classify_seniority("AI Research Scientist", "Research Staff Member")
        == "Unspecified"
    )


def test_classify_seniority_does_not_match_substring_inside_a_longer_word():
    # "lead" inside "Leadership" must not satisfy the whole-word match.
    assert classify_seniority("Leadership Rotation Network Analyst") == "Unspecified"


def test_classify_seniority_checks_department_too():
    assert classify_seniority("Generalist", department="Internship Program") == "Intern"


def test_classify_seniority_falls_back_to_employment_type_when_title_says_nothing():
    # The real shape this exists for: Jane Street posts its summer
    # internships under the same plain titles as its full-time reqs and
    # says "Summer Internship" only in Greenhouse's "Employment Type"
    # posting metadata (see greenhouse.client._employment_type).
    assert (
        classify_seniority("Data Engineer", "Software Engineering", "Summer Internship")
        == "Intern"
    )
    assert classify_seniority("Quantitative Trader", "", "Winter Co-Op") == "Intern"
    assert (
        classify_seniority("Software Engineer", "", "Full-Time: New Grad") == "Graduate"
    )


def test_classify_seniority_ignores_an_employment_type_with_no_level_wording():
    assert classify_seniority("Data Engineer", "", "Full-Time: Experienced") == "Unspecified"
    assert classify_seniority("Data Engineer", "", "Contractor") == "Unspecified"


def test_classify_seniority_prefers_the_title_over_the_employment_type():
    # Fallback only: a title that already carries a level keeps it, so a
    # board's employment-type field can never demote a stated level.
    assert (
        classify_seniority("Senior Data Engineer", "", "Summer Internship") == "Senior"
    )


@pytest.mark.parametrize(
    "description,expected",
    [
        ("0-2 years of experience in software development", "Graduate"),
        ("- 1+ years of professional experience", "Junior"),
        ("At least 2 years of hands-on work with SQL", "Junior"),
        ("- 3+ years of experience in data engineering", "Senior"),
        ("Minimum 8 yrs experience building distributed systems", "Senior"),
        ("You enjoy working with data.", "Unspecified"),
    ],
)
def test_classify_seniority_falls_back_to_the_years_asked(description, expected):
    assert classify_seniority("Software Engineer", description=description) == expected


def test_classify_seniority_prefers_the_title_and_employment_type_over_years():
    asked = "5+ years of experience"
    assert classify_seniority("Junior Data Engineer", description=asked) == "Junior"
    assert (
        classify_seniority("Data Engineer", "", "Summer Internship", asked) == "Intern"
    )


@pytest.mark.parametrize(
    "description,expected",
    [
        # The main requirement comes first; later ones are for a single skill.
        ("4+ years of experience in Python.\n1+ years of experience in Go.", 4),
        ("2 to 5 years of relevant experience", 2),
        ("1 or 2 years of experience", 2),
        # Written as words, or as both.
        ("At least five years of experience in network engineering", 5),
        ("Three or more years of experience in a similar role", 3),
        ("Zero to two years of professional experience", 0),
        ("One or two years of experience", 2),
        ("A related field and three (3) years of experience in the job offered", 3),
        ("3 or more years of work experience", 3),
        # Offered in place of a degree, so not asked for.
        ("Bachelor's degree, OR 3+ years of relevant work experience", None),
        ("Bachelor's degree, OR 3+ years of work experience.\nIdeally 1-2 years of experience.", 1),
        # A firm's age, and a contract's length.
        ("Founded 12 years ago in Singapore", None),
        ("This is a 2 year contract", None),
        ("Trusted for over 50 years by engineers", None),
        ("A company trip every two years with your engineering team", None),
        ("The result of the ten years of development that went into our tools", None),
        ("Absorb your next two years' worth of experience in 6 months", None),
    ],
)
def test_years_asked(description, expected):
    assert years_asked(description) == expected
