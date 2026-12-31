"""Tag jobs by what they work on, from the title and the described duties.

A tag applies when the title names it, or when enough of the posting's
duties do. A duty is a sentence in which a doing verb leads to the thing
built: "Build and maintain data pipelines". Words alone aren't enough,
because most postings also name tools they'd like, teams they work with and
what the company sells.

`classify_job` still decides which jobs are tracked, and tells an analyst's
title from an engineer's. That kind sets how many duties a tag needs.
"""

import dataclasses
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence

from jobscraper.enrichment.classify_region import is_excluded
from jobscraper.enrichment.classify_roles import classify_job
from jobscraper.models import Job

_SOFTWARE = "SWE/DE"
_ANALYST = "DA/BI"
_AI = "DS/ML/Algos"
_QUANT = "QT/QR"
_INFRA = "SRE/DevOps"

_TRADING_FIRM = "Prop Trading/Hedge Fund"


@dataclasses.dataclass(frozen=True, slots=True)
class Tag:
    """One tag, and what earns it.

    `duties_needed` maps a kind of job to the number of duties that must
    match `duty`; a kind that isn't listed gets the tag from its title only.
    `trading_firm_duties` replaces it at trading firms. `only_for` limits
    the title match to some kinds. A sentence that matches `unless` is never
    one of the tag's duties, and one that matches `whole_duty` always is.
    """

    id: str
    name: str
    area: str
    title: re.Pattern[str]
    duty: re.Pattern[str] | None = None
    duties_needed: Mapping[str, int] = dataclasses.field(default_factory=dict)
    trading_firm_duties: Mapping[str, int] | None = None
    only_for: frozenset[str] | None = None
    unless: re.Pattern[str] | None = None
    whole_duty: re.Pattern[str] | None = None


def _tag(
    tag_id: str,
    name: str,
    area: str,
    title: str,
    duty: str | None = None,
    needed: Mapping[str, int] | None = None,
    *,
    at_trading_firms: Mapping[str, int] | None = None,
    only_for: Iterable[str] | None = None,
    unless: str | None = None,
    whole_duty: str | None = None,
) -> Tag:
    return Tag(
        tag_id,
        name,
        area,
        re.compile(title, re.IGNORECASE),
        re.compile(duty, re.IGNORECASE) if duty else None,
        needed or {},
        at_trading_firms,
        frozenset(only_for) if only_for else None,
        re.compile(unless, re.IGNORECASE) if unless else None,
        re.compile(whole_duty, re.IGNORECASE) if whole_duty else None,
    )


AREAS = {
    "software": "Software",
    "data": "Data",
    "ai": "AI",
    "trading": "Quant Finance",
    "infrastructure": "Infrastructure",
}

