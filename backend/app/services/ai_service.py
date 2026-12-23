"""Backend service managing workspace AI settings, encrypted secrets, preferences & usage."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai.errors import MissingCredentials, UnsupportedModel
from app.ai.interfaces import ALL_CAPABILITIES, CapabilityName
from app.ai.registry import (
    HOSTED_PROVIDER_IDS,
    infer_embedding_dimensions,
    load_workspace_ai_settings,
    load_workspace_secrets_map,
    resolve_capability_selection,
    test_provider_connection,
    validate_model_for_capability,
)
from app.core.config import get_settings
from app.core.security import encrypt_secret
from app.db.chroma_client import resolve_chroma_collection_name
from app.models.ai import AIUsageLog, UserAIPreference, WorkspaceAISecret, WorkspaceAISettings
from app.models.governance import AuditLog
from app.schemas.ai import (
    AIUsageBreakdownItem,
    AIUsageSummaryResponse,
    CapabilityModelSelection,
    ProviderSecretStatus,
    ProviderTestResponse,
    UserAIPreferenceResponse,
    WorkspaceAISettingsResponse,
    WorkspaceAISettingsUpdateRequest,
)

logger = structlog.get_logger(__name__)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _key_hint(raw_key: str) -> str:
    cleaned = raw_key.strip()
    if len(cleaned) <= 4:
        return "****"
    return f"****{cleaned[-4:]}"


def _serialize_capability_configs(
    raw: dict[str, Any] | None,
    *,
    default_chat: tuple[str, str],
    default_emb: tuple[str, str],
) -> dict[str, CapabilityModelSelection]:
    out: dict[str, CapabilityModelSelection] = {}
    src = raw or {}
    for cap in ALL_CAPABILITIES:
        item = src.get(cap)
        if isinstance(item, dict) and item.get("provider_id") and item.get("model_id"):
            out[cap] = CapabilityModelSelection(
                provider_id=str(item["provider_id"]).strip().lower(),
                model_id=str(item["model_id"]).strip(),
            )
        elif cap == "embeddings":
            out[cap] = CapabilityModelSelection(provider_id=default_emb[0], model_id=default_emb[1])
        else:
            out[cap] = CapabilityModelSelection(provider_id=default_chat[0], model_id=default_chat[1])
    return out


class AIService:
    """Orchestrates per-workspace AI configuration, encrypted credentials, and usage reporting."""

    @staticmethod
    def get_or_initialize_settings(db: Session, *, workspace_id: str) -> WorkspaceAISettings:
        row = load_workspace_ai_settings(db, workspace_id)
        if row is not None:
            return row
        cfg = get_settings()
        def_chat_prov = cfg.answer_provider.strip().lower() or "ollama"
        def_chat_mod = cfg.answer_model.strip() or cfg.ollama_model
        def_emb_prov = cfg.embedding_provider.strip().lower() or "ollama"
        def_emb_mod = cfg.embedding_model.strip() or cfg.ollama_embedding_model
        dims = infer_embedding_dimensions(def_emb_prov, def_emb_mod, cfg)
        active_col = resolve_chroma_collection_name(
            cfg, provider_name=def_emb_prov, model_name=def_emb_mod, dimensions=dims
        )
        row = WorkspaceAISettings(
            workspace_id=workspace_id,
            default_chat_provider=def_chat_prov,
            default_chat_model=def_chat_mod,
            default_embedding_provider=def_emb_prov,
            default_embedding_model=def_emb_mod,
            capability_configs={
                "extraction": {
                    "provider_id": cfg.extractor_provider.strip().lower() or def_chat_prov,
                    "model_id": cfg.extractor_model.strip() or def_chat_mod,
                },
                "query_routing": {
                    "provider_id": cfg.query_router_provider.strip().lower() or def_chat_prov,
                    "model_id": cfg.query_router_model.strip() or def_chat_mod,
                },
                "answer_synthesis": {"provider_id": def_chat_prov, "model_id": def_chat_mod},
                "citation_verification": {
                    "provider_id": cfg.citation_verifier_provider.strip().lower() or def_chat_prov,
                    "model_id": cfg.citation_verifier_model.strip() or def_chat_mod,
                },
                "embeddings": {"provider_id": def_emb_prov, "model_id": def_emb_mod},
            },
            ollama_base_url=cfg.ollama_base_url,
            hosted_providers_enabled=False,
            hosted_disclosure_acknowledged=False,
            employee_selection_enabled=False,
            employee_allow_list=[
                {"provider_id": "ollama", "model_id": cfg.ollama_model},
            ],
            active_embedding_collection=active_col,
        )
        db.add(row)
        try:
            db.commit()
            db.refresh(row)
            return row
        except IntegrityError:
            # Concurrent first-request initialization race: reload the committed winner row.
            db.rollback()
            existing = load_workspace_ai_settings(db, workspace_id)
            if existing is not None:
                return existing
            raise

    @classmethod
    def get_settings_response(cls, db: Session, *, workspace_id: str) -> WorkspaceAISettingsResponse:
        cfg = get_settings()
        row = load_workspace_ai_settings(db, workspace_id)
        if row is None:
            row = cls.get_or_initialize_settings(db, workspace_id=workspace_id)
        secrets_map = load_workspace_secrets_map(db, workspace_id)

        secret_statuses: list[ProviderSecretStatus] = []
        env_keys = {
            "anthropic": cfg.anthropic_api_key.strip(),
            "openai": cfg.openai_api_key.strip(),
            "gemini": cfg.gemini_api_key.strip(),
        }
        for pid in ("anthropic", "openai", "gemini"):
            sec = secrets_map.get(pid)
            if sec is not None and sec.encrypted_api_key:
                secret_statuses.append(
                    ProviderSecretStatus(
                        provider_id=pid,
                        has_secret=True,
                        key_hint=sec.key_hint or "****",
                        source="workspace",
                    )
                )
            elif env_keys[pid]:
                secret_statuses.append(
                    ProviderSecretStatus(
                        provider_id=pid,
                        has_secret=True,
                        key_hint=_key_hint(env_keys[pid]),
                        source="env",
                    )
                )
            else:
                secret_statuses.append(ProviderSecretStatus(provider_id=pid, has_secret=False, source="none"))

        emb_dims = infer_embedding_dimensions(
            row.default_embedding_provider, row.default_embedding_model, cfg
        )
        active_col = row.active_embedding_collection or resolve_chroma_collection_name(
            cfg,
            provider_name=row.default_embedding_provider,
            model_name=row.default_embedding_model,
            dimensions=emb_dims,
        )
        return WorkspaceAISettingsResponse(
            workspace_id=workspace_id,
            default_chat_provider=row.default_chat_provider,
            default_chat_model=row.default_chat_model,
            default_embedding_provider=row.default_embedding_provider,
            default_embedding_model=row.default_embedding_model,
            capability_configs=_serialize_capability_configs(
                row.capability_configs,
                default_chat=(row.default_chat_provider, row.default_chat_model),
                default_emb=(row.default_embedding_provider, row.default_embedding_model),
            ),
            ollama_base_url=row.ollama_base_url or cfg.ollama_base_url,
            hosted_providers_enabled=row.hosted_providers_enabled,
            hosted_disclosure_acknowledged=row.hosted_disclosure_acknowledged,
            hosted_disclosure_acknowledged_at=row.hosted_disclosure_acknowledged_at,
            employee_selection_enabled=row.employee_selection_enabled,
            employee_allow_list=[
                CapabilityModelSelection(
                    provider_id=str(item.get("provider_id") or "").strip().lower(),
                    model_id=str(item.get("model_id") or "").strip(),
                )
                for item in (row.employee_allow_list or [])
                if isinstance(item, dict) and item.get("provider_id") and item.get("model_id")
            ],
            active_embedding_collection=active_col,
            provider_secrets=secret_statuses,
        )

    @classmethod
    def update_settings(
        cls,
        db: Session,
        *,
        workspace_id: str,
        actor_user_id: str,
        payload: WorkspaceAISettingsUpdateRequest,
        ip_address: str | None = None,
    ) -> WorkspaceAISettingsResponse:
        row = cls.get_or_initialize_settings(db, workspace_id=workspace_id)
        changed_fields: list[str] = []

        # 1. Hosted opt-in & disclosure updates
        next_hosted_enabled = (
            payload.hosted_providers_enabled
            if payload.hosted_providers_enabled is not None
            else row.hosted_providers_enabled
        )
        next_disclosure = (
            payload.hosted_disclosure_acknowledged
            if payload.hosted_disclosure_acknowledged is not None
            else row.hosted_disclosure_acknowledged
        )
        if next_hosted_enabled and not next_disclosure:
            raise MissingCredentials(
                "Enabling hosted AI providers requires acknowledging the external data-transfer and billing disclosure.",
                provider_id="hosted",
            )
        if payload.hosted_providers_enabled is not None:
            row.hosted_providers_enabled = payload.hosted_providers_enabled
            changed_fields.append("hosted_providers_enabled")
        if payload.hosted_disclosure_acknowledged is not None:
            row.hosted_disclosure_acknowledged = payload.hosted_disclosure_acknowledged
            if payload.hosted_disclosure_acknowledged:
                row.hosted_disclosure_acknowledged_at = _utcnow()
                row.hosted_disclosure_acknowledged_by = actor_user_id
            else:
                row.hosted_disclosure_acknowledged_at = None
                row.hosted_disclosure_acknowledged_by = None
            changed_fields.append("hosted_disclosure_acknowledged")

        # 2. Validate & update defaults
        next_chat_prov = (
            payload.default_chat_provider.strip().lower()
            if payload.default_chat_provider
            else row.default_chat_provider
        )
        next_chat_mod = (
            payload.default_chat_model.strip()
            if payload.default_chat_model
            else row.default_chat_model
        )
        if payload.default_chat_provider is not None or payload.default_chat_model is not None:
            p, m = validate_model_for_capability(
                provider_id=next_chat_prov, model_id=next_chat_mod, capability="answer_synthesis"
            )
            if p in HOSTED_PROVIDER_IDS and not (next_hosted_enabled and next_disclosure):
                raise MissingCredentials(
                    f"Cannot set hosted provider '{p}' as default before enabling hosted opt-in and disclosure.",
                    provider_id=p,
                    model_id=m,
                )
            row.default_chat_provider, row.default_chat_model = p, m
            changed_fields.extend(["default_chat_provider", "default_chat_model"])

        next_emb_prov = (
            payload.default_embedding_provider.strip().lower()
            if payload.default_embedding_provider
            else row.default_embedding_provider
        )
        next_emb_mod = (
            payload.default_embedding_model.strip()
            if payload.default_embedding_model
            else row.default_embedding_model
        )
        if payload.default_embedding_provider is not None or payload.default_embedding_model is not None:
            p, m = validate_model_for_capability(
                provider_id=next_emb_prov, model_id=next_emb_mod, capability="embeddings"
            )
            if p in HOSTED_PROVIDER_IDS and not (next_hosted_enabled and next_disclosure):
                raise MissingCredentials(
                    f"Cannot set hosted provider '{p}' for embeddings before enabling hosted opt-in.",
                    provider_id=p,
                    model_id=m,
                )
            row.default_embedding_provider, row.default_embedding_model = p, m
            changed_fields.extend(["default_embedding_provider", "default_embedding_model"])

        # 3. Validate & update per-capability configs
        if payload.capability_configs is not None:
            merged_caps = dict(row.capability_configs or {})
            for cap_name, sel in payload.capability_configs.items():
                p, m = validate_model_for_capability(
                    provider_id=sel.provider_id, model_id=sel.model_id, capability=cap_name
                )
                if p in HOSTED_PROVIDER_IDS and not (next_hosted_enabled and next_disclosure):
                    raise MissingCredentials(
                        f"Cannot assign hosted provider '{p}' to '{cap_name}' without Admin hosted opt-in.",
                        provider_id=p,
                        model_id=m,
                    )
                merged_caps[cap_name] = {"provider_id": p, "model_id": m}
            row.capability_configs = merged_caps
            changed_fields.append("capability_configs")

        # 4. Ollama base URL
        if payload.ollama_base_url is not None:
            cleaned_url = payload.ollama_base_url.strip().rstrip("/")
            if not cleaned_url.startswith(("http://", "https://")):
                raise UnsupportedModel("ollama_base_url must start with http:// or https://", provider_id="ollama")
            row.ollama_base_url = cleaned_url
            changed_fields.append("ollama_base_url")

        # 5. Employee selection policy + allow-list
        if payload.employee_selection_enabled is not None:
            row.employee_selection_enabled = payload.employee_selection_enabled
            changed_fields.append("employee_selection_enabled")
        if payload.employee_allow_list is not None:
            clean_allow: list[dict[str, str]] = []
            seen_pairs: set[tuple[str, str]] = set()
            for entry in payload.employee_allow_list:
                p, m = validate_model_for_capability(
                    provider_id=entry.provider_id,
                    model_id=entry.model_id,
                    capability="answer_synthesis",
                )
                if (p, m) not in seen_pairs:
                    seen_pairs.add((p, m))
                    clean_allow.append({"provider_id": p, "model_id": m})
            row.employee_allow_list = clean_allow
            changed_fields.append("employee_allow_list")

        # 6. Encrypted provider secrets (never logged or returned)
        secrets_updated: list[str] = []
        if payload.clear_api_keys:
            for raw_pid in payload.clear_api_keys:
                pid = raw_pid.strip().lower()
                existing_sec = db.scalar(
                    select(WorkspaceAISecret).where(
                        WorkspaceAISecret.workspace_id == workspace_id,
                        WorkspaceAISecret.provider_id == pid,
                    )
                )
                if existing_sec is not None:
                    db.delete(existing_sec)
                    secrets_updated.append(f"cleared:{pid}")

        if payload.api_keys:
            for raw_pid, raw_key in payload.api_keys.items():
                pid = raw_pid.strip().lower()
                if pid not in HOSTED_PROVIDER_IDS:
                    raise UnsupportedModel(
                        f"Provider '{pid}' does not use an API key secret.", provider_id=pid
                    )
                secret_val = (raw_key or "").strip()
                if not secret_val:
                    continue
                encrypted = encrypt_secret(secret_val)
                hint = _key_hint(secret_val)
                existing_sec = db.scalar(
                    select(WorkspaceAISecret).where(
                        WorkspaceAISecret.workspace_id == workspace_id,
                        WorkspaceAISecret.provider_id == pid,
                    )
                )
                if existing_sec is None:
                    db.add(
                        WorkspaceAISecret(
                            workspace_id=workspace_id,
                            provider_id=pid,
                            encrypted_api_key=encrypted,
                            key_hint=hint,
                            updated_by=actor_user_id,
                        )
                    )
                else:
                    existing_sec.encrypted_api_key = encrypted
                    existing_sec.key_hint = hint
                    existing_sec.updated_by = actor_user_id
                secrets_updated.append(f"set:{pid}")

        row.updated_by = actor_user_id
        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action="ai.settings_updated",
                resource_type="ai_settings",
                resource_id=row.id,
                details={
                    "changed_fields": sorted(set(changed_fields)),
                    "secrets_updated": secrets_updated,
                    "hosted_providers_enabled": row.hosted_providers_enabled,
                },
                ip_address=ip_address,
            )
        )
        db.commit()
        db.refresh(row)
        logger.info(
            "ai_settings_updated",
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            changed_fields=sorted(set(changed_fields)),
            secrets_updated=secrets_updated,
        )
        return cls.get_settings_response(db, workspace_id=workspace_id)

    @classmethod
    def test_connection(
        cls,
        db: Session,
        *,
        workspace_id: str,
        actor_user_id: str,
        provider_id: str,
        model_id: str | None = None,
        capability: CapabilityName | None = None,
        ollama_base_url: str | None = None,
    ) -> ProviderTestResponse:
        ok, latency_ms, tested_model, tested_cap, msg = test_provider_connection(
            db,
            workspace_id=workspace_id,
            provider_id=provider_id,
            model_id=model_id,
            capability=capability,
            ollama_base_url_override=ollama_base_url,
        )
        logger.info(
            "ai_provider_tested",
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            provider_id=provider_id,
            tested_model=tested_model,
            latency_ms=latency_ms,
            ok=ok,
        )
        return ProviderTestResponse(
            provider_id=provider_id.strip().lower(),
            ok=ok,
            latency_ms=latency_ms,
            tested_model=tested_model,
            capability=tested_cap,
            message=msg,
        )

    @classmethod
    def get_user_preferences(
        cls,
        db: Session,
        *,
        workspace_id: str,
        user_id: str,
    ) -> UserAIPreferenceResponse:
        row = cls.get_or_initialize_settings(db, workspace_id=workspace_id)
        pref = db.scalar(
            select(UserAIPreference).where(
                UserAIPreference.workspace_id == workspace_id,
                UserAIPreference.user_id == user_id,
            )
        )
        effective: dict[str, dict[str, Any]] = {}
        for cap in ALL_CAPABILITIES:
            prov, mod = resolve_capability_selection(
                db, workspace_id=workspace_id, capability=cap, user_id=user_id
            )
            effective[cap] = {
                "provider_id": prov,
                "model_id": mod,
                "is_billable": prov in HOSTED_PROVIDER_IDS,
            }
        allow_list = [
            CapabilityModelSelection(
                provider_id=str(e.get("provider_id") or "").strip().lower(),
                model_id=str(e.get("model_id") or "").strip(),
            )
            for e in (row.employee_allow_list or [])
            if isinstance(e, dict) and e.get("provider_id") and e.get("model_id")
        ]
        return UserAIPreferenceResponse(
            workspace_id=workspace_id,
            employee_selection_enabled=row.employee_selection_enabled,
            employee_allow_list=allow_list if row.employee_selection_enabled else [],
            preferred_chat_provider=pref.preferred_chat_provider if pref else None,
            preferred_chat_model=pref.preferred_chat_model if pref else None,
            effective_models=effective,
        )

    @classmethod
    def update_user_preferences(
        cls,
        db: Session,
        *,
        workspace_id: str,
        user_id: str,
        preferred_chat_provider: str | None,
        preferred_chat_model: str | None,
    ) -> UserAIPreferenceResponse:
        ws_ai = cls.get_or_initialize_settings(db, workspace_id=workspace_id)
        pref = db.scalar(
            select(UserAIPreference).where(
                UserAIPreference.workspace_id == workspace_id,
                UserAIPreference.user_id == user_id,
            )
        )
        if not preferred_chat_provider and not preferred_chat_model:
            if pref is not None:
                pref.preferred_chat_provider = None
                pref.preferred_chat_model = None
                db.commit()
            return cls.get_user_preferences(db, workspace_id=workspace_id, user_id=user_id)

        if not ws_ai.employee_selection_enabled:
            raise UnsupportedModel(
                "Employee model selection is currently disabled by your organization Admin."
            )
        req_prov = (preferred_chat_provider or ws_ai.default_chat_provider).strip().lower()
        req_mod = (preferred_chat_model or "").strip()
        validate_model_for_capability(
            provider_id=req_prov, model_id=req_mod, capability="answer_synthesis"
        )
        allowed = {
            (
                str(e.get("provider_id") or "").strip().lower(),
                str(e.get("model_id") or "").strip(),
            )
            for e in (ws_ai.employee_allow_list or [])
            if isinstance(e, dict)
        }
        if (req_prov, req_mod) not in allowed:
            raise UnsupportedModel(
                f"Model '{req_prov}:{req_mod}' is not included in the Admin-approved employee allow-list.",
                provider_id=req_prov,
                model_id=req_mod,
            )

        if pref is None:
            db.add(
                UserAIPreference(
                    workspace_id=workspace_id,
                    user_id=user_id,
                    preferred_chat_provider=req_prov,
                    preferred_chat_model=req_mod,
                )
            )
        else:
            pref.preferred_chat_provider = req_prov
            pref.preferred_chat_model = req_mod
        db.commit()
        return cls.get_user_preferences(db, workspace_id=workspace_id, user_id=user_id)

    @staticmethod
    def get_usage_summary(db: Session, *, workspace_id: str) -> AIUsageSummaryResponse:
        rows = list(
            db.scalars(select(AIUsageLog).where(AIUsageLog.workspace_id == workspace_id)).all()
        )
        grouped: dict[tuple[str, str, str], list[AIUsageLog]] = defaultdict(list)
        for r in rows:
            grouped[(r.provider_id, r.model_id, r.capability)].append(r)

        breakdown: list[AIUsageBreakdownItem] = []
        total_errors = 0
        for (prov, mod, cap), items in sorted(grouped.items()):
            latencies = sorted(int(x.latency_ms or 0) for x in items)
            err_cnt = sum(1 for x in items if x.status != "success")
            suc_cnt = len(items) - err_cnt
            total_errors += err_cnt
            avg_lat = round(sum(latencies) / len(latencies), 2)
            p95_idx = min(len(latencies) - 1, max(0, math.ceil(0.95 * len(latencies)) - 1))
            p95_lat = float(latencies[p95_idx])
            known_costs = [x.estimated_cost_usd for x in items if x.estimated_cost_usd is not None]
            cost_total = round(sum(known_costs), 6) if known_costs else None
            breakdown.append(
                AIUsageBreakdownItem(
                    provider_id=prov,
                    model_id=mod,
                    capability=cap,
                    total_calls=len(items),
                    success_count=suc_cnt,
                    error_count=err_cnt,
                    avg_latency_ms=avg_lat,
                    p95_latency_ms=p95_lat,
                    estimated_cost_usd=cost_total,
                )
            )
        return AIUsageSummaryResponse(
            workspace_id=workspace_id,
            total_calls=len(rows),
            total_errors=total_errors,
            breakdown=breakdown,
        )
