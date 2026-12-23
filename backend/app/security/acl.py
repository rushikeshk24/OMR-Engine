
"""ONE central ACL enforcement module (spec.md §6.2 & §6.3).

Every store query (ChromaDB, Neo4j, PostgreSQL/SQLite) and endpoint response redaction
MUST call helpers from this module. Admin is NOT a super-reader.
"""

from __future__ import annotations

from typing import Any

from agents.acl import (
    RESTRICTED_EVIDENCE_PLACEHOLDER,
    AclUserContext,
)
from agents.acl import (
    build_chroma_filter as _core_build_chroma_filter,
)
from agents.acl import (
    build_cypher_acl_clause as _core_build_cypher_acl_clause,
)
from agents.acl import (
    can_view_decision_evidence as _core_can_view_decision,
)
from agents.acl import (
    can_view_evidence as _core_can_view_evidence,
)
from agents.acl import (
    redact_decision_evidence as _core_redact_evidence,
)
from sqlalchemy import cast, func, or_, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session, object_session

from app.models.ingestion import CleanItem
from app.models.workspace import PersonIdentity, User, Workspace


def resolve_user_acl(
    db: Session | None,
    user: User | AclUserContext,
    *,
    explicit_legacy_scope: set[str] | None = None,
) -> AclUserContext:
    """Resolve all person_ids and group_ids for user without Admin super-reader bypass."""
    if isinstance(user, AclUserContext):
        return user

    session = db or object_session(user)
    person_ids: set[str] = {user.id}
    group_ids: set[str] = set()

    if session is not None:
        matched_identities = list(
            session.scalars(
                select(PersonIdentity).where(
                    PersonIdentity.workspace_id == user.workspace_id,
                    (PersonIdentity.person_id == user.id)
                    | (func.lower(PersonIdentity.email) == user.email.lower()),
                )
            ).all()
        )

        for ident in matched_identities:
            if ident.person_id:
                person_ids.add(ident.person_id)

        ws = session.get(Workspace, user.workspace_id)

        if ws is not None and isinstance(ws.settings, dict):
            user_groups = ws.settings.get("user_groups") or {}

            if isinstance(user_groups, dict):
                for key in (user.email.lower(), user.id):
                    raw_grps = user_groups.get(key) or []

                    if isinstance(raw_grps, list):
                        group_ids.update(
                            str(g).strip().lower()
                            for g in raw_grps
                            if g and str(g).strip()
                        )

    return AclUserContext.for_identity(
        user_id=user.id,
        workspace_id=user.workspace_id,
        person_ids=person_ids,
        group_ids=group_ids,
        legacy_scopes=explicit_legacy_scope,
    )


def build_chroma_filter(
    user: User | AclUserContext,
    *,
    decision_id: str | None = None,
    db: Session | None = None,
) -> dict[str, Any]:
    """Central ChromaDB where clause enforcing workspace isolation and user ACL."""
    ctx = resolve_user_acl(db, user)
    return _core_build_chroma_filter(ctx, decision_id=decision_id)


def build_cypher_acl_clause(
    user: User | AclUserContext,
    *,
    node_var: str = "src",
    db: Session | None = None,
) -> tuple[str, dict[str, Any]]:
    """Central Neo4j Cypher predicate for node visibility."""
    ctx = resolve_user_acl(db, user)
    return _core_build_cypher_acl_clause(ctx, node_var=node_var)