# The practice site shows tags and areas in this order, and its
# `shared/jobs.ts` has the same IDs.
TAGS: tuple[Tag, ...] = (
    # --- Software
    _tag(
        "backend", "Backend", "software",
        r"back[- ]?end|server[- ]side|full[- ]?stack|\bjava (?:engineer|developer)|\bdeveloper\W+java\b|\bapi\b",
        r"back[- ]?end (?:services?|systems?|components?|applications?|infrastructure"
        r"|platforms?|apis?|software|features?)|micro-?services?"
        r"|(?:restful|rest|grpc|graphql|scalable|internal|public) apis?\b"
        r"|server-side|distributed (?:services|systems|backend)",
        {_SOFTWARE: 1},
    ),
    _tag(
        "frontend", "Frontend", "software",
        r"front[- ]?end|full[- ]?stack|\bui (?:\w+ )?engineer|\bweb (?:engineer|developer)|\breact\b(?! native)",
        r"front[- ]?end|user interfaces?|web (?:applications?|apps?|interfaces?|ui)\b"
        r"|\breact\b(?! native)|\bui components?",
        {_SOFTWARE: 1},
    ),
    _tag("mobile", "Mobile", "software", r"\bmobile\b|\bandroid\b|\bios\b|flutter|react native"),
    _tag(
        "blockchain", "Blockchain", "software",
        r"blockchain|on-?chain|smart contract|web3|\bdex\b|\bdefi\b|solidity|wallet",
        r"blockchains?|on-?chain|smart contracts?|\bdefi\b|\bdapps?\b",
        {_SOFTWARE: 1, _AI: 1, _QUANT: 2, _INFRA: 1},
    ),
    _tag(
        "embedded", "Embedded & FPGA", "software",
        r"\bfpga\b|firmware|embedded (?!insights)|device driver|\brtl\b",
    ),
    _tag("security", "Security", "software", r"security|cyber(?![- ]physical)|cryptograph"),
    _tag("forward-deployed", "Forward Deployed", "software", r"forward[- ]?deployed|\bfde\b"),
    _tag(
        "developer-tools", "Developer Tools", "software",
        r"developer (?:tools?|platform|productivity|experience|infrastructure)|r&d efficiency"
        r"|tooling|compiler|build (?:systems?|tools?|platforms?)|\bsdk\b|engineering productivity",
    ),
    _tag("general-software", "General Software", "software", r"(?!)"),
    # --- Data
    _tag(
        "data-engineering", "Data Engineering", "data",
        r"data engineer|\betl\b|analytics engineer|data warehouse|data development|data pipeline",
        # "Automated testing pipelines" and "scalable ML pipelines" aren't data work.
        r"(?:data|etl|elt|ingestion|batch|streaming|spark|airflow|automated|scalable|reliable"
        r"|robust)\W+(?:(?!test|eval|train|infer|deploy|release|build|model|ml\b|ci\b)\w+\W+){0,2}"
        r"pipelines?|\be(?:tl|lt)s?\b|data ?warehous\w*|data ?marts?"
        r"|data ?lakes?|lakehouse|data models?\b|data model+ing|data infrastructure"
        r"|data ingestion|\bdags?\b|\bdbt\b",
        {_ANALYST: 1, _SOFTWARE: 2, _AI: 2, _INFRA: 2},
        unless=r"(?:sales|deal|hiring|talent|revenue|ci/?cd|rendering|repair|product) pipelines?"
        # An application's own data model isn't data engineering.
        r"|\bapis?\b[^.;]{0,15}data model|^\W*(?:review|guide|set standards|ensure)\b",
        # Korean puts the verb last: "데이터 파이프라인 구축 및 운영".
        whole_duty=r"(?:파이프라인|데이터 ?마트|ETL|DAG|데이터 ?웨어하우스)[^.;]{0,60}"
        r"(?:구축|구현|개발|설계|관리|유지|운영|총괄)",
    ),
    _tag(
        "data-platform", "Data Platform", "data",
        r"data (?:\w+ )?(?:platform|infra|infrastructure)|big data|data management suite"
        r"|stream(?:ing)? (?:platform|compute|data)",
    ),
    _tag(
        "data-science", "Data Science", "data",
        r"data scien|applied scien|\bscientists?\b|statistic",
    ),
    _tag(
        "data-analysis", "Data Analysis", "data",
        r"\banalysts?\b|\banalytics\b|\bdata analysis\b|\binsights?\b",
        only_for=(_ANALYST,),
    ),
    _tag(
        "bi", "BI & Dashboards", "data",
        r"business intelligence|\bbi\b|reporting",
        r"dashboards?|tableau|power ?bi|looker",
        {_ANALYST: 1, _AI: 2},
    ),
    _tag(
        "experimentation", "Experimentation", "data",
        r"experimentation|causal|measurement",
        # Researchers "run experiments" on models, which is something else.
        r"a/b[- /]?(?:n )?test\w*|causal (?:inference|models?)",
        {_ANALYST: 1, _AI: 1},
    ),
    # --- AI
    _tag(
        "machine-learning", "Machine Learning", "ai",
        r"machine learning|\bml\b|\bmle\b|algorithm|\balgo\b|deep learning"
        r"|reinforcement learning|\bnlp\b",
    ),
    _tag(
        "llm", "LLMs & Agents", "ai",
        r"\bllms?\b|\bagents?\b|agentic|gen(?:erative)?[- ]?ai|applied ai|ai engineer"
        r"|foundation model|\brag\b|prompt engineer",
        r"\bllms?\b|\bai agents?\b|agentic|\brag\b|retrieval-augmented|generative ai|genai"
        r"|multi-agent|prompt engineering",
        {_SOFTWARE: 2, _AI: 2},
    ),
    _tag(
        "search-recommendation", "Search & Recommendation", "ai",
        r"recommend|\bsearch\b|\branking\b|\bads? (?:algorithm|ranking|engineer|delivery)",
        r"recommend(?:ation|er) (?:systems?|algorithms?|models?|engines?)"
        r"|\branking (?:models?|systems?|algorithms?)"
        r"|\bsearch (?:engines?\b|relevance|quality|ranking|systems?|algorithms?)|\bctr\b[^.;]{0,20}(?:predict|model|estimat)",
        {_SOFTWARE: 2, _AI: 1},
    ),
    _tag(
        "vision-speech", "Vision & Speech", "ai",
        r"computer vision|\bcv\b|cvml|speech|audio|multimodal|\bocr\b|perception|image|video",
        r"computer vision|speech (?:recognition|synthesis|models?)|\basr\b|\btts\b|\bocr\b"
        r"|(?:image|video) (?:recognition|understanding|generation|classification)"
        r"|multimodal (?:models?|llms?|understanding)|perception (?:models?|systems?|algorithms?)",
        {_AI: 1},
    ),
    _tag(
        "ml-infrastructure", "ML Infrastructure", "ai",
        r"ml(?:ops| platform| infra\w*)"
        r"|(?:machine learning|\bai\b|\bml\b)[ /&\w]{0,12} (?:infra|infrastructure|platform)"
        # A data scientist's "inference" is statistics.
        r"|^(?!.*data scien).*\binference\b|\bgpu\b|training (?:infra|framework)",
        r"(?:\bml|machine learning|training|inference|serving|\bgpu)"
        r" (?:infrastructure|platforms?|clusters?|stacks?|engines?)"
        r"|inference (?:services?|systems?)|training frameworks?|model serving|distributed training|\bmlops\b",
        {_AI: 2, _INFRA: 1},
    ),
    # --- Trading
    _tag(
        "quant-research", "Quant Research", "trading",
        r"quant(?!um)\w* (?:\w+ )?research|(?:quant|alpha|systematic) \w*\s?research",
    ),
    _tag(
        "quant-development", "Quant Development", "trading",
        r"quant(?!um)\w* (?:\w+ )?(?:developer|engineer|dev\b|software)|strats?\b"
        r"|(?:developer|engineer)\W.*\bquant(?!um)|desk (?:developer|engineer)",
    ),
    _tag("trading", "Trading", "trading", r"\btraders?\b|\btrading (?:analyst|intern)"),
    _tag(
        "trading-systems", "Trading Systems", "trading",
        r"trading (?:systems?|platform|technology|infrastructure)"
        r"|(?<!manufacturing )execution (?:platform|systems?)"
        r"|market data|exchange connectivity|matching engine",
        r"trading (?:systems?|platforms?|infrastructure|engines?|applications?|components?|software)"
        r"|order (?:management|execution|routing|matching)|exchange connectivity"
        r"|market data\b|matching engine|execution (?:systems?|algorithms?)",
        {_SOFTWARE: 1, _INFRA: 1},
    ),
    _tag(
        "low-latency", "Low Latency", "trading",
        r"low[- ]latency|high[- ]frequency|\bhft\b|ultra[- ]low",
        r"(?:ultra[- ]?)?low[- ]latency|nanosecond|microsecond|kernel[- ]bypass"
        r"|latency[- ](?:sensitive|critical)",
        # Elsewhere it describes any fast web service.
        at_trading_firms={_SOFTWARE: 1, _INFRA: 1, _QUANT: 1},
    ),
    # --- Infrastructure
    _tag(
        "cloud", "Cloud & Platform", "infrastructure",
        r"\bcloud\b|platform engineer|infrastructure|devops|\binfra\b|kubernetes",
        r"kubernetes|\bk8s\b|terraform|infrastructure[- ]as[- ]code"
        r"|cloud (?:infrastructure|platforms?)",
        {_SOFTWARE: 2, _INFRA: 2},
        # "Our API runs on Kubernetes" says what it's built with.
        unless=r"\brun(?:s|ning)? on\b[^.;]{0,40}(?:kubernetes|k8s|cloud)",
    ),
    _tag(
        "reliability", "Reliability", "infrastructure",
        r"reliability|\bsre\b|production engineer|production support",
    ),
    _tag("networking", "Networking", "infrastructure", r"\bnetwork"),
    _tag(
        "databases", "Databases & Storage", "infrastructure",
        r"database|\bstorage\b|\bdba\b|postgres|\bmysql\b|kdb",
        r"(?:database|storage) (?:systems?|engines?|infrastructure|clusters?)"
        r"|distributed (?:storage|databases?)|query (?:engine|optimi[sz]er)",
        {_SOFTWARE: 2, _INFRA: 1},
    ),
    _tag("general-infrastructure", "General Infrastructure", "infrastructure", r"(?!)"),
)

