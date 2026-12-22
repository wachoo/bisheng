"""Asset authors maintain business attribution independently of board operators."""

import json
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import and_, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from bisheng.common.errcode.company_board import BoardLedgerConflictError, BoardLedgerInvalidError
from bisheng.company_board.domain.models.ledger import BoardLedger
from bisheng.company_board.domain.models.supplement import BoardSupplement as Row
from bisheng.company_board.domain.repositories.topic_state import topic_states
from bisheng.core.database import get_async_db_session
from bisheng.knowledge.domain.models.knowledge import Knowledge

KIND = "asset-binding"
DEFAULT_TOPIC = "AI先锋行动"


async def knowledge_asset_type(tenant: int, ident: int) -> int | None:
    async with get_async_db_session() as db:
        query = select(Knowledge.type).where(Knowledge.tenant_id == tenant, Knowledge.id == ident)
        return (await db.exec(query)).first()


def topic_id(tenant, year, name):
    # Same identity as the annual plan when a planner subsequently creates the topic.
    return str(uuid5(NAMESPACE_URL, f"bisheng:board:{tenant}:{year}:topic:None:{name}"))


def binding_id(tenant, key):
    return str(uuid5(NAMESPACE_URL, f"bisheng:board:{tenant}:asset-binding:{key}"))


def binding_query(tenant, cutoff=None, key=None):
    latest = select(Row.id, func.max(Row.revision).label("version")).where(Row.tenant_id == tenant, Row.kind == KIND)
    if cutoff:
        latest = latest.where(Row.business_date <= cutoff)
    if key:
        latest = latest.where(Row.parent_id == key)
    latest = latest.group_by(Row.id).subquery()
    return (
        select(Row)
        .join(latest, and_(Row.id == latest.c.id, Row.revision == latest.c.version))
        .where(Row.tenant_id == tenant, Row.kind == KIND)
    )


async def latest_bindings(tenant, cutoff=None, key=None):
    async with get_async_db_session() as db:
        return {r.parent_id: r for r in (await db.exec(binding_query(tenant, cutoff, key))).all()}


