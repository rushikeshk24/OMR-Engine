"""Compiled LangGraph StateGraph wiring Cleaner, Classifier, Extractor, Linker, Graph, Embedder."""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from agents.orchestrator.config import OrchestratorConfig
from agents.orchestrator.nodes import (
    make_classifier_node,
    make_cleaner_node,
    make_embedder_node,
    make_extractor_node,
    make_finalize_node,
    make_graph_builder_node,
    make_linker_node,
)
from agents.orchestrator.routing import (
    route_after_classifier,
    route_after_cleaner,
    route_after_extractor,
    route_after_graph_builder,
    route_after_linker,
)
from agents.orchestrator.state import PipelineState, StagePorts


class OrgMindPipelineOrchestrator:
    """StateGraph orchestrator managing conditional routing, retries, and checkpoint persistence."""

    def __init__(
        self,
        *,
        ports: StagePorts,
        config: OrchestratorConfig | None = None,
        checkpointer: BaseCheckpointSaver | None = None,
    ) -> None:
        self.ports = ports
        self.config = config or OrchestratorConfig()
        self.checkpointer = checkpointer
        self.compiled_graph = self._compile_graph()

    def _compile_graph(self) -> Any:
        builder = StateGraph(PipelineState)
        builder.add_node("cleaner", make_cleaner_node(self.config, self.ports))
        builder.add_node("classifier", make_classifier_node(self.config, self.ports))
        builder.add_node("extractor", make_extractor_node(self.config, self.ports))
        builder.add_node("linker", make_linker_node(self.config, self.ports))
        builder.add_node("graph_builder", make_graph_builder_node(self.config, self.ports))
        builder.add_node("embedder", make_embedder_node(self.config, self.ports))
        builder.add_node("finalize", make_finalize_node(self.ports))

        builder.add_edge(START, "cleaner")
        builder.add_conditional_edges(
            "cleaner",
            route_after_cleaner,
            {"classifier": "classifier", "finalize": "finalize"},
        )
        builder.add_conditional_edges(
            "classifier",
            route_after_classifier,
            {"extractor": "extractor", "embedder": "embedder", "finalize": "finalize"},
        )
        builder.add_conditional_edges(
            "extractor",
            route_after_extractor,
            {"linker": "linker", "embedder": "embedder", "finalize": "finalize"},
        )
        builder.add_conditional_edges(
            "linker",
            route_after_linker,
            {"graph_builder": "graph_builder", "embedder": "embedder", "finalize": "finalize"},
        )
        builder.add_conditional_edges(
            "graph_builder",
            route_after_graph_builder,
            {"embedder": "embedder", "finalize": "finalize"},
        )
        builder.add_edge("embedder", "finalize")
        builder.add_edge("finalize", END)

        return builder.compile(checkpointer=self.checkpointer)

    def run(self, initial_state: PipelineState) -> PipelineState:
        """Execute the LangGraph pipeline using workspace-scoped thread_id checkpointing."""
        ws_id = initial_state["workspace_id"]
        run_id = initial_state["run_id"]
        invoke_config: dict[str, Any] = {
            "configurable": {
                "thread_id": f"{ws_id}:{run_id}",
            }
        }
        result: PipelineState = self.compiled_graph.invoke(initial_state, config=invoke_config)
        return result
