"""Structured JSON logging setup with contextvars and secret redaction."""

from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import re
import sys
from typing import Any

run_id_var: ContextVar[str | None] = ContextVar("run_id", default=None)
ticket_id_var: ContextVar[str | None] = ContextVar("ticket_id", default=None)
agent_var: ContextVar[str | None] = ContextVar("agent", default=None)

_REDACTED = "[REDACTED]"
_SECRET_KEY_SUBSTRINGS = ("KEY", "TOKEN")
_SECRET_KV_RE = re.compile(
    r"(?i)([\"']?\b[A-Za-z0-9_]*(?:KEY|TOKEN)[A-Za-z0-9_]*[\"']?\s*[:=]\s*)"
    r"(?:\"[^\"]*\"|'[^']*'|[^\s,;}\]]+)"
)


def _is_secret_key(key: Any) -> bool:
    upper = str(key).upper()
    return any(marker in upper for marker in _SECRET_KEY_SUBSTRINGS)


def _redact_text(text: str) -> str:
    return _SECRET_KV_RE.sub(lambda m: f"{m.group(1)}{_REDACTED}", text)


def _redact_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _REDACTED if _is_secret_key(k) else _redact_value(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_value(item) for item in value)
    if isinstance(value, str):
        return _redact_text(value)
    return value


class _JsonFormatter(logging.Formatter):
    """Format log records as single-line JSON with fixed FixOnce fields."""

    def format(self, record: logging.LogRecord) -> str:
        raw_msg = record.getMessage()
        if isinstance(record.msg, dict):
            msg_value: Any = json.dumps(_redact_value(record.msg), default=str)
        elif isinstance(record.args, dict):
            safe_args = _redact_value(record.args)
            try:
                msg_value = _redact_text(str(record.msg) % safe_args)
            except (TypeError, ValueError):
                msg_value = _redact_text(raw_msg)
        else:
            msg_value = _redact_text(raw_msg)

        if record.exc_info:
            msg_value = f"{msg_value}\n{_redact_text(self.formatException(record.exc_info))}"

        payload = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "msg": msg_value,
            "run_id": getattr(record, "run_id", None) or run_id_var.get(),
            "ticket_id": getattr(record, "ticket_id", None) or ticket_id_var.get(),
            "agent": getattr(record, "agent", None) or agent_var.get(),
            "step": getattr(record, "step", None),
        }
        return json.dumps(payload, default=str)


def configure_logging(level: int = logging.INFO) -> None:
    """Configure root logger to emit redacted JSON lines to stdout."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_JsonFormatter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
