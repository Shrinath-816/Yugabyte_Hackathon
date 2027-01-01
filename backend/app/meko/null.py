"""NullMeko fallback client returning neutral empty values (P2.3)."""

from __future__ import annotations

from typing import Any

from app.meko.models import ContextResult, Hit


class NullMeko:
    """No-op Meko client implementing the same async interface as MekoClient."""

    def __init__(self) -> None:
        self.degraded: bool = False
        self.call_log: list[dict[str, Any]] = []

    async def __aenter__(self) -> "NullMeko":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    async def conversation_create(
        self,
        *,
        agent_id: str,
        session_id: str,
        datapack_id: str,
        title: str,
        run_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        return "null-conv"

    async def conversation_add_message(
        self,
        *,
        conversation_id: str,
        input: str,
        output: str,
        agent_id: str | None = None,
        datapack_id: str | None = None,
        reasoning: str | None = None,
        plan: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {"status": "accepted", "message_id": "null-msg", "conversation_id": conversation_id}

    async def conversation_get(
        self,
        *,
        conversation_id: str,
        agent_id: str | None = None,
        datapack_id: str | None = None,
        include_messages: bool = True,
    ) -> dict[str, Any]:
        return {"id": conversation_id, "message_count": 0, "messages": []}

    async def context_search(
        self,
        *,
        query: str,
        datapack_id: str,
        conversation_id: str,
        agent_id: str | None = None,
        limit: int = 8,
    ) -> ContextResult:
        return ContextResult(memory=[], knowledge_base=[], conversation=[], raw={})

    async def memory_add(
        self,
        *,
        text: str,
        datapack_id: str,
        conversation_id: str,
        agent_id: str = "curator",
        run_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> list[str]:
        return []

    async def memory_search(
        self,
        *,
        query: str,
        datapack_id: str,
        conversation_id: str,
        agent_id: str | None = None,
        limit: int = 5,
    ) -> list[Hit]:
        return []

    async def memory_promote(
        self,
        *,
        memory_ids: list[str],
        datapack_id: str,
        conversation_id: str,
        agent_id: str = "supervisor",
    ) -> dict[str, Any]:
        return {"inserted_ids": [], "updated_ids": [], "not_found_ids": []}

    async def memory_delete_by_id(
        self,
        *,
        memory_id: str,
        datapack_id: str,
        conversation_id: str,
        agent_id: str = "curator",
    ) -> dict[str, Any]:
        return {"deleted": False, "null_meko": True}

    async def knowledgebase_search(
        self,
        *,
        query: str,
        datapack_id: str,
        conversation_id: str,
        limit: int = 3,
        agent_id: str | None = None,
    ) -> list[Hit]:
        return []

    async def knowledgebase_upload_document(
        self,
        *,
        filename: str,
        size: int,
        content_hash: str,
        conversation_id: str,
        content_head_base64: str,
        datapack_id: str,
        agent_id: str = "supervisor",
    ) -> dict[str, Any]:
        return {"already_uploaded": True, "url": "", "fields": {}, "key": ""}

    async def knowledgebase_document_status(
        self,
        *,
        document_key: str,
        conversation_id: str,
        datapack_id: str,
    ) -> dict[str, Any]:
        return {"document_status": "COMPLETED", "state": "completed"}

    async def track_token_usage(
        self,
        *,
        conversation_id: str,
        name: str,
        input_tokens: int,
        output_tokens: int,
        total_tokens: int | None = None,
        model: str | None = None,
        datapack_id: str | None = None,
        message_id: str | None = None,
    ) -> dict[str, Any]:
        return {"recorded": False}

    async def artifact_put(
        self,
        *,
        filename: str,
        content_base64: str,
        content_type: str,
        conversation_id: str,
        datapack_id: str,
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        return {"artifact_id": "null-artifact", "content_hash": ""}

    async def selflearning_status(
        self,
        *,
        datapack_id: str,
        conversation_id: str,
    ) -> dict[str, Any]:
        return {"quality": {}, "todos": [], "open_fixes": []}

    async def selflearning_query_log(
        self,
        *,
        datapack_id: str,
        conversation_id: str,
        band: str = "low",
        page: int = 1,
    ) -> dict[str, Any]:
        return {"total": 0, "page": page, "has_more": False, "rows": []}

    async def selflearning_verify(
        self,
        *,
        datapack_id: str,
        log_id: str,
        conversation_id: str,
    ) -> dict[str, Any]:
        return {"outcome": "skipped"}

    async def datapack_describe(
        self,
        *,
        datapack_id: str,
        conversation_id: str,
        include_status: bool = True,
    ) -> dict[str, Any]:
        return {
            "datapack_id": datapack_id,
            "memory_count": 0,
            "collective_memory_count": 0,
            "learnings_count": 0,
            "knowledge_base_file_count": 0,
            "knowledge_chunk_count": 0,
            "shared_knowledge_count": 0,
        }
