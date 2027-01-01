"""Create and seed Meko datapacks with FixOnce KB markdown files (P2.3)."""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
import hashlib
from pathlib import Path
import time

from app.config import get_settings
from app.meko.client import MekoClient
from app.meko.models import parse_datapack
from app.meko.rest import MekoRest


@dataclass(frozen=True)
class SeedResult:
    """Result returned by create_and_seed()."""

    datapack_id: str
    kb_files: list[str]
    kb_sha256: list[str]


async def create_and_seed(
    name: str,
    *,
    kb_dir: Path | None = None,
    skip_upload: bool = False,
) -> SeedResult:
    """Create a fresh Meko datapack and optionally upload & verify all KB *.md files."""
    settings = get_settings()

    async with MekoRest(settings) as rest:
        created = await rest.create_datapack(
            name=name,
            description=f"FixOnce datapack: {name}",
        )
        dp_info = parse_datapack(created)
        datapack_id = dp_info["datapack_id"]
        if not isinstance(datapack_id, str) or not datapack_id:
            raise RuntimeError(f"Failed to parse datapack_id from create response: {created}")

        if skip_upload:
            return SeedResult(datapack_id=datapack_id, kb_files=[], kb_sha256=[])

        target_dir = Path(kb_dir) if kb_dir is not None else settings.DATA_DIR / "kb"
        files = sorted(target_dir.glob("*.md"))
        if not files:
            raise RuntimeError(f"No *.md files found in {target_dir}")

        kb_files: list[str] = []
        kb_sha256: list[str] = []
        pending_keys: list[tuple[str, str]] = []

        async with MekoClient(settings, strict=True) as meko:
            conv_id = await meko.conversation_create(
                agent_id="supervisor",
                session_id=f"seed-{name}",
                datapack_id=datapack_id,
                title=f"seed {name}",
            )

            for path in files:
                data = path.read_bytes()
                sha = hashlib.sha256(data).hexdigest()
                head_b64 = base64.b64encode(data[:3072]).decode("ascii")
                kb_files.append(path.name)
                kb_sha256.append(sha)

                up = await meko.knowledgebase_upload_document(
                    filename=path.name,
                    size=len(data),
                    content_hash=sha,
                    conversation_id=conv_id,
                    content_head_base64=head_b64,
                    datapack_id=datapack_id,
                    agent_id="supervisor",
                )
                doc_key = str(up.get("key") or "")
                upload_url = up.get("url")
                fields = up.get("fields")
                already_uploaded = bool(up.get("already_uploaded"))

                if upload_url and isinstance(fields, dict) and not already_uploaded:
                    await rest.upload_file(
                        str(upload_url),
                        fields,
                        path.name,
                        data,
                        content_type="text/markdown",
                    )
                if doc_key:
                    pending_keys.append((path.name, doc_key))

            deadline = time.monotonic() + 600.0
            remaining = dict(pending_keys)
            while remaining and time.monotonic() < deadline:
                for fname, doc_key in list(remaining.items()):
                    st = await meko.knowledgebase_document_status(
                        document_key=doc_key,
                        conversation_id=conv_id,
                        datapack_id=datapack_id,
                    )
                    state = str(st.get("state") or "").lower()
                    doc_status = str(st.get("document_status") or "").lower()
                    if state == "completed" or doc_status == "completed":
                        del remaining[fname]
                    elif state in ("failed", "error") or doc_status in ("failed", "error"):
                        raise RuntimeError(f"KB document indexing failed for {fname}: {st}")
                if remaining:
                    await asyncio.sleep(5)

            if remaining:
                raise TimeoutError(f"Timed out waiting for KB indexing: {sorted(remaining.keys())}")

            desc = await meko.datapack_describe(
                datapack_id=datapack_id,
                conversation_id=conv_id,
                include_status=True,
            )
            info = parse_datapack(desc)
            file_count = info.get("knowledge_base_file_count")
            if file_count != len(kb_files):
                raise AssertionError(
                    f"Expected knowledge_base_file_count={len(kb_files)}, got {file_count}"
                )

        return SeedResult(
            datapack_id=datapack_id,
            kb_files=kb_files,
            kb_sha256=kb_sha256,
        )
