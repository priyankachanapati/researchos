"""Knowledge-base command line.

    uv run python -m app.rag.cli ingest                 # all sources in sources.toml
    uv run python -m app.rag.cli ingest pytorch fastapi # selected sources
    uv run python -m app.rag.cli sources                # list configured sources
    uv run python -m app.rag.cli eval                   # retrieval evaluation + calibration

Ingestion is a trusted maintenance job: it uses DATABASE_URL with service_role
privileges and must not be exposed to end users.
"""

import argparse
import asyncio
import json
import logging
import sys
from dataclasses import asdict
from pathlib import Path

from app.core.config import get_settings
from app.db.session import Database, create_engine
from app.rag.ingest import ingest_source
from app.rag.models import default_embedder
from app.rag.sources import fetch_source, load_sources


async def _ingest(slugs: list[str]) -> int:
    settings = get_settings()
    sources = load_sources()
    if slugs:
        unknown = set(slugs) - {s.slug for s in sources}
        if unknown:
            print(f"unknown source(s): {', '.join(sorted(unknown))}", file=sys.stderr)
            return 2
        sources = [s for s in sources if s.slug in slugs]

    db = Database(create_engine(settings.database_url.get_secret_value()))
    embedder = default_embedder(str(settings.model_cache_dir))
    failures = 0
    try:
        for cfg in sources:
            print(f"→ {cfg.slug}: fetching {cfg.repo}@{cfg.ref}", flush=True)
            try:
                fetched = fetch_source(cfg, settings.kb_cache_dir)
                stats = await ingest_source(db, fetched, embedder)
            except Exception as exc:
                failures += 1
                print(f"  ✗ {cfg.slug} failed: {type(exc).__name__}: {exc}", flush=True)
                continue
            print("  " + json.dumps(asdict(stats)), flush=True)
    finally:
        await db.dispose()
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING)
    parser = argparse.ArgumentParser(prog="python -m app.rag.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    ing = sub.add_parser("ingest", help="fetch, parse, chunk, embed and store sources")
    ing.add_argument("slugs", nargs="*")
    sub.add_parser("sources", help="list configured sources")
    ev = sub.add_parser("eval", help="evaluate retrieval and calibrate thresholds")
    ev.add_argument("--write-calibration", action="store_true")
    ev.add_argument("--report", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.command == "sources":
        for s in load_sources():
            print(f"{s.slug:24} {s.framework:16} {s.ref:12} {s.license:14} {s.repo}")
        return 0
    if args.command == "ingest":
        return asyncio.run(_ingest(args.slugs))
    if args.command == "eval":
        from app.rag.evaluation import run_cli

        return asyncio.run(run_cli(write_calibration=args.write_calibration, report=args.report))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
