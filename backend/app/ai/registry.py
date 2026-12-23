"""Central AI provider & model registry, capability enforcement, and factory helpers (spec §18)."""

from __future__ import annotations

import time

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.adapters import (
    AnthropicChatAdapter,
    GeminiChatAdapter,
    GeminiEmbeddingAdapter,
    OllamaChatAdapter,
    OllamaEmbeddingAdapter,
    OpenAIChatAdapter,
    OpenAIEmbeddingAdapter,
    probe_ollama_models,
)
from app.ai.errors import AIProviderError, MissingCredentials, UnsupportedModel
from app.ai.interfaces import (
    CHAT_CAPABILITIES,
    AvailabilityStatus,
    CapabilityName,
    ChatProvider,
    EmbeddingProvider,
    ProviderCapabilityFlags,
    ProviderMetadata,
    ProviderModelSpec,
)
from app.core.config import Settings, get_settings
from app.core.security import decrypt_secret
from app.models.ai import AIUsageLog, UserAIPreference, WorkspaceAISecret, WorkspaceAISettings

logger = structlog.get_logger(__name__)

HOSTED_PROVIDER_IDS: frozenset[str] = frozenset({"anthropic", "openai", "gemini"})
ALL_PROVIDER_IDS: tuple[str, ...] = ("ollama", "anthropic", "openai", "gemini")

_STATIC_CHAT_MODELS: dict[str, list[tuple[str, str]]] = {
    "ollama": [
        ("qwen2.5:1.5b", "Qwen 2.5 1.5B (Local Default)"),
    ],
    "anthropic": [
        ("claude-sonnet-4-20250514", "Claude Sonnet 4"),
        ("claude-3-5-haiku-20241022", "Claude 3.5 Haiku"),
    ],
    "openai": [
        ("gpt-4o-mini", "GPT-4o mini"),
        ("gpt-4o", "GPT-4o"),
    ],
    "gemini": [
        ("gemini-2.5-flash", "Gemini 2.5 Flash"),
        ("gemini-2.5-pro", "Gemini 2.5 Pro"),
    ],
}

_STATIC_EMBEDDING_MODELS: dict[str, list[tuple[str, str, int]]] = {
    "ollama": [
        ("nomic-embed-text:latest", "Nomic Embed Text (768d Local Default)", 768),
        ("mxbai-embed-large:latest", "MxBai Embed Large (1024d)", 1024),
    ],
    "openai": [
        ("text-embedding-3-small", "OpenAI text-embedding-3-small (1536d)", 1536),
        ("text-embedding-3-large", "OpenAI text-embedding-3-large (3072d)", 3072),
    ],
    "gemini": [
        ("text-embedding-004", "Gemini text-embedding-004 (768d)", 768),
        ("gemini-embedding-001", "Gemini embedding-001 (768d)", 768),
    ],
}


def is_embedding_model_name(model_id: str) -> bool:
    lowered = (model_id or "").strip().lower()
    return any(
        token in lowered
        for token in (
            "embed",
            "nomic-embed",
            "mxbai-embed",
            "bge-",
            "minilm",
            "voyage",
        )
    )


def infer_embedding_dimensions(provider_id: str, model_id: str, settings: Settings | None = None) -> int:
    cfg = settings or get_settings()
    prov = provider_id.strip().lower()
    mod = model_id.strip()
    for candidate_id, _, dims in _STATIC_EMBEDDING_MODELS.get(prov, []):
        if candidate_id == mod or candidate_id.split(":")[0] == mod.split(":")[0]:
            return dims
    if prov == "ollama":
        return cfg.ollama_embedding_dimensions
    if prov == "openai":
        return 3072 if "large" in mod.lower() else 1536
    if prov == "gemini":
        return 768
    return cfg.embedding_dimensions


def _secret_from_env(provider_id: str, settings: Settings) -> str:
    if provider_id == "anthropic":
        return settings.anthropic_api_key.strip()
    if provider_id == "openai":
        return settings.openai_api_key.strip()
    if provider_id == "gemini":
        return settings.gemini_api_key.strip()
    return ""


def load_workspace_ai_settings(db: Session | None, workspace_id: str | None) -> WorkspaceAISettings | None:
    if db is None or not workspace_id:
        return None
    return db.scalar(
        select(WorkspaceAISettings).where(WorkspaceAISettings.workspace_id == workspace_id)
    )


