"""
OrchestratorAgent — LangGraph pipeline coordinating all agents.

Graph topology:
  START → monitor_node → risk_node → negotiation_node → decision_node → END
                                            │
                                      [interrupt()] ← waits for each patient SMS reply
                                            │
                                      resumes with patient answer
                                            │
                              decision_node → [interrupt()] ← Zone 3 coordinator approval
                                            │
                                      resumes with coordinator decision

Conditional edges:
  After risk_node: if CRITICAL → skip negotiation → go straight to decision_node
  After negotiation_node: if CRITICAL mid-conversation → go to decision_node immediately
  After decision_node: if Zone 3 → interrupt() for coordinator approval
"""
from __future__ import annotations

import json
import os
from typing import Any, Optional, Annotated
from typing_extensions import TypedDict

from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import interrupt, Command

import agents.monitor_agent as monitor_agent
import agents.risk_agent as risk_agent
import agents.negotiation_agent as neg_agent_module
import agents.decision_agent as decision_agent

from db.tools import log_agent_action


def _append(existing: list, new) -> list:
    if isinstance(new, list):
        return existing + new
    return existing + [new]


class VigilState(TypedDict):
    patient_id: str
    patient_name: Optional[str]
    signals: dict
    risk_assessment: Optional[dict]
    negotiation_result: Optional[dict]
    decision: Optional[dict]
    conversation_history: list
    agent_log: Annotated[list, _append]
    pending_approval: Optional[dict]
    thread_id: str
    _neg_agent_state: Optional[dict]


# ── Node implementations ──────────────────────────────────────────────────────

def monitor_node(state: VigilState) -> dict:
    patient_id = state["patient_id"]
    result = monitor_agent.run(patient_id)
    log_agent_action(
        patient_id, "monitor_run",
        f"MonitorAgent completed: status={result['status']}",
        zone=1,
    )
    return {
        "signals": result,
        "agent_log": [f"MonitorAgent: {result['status']} — {result.get('signals', '')}"],
    }


def risk_node(state: VigilState) -> dict:
    patient_id = state["patient_id"]
    signals = state.get("signals", {})
    result = risk_agent.run(patient_id, signals)
    log_agent_action(
        patient_id, "risk_node_run",
        f"RiskAgent scored: {result['risk_level']} (confidence={result['confidence']})",
        zone=1,
    )
    return {
        "risk_assessment": result,
        "agent_log": [f"RiskAgent: {result['risk_level']} confidence={result['confidence']:.2f}"],
    }


def negotiation_node(state: VigilState) -> dict:
    patient_id = state["patient_id"]
    patient_name = state.get("patient_name")
    risk_assessment = state.get("risk_assessment", {})

    # Start NegotiationAgent
    neg_agent = neg_agent_module.NegotiationAgent(patient_id, risk_assessment, patient_name=patient_name)
    turn_result = neg_agent.start()

    log_agent_action(
        patient_id, "negotiation_started",
        f"NegotiationAgent started: {turn_result.get('status')}",
        zone=2,
    )

    # If first turn sent SMS — interrupt and wait for patient reply
    while turn_result.get("status") == "awaiting_reply":
        sent_msg = turn_result.get("sent_message", "")

        # LangGraph interrupt — execution suspends here, state checkpointed
        patient_reply = interrupt({
            "type": "sms_reply_needed",
            "patient_id": patient_id,
            "sent_message": sent_msg,
            "exchange_count": turn_result.get("exchange_count", 0),
        })

        # Resumed with patient reply
        log_agent_action(
            patient_id, "patient_sms_received",
            f"Patient replied: {str(patient_reply)[:80]}",
            zone=2,
        )

        turn_result = neg_agent.resume(str(patient_reply))

    # Conversation completed
    final_risk = turn_result.get("final_risk", "HIGH")
    log_agent_action(
        patient_id, "negotiation_completed",
        f"NegotiationAgent concluded: {final_risk}",
        zone=2,
    )

    return {
        "negotiation_result": turn_result,
        "agent_log": [f"NegotiationAgent: final_risk={final_risk} — {turn_result.get('summary', '')[:80]}"],
    }


def decision_node(state: VigilState) -> dict:
    patient_id = state["patient_id"]
    risk_assessment = state.get("risk_assessment", {})
    negotiation_result = state.get("negotiation_result")

    # Collect recent patient messages for Zone 4 keyword check
    conv_history = state.get("conversation_history", [])
    patient_messages = [
        m.get("message_text", "") if isinstance(m, dict) else str(m)
        for m in conv_history
        if (isinstance(m, dict) and m.get("direction") == "inbound")
    ]

    result = decision_agent.run(
        patient_id=patient_id,
        risk_assessment=risk_assessment,
        negotiation_result=negotiation_result,
        patient_messages=patient_messages,
    )

    # If Zone 3 — interrupt for coordinator approval
    if result.get("pending_approval") and result.get("zone") == 3:
        log_agent_action(
            patient_id, "zone3_interrupt",
            f"Zone 3 action pending coordinator approval: {result.get('action_type')}",
            zone=3,
            outcome="pending_approval",
        )

        coordinator_decision = interrupt({
            "type": "coordinator_approval_needed",
            "patient_id": patient_id,
            "proposed_action": result.get("pending_action", {}),
            "risk_level": risk_assessment.get("risk_level", "HIGH"),
        })

        # Coordinator returned: approve / modify / override
        approved = (
            coordinator_decision if isinstance(coordinator_decision, dict)
            else {"decision": str(coordinator_decision)}
        )

        log_agent_action(
            patient_id, "coordinator_decision",
            f"Coordinator responded: {json.dumps(approved)[:100]}",
            zone=3,
            outcome=approved.get("decision", "approved"),
            approved_by=approved.get("coordinator_id", "dashboard"),
        )

        result["coordinator_decision"] = approved
        result["pending_approval"] = False

    log_agent_action(
        patient_id, "decision_completed",
        f"DecisionAgent: {result.get('action_type')} (zone={result.get('zone')})",
        zone=result.get("zone", 1),
    )

    return {
        "decision": result,
        "pending_approval": result.get("pending_action") if result.get("pending_approval") else None,
        "agent_log": [f"DecisionAgent: {result.get('action_type')} zone={result.get('zone')}"],
    }


