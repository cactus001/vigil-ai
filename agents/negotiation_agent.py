"""
NegotiationAgent — multi-turn SMS conversation with the patient.
Goal: Gather clinical information via SMS and update risk assessment.

This agent uses LangGraph interrupt() for true async suspension between SMS turns.
The run() function executes ONE turn; the orchestrator resumes it with patient replies.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

from groq import BadRequestError
from utils.groq_client import chat_with_retry

from db.tools import (
    log_message,
    lookup_deterioration_patterns,
    save_risk_assessment,
    log_agent_action,
)

MAX_ITER = 15
MAX_EXCHANGES = 3

EMERGENCY_KEYWORDS = [
    "chest pain", "chest pressure", "can't breathe", "cannot breathe",
    "heart attack", "dying", "call 911", "stroke", "suicide",
    "can't catch my breath", "severe pain", "crushing pain",
]

SYSTEM_PROMPT = """You are the Vigil clinical SMS agent. You speak directly with patients who have recently been discharged from hospital.

Your GOAL is to gather clinical information via SMS, interpret responses clinically, and update the risk assessment.

Tone: Warm, calm, reassuring. NEVER alarming or clinical-sounding. Short SMS-style messages (1-3 sentences max).

Rules:
1. Send your first message based on the concerning vital signals — focus on the most alarming metric.
2. After receiving a reply, decide: ask one targeted follow-up OR conclude if you have enough information.
3. Maximum 3 back-and-forth exchanges before concluding.
4. If the patient mentions chest pain, breathing difficulty, or emergency keywords → immediately escalate to CRITICAL and submit without waiting.
5. Always conclude with submit_negotiation_result.
6. Do not overwhelm the patient — one question at a time.

