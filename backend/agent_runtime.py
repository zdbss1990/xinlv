"""First real LangGraph workflow: reuse SQLite as the durable run authority.

Only transient working values travel through the graph; no second persistent
checkpoint store is introduced. The existing review/commit API is the durable
human gate, not a LangGraph interrupt yet.
"""
from functools import lru_cache
from typing import Any, TypedDict, NotRequired

from langgraph.graph import StateGraph, START, END


class RewriteState(TypedDict):
    run_id: str
    prepared: NotRequired[dict[str, Any]]
    generated: NotRequired[dict[str, Any]]
    chain_action: NotRequired[str]
    chain_fallback: NotRequired[dict[str, Any]]


@lru_cache(maxsize=1)
def rewrite_graph():
    from rewrite import _prepare_rewrite, _generate_rewrite, _publish_rewrite, _evaluate_chain, _plan_rewrite

    graph = StateGraph(RewriteState)
    graph.add_node("prepare", _prepare_rewrite)
    graph.add_node("plan", _plan_rewrite)
    graph.add_node("generate", _generate_rewrite)
    graph.add_node("evaluate", _evaluate_chain)
    graph.add_node("validate_publish", _publish_rewrite)
    graph.add_edge(START, "prepare")
    graph.add_conditional_edges("prepare", lambda state: "plan" if state.get("prepared") else END,
                                {"plan": "plan", END: END})
    graph.add_conditional_edges("plan", lambda state: "generate" if state.get("prepared") else END, {"generate":"generate", END:END})
    graph.add_conditional_edges("generate", lambda state: "evaluate" if state.get("generated") else END,
                                {"evaluate": "evaluate", END: END})
    graph.add_conditional_edges("evaluate", lambda state: state.get("chain_action", "publish"),
                                {"publish":"validate_publish","optimize":"generate","end":END})
    graph.add_edge("validate_publish", END)
    return graph.compile()
