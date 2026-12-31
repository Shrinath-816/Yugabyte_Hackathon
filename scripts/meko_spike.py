"""Meko MCP/REST verification spike script (P0.3).

Run from backend/:
    uv run python ../scripts/meko_spike.py
Optional flag:
    --tools-only   Run only T1 (list_tools) and write docs/meko_tools.json
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402
from mcp import ClientSession  # noqa: E402
from mcp.client.streamable_http import (  # noqa: E402
    create_mcp_http_client,
    streamable_http_client,
)

from app.config import get_settings  # noqa: E402

DOCS_DIR = ROOT / "docs"
TOOLS_PATH = DOCS_DIR / "meko_tools.json"
OUTPUT_PATH = DOCS_DIR / "meko_spike_output.json"

SPIKE_T3_TEXT = (
    "[RESOLUTION] area=auth | "
    "symptoms=SSO login redirect loop after IdP certificate rotation | "
    "cause=stale IdP certificate fingerprint | "
    "confirm_with=saml_cert_check | "
    "fix=refresh_saml_metadata(tenant_id=account.tenant_id) | "
    "src=SPIKE-T3"
)
SPIKE_T3_QUERY = "users stuck in SSO redirect loop after certificate rotation"


def _scrub(value: Any, secret: str) -> Any:
    """Recursively remove the configured API key from recorded data."""
    if isinstance(value, str):
        if secret and secret in value:
            value = value.replace(secret, "[REDACTED]")
        return value
    if isinstance(value, dict):
        return {k: _scrub(v, secret) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v, secret) for v in value]
    if isinstance(value, tuple):
        return [_scrub(v, secret) for v in value]
    return value


def _extract_texts(result: Any) -> list[str]:
    texts: list[str] = []
    content = getattr(result, "content", None) or []
    for block in content:
        text = getattr(block, "text", None)
        if text is not None:
            texts.append(text)
    return texts


def _extract_payload(record: dict[str, Any]) -> Any:
    """Return structuredContent if present, else JSON-decoded content text."""
    sc = record.get("structuredContent")
    if sc is not None:
        return sc
    texts = record.get("content_texts") or []
    joined = "\n".join(texts).strip()
    if not joined:
        return None
    try:
        return json.loads(joined)
    except (json.JSONDecodeError, TypeError):
        return {"text": joined}


def _first_id(payload: Any, candidates: tuple[str, ...]) -> str | None:
    """Find the first non-empty string ID matching any candidate key."""
    if isinstance(payload, dict):
        for key in candidates:
            val = payload.get(key)
            if isinstance(val, str) and val:
                return val
            if isinstance(val, list) and val and isinstance(val[0], str) and val[0]:
                return val[0]
        for v in payload.values():
            found = _first_id(v, candidates)
            if found:
                return found
    elif isinstance(payload, list):
        for item in payload:
            found = _first_id(item, candidates)
            if found:
                return found
    return None


def _contains_text(payload: Any, needle: str) -> bool:
    if isinstance(payload, str):
        return needle in payload
    if isinstance(payload, dict):
        return any(_contains_text(v, needle) for v in payload.values())
    if isinstance(payload, list):
        return any(_contains_text(v, needle) for v in payload)
    return False


def _find_memory_id_for_needle(payload: Any, needle: str) -> str | None:
    """Find the id field on the dict hit containing needle."""
    if isinstance(payload, dict):
        text_blob = json.dumps(payload, default=str)
        if needle in text_blob:
            for key in ("id", "memory_id"):
                val = payload.get(key)
                if isinstance(val, str) and val:
                    return val
        for v in payload.values():
            found = _find_memory_id_for_needle(v, needle)
            if found:
                return found
    elif isinstance(payload, list):
        for item in payload:
            found = _find_memory_id_for_needle(item, needle)
            if found:
                return found
    return None


def _find_dict_key(payload: Any, key_name: str) -> Any:
    if isinstance(payload, dict):
        if key_name in payload:
            return payload[key_name]
        for v in payload.values():
            found = _find_dict_key(v, key_name)
            if found is not None:
                return found
    elif isinstance(payload, list):
        for item in payload:
            found = _find_dict_key(item, key_name)
            if found is not None:
                return found
    return None


def _looks_like_error_payload(payload: Any) -> bool:
    return isinstance(payload, dict) and bool(payload.get("error"))


async def run_spike(*, tools_only: bool = False) -> int:
    settings = get_settings()
    api_key = settings.MEKO_API_KEY
    if not api_key or api_key == "mko_tkn_xxx":
        print(
            "ERROR: MEKO_API_KEY is missing or still set to the placeholder value. "
            "Configure a valid Meko API key in .env before running this spike."
        )
        return 1
    if not settings.MEKO_ENABLED:
        print("ERROR: MEKO_ENABLED is false in .env. Set MEKO_ENABLED=true to run this spike.")
        return 1

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    tool_map: dict[str, dict[str, Any]] = {}

    headers = {
        "Authorization": f"Bearer {api_key}",
        "User-Agent": settings.MEKO_USER_AGENT,
    }

    def save_outputs() -> None:
        safe_records = _scrub(records, api_key)
        OUTPUT_PATH.write_text(json.dumps(safe_records, indent=2, default=str) + "\n", encoding="utf-8")

    async def call_and_record(
        session: ClientSession,
        test_name: str,
        tool: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        try:
            res = await session.call_tool(tool, arguments)
            latency_ms = round((time.perf_counter() - t0) * 1000, 1)
            sc = getattr(res, "structured_content", None)
            if sc is None:
                sc = getattr(res, "structuredContent", None)
            is_err = bool(getattr(res, "is_error", getattr(res, "isError", False)))
            rec = {
                "test": test_name,
                "tool": tool,
                "arguments": _scrub(arguments, api_key),
                "isError": is_err,
                "structuredContent": _scrub(sc, api_key),
                "content_texts": _scrub(_extract_texts(res), api_key),
                "latency_ms": latency_ms,
            }
        except Exception as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000, 1)
            rec = {
                "test": test_name,
                "tool": tool,
                "arguments": _scrub(arguments, api_key),
                "isError": True,
                "structuredContent": {"exception": _scrub(f"{type(exc).__name__}: {exc}", api_key)},
                "content_texts": [_scrub(f"{type(exc).__name__}: {exc}", api_key)],
                "latency_ms": latency_ms,
            }
        records.append(rec)
        return rec

    async def rest_and_record(
        client: httpx.AsyncClient,
        test_name: str,
        method: str,
        url: str,
        *,
        json_body: dict[str, Any] | None = None,
        data: Any = None,
        files: Any = None,
        args_summary: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        try:
            resp = await client.request(method, url, json=json_body, data=data, files=files)
            latency_ms = round((time.perf_counter() - t0) * 1000, 1)
            body_text = resp.text
            try:
                sc: Any = resp.json()
            except ValueError:
                sc = {"http_status": resp.status_code, "text": body_text[:2000]}
            if isinstance(sc, dict) and "http_status" not in sc:
                sc = {"http_status": resp.status_code, **sc}
            rec = {
                "test": test_name,
                "tool": f"REST {method} {url}",
                "arguments": _scrub(args_summary if args_summary is not None else (json_body or data or {}), api_key),
                "isError": resp.status_code >= 400,
                "structuredContent": _scrub(sc, api_key),
                "content_texts": [_scrub(body_text[:4000], api_key)],
                "latency_ms": latency_ms,
            }
        except Exception as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000, 1)
            rec = {
                "test": test_name,
                "tool": f"REST {method} {url}",
                "arguments": _scrub(args_summary if args_summary is not None else (json_body or data or {}), api_key),
                "isError": True,
                "structuredContent": {"exception": _scrub(f"{type(exc).__name__}: {exc}", api_key)},
                "content_texts": [_scrub(f"{type(exc).__name__}: {exc}", api_key)],
                "latency_ms": latency_ms,
            }
        records.append(rec)
        return rec

    http_client = create_mcp_http_client(headers=headers)
    async with http_client:
        async with streamable_http_client(settings.MEKO_MCP_URL, http_client=http_client) as streams:
            read_stream, write_stream = streams[0], streams[1]
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()

                # T1: Tool discovery
                try:
                    t0 = time.perf_counter()
                    tools_result = await session.list_tools()
                    latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                    tools_list: list[dict[str, Any]] = []
                    for tool in tools_result.tools:
                        input_schema = getattr(tool, "input_schema", None)
                        if input_schema is None:
                            input_schema = getattr(tool, "inputSchema", {})
                        entry = {
                            "name": tool.name,
                            "description": tool.description or "",
                            "inputSchema": input_schema,
                        }
                        tools_list.append(entry)
                        tool_map[tool.name] = entry
                    TOOLS_PATH.write_text(
                        json.dumps(_scrub(tools_list, api_key), indent=2, default=str) + "\n",
                        encoding="utf-8",
                    )
                    records.append(
                        {
                            "test": "T1",
                            "tool": "list_tools",
                            "arguments": {},
                            "isError": False,
                            "structuredContent": {
                                "count": len(tools_list),
                                "names": [t["name"] for t in tools_list],
                            },
                            "content_texts": [],
                            "latency_ms": latency_ms,
                        }
                    )
                    print(f"[T1] Discovered {len(tools_list)} tools -> {TOOLS_PATH}")
                except Exception as exc:
                    records.append(
                        {
                            "test": "T1",
                            "tool": "list_tools",
                            "arguments": {},
                            "isError": True,
                            "structuredContent": {"exception": _scrub(f"{type(exc).__name__}: {exc}", api_key)},
                            "content_texts": [_scrub(f"{type(exc).__name__}: {exc}", api_key)],
                            "latency_ms": 0,
                        }
                    )
                    print(f"[T1] FAILED: {type(exc).__name__}: {_scrub(str(exc), api_key)}")

                if tools_only:
                    save_outputs()
                    return 0

                async with httpx.AsyncClient(headers=headers, timeout=60.0) as rest_client:
                    datapack_id: str | None = None
                    t3_conv_id: str | None = None
                    t3_mem_id: str | None = None

                    # T2: Datapack create + describe
                    try:
                        if "datapack_create" in tool_map:
                            rec = await call_and_record(
                                session,
                                "T2",
                                "datapack_create",
                                {"name": "fixonce-spike", "description": "FixOnce P0.3 spike datapack"},
                            )
                            payload = _extract_payload(rec)
                            if not rec["isError"] and not _looks_like_error_payload(payload):
                                datapack_id = _first_id(payload, ("datapack_id", "id", "data_pack_id"))
                        if not datapack_id:
                            rec = await rest_and_record(
                                rest_client,
                                "T2.rest_fallback",
                                "POST",
                                f"{settings.MEKO_REST_URL.rstrip('/')}/datapacks",
                                json_body={"name": "fixonce-spike", "description": "FixOnce P0.3 spike datapack"},
                            )
                            payload = _extract_payload(rec)
                            if not rec["isError"] and not _looks_like_error_payload(payload):
                                datapack_id = _first_id(payload, ("datapack_id", "id", "data_pack_id"))
                        if not datapack_id and "datapack_search" in tool_map:
                            srec = await call_and_record(
                                session,
                                "T2.lookup_existing",
                                "datapack_search",
                                {"name": "fixonce-spike"},
                            )
                            datapack_id = _first_id(_extract_payload(srec), ("datapack_id", "id"))
                        if datapack_id:
                            await call_and_record(
                                session,
                                "T2.describe",
                                "datapack_describe",
                                {"datapack_id": datapack_id, "include_status": True},
                            )
                        print(f"[T2] datapack_id={datapack_id}")
                    except Exception as exc:
                        records.append(
                            {
                                "test": "T2",
                                "tool": "T2_error",
                                "arguments": {},
                                "isError": True,
                                "structuredContent": {"exception": _scrub(f"{type(exc).__name__}: {exc}", api_key)},
                                "content_texts": [_scrub(f"{type(exc).__name__}: {exc}", api_key)],
                                "latency_ms": 0,
                            }
                        )
                        print(f"[T2] FAILED: {type(exc).__name__}: {_scrub(str(exc), api_key)}")

                    # T3: Cross-agent memory visibility (exact T3 procedure)
                    try:
                        if not datapack_id:
                            raise RuntimeError("No datapack_id available from T2")

                        conv_rec = await call_and_record(
                            session,
                            "T3",
                            "conversation_create",
                            {
                                "agent_id": "curator",
                                "session_id": "spike-t3",
                                "datapack_id": datapack_id,
                                "title": "spike t3",
                            },
                        )
                        t3_conv_id = _first_id(_extract_payload(conv_rec), ("conversation_id", "id"))
                        if not t3_conv_id:
                            raise RuntimeError("No conversation_id returned from conversation_create")

                        add_rec = await call_and_record(
                            session,
                            "T3",
                            "memory_add",
                            {
                                "text": SPIKE_T3_TEXT,
                                "datapack_id": datapack_id,
                                "agent_id": "curator",
                                "conversation_id": t3_conv_id,
                                "run_id": "spike-t3",
                                "metadata": json.dumps({"type": "resolution", "source": "seeded_test"}),
                            },
                        )
                        add_payload = _extract_payload(add_rec)
                        t3_mem_id = _first_id(add_payload, ("memory_ids", "memory_id", "ids", "id"))

                        # Poll context_search every 5s up to 60s with agent_id="memory_scout"
                        visible_after_s: float | None = None
                        t_add = time.monotonic()
                        poll_count = 0
                        for attempt in range(13):  # 0..60s every 5s
                            poll_count += 1
                            cs_rec = await call_and_record(
                                session,
                                f"T3.poll.{attempt}",
                                "context_search",
                                {
                                    "query": SPIKE_T3_QUERY,
                                    "datapack_id": datapack_id,
                                    "conversation_id": t3_conv_id,
                                    "agent_id": "memory_scout",
                                    "limit": 5,
                                },
                            )
                            cs_payload = _extract_payload(cs_rec)
                            if _contains_text(cs_payload, "SPIKE-T3"):
                                visible_after_s = round(time.monotonic() - t_add, 2)
                                if not t3_mem_id:
                                    t3_mem_id = _find_memory_id_for_needle(cs_payload, "SPIKE-T3")
                                break
                            if attempt < 12:
                                await asyncio.sleep(5)

                        # If never visible to memory_scout, repeat once with agent_id="curator"
                        if visible_after_s is None:
                            cs_cur_rec = await call_and_record(
                                session,
                                "T3.curator_check",
                                "context_search",
                                {
                                    "query": SPIKE_T3_QUERY,
                                    "datapack_id": datapack_id,
                                    "conversation_id": t3_conv_id,
                                    "agent_id": "curator",
                                    "limit": 5,
                                },
                            )
                            if not t3_mem_id:
                                t3_mem_id = _find_memory_id_for_needle(
                                    _extract_payload(cs_cur_rec), "SPIKE-T3"
                                )

                        # One call each: context_search without agent_id, memory_search with/without agent_id
                        await call_and_record(
                            session,
                            "T3.context_no_agent",
                            "context_search",
                            {
                                "query": SPIKE_T3_QUERY,
                                "datapack_id": datapack_id,
                                "conversation_id": t3_conv_id,
                                "limit": 5,
                            },
                        )
                        ms_scout_rec = await call_and_record(
                            session,
                            "T3.memory_scout",
                            "memory_search",
                            {
                                "query": SPIKE_T3_QUERY,
                                "datapack_id": datapack_id,
                                "conversation_id": t3_conv_id,
                                "agent_id": "memory_scout",
                                "limit": 5,
                            },
                        )
                        if not t3_mem_id:
                            t3_mem_id = _find_memory_id_for_needle(
                                _extract_payload(ms_scout_rec), "SPIKE-T3"
                            )
                        await call_and_record(
                            session,
                            "T3.memory_no_agent",
                            "memory_search",
                            {
                                "query": SPIKE_T3_QUERY,
                                "datapack_id": datapack_id,
                                "conversation_id": t3_conv_id,
                                "limit": 5,
                            },
                        )
                        print(
                            f"[T3] conv={t3_conv_id} mem={t3_mem_id} "
                            f"visible_after_s={visible_after_s} polls={poll_count}"
                        )
                    except Exception as exc:
                        records.append(
                            {
                                "test": "T3",
                                "tool": "T3_error",
                                "arguments": {},
                                "isError": True,
                                "structuredContent": {"exception": _scrub(f"{type(exc).__name__}: {exc}", api_key)},
                                "content_texts": [_scrub(f"{type(exc).__name__}: {exc}", api_key)],
                                "latency_ms": 0,
                            }
                        )
                        print(f"[T3] FAILED: {type(exc).__name__}: {_scrub(str(exc), api_key)}")

                    # T4: Memory promote + repeat T3 searches + datapack_describe
                    try:
                        if not datapack_id or not t3_conv_id or not t3_mem_id:
                            raise RuntimeError(
                                f"Missing datapack_id={datapack_id}, conv={t3_conv_id}, or mem={t3_mem_id}"
                            )
                        await call_and_record(
                            session,
                            "T4.promote",
                            "memory_promote",
                            {
                                "conversation_id": t3_conv_id,
                                "memory_ids": [t3_mem_id],
                                "agent_id": "curator",
                                "datapack_id": datapack_id,
                            },
                        )
                        # Brief settle for KB/collective indexing before repeated searches
                        await asyncio.sleep(3)
                        await call_and_record(
                            session,
                            "T4.context_scout",
                            "context_search",
                            {
                                "query": SPIKE_T3_QUERY,
                                "datapack_id": datapack_id,
                                "conversation_id": t3_conv_id,
                                "agent_id": "memory_scout",
                                "limit": 5,
                            },
                        )
                        await call_and_record(
                            session,
                            "T4.context_no_agent",
                            "context_search",
                            {
                                "query": SPIKE_T3_QUERY,
                                "datapack_id": datapack_id,
                                "conversation_id": t3_conv_id,
                                "limit": 5,
                            },
                        )
                        await call_and_record(
                            session,
                            "T4.memory_scout",
                            "memory_search",
                            {
                                "query": SPIKE_T3_QUERY,
                                "datapack_id": datapack_id,
                                "conversation_id": t3_conv_id,
                                "agent_id": "memory_scout",
                                "limit": 5,
                            },
                        )
                        await call_and_record(
                            session,
                            "T4.memory_no_agent",
                            "memory_search",
                            {
                                "query": SPIKE_T3_QUERY,
                                "datapack_id": datapack_id,
                                "conversation_id": t3_conv_id,
                                "limit": 5,
                            },
                        )
                        await call_and_record(
                            session,
                            "T4.describe",
                            "datapack_describe",
                            {"datapack_id": datapack_id, "include_status": True},
                        )
                        print("[T4] Completed")
                    except Exception as exc:
                        records.append(
                            {
                                "test": "T4",
                                "tool": "T4_error",
                                "arguments": {},
                                "isError": True,
                                "structuredContent": {"exception": _scrub(f"{type(exc).__name__}: {exc}", api_key)},
                                "content_texts": [_scrub(f"{type(exc).__name__}: {exc}", api_key)],
                                "latency_ms": 0,
                            }
                        )
                        print(f"[T4] FAILED: {type(exc).__name__}: {_scrub(str(exc), api_key)}")

                    # T5: KB upload (OS temp dir ONLY, never data/) + poll + knowledgebase_search
                    try:
                        if not datapack_id or not t3_conv_id:
                            raise RuntimeError("Missing datapack_id or conversation_id")
                        tmp_doc = Path(tempfile.gettempdir()) / "spike_doc.md"
                        doc_text = (
                            "# FixOnce Spike Runbook\n\n"
                            "Spike verification document for P0.3 knowledge base ingestion.\n"
                            "Unique marker: FIXONCE-SPIKE-KB-TOKEN.\n"
                            "Diagnostic hint: check saml_cert_check for certificate fingerprint mismatch.\n"
                        )
                        tmp_doc.write_text(doc_text, encoding="utf-8")
                        doc_bytes = tmp_doc.read_bytes()
                        doc_sha256 = hashlib.sha256(doc_bytes).hexdigest()
                        head_b64 = base64.b64encode(doc_bytes[:3072]).decode("ascii")

                        up_rec = await call_and_record(
                            session,
                            "T5.upload_request",
                            "knowledgebase_upload_document",
                            {
                                "filename": tmp_doc.name,
                                "size": len(doc_bytes),
                                "content_hash": doc_sha256,
                                "conversation_id": t3_conv_id,
                                "content_head_base64": head_b64,
                                "datapack_id": datapack_id,
                                "agent_id": "supervisor",
                            },
                        )
                        up_payload = _extract_payload(up_rec)
                        doc_key: str | None = None
                        if isinstance(up_payload, dict) and not up_rec["isError"] and not _looks_like_error_payload(up_payload):
                            doc_key = _find_dict_key(up_payload, "key")
                            upload_url = _find_dict_key(up_payload, "url")
                            fields = _find_dict_key(up_payload, "fields")
                            already_uploaded = bool(_find_dict_key(up_payload, "already_uploaded"))
                            if upload_url and isinstance(fields, dict) and not already_uploaded:
                                # Multipart POST directly to presigned S3 URL (NO Meko Authorization header!)
                                multipart_items = [(k, (None, str(v))) for k, v in fields.items()]
                                multipart_items.append(("file", (tmp_doc.name, doc_bytes, "text/markdown")))
                                async with httpx.AsyncClient(timeout=60.0) as s3_client:
                                    await rest_and_record(
                                        s3_client,
                                        "T5.s3_post",
                                        "POST",
                                        str(upload_url),
                                        files=multipart_items,
                                        args_summary={
                                            "filename": tmp_doc.name,
                                            "size": len(doc_bytes),
                                            "field_names": list(fields.keys()),
                                        },
                                    )

                        if isinstance(doc_key, str) and doc_key:
                            deadline = time.monotonic() + 300
                            poll_idx = 0
                            while time.monotonic() < deadline:
                                poll_idx += 1
                                st_rec = await call_and_record(
                                    session,
                                    f"T5.status.{poll_idx}",
                                    "knowledgebase_document_status",
                                    {
                                        "document_key": doc_key,
                                        "conversation_id": t3_conv_id,
                                        "datapack_id": datapack_id,
                                    },
                                )
                                st_payload = _extract_payload(st_rec)
                                st_str = json.dumps(st_payload or "").lower()
                                if any(
                                    tok in st_str
                                    for tok in ('"completed"', '"indexed"', '"ready"', '"failed"', '"error"')
                                ):
                                    break
                                await asyncio.sleep(10)

                        await call_and_record(
                            session,
                            "T5.search",
                            "knowledgebase_search",
                            {
                                "query": "FIXONCE-SPIKE-KB-TOKEN saml_cert_check",
                                "conversation_id": t3_conv_id,
                                "datapack_id": datapack_id,
                                "limit": 5,
                            },
                        )
                        print(f"[T5] Completed doc_key={doc_key} tmp_doc={tmp_doc}")
                    except Exception as exc:
                        records.append(
                            {
                                "test": "T5",
                                "tool": "T5_error",
                                "arguments": {},
                                "isError": True,
                                "structuredContent": {"exception": _scrub(f"{type(exc).__name__}: {exc}", api_key)},
                                "content_texts": [_scrub(f"{type(exc).__name__}: {exc}", api_key)],
                                "latency_ms": 0,
                            }
                        )
                        print(f"[T5] FAILED: {type(exc).__name__}: {_scrub(str(exc), api_key)}")

                    # T6: Conversation create + add_message + track_token_usage + conversation_get
                    try:
                        if not datapack_id:
                            raise RuntimeError("No datapack_id available from T2")
                        c6_rec = await call_and_record(
                            session,
                            "T6.create",
                            "conversation_create",
                            {
                                "agent_id": "supervisor",
                                "session_id": "spike-t6",
                                "datapack_id": datapack_id,
                                "title": "spike t6 trace",
                                "metadata": json.dumps({"spike": "T6"}),
                            },
                        )
                        c6_id = _first_id(_extract_payload(c6_rec), ("conversation_id", "id"))
                        msg_id: str | None = None
                        if c6_id:
                            m6_rec = await call_and_record(
                                session,
                                "T6.add_message",
                                "conversation_add_message",
                                {
                                    "conversation_id": c6_id,
                                    "agent_id": "supervisor",
                                    "datapack_id": datapack_id,
                                    "input": "SSO redirect loop after cert rotation",
                                    "output": "Proposed refresh_saml_metadata(tenant_id=account.tenant_id)",
                                    "reasoning": "saml_cert_check failed confirming stale fingerprint.",
                                    "plan": ["Run saml_cert_check diagnostic", "Apply refresh_saml_metadata fix"],
                                },
                            )
                            msg_id = _first_id(_extract_payload(m6_rec), ("message_id", "id"))
                            tok_args: dict[str, Any] = {
                                "conversation_id": c6_id,
                                "name": "investigator",
                                "input_tokens": 120,
                                "output_tokens": 45,
                                "total_tokens": 165,
                                "model": settings.MODEL_REASONING,
                                "datapack_id": datapack_id,
                            }
                            if msg_id:
                                tok_args["message_id"] = msg_id
                            await call_and_record(session, "T6.track_token_usage", "track_token_usage", tok_args)
                            # Brief pause so queued background message write can flush before get
                            await asyncio.sleep(2)
                            await call_and_record(
                                session,
                                "T6.get",
                                "conversation_get",
                                {
                                    "conversation_id": c6_id,
                                    "agent_id": "supervisor",
                                    "include_messages": True,
                                    "datapack_id": datapack_id,
                                },
                            )
                        print(f"[T6] Completed conv={c6_id} msg={msg_id}")
                    except Exception as exc:
                        records.append(
                            {
                                "test": "T6",
                                "tool": "T6_error",
                                "arguments": {},
                                "isError": True,
                                "structuredContent": {"exception": _scrub(f"{type(exc).__name__}: {exc}", api_key)},
                                "content_texts": [_scrub(f"{type(exc).__name__}: {exc}", api_key)],
                                "latency_ms": 0,
                            }
                        )
                        print(f"[T6] FAILED: {type(exc).__name__}: {_scrub(str(exc), api_key)}")

                    # T7: Artifacts put + get
                    try:
                        if not datapack_id or not t3_conv_id:
                            raise RuntimeError("Missing datapack_id or conversation_id")
                        raw_bytes = json.dumps({"spike": "T7", "ok": True}).encode("utf-8")
                        art_b64 = base64.b64encode(raw_bytes).decode("ascii")
                        ap_rec = await call_and_record(
                            session,
                            "T7.put",
                            "artifact_put",
                            {
                                "filename": "spike-t7.json",
                                "content_base64": art_b64,
                                "content_type": "application/json",
                                "conversation_id": t3_conv_id,
                                "datapack_id": datapack_id,
                                "agent_id": "investigator",
                            },
                        )
                        ap_payload = _extract_payload(ap_rec)
                        content_hash = _find_dict_key(ap_payload, "content_hash")
                        if not isinstance(content_hash, str) or not content_hash:
                            content_hash = hashlib.sha256(raw_bytes).hexdigest()
                        await call_and_record(
                            session,
                            "T7.get",
                            "artifact_get",
                            {
                                "content_hash": content_hash,
                                "conversation_id": t3_conv_id,
                                "datapack_id": datapack_id,
                                "agent_id": "investigator",
                            },
                        )
                        print(f"[T7] Completed content_hash={content_hash}")
                    except Exception as exc:
                        records.append(
                            {
                                "test": "T7",
                                "tool": "T7_error",
                                "arguments": {},
                                "isError": True,
                                "structuredContent": {"exception": _scrub(f"{type(exc).__name__}: {exc}", api_key)},
                                "content_texts": [_scrub(f"{type(exc).__name__}: {exc}", api_key)],
                                "latency_ms": 0,
                            }
                        )
                        print(f"[T7] FAILED: {type(exc).__name__}: {_scrub(str(exc), api_key)}")

                    # T8: Self-learning status, query_log, verify
                    try:
                        if not datapack_id or not t3_conv_id:
                            raise RuntimeError("Missing datapack_id or conversation_id")
                        await call_and_record(
                            session,
                            "T8.status",
                            "selflearning_status",
                            {"datapack_id": datapack_id, "conversation_id": t3_conv_id},
                        )
                        ql_rec = await call_and_record(
                            session,
                            "T8.query_log",
                            "selflearning_query_log",
                            {"datapack_id": datapack_id, "band": "all", "conversation_id": t3_conv_id},
                        )
                        first_log_id = _first_id(_extract_payload(ql_rec), ("log_id", "id"))
                        if first_log_id:
                            await call_and_record(
                                session,
                                "T8.verify",
                                "selflearning_verify",
                                {
                                    "datapack_id": datapack_id,
                                    "log_id": first_log_id,
                                    "conversation_id": t3_conv_id,
                                },
                            )
                        print(f"[T8] Completed first_log_id={first_log_id}")
                    except Exception as exc:
                        records.append(
                            {
                                "test": "T8",
                                "tool": "T8_error",
                                "arguments": {},
                                "isError": True,
                                "structuredContent": {"exception": _scrub(f"{type(exc).__name__}: {exc}", api_key)},
                                "content_texts": [_scrub(f"{type(exc).__name__}: {exc}", api_key)],
                                "latency_ms": 0,
                            }
                        )
                        print(f"[T8] FAILED: {type(exc).__name__}: {_scrub(str(exc), api_key)}")

                    # T9: Human portal check (explicitly pending human inspection)
                    records.append(
                        {
                            "test": "T9",
                            "tool": "manual_portal_check",
                            "arguments": {},
                            "isError": False,
                            "structuredContent": {"status": "pending_human_verification"},
                            "content_texts": [
                                "Pending human inspection of Meko portal usage page before/after spike and credit balance."
                            ],
                            "latency_ms": 0,
                        }
                    )
                    print("[T9] Pending human portal verification")

                    # T10: Add second memory, promote, delete_by_id; update another memory (promoted T3 memory)
                    try:
                        if not datapack_id or not t3_conv_id:
                            raise RuntimeError("Missing datapack_id or conversation_id")
                        m2_text = (
                            "[RESOLUTION] area=webhooks | "
                            "symptoms=HMAC signature mismatch on webhook delivery | "
                            "cause=rotated signing secret | "
                            "confirm_with=webhook_signature_check | "
                            "fix=resync_webhook_secret(endpoint_id=account.webhook_endpoint_id) | "
                            "src=SPIKE-T10-DEL"
                        )
                        m2_rec = await call_and_record(
                            session,
                            "T10.add",
                            "memory_add",
                            {
                                "text": m2_text,
                                "datapack_id": datapack_id,
                                "agent_id": "curator",
                                "conversation_id": t3_conv_id,
                                "run_id": "spike-t10",
                                "metadata": json.dumps({"type": "resolution", "source": "seeded_test"}),
                            },
                        )
                        m2_id = _first_id(
                            _extract_payload(m2_rec), ("memory_ids", "memory_id", "ids", "id")
                        )
                        if m2_id:
                            await call_and_record(
                                session,
                                "T10.promote",
                                "memory_promote",
                                {
                                    "conversation_id": t3_conv_id,
                                    "memory_ids": [m2_id],
                                    "agent_id": "curator",
                                    "datapack_id": datapack_id,
                                },
                            )
                            await call_and_record(
                                session,
                                "T10.delete_promoted",
                                "memory_delete_by_id",
                                {
                                    "memory_id": m2_id,
                                    "conversation_id": t3_conv_id,
                                    "agent_id": "curator",
                                    "datapack_id": datapack_id,
                                },
                            )
                        if t3_mem_id:
                            await call_and_record(
                                session,
                                "T10.update_promoted",
                                "memory_update",
                                {
                                    "memory_id": t3_mem_id,
                                    "text": SPIKE_T3_TEXT + " [updated=true]",
                                    "conversation_id": t3_conv_id,
                                    "agent_id": "curator",
                                    "datapack_id": datapack_id,
                                },
                            )
                        print(f"[T10] Completed m2_id={m2_id} t3_mem_id={t3_mem_id}")
                    except Exception as exc:
                        records.append(
                            {
                                "test": "T10",
                                "tool": "T10_error",
                                "arguments": {},
                                "isError": True,
                                "structuredContent": {"exception": _scrub(f"{type(exc).__name__}: {exc}", api_key)},
                                "content_texts": [_scrub(f"{type(exc).__name__}: {exc}", api_key)],
                                "latency_ms": 0,
                            }
                        )
                        print(f"[T10] FAILED: {type(exc).__name__}: {_scrub(str(exc), api_key)}")

                    # T11: 15 back-to-back memory_search calls
                    try:
                        if not datapack_id or not t3_conv_id:
                            raise RuntimeError("Missing datapack_id or conversation_id")
                        ok_count = 0
                        err_count = 0
                        rate_limited = 0
                        ms_args = {
                            "query": SPIKE_T3_QUERY,
                            "conversation_id": t3_conv_id,
                            "datapack_id": datapack_id,
                            "agent_id": "memory_scout",
                            "limit": 3,
                        }
                        for idx in range(1, 16):
                            rec = await call_and_record(session, f"T11.{idx}", "memory_search", ms_args)
                            blob = json.dumps(rec).lower()
                            if "429" in blob or "rate limit" in blob or "too many requests" in blob:
                                rate_limited += 1
                            if rec["isError"]:
                                err_count += 1
                            else:
                                ok_count += 1
                        print(f"[T11] ok={ok_count} err={err_count} rate_limited={rate_limited}")
                    except Exception as exc:
                        records.append(
                            {
                                "test": "T11",
                                "tool": "T11_error",
                                "arguments": {},
                                "isError": True,
                                "structuredContent": {"exception": _scrub(f"{type(exc).__name__}: {exc}", api_key)},
                                "content_texts": [_scrub(f"{type(exc).__name__}: {exc}", api_key)],
                                "latency_ms": 0,
                            }
                        )
                        print(f"[T11] FAILED: {type(exc).__name__}: {_scrub(str(exc), api_key)}")

    save_outputs()
    print(f"Saved {len(records)} records -> {OUTPUT_PATH}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="FixOnce P0.3 Meko verification spike")
    parser.add_argument("--tools-only", action="store_true", help="Run only T1 list_tools discovery")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run_spike(tools_only=args.tools_only)))


if __name__ == "__main__":
    main()
