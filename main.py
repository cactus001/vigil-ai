"""
Vigil FastAPI server.
"""
from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

from db.database import init_db
from db.tools import (
    get_all_patients,
    get_patient_profile,
    get_all_vitals,
    get_checkin_history,
    get_agent_actions,
    get_latest_risk_assessment,
    get_prior_risk_assessments,
    log_message,
    log_agent_action,
    save_risk_assessment,
)
from agents.negotiation_agent import EMERGENCY_KEYWORDS as _EMERGENCY_KWS

def _is_emergency(text: str) -> bool:
    t = text.lower()
    return any(kw in t for kw in _EMERGENCY_KWS)
import agents.orchestrator as orchestrator
import agents.monitor_agent as monitor_agent


# ── WebSocket connection manager ──────────────────────────────────────────────
class ConnectionManager:
    def __init__(self):
        self.active: dict[str, list[WebSocket]] = {}

    async def connect(self, patient_id: str, ws: WebSocket):
        await ws.accept()
        self.active.setdefault(patient_id, []).append(ws)

    def disconnect(self, patient_id: str, ws: WebSocket):
        if patient_id in self.active:
            self.active[patient_id].discard(ws) if hasattr(self.active[patient_id], 'discard') else None
            try:
                self.active[patient_id].remove(ws)
            except ValueError:
                pass

    async def broadcast(self, patient_id: str, data: dict):
        dead = []
        for ws in self.active.get(patient_id, []):
            try:
                await ws.send_json(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(patient_id, ws)


manager = ConnectionManager()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Vigil — Post-Discharge Watchdog", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Pydantic models ───────────────────────────────────────────────────────────

class ReplyPayload(BaseModel):
    message: str
    thread_id: Optional[str] = None


class ApprovalPayload(BaseModel):
    decision: str  # "approved" | "modified" | "override"
    coordinator_id: Optional[str] = "dashboard"
    notes: Optional[str] = ""
    modified_action: Optional[dict] = None
    thread_id: Optional[str] = None


# ── Helpers ────────────────────────────────────────────────────────────────────

def _enrich_patient(p: dict) -> dict:
    latest_risk = get_latest_risk_assessment(p["id"])
    return {**p, "latest_risk": latest_risk}


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/patients")
def list_patients():
    patients = get_all_patients()
    return [_enrich_patient(p) for p in patients]


@app.get("/patients/{patient_id}")
def get_patient(patient_id: str):
    profile = get_patient_profile(patient_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Patient not found")

    vitals = get_all_vitals(patient_id, days=7)
    messages = get_checkin_history(patient_id, limit=20)
    actions = get_agent_actions(patient_id, limit=30)
    risk_history = get_prior_risk_assessments(patient_id, limit=5)
    latest_risk = get_latest_risk_assessment(patient_id)

    return {
        **profile,
        "vitals": vitals,
        "messages": messages,
        "agent_actions": actions,
        "risk_history": risk_history,
        "latest_risk": latest_risk,
    }


@app.get("/patients/{patient_id}/vitals")
def get_vitals(patient_id: str, days: int = 7):
    return get_all_vitals(patient_id, days=days)


@app.get("/thread/{thread_id}/state")
def thread_state(thread_id: str):
    """Debug: check if a LangGraph thread has an active interrupt."""
    return orchestrator.get_thread_state(thread_id)


@app.post("/patients/{patient_id}/run_monitor")
async def run_monitor(patient_id: str):
    """Manually trigger MonitorAgent for a patient — returns immediately, runs in background."""
    profile = get_patient_profile(patient_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Patient not found")

    thread_id = f"thread_{patient_id}_{int(datetime.utcnow().timestamp())}"
    patient_name = profile.get("name")

    async def _run_pipeline():
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None, lambda: orchestrator.run(patient_id, signals={}, thread_id=thread_id, patient_name=patient_name)
        )
        await manager.broadcast(patient_id, {
            "type": "pipeline_update",
            "patient_id": patient_id,
            "thread_id": thread_id,
            "status": result.get("status"),
        })

    asyncio.create_task(_run_pipeline())
    return {"thread_id": thread_id, "status": "started"}


@app.post("/patients/{patient_id}/reply")
async def submit_reply(patient_id: str, payload: ReplyPayload):
    """Submit patient SMS reply — logs immediately, runs pipeline in background."""
    profile = get_patient_profile(patient_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Patient not found")

    # Log immediately so the message shows in the feed right away
    log_message(patient_id, "inbound", payload.message, agent_generated=False)

    thread_id = payload.thread_id or f"thread_{patient_id}"

    # Emergency fast-path — no LLM needed, respond in milliseconds
    if _is_emergency(payload.message):
        first_name = (profile.get("name") or "").split()[0] or "there"
        emergency_sms = (
            f"I can see you're experiencing serious symptoms, {first_name}. "
            "Please call 911 or go to your nearest emergency room immediately. "
            "I'm alerting your care team right now."
        )
        log_message(patient_id, "outbound", emergency_sms, agent_generated=True)
        save_risk_assessment(
            patient_id=patient_id,
            risk_level="CRITICAL",
            confidence=0.99,
            reasoning=f"Patient reported emergency symptoms: '{payload.message[:100]}'",
            signals_used="emergency_keywords",
            agent_action_taken="Immediate CRITICAL escalation — emergency response sent",
        )
        log_agent_action(
            patient_id, "emergency_escalation",
            f"Emergency keywords detected: {payload.message[:80]}",
            zone=4,
            outcome="CRITICAL escalation triggered",
        )
        await manager.broadcast(patient_id, {
            "type": "pipeline_update",
            "patient_id": patient_id,
            "thread_id": thread_id,
            "status": "emergency_escalated",
        })
        return {"status": "emergency_escalated", "thread_id": thread_id}

    # Broadcast that the message was received (frontend refreshes feed)
    await manager.broadcast(patient_id, {
        "type": "patient_reply_received",
        "patient_id": patient_id,
        "message": payload.message,
    })

    # Run pipeline in background — don't block the response
    async def _run_pipeline():
        loop = asyncio.get_event_loop()
        pipeline_state = orchestrator.get_thread_state(thread_id)
        has_interrupt = bool(pipeline_state.get("has_interrupt"))
        patient_name = profile.get("name")
        if has_interrupt:
            result = await loop.run_in_executor(None, lambda: orchestrator.resume_negotiation(payload.message, thread_id))
        else:
            result = await loop.run_in_executor(None, lambda: orchestrator.run(patient_id, signals={}, thread_id=thread_id, patient_name=patient_name))
        await manager.broadcast(patient_id, {
            "type": "pipeline_update",
            "patient_id": patient_id,
            "thread_id": thread_id,
            "status": result.get("status"),
        })

    asyncio.create_task(_run_pipeline())

    return {"status": "message_logged", "thread_id": thread_id}


@app.post("/patients/{patient_id}/approve")
async def approve_action(patient_id: str, payload: ApprovalPayload):
    """Coordinator approves/modifies/overrides a Zone 3 pending action."""
    profile = get_patient_profile(patient_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Patient not found")

    thread_id = payload.thread_id or f"thread_{patient_id}"
    coordinator_decision = {
        "decision": payload.decision,
        "coordinator_id": payload.coordinator_id,
        "notes": payload.notes,
        "modified_action": payload.modified_action,
        "timestamp": datetime.utcnow().isoformat(),
    }

    loop = asyncio.get_event_loop()

    def _resume():
        return orchestrator.resume_decision(coordinator_decision, thread_id)

    result = await loop.run_in_executor(None, _resume)

    await manager.broadcast(patient_id, {
        "type": "coordinator_decision",
        "patient_id": patient_id,
        "decision": payload.decision,
        "pipeline_status": result.get("status"),
    })

    return result


@app.websocket("/ws/{patient_id}")
async def websocket_endpoint(websocket: WebSocket, patient_id: str):
    await manager.connect(patient_id, websocket)
    try:
        while True:
            # Keep alive — client can send pings
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        manager.disconnect(patient_id, websocket)


@app.get("/health")
def health():
    return {"status": "ok", "timestamp": datetime.utcnow().isoformat()}
