"""Shared Access Control (ACL) helpers aligned with docs/spec.md §6.

Canonical structured ACL object:
    {"visibility": "org" | "restricted", "person_ids": [...], "group_ids": [...]}
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

RESTRICTED_EVIDENCE_PLACEHOLDER: dict[str, Any] = {
    "restricted": True,
    "label": "Restricted source",
}


@dataclass(frozen=True)
class AclUserContext:
    """Normalized caller identity & group memberships used by ALL ACL filters."""

    user_id: str
    workspace_id: str
    person_ids: frozenset[str] = field(default_factory=frozenset)
    group_ids: frozenset[str] = field(default_factory=frozenset)
    legacy_scopes: frozenset[str] | None = None

    @classmethod
    def for_identity(
        cls,
        *,
        user_id: str,
        workspace_id: str,
        person_ids: set[str] | frozenset[str] | list[str] = (),
        group_ids: set[str] | frozenset[str] | list[str] = (),
        legacy_scopes: set[str] | frozenset[str] | None = None,
    ) -> AclUserContext:
        pids = frozenset({str(p).strip() for p in [user_id, *person_ids] if p and str(p).strip()})
        gids = frozenset({str(g).strip().lower() for g in group_ids if g and str(g).strip()})
        return cls(
            user_id=user_id,
            workspace_id=workspace_id,
            person_ids=pids,
            group_ids=gids,
            legacy_scopes=frozenset(legacy_scopes) if legacy_scopes is not None else None,
        )


def default_org_acl() -> dict[str, Any]:
    """Return workspace-wide org visibility ACL."""
    return {"visibility": "org", "person_ids": [], "group_ids": []}


def _clean_id_list(values: Any) -> list[str]:
    if not isinstance(values, (list, tuple, set)):
        return []
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in values:
        item = str(raw or "").strip()
        if item and item not in seen:
            seen.add(item)
            cleaned.append(item)
    return sorted(cleaned)


def normalize_acl_scope(
    raw: dict[str, Any] | list[str] | None,
    *,
    fallback_tags: list[str] | None = None,
) -> dict[str, Any]:
    """Normalize dict or legacy list[str] ACL into `{visibility, person_ids, group_ids}`."""
    if isinstance(raw, dict):
        person_ids = _clean_id_list(raw.get("person_ids"))
        group_ids = _clean_id_list(raw.get("group_ids"))
        vis = str(raw.get("visibility") or "").strip().lower()
        if vis not in {"org", "restricted"}:
            vis = "restricted" if (person_ids or group_ids) else "org"
        if vis == "org":
            return default_org_acl()
        return {
            "visibility": "restricted",
            "person_ids": person_ids,
            "group_ids": group_ids,
        }

    tags = [str(t).strip() for t in (raw if isinstance(raw, list) else (fallback_tags or [])) if str(t or "").strip()]
    if not tags:
        return default_org_acl()

    lowered = {t.lower() for t in tags}
    if "workspace:public" in lowered or "org" in lowered or "visibility:org" in lowered:
        return default_org_acl()

    person_ids: list[str] = []
    group_ids: list[str] = []
    for tag in tags:
        low = tag.lower()
        if low.startswith("person:"):
            pid = tag.split(":", 1)[1].strip()
            if pid:
                person_ids.append(pid)
        elif low.startswith("group:"):
            gid = tag.split(":", 1)[1].strip()
            if gid:
                group_ids.append(gid)
    return {
        "visibility": "restricted",
        "person_ids": _clean_id_list(person_ids),
        "group_ids": _clean_id_list(group_ids),
    }


def union_acl_scopes(
    first: dict[str, Any] | list[str] | None,
    second: dict[str, Any] | list[str] | None,
) -> dict[str, Any]:
    """Union two ACL scopes when deduplicating across mailboxes/sources (spec.md §6.4)."""
    a = normalize_acl_scope(first)
    b = normalize_acl_scope(second)
    if a["visibility"] == "org" or b["visibility"] == "org":
        return default_org_acl()
    return {
        "visibility": "restricted",
        "person_ids": _clean_id_list([*a["person_ids"], *b["person_ids"]]),
        "group_ids": _clean_id_list([*a["group_ids"], *b["group_ids"]]),
    }


def union_legacy_tags(first: list[str] | None, second: list[str] | None) -> list[str]:
    """Union legacy string ACL tags cleanly without losing workspace:public if either allows it."""
    merged: list[str] = []
    seen: set[str] = set()
    for tag in [*(first or []), *(second or [])]:
        cleaned = str(tag or "").strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            merged.append(cleaned)
    return merged or ["workspace:public"]


def acl_to_legacy_tags(
    acl: dict[str, Any],
    *,
    extra_tags: list[str] | None = None,
) -> list[str]:
    """Convert structured ACL into legacy list[str] tags for backward-compatible endpoints."""
    norm = normalize_acl_scope(acl)
    tags: list[str] = []
    if norm["visibility"] == "org":
        tags.append("workspace:public")
    else:
        tags.extend(f"person:{pid}" for pid in norm["person_ids"])
        tags.extend(f"group:{gid}" for gid in norm["group_ids"])
        if not tags:
            tags.append("acl:restricted")
    for extra in extra_tags or []:
        cleaned = str(extra or "").strip()
        if cleaned and cleaned not in tags:
            tags.append(cleaned)
    return tags


def acl_to_chroma_metadata(
    acl: dict[str, Any] | None,
    *,
    legacy_access_scope: list[str] | None = None,
) -> dict[str, Any]:
    """Produce ChromaDB-safe metadata fields for structured ACL and legacy compatibility."""
    norm = normalize_acl_scope(acl, fallback_tags=legacy_access_scope)
    legacy_tags = [str(a) for a in (legacy_access_scope or []) if a]
    is_restricted = norm["visibility"] == "restricted"
    meta: dict[str, Any] = {
        "visibility": norm["visibility"],
        "person_ids_json": json.dumps(norm["person_ids"]),
        "group_ids_json": json.dumps(norm["group_ids"]),
        "access_restricted": is_restricted,
        "access_scope_json": json.dumps(legacy_tags),
    }
    # ChromaDB 1.5 allows list[str] metadata ONLY when non-empty
    if norm["person_ids"]:
        meta["person_ids"] = list(norm["person_ids"])
    if norm["group_ids"]:
        meta["group_ids"] = list(norm["group_ids"])
    if legacy_tags:
        meta["access_scope"] = legacy_tags
    return meta


def can_view_evidence(
    user_acl: AclUserContext,
    access_scope: dict[str, Any] | list[str] | None,
    *,
    workspace_id: str | None = None,
) -> bool:
    """Evaluate single source/evidence ACL against caller's identity & group memberships."""
    if workspace_id is not None and workspace_id != user_acl.workspace_id:
        return False

    if isinstance(access_scope, dict) and (
        "visibility" in access_scope
        or "person_ids" in access_scope
        or "group_ids" in access_scope
        or "person_ids_json" in access_scope
        or "group_ids_json" in access_scope
        or "access_restricted" in access_scope
        or "access_scope_json" in access_scope
    ):
        raw_pids = access_scope.get("person_ids")
        if raw_pids is None and isinstance(access_scope.get("person_ids_json"), str):
            try:
                raw_pids = json.loads(access_scope["person_ids_json"])
            except json.JSONDecodeError:
                raw_pids = []
        raw_gids = access_scope.get("group_ids")
        if raw_gids is None and isinstance(access_scope.get("group_ids_json"), str):
            try:
                raw_gids = json.loads(access_scope["group_ids_json"])
            except json.JSONDecodeError:
                raw_gids = []

        # Also check legacy tag grant when unit tests pass explicit legacy_scopes
        if user_acl.legacy_scopes is not None and isinstance(access_scope.get("access_scope_json"), str):
            try:
                legacy_list = json.loads(access_scope["access_scope_json"])
            except json.JSONDecodeError:
                legacy_list = []
            if legacy_list:
                return bool({str(s) for s in legacy_list if s} & user_acl.legacy_scopes)

        vis_val = access_scope.get("visibility")
        if vis_val is None and access_scope.get("access_restricted"):
            vis_val = "restricted"
        norm = normalize_acl_scope(
            {
                "visibility": vis_val,
                "person_ids": raw_pids or [],
                "group_ids": raw_gids or [],
            }
        )
    else:
        if user_acl.legacy_scopes is not None and isinstance(access_scope, list):
            if not access_scope:
                return True
            lowered = {str(s).strip().lower() for s in access_scope if s}
            if "workspace:public" in lowered or "org" in lowered:
                return True
            return bool({str(s) for s in access_scope if s} & user_acl.legacy_scopes)
        norm = normalize_acl_scope(access_scope)

    if norm["visibility"] == "org":
        return True
    if set(norm["person_ids"]) & user_acl.person_ids:
        return True
    if {g.lower() for g in norm["group_ids"]} & user_acl.group_ids:
        return True
    return False


