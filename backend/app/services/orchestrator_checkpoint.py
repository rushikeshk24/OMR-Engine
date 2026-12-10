import base64
import json
import threading
from collections.abc import Iterator, Sequence
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, sessionmaker

from app.models.pipeline import PipelineCheckpoint


class PostgresCheckpointSaver(BaseCheckpointSaver[str]):
    """Thread-safe PostgreSQL/SQLAlchemy LangGraph checkpointer opening short-lived sessions."""

    def __init__(self, db: Session) -> None:
        super().__init__()
        self._session_factory = sessionmaker(
            bind=db.get_bind(),
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
        )
        self._lock = threading.Lock()

    def _encode(self, obj: Any) -> tuple[str, str]:
        type_name, raw_bytes = self.serde.dumps_typed(obj)
        return type_name, base64.b64encode(raw_bytes).decode("ascii")

    def _decode(self, type_name: str, b64_payload: str) -> Any:
        raw_bytes = base64.b64decode(b64_payload.encode("ascii"))
        return self.serde.loads_typed((type_name, raw_bytes))

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        configurable = config.get("configurable") or {}
        thread_id = str(configurable.get("thread_id") or "")
        checkpoint_ns = str(configurable.get("checkpoint_ns") or "")
        checkpoint_id = configurable.get("checkpoint_id")

        if not thread_id:
            return None

        with self._lock, self._session_factory() as session:
            stmt = select(PipelineCheckpoint).where(
                PipelineCheckpoint.thread_id == thread_id,
                PipelineCheckpoint.checkpoint_ns == checkpoint_ns,
            )
            if checkpoint_id:
                stmt = stmt.where(PipelineCheckpoint.checkpoint_id == str(checkpoint_id))
            else:
                stmt = stmt.order_by(
                    desc(PipelineCheckpoint.created_at), desc(PipelineCheckpoint.checkpoint_id)
                ).limit(1)

            row = session.scalar(stmt)
            if row is None or not row.checkpoint_blob or not row.type_name:
                return None

            checkpoint = self._decode(row.type_name, row.checkpoint_blob)
            metadata: CheckpointMetadata = (
                json.loads(row.metadata_blob) if row.metadata_blob else {}
            )
            parent_config: RunnableConfig | None = None
            if row.parent_checkpoint_id:
                parent_config = {
                    "configurable": {
                        "thread_id": row.thread_id,
                        "checkpoint_ns": row.checkpoint_ns,
                        "checkpoint_id": row.parent_checkpoint_id,
                    }
                }

            pending_writes = [
                (
                    w["task_id"],
                    w["channel"],
                    self._decode(w["type_name"], w["payload_b64"]),
                )
                for w in (row.writes_json or [])
            ]

            return CheckpointTuple(
                config={
                    "configurable": {
                        "thread_id": row.thread_id,
                        "checkpoint_ns": row.checkpoint_ns,
                        "checkpoint_id": row.checkpoint_id,
                    }
                },
                checkpoint=checkpoint,
                metadata=metadata,
                parent_config=parent_config,
                pending_writes=pending_writes,
            )

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        configurable = config.get("configurable") or {}
        thread_id = str(configurable.get("thread_id") or "")
        checkpoint_ns = str(configurable.get("checkpoint_ns") or "")
        parent_id = configurable.get("checkpoint_id")
        checkpoint_id = str(checkpoint["id"])

        type_name, cp_b64 = self._encode(checkpoint)
        meta_json = json.dumps(metadata, default=str)

        with self._lock, self._session_factory() as session:
            existing = session.get(
                PipelineCheckpoint, (thread_id, checkpoint_ns, checkpoint_id)
            )
            if existing is None:
                session.add(
                    PipelineCheckpoint(
                        thread_id=thread_id,
                        checkpoint_ns=checkpoint_ns,
                        checkpoint_id=checkpoint_id,
                        parent_checkpoint_id=str(parent_id) if parent_id else None,
                        type_name=type_name,
                        checkpoint_blob=cp_b64,
                        metadata_blob=meta_json,
                        writes_json=[],
                    )
                )
            else:
                existing.type_name = type_name
                existing.checkpoint_blob = cp_b64
                existing.metadata_blob = meta_json
            session.commit()

        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        configurable = config.get("configurable") or {}
        thread_id = str(configurable.get("thread_id") or "")
        checkpoint_ns = str(configurable.get("checkpoint_ns") or "")
        checkpoint_id = str(configurable.get("checkpoint_id") or "")
        if not thread_id or not checkpoint_id:
            return

        with self._lock, self._session_factory() as session:
            row = session.get(PipelineCheckpoint, (thread_id, checkpoint_ns, checkpoint_id))
            if row is None:
                return

            existing_writes = list(row.writes_json or [])
            for channel, val in writes:
                tname, b64 = self._encode(val)
                existing_writes.append(
                    {
                        "task_id": task_id,
                        "channel": channel,
                        "type_name": tname,
                        "payload_b64": b64,
                        "task_path": task_path,
                    }
                )
            row.writes_json = existing_writes
            session.commit()

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        if not config:
            return
        configurable = config.get("configurable") or {}
        thread_id = str(configurable.get("thread_id") or "")
        checkpoint_ns = str(configurable.get("checkpoint_ns") or "")
        with self._lock, self._session_factory() as session:
            stmt = (
                select(PipelineCheckpoint)
                .where(
                    PipelineCheckpoint.thread_id == thread_id,
                    PipelineCheckpoint.checkpoint_ns == checkpoint_ns,
                )
                .order_by(desc(PipelineCheckpoint.created_at))
            )
            if limit is not None:
                stmt = stmt.limit(limit)
            rows = list(session.scalars(stmt).all())

        for row in rows:
            if not row.checkpoint_blob or not row.type_name:
                continue
            yield CheckpointTuple(
                config={
                    "configurable": {
                        "thread_id": row.thread_id,
                        "checkpoint_ns": row.checkpoint_ns,
                        "checkpoint_id": row.checkpoint_id,
                    }
                },
                checkpoint=self._decode(row.type_name, row.checkpoint_blob),
                metadata=json.loads(row.metadata_blob) if row.metadata_blob else {},
            )
