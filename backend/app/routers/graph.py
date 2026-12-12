from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.models.workspace import User
from app.schemas.graph import (
    AsyncGraphBuildResponse,
    DecisionSubgraphResponse,
    GraphBuildRequest,
    GraphBuildSummaryResponse,
    GraphNodeResponse,
    GraphRelationshipResponse,
    GraphStatsResponse,
)
from app.security.acl import resolve_user_acl
from app.services.graph_builder_service import (
    GraphBuilderPersistenceError,
    GraphBuilderService,
    GraphNotFoundError,
)
from app.services.rbac import get_current_user, require_admin
from app.tasks.graph import build_workspace_graph_task

router = APIRouter(prefix="/graph", tags=["graph"])


@router.post("/build", response_model=GraphBuildSummaryResponse)
def build_graph(
    payload: GraphBuildRequest | None = None,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> GraphBuildSummaryResponse:
    """Build or refresh the Neo4j knowledge graph synchronously for the workspace."""
    req = payload or GraphBuildRequest()
    try:
        return GraphBuilderService.build_workspace_graph(
            db,
            workspace_id=current_user.workspace_id,
            decision_ids=req.decision_ids,
            ensure_constraints=req.ensure_constraints,
            actor_user_id=current_user.id,
        )
    except GraphNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except GraphBuilderPersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.post(
    "/build/async",
    response_model=AsyncGraphBuildResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def build_graph_async(
    payload: GraphBuildRequest | None = None,
    current_user: User = Depends(require_admin),
) -> AsyncGraphBuildResponse:
    """Enqueue Neo4j graph-building task onto Celery/Redis."""
    req = payload or GraphBuildRequest()
    task = build_workspace_graph_task.delay(
        workspace_id=current_user.workspace_id,
        decision_ids=req.decision_ids,
        ensure_constraints=req.ensure_constraints,
        actor_user_id=current_user.id,
    )
    return AsyncGraphBuildResponse(
        status="queued",
        task_id=str(task.id),
        workspace_id=current_user.workspace_id,
    )


@router.get("/nodes", response_model=list[GraphNodeResponse])
def list_graph_nodes(
    label: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[GraphNodeResponse]:
    """List workspace-isolated Neo4j graph nodes."""
    user_acl = resolve_user_acl(db, current_user)
    try:
        rows = GraphBuilderService.list_nodes(
            workspace_id=current_user.workspace_id,
            label=label,
            q=q,
            limit=limit,
            offset=offset,
            user_acl=user_acl,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except GraphBuilderPersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    return [GraphNodeResponse(**r) for r in rows]


@router.get("/relationships", response_model=list[GraphRelationshipResponse])
def list_graph_relationships(
    rel_type: str | None = Query(default=None),
    decision_id: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[GraphRelationshipResponse]:
    """List workspace-isolated Neo4j graph relationships."""
    user_acl = resolve_user_acl(db, current_user)
    try:
        rows = GraphBuilderService.list_relationships(
            workspace_id=current_user.workspace_id,
            rel_type=rel_type,
            decision_id=decision_id,
            limit=limit,
            offset=offset,
            user_acl=user_acl,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except GraphBuilderPersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    return [GraphRelationshipResponse(**r) for r in rows]


@router.get("/decisions/{decision_id}", response_model=DecisionSubgraphResponse)
def get_decision_graph(
    decision_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DecisionSubgraphResponse:
    """Fetch the Decision node and immediate neighborhood isolated to the user's workspace."""
    user_acl = resolve_user_acl(db, current_user)
    try:
        data = GraphBuilderService.get_decision_subgraph(
            workspace_id=current_user.workspace_id,
            decision_id=decision_id,
            user_acl=user_acl,
        )
    except GraphNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except GraphBuilderPersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    return DecisionSubgraphResponse(
        decision=GraphNodeResponse(**data["decision"]),
        neighbors=[GraphNodeResponse(**n) for n in data["neighbors"]],
        relationships=[GraphRelationshipResponse(**r) for r in data["relationships"]],
    )


@router.get("/stats", response_model=GraphStatsResponse)
def get_graph_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GraphStatsResponse:
    """Return workspace-scoped Neo4j node and relationship counts."""
    user_acl = resolve_user_acl(db, current_user)
    try:
        data = GraphBuilderService.get_stats(
            workspace_id=current_user.workspace_id,
            user_acl=user_acl,
        )
    except GraphBuilderPersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    return GraphStatsResponse(**data)