def load_workspace_secrets_map(db: Session | None, workspace_id: str | None) -> dict[str, WorkspaceAISecret]:
    if db is None or not workspace_id:
        return {}
    rows = list(
        db.scalars(
            select(WorkspaceAISecret).where(WorkspaceAISecret.workspace_id == workspace_id)
        ).all()
    )
    return {row.provider_id.strip().lower(): row for row in rows}


def _resolve_provider_secret(
    *,
    provider_id: str,
    settings: Settings,
    secrets_map: dict[str, WorkspaceAISecret],
) -> tuple[str, bool]:
    row = secrets_map.get(provider_id)
    if row is not None and row.encrypted_api_key:
        try:
            decrypted = decrypt_secret(row.encrypted_api_key).strip()
            if decrypted:
                return decrypted, True
        except Exception as exc:
            logger.warning("ai_secret_decrypt_failed", provider_id=provider_id, error=str(exc))
    env_key = _secret_from_env(provider_id, settings)
    return env_key, bool(env_key)


def validate_model_for_capability(
    *,
    provider_id: str,
    model_id: str,
    capability: CapabilityName,
) -> tuple[str, str]:
    prov = (provider_id or "").strip().lower()
    mod = (model_id or "").strip()
    if prov not in ALL_PROVIDER_IDS:
        raise UnsupportedModel(
            f"Unsupported AI provider '{provider_id}'. Supported providers: {', '.join(ALL_PROVIDER_IDS)}.",
            provider_id=prov or None,
            model_id=mod or None,
        )
    if not mod:
        raise UnsupportedModel(
            f"Model ID cannot be blank for provider '{prov}' and capability '{capability}'.",
            provider_id=prov,
        )

    if capability == "embeddings":
        if prov == "anthropic":
            raise UnsupportedModel(
                "Anthropic does not provide an embeddings adapter; select Ollama, OpenAI, or Gemini.",
                provider_id=prov,
                model_id=mod,
            )
        if mod.startswith(("claude-", "gpt-4", "gpt-3.5", "gemini-2.", "gemini-1.", "qwen")):
            raise UnsupportedModel(
                f"Chat/reasoning model '{mod}' cannot be used for embeddings. "
                "Configure a dedicated embedding model (e.g. 'nomic-embed-text:latest').",
                provider_id=prov,
                model_id=mod,
            )
        known_emb = {m[0] for m in _STATIC_EMBEDDING_MODELS.get(prov, [])}
        if known_emb and mod not in known_emb and prov != "ollama":
            raise UnsupportedModel(
                f"Unsupported embedding model '{mod}' for provider '{prov}'. "
                f"Supported: {', '.join(sorted(known_emb))}.",
                provider_id=prov,
                model_id=mod,
            )
        if prov == "ollama" and mod not in known_emb and not is_embedding_model_name(mod):
            raise UnsupportedModel(
                f"Model '{mod}' is a chat model, not an embedding model. Use 'nomic-embed-text:latest' or another embedding model.",
                provider_id=prov,
                model_id=mod,
            )
    else:
        if is_embedding_model_name(mod):
            raise UnsupportedModel(
                f"Embedding model '{mod}' cannot be used for chat capability '{capability}'.",
                provider_id=prov,
                model_id=mod,
            )
        known_chat = {m[0] for m in _STATIC_CHAT_MODELS.get(prov, [])}
        if known_chat and mod not in known_chat and prov != "ollama":
            raise UnsupportedModel(
                f"Unsupported chat model '{mod}' for provider '{prov}'. "
                f"Supported: {', '.join(sorted(known_chat))}.",
                provider_id=prov,
                model_id=mod,
            )

    return prov, mod


