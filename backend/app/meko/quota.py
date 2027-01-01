"""Meko API quota guard preventing free-tier overruns (P2.3)."""

from __future__ import annotations

from app.config import Settings, get_settings

TOOL_LIMIT_FIELDS: dict[str, str] = {
    "context_search": "QUOTA_MAX_CONTEXT_SEARCH",
    "memory_search": "QUOTA_MAX_MEMORY_SEARCH",
    "memory_add": "QUOTA_MAX_MEMORY_ADD",
    "knowledgebase_search": "QUOTA_MAX_KB_SEARCH",
    "conversation_add_message": "QUOTA_MAX_TURNS",
}


class QuotaExceeded(Exception):
    """Raised when a Meko tool call would exceed the configured quota ceiling."""


class QuotaGuard:
    """Process-level counter enforcing per-tool Meko call limits."""

    def __init__(self, limits: dict[str, int]) -> None:
        self._limits = dict(limits)
        self._counts: dict[str, int] = {tool: 0 for tool in self._limits}

    def check_and_count(self, tool: str) -> None:
        """Increment count for tool, or raise QuotaExceeded if limit would be exceeded."""
        limit = self._limits.get(tool)
        if limit is None:
            return
        current = self._counts.get(tool, 0)
        if current + 1 > limit:
            raise QuotaExceeded(
                f"Meko quota exceeded for {tool}: {current}/{limit}"
            )
        self._counts[tool] = current + 1

    def snapshot(self) -> dict[str, dict[str, int]]:
        """Return current used/limit counters per tracked tool."""
        return {
            tool: {"used": self._counts.get(tool, 0), "limit": limit}
            for tool, limit in self._limits.items()
        }


def build_default_limits(settings: Settings | None = None) -> dict[str, int]:
    s = settings or get_settings()
    return {
        tool: int(getattr(s, field_name))
        for tool, field_name in TOOL_LIMIT_FIELDS.items()
    }


_DEFAULT_GUARD: QuotaGuard | None = None


def get_quota_guard() -> QuotaGuard:
    """Return the process-wide singleton QuotaGuard configured from Settings."""
    global _DEFAULT_GUARD
    if _DEFAULT_GUARD is None:
        _DEFAULT_GUARD = QuotaGuard(build_default_limits())
    return _DEFAULT_GUARD