# What a tracked job gets when nothing else applies, so that every job can be
# found under some tag.
FALLBACK = {
    _SOFTWARE: "general-software",
    _INFRA: "general-infrastructure",
    _ANALYST: "data-analysis",
    _AI: "machine-learning",
    _QUANT: "quant-research",
}

_SENTENCE_END_RE = re.compile(r"\n+|(?<=[.;])\s+")
_MIN_SENTENCE_CHARS = 20

# What the candidate should bring, not what the job does.
_REQUIREMENT_RE = re.compile(
    r"\byears?\b|\bexperienced?\b|proficien|familiar|knowledge|degree|\bplus\b|preferred"
    r"|track record|\bproven\b|background in|qualification|경험|역량|경력|이해"
    r"|\byou(?:['’]ve| have)\b|ideal candidate|contributions? to|understanding of"
    r"|\b(?:excited|motivated|passionate|interest(?:ed)? in|thrive)\b"
    r"|^\W*(?:strong|excellent|ability|able|solid|deep|understanding|exposure|expertise"
    r"|skilled|comfortable|passion\w*|hands-on|demonstrated|broad|are|have|do you|understand)\b",
    re.IGNORECASE,
)
# What the team or the company does: "Our platform team builds ...".
_TEAM_BLURB_RE = re.compile(
    r"^\W*(?:the|our|this|another)\b[^.]{0,60}\b(?:teams?|organi[sz]ation|department|platform|group"
    r"|engineers|researchers)\b"
    r"|^\W*(?:we|about|at [A-Z]\w+|founded|join)\b",
    re.IGNORECASE,
)
# Someone else's work: "Partner with data engineers to build ...".
_OTHER_TEAM_RE = re.compile(
    r"^\W*(?:[\w &/-]{2,40}:\s*)?(?:you(?:['’]ll| will)? (?:also )?)?(?:closely )?"
    r"(?:partner|work|collaborate|liaise|coordinate|engage|support)\w*\b[^.]{0,120}"
    r"\b(?:engineers?|engineering|teams?|developers?|scientists?)\b",
    re.IGNORECASE,
)
# Searched on the text before the thing built, so it must come first.
_DOING_VERB_RE = re.compile(
    r"\b(?:re)?(?:build|design|develop|maintain|creat|implement|construct|optimi[sz]|own"
    r"|architect|automat|manag|deploy|operat|orchestrat|establish|deliver|writ|engineer"
    r"|ingest|transform|migrat|enhanc|improv|productioni[sz]|scal|train|run|fine-tun|tun"
    r"|program|troubleshoot|configur|administ)(?:e?s|e?d|ing|ning|e|er)?\b[^.;]{0,90}$",
    re.IGNORECASE,
)

