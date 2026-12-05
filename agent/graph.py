"""
Gmail Cleanup Agent - LangGraph workflow.

    guardrails --refused--> refuse -> END
        |
    translate --refused--> refuse -> END
        |
      fetch --no matches--> summary -> END
        |
     analyze -> evaluator (gate) -> hitl (interrupt) --declined--> cancel -> END
                                        |
                                     execute -> summary -> END
"""
from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from agent import nodes


class AgentState(TypedDict, total=False):
    # input
    user_text: str
    criteria: dict
    model: str
    # derived
    protected: list
    query: str
    criteria_tags: list
    warnings: list
    # data
    emails: list
    groups: list
    total_estimate: int
    next_page_token: Any
    evaluation: dict
    decision: dict
    result: dict
    # outcome
    status: str
    refusal_reason: str
    summary: str
    usage_steps: Annotated[list, operator.add]


def _after_guard(state: AgentState) -> str:
    return "refuse" if state.get("status") == "refused" else "translate"


def _after_translate(state: AgentState) -> str:
    return "refuse" if state.get("status") == "refused" else "fetch"


def _after_fetch(state: AgentState) -> str:
    return "summary" if state.get("status") == "no_matches" else "analyze"


def _after_hitl(state: AgentState) -> str:
    return "execute" if state.get("decision", {}).get("approved") else "cancel"


def build_graph() -> StateGraph:
    g = StateGraph(AgentState)
    g.add_node("guardrails", nodes.guardrails_node)
    g.add_node("refuse", nodes.refuse_node)
    g.add_node("translate", nodes.translate_node)
    g.add_node("fetch", nodes.fetch_node)
    g.add_node("analyze", nodes.analyze_node)
    g.add_node("evaluator", nodes.evaluator_node)
    g.add_node("hitl", nodes.hitl_node)
    g.add_node("cancel", nodes.cancel_node)
    g.add_node("execute", nodes.execute_node)
    g.add_node("summary", nodes.summary_node)

    g.set_entry_point("guardrails")
    g.add_conditional_edges("guardrails", _after_guard, {"refuse": "refuse", "translate": "translate"})
    g.add_conditional_edges("translate", _after_translate, {"refuse": "refuse", "fetch": "fetch"})
    g.add_conditional_edges("fetch", _after_fetch, {"summary": "summary", "analyze": "analyze"})
    g.add_edge("analyze", "evaluator")
    g.add_edge("evaluator", "hitl")
    g.add_conditional_edges("hitl", _after_hitl, {"execute": "execute", "cancel": "cancel"})
    g.add_edge("execute", "summary")
    g.add_edge("refuse", END)
    g.add_edge("cancel", END)
    g.add_edge("summary", END)
    return g


def compile_graph():
    # HITL uses langgraph.types.interrupt() inside the hitl node; it needs a checkpointer.
    return build_graph().compile(checkpointer=MemorySaver())
