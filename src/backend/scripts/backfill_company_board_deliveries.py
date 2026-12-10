#!/usr/bin/env python3
"""Recover G-Work delivery ledger records from one tenant's saved conversations.

Run from src/backend with the same `config` environment variable as the service.
Inspect matched files and those with unknown production times before applying.

    python scripts/backfill_company_board_deliveries.py --tenant-id 3
    python scripts/backfill_company_board_deliveries.py --tenant-id 3 --apply
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

_BACKEND_ROOT = str(Path(__file__).resolve().parents[1])
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


async def _run(args: argparse.Namespace) -> None:
    from loguru import logger
    from minio import Minio
    from minio.error import InvalidResponseError, S3Error, ServerError
    from urllib3 import PoolManager, Retry, Timeout
    from urllib3.exceptions import HTTPError

    from bisheng.common.services.config_service import settings
    from bisheng.company_board.domain.services.delivery_backfill import backfill_historical_deliveries
    from bisheng.core.context.manager import register_context
    from bisheng.core.database.manager import DatabaseManager, get_database_connection
    from bisheng.core.database.tenant_filter import register_tenant_filter_events

    config = settings.get_minio_conf()
    if not config or not config.endpoint or not config.public_bucket or not config.tmp_bucket:
        raise ValueError("Object storage endpoint and bucket configuration are required")
    # The application's MinioStorage constructor creates buckets and updates policies.
    # Use the same endpoint and credentials for read-only object metadata requests.
    http_client = PoolManager(
        timeout=Timeout(connect=5, read=10),
        retries=Retry(total=1),
        cert_reqs="CERT_REQUIRED" if config.cert_check else "CERT_NONE",
    )
    database = None
    storage_unavailable = False
    try:
        minio = Minio(
            config.endpoint,
            access_key=config.access_key,
            secret_key=config.secret_key,
            secure=bool(config.secure),
            cert_check=bool(config.cert_check),
            http_client=http_client,
        )

        async def object_time(path: str) -> datetime | None:
            nonlocal storage_unavailable
            if storage_unavailable:
                return None
            bucket, _, key = path.lstrip("/").partition("/")
            try:
                info = await asyncio.to_thread(minio.stat_object, bucket, unquote(key))
                return info.last_modified
            except S3Error as exc:
                if exc.code == "NoSuchKey":
                    # Temporary objects expire while the conversation record remains.
                    return None
                logger.warning("Object storage timestamp reads stopped after S3 error {}", exc.code)
            except (InvalidResponseError, ServerError, HTTPError) as exc:
                logger.warning("Object storage timestamp reads stopped after {}", type(exc).__name__)
            storage_unavailable = True
            return None

        register_tenant_filter_events()
        register_context(
            DatabaseManager(settings.database_url, engine_config=settings.database_pool.as_engine_kwargs())
        )
        database = await get_database_connection()
        summary = await backfill_historical_deliveries(
            args.tenant_id,
            public_bucket=config.public_bucket,
            tmp_bucket=config.tmp_bucket,
            storage_hosts=[host for host in (config.sharepoint, config.endpoint) if host],
            object_time=object_time,
            batch_size=args.batch_size,
            apply=args.apply,
        )
        print(
            json.dumps(
                {
                    "mode": "apply" if args.apply else "dry-run",
                    "tenant_id": args.tenant_id,
                    "file_matches": summary,
                    "object_timestamp_lookup_unavailable": storage_unavailable,
                }
            )
        )
    finally:
        http_client.clear()
        if database is not None:
            await database.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", required=True, type=_positive_int, help="Only scan this tenant ID")
    parser.add_argument("--batch-size", type=_positive_int, default=200, help="Rows per read (default: 200, max: 1000)")
    parser.add_argument("--apply", action="store_true", help="Save matches to the ledger (default: dry-run)")
    args = parser.parse_args()
    if args.batch_size > 1000:
        parser.error("--batch-size cannot exceed 1000")
    asyncio.run(_run(args))
    return 0


if __name__ == "__main__":
    sys.exit(main())
