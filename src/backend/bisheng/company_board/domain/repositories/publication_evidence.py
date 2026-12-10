"""Canonical first-release facts, shared by the directory and the employee query."""

from sqlalchemy import Date, String, and_, case, func, literal, or_, type_coerce, union_all
from sqlmodel import select

from bisheng.company_board.domain.models.ledger import BoardLedger as Ledger
from bisheng.company_board.domain.models.supplement import BoardSupplement as Supplement
from bisheng.database.models.audit_log import AuditLog


def first_registrations(tenant, *, asset_keys=None):
    revisions = (
        select(Ledger.id, func.max(Ledger.revision).label("revision"))
        .where(Ledger.tenant_id == tenant, Ledger.kind == "release")
        .group_by(Ledger.id)
        .subquery()
    )
    ranked = (
        select(
            Ledger.asset_key,
            Ledger.name,
            Ledger.parent_id,
            Ledger.department_id,
            Ledger.effective_date,
            func.row_number()
            .over(partition_by=Ledger.asset_key, order_by=(Ledger.effective_date, Ledger.id))
            .label("n"),
        )
        .join(revisions, and_(Ledger.id == revisions.c.id, Ledger.revision == revisions.c.revision))
        .where(Ledger.tenant_id == tenant, Ledger.effective_date.is_not(None), Ledger.asset_key.is_not(None))
    )
    if asset_keys is not None:
        ranked = ranked.where(Ledger.asset_key.in_(asset_keys))
    ranked = ranked.subquery()
    return select(ranked).where(ranked.c.n == 1).cte("first_registration")


def publication_history(tenant, dialect):
    """A legacy freeze supersedes later app audits, including an explicitly unknown baseline."""
    path = "$.app_id"
    app_id = func.json_extract(AuditLog.audit_metadata, path)
    if dialect == "mysql":
        is_string = func.json_type(app_id) == "STRING"
        app_id = func.json_unquote(app_id).collate("utf8mb4_unicode_ci")
    else:
        is_string = func.json_type(AuditLog.audit_metadata, path) == "text"
    audits = (
        select(
            (literal("app:") + type_coerce(app_id, String)).label("asset_key"),
            type_coerce(func.date(func.min(AuditLog.create_time)), Date).label("day"),
        )
        .where(AuditLog.tenant_id == tenant, AuditLog.action == "app.release.online", is_string, app_id != "")
        .group_by("asset_key")
    )
    watches = select(Supplement.parent_id.label("asset_key"), Supplement.business_date.label("day")).where(
        Supplement.tenant_id == tenant, Supplement.kind == "publication-watch", Supplement.business_date.is_not(None)
    )
    observations = union_all(audits, watches).subquery()
    frozen = (
        select(Supplement.parent_id.label("asset_key"), Supplement.business_date.label("day"))
        .where(Supplement.tenant_id == tenant, Supplement.kind == "publication-legacy")
        .cte("frozen_publication")
    )
    return union_all(
        select(observations.c.asset_key, func.min(observations.c.day).label("day"))
        .outerjoin(frozen, frozen.c.asset_key == observations.c.asset_key)
        .where(frozen.c.asset_key.is_(None))
        .group_by(observations.c.asset_key),
        select(frozen.c.asset_key, frozen.c.day).where(frozen.c.day.is_not(None)),
    ).cte("observed_publication")


def first_release_day(registration, observation, creation):
    return case(
        (registration.is_(None), func.coalesce(observation, creation)),
        (or_(observation.is_(None), registration <= observation), registration),
        else_=observation,
    )
