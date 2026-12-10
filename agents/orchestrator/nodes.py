"""LangGraph node wrappers with bounded exponential-backoff retries and resume awareness."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from agents.orchestrator.config import OrchestratorConfig
from agents.orchestrator.exceptions import classify_stage_exception
from agents.orchestrator.state import PipelineState, StagePorts


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


def _execute_stage_node(
    stage_name: str,
    runner: Callable[[PipelineState], dict[str, Any]],
    state: PipelineState,
    *,
    config: OrchestratorConfig,
    ports: StagePorts,
) -> dict[str, Any]:
    completed = list(state.get("completed_stages") or [])
    stage_statuses = {k: dict(v) for k, v in (state.get("stage_statuses") or {}).items()}
    errors = list(state.get("errors") or [])
    force = bool(state.get("force", False))
    retry_stages = set(state.get("_retry_stages") or [])
    retry_count = int(state.get("retry_count") or 0)

    # Safe resume: do not repeat stages already marked completed unless explicitly requested or forced
    if (
        config.skip_completed_on_resume
        and not force
        and stage_name in completed
        and stage_name not in retry_stages
    ):
        if ports.on_stage_transition is not None:
            ports.on_stage_transition({**state, "current_stage": stage_name})
        return {"current_stage": stage_name}

    started_at = _utcnow_iso()
    start_perf = time.perf_counter()
    stage_statuses[stage_name] = {
        "status": "running",
        "started_at": started_at,
        "completed_at": None,
        "duration_ms": None,
        "counts": {},
        "error": None,
    }
    if ports.on_stage_transition is not None:
        ports.on_stage_transition(
            {
                **state,
                "current_stage": stage_name,
                "pipeline_status": "running",
                "stage_statuses": stage_statuses,
            }
        )

    last_exc: Exception | None = None
    attempts_used = 0
    for attempt in range(1, config.max_stage_retries + 1):
        attempts_used = attempt
        try:
            output = runner(state)
            duration_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
            completed_at = _utcnow_iso()
            if stage_name not in completed:
                completed.append(stage_name)
            # Clear prior resolved error entries for this stage on successful retry
            remaining_errors = [e for e in errors if e.get("stage") != stage_name]
            stage_statuses[stage_name] = {
                "status": "completed",
                "started_at": started_at,
                "completed_at": completed_at,
                "duration_ms": duration_ms,
                "attempts": attempts_used,
                "counts": dict(output.get("counts") or {}),
                "error": None,
            }
            patch: dict[str, Any] = {
                k: v for k, v in output.items() if k != "counts"
            }
            patch.update(
                {
                    "current_stage": stage_name,
                    "completed_stages": completed,
                    "stage_statuses": stage_statuses,
                    "retry_count": retry_count,
                    "errors": remaining_errors,
                }
            )
            if stage_name == "graph_builder":
                patch["graph_build_status"] = "completed"
            if stage_name == "embedder":
                patch["embedding_status"] = "completed"
            if ports.on_stage_transition is not None:
                ports.on_stage_transition({**state, **patch})
            return patch
        except Exception as exc:
            last_exc = exc
            retryable, err_type, sanitized_msg = classify_stage_exception(stage_name, exc)
            if not retryable or attempt >= config.max_stage_retries:
                duration_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
                completed_at = _utcnow_iso()
                err_entry = {
                    "stage": stage_name,
                    "error_type": err_type,
                    "message": sanitized_msg,
                    "retryable": retryable,
                    "attempts": attempts_used,
                    "timestamp": completed_at,
                }
                remaining_errors = [e for e in errors if e.get("stage") != stage_name]
                remaining_errors.append(err_entry)
                stage_statuses[stage_name] = {
                    "status": "failed",
                    "started_at": started_at,
                    "completed_at": completed_at,
                    "duration_ms": duration_ms,
                    "attempts": attempts_used,
                    "counts": {},
                    "error": err_entry,
                }
                fail_patch: dict[str, Any] = {
                    "current_stage": stage_name,
                    "stage_statuses": stage_statuses,
                    "retry_count": retry_count,
                    "errors": remaining_errors,
                }
                if stage_name == "graph_builder":
                    fail_patch["graph_build_status"] = "failed"
                elif stage_name == "embedder":
                    fail_patch["embedding_status"] = "failed"
                if ports.on_stage_transition is not None:
                    ports.on_stage_transition({**state, **fail_patch})
                return fail_patch

            retry_count += 1
            delay = config.retry_base_delay_seconds * (2 ** (attempt - 1))
            if delay > 0:
                time.sleep(delay)

    # Defensive unreachable fallback
    raise RuntimeError(f"Unexpected termination in stage '{stage_name}': {last_exc}")


def make_cleaner_node(config: OrchestratorConfig, ports: StagePorts):
    return lambda state: _execute_stage_node(
        "cleaner", ports.run_cleaner, state, config=config, ports=ports
    )


def make_classifier_node(config: OrchestratorConfig, ports: StagePorts):
    return lambda state: _execute_stage_node(
        "classifier", ports.run_classifier, state, config=config, ports=ports
    )


def make_extractor_node(config: OrchestratorConfig, ports: StagePorts):
    return lambda state: _execute_stage_node(
        "extractor", ports.run_extractor, state, config=config, ports=ports
    )


def make_linker_node(config: OrchestratorConfig, ports: StagePorts):
    return lambda state: _execute_stage_node(
        "linker", ports.run_linker, state, config=config, ports=ports
    )


def make_graph_builder_node(config: OrchestratorConfig, ports: StagePorts):
    return lambda state: _execute_stage_node(
        "graph_builder", ports.run_graph_builder, state, config=config, ports=ports
    )


def make_embedder_node(config: OrchestratorConfig, ports: StagePorts):
    return lambda state: _execute_stage_node(
        "embedder", ports.run_embedder, state, config=config, ports=ports
    )


def make_finalize_node(ports: StagePorts):
    def _finalize(state: PipelineState) -> dict[str, Any]:
        stage_statuses = {k: dict(v) for k, v in (state.get("stage_statuses") or {}).items()}
        completed = list(state.get("completed_stages") or [])
        errors = list(state.get("errors") or [])

        # Mark explicitly skipped stages cleanly when not run due to conditional routing
        graph_status = state.get("graph_build_status") or "pending"
        embed_status = state.get("embedding_status") or "pending"

        core_failed = any(
            (stage_statuses.get(st) or {}).get("status") == "failed"
            for st in ("cleaner", "classifier", "extractor", "linker")
        )
        graph_failed = graph_status == "failed"
        embed_failed = embed_status == "failed"

        if not core_failed:
            if graph_status == "pending":
                graph_status = "skipped"
                stage_statuses.setdefault("graph_builder", {"status": "skipped", "counts": {}})
            if embed_status == "pending":
                embed_status = "skipped"
                stage_statuses.setdefault("embedder", {"status": "skipped", "counts": {}})
            for skipped_stage in ("extractor", "linker"):
                if skipped_stage not in stage_statuses:
                    stage_statuses[skipped_stage] = {"status": "skipped", "counts": {}}

        if core_failed or (graph_failed and embed_failed):
            pipeline_status = "failed"
        elif graph_failed or embed_failed or errors:
            # Never silently treat partial failures as completed
            pipeline_status = "partial_failed"
        else:
            pipeline_status = "completed"

        meta = dict(state.get("execution_metadata") or {})
        meta["finished_at"] = _utcnow_iso()
        meta["completed_stage_count"] = len(completed)

        final_patch: dict[str, Any] = {
            "current_stage": "completed" if pipeline_status == "completed" else state.get("current_stage", "finalize"),
            "pipeline_status": pipeline_status,
            "graph_build_status": graph_status,
            "embedding_status": embed_status,
            "stage_statuses": stage_statuses,
            "execution_metadata": meta,
        }
        if ports.on_stage_transition is not None:
            ports.on_stage_transition({**state, **final_patch})
        return final_patch

    return _finalize
