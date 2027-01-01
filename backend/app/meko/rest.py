"""Rate-limited Meko REST client for verified REST endpoints and S3 uploads (P2.3)."""

from __future__ import annotations

import asyncio
from collections import deque
import time
from typing import Any

import httpx

from app.config import Settings, get_settings


class MekoRest:
    """Async REST client enforcing a 50 requests/minute sliding-window limit."""

    def __init__(self, settings: Settings | None = None, *, rpm: int = 50) -> None:
        self.settings = settings or get_settings()
        self._rpm = rpm
        self._lock = asyncio.Lock()
        self._timestamps: deque[float] = deque()
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "MekoRest":
        headers = {
            "Authorization": f"Bearer {self.settings.MEKO_API_KEY}",
            "User-Agent": self.settings.MEKO_USER_AGENT,
        }
        self._client = httpx.AsyncClient(
            base_url=self.settings.MEKO_REST_URL.rstrip("/"),
            headers=headers,
            timeout=60.0,
        )
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _throttle(self) -> None:
        async with self._lock:
            now = time.monotonic()
            while self._timestamps and now - self._timestamps[0] >= 60.0:
                self._timestamps.popleft()
            if len(self._timestamps) >= self._rpm:
                wait_s = 60.0 - (now - self._timestamps[0])
                if wait_s > 0:
                    await asyncio.sleep(wait_s)
            self._timestamps.append(time.monotonic())

    async def create_datapack(self, name: str, description: str = "") -> dict[str, Any]:
        """POST /datapacks (verified HTTP 201 in P0.3 T2)."""
        assert self._client is not None, "Use MekoRest as an async context manager"
        await self._throttle()
        resp = await self._client.post(
            "/datapacks",
            json={"name": name, "description": description},
        )
        resp.raise_for_status()
        return resp.json()

    async def upload_file(
        self,
        url: str,
        fields: dict[str, Any],
        filename: str,
        content: bytes,
        content_type: str = "text/markdown",
    ) -> int:
        """Multipart POST to presigned S3 URL with ordered fields and file last (verified HTTP 204 in P0.3 T5)."""
        multipart_items = [(k, (None, str(v))) for k, v in fields.items()]
        multipart_items.append(("file", (filename, content, content_type)))
        async with httpx.AsyncClient(timeout=60.0) as s3_client:
            resp = await s3_client.post(url, files=multipart_items)
            resp.raise_for_status()
            return resp.status_code
