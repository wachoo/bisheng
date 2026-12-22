#!/usr/bin/env python3
"""Repair duplicated cumulative stream receipts only in a tenant's board.

From src/backend using the service config, preview with:
python scripts/repair_board_tokens.py --tenant-id 1 --start 2026-12-01 --end 2027-01-01
A confirmed cumulative model's --model-id and --plan save the exact before/after
values. Review the file and independently retain its SHA-256. Repeat the same
arguments with --sha256 DIGEST and --apply or --rollback to write atomically.
"""

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import case, update
from sqlmodel import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent
from bisheng.core.context.tenant import tenant_execution_scope
from bisheng.core.database.tenant_filter import apply_strict_tenant_filter
from bisheng.dsh.domain.models.model_call import DshModelCall

CAP = 50_000
BATCH = 250
SECOND = timedelta(seconds=1)
BOARD = BoardRuntimeEvent.__table__
CALL = DshModelCall.__table__


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()


def chunks(values):
    for offset in range(0, len(values), BATCH):
        yield values[offset : offset + BATCH]


def receipts(es, tenant, requests):
    fields = (
        "request_id",
        "model_id",
        "app_type",
        "app_id",
        "end_time",
        "is_stream",
        "status",
        "input_token",
        "output_token",
        "total_token",
    )
    for batch in chunks(requests):
        filters = [
            {"term": {"event_type": "model_invoke"}},
            {"term": {"user_context.tenant_id": tenant}},
            {"terms": {"event_data.model_invoke_request_id": batch}},
        ]
        response = es.options(request_timeout=15, max_retries=0).search(
            index="base_telemetry_events",
            body={
                "size": 1000,
                "track_total_hits": True,
                "query": {"bool": {"filter": filters}},
                "_source": ["user_context.user_id"] + ["event_data.model_invoke_" + name for name in fields],
            },
        )
        hits = response["hits"]
        if response.get("timed_out") or response["_shards"]["failed"] or hits["total"]["value"] != len(hits["hits"]):
            raise ValueError("Incomplete telemetry response. Split the date range or retry.")
        by_request = defaultdict(list)
        for hit in hits["hits"]:
            source = hit["_source"]
            event = {k: source["event_data"].get("model_invoke_" + k) for k in fields}
            event["user"] = source["user_context"].get("user_id")
            by_request[event["request_id"]].append(event)
        for key in batch:
            yield key, by_request[key]


def same_source(row, call):
    if row.output_source == "workbench":
        # Linsight billing uses a session-version UUID, while its app ID remains 'linsight'.
        if call.source_type == "linsight":
            return call.source_id == "linsight" or bool(re.fullmatch("[0-9a-fA-F]{32}", call.source_id or ""))
        return call.source_type == call.source_id == "daily_chat"
    return (
        row.output_source is None
        and call.source_type == "assistant"
        and bool(call.source_id)
        and call.source_id == row.asset_id
    )


def classify(row, call, events):
    if len(events) != 1:
        return ("multiple_logs" if events else "missing_log"), None
    log = events[0]
    ts = int(row.at_utc.replace(tzinfo=UTC).timestamp())
    ended = int(call.at_utc.replace(tzinfo=UTC).timestamp())
    if (
        log["user"] != row.user_id
        or log["model_id"] != call.model_id
        or log["app_type"] != call.source_type
        or log["app_id"] != (call.source_type if row.output_source == "workbench" else call.source_id)
        or log["status"] != "success"
        or type(log["end_time"]) is not int
        or not ts - 1 <= log["end_time"] <= ts
        or not ts - 1 <= ended <= ts
        or log["is_stream"] is not True
    ):
        return "not_verified_stream", None
    x, y, total = (log[k] for k in ("input_token", "output_token", "total_token"))
    if not all(type(v) is int and v > 0 for v in (x, y, total)) or x + y != total:
        return "invalid_receipt", None
    if (x, y) == (row.input_tokens, row.output_tokens):
        return "unchanged", None
    # Necessary pattern for a running total with a repeated terminal receipt.
    # The operator must also verify this model's chunk semantics before applying.
    count, remainder = divmod(row.input_tokens, x)
    if remainder or count < 2 or not 2 * y <= row.output_tokens <= count * y:
        return "uncertain", None
    return ("repeated" if row.output_tokens == count * y else "cumulative"), [x, y]


