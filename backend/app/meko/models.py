"""Pydantic models and verified JSON parsers for Meko responses (P2.2).

All JSON paths are copied verbatim from:
    docs/meko_findings.md -> "Decisions" (PATHS) & "Contract Table" (M0 verified).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

# Verified JSON paths — see docs/meko_findings.md#decisions and #contract-table
PATHS: dict[str, str] = {
    "conversation_create_id": "$.id",
    "datapack_create_rest_id": "$.data.datapack_id",
    "memory_add_ids": "$.results[*].id",
    "memory_search_items": "$.results",
    "memory_item_id": "id",
    "memory_item_text": "memory",
    "memory_item_score": "score",
    "memory_item_metadata": "metadata",
    "context_memory_bucket": "$.results.memory",
    "context_kb_bucket": "$.results.knowledge_base",
    "context_conversation_bucket": "$.results.conversation.hits",
    "conv_item_id": "message_id",
    "conv_item_text": "content",
    "conv_item_score": "rerank_score",
    "kb_search_items": "$.results",
    "kb_item_id": "id",
    "kb_item_text": "chunk_text",
    "kb_item_score": "rerank_score",
    "kb_item_metadata": "metadata_filters",
    "datapack_memory_count": "$.memory_count",
    "datapack_collective_count": "$.collective_memory_count",
    "datapack_learnings_count": "$.learnings_count",
    "datapack_kb_file_count": "$.knowledge_base_file_count",
    "datapack_kb_chunk_count": "$.knowledge_chunk_count",
    "datapack_shared_knowledge_count": "$.shared_knowledge_count",
}


class Hit(BaseModel):
    """Normalized retrieval hit from Meko memory, KB, or conversation search."""

    model_config = ConfigDict(extra="allow")

    id: str | None = None
    text: str
    score: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ContextResult(BaseModel):
    """Normalized result from Meko context_search across all three buckets."""

    model_config = ConfigDict(extra="allow")

    memory: list[Hit] = Field(default_factory=list)
    knowledge_base: list[Hit] = Field(default_factory=list)
    conversation: list[Hit] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict)


def _as_dict(raw: Any) -> dict[str, Any]:
    return raw if isinstance(raw, dict) else {}


def _to_float(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    return None


def _parse_memory_item(item: dict[str, Any]) -> Hit:
    meta = item.get(PATHS["memory_item_metadata"])
    return Hit(
        id=item.get(PATHS["memory_item_id"]),
        text=str(item.get(PATHS["memory_item_text"]) or ""),
        score=_to_float(item.get(PATHS["memory_item_score"])),
        metadata=meta if isinstance(meta, dict) else {},
    )


def _parse_kb_item(item: dict[str, Any]) -> Hit:
    meta = item.get(PATHS["kb_item_metadata"])
    return Hit(
        id=item.get(PATHS["kb_item_id"]),
        text=str(item.get(PATHS["kb_item_text"]) or ""),
        score=_to_float(item.get(PATHS["kb_item_score"])),
        metadata=meta if isinstance(meta, dict) else {},
    )


def _parse_conv_item(item: dict[str, Any]) -> Hit:
    meta = {
        k: v
        for k, v in item.items()
        if k in ("conversation_id", "message_id", "user_id", "distance")
    }
    return Hit(
        id=item.get(PATHS["conv_item_id"]) or item.get("id"),
        text=str(item.get(PATHS["conv_item_text"]) or item.get("text") or ""),
        score=_to_float(item.get(PATHS["conv_item_score"])),
        metadata=meta,
    )


def parse_context_result(raw: dict[str, Any]) -> ContextResult:
    """Parse raw Meko context_search JSON into ContextResult."""
    data = _as_dict(raw)
    results = _as_dict(data.get("results"))

    mem_items = results.get("memory")
    memory_hits = [
        _parse_memory_item(item)
        for item in (mem_items if isinstance(mem_items, list) else [])
        if isinstance(item, dict)
    ]

    kb_items = results.get("knowledge_base")
    kb_hits = [
        _parse_kb_item(item)
        for item in (kb_items if isinstance(kb_items, list) else [])
        if isinstance(item, dict)
    ]

    conv_bucket = _as_dict(results.get("conversation"))
    conv_items = conv_bucket.get("hits")
    conv_hits = [
        _parse_conv_item(item)
        for item in (conv_items if isinstance(conv_items, list) else [])
        if isinstance(item, dict)
    ]

    return ContextResult(
        memory=memory_hits,
        knowledge_base=kb_hits,
        conversation=conv_hits,
        raw=data,
    )


def parse_memory_hits(raw: dict[str, Any]) -> list[Hit]:
    """Parse raw Meko memory_search JSON into a list of Hits."""
    data = _as_dict(raw)
    items = data.get("results")
    if not isinstance(items, list):
        return []
    return [_parse_memory_item(item) for item in items if isinstance(item, dict)]


def parse_memory_add(raw: dict[str, Any]) -> list[str]:
    """Extract created memory UUIDs from raw Meko memory_add JSON."""
    data = _as_dict(raw)
    items = data.get("results")
    if not isinstance(items, list):
        return []
    ids: list[str] = []
    for item in items:
        if isinstance(item, dict):
            mid = item.get(PATHS["memory_item_id"])
            if isinstance(mid, str) and mid:
                ids.append(mid)
    return ids


def parse_kb_hits(raw: dict[str, Any]) -> list[Hit]:
    """Parse raw Meko knowledgebase_search JSON into a list of Hits."""
    data = _as_dict(raw)
    items = data.get("results")
    if not isinstance(items, list):
        return []
    return [_parse_kb_item(item) for item in items if isinstance(item, dict)]


def parse_datapack(raw: dict[str, Any]) -> dict[str, Any]:
    """Parse raw Meko datapack_describe or REST create JSON into normalized fields."""
    data = _as_dict(raw)
    nested = _as_dict(data.get("data"))
    datapack_id = data.get("datapack_id") or nested.get("datapack_id") or data.get("id")
    status_obj = _as_dict(data.get("status"))
    return {
        "datapack_id": datapack_id,
        "name": data.get("datapack_name") or nested.get("name") or data.get("name"),
        "memory_count": data.get("memory_count"),
        "collective_memory_count": data.get("collective_memory_count"),
        "learnings_count": data.get("learnings_count"),
        "knowledge_base_file_count": data.get("knowledge_base_file_count"),
        "knowledge_chunk_count": data.get("knowledge_chunk_count"),
        "shared_knowledge_count": data.get("shared_knowledge_count"),
        "status": status_obj.get("status") if status_obj else None,
        "raw": data,
    }
