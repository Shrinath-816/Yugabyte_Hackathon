"""Meko MCP client with verified tool wrappers, QuotaGuard, retries, and circuit breaker (P2.3).

All tool names and argument names match docs/meko_findings.md -> Contract Table (M0 verified).
Uses mcp==2.4.1 streamable_http_client + create_mcp_http_client (2-tuple stream yield).
"""

from __future__ import annotations

from contextlib import AsyncExitStack
import json
import logging
import time
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import (
    create_mcp_http_client,
    streamable_http_client,
)
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.config import Settings, get_settings
from app.meko.models import (
    ContextResult,
    Hit,
    parse_context_result,
    parse_kb_hits,
    parse_memory_add,
    parse_memory_hits,
)
from app.meko.null import NullMeko
from app.meko.quota import QuotaExceeded, QuotaGuard, get_quota_guard

logger = logging.getLogger(__name__)


class MekoUnavailable(Exception):
    """Raised in strict mode when Meko MCP cannot connect or transport retries exhaust."""


class MekoToolError(Exception):
    """Raised in strict mode when Meko returns isError=True or an error JSON payload."""


def _is_transport_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return True
    name = type(exc).__name__.lower()
    if any(k in name for k in ("connect", "timeout", "transport", "http", "protocol", "network")):
        return True
    return any(k in msg for k in ("429", "502", "503", "504", "timeout", "connection"))


def _decode_result(result: Any) -> dict[str, Any]:
    """Extract structuredContent or JSON-decoded text content from CallToolResult."""
    sc = getattr(result, "structured_content", None)
    if sc is None:
        sc = getattr(result, "structuredContent", None)
    if isinstance(sc, dict):
        return sc
    texts: list[str] = []
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        if text is not None:
            texts.append(text)
    joined = "\n".join(texts).strip()
    if not joined:
        return {}
    try:
        parsed = json.loads(joined)
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except (json.JSONDecodeError, TypeError):
        return {"text": joined}


class _TransportError(Exception):
    """Internal marker for tenacity retries on transport/429 failures."""