# A sentence in this many of a firm's postings, across this many kinds of
# job, describes the company. Tower Research's says "FPGA" on trader jobs.
_BOILERPLATE_POSTINGS = 3
_BOILERPLATE_KINDS = 2


def tag_board(jobs: Sequence[Job]) -> list[tuple[str, ...]]:
    """Return each job's tag IDs: those in its title, in that order, then others.

    Takes a whole board with descriptions, because a sentence the firm
    repeats can only be seen across its postings. A job that isn't tracked
    gets none, and every other job gets at least one.
    """
    kinds = [classify_job(job) for job in jobs]
    sentences = [_sentences(job.description) for job in jobs]
    boilerplate = _boilerplate(kinds, sentences)
    return [
        _tags(job, kind, [text for text in found if text not in boilerplate])
        if kind is not None and not is_excluded(job.location)
        else ()
        for job, kind, found in zip(jobs, kinds, sentences)
    ]


def _tags(job: Job, kind: str, sentences: Iterable[str]) -> tuple[str, ...]:
    title = " ".join(job.title.split())
    duties = [text for text in sentences if _may_be_a_duty(text)]
    by_title, by_duty = [], []
    for tag in TAGS:
        named = tag.title.search(title)
        if named and (tag.only_for is None or kind in tag.only_for):
            by_title.append((named.start(), tag.id))
            continue
        needed = _duties_needed(tag, kind, job.company_type)
        if needed and len(matching_duties(tag, duties)) >= needed:
            by_duty.append(tag.id)
    # Sorted by position only, so tags named at the same place keep TAGS order.
    by_title = [tag_id for _start, tag_id in sorted(by_title, key=lambda named: named[0])]
    return tuple(by_title + by_duty) or (FALLBACK[kind],)