def queries(tenant):
    b, c = BOARD.c, CALL.c
    board = select(
        b.id,
        b.run_id,
        b.user_id,
        b.asset_id,
        b.output_source,
        b.occurred_at.label("at_utc"),
        b.input_tokens,
        b.output_tokens,
    ).where(
        b.tenant_id == tenant,
        b.kind == "model",
        b.status == "metered",
        b.input_tokens.is_not(None),
        b.output_tokens.is_not(None),
    )
    calls = select(
        c.request_id,
        c.model_id,
        c.user_id,
        c.source_type,
        c.source_id,
        c.ended_at.label("at_utc"),
        c.status,
        c.usage_source,
        c.input_tokens,
        c.output_tokens,
    ).where(c.tenant_id == tenant)
    return board, calls


def identity(row, call):
    # Bind the plan to the same invocation without exporting the operator's user ID.
    return digest(
        encode(
            [
                row.id,
                row.run_id,
                row.user_id,
                row.asset_id,
                row.output_source,
                row.at_utc.isoformat(),
                call.request_id,
                call.model_id,
                call.source_type,
                call.source_id,
                call.at_utc.isoformat(),
            ]
        )
    )


def key_at(row, offset=timedelta()):
    return row.at_utc.replace(microsecond=0) + offset, row.user_id, row.input_tokens, row.output_tokens


def nearby(row):
    for delta in (-SECOND, timedelta(), SECOND):
        yield key_at(row, delta)


def match_window(session, tenant, model, start, end):
    board, calls = queries(tenant)

    def window(query, col):
        # The two-second halo catches reverse matches outside a split interval.
        rows = session.exec(query.where(col >= start - 2 * SECOND, col < end + 2 * SECOND).limit(CAP + 1)).all()
        if len(rows) > CAP:
            raise ValueError("Over 50,000 rows per source. Split the date range.")
        return rows

    rows = window(board, BOARD.c.occurred_at)
    by_board = Counter(key for row in rows for key in nearby(row))
    by_call = defaultdict(list)
    # Check uniqueness across models; a board event does not store the model ID.
    for call in window(calls, CALL.c.ended_at):
        for key in nearby(call):
            by_call[key].append(call)
    matched = {}
    stats = Counter()
    for row in rows:
        if not start <= row.at_utc < end:
            continue
        found = by_call.get(key_at(row))
        if not found:
            stats["no_call"] += 1
            continue
        call = found[0]
        if len(found) != 1 or by_board[key_at(call)] != 1:
            stats["ambiguous"] += 1
        elif model is not None and call.model_id != model:
            stats["other_model"] += 1
        elif call.status != "SUCCEEDED" or call.usage_source != "PROVIDER" or not same_source(row, call):
            stats["unconfirmed_call"] += 1
        else:
            matched[call.request_id] = (row, call)
    return matched, stats, by_call


def preview(session, es, tenant, model, start, end):
    matched, stats, by_call = match_window(session, tenant, model, start, end)
    changes = []
    for request, events in receipts(es, tenant, list(matched)):
        row, call = matched[request]
        category, after = classify(row, call, events)
        # A fresh preview must not pair a previously corrected event with another call.
        if after and (key_at(row)[0], row.user_id, *after) in by_call:
            stats["target_collision"] += 1
            continue
        stats[f"model_{call.model_id}_{category}"] += 1
        if after:
            changes.append(
                {
                    "id": row.id,
                    "request_id": request,
                    "identity": identity(row, call),
                    "before": [row.input_tokens, row.output_tokens],
                    "after": after,
                }
            )
    changes.sort(key=lambda change: change["id"])
    return changes, dict(sorted(stats.items()))


