"""Load and validate checked-in job-board configuration."""

import re
import tomllib
from pathlib import Path
from typing import TypedDict


# Each provider's name in the sheet's source column. Clients stamp it on
# every job and Full Refresh rewrites rows from it, and provider-specific
# classifier rules are keyed by it, so all three read this one table.
PROVIDER_LABELS: dict[str, str] = {
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "ashby": "Ashby",
    "smartrecruiters": "SmartRecruiters",
    "eightfold": "Eightfold",
    # The same vendor's newer search API, so the sheet names it the same.
    "eightfold_pcsx": "Eightfold",
    "recruitee": "Recruitee",
    "amazon": "Amazon",
    "apple": "Apple",
    "tiktok": "TikTok",
    "bytedance": "ByteDance",
    "oracle_recruiting": "Oracle Recruiting",
    "shopee": "Shopee",
}

PROVIDERS: tuple[str, ...] = tuple(PROVIDER_LABELS)

_PACKAGE_BOARD_DIR = Path(__file__).resolve().parent / "company_toml"
DEFAULT_BOARD_DIR = (
    _PACKAGE_BOARD_DIR
    if _PACKAGE_BOARD_DIR.is_dir()
    else Path(__file__).resolve().parents[2] / "company_toml"
)

_REQUIRED_FIELDS = ("token", "firm", "company_type")
_COMMON_FIELDS = frozenset(_REQUIRED_FIELDS)

_SLUG_TOKEN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")
# An amazon.jobs category slug, such as "software-development".
_AMAZON_TOKEN_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
# jobs.apple.com team codes, each optionally narrowed to one sub-team, such
# as "SFTWR,MLAI,STDNT/INTRN".
_APPLE_TOKEN_RE = re.compile(r"^[A-Z0-9]+(?:/[A-Z0-9]+)?(?:,[A-Z0-9]+(?:/[A-Z0-9]+)?)*$")
# lifeattiktok.com city codes, such as "CT_163" (Singapore).
_TIKTOK_TOKEN_RE = re.compile(r"^CT_[0-9]+(?:,CT_[0-9]+)*$")
# An eightfold.ai subdomain, the tenant's careers domain and one location,
# such as "paypal/paypal.com/Singapore".
_EIGHTFOLD_PCSX_TOKEN_RE = re.compile(
    r"^[a-z0-9]+(?:-[a-z0-9]+)*"
    r"/[a-z0-9]+(?:-[a-z0-9]+)*(?:\.[a-z0-9]+(?:-[a-z0-9]+)*)+"
    r"/[A-Za-z]+(?: [A-Za-z]+)*$"
)

# An Oracle Recruiting Cloud tenant's host and its candidate experience
# site number, such as "iaziqy.fa.ocs.oraclecloud.com/CX_1".
_ORACLE_RECRUITING_TOKEN_RE = re.compile(
    r"^[a-z0-9]+(?:-[a-z0-9]+)*(?:\.[a-z0-9]+(?:-[a-z0-9]+)*)*\.oraclecloud\.com"
    r"/CX_[0-9]+$"
)

# Sea's applicant-tracking city IDs, such as "25" (Singapore) or "25,31,29".
_SHOPEE_TOKEN_RE = re.compile(r"^[0-9]+(?:,[0-9]+)*$")


class BoardConfig(TypedDict):
    token: str
    firm: str
    company_type: str