def _duties_needed(tag: Tag, kind: str, company_type: str) -> int:
    """Return how many duties earn the tag, or 0 when only the title can."""
    if tag.trading_firm_duties is not None and company_type == _TRADING_FIRM:
        return tag.trading_firm_duties.get(kind, 0)
    return tag.duties_needed.get(kind, 0)


def matching_duties(tag: Tag, duties: Iterable[str]) -> list[str]:
    """Return the duties in which a doing verb leads to what the tag names."""
    if tag.duty is None:
        return []
    return [
        text
        for text in duties
        if not (tag.unless and tag.unless.search(text))
        and (
            (tag.whole_duty and tag.whole_duty.search(text))
            or any(
                _DOING_VERB_RE.search(text[: match.start()])
                for match in tag.duty.finditer(text)
            )
        )
    ]


def _sentences(description: str) -> list[str]:
    """Split a description into its distinct sentences and list items."""
    parts = (part.strip() for part in _SENTENCE_END_RE.split(description))
    return list(dict.fromkeys(part for part in parts if len(part) > _MIN_SENTENCE_CHARS))


def _may_be_a_duty(text: str) -> bool:
    return not (
        _REQUIREMENT_RE.search(text)
        or _TEAM_BLURB_RE.search(text)
        or _OTHER_TEAM_RE.search(text)
    )


def _boilerplate(
    kinds: Iterable[str | None], sentences: Iterable[list[str]]
) -> frozenset[str]:
    """Find the sentences that a firm repeats across different kinds of job."""
    postings: dict[str, int] = defaultdict(int)
    kinds_seen: dict[str, set[str | None]] = defaultdict(set)
    for kind, found in zip(kinds, sentences):
        for text in found:
            postings[text] += 1
            kinds_seen[text].add(kind)
    return frozenset(
        text
        for text, count in postings.items()
        if count >= _BOILERPLATE_POSTINGS and len(kinds_seen[text]) >= _BOILERPLATE_KINDS
    )


_AREA_BY_TAG = {tag.id: tag.area for tag in TAGS}


def main_area(tags: Sequence[str]) -> str:
    """Return the area of a tracked job's first tag."""
    return _AREA_BY_TAG[tags[0]]