def read_batch(session, tenant, batch, *, lock=False):
    board, calls = queries(tenant)
    if lock:
        board = board.with_for_update()
        calls = calls.with_for_update()
    ids = [item["id"] for item in batch]
    requests = [item["request_id"] for item in batch]
    rows = {r.id: r for r in session.exec(board.where(BOARD.c.id.in_(ids)))}
    evidence = {r.request_id: r for r in session.exec(calls.where(CALL.c.request_id.in_(requests)))}
    return rows, evidence


def write_changes(session, es, tenant, model, start, end, changes, rollback):
    source, target = ("after", "before") if rollback else ("before", "after")
    seen = set()
    selected = {}
    snapshots = []
    states = set()
    for batch in chunks(changes):
        rows, evidence = read_batch(session, tenant, batch)
        snapshots.append((rows, evidence))
        for item in batch:
            row = rows.get(item["id"])
            call = evidence.get(item["request_id"])
            if (
                not row
                or not call
                or row.id in seen
                or call.request_id in selected
                or not start <= row.at_utc < end
                or call.model_id != model
                or call.user_id != row.user_id
                or not same_source(row, call)
                or not timedelta() <= key_at(row)[0] - key_at(call)[0] <= SECOND
                or call.status != "SUCCEEDED"
                or call.usage_source != "PROVIDER"
                or item["identity"] != identity(row, call)
                or item["before"] != [call.input_tokens, call.output_tokens]
                or len(item["after"]) != 2
                or not all(type(v) is int and v > 0 for v in item["before"] + item["after"])
            ):
                raise ValueError("Plan no longer matches the board or model call.")
            seen.add(row.id)
            selected[call.request_id] = (row, call, item["after"])
            current = [row.input_tokens, row.output_tokens]
            if current not in (item[source], item[target]):
                raise ValueError("Stored tokens changed since preview.")
            states.add(current == item[target])
    if len(states) > 1:
        raise ValueError("Mixed before/after states. Investigate before retrying.")
    if not changes or True in states:
        return 0
    # Rollback reads the independently reviewed original counts even if ES logs have expired.
    if not rollback:
        for key, events in receipts(es, tenant, list(selected)):
            row, call, approved = selected[key]
            if classify(row, call, events)[1] != approved:
                raise ValueError("Source evidence changed. Review a new preview.")
    # Acquire locks only after remote checks; reject changes during the lookup.
    b = BOARD.c
    for batch, original in zip(chunks(changes), snapshots, strict=True):
        if read_batch(session, tenant, batch, lock=True) != original:
            raise ValueError("Source changed while validating the plan.")
    if not rollback:
        # A late neighbour can invalidate the single match without modifying either target.
        latest, _, by_call = match_window(session, tenant, model, start, end)
        if any(
            latest.get(key) != (row, call) or (key_at(row)[0], row.user_id, *after) in by_call
            for key, (row, call, after) in selected.items()
        ):
            raise ValueError("Ambiguous or changed source while validating the plan.")
    for batch in chunks(changes):
        new_i = {item["id"]: item[target][0] for item in batch}
        new_o = {item["id"]: item[target][1] for item in batch}
        stmt = (
            update(BOARD)
            .where(b.tenant_id == tenant, b.kind == "model", b.status == "metered", b.id.in_(list(new_i)))
            .values(input_tokens=case(new_i, value=b.id), output_tokens=case(new_o, value=b.id))
        )
        stmt = apply_strict_tenant_filter(stmt, b.tenant_id)
        updated = session.connection().execute(stmt)
        if updated.rowcount != len(batch):
            raise ValueError("Concurrent change or unknown affected-row count. Transaction cancelled.")
    return len(changes)