# ── Conditional edge routing ──────────────────────────────────────────────────

def after_risk_node(state: VigilState) -> str:
    """Skip negotiation entirely if risk is CRITICAL."""
    risk = state.get("risk_assessment", {})
    if risk.get("risk_level") == "CRITICAL":
        return "decision_node"
    return "negotiation_node"


def after_negotiation_node(state: VigilState) -> str:
    """Always go to decision."""
    return "decision_node"


# ── Build graph ───────────────────────────────────────────────────────────────

def _build_graph():
    builder = StateGraph(VigilState)

    builder.add_node("monitor_node", monitor_node)
    builder.add_node("risk_node", risk_node)
    builder.add_node("negotiation_node", negotiation_node)
    builder.add_node("decision_node", decision_node)

    builder.add_edge(START, "monitor_node")
    builder.add_edge("monitor_node", "risk_node")

    builder.add_conditional_edges(
        "risk_node",
        after_risk_node,
        {"decision_node": "decision_node", "negotiation_node": "negotiation_node"},
    )

    builder.add_edge("negotiation_node", "decision_node")
    builder.add_edge("decision_node", END)

    memory = MemorySaver()
    return builder.compile(checkpointer=memory)


_graph = _build_graph()


# ── Public API ────────────────────────────────────────────────────────────────

def run(patient_id: str, signals: dict | None = None, thread_id: str | None = None, patient_name: str | None = None) -> dict:
    """
    Start a new pipeline run for a patient.
    Returns the final state or an interrupt payload if waiting for input.
    """
    tid = thread_id or f"thread_{patient_id}"
    config = {"configurable": {"thread_id": tid}}

    initial_state: VigilState = {
        "patient_id": patient_id,
        "patient_name": patient_name,
        "signals": signals or {},
        "risk_assessment": None,
        "negotiation_result": None,
        "decision": None,
        "conversation_history": [],
        "agent_log": [],
        "pending_approval": None,
        "thread_id": tid,
        "_neg_agent_state": None,
    }

    try:
        result = _graph.invoke(initial_state, config=config)
        return {"status": "completed", "state": result, "thread_id": tid}
    except Exception as e:
        # LangGraph raises when hitting interrupt — check state
        state = _graph.get_state(config)
        if state and state.tasks:
            # There's an interrupt waiting
            interrupt_data = state.tasks[0].interrupts[0].value if state.tasks[0].interrupts else {}
            return {
                "status": "interrupted",
                "interrupt": interrupt_data,
                "thread_id": tid,
            }
        raise


def resume_negotiation(patient_reply: str, thread_id: str) -> dict:
    """
    Resume pipeline after patient SMS reply.
    """
    config = {"configurable": {"thread_id": thread_id}}
    try:
        result = _graph.invoke(Command(resume=patient_reply), config=config)
        return {"status": "completed", "state": result, "thread_id": thread_id}
    except Exception as e:
        state = _graph.get_state(config)
        if state and state.tasks:
            interrupt_data = state.tasks[0].interrupts[0].value if state.tasks[0].interrupts else {}
            return {
                "status": "interrupted",
                "interrupt": interrupt_data,
                "thread_id": thread_id,
            }
        raise


def resume_decision(coordinator_decision: dict, thread_id: str) -> dict:
    """
    Resume pipeline after coordinator approves/modifies/overrides Zone 3 action.
    """
    config = {"configurable": {"thread_id": thread_id}}
    try:
        result = _graph.invoke(Command(resume=coordinator_decision), config=config)
        return {"status": "completed", "state": result, "thread_id": thread_id}
    except Exception as e:
        state = _graph.get_state(config)
        if state and state.tasks:
            interrupt_data = state.tasks[0].interrupts[0].value if state.tasks[0].interrupts else {}
            return {
                "status": "interrupted",
                "interrupt": interrupt_data,
                "thread_id": thread_id,
            }
        raise


def get_state(thread_id: str) -> dict:
    """Get current pipeline state for a thread."""
    config = {"configurable": {"thread_id": thread_id}}
    state = _graph.get_state(config)
    if state:
        return dict(state.values) if state.values else {}
    return {}


def get_thread_state(thread_id: str) -> dict:
    """Check whether a thread has an active interrupt waiting for input."""
    config = {"configurable": {"thread_id": thread_id}}
    try:
        state = _graph.get_state(config)
        if not state:
            return {"has_interrupt": False}
        # state.next is non-empty when the graph is paused (interrupt or awaiting resume)
        if state.next:
            # Try to get interrupt payload from tasks
            interrupt_val = {}
            if state.tasks:
                for task in state.tasks:
                    if getattr(task, "interrupts", None):
                        interrupt_val = task.interrupts[0].value
                        break
            return {"has_interrupt": True, "interrupt": interrupt_val}
        return {"has_interrupt": False}
    except Exception:
        return {"has_interrupt": False}