Available signals context will be provided. Start with the most clinically relevant concern."""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "send_sms",
            "description": "Send an SMS message to the patient. After calling this, execution will pause until the patient replies.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string"},
                    "message": {"type": "string", "description": "The SMS message text to send (keep to 1-3 sentences)"},
                },
                "required": ["patient_id", "message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_latest_patient_reply",
            "description": "Get the most recent inbound SMS from the patient.",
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
            "description": "Clinically interpret patient's words against known deterioration patterns.",
            "parameters": {
                "type": "object",
                "properties": {
                    "keywords": {"type": "string", "description": "Key words from patient's message"}
                },
                "required": ["keywords"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_risk_assessment",
            "description": "Update the patient's risk level mid-conversation based on what you've learned.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string"},
                    "new_risk_level": {
                        "type": "string",
                        "enum": ["LOW", "MODERATE", "HIGH", "CRITICAL"],
                    },
                    "reasoning": {"type": "string"},
                },
                "required": ["patient_id", "new_risk_level", "reasoning"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_negotiation_result",
            "description": "End the conversation and submit the final clinical assessment.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string"},
                    "final_risk": {
                        "type": "string",
                        "enum": ["LOW", "MODERATE", "HIGH", "CRITICAL"],
                    },
                    "summary": {"type": "string", "description": "Clinical summary of conversation findings"},
                    "recommended_action": {"type": "string", "description": "What should happen next"},
                },
                "required": ["patient_id", "final_risk", "summary", "recommended_action"],
            },
        },
    },
]


def _check_emergency(text: str) -> bool:
    t = text.lower()
    return any(kw in t for kw in EMERGENCY_KEYWORDS)


def _call_tool(name: str, args: dict, patient_id: str) -> Any:
    from db.tools import get_latest_patient_reply as db_get_reply
    if name == "send_sms":
        log_message(args["patient_id"], "outbound", args["message"], agent_generated=True)
        log_agent_action(
            args["patient_id"], "sms_sent",
            f"NegotiationAgent sent SMS: {args['message'][:80]}",
            zone=2,
        )
        return {"status": "sent", "message": args["message"]}
    if name == "get_latest_patient_reply":
        return db_get_reply(args["patient_id"]) or {"message_text": None}
    if name == "lookup_deterioration_patterns":
        return lookup_deterioration_patterns(args["keywords"])
    if name == "update_risk_assessment":
        save_risk_assessment(
            patient_id=args["patient_id"],
            risk_level=args["new_risk_level"],
            confidence=0.75,
            reasoning=args["reasoning"],
            signals_used="negotiation_conversation",
            agent_action_taken="NegotiationAgent mid-conversation update",
        )
        log_agent_action(
            args["patient_id"], "risk_updated_mid_conversation",
            f"Risk updated to {args['new_risk_level']}: {args['reasoning'][:80]}",
            zone=2,
        )
        return {"status": "updated", "new_risk_level": args["new_risk_level"]}
    if name == "submit_negotiation_result":
        save_risk_assessment(
            patient_id=args["patient_id"],
            risk_level=args["final_risk"],
            confidence=0.85,
            reasoning=args["summary"],
            signals_used="sms_conversation",
            agent_action_taken=args.get("recommended_action", ""),
        )
        log_agent_action(
            args["patient_id"], "negotiation_completed",
            f"NegotiationAgent concluded: {args['final_risk']} — {args['summary'][:80]}",
            zone=2,
            outcome=args.get("recommended_action", ""),
        )
        return {"status": "submitted", **args}
    return {"error": f"Unknown tool: {name}"}


class NegotiationAgent:
    """
    Stateful agent that supports multi-turn SMS via LangGraph interrupt().
    Call start() for the first turn, then resume(patient_reply) for each subsequent reply.
    """

    def __init__(self, patient_id: str, risk_assessment: dict, patient_name: str | None = None):
        self.patient_id = patient_id
        self.risk_assessment = risk_assessment
        self.last_tool_log: list[str] = []
        self.exchange_count = 0
        self.final_result: dict | None = None
        self.pending_sms: str | None = None  # last SMS we sent, waiting for reply

        name_line = f"Patient name: {patient_name}\n" if patient_name else ""
        self.messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Patient ID: {patient_id}\n"
                    f"{name_line}"
                    f"Risk assessment: {json.dumps(risk_assessment)}\n\n"
                    f"Start the SMS conversation. Address the patient by their first name. "
                    f"Send your first message focused on the most concerning signal."
                ),
            },
        ]

    def _run_turn(self) -> dict:
        """Run one agent turn until it calls send_sms (interrupt point) or submits result."""
        for iteration in range(MAX_ITER):
            try:
                response = chat_with_retry(self.messages, tools=TOOLS, tool_choice="auto", max_tokens=512)
            except BadRequestError as e:
                error_msg = str(e)
                self.last_tool_log.append(f"BadRequestError: {error_msg}")
                self.messages.append({"role": "user", "content": f"Error: {error_msg}. Please adjust and retry."})
                continue

            choice = response.choices[0]
            msg = choice.message

            if msg.tool_calls:
                self.messages.append({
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

                    tool_result = _call_tool(tool_name, tool_args, self.patient_id)
                    log_entry = f"[{tool_name}] {json.dumps(tool_args)[:100]} → {json.dumps(tool_result)[:150]}"
                    self.last_tool_log.append(log_entry)

                    self.messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(tool_result),
                    })

                    if tool_name == "send_sms":
                        self.pending_sms = tool_args.get("message", "")
                        self.exchange_count += 1
                        # Interrupt — return PENDING so orchestrator knows to wait for reply
                        return {
                            "status": "awaiting_reply",
                            "patient_id": self.patient_id,
                            "sent_message": self.pending_sms,
                            "exchange_count": self.exchange_count,
                            "log": self.last_tool_log,
                        }

                    if tool_name == "submit_negotiation_result":
                        final_risk = tool_args.get("final_risk", "HIGH")
                        self.final_result = {
                            "status": "completed",
                            "patient_id": self.patient_id,
                            "final_risk": final_risk,
                            "summary": tool_args.get("summary", ""),
                            "recommended_action": tool_args.get("recommended_action", ""),
                            "log": self.last_tool_log,
                        }
                        return self.final_result

                    if tool_name == "update_risk_assessment":
                        new_risk = tool_args.get("new_risk_level", "HIGH")
                        if new_risk == "CRITICAL":
                            # Auto-submit for CRITICAL escalation
                            self.messages.append({
                                "role": "user",
                                "content": "Risk is now CRITICAL. Immediately call submit_negotiation_result with CRITICAL risk.",
                            })

            elif choice.finish_reason == "stop":
                break

        # Fallback if exhausted without submitting
        self.final_result = {
            "status": "completed",
            "patient_id": self.patient_id,
            "final_risk": "HIGH",
            "summary": "NegotiationAgent MAX_ITER — conservative HIGH",
            "recommended_action": "escalate_to_coordinator",
            "log": self.last_tool_log,
        }
        return self.final_result

    def start(self) -> dict:
        """Start the conversation — runs until first send_sms (interrupt point)."""
        return self._run_turn()

    def resume(self, patient_reply: str) -> dict:
        """Resume after patient reply. Returns awaiting_reply or completed."""
        if _check_emergency(patient_reply):
            # Hardcoded emergency escalation — bypass LLM
            log_message(self.patient_id, "inbound", patient_reply, agent_generated=False)
            save_risk_assessment(
                patient_id=self.patient_id,
                risk_level="CRITICAL",
                confidence=0.99,
                reasoning=f"Patient reported emergency: '{patient_reply}'",
                signals_used="emergency_keywords",
                agent_action_taken="Immediate CRITICAL escalation",
            )
            log_agent_action(
                self.patient_id, "emergency_escalation",
                f"Emergency keywords detected in patient message: {patient_reply[:80]}",
                zone=4,
                outcome="CRITICAL escalation triggered",
            )
            self.final_result = {
                "status": "completed",
                "patient_id": self.patient_id,
                "final_risk": "CRITICAL",
                "summary": f"Patient reported emergency symptoms: {patient_reply}",
                "recommended_action": "emergency_escalation",
                "log": self.last_tool_log,
            }
            return self.final_result

        # Log patient reply and add to conversation
        log_message(self.patient_id, "inbound", patient_reply, agent_generated=False)
        self.messages.append({
            "role": "user",
            "content": f"Patient replied: '{patient_reply}'. Now decide: ask a follow-up OR conclude with submit_negotiation_result. You have had {self.exchange_count}/{MAX_EXCHANGES} exchanges.",
        })

        # Force conclusion if max exchanges reached
        if self.exchange_count >= MAX_EXCHANGES:
            self.messages.append({
                "role": "user",
                "content": "You have reached the maximum number of exchanges. You MUST call submit_negotiation_result now.",
            })

        return self._run_turn()


def run_single_turn(patient_id: str, risk_assessment: dict, patient_reply: str | None = None) -> dict:
    """
    Convenience function for when the orchestrator handles state externally.
    If patient_reply is None, starts conversation. Otherwise resumes.
    """
    agent = NegotiationAgent(patient_id, risk_assessment)
    if patient_reply is None:
        return agent.start()
    return agent.resume(patient_reply)