def list_providers_metadata(
    db: Session | None = None,
    *,
    workspace_id: str | None = None,
    probe_ollama: bool = True,
    settings: Settings | None = None,
) -> list[ProviderMetadata]:
    cfg = settings or get_settings()
    ws_ai = load_workspace_ai_settings(db, workspace_id)
    secrets_map = load_workspace_secrets_map(db, workspace_id)

    ollama_url = (ws_ai.ollama_base_url if ws_ai and ws_ai.ollama_base_url else cfg.ollama_base_url).strip()
    ollama_ok = False
    ollama_tags: list[str] = []
    ollama_detail: str | None = None
    if probe_ollama:
        ollama_ok, ollama_tags, ollama_detail = probe_ollama_models(base_url=ollama_url)
    elif ollama_url:
        ollama_ok = True
        ollama_tags = [cfg.ollama_model, cfg.ollama_embedding_model]

    hosted_opted_in = (
        bool(ws_ai.hosted_providers_enabled and ws_ai.hosted_disclosure_acknowledged)
        if ws_ai is not None
        else True
    )

    ollama_models: list[ProviderModelSpec] = []
    seen_ollama: set[str] = set()
    tag_set = set(ollama_tags)

    def _add_ollama_model(mid: str, label: str, kind: str, dims: int | None, is_avail: bool) -> None:
        if mid in seen_ollama:
            return
        seen_ollama.add(mid)
        ollama_models.append(
            ProviderModelSpec(
                provider_id="ollama",
                model_id=mid,
                display_name=label,
                capability_kind="embeddings" if kind == "embeddings" else "chat",
                capabilities=["embeddings"] if kind == "embeddings" else ["chat", "structured_json", "streaming"],
                dimensions=dims,
                is_billable=False,
                available=is_avail,
            )
        )

    for mid, label in _STATIC_CHAT_MODELS["ollama"]:
        is_avail = (mid in tag_set or any(t.startswith(mid.split(":")[0]) for t in tag_set)) if ollama_ok else False
        _add_ollama_model(mid, label, "chat", None, is_avail if probe_ollama else True)
    for mid, label, dims in _STATIC_EMBEDDING_MODELS["ollama"]:
        is_avail = (mid in tag_set or any(t.startswith(mid.split(":")[0]) for t in tag_set)) if ollama_ok else False
        _add_ollama_model(mid, label, "embeddings", dims, is_avail if probe_ollama else True)
    for tag in ollama_tags:
        if is_embedding_model_name(tag):
            _add_ollama_model(tag, tag, "embeddings", infer_embedding_dimensions("ollama", tag, cfg), True)
        else:
            _add_ollama_model(tag, tag, "chat", None, True)

    results: list[ProviderMetadata] = [
        ProviderMetadata(
            provider_id="ollama",
            display_name="Ollama (Local / On-Premises)",
            capabilities=ProviderCapabilityFlags(
                chat=True, structured_json=True, streaming=True, embeddings=True
            ),
            supported_models=ollama_models,
            supports_json=True,
            supports_streaming=True,
            requires_secret=False,
            is_billable=False,
            availability_status="available" if ollama_ok else "unavailable",
            has_secret=False,
            detail=ollama_detail,
        )
    ]

    display_names = {
        "anthropic": "Anthropic Claude (Hosted · Billable)",
        "openai": "OpenAI GPT (Hosted · Billable)",
        "gemini": "Google Gemini (Hosted · Billable)",
    }
    for pid in ("anthropic", "openai", "gemini"):
        _, has_key = _resolve_provider_secret(provider_id=pid, settings=cfg, secrets_map=secrets_map)
        supports_emb = pid != "anthropic"
        models: list[ProviderModelSpec] = []
        for mid, label in _STATIC_CHAT_MODELS[pid]:
            models.append(
                ProviderModelSpec(
                    provider_id=pid,
                    model_id=mid,
                    display_name=label,
                    capability_kind="chat",
                    capabilities=["chat", "structured_json", "streaming"],
                    dimensions=None,
                    is_billable=True,
                    available=has_key and hosted_opted_in,
                )
            )
        for mid, label, dims in _STATIC_EMBEDDING_MODELS.get(pid, []):
            models.append(
                ProviderModelSpec(
                    provider_id=pid,
                    model_id=mid,
                    display_name=label,
                    capability_kind="embeddings",
                    capabilities=["embeddings"],
                    dimensions=dims,
                    is_billable=True,
                    available=has_key and hosted_opted_in,
                )
            )

        status: AvailabilityStatus
        detail: str | None = None
        if not has_key:
            status = "not_configured"
            detail = f"API key not configured for {pid}."
        elif not hosted_opted_in:
            status = "disabled"
            detail = "Hosted provider disabled until Admin enables hosted opt-in and disclosure."
        else:
            status = "available"

        results.append(
            ProviderMetadata(
                provider_id=pid,
                display_name=display_names[pid],
                capabilities=ProviderCapabilityFlags(
                    chat=True,
                    structured_json=True,
                    streaming=True,
                    embeddings=supports_emb,
                ),
                supported_models=models,
                supports_json=True,
                supports_streaming=True,
                requires_secret=True,
                is_billable=True,
                availability_status=status,
                has_secret=has_key,
                detail=detail,
            )
        )
    return results


