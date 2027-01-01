"""CLI script to create and seed Meko datapacks (P2.3).

Run from backend/:
    uv run python ../scripts/seed_datapack.py --name <name> [--skip-upload]
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.meko.seed import create_and_seed  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Create and seed a Meko datapack")
    parser.add_argument("--name", required=True, help="Unique datapack name")
    parser.add_argument(
        "--skip-upload",
        action="store_true",
        help="Create the datapack only without uploading KB files",
    )
    args = parser.parse_args()
    result = asyncio.run(create_and_seed(args.name, skip_upload=args.skip_upload))
    print(f"DATAPACK_ID={result.datapack_id}")


if __name__ == "__main__":
    main()
