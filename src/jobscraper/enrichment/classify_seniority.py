"""Classify job seniority from the title, employment type or years asked for."""

import re

from jobscraper.enrichment.keywords import contains_keyword

LEVELS: list[tuple[str, tuple[str, ...]]] = [
    (
        "Director/VP/Head",
        ("director", "vp", "vice president", "head of", "chief"),
    ),
    ("Manager", ("manager",)),
    ("Principal", ("principal", "distinguished")),
    ("Staff", ("staff",)),
    ("Lead", ("lead",)),
    ("Senior", ("senior", "sr")),
    ("Mid", ("mid level", "mid-level", "midlevel")),
    ("Junior", ("junior", "jr")),
    ("Intern", ("intern", "internship", "co-op", "working student")),
    (
        "Graduate",
        ("graduate", "new grad", "entry level", "entry-level", "trainee", "campus", "grads"),
    ),
]

# "3+ years", "2-5 yrs", "1 to 3 years". The first number is the least asked.
_YEARS_RE = re.compile(
    r"\b(\d{1,2})\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b"
    r"[^.\n]{0,80}",
    re.IGNORECASE,
)
# Next to the years, this tells experience from a firm's age or a contract.
_EXPERIENCE_RE = re.compile(
    r"experience|work|engineer|develop|industry|professional|hands|building|software",
    re.IGNORECASE,
)
_EXPERIENCE_LEAD_CHARS = 60
# "Bachelor's degree, OR 3+ years" offers the years in place of a degree, so
# it doesn't ask for them. In "1 or 2 years" they are one range.
_ALTERNATIVE_RE = re.compile(
    r"(?<!\d )\bor\b\W*(?:at least |minimum (?:of )?)?$", re.IGNORECASE
)
_MAX_YEARS = 15
_SENIOR_YEARS = 3


def classify_seniority(
    title: str,
    department: str = "",
    employment_type: str = "",
    description: str = "",
) -> str:
    """Return the level the title names, or else the best fallback.

    The employment type comes next, then the years of experience that the
    description asks for: none is Graduate, one or two Junior, more Senior.
    """
    level = _match(f"{title} {department}")
    if level is None and employment_type:
        level = _match(employment_type)
    if level is None and description:
        level = _level_from_years(years_asked(description))
    return level or "Unspecified"


def years_asked(description: str) -> int | None:
    """Return the first years of experience the description asks for, if any.

    Postings list the main requirement first, and later ones are often for a
    single skill or only preferred.
    """
    for match in _YEARS_RE.finditer(description):
        years = int(match.group(1))
        lead = description[max(0, match.start() - _EXPERIENCE_LEAD_CHARS) : match.start()]
        if (
            years <= _MAX_YEARS
            and _EXPERIENCE_RE.search(lead + match.group())
            and not _ALTERNATIVE_RE.search(lead)
        ):
            return years
    return None


def _level_from_years(years: int | None) -> str | None:
    if years is None:
        return None
    if years >= _SENIOR_YEARS:
        return "Senior"
    return "Junior" if years else "Graduate"


def _match(text: str) -> str | None:
    """Return the first matching level, if any."""
    for level, keywords in LEVELS:
        if any(contains_keyword(text, keyword) for keyword in keywords):
            return level
    return None
