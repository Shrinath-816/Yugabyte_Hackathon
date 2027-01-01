"""Unit tests for QuotaGuard (P2.3)."""

from __future__ import annotations

import pytest

from app.meko.quota import QuotaExceeded, QuotaGuard


def test_quota_allows_up_to_limit_and_raises_after() -> None:
    guard = QuotaGuard({"context_search": 2, "memory_add": 1})
    guard.check_and_count("context_search")
    guard.check_and_count("context_search")
    with pytest.raises(QuotaExceeded):
        guard.check_and_count("context_search")

    guard.check_and_count("memory_add")
    with pytest.raises(QuotaExceeded):
        guard.check_and_count("memory_add")


def test_untracked_tool_is_not_blocked() -> None:
    guard = QuotaGuard({"memory_search": 1})
    for _ in range(10):
        guard.check_and_count("datapack_describe")
    snap = guard.snapshot()
    assert snap == {"memory_search": {"used": 0, "limit": 1}}


def test_snapshot_reports_exact_counts() -> None:
    guard = QuotaGuard({"memory_search": 3, "knowledgebase_search": 5})
    guard.check_and_count("memory_search")
    guard.check_and_count("knowledgebase_search")
    guard.check_and_count("knowledgebase_search")
    assert guard.snapshot() == {
        "memory_search": {"used": 1, "limit": 3},
        "knowledgebase_search": {"used": 2, "limit": 5},
    }
