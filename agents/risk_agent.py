"""
RiskAgent — produces a confident risk score with clinical reasoning.
Goal: Score the patient's risk level given current signals and history.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

from groq import BadRequestError
from utils.groq_client import chat_with_retry

from db.tools import (
    get_patient_profile,
    get_vitals_trend,
    get_prior_risk_assessments,
    lookup_deterioration_patterns,
    save_risk_assessment,
    log_agent_action,
)

MAX_ITER = 10

RISK_ORDER = ["LOW", "MODERATE", "HIGH", "CRITICAL"]

SYSTEM_PROMPT = """You are RiskAgent, a clinical risk scoring AI in the Vigil post-discharge monitoring system.

Your GOAL is to produce a confident, well-reasoned risk score for a specific patient given their current signals.

Risk levels (lowest to highest): LOW → MODERATE → HIGH → CRITICAL

Risk scoring principles:
- If prior assessments show an ESCALATING trajectory (e.g. LOW → MODERATE → HIGH), weight that trajectory heavily — the next level is likely.
- Post-cardiac surgery patients have elevated baseline risk — lean HIGH over MODERATE when uncertain.
- Wearable data showing multi-metric decline (HR up + SpO2 down + activity near zero) is HIGH.
- Patient non-response to check-ins for > 24h raises risk by one level.
- Always call submit_risk_score as your final action — never stop without it.

CRITICAL is reserved for confirmed immediate medical emergencies ONLY:
- Patient explicitly reports chest pain, can't breathe, heart attack, stroke, or calls for 911
- Vital signs at dangerous absolute thresholds (HR > 140, SpO2 < 88%)
- Do NOT score CRITICAL based on fatigue, shortness of breath on exertion, or poor sleep alone — those are HIGH.

Conservative fallback: if you run out of iterations, default to HIGH."""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_patient_profile",
            "description": "Get patient demographics, diagnosis, and discharge information.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string"}
                },
                "required": ["patient_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_vitals_trend",
            "description": "Get percentage change in vitals over last 48h vs prior 48h.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string"}
                },
                "required": ["patient_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_prior_risk_assessments",
            "description": "Get last 3 risk assessments to detect escalating trajectory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string"}
                },
                "required": ["patient_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_deterioration_patterns",
            "description": "Match clinical keywords against known deterioration patterns.",
            "parameters": {
                "type": "object",
                "properties": {
                    "keywords": {"type": "string", "description": "Comma-separated clinical keywords"}
                },
                "required": ["keywords"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_risk_score",
            "description": "Finalize and save the risk assessment. Call this as your last action.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string"},
                    "risk_level": {
                        "type": "string",
                        "enum": ["LOW", "MODERATE", "HIGH", "CRITICAL"],
                    },
                    "confidence": {"type": "number", "description": "0.0-1.0"},
                    "reasoning": {"type": "string", "description": "Clinical reasoning for this score"},
                    "signals_used": {"type": "string", "description": "Comma-separated list of signals that drove this score"},
                },
                "required": ["patient_id", "risk_level", "confidence", "reasoning", "signals_used"],
            },
        },
    },
]


def _call_tool(name: str, args: dict) -> Any:
    if name == "get_patient_profile":
        return get_patient_profile(args["patient_id"])
    if name == "get_vitals_trend":
        return get_vitals_trend(args["patient_id"])
    if name == "get_prior_risk_assessments":
        return get_prior_risk_assessments(args["patient_id"])
    if name == "lookup_deterioration_patterns":
        return lookup_deterioration_patterns(args["keywords"])
    if name == "submit_risk_score":
        save_risk_assessment(
            patient_id=args["patient_id"],
            risk_level=args["risk_level"],
            confidence=args["confidence"],
            reasoning=args["reasoning"],
            signals_used=args["signals_used"],
            agent_action_taken="RiskAgent scored",
        )
        return {"status": "risk_score_saved", **args}
    return {"error": f"Unknown tool: {name}"}


def run(patient_id: str, signals: dict) -> dict:
    """
    Run RiskAgent for a patient given monitor signals.
    Returns: {patient_id, risk_level, confidence, reasoning, signals_used, log}
    """
    last_tool_log: list[str] = []

    signals_summary = json.dumps(signals)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Score the risk for patient {patient_id}.\n"
                f"MonitorAgent detected these signals: {signals_summary}\n\n"
                f"Use your tools to gather additional clinical context, then submit_risk_score."
            ),
        },
    ]

    result: dict = {
        "patient_id": patient_id,
        "risk_level": "HIGH",
        "confidence": 0.6,
        "reasoning": "Conservative fallback",
        "signals_used": "",
        "log": [],
    }

    for iteration in range(MAX_ITER):
        try:
            response = chat_with_retry(messages, tools=TOOLS, tool_choice="auto", max_tokens=1024)
        except BadRequestError as e:
            error_msg = str(e)
            last_tool_log.append(f"BadRequestError: {error_msg}")
            messages.append({"role": "user", "content": f"Error: {error_msg}. Please adjust and retry."})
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
                log_entry = f"[iter {iteration}] {tool_name}({json.dumps(tool_args)}) → {json.dumps(tool_result)[:300]}"
                last_tool_log.append(log_entry)

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(tool_result),
                })

                if tool_name == "submit_risk_score":
                    risk_level = tool_args.get("risk_level", "HIGH")
                    confidence = float(tool_args.get("confidence", 0.6))

                    # If confidence low, bump risk one level up
                    if confidence < 0.70 and risk_level != "CRITICAL":
                        idx = RISK_ORDER.index(risk_level)
                        risk_level = RISK_ORDER[min(idx + 1, len(RISK_ORDER) - 1)]
                        tool_args["risk_level"] = risk_level
                        last_tool_log.append(f"Low confidence ({confidence}) — bumped risk to {risk_level}")

                    result.update({
                        "patient_id": tool_args.get("patient_id", patient_id),
                        "risk_level": risk_level,
                        "confidence": confidence,
                        "reasoning": tool_args.get("reasoning", ""),
                        "signals_used": tool_args.get("signals_used", ""),
                        "log": last_tool_log,
                    })
                    log_agent_action(
                        patient_id, "risk_scored",
                        f"RiskAgent scored {risk_level} (confidence={confidence:.2f}): {result['reasoning'][:100]}",
                        zone=1,
                        outcome=f"Risk={risk_level}, Confidence={confidence:.2f}",
                    )
                    return result

        elif choice.finish_reason == "stop":
            result["log"] = last_tool_log
            break

    # MAX_ITER fallback — default HIGH
    last_tool_log.append("MAX_ITER reached — conservative HIGH fallback")
    save_risk_assessment(
        patient_id=patient_id,
        risk_level="HIGH",
        confidence=0.5,
        reasoning="RiskAgent MAX_ITER fallback — conservative HIGH assigned",
        signals_used="max_iter_fallback",
        agent_action_taken="Conservative fallback",
    )
    result.update({
        "risk_level": "HIGH",
        "confidence": 0.5,
        "reasoning": "MAX_ITER fallback",
        "log": last_tool_log,
    })
    log_agent_action(
        patient_id, "risk_scored_fallback",
        "RiskAgent MAX_ITER — defaulted to HIGH",
        zone=1,
    )
    return result
