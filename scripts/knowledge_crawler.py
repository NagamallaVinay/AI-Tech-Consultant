"""Run the Knowledge Brain crawler and optional daily scheduler; no model calls."""
import argparse
import asyncio
import logging
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "shared/python/src"), str(root / "modules/knowledge-brain/src")]

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import init_knowledge_brain_db
from knowledge_brain.ingestion.crawl_jobs import execute_job, scheduled_worker, website_config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["full", "sync", "daily", "full-and-daily"])
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    init_knowledge_brain_db(get_settings().knowledge_brain_db_path)
    if args.mode in {"daily", "full-and-daily"}:
        asyncio.run(scheduled_worker(resume=args.mode == "full-and-daily"))
    else:
        asyncio.run(execute_job(website_config(), args.mode))


if __name__ == "__main__":
    main()