async def write_binding(tenant, key, actor, expected, day, payload):
    ident = binding_id(tenant, key)
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    async with get_async_db_session() as db:
        topic = payload["topic"]
        if topic is not None:
            await db.exec(
                select(BoardLedger.id)
                .where(BoardLedger.tenant_id == tenant, BoardLedger.id == topic)
                .order_by(BoardLedger.revision.desc())
                .limit(1)
                .with_for_update()
            )
            if (await topic_states(db, tenant, topic=topic)).get(topic, {}).get("deleted"):
                raise BoardLedgerInvalidError(msg="该专题已删除。请重新选择。")
        query = select(Row).where(Row.tenant_id == tenant, Row.id == ident).order_by(Row.revision.desc()).limit(1)
        old = (await db.exec(query.with_for_update())).first()
        if old and old.payload == serialized:
            return old.revision
        if (old.revision if old else 0) != expected:
            raise BoardLedgerConflictError()
        row = Row(
            tenant_id=tenant,
            id=ident,
            kind=KIND,
            parent_id=key,
            revision=expected + 1,
            year=day.year,
            business_date=day,
            name=payload["topic_name"],
            payload=serialized,
            operator_id=actor,
            recorded_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db.add(row)
        try:
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            if (latest := (await db.exec(query)).first()) and latest.payload == serialized:
                return latest.revision
            raise BoardLedgerConflictError() from exc
        return expected + 1


def options_from_rows(tenant, year, rows, states):
    canonical = topic_id(tenant, year, DEFAULT_TOPIC)
    deleted = {key for key, state in states.items() if state.get("deleted")}
    marked = {key for key, state in states.items() if state.get("default_for_year") == year}
    topics = [{"id": r["id"], "name": r["name"]} for r in rows if r["kind"] == "topic" and r["id"] not in deleted]
    default = None
    if not (marked | {canonical}) & deleted:
        default = next((r["id"] for r in topics if r["id"] == canonical or r["id"] in marked), None)
        if default is None:
            default = next((r["id"] for r in topics if "".join(r["name"].split()) == DEFAULT_TOPIC), None)
        if default is None:
            default = canonical
            topics.append({"id": canonical, "name": DEFAULT_TOPIC})
    return {
        "year": year,
        "default_topic": default,
        "deleted": deleted,
        "topics": topics,
        "scenes": [{"id": r["id"], "name": r["name"], "topic": r["parent_id"]} for r in rows if r["kind"] == "scene"],
    }


async def binding_options(tenant, year, rows, cutoff=None):
    async with get_async_db_session() as db:
        states = await topic_states(db, tenant, cutoff=cutoff)
    return options_from_rows(tenant, year, rows, states)


def effective_topic(binding, options):
    fallback = next(
        ((t["id"], t["name"]) for t in options["topics"] if t["id"] == options["default_topic"]),
        (None, ""),
    )
    meta = json.loads(binding.payload) if binding else {}
    if not meta.get("topic") or meta["topic"] in options["deleted"]:
        return fallback
    name = meta["topic_name"]
    current = next((t for t in options["topics"] if t["id"] == meta["topic"]), None)
    if not current:
        current = next((t for t in options["topics"] if t["name"] == name), None)
    if current:
        return current["id"], current["name"]
    historical = topic_id(binding.tenant_id, options["year"], name)
    if "".join(name.split()) == DEFAULT_TOPIC or historical in options["deleted"]:
        return fallback
    return historical, name


async def legacy_assignments(tenant, year, cutoff, plan, *, session=None):
    """Index legacy scene links and representative cases by asset within a reporting year."""
    latest = (
        select(Row.id, func.max(Row.revision).label("version"))
        .where(
            Row.tenant_id == tenant,
            Row.year == year,
            Row.kind.in_(("case", "scene-asset")),
            Row.business_date <= cutoff,
        )
        .group_by(Row.id)
        .subquery()
    )
    query = (
        select(Row)
        .join(latest, and_(Row.id == latest.c.id, Row.revision == latest.c.version))
        .where(Row.tenant_id == tenant)
        .order_by(Row.business_date, Row.id)
    )
    if session is None:
        async with get_async_db_session() as db:
            old = (await db.exec(query)).all()
    else:
        old = (await session.exec(query)).all()
    scene_topics = {r["id"]: r["parent_id"] for r in plan if r["kind"] == "scene"}
    topics = {r["id"]: r["name"] for r in plan if r["kind"] == "topic"}
    by_asset = {}

    def add(key, topic, scene=None, case=None):
        if not key or topic not in topics:
            return
        data = by_asset.setdefault(
            key, {"topic": topic, "topic_name": topics[topic], "scenes": [], "case_name": "", "case_fields": {}}
        )
        if scene and scene_topics.get(scene) == topic and scene not in data["scenes"]:
            data["scenes"].append(scene)
        if case:
            data.update(
                topic=topic,
                topic_name=topics[topic],
                case_name=case.name,
                case_fields={k: v for k, v in json.loads(case.payload).items() if k not in ("scene", "assets")},
            )

    for row in plan:
        if row["kind"] == "release" and row.get("effective_date") and row["effective_date"] <= cutoff:
            add(row["asset_key"], scene_topics.get(row["parent_id"]), row["parent_id"])
    for row in old:
        fields = json.loads(row.payload)
        if row.kind == "case":
            for key in fields.get("assets", "").split(","):
                add(key.strip(), row.parent_id, fields.get("scene"), row)
        elif not fields.get("end") or fields["end"] >= cutoff.isoformat():
            add(fields["asset"], scene_topics.get(row.parent_id), row.parent_id)
    return by_asset


async def binding_history(tenant, cutoff):
    query = select(Row).where(Row.kind == KIND, Row.tenant_id == tenant, Row.business_date <= cutoff)
    async with get_async_db_session() as db:
        return (await db.exec(query.order_by(Row.parent_id, Row.business_date, Row.revision))).all()


async def bound_scene_options(tenant, binding, opts, topic):
    if not binding:
        return
    from bisheng.company_board.domain.models.ledger import BoardLedger

    missing = set(json.loads(binding.payload)["scenes"]) - {s["id"] for s in opts["scenes"]}
    if not missing:
        return
    query = (
        select(BoardLedger)
        .where(BoardLedger.tenant_id == tenant, BoardLedger.kind == "scene", BoardLedger.id.in_(missing))
        .order_by(BoardLedger.revision.desc())
    )
    async with get_async_db_session() as db:
        for r in (await db.exec(query)).all():
            if r.id in missing:
                opts["scenes"].append({"id": r.id, "name": f"{r.year} · {r.name}", "topic": topic})
                missing.remove(r.id)


async def legacy_profile(tenant, keys, cutoff):
    versions = (
        select(Row.id, func.max(Row.revision).label("version"))
        .where(
            Row.tenant_id == tenant,
            Row.kind == "asset-profile",
            Row.parent_id.in_(keys),
            Row.business_date <= cutoff,
        )
        .group_by(Row.id)
        .subquery()
    )
    query = (
        select(Row)
        .join(versions, and_(Row.id == versions.c.id, Row.revision == versions.c.version))
        .where(Row.tenant_id == tenant)
        .order_by(Row.business_date.desc(), Row.id.desc())
        .limit(1)
    )
    async with get_async_db_session() as db:
        row = (await db.exec(query)).first()
    return json.loads(row.payload) if row else {}


async def first_binding_dates(tenant, cutoff):
    query = (
        select(Row.parent_id, func.min(Row.business_date))
        .where(
            Row.tenant_id == tenant,
            Row.kind == KIND,
            Row.business_date <= cutoff,
        )
        .group_by(Row.parent_id)
    )
    async with get_async_db_session() as db:
        return dict((await db.exec(query)).all())