def run(args, session, es, now):
    start, end = (instant - timedelta(hours=8) for instant in (args.start, args.end))
    origin = session.get_bind().url
    scope = {
        "version": 1,
        "tenant_id": args.tenant_id,
        "model_id": args.model_id,
        "start": str(args.start),
        "end": str(args.end),
        "database": digest(
            encode(
                [
                    origin.drivername,
                    origin.host,
                    origin.port,
                    origin.query.get("schema") or origin.database or origin.username,
                ]
            )
        ),
    }
    cutoff = min(end, now - 60 * SECOND)
    if args.apply or args.rollback:
        if origin.get_backend_name() in {"mysql", "mariadb"}:
            # Refresh the bounded read after the ES lookup without locking the tenant's entire call history.
            session.connection(execution_options={"isolation_level": "READ COMMITTED"})
        if args.plan.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("Plan exceeds size limit.")
        data = args.plan.read_bytes()
        if digest(data) != args.sha256:
            raise ValueError("Plan checksum mismatch.")
        plan = json.loads(data)
        until = datetime.fromisoformat(plan["cutoff_utc"])
        if plan["scope"] != scope or not start < until <= cutoff or len(plan["changes"]) > CAP:
            raise ValueError("Wrong database, tenant, model or interval.")
        written = write_changes(
            session, es, args.tenant_id, args.model_id, start, until, plan["changes"], args.rollback
        )
        return {"mode": "rollback" if args.rollback else "apply", "updated": written, "sha256": args.sha256}

    if start >= cutoff:
        raise ValueError("No completed interval.")
    changes, stats = preview(session, es, args.tenant_id, args.model_id, start, cutoff)
    summary = {
        "mode": "preview",
        "cutoff_utc": cutoff.isoformat(),
        "stats": stats,
        "candidates": len(changes),
        "before": sum(sum(c["before"]) for c in changes),
        "after": sum(sum(c["after"]) for c in changes),
    }
    if args.plan:
        plan = {"scope": scope, "cutoff_utc": cutoff.isoformat(), "changes": changes}
        data = (json.dumps(plan, sort_keys=True, indent=2) + "\n").encode()
        with os.fdopen(os.open(args.plan, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        summary["sha256"] = digest(data)
    return summary


def beijing(value):
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is not None or instant.microsecond:
        raise argparse.ArgumentTypeError("Use Beijing local time to the second, without offsets.")
    return instant


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--tenant-id", type=int, required=True)
    parser.add_argument("--model-id", type=int, help="Model verified to return cumulative usage")
    parser.add_argument("--start", type=beijing, required=True, help="Beijing date/time (inclusive)")
    parser.add_argument("--end", type=beijing, required=True, help="Beijing date/time (exclusive)")
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--sha256", help="Digest retained separately during preview")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--rollback", action="store_true")
    args = parser.parse_args(argv)
    if args.tenant_id <= 0 or (args.model_id is not None and args.model_id <= 0) or args.start >= args.end:
        parser.error("Use positive IDs and an increasing date range.")
    if args.plan and not args.model_id:
        parser.error("--plan requires an explicitly verified --model-id.")
    if args.apply or args.rollback:
        if not args.plan or not args.sha256:
            parser.error("Writes require --plan and --sha256.")
    elif args.sha256:
        parser.error("--sha256 is only for --apply or --rollback.")
    return args


def execute(args):
    from contextlib import ExitStack

    from elasticsearch import Elasticsearch

    from bisheng.common.services.config_service import settings
    from bisheng.core.context.manager import app_context
    from bisheng.core.database.manager import DatabaseManager, get_sync_db_session

    database = DatabaseManager(settings.database_url, engine_config=settings.database_pool.as_engine_kwargs())
    with tenant_execution_scope(args.tenant_id), ExitStack() as stack:
        stack.callback(database.sync_close)
        app_context.register_context(database)
        es = None
        if not args.rollback:
            cfg = settings.get_telemetry_conf()
            es = stack.enter_context(Elasticsearch(hosts=cfg.elasticsearch_url, **(cfg.ssl_verify or {})))
        with get_sync_db_session() as session, session.begin():
            return run(args, session, es, datetime.now(UTC).replace(tzinfo=None, microsecond=0))


def main():
    args = parse_args(None)
    try:
        result = execute(args)
    except FileExistsError:
        print("Refused: plan file already exists.", file=sys.stderr)
        return 3
    except ValueError as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:
        # Connection exceptions may contain infrastructure credentials.
        print(f"Check failed: {type(exc).__name__}. Verify state before retry.", file=sys.stderr)
        return 4
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
