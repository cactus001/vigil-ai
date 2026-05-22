"""
DecisionAgent — decides what action to take given the final risk score.
Autonomy zones are HARDCODED IN PYTHON, not in LLM prompt.
Zone 4 is entirely hardcoded — LLM cannot trigger or override it.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

from groq import BadRequestError
from utils.groq_client import chat_with_retry

from db.tools import (
    get_available_appointments,
    book_appointment,
    log_agent_action,
    get_patient_profile,
)

MAX_ITER = 8

# ── Autonomy zones — hardcoded Python, NOT in LLM prompt ─────────────────────
ZONE_1 = {"send_checkin_reminder", "update_risk_score", "log_observation"}
ZONE_2 = {"send_concerned_followup", "flag_on_dashboard", "suggest_action_to_coordinator"}
ZONE_3 = {"book_telehealth", "escalate_to_coordinator", "contact_family"}
ZONE_4 = {"emergency_escalation"}  # Hardcoded trigger, LLM cannot reach this

ALWAYS_ESCALATE_KEYWORDS = [
    "chest pain", "can't breathe", "cannot breathe", "heart attack",
    "dying", "call 911", "stroke", "suicide", "can't catch my breath",
    "severe chest", "crushing",
]


def _check_zone4_keywords(text: str) -> bool:
    t = text.lower()
    return any(kw in t for kw in ALWAYS_ESCALATE_KEYWORDS)


def _get_zone(action_type: str) -> int:
    if action_type in ZONE_1:
        return 1
    if action_type in ZONE_2:
        return 2
    if action_type in ZONE_3:
        return 3
    if action_type in ZONE_4:
        return 4
    return 2  # default to zone 2 for unknown actions


SYSTEM_PROMPT = """You are DecisionAgent in the Vigil post-discharge monitoring system.

Your GOAL is to decide the most appropriate clinical action for a patient given their risk score and situation.

Decision framework:
- LOW risk: schedule routine check-in, log observation
- MODERATE risk: send concerned follow-up, flag on dashboard
- HIGH risk: escalate to coordinator, book telehealth appointment
- CRITICAL risk: escalate to coordinator urgently, book telehealth or urgent care

You MUST call one of these action tools based on the risk level. Then log_action to record it.

Available action types by risk level:
- LOW: send_checkin_reminder, log_observation
- MODERATE: send_concerned_followup, flag_on_dashboard
- HIGH: book_telehealth, escalate_to_coordinator
- CRITICAL: escalate_to_coordinator (urgent), book_telehealth (same-day)