def sql_acl_predicate(
    user: User | AclUserContext,
    model: Any,
    *,
    db: Session | None = None,
) -> Any:
    """Build SQLAlchemy WHERE predicate enforcing workspace and JSON/JSONB ACL."""

    ctx = resolve_user_acl(db, user)

    session = db or (
        object_session(user) if isinstance(user, User) else None
    )

    dialect_name = (
        session.get_bind().dialect.name
        if session is not None and session.get_bind() is not None
        else "sqlite"
    )

    if dialect_name == "postgresql":
        # Explicit JSONB cast is required for PostgreSQL containment (@>).
        acl_jsonb = cast(model.acl_scope, JSONB)

        clauses = [
            acl_jsonb["visibility"].astext == "org"
        ]

        for pid in sorted(ctx.person_ids):
            clauses.append(
                acl_jsonb.contains({"person_ids": [pid]})
            )

        for gid in sorted(ctx.group_ids):
            clauses.append(
                acl_jsonb.contains({"group_ids": [gid]})
            )

        return (
            (model.workspace_id == ctx.workspace_id)
            & or_(*clauses)
        )

    # Portable SQLite 3.38+ predicate via json_extract and json_each.
    table_name = model.__tablename__

    clauses = [
        func.json_extract(
            model.acl_scope,
            "$.visibility",
        ) == "org"
    ]

    for idx, pid in enumerate(sorted(ctx.person_ids)):
        pname = f"acl_pid_{table_name}_{idx}"

        clauses.append(
            text(
                f"EXISTS (SELECT 1 FROM json_each({table_name}.acl_scope, '$.person_ids') "
                f"WHERE value = :{pname})"
            ).bindparams(**{pname: pid})
        )

    for idx, gid in enumerate(sorted(ctx.group_ids)):
        gname = f"acl_gid_{table_name}_{idx}"

        clauses.append(
            text(
                f"EXISTS (SELECT 1 FROM json_each({table_name}.acl_scope, '$.group_ids') "
                f"WHERE lower(value) = :{gname})"
            ).bindparams(**{gname: gid.lower()})
        )

    return (
        (model.workspace_id == ctx.workspace_id)
        & or_(*clauses)
    )


def can_view_evidence(
    user: User | AclUserContext,
    access_scope: dict[str, Any] | list[str] | None,
    *,
    workspace_id: str | None = None,
    db: Session | None = None,
) -> bool:
    """Central check deciding whether caller can see a single evidence/source ACL."""
    ctx = resolve_user_acl(db, user)

    return _core_can_view_evidence(
        ctx,
        access_scope,
        workspace_id=workspace_id,
    )


def load_clean_acl_map(
    db: Session,
    *,
    workspace_id: str,
    source_ids: set[str] | list[str],
) -> dict[str, dict[str, Any]]:
    """Fetch authoritative acl_scope per source_id in workspace_id."""

    clean_ids = sorted(
        {
            str(source_id).strip()
            for source_id in source_ids
            if source_id and str(source_id).strip()
        }
    )

    if not clean_ids:
        return {}

    rows = db.execute(
        select(
            CleanItem.source_id,
            CleanItem.acl_scope,
        ).where(
            CleanItem.workspace_id == workspace_id,
            CleanItem.source_id.in_(clean_ids),
        )
    ).all()

    return {
        str(source_id): dict(acl or {})
        for source_id, acl in rows
        if acl
    }


def can_view_decision(
    user: User | AclUserContext,
    evidence_items: list[dict[str, Any]] | None,
    *,
    clean_acl_by_source: dict[str, Any] | None = None,
    db: Session | None = None,
) -> bool:
    """Central strict decision visibility rule (caller must see >= 1 evidence item)."""

    ctx = resolve_user_acl(db, user)

    return _core_can_view_decision(
        ctx,
        evidence_items,
        acl_overrides_by_source=clean_acl_by_source,
    )


def redact_decision_evidence(
    user: User | AclUserContext,
    evidence_items: list[dict[str, Any]] | None,
    *,
    clean_acl_by_source: dict[str, Any] | None = None,
    db: Session | None = None,
) -> list[dict[str, Any]]:
    """Replace hidden evidence with the restricted-source placeholder."""

    ctx = resolve_user_acl(db, user)

    return _core_redact_evidence(
        ctx,
        evidence_items,
        acl_overrides_by_source=clean_acl_by_source,
    )


__all__ = [
    "RESTRICTED_EVIDENCE_PLACEHOLDER",
    "AclUserContext",
    "build_chroma_filter",
    "build_cypher_acl_clause",
    "can_view_decision",
    "can_view_evidence",
    "load_clean_acl_map",
    "redact_decision_evidence",
    "resolve_user_acl",
    "sql_acl_predicate",
]