def load_boards(path: Path, provider: str | None = None) -> list[BoardConfig]:
    """Load one provider file and reject unsafe or ambiguous entries."""
    provider = provider or _provider_from_path(path)
    if provider not in PROVIDERS:
        raise ValueError(f"unsupported board provider {provider!r}")

    with open(path, "rb") as file:
        payload = tomllib.load(file)

    unknown_sections = sorted(set(payload) - {"boards"})
    if unknown_sections:
        raise ValueError(
            f"{path.name}: unsupported top-level field(s): "
            f"{', '.join(unknown_sections)}"
        )

    raw_boards = payload.get("boards")
    if not isinstance(raw_boards, list):
        raise ValueError(f"{path.name}: expected [[boards]] to be an array of tables")

    boards: list[BoardConfig] = []
    tokens: dict[str, int] = {}
    for index, raw in enumerate(raw_boards, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"{path.name}: [[boards]] entry #{index} must be a table")

        identifier = raw.get("firm") or raw.get("token") or f"#{index}"
        unknown = sorted(set(raw) - _COMMON_FIELDS)
        if unknown:
            raise ValueError(
                f"{path.name}: [[boards]] entry {identifier!r} has unsupported "
                f"field(s): {', '.join(unknown)}"
            )

        missing = [
            field
            for field in _REQUIRED_FIELDS
            if not isinstance(raw.get(field), str) or not raw[field].strip()
        ]
        if missing:
            raise ValueError(
                f"{path.name}: [[boards]] entry {identifier!r} is missing "
                f"required non-blank string field(s): {', '.join(missing)}"
            )

        for field in _REQUIRED_FIELDS:
            value = raw[field]
            if value != value.strip():
                raise ValueError(
                    f"{path.name}: [[boards]] entry {identifier!r} field "
                    f"{field!r} has surrounding whitespace"
                )

        token = raw["token"]
        _validate_token(path, provider, identifier, token)
        token_key = token.casefold()
        if token_key in tokens:
            raise ValueError(
                f"{path.name}: duplicate token {token!r} in [[boards]] entries "
                f"#{tokens[token_key]} and #{index}"
            )
        tokens[token_key] = index

        board: BoardConfig = {
            "token": token,
            "firm": raw["firm"],
            "company_type": raw["company_type"],
        }
        boards.append(board)

    return boards


def load_all_boards(
    directory: Path = DEFAULT_BOARD_DIR,
) -> dict[str, list[BoardConfig]]:
    """Load every provider and validate firm metadata across files."""
    boards_by_provider = {
        provider: load_boards(directory / f"{provider}_boards.toml", provider)
        for provider in PROVIDERS
    }

    firms: dict[str, tuple[str, str, str]] = {}
    for provider, boards in boards_by_provider.items():
        for board in boards:
            firm_key = board["firm"].casefold()
            previous = firms.get(firm_key)
            if previous is None:
                firms[firm_key] = (board["firm"], board["company_type"], provider)
                continue
            previous_name, previous_type, previous_provider = previous
            if board["firm"] != previous_name:
                raise ValueError(
                    f"firm {board['firm']!r} in {provider}_boards.toml differs in "
                    f"capitalization from {previous_name!r} in "
                    f"{previous_provider}_boards.toml"
                )
            if board["company_type"] != previous_type:
                raise ValueError(
                    f"firm {board['firm']!r} uses company_type "
                    f"{board['company_type']!r} in {provider}_boards.toml but "
                    f"{previous_type!r} in {previous_provider}_boards.toml"
                )

    return boards_by_provider


def _provider_from_path(path: Path) -> str:
    suffix = "_boards"
    if not path.stem.endswith(suffix):
        raise ValueError(
            f"{path.name}: filename must be '<provider>_boards.toml'"
        )
    return path.stem.removesuffix(suffix)


def _validate_token(
    path: Path, provider: str, identifier: object, token: str
) -> None:
    pattern, expected = {
        "amazon": (
            _AMAZON_TOKEN_RE,
            "an amazon.jobs category slug such as 'software-development'",
        ),
        "apple": (
            _APPLE_TOKEN_RE,
            "comma-separated jobs.apple.com team codes, each optionally "
            "with a sub-team, such as 'SFTWR,MLAI,STDNT/INTRN'",
        ),
        "tiktok": (
            _TIKTOK_TOKEN_RE,
            "comma-separated lifeattiktok.com city codes such as 'CT_163'",
        ),
        "bytedance": (
            _TIKTOK_TOKEN_RE,
            "comma-separated ByteDance city codes such as 'CT_163'",
        ),
        "eightfold_pcsx": (
            _EIGHTFOLD_PCSX_TOKEN_RE,
            "an eightfold.ai subdomain, careers domain and location separated "
            "by slashes, such as 'paypal/paypal.com/Singapore'",
        ),
        "oracle_recruiting": (
            _ORACLE_RECRUITING_TOKEN_RE,
            "an oraclecloud.com host and a site number separated by a slash, "
            "such as 'iaziqy.fa.ocs.oraclecloud.com/CX_1'",
        ),
        "shopee": (
            _SHOPEE_TOKEN_RE,
            "comma-separated Sea city IDs such as '25,31,29'",
        ),
    }.get(
        provider,
        (_SLUG_TOKEN_RE, "a URL slug containing only letters, numbers, '.', '_' or '-'"),
    )
    if pattern.fullmatch(token):
        return
    raise ValueError(
        f"{path.name}: [[boards]] entry {identifier!r} has invalid token "
        f"{token!r}; expected {expected}"
    )