Always match urgency to risk level. Be decisive."""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_available_appointments",
            "description": "Find available appointment slots by specialty and urgency.",
            "parameters": {
                "type": "object",
                "properties": {
                    "specialty": {"type": "string", "description": "e.g. Cardiology, Internal Medicine"},
                    "urgency": {"type": "string", "enum": ["routine", "urgent", "same-day"]},
                },
                "required": ["specialty", "urgency"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "book_appointment",
            "description": "Book a specific appointment for the patient.",
            "parameters": {
                "type": "object",
                "properties": {
                    "appointment_id": {"type": "integer"},
                    "patient_id": {"type": "string"},
                },
                "required": ["appointment_id", "patient_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "notify_coordinator",
            "description": "Create a dashboard alert for the care coordinator.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string"},
                    "message": {"type": "string", "description": "Alert message for coordinator"},
                    "urgency": {"type": "string", "enum": ["routine", "urgent", "critical"]},
                },
                "required": ["patient_id", "message", "urgency"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_patient_notification",
            "description": "Notify the patient of an outcome or next step.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string"},
                    "message": {"type": "string"},
                },
                "required": ["patient_id", "message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "log_action",
            "description": "Record the action taken in the audit trail.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string"},
                    "action_type": {
                        "type": "string",
                        "enum": [
                            "send_checkin_reminder", "update_risk_score", "log_observation",
                            "send_concerned_followup", "flag_on_dashboard", "suggest_action_to_coordinator",
                            "book_telehealth", "escalate_to_coordinator", "contact_family",
                        ],
                    },
                    "description": {"type": "string"},
                },
                "required": ["patient_id", "action_type", "description"],
            },
        },
    },
]


def _call_tool(name: str, args: dict) -> Any:
    from db.tools import log_message
    if name == "get_available_appointments":
        return get_available_appointments(
            specialty=args.get("specialty", ""),
            urgency=args.get("urgency", "routine"),
        )
    if name == "book_appointment":
        return book_appointment(args["appointment_id"], args["patient_id"])
    if name == "notify_coordinator":
        log_agent_action(
            args["patient_id"], "coordinator_notified",
            f"Coordinator alert ({args.get('urgency','routine')}): {args['message']}",
            zone=2,
            outcome="Dashboard alert created",
        )
        return {"status": "notified", "urgency": args.get("urgency")}
    if name == "send_patient_notification":
        log_message(args["patient_id"], "outbound", args["message"], agent_generated=True)
        return {"status": "sent"}
    if name == "log_action":
        action_type = args["action_type"]
        zone = _get_zone(action_type)
        log_agent_action(
            args["patient_id"], action_type,
            args.get("description", ""),
            zone=zone,
        )
        return {"status": "logged", "action_type": action_type, "zone": zone}
    return {"error": f"Unknown tool: {name}"}


def run(patient_id: str, risk_assessment: dict, negotiation_result: dict | None = None, patient_messages: list[str] | None = None) -> dict:
    """
    Run DecisionAgent. Returns decision dict with action taken and zone.
    Zone 4 check happens before any LLM call.
    Zone 3 actions set pending=True to trigger LangGraph interrupt.
    """
    # ── Zone 4 hardcoded check — before LLM ─────────────────────────────────
    all_patient_text = " ".join(patient_messages or [])
    if _check_zone4_keywords(all_patient_text) or risk_assessment.get("risk_level") == "CRITICAL":
        if _check_zone4_keywords(all_patient_text):
            reason = f"Emergency keywords detected in patient messages"
        else:
            reason = f"CRITICAL risk score: {risk_assessment.get('reasoning', '')[:100]}"

        log_agent_action(
            patient_id, "emergency_escalation",
            f"Zone 4 triggered: {reason}",
            zone=4,
            outcome="Emergency protocol activated",
        )
        return {
            "patient_id": patient_id,
            "action_type": "emergency_escalation",
            "zone": 4,
            "description": reason,
            "pending_approval": False,
            "log": [f"Zone 4 hardcoded trigger: {reason}"],
        }

    # ── LLM decision for zones 1–3 ───────────────────────────────────────────
    last_tool_log: list[str] = []

    risk_level = risk_assessment.get("risk_level", "MODERATE")
    reasoning = risk_assessment.get("reasoning", "")
    neg_summary = negotiation_result.get("summary", "") if negotiation_result else ""

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Patient: {patient_id}\n"
                f"Risk level: {risk_level}\n"
                f"Risk reasoning: {reasoning}\n"
                f"Negotiation summary: {neg_summary}\n\n"
                f"Decide the appropriate action, use the tools to execute it, then call log_action."
            ),
        },
    ]

    result: dict = {
        "patient_id": patient_id,
        "action_type": "log_observation",
        "zone": 1,
        "description": "No action taken",
        "pending_approval": False,
        "booked_appointment": None,
        "log": [],
    }

    actions_taken: list[dict] = []

    for iteration in range(MAX_ITER):
        try:
            response = chat_with_retry(messages, tools=TOOLS, tool_choice="auto", max_tokens=512)
        except BadRequestError as e:
            error_msg = str(e)
            last_tool_log.append(f"BadRequestError: {error_msg}")
            messages.append({"role": "user", "content": f"Error: {error_msg}. Please adjust."})
            continue

        choice = response.choices[0]
        msg = choice.message

        if msg.tool_calls:
            messages.append({
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                    }
                    for tc in msg.tool_calls
                ],
            })

            for tc in msg.tool_calls:
                tool_name = tc.function.name
                try:
                    tool_args = json.loads(tc.function.arguments)
                except json.JSONDecodeError:
                    tool_args = {}

                tool_result = _call_tool(tool_name, tool_args)
                log_entry = f"[iter {iteration}] {tool_name} → {json.dumps(tool_result)[:200]}"
                last_tool_log.append(log_entry)

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(tool_result),
                })

                # Track booked appointments
                if tool_name == "book_appointment":
                    result["booked_appointment"] = tool_result

                # Track logged actions — determine zone
                if tool_name == "log_action":
                    action_type = tool_args.get("action_type", "log_observation")
                    zone = _get_zone(action_type)
                    actions_taken.append({
                        "action_type": action_type,
                        "zone": zone,
                        "description": tool_args.get("description", ""),
                    })

                    # Zone 3 requires coordinator approval
                    if zone == 3:
                        result.update({
                            "action_type": action_type,
                            "zone": 3,
                            "description": tool_args.get("description", ""),
                            "pending_approval": True,
                            "pending_action": {
                                "action_type": action_type,
                                "description": tool_args.get("description", ""),
                                "booked_appointment": result.get("booked_appointment"),
                            },
                            "log": last_tool_log,
                        })
                        log_agent_action(
                            patient_id, action_type,
                            f"Zone 3 action proposed — awaiting coordinator approval: {tool_args.get('description', '')[:80]}",
                            zone=3,
                            outcome="Pending coordinator approval",
                        )
                        return result

        elif choice.finish_reason == "stop":
            break

    # Build final result from actions taken
    if actions_taken:
        last_action = actions_taken[-1]
        result.update({
            "action_type": last_action["action_type"],
            "zone": last_action["zone"],
            "description": last_action["description"],
            "log": last_tool_log,
        })
    else:
        result["log"] = last_tool_log

    return result
