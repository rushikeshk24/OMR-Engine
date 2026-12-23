"""FastAPI router for spec §18 AI provider registry, settings, testing, preferences, and re-index."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.ai.errors import AIProviderError, ai_error_to_http_status
from app.ai.registry import list_models_catalog, list_providers_metadata
from app.core.config import get_settings
from app.core.rate_limit import rate_limit_dependency
from app.db.postgres import get_db
from app.models.workspace import User
from app.schemas.ai import (
    AIModelsListResponse,
    AIProvidersListResponse,
    AIReindexRequest,
    AIReindexResponse,
    AIUsageSummaryResponse,
    ProviderTestRequest,
    ProviderTestResponse,
    UserAIPreferenceResponse,
    UserAIPreferenceUpdateRequest,
    WorkspaceAISettingsResponse,
    WorkspaceAISettingsUpdateRequest,
)
from app.services.ai_service import AIService
from app.services.embedder_service import EmbedderService, EmbeddingProviderError
from app.services.rbac import get_current_user, require_admin

router = APIRouter(prefix="/ai", tags=["ai-models"])

_test_provider_rate_limit = rate_limit_dependency(
    "ai_provider_test",
    limit_selector=lambda: (
        get_settings().ai_test_rate_limit_requests,
        get_settings().ai_test_rate_limit_window_seconds,
    ),
)


@router.get("/providers", response_model=AIProvidersListResponse)
def get_ai_providers(
    probe_ollama: bool = Query(default=True),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AIProvidersListResponse:
    """List supported AI provider adapters, capabilities, models, and connection status."""
    providers = list_providers_metadata(
        db,
        workspace_id=current_user.workspace_id,
        probe_ollama=probe_ollama,
    )
    return AIProvidersListResponse(providers=providers)


@router.get("/models", response_model=AIModelsListResponse)
def get_ai_models(
    capability: str | None = Query(default=None),
    available_only: bool = Query(default=False),
    probe_ollama: bool = Query(default=True),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AIModelsListResponse:
    """List supported models filtered by capability and runtime availability."""
    models = list_models_catalog(
        db,
        workspace_id=current_user.workspace_id,
        capability=capability,
        available_only=available_only,
        probe_ollama=probe_ollama,
    )
    return AIModelsListResponse(models=models)


@router.get("/settings", response_model=WorkspaceAISettingsResponse)
def get_ai_settings(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> WorkspaceAISettingsResponse:
    """Read workspace AI settings and masked credential status (ADMIN only, never returns keys)."""
    return AIService.get_settings_response(db, workspace_id=current_user.workspace_id)


@router.put("/settings", response_model=WorkspaceAISettingsResponse)
def update_ai_settings(
    payload: WorkspaceAISettingsUpdateRequest,
    request: Request,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> WorkspaceAISettingsResponse:
    """Update workspace AI defaults, per-capability selections, allow-list, and encrypted keys (ADMIN)."""
    ip_address = request.client.host if request.client else None
    try:
        return AIService.update_settings(
            db,
            workspace_id=current_user.workspace_id,
            actor_user_id=current_user.id,
            payload=payload,
            ip_address=ip_address,
        )
    except AIProviderError as exc:
        raise HTTPException(status_code=ai_error_to_http_status(exc), detail=str(exc)) from exc


@router.post(
    "/providers/{provider}/test",
    response_model=ProviderTestResponse,
)
def test_ai_provider(
    provider: str,
    payload: ProviderTestRequest | None = None,
    current_user: User = Depends(require_admin),
    _: None = Depends(_test_provider_rate_limit),
    db: Session = Depends(get_db),
) -> ProviderTestResponse:
    """Verify configured provider connectivity & latency (ADMIN only, rate-limited)."""
    req = payload or ProviderTestRequest()
    try:
        return AIService.test_connection(
            db,
            workspace_id=current_user.workspace_id,
            actor_user_id=current_user.id,
            provider_id=provider,
            model_id=req.model_id,
            capability=req.capability,
            ollama_base_url=req.ollama_base_url,
        )
    except AIProviderError as exc:
        raise HTTPException(status_code=ai_error_to_http_status(exc), detail=str(exc)) from exc


@router.post("/embeddings/reindex", response_model=AIReindexResponse)
def reindex_workspace_embeddings(
    payload: AIReindexRequest | None = None,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AIReindexResponse:
    """Re-index PostgreSQL clean_items into a new versioned Chroma collection & switch atomically."""
    req = payload or AIReindexRequest()
    try:
        return EmbedderService.migrate_and_reindex_workspace(
            db,
            workspace_id=current_user.workspace_id,
            provider_id=req.provider_id,
            model_id=req.model_id,
            batch_size=req.batch_size,
            actor_user_id=current_user.id,
        )
    except AIProviderError as exc:
        raise HTTPException(status_code=ai_error_to_http_status(exc), detail=str(exc)) from exc
    except EmbeddingProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.get("/usage", response_model=AIUsageSummaryResponse)
def get_ai_usage(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AIUsageSummaryResponse:
    """Report per-provider/model/capability request counts, latency, and error telemetry (ADMIN)."""
    return AIService.get_usage_summary(db, workspace_id=current_user.workspace_id)


@router.get("/preferences", response_model=UserAIPreferenceResponse)
def get_my_ai_preferences(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserAIPreferenceResponse:
    """Return effective models and allow-list constraints for the authenticated caller."""
    return AIService.get_user_preferences(
        db, workspace_id=current_user.workspace_id, user_id=current_user.id
    )


@router.put("/preferences", response_model=UserAIPreferenceResponse)
def update_my_ai_preferences(
    payload: UserAIPreferenceUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserAIPreferenceResponse:
    """Set caller's preferred chat model strictly within Admin-approved employee allow-list."""
    try:
        return AIService.update_user_preferences(
            db,
            workspace_id=current_user.workspace_id,
            user_id=current_user.id,
            preferred_chat_provider=payload.preferred_chat_provider,
            preferred_chat_model=payload.preferred_chat_model,
        )
    except AIProviderError as exc:
        raise HTTPException(status_code=ai_error_to_http_status(exc), detail=str(exc)) from exc