class MekoClient:
    """Async context manager managing one Meko MCP session per run."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        strict: bool = False,
        quota: QuotaGuard | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.strict = strict
        self.quota = quota or get_quota_guard()
        self.degraded: bool = False
        self.consecutive_failures: int = 0
        self.call_log: list[dict[str, Any]] = []
        self._null = NullMeko()
        self._exit_stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None

    async def __aenter__(self) -> "MekoClient":
        stack = AsyncExitStack()
        headers = {
            "Authorization": f"Bearer {self.settings.MEKO_API_KEY}",
            "User-Agent": self.settings.MEKO_USER_AGENT,
        }
        try:
            http_client = await stack.enter_async_context(create_mcp_http_client(headers=headers))
            streams = await stack.enter_async_context(
                streamable_http_client(self.settings.MEKO_MCP_URL, http_client=http_client)
            )
            session = await stack.enter_async_context(ClientSession(streams[0], streams[1]))
            await session.initialize()
            self._exit_stack = stack
            self._session = session
            return self
        except Exception as exc:
            await stack.aclose()
            if self.strict:
                raise MekoUnavailable(f"Failed to connect to Meko MCP: {type(exc).__name__}") from exc
            logger.warning("Meko MCP connection failed; entering degraded mode (%s)", type(exc).__name__)
            self.degraded = True
            return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._exit_stack is not None:
            try:
                await self._exit_stack.aclose()
            finally:
                self._exit_stack = None
                self._session = None

    async def call(self, tool: str, **args: Any) -> dict[str, Any] | None:
        """Call a Meko MCP tool with quota check, retry, and breaker handling.

        Returns None when a non-strict call falls back to NullMeko semantics.
        """
        self.quota.check_and_count(tool)

        if self.degraded or self._session is None:
            if self.strict:
                raise MekoUnavailable(f"Meko session unavailable for {tool}")
            return None

        t0 = time.perf_counter()
        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(3),
                wait=wait_exponential(multiplier=1, min=1, max=8),
                retry=retry_if_exception_type(_TransportError),
                reraise=True,
            ):
                with attempt:
                    try:
                        res = await self._session.call_tool(tool, args)
                    except QuotaExceeded:
                        raise
                    except Exception as exc:
                        if _is_transport_error(exc):
                            raise _TransportError(f"{type(exc).__name__}: {exc}") from exc
                        raise _TransportError(f"{type(exc).__name__}: {exc}") from exc

            latency_ms = round((time.perf_counter() - t0) * 1000, 1)
            payload = _decode_result(res)
            is_err = bool(getattr(res, "is_error", getattr(res, "isError", False)))
            if is_err or (isinstance(payload, dict) and payload.get("error")):
                self.call_log.append({"tool": tool, "latency_ms": latency_ms, "ok": False})
                self.consecutive_failures = 0
                detail = payload.get("error") if isinstance(payload, dict) else "tool_error"
                if self.strict:
                    raise MekoToolError(f"Meko tool {tool} error: {detail}")
                logger.warning("Meko tool %s returned error: %s", tool, detail)
                return None

            self.consecutive_failures = 0
            self.call_log.append({"tool": tool, "latency_ms": latency_ms, "ok": True})
            return payload

        except QuotaExceeded:
            raise
        except MekoToolError:
            raise
        except _TransportError as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000, 1)
            self.call_log.append({"tool": tool, "latency_ms": latency_ms, "ok": False})
            if self.strict:
                raise MekoUnavailable(f"Meko transport failure on {tool}: {exc}") from exc
            self.consecutive_failures += 1
            if self.consecutive_failures >= 3:
                self.degraded = True
            logger.warning(
                "Meko transport failure on %s (consecutive=%d, degraded=%s)",
                tool,
                self.consecutive_failures,
                self.degraded,
            )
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
        args: dict[str, Any] = {
            "agent_id": agent_id,
            "session_id": session_id,
            "datapack_id": datapack_id,
            "title": title,
        }
        if run_id is not None:
            args["run_id"] = run_id
        if metadata is not None:
            args["metadata"] = json.dumps(metadata)
        res = await self.call("conversation_create", **args)
        if res is None:
            return await self._null.conversation_create(
                agent_id=agent_id,
                session_id=session_id,
                datapack_id=datapack_id,
                title=title,
                run_id=run_id,
                metadata=metadata,
            )
        return str(res.get("id") or "")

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
        args: dict[str, Any] = {
            "conversation_id": conversation_id,
            "input": input,
            "output": output,
        }
        if agent_id is not None:
            args["agent_id"] = agent_id
        if datapack_id is not None:
            args["datapack_id"] = datapack_id
        if reasoning is not None:
            args["reasoning"] = reasoning
        if plan is not None:
            args["plan"] = plan
        if metadata is not None:
            args["metadata"] = json.dumps(metadata)
        res = await self.call("conversation_add_message", **args)
        if res is None:
            return await self._null.conversation_add_message(
                conversation_id=conversation_id, input=input, output=output
            )
        return res

    async def conversation_get(
        self,
        *,
        conversation_id: str,
        agent_id: str | None = None,
        datapack_id: str | None = None,
        include_messages: bool = True,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {
            "conversation_id": conversation_id,
            "include_messages": include_messages,
        }
        if agent_id is not None:
            args["agent_id"] = agent_id
        if datapack_id is not None:
            args["datapack_id"] = datapack_id
        res = await self.call("conversation_get", **args)
        if res is None:
            return await self._null.conversation_get(conversation_id=conversation_id)
        return res

    async def context_search(
        self,
        *,
        query: str,
        datapack_id: str,
        conversation_id: str,
        agent_id: str | None = None,
        limit: int = 8,
    ) -> ContextResult:
        args: dict[str, Any] = {
            "query": query,
            "datapack_id": datapack_id,
            "conversation_id": conversation_id,
            "limit": limit,
        }
        if agent_id is not None:
            args["agent_id"] = agent_id
        res = await self.call("context_search", **args)
        if res is None:
            return await self._null.context_search(
                query=query, datapack_id=datapack_id, conversation_id=conversation_id, limit=limit
            )
        return parse_context_result(res)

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
        args: dict[str, Any] = {
            "text": text,
            "datapack_id": datapack_id,
            "conversation_id": conversation_id,
            "agent_id": agent_id,
        }
        if run_id is not None:
            args["run_id"] = run_id
        if metadata is not None:
            args["metadata"] = json.dumps(metadata)
        res = await self.call("memory_add", **args)
        if res is None:
            return []
        return parse_memory_add(res)

    async def memory_search(
        self,
        *,
        query: str,
        datapack_id: str,
        conversation_id: str,
        agent_id: str | None = None,
        limit: int = 5,
    ) -> list[Hit]:
        args: dict[str, Any] = {
            "query": query,
            "datapack_id": datapack_id,
            "conversation_id": conversation_id,
            "limit": limit,
        }
        if agent_id is not None:
            args["agent_id"] = agent_id
        res = await self.call("memory_search", **args)
        if res is None:
            return []
        return parse_memory_hits(res)

    async def memory_promote(
        self,
        *,
        memory_ids: list[str],
        datapack_id: str,
        conversation_id: str,
        agent_id: str = "supervisor",
    ) -> dict[str, Any]:
        res = await self.call(
            "memory_promote",
            memory_ids=memory_ids,
            datapack_id=datapack_id,
            conversation_id=conversation_id,
            agent_id=agent_id,
        )
        if res is None:
            return await self._null.memory_promote(
                memory_ids=memory_ids, datapack_id=datapack_id, conversation_id=conversation_id
            )
        return res

    async def memory_delete_by_id(
        self,
        *,
        memory_id: str,
        datapack_id: str,
        conversation_id: str,
        agent_id: str = "curator",
    ) -> dict[str, Any]:
        res = await self.call(
            "memory_delete_by_id",
            memory_id=memory_id,
            datapack_id=datapack_id,
            conversation_id=conversation_id,
            agent_id=agent_id,
        )
        if res is None:
            return {"deleted": False}
        return res

    async def knowledgebase_search(
        self,
        *,
        query: str,
        datapack_id: str,
        conversation_id: str,
        limit: int = 3,
        agent_id: str | None = None,
    ) -> list[Hit]:
        args: dict[str, Any] = {
            "query": query,
            "datapack_id": datapack_id,
            "conversation_id": conversation_id,
            "limit": limit,
        }
        if agent_id is not None:
            args["agent_id"] = agent_id
        res = await self.call("knowledgebase_search", **args)
        if res is None:
            return []
        return parse_kb_hits(res)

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
        res = await self.call(
            "knowledgebase_upload_document",
            filename=filename,
            size=size,
            content_hash=content_hash,
            conversation_id=conversation_id,
            content_head_base64=content_head_base64,
            datapack_id=datapack_id,
            agent_id=agent_id,
        )
        if res is None:
            return {"already_uploaded": True, "url": "", "fields": {}, "key": ""}
        return res

    async def knowledgebase_document_status(
        self,
        *,
        document_key: str,
        conversation_id: str,
        datapack_id: str,
    ) -> dict[str, Any]:
        res = await self.call(
            "knowledgebase_document_status",
            document_key=document_key,
            conversation_id=conversation_id,
            datapack_id=datapack_id,
        )
        if res is None:
            return {"document_status": "UNKNOWN", "state": "unknown"}
        return res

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
        args: dict[str, Any] = {
            "conversation_id": conversation_id,
            "name": name,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens if total_tokens is None else total_tokens,
        }
        if model is not None:
            args["model"] = model
        if datapack_id is not None:
            args["datapack_id"] = datapack_id
        if message_id is not None:
            args["message_id"] = message_id
        res = await self.call("track_token_usage", **args)
        if res is None:
            return {"recorded": False}
        return res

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
        args: dict[str, Any] = {
            "filename": filename,
            "content_base64": content_base64,
            "content_type": content_type,
            "conversation_id": conversation_id,
            "datapack_id": datapack_id,
        }
        if agent_id is not None:
            args["agent_id"] = agent_id
        res = await self.call("artifact_put", **args)
        if res is None:
            return {"artifact_id": "null-artifact", "content_hash": ""}
        return res

    async def selflearning_status(
        self,
        *,
        datapack_id: str,
        conversation_id: str,
    ) -> dict[str, Any]:
        res = await self.call(
            "selflearning_status",
            datapack_id=datapack_id,
            conversation_id=conversation_id,
        )
        if res is None:
            return await self._null.selflearning_status(
                datapack_id=datapack_id, conversation_id=conversation_id
            )
        return res

    async def selflearning_query_log(
        self,
        *,
        datapack_id: str,
        conversation_id: str,
        band: str = "low",
        page: int = 1,
    ) -> dict[str, Any]:
        res = await self.call(
            "selflearning_query_log",
            datapack_id=datapack_id,
            conversation_id=conversation_id,
            band=band,
            page=page,
        )
        if res is None:
            return await self._null.selflearning_query_log(
                datapack_id=datapack_id, conversation_id=conversation_id, band=band, page=page
            )
        return res

    async def selflearning_verify(
        self,
        *,
        datapack_id: str,
        log_id: str,
        conversation_id: str,
    ) -> dict[str, Any]:
        res = await self.call(
            "selflearning_verify",
            datapack_id=datapack_id,
            log_id=log_id,
            conversation_id=conversation_id,
        )
        if res is None:
            return {"outcome": "skipped"}
        return res

    async def datapack_describe(
        self,
        *,
        datapack_id: str,
        conversation_id: str,
        include_status: bool = True,
    ) -> dict[str, Any]:
        res = await self.call(
            "datapack_describe",
            datapack_id=datapack_id,
            conversation_id=conversation_id,
            include_status=include_status,
        )
        if res is None:
            return await self._null.datapack_describe(
                datapack_id=datapack_id, conversation_id=conversation_id
            )
        return res
