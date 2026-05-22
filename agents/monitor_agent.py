"""
MonitorAgent — continuously monitors vitals + check-ins.
Goal: Determine if a patient's recent signals warrant risk reassessment.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

from groq import BadRequestError
from utils.groq_client import chat_with_retry

from db.tools import (
    get_latest_vitals,
    get_vitals_trend,
    get_checkin_history,
    lookup_deterioration_patterns,
    log_agent_action,
)

MAX_ITER = 10

SYSTEM_PROMPT = """You are MonitorAgent, a clinical monitoring AI for the Vigil post-discharge watchdog system.

Your GOAL is to determine whether a patient's recent wearable signals and check-in messages indicate a need for risk reassessment.

You have access to tools. Use them to gather and interpret clinical data. When you have enough evidence, call submit_anomaly or flag_insufficient_signal to complete your assessment.

Clinical thresholds to consider:
- Heart rate trending up > 10% over 48h: concerning
- SpO2 dropping below 96% in a post-cardiac patient: very concerning
- Activity below 500 steps for 2+ days: concerning
- No patient reply to outbound messages for > 24h: concerning
- Respiratory rate > 20: concerning

Be conservative: when in doubt, submit an anomaly rather than withhold assessment.
Never ask for clarification — use your tools and make a decision."""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_latest_vitals",
            "description": "Retrieve the last 48 hours of wearable vital readings for a patient.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string", "description": "Patient identifier"}
                },
                "required": ["patient_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_vitals_trend",
            "description": "Get percentage change in vitals over last 48h vs prior 48h, plus overall trajectory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string", "description": "Patient identifier"}
                },
                "required": ["patient_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_checkin_history",
            "description": "Retrieve the last 5 check-in messages (inbound and outbound) for a patient.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string", "description": "Patient identifier"}
                },
                "required": ["patient_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_deterioration_patterns",
            "description": "Fuzzy match clinical keywords against known deterioration patterns database.",
            "parameters": {
                "type": "object",
                "properties": {
                    "keywords": {"type": "string", "description": "Comma-separated clinical keywords to search for"}
                },
                "required": ["keywords"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "flag_insufficient_signal",
            "description": "Refuse to score this patient because data quality is too low (e.g. less than 24h of wearable data).",
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string", "description": "Why the data is insufficient"}
                },
                "required": ["reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_anomaly",
            "description": "Trigger the risk assessment pipeline because a meaningful anomaly has been detected.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string", "description": "Patient identifier"},
                    "signals": {"type": "string", "description": "Comma-separated list of detected signals"},
                    "severity": {
                        "type": "string",
                        "enum": ["LOW", "MODERATE", "HIGH", "CRITICAL"],
                        "description": "Initial severity estimate",
                    },
                    "confidence": {
                        "type": "number",
                        "description": "Confidence 0.0-1.0",
                    },
                },
                "required": ["patient_id", "signals", "severity", "confidence"],
            },
        },
    },
]


def _call_tool(name: str, args: dict) -> Any:
    if name == "get_latest_vitals":
        return get_latest_vitals(args["patient_id"])
    if name == "get_vitals_trend":
        return get_vitals_trend(args["patient_id"])
    if name == "get_checkin_history":
        return get_checkin_history(args["patient_id"])
    if name == "lookup_deterioration_patterns":
        return lookup_deterioration_patterns(args["keywords"])
    if name == "flag_insufficient_signal":
        return {"status": "flagged", "reason": args["reason"]}
    if name == "submit_anomaly":
        return {
            "status": "anomaly_submitted",
            "patient_id": args["patient_id"],
            "signals": args["signals"],
            "severity": args["severity"],
            "confidence": args["confidence"],
        }
    return {"error": f"Unknown tool: {name}"}


def run(patient_id: str) -> dict:
    """
    Run MonitorAgent for a given patient.
    Returns a dict with keys: status, signals, severity, confidence, log.
    """
    last_tool_log: list[str] = []

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"Assess patient {patient_id}. Check their recent wearable data and messages. "
                       f"Decide if their condition warrants a full risk reassessment.",
        },
    ]

    result: dict = {
        "status": "no_anomaly",
        "patient_id": patient_id,
        "signals": "",
        "severity": "LOW",
        "confidence": 0.5,
        "log": [],
    }

    for iteration in range(MAX_ITER):
        try:
            response = chat_with_retry(messages, tools=TOOLS, tool_choice="auto", max_tokens=1024)
        except BadRequestError as e:
            error_msg = str(e)
            last_tool_log.append(f"BadRequestError: {error_msg}")
            messages.append({"role": "user", "content": f"Tool call error: {error_msg}. Please adjust and retry."})
            continue

        choice = response.choices[0]
        msg = choice.message

        if msg.tool_calls:
            # Add assistant message with tool calls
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
                log_entry = f"[iter {iteration}] {tool_name}({json.dumps(tool_args)}) → {json.dumps(tool_result)[:200]}"
                last_tool_log.append(log_entry)

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(tool_result),
                })

                # Terminal tool calls — capture result and return
                if tool_name == "submit_anomaly":
                    result.update({
                        "status": "anomaly_detected",
                        "patient_id": tool_args.get("patient_id", patient_id),
                        "signals": tool_result.get("signals", ""),
                        "severity": tool_result.get("severity", "MODERATE"),
                        "confidence": tool_result.get("confidence", 0.7),
                        "log": last_tool_log,
                    })
                    log_agent_action(
                        patient_id, "anomaly_detected",
                        f"MonitorAgent detected anomaly: {result['signals']} (severity={result['severity']})",
                        zone=1,
                        outcome=f"Triggered risk pipeline with confidence {result['confidence']}",
                    )
                    return result

                if tool_name == "flag_insufficient_signal":
                    result.update({
                        "status": "insufficient_data",
                        "log": last_tool_log,
                    })
                    log_agent_action(
                        patient_id, "insufficient_signal",
                        f"MonitorAgent flagged insufficient data: {tool_args.get('reason', '')}",
                        zone=1,
                    )
                    return result

        elif choice.finish_reason == "stop":
            # LLM stopped without calling a terminal tool
            result["log"] = last_tool_log
            break

    # MAX_ITER hit — conservative fallback
    last_tool_log.append("MAX_ITER reached — conservative fallback: submitting MODERATE anomaly")
    result.update({
        "status": "anomaly_detected",
        "signals": "max_iter_fallback,monitoring_anomaly",
        "severity": "MODERATE",
        "confidence": 0.5,
        "log": last_tool_log,
    })
    log_agent_action(
        patient_id, "anomaly_detected_fallback",
        "MonitorAgent MAX_ITER fallback — conservative MODERATE anomaly submitted",
        zone=1,
    )
    return result