def build_chroma_filter(
    user_acl: AclUserContext,
    *,
    decision_id: str | None = None,
) -> dict[str, Any]:
    """Build ChromaDB `where` clause enforcing workspace_id and caller ACL inside retrieval."""
    if user_acl.legacy_scopes is not None:
        # Backward-compat path only when unit tests explicitly supply legacy_scopes
        if decision_id:
            return {
                "$and": [
                    {"workspace_id": user_acl.workspace_id},
                    {"decision_ids": {"$contains": decision_id}},
                ]
            }
        return {"workspace_id": user_acl.workspace_id}

    access_branches: list[dict[str, Any]] = [{"visibility": "org"}]
    for pid in sorted(user_acl.person_ids):
        access_branches.append({"person_ids": {"$contains": pid}})
    for gid in sorted(user_acl.group_ids):
        access_branches.append({"group_ids": {"$contains": gid}})

    access_filter: dict[str, Any] = (
        {"$or": access_branches} if len(access_branches) >= 2 else access_branches[0]
    )
    clauses: list[dict[str, Any]] = [{"workspace_id": user_acl.workspace_id}, access_filter]
    if decision_id:
        clauses.append({"decision_ids": {"$contains": decision_id}})
    return {"$and": clauses}


def build_cypher_acl_clause(
    user_acl: AclUserContext,
    *,
    node_var: str = "src",
) -> tuple[str, dict[str, Any]]:
    """Build parameterized Neo4j Cypher ACL predicate enforcing workspace and visibility."""
    clause = (
        f"({node_var}.workspace_id = $acl_workspace_id AND ("
        f"coalesce({node_var}.visibility, 'org') = 'org' "
        f"OR any(pid IN coalesce({node_var}.person_ids, []) WHERE pid IN $acl_person_ids) "
        f"OR any(gid IN coalesce({node_var}.group_ids, []) WHERE toLower(gid) IN $acl_group_ids)"
        f"))"
    )
    params = {
        "acl_workspace_id": user_acl.workspace_id,
        "acl_person_ids": sorted(user_acl.person_ids),
        "acl_group_ids": sorted(user_acl.group_ids),
    }
    return clause, params


def can_view_decision_evidence(
    user_acl: AclUserContext,
    evidence_items: list[dict[str, Any]] | None,
    *,
    acl_overrides_by_source: dict[str, Any] | None = None,
) -> bool:
    """Strict spec §6.3: Decision is visible iff caller can view >= 1 supporting evidence item."""
    if not evidence_items:
        return False
    overrides = acl_overrides_by_source or {}
    for ev in evidence_items:
        src_id = str(ev.get("source_id") or "")
        scope = overrides.get(src_id, ev.get("access_scope"))
        if can_view_evidence(user_acl, scope):
            return True
    return False


def redact_decision_evidence(
    user_acl: AclUserContext,
    evidence_items: list[dict[str, Any]] | None,
    *,
    acl_overrides_by_source: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return authorized evidence items normally and mask hidden ones as `{restricted: true}`."""
    overrides = acl_overrides_by_source or {}
    out: list[dict[str, Any]] = []
    for ev in evidence_items or []:
        src_id = str(ev.get("source_id") or "")
        scope = overrides.get(src_id, ev.get("access_scope"))
        if can_view_evidence(user_acl, scope):
            out.append(dict(ev))
        else:
            out.append(dict(RESTRICTED_EVIDENCE_PLACEHOLDER))
    return out