def list_models_catalog(
    db: Session | None = None,
    *,
    workspace_id: str | None = None,
    capability: str | None = None,
    available_only: bool = False,
    probe_ollama: bool = True,
    settings: Settings | None = None,
) -> list[ProviderModelSpec]:
    providers = list_providers_metadata(
        db,
        workspace_id=workspace_id,
        probe_ollama=probe_ollama,
        settings=settings,
    )
    cap = (capability or "").strip().lower()
    items: list[ProviderModelSpec] = []
    for p in providers:
        for m in p.supported_models:
            if cap == "embeddings" and m.capability_kind != "embeddings":
                continue
            if cap in set(CHAT_CAPABILITIES) | {"chat", "structured_json", "streaming"} and m.capability_kind != "chat":
                continue
            if available_only and not m.available:
                continue
            items.append(m)
    return items


_ENV_KEY_NAMES: dict[str, str] = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
}


def _normalize_env_pair(
    prov: str,
    raw_mod: str,
    *,
    capability: CapabilityName,
    cfg: Settings,
) -> tuple[str, str]:
    p = (prov or "ollama").strip().lower() or "ollama"
    m = (raw_mod or "").strip()
    if capability == "embeddings":
        if p == "ollama":
            if not m or m.startswith(("text-embedding-", "voyage-", "claude-", "qwen")):
                return p, cfg.ollama_embedding_model
            return p, m
        if p in _STATIC_EMBEDDING_MODELS and (
            not m or m == cfg.ollama_embedding_model or m.startswith(("nomic-", "mxbai-"))
        ):
            return p, _STATIC_EMBEDDING_MODELS[p][0][0]
        return p, m or cfg.ollama_embedding_model

    if p == "ollama":
        if not m or m.startswith(("claude-", "gpt-", "gemini-")) or is_embedding_model_name(m):
            return p, cfg.ollama_model
        return p, m
    if p in _STATIC_CHAT_MODELS and (
        not m or m == cfg.ollama_model or m.startswith("qwen") or is_embedding_model_name(m)
    ):
        return p, _STATIC_CHAT_MODELS[p][0][0]
    return p, m or cfg.ollama_model


def _fallback_env_pair(capability: CapabilityName, cfg: Settings) -> tuple[str, str]:
    if capability == "extraction":
        return _normalize_env_pair(
            cfg.extractor_provider, cfg.extractor_model, capability=capability, cfg=cfg
        )
    if capability == "query_routing":
        return _normalize_env_pair(
            cfg.query_router_provider, cfg.query_router_model, capability=capability, cfg=cfg
        )
    if capability == "answer_synthesis":
        return _normalize_env_pair(
            cfg.answer_provider, cfg.answer_model, capability=capability, cfg=cfg
        )
    if capability == "citation_verification":
        return _normalize_env_pair(
            cfg.citation_verifier_provider,
            cfg.citation_verifier_model,
            capability=capability,
            cfg=cfg,
        )
    return _normalize_env_pair(
        cfg.embedding_provider, cfg.embedding_model, capability=capability, cfg=cfg
    )


