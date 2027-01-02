"""Deterministic memory text formatting, parsing, redaction, and safety checks (P3.2).

Exact formats per §2.1:
    [RESOLUTION] area=<area> | symptoms=<symptom_statement> | cause=<root_cause_summary> | confirm_with=<diagnostic> | fix=<action>(<p1>=<source1>, <p2>=<source2>) | src=<ticket_id>
    [ANTI-PATTERN] area=<area> | symptoms=<symptom_statement> | tried=<action>(<p>=<source>) | result=did not resolve | src=<ticket_id>
    [HUMAN-FIX] area=<area> | symptoms=<symptom_statement> | cause=<human cause> | confirm_with=<diagnostic|none> | fix=<action>(<p>=<source-or-literal>) | author=<author> | src=<ticket_id>
    [CORRECTION] area=<area> | symptoms=<symptom_statement> | supersedes=<memory_id> | reason=<text> | src=<ticket_id>
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Literal

from app.agents.schemas import ParamSource

MemoryKind = Literal["RESOLUTION", "ANTI-PATTERN", "HUMAN-FIX", "CORRECTION"]

_HEADER_RE = re.compile(r"^\[(RESOLUTION|ANTI-PATTERN|HUMAN-FIX|CORRECTION)\]\s*(.*)$")
_CALL_RE = re.compile(r"^([a-zA-Z_][a-zA-Z0-9_]*)\((.*)\)$")
_FORBIDDEN_RE = re.compile(r"\b(F\d\d|S0\d|rc_[a-z_]+)\b")

_IDENTIFYING_ACCOUNT_FIELDS: tuple[str, ...] = (
    "admin_email",
    "custom_domain",
    "company",
    "tenant_id",
    "webhook_endpoint_id",
    "admin_user_id",
    "customer_id",
)

_GENERIC_REDACT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}/\d{1,2}\b"), "<account.cidr>"),
    (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"), "<account.admin_email>"),
    (re.compile(r"\bapp\.[a-z0-9-]+\.com\b", re.IGNORECASE), "<account.custom_domain>"),
    (re.compile(r"\btn_[0-9a-f]{6}\b", re.IGNORECASE), "<account.tenant_id>"),
    (re.compile(r"\bwe_[0-9a-f]{6}\b", re.IGNORECASE), "<account.webhook_endpoint_id>"),
    (re.compile(r"\bu_[0-9a-f]{6}\b", re.IGNORECASE), "<account.admin_user_id>"),
    (re.compile(r"\bC\d{3}\b"), "<account.customer_id>"),
)


@dataclass(frozen=True)
class ParsedMemory:
    """Structured view of a formatted FixOnce memory text."""

    kind: MemoryKind
    area: str
    symptoms: str
    cause: str | None = None
    confirm_with: str | None = None
    fix_action: str | None = None
    fix_params: list[ParamSource] = field(default_factory=list)
    src: str | None = None
    supersedes: str | None = None
    author: str | None = None
    reason: str | None = None


def _clean(value: str) -> str:
    return " ".join(str(value).replace("|", "/").splitlines()).strip()


def _format_params(params: list[ParamSource]) -> str:
    return ", ".join(f"{_clean(p.name)}={_clean(p.source)}" for p in params)


def _format_call(action: str, params: list[ParamSource]) -> str:
    return f"{_clean(action)}({_format_params(params)})"


def build_resolution(
    *,
    area: str,
    symptoms: str,
    cause: str,
    confirm_with: str,
    fix_action: str,
    fix_params: list[ParamSource],
    src: str,
) -> str:
    """Build a [RESOLUTION] memory string."""
    return (
        f"[RESOLUTION] area={_clean(area)} | symptoms={_clean(symptoms)} | "
        f"cause={_clean(cause)} | confirm_with={_clean(confirm_with)} | "
        f"fix={_format_call(fix_action, fix_params)} | src={_clean(src)}"
    )


def build_anti_pattern(
    *,
    area: str,
    symptoms: str,
    tried_action: str,
    tried_params: list[ParamSource],
    src: str,
) -> str:
    """Build an [ANTI-PATTERN] memory string."""
    return (
        f"[ANTI-PATTERN] area={_clean(area)} | symptoms={_clean(symptoms)} | "
        f"tried={_format_call(tried_action, tried_params)} | "
        f"result=did not resolve | src={_clean(src)}"
    )


def build_human_fix(
    *,
    area: str,
    symptoms: str,
    cause: str,
    confirm_with: str | None,
    fix_action: str,
    fix_params: list[ParamSource],
    author: str,
    src: str,
) -> str:
    """Build a [HUMAN-FIX] memory string."""
    confirm = _clean(confirm_with) if confirm_with else "none"
    return (
        f"[HUMAN-FIX] area={_clean(area)} | symptoms={_clean(symptoms)} | "
        f"cause={_clean(cause)} | confirm_with={confirm} | "
        f"fix={_format_call(fix_action, fix_params)} | author={_clean(author)} | "
        f"src={_clean(src)}"
    )


def build_correction(
    *,
    area: str,
    symptoms: str,
    supersedes: str,
    reason: str,
    src: str,
) -> str:
    """Build a [CORRECTION] memory string."""
    return (
        f"[CORRECTION] area={_clean(area)} | symptoms={_clean(symptoms)} | "
        f"supersedes={_clean(supersedes)} | reason={_clean(reason)} | src={_clean(src)}"
    )


def _parse_call(expr: str | None) -> tuple[str | None, list[ParamSource]]:
    if not expr:
        return None, []
    match = _CALL_RE.match(expr.strip())
    if not match:
        return None, []
    action = match.group(1)
    inner = match.group(2).strip()
    if not inner:
        return action, []
    params: list[ParamSource] = []
    for part in inner.split(","):
        if "=" not in part:
            continue
        name, source = part.split("=", 1)
        params.append(ParamSource(name=name.strip(), source=source.strip()))
    return action, params


def parse(text: str) -> ParsedMemory | None:
    """Parse a formatted FixOnce memory string into ParsedMemory, or None if invalid."""
    if not text:
        return None
    header = _HEADER_RE.match(text.strip())
    if not header:
        return None
    kind: MemoryKind = header.group(1)  # type: ignore[assignment]
    body = header.group(2)

    fields: dict[str, str] = {}
    for segment in body.split("|"):
        seg = segment.strip()
        if "=" not in seg:
            continue
        key, val = seg.split("=", 1)
        fields[key.strip()] = val.strip()

    area = fields.get("area")
    symptoms = fields.get("symptoms")
    if area is None or symptoms is None:
        return None

    fix_expr = fields.get("fix") if "fix" in fields else fields.get("tried")
    fix_action, fix_params = _parse_call(fix_expr)

    return ParsedMemory(
        kind=kind,
        area=area,
        symptoms=symptoms,
        cause=fields.get("cause"),
        confirm_with=fields.get("confirm_with"),
        fix_action=fix_action,
        fix_params=fix_params,
        src=fields.get("src"),
        supersedes=fields.get("supersedes"),
        author=fields.get("author"),
        reason=fields.get("reason"),
    )


def _iter_account_secrets(account: dict) -> list[tuple[str, str]]:
    """Return (field_name, literal_value) pairs for customer-identifying account fields."""
    pairs: list[tuple[str, str]] = []
    for field_name in _IDENTIFYING_ACCOUNT_FIELDS:
        val = account.get(field_name)
        if isinstance(val, str) and val.strip():
            pairs.append((field_name, val.strip()))
    for list_field in ("office_cidrs", "ip_allowlist"):
        vals = account.get(list_field)
        if isinstance(vals, list):
            for item in vals:
                if isinstance(item, str) and item.strip():
                    pairs.append((list_field, item.strip()))
    # Replace longest strings first so partial overlaps don't leave fragments.
    pairs.sort(key=lambda item: len(item[1]), reverse=True)
    return pairs


def redact(text: str, account: dict) -> str:
    """Replace customer-specific account values, CIDRs, emails, domains, and IDs with placeholders."""
    result = text
    for field_name, secret_val in _iter_account_secrets(account):
        placeholder = f"<account.{field_name}>"
        pattern = re.compile(re.escape(secret_val), re.IGNORECASE)
        result = pattern.sub(placeholder, result)
    for pattern, placeholder in _GENERIC_REDACT_PATTERNS:
        result = pattern.sub(placeholder, result)
    return result


def ensure_safe(text: str, account: dict) -> None:
    """Raise ValueError if customer identifiers or forbidden GT tokens remain in text."""
    lower = text.lower()
    for field_name, secret_val in _iter_account_secrets(account):
        if len(secret_val) >= 3 and secret_val.lower() in lower:
            raise ValueError(f"Unsafe memory text contains account.{field_name}")
    match = _FORBIDDEN_RE.search(text)
    if match:
        raise ValueError(f"Unsafe memory text contains forbidden token {match.group(0)!r}")
