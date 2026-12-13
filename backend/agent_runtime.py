"""First real LangGraph workflow: reuse SQLite as the durable run authority.

Transient graph checkpoints are per run; no second persistent
checkpoint store is introduced. The existing review/commit API is the durable
human gate, not a LangGraph interrupt yet.
"""
from functools import lru_cache
import json
import uuid
from typing import Any, TypedDict, NotRequired

from langgraph.graph import StateGraph, START, END
from langgraph.cache.memory import InMemoryCache
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.types import CachePolicy


class RewriteState(TypedDict):
    run_id: str
    prepared: NotRequired[dict[str, Any]]
    generated: NotRequired[dict[str, Any]]
    chain_action: NotRequired[str]
    chain_fallback: NotRequired[dict[str, Any]]
    goal_contracts: NotRequired[dict[str,str]]


def public_goal_tags(state):
    # Only immutable public tags, no account, prompt, resume or prior candidate.
    from rewrite_goals import GOALS
    tags=state.get("prepared",{}).get("shortcut_ids",[])
    return tuple(sorted(set(tags) & GOALS.keys()))

def public_goal_key(state):
    return json.dumps(["goal-contract-v1",public_goal_tags(state)],ensure_ascii=False).encode()


def public_goal_contracts(state):
    from rewrite_goals import GOALS
    return {"goal_contracts":{tag:GOALS[tag] for tag in public_goal_tags(state)}}


def execute_graph(run):
    app=rewrite_graph()
    # SQLite remains the durable authority; the saver holds only this
    # invocation's intermediate state and is cleared after execution.
    thread_id=f"{run}:{uuid.uuid4().hex}"
    config={"configurable":{"thread_id":thread_id}}
    try:
        return app.invoke({"run_id":run},config=config)
    finally:
        app.checkpointer.delete_thread(thread_id)



@lru_cache(maxsize=1)
def rewrite_graph():
    from rewrite import _prepare_rewrite, _generate_rewrite, _publish_rewrite, _evaluate_chain, _plan_rewrite

    graph = StateGraph(RewriteState)
    graph.add_node("prepare", _prepare_rewrite)
    graph.add_node("goal_contracts",public_goal_contracts,cache_policy=CachePolicy(key_func=public_goal_key,ttl=300))
    graph.add_node("plan", _plan_rewrite)
    graph.add_node("generate", _generate_rewrite)
    graph.add_node("evaluate", _evaluate_chain)
    graph.add_node("validate_publish", _publish_rewrite)
    graph.add_edge(START, "prepare")
    graph.add_conditional_edges("prepare", lambda state: "goal_contracts" if state.get("prepared") else END,
                                {"goal_contracts": "goal_contracts", END: END})
    graph.add_edge("goal_contracts","plan")
    graph.add_conditional_edges("plan", lambda state: "generate" if state.get("prepared") else END, {"generate":"generate", END:END})
    graph.add_conditional_edges("generate", lambda state: "evaluate" if state.get("generated") else END,
                                {"evaluate": "evaluate", END: END})
    graph.add_conditional_edges("evaluate", lambda state: state.get("chain_action", "publish"),
                                {"publish":"validate_publish","optimize":"generate","end":END})
    graph.add_edge("validate_publish", END)
    return graph.compile(cache=InMemoryCache(),checkpointer=InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=[("rewrite","Candidate")])))