def resolve_capability_selection(
    db: Session | None,
    *,
    workspace_id: str | None,
    capability: CapabilityName,
    user_id: str | None = None,
    requested_provider: str | None = None,
    requested_model: str | None = None,
    settings: Settings | None = None,
) -> tuple[str, str]:
    """Resolve effective `(provider_id, model_id)` honoring workspace defaults & employee allow-list."""
    cfg = settings or get_settings()
    ws_ai = load_workspace_ai_settings(db, workspace_id)

    if requested_provider or requested_model:
        if capability == "embeddings":
            raise UnsupportedModel(
                "Per-request user override is not allowed for embeddings capability.",
                provider_id=requested_provider,
                model_id=requested_model,
            )
        if ws_ai is None or not ws_ai.employee_selection_enabled:
            raise UnsupportedModel(
                "Model selection override is disabled by workspace Admin.",
                provider_id=requested_provider,
                model_id=requested_model,
            )
        req_prov = (requested_provider or ws_ai.default_chat_provider).strip().lower()
        req_mod = (requested_model or "").strip()
        allowed = [
            (
                str(entry.get("provider_id") or entry.get("provider") or "").strip().lower(),
                str(entry.get("model_id") or entry.get("model") or "").strip(),
            )
            for entry in (ws_ai.employee_allow_list or [])
            if isinstance(entry, dict)
        ]
        if (req_prov, req_mod) not in allowed:
            raise UnsupportedModel(
                f"Model '{req_prov}:{req_mod}' is not in the Admin-approved employee allow-list.",
                provider_id=req_prov,
                model_id=req_mod,
            )
        return validate_model_for_capability(
            provider_id=req_prov, model_id=req_mod, capability=capability
        )

    if capability in CHAT_CAPABILITIES and db is not None and workspace_id and user_id and ws_ai is not None:
        if ws_ai.employee_selection_enabled:
            pref = db.scalar(
                select(UserAIPreference).where(
                    UserAIPreference.workspace_id == workspace_id,
                    UserAIPreference.user_id == user_id,
                )
            )
            if pref is not None and pref.preferred_chat_provider and pref.preferred_chat_model:
                pair = (
                    pref.preferred_chat_provider.strip().lower(),
                    pref.preferred_chat_model.strip(),
                )
                allowed = {
                    (
                        str(entry.get("provider_id") or entry.get("provider") or "").strip().lower(),
                        str(entry.get("model_id") or entry.get("model") or "").strip(),
                    )
                    for entry in (ws_ai.employee_allow_list or [])
                    if isinstance(entry, dict)
                }
                if pair in allowed:
                    return validate_model_for_capability(
                        provider_id=pair[0], model_id=pair[1], capability=capability
                    )

    if ws_ai is not None:
        cap_entry = (ws_ai.capability_configs or {}).get(capability)
        if isinstance(cap_entry, dict):
            prov = str(cap_entry.get("provider_id") or cap_entry.get("provider") or "").strip().lower()
            mod = str(cap_entry.get("model_id") or cap_entry.get("model") or "").strip()
            if prov and mod:
                return validate_model_for_capability(
                    provider_id=prov, model_id=mod, capability=capability
                )
        if capability == "embeddings":
            return validate_model_for_capability(
                provider_id=ws_ai.default_embedding_provider,
                model_id=ws_ai.default_embedding_model,
                capability=capability,
            )
        return validate_model_for_capability(
            provider_id=ws_ai.default_chat_provider,
            model_id=ws_ai.default_chat_model,
            capability=capability,
        )

    prov, mod = _fallback_env_pair(capability, cfg)
    return validate_model_for_capability(provider_id=prov, model_id=mod, capability=capability)


def _assert_hosted_allowed_and_key(
    *,
    provider_id: str,
    model_id: str,
    ws_ai: WorkspaceAISettings | None,
    secrets_map: dict[str, WorkspaceAISecret],
    settings: Settings,
) -> str:
    if provider_id not in HOSTED_PROVIDER_IDS:
        return ""
    if ws_ai is not None:
        if not ws_ai.hosted_providers_enabled or not ws_ai.hosted_disclosure_acknowledged:
            raise MissingCredentials(
                f"Hosted provider '{provider_id}' requires explicit Admin opt-in and disclosure "
                "acknowledgement in Settings -> AI Models.",
                provider_id=provider_id,
                model_id=model_id,
            )
    api_key, has_key = _resolve_provider_secret(
        provider_id=provider_id, settings=settings, secrets_map=secrets_map
    )
    if not has_key:
        env_var = _ENV_KEY_NAMES.get(provider_id, "")
        env_hint = f" (or set {env_var} in .env)" if env_var else ""
        raise MissingCredentials(
            f"Missing API credentials for hosted provider '{provider_id}'{env_hint}. "
            "Configure an encrypted Admin key in Settings -> AI Models.",
            provider_id=provider_id,
            model_id=model_id,
        )
    return api_key


