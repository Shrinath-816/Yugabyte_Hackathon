"""Unit tests for Meko response parsers using real P0.3 spike fixtures (P2.2)."""

from __future__ import annotations

import json
from pathlib import Path

from app.meko.models import (
    PATHS,
    parse_context_result,
    parse_datapack,
    parse_kb_hits,
    parse_memory_add,
    parse_memory_hits,
)

SPIKE_PATH = Path(__file__).resolve().parents[3] / "docs" / "meko_spike_output.json"


def _load_record(test_label: str) -> dict:
    records = json.loads(SPIKE_PATH.read_text(encoding="utf-8"))
    for rec in records:
        if rec["test"] == test_label:
            sc = rec.get("structuredContent")
            if isinstance(sc, dict):
                return sc
            return json.loads(rec["content_texts"][0])
    raise KeyError(f"Spike record {test_label!r} not found")


def test_paths_constant_populated() -> None:
    assert PATHS["context_memory_bucket"] == "$.results.memory"
    assert PATHS["context_conversation_bucket"] == "$.results.conversation.hits"
    assert PATHS["memory_add_ids"] == "$.results[*].id"


def test_parse_t3_memory_add() -> None:
    add_raw = _load_record("T3")
    # First T3 record is conversation_create; fetch memory_add explicitly
    records = json.loads(SPIKE_PATH.read_text(encoding="utf-8"))
    mem_add_raw = next(
        json.loads(r["content_texts"][0])
        for r in records
        if r["test"] == "T3" and r["tool"] == "memory_add"
    )
    ids = parse_memory_add(mem_add_raw)
    assert len(ids) == 1
    assert ids[0] == "bffe5d97-67a2-4f4b-b5d2-1e4ba45ad3b6"
    # Ensure conversation_create raw is valid dict
    assert isinstance(add_raw, dict)


def test_parse_t3_context_search() -> None:
    raw = _load_record("T3.poll.0")
    ctx = parse_context_result(raw)
    assert len(ctx.memory) == 1
    hit = ctx.memory[0]
    assert hit.id == "bffe5d97-67a2-4f4b-b5d2-1e4ba45ad3b6"
    assert "src=SPIKE-T3" in hit.text
    assert hit.score is not None and hit.score > 0
    assert hit.metadata["type"] == "resolution"
    assert ctx.knowledge_base == []
    assert ctx.conversation == []


def test_parse_t3_memory_search() -> None:
    raw = _load_record("T3.memory_scout")
    hits = parse_memory_hits(raw)
    assert len(hits) == 1
    assert hits[0].id == "bffe5d97-67a2-4f4b-b5d2-1e4ba45ad3b6"
    assert hits[0].text
    assert "SPIKE-T3" in hits[0].text


def test_parse_t4_context_after_settle_and_describe() -> None:
    ctx_raw = _load_record("T4.context_after_settle")
    ctx = parse_context_result(ctx_raw)
    assert len(ctx.memory) == 1
    assert ctx.memory[0].id and ctx.memory[0].text
    assert len(ctx.conversation) == 1
    assert ctx.conversation[0].id == "cba05aa2-f46e-777e-6de5-f82f444f332e"
    assert "SSO redirect loop" in ctx.conversation[0].text

    desc_raw = _load_record("T4.describe_with_conv")
    dp = parse_datapack(desc_raw)
    assert dp["datapack_id"] == "37864707-140d-4333-8c89-df9b7137797c"
    assert dp["collective_memory_count"] == 2
    assert dp["knowledge_base_file_count"] == 1
    assert dp["shared_knowledge_count"] == 3
    assert dp["status"] == "active"


def test_parse_t5_kb_search() -> None:
    raw = _load_record("T5.search")
    hits = parse_kb_hits(raw)
    assert len(hits) == 2
    assert all(h.id and h.text for h in hits)
    assert "FIXONCE-SPIKE-KB-TOKEN" in hits[0].text
    assert hits[0].score is not None and hits[0].score > 0.9
    assert hits[1].metadata["source"] == "memory"
