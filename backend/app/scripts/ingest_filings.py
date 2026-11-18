"""Ingest company filings listed in data/filings/manifest.yaml.

    uv run python -m app.scripts.ingest_filings [--manifest PATH]

Set FILINGS_STORE=local to index into a local JSON store (dev without Postgres).
"""

import argparse
import asyncio
import json
from pathlib import Path

import httpx

from app.config import get_settings
from app.core.logging import configure_logging
from app.rag.embeddings import build_embedder
from app.rag.ingest import ManifestSource, ingest_all
from app.rag.store import build_store


async def main(manifest: str | None) -> None:
    s = get_settings()
    configure_logging(s.log_level)
    async with httpx.AsyncClient(
        timeout=60, follow_redirects=True, headers={"User-Agent": s.http_user_agent}
    ) as client:
        source = ManifestSource(Path(s.filings_dir), client, Path(manifest) if manifest else None)
        stats = await ingest_all(
            source, build_store(), build_embedder(), s.chunk_tokens, s.chunk_overlap_tokens
        )
    print(json.dumps(stats.model_dump(), indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--manifest")
    asyncio.run(main(p.parse_args().manifest))