def build_chat_provider(
    *,
    db: Session | None = None,
    workspace_id: str | None = None,
    capability: CapabilityName,
    user_id: str | None = None,
    requested_provider: str | None = None,
    requested_model: str | None = None,
    settings: Settings | None = None,
) -> ChatProvider:
    if capability not in CHAT_CAPABILITIES:
        raise UnsupportedModel(
            f"'{capability}' is not a chat capability.",
            provider_id=requested_provider,
            model_id=requested_model,
        )
    cfg = settings or get_settings()
    ws_ai = load_workspace_ai_settings(db, workspace_id)
    secrets_map = load_workspace_secrets_map(db, workspace_id)
    prov, mod = resolve_capability_selection(
        db,
        workspace_id=workspace_id,
        capability=capability,
        user_id=user_id,
        requested_provider=requested_provider,
        requested_model=requested_model,
        settings=cfg,
    )
    if prov == "ollama":
        base_url = (ws_ai.ollama_base_url if ws_ai and ws_ai.ollama_base_url else cfg.ollama_base_url)
        return OllamaChatAdapter(
            base_url=base_url,
            model_name=mod,
            timeout_seconds=max(90.0, cfg.ollama_timeout_seconds)
            if capability in {"extraction", "answer_synthesis"}
            else cfg.ollama_timeout_seconds,
        )

    api_key = _assert_hosted_allowed_and_key(
        provider_id=prov,
        model_id=mod,
        ws_ai=ws_ai,
        secrets_map=secrets_map,
        settings=cfg,
    )
    if prov == "anthropic":
        return AnthropicChatAdapter(api_key=api_key, model_name=mod)
    if prov == "openai":
        return OpenAIChatAdapter(api_key=api_key, model_name=mod)
    if prov == "gemini":
        return GeminiChatAdapter(api_key=api_key, model_name=mod)
    raise UnsupportedModel(f"Unsupported chat provider '{prov}'.", provider_id=prov, model_id=mod)


def build_embedding_provider_from_registry(
    *,
    db: Session | None = None,
    workspace_id: str | None = None,
    provider_id: str | None = None,
    model_id: str | None = None,
    settings: Settings | None = None,
) -> EmbeddingProvider:
    cfg = settings or get_settings()
    ws_ai = load_workspace_ai_settings(db, workspace_id)
    secrets_map = load_workspace_secrets_map(db, workspace_id)
    if provider_id or model_id:
        default_p, default_m = resolve_capability_selection(
            db, workspace_id=workspace_id, capability="embeddings", settings=cfg
        )
        prov, mod = validate_model_for_capability(
            provider_id=(provider_id or default_p),
            model_id=(model_id or default_m),
            capability="embeddings",
        )
    else:
        prov, mod = resolve_capability_selection(
            db, workspace_id=workspace_id, capability="embeddings", settings=cfg
        )
    dims = infer_embedding_dimensions(prov, mod, cfg)

    if prov == "ollama":
        base_url = (ws_ai.ollama_base_url if ws_ai and ws_ai.ollama_base_url else cfg.ollama_base_url)
        return OllamaEmbeddingAdapter(
            base_url=base_url,
            model_name=mod,
            dimensions=dims,
            timeout_seconds=cfg.ollama_timeout_seconds,
        )

    api_key = _assert_hosted_allowed_and_key(
        provider_id=prov,
        model_id=mod,
        ws_ai=ws_ai,
        secrets_map=secrets_map,
        settings=cfg,
    )
    if prov == "openai":
        return OpenAIEmbeddingAdapter(api_key=api_key, model_name=mod, dimensions=dims)
    if prov == "gemini":
        return GeminiEmbeddingAdapter(api_key=api_key, model_name=mod, dimensions=dims)
    raise UnsupportedModel(
        f"Unsupported embedding provider '{prov}'.",
        provider_id=prov,
        model_id=mod,
    )


def record_ai_usage(
    db: Session | None,
    *,
    workspace_id: str | None,
    user_id: str | None,
    capability: str,
    provider_id: str,
    model_id: str,
    status: str,
    latency_ms: int,
    error_type: str | None = None,
    estimated_cost_usd: float | None = None,
) -> None:
    """Persist privacy-safe AI operational telemetry without prompts or API keys."""
    if db is None or not workspace_id:
        return
    try:
        db.add(
            AIUsageLog(
                workspace_id=workspace_id,
                user_id=user_id,
                capability=capability,
                provider_id=provider_id,
                model_id=model_id,
                status=status,
                error_type=error_type,
                latency_ms=max(0, int(latency_ms)),
                estimated_cost_usd=0.0 if provider_id == "ollama" else estimated_cost_usd,
            )
        )
        db.flush()
    except Exception as exc:
        logger.warning("ai_usage_log_skipped", error=str(exc))


def test_provider_connection(
    db: Session | None,
    *,
    workspace_id: str | None,
    provider_id: str,
    model_id: str | None = None,
    capability: CapabilityName | None = None,
    ollama_base_url_override: str | None = None,
    settings: Settings | None = None,
) -> tuple[bool, int, str, str, str]:
    """Run a lightweight non-mutating handshake against `provider_id` and measure latency."""
    cfg = settings or get_settings()
    prov = provider_id.strip().lower()
    if prov not in ALL_PROVIDER_IDS:
        raise UnsupportedModel(f"Unsupported provider '{provider_id}'.", provider_id=prov)

    ws_ai = load_workspace_ai_settings(db, workspace_id)
    secrets_map = load_workspace_secrets_map(db, workspace_id)
    t0 = time.perf_counter()

    if prov == "ollama":
        base_url = (
            ollama_base_url_override
            or (ws_ai.ollama_base_url if ws_ai and ws_ai.ollama_base_url else cfg.ollama_base_url)
        ).strip()
        ok, tags, err = probe_ollama_models(base_url=base_url, timeout_seconds=4.0)
        latency = int((time.perf_counter() - t0) * 1000)
        if not ok:
            raise AIProviderError(err or "Ollama unavailable.", provider_id="ollama", model_id=model_id)
        target_model = model_id or (
            cfg.ollama_embedding_model if capability == "embeddings" else cfg.ollama_model
        )
        if capability == "embeddings":
            emb = OllamaEmbeddingAdapter(
                base_url=base_url,
                model_name=target_model,
                dimensions=infer_embedding_dimensions("ollama", target_model, cfg),
                timeout_seconds=10.0,
            )
            vec = emb.embed_query("healthcheck")
            latency = int((time.perf_counter() - t0) * 1000)
            return True, latency, target_model, "embeddings", f"Embedded {len(vec)}d test vector via Ollama."
        return (
            True,
            latency,
            target_model,
            capability or "chat",
            f"Connected to Ollama ({len(tags)} model(s) installed).",
        )

    api_key = _assert_hosted_allowed_and_key(
        provider_id=prov,
        model_id=model_id or "",
        ws_ai=ws_ai,
        secrets_map=secrets_map,
        settings=cfg,
    )
    if capability == "embeddings":
        emb_model = model_id or _STATIC_EMBEDDING_MODELS[prov][0][0]
        validate_model_for_capability(provider_id=prov, model_id=emb_model, capability="embeddings")
        emb_adapter: EmbeddingProvider
        if prov == "openai":
            emb_adapter = OpenAIEmbeddingAdapter(
                api_key=api_key,
                model_name=emb_model,
                dimensions=infer_embedding_dimensions(prov, emb_model, cfg),
                timeout_seconds=15.0,
            )
        else:
            emb_adapter = GeminiEmbeddingAdapter(
                api_key=api_key,
                model_name=emb_model,
                dimensions=infer_embedding_dimensions(prov, emb_model, cfg),
                timeout_seconds=15.0,
            )
        vec = emb_adapter.embed_query("healthcheck")
        latency = int((time.perf_counter() - t0) * 1000)
        return True, latency, emb_model, "embeddings", f"Verified {prov} embeddings ({len(vec)}d)."

    chat_model = model_id or _STATIC_CHAT_MODELS[prov][0][0]
    validate_model_for_capability(provider_id=prov, model_id=chat_model, capability="answer_synthesis")
    chat_adapter: ChatProvider
    if prov == "anthropic":
        chat_adapter = AnthropicChatAdapter(api_key=api_key, model_name=chat_model, timeout_seconds=15.0)
    elif prov == "openai":
        chat_adapter = OpenAIChatAdapter(api_key=api_key, model_name=chat_model, timeout_seconds=15.0)
    else:
        chat_adapter = GeminiChatAdapter(api_key=api_key, model_name=chat_model, timeout_seconds=15.0)
    _ = chat_adapter.complete(
        system_prompt="Reply briefly with OK.",
        user_prompt="ping",
        max_tokens=16,
    )
    latency = int((time.perf_counter() - t0) * 1000)
    return True, latency, chat_model, capability or "chat", f"Verified {prov} chat completion."
