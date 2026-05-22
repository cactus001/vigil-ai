# Vigil — Technical Documentation

## What It Is

Vigil is a B2B SaaS system that monitors patients after hospital discharge and alerts care coordinators before the patient deteriorates enough to be readmitted. It runs automatically in the background: wearable data streams in, an LLM pipeline interprets clinical signals, sends SMS check-ins to the patient, and decides what action to take — from a routine log to an emergency escalation — with different levels of human oversight depending on severity.

---

## System Architecture

```
Wearable data / Patient SMS replies
         │
         ▼
   FastAPI (main.py)          ─── REST + WebSocket API
         │
         ▼
   LangGraph Orchestrator     ─── stateful pipeline w/ checkpointing
         │
    ┌────┴────────────────────────────────────┐
    ▼         ▼              ▼               ▼
MonitorAgent  RiskAgent  NegotiationAgent  DecisionAgent
    │         │              │               │
    └─────────┴──────────────┴───────────────┘
                      │
                SQLite (db/vigil.db)
                      │
            React + Tailwind Frontend
              (Vite, served via Vercel)
```

**Stack:**

| Layer | Technology |
|---|---|
| LLM (primary) | Groq `llama-3.3-70b-versatile` |
| LLM (rate-limit fallback) | Groq `llama-3.1-8b-instant` |
| Orchestration | LangGraph `StateGraph` + `MemorySaver` |
| Database | SQLite with WAL mode |
| API | FastAPI with WebSocket support |
| Frontend | React 18, Tailwind v4, Vite, Recharts |
| Backend hosting | Render (with persistent disk for SQLite) |
| Frontend hosting | Vercel |

---

## Project Structure

```
vigil-ai/
├── main.py                  # FastAPI server
├── render.yaml              # Render deployment config (persistent disk)
├── requirements.txt
├── .env.example             # Backend env var template
├── agents/
│   ├── orchestrator.py      # LangGraph StateGraph pipeline
│   ├── monitor_agent.py     # Wearable + check-in signal monitor
│   ├── risk_agent.py        # Clinical risk scoring
│   ├── negotiation_agent.py # Multi-turn SMS conversation with patient
│   └── decision_agent.py    # Action decision + execution
├── db/
│   ├── database.py          # Schema, seeding, init
│   └── tools.py             # All DB query functions
├── utils/
│   ├── groq_client.py       # Shared retry wrapper with model fallback
│   └── simulator.py         # Demo scenario runner + vitals generator
├── frontend/
│   ├── vite.config.js       # Vite + Tailwind v4 plugin + dev proxy
│   ├── package.json
│   ├── .env.example         # VITE_API_URL / VITE_WS_URL for production
│   └── src/
│       ├── main.jsx
│       ├── index.css        # Tailwind v4 import
│       └── VigilDashboard.jsx  # Single-file React app (~1100 lines)
└── tests/
    ├── test_agents.py
    └── test_pipeline.py
```

---

## Database Schema

9 tables in `db/vigil.db`:

| Table | Purpose |
|---|---|
| `patients` | Demographics, diagnosis, discharge date, contact info |
| `wearable_vitals` | Time-series HR, SpO2, steps, sleep score, respiratory rate |
| `checkin_messages` | All SMS in/out between Vigil and patients |
| `risk_assessments` | Risk scores with confidence, reasoning, signals used |
| `agent_actions` | Full audit log — every agent action with zone, outcome, approver |
| `deterioration_patterns` | 20 clinical keyword patterns for fuzzy matching |
| `appointments` | Available appointment slots by specialty and urgency |
| `patient_memory` | Key-value store for per-patient persistent agent memory |
| `facilities` | Referral facilities for emergency escalation |

Seed data (`_seed()` in `database.py`): 6 patients, James Whitfield (`pt_001`) has 7 days of synthetic deteriorating vitals (HR 76→94 bpm, SpO2 98→95%, steps 3,200→210/day), seeded SMS history, and seeded agent_actions so the Activity feed is populated on a fresh DB.

**Deterioration pattern thresholds:** `shortness of breath` / `dyspnea` is seeded as **HIGH** (not CRITICAL). CRITICAL patterns are limited to confirmed emergency indicators: chest pain, crushing pain, can't breathe, heart attack, stroke.

---

## Autonomy Zones

The most important architectural decision — **hardcoded in Python, not in any LLM prompt:**

| Zone | Actions | Oversight |
|---|---|---|
| 1 | `send_checkin_reminder`, `log_observation`, `update_risk_score` | Fully autonomous |
| 2 | `send_concerned_followup`, `flag_on_dashboard`, `suggest_action_to_coordinator` | Advisory — LLM acts, human informed |
| 3 | `book_telehealth`, `escalate_to_coordinator`, `contact_family` | Supervised — LangGraph `interrupt()`, coordinator must approve via dashboard |
| 4 | `emergency_escalation` | Hardcoded Python bypass — LLM never called |

Zone 4 is triggered in two places:

**1. At the API level (fastest path — milliseconds, before any pipeline starts):**
```python
# main.py — /patients/{id}/reply endpoint
EMERGENCY_KEYWORDS = ["chest pain", "can't breathe", "heart attack", ...]

if _is_emergency(payload.message):
    log_message(patient_id, "outbound", "Please call 911 immediately...")
    save_risk_assessment(..., risk_level="CRITICAL")
    log_agent_action(..., zone=4)
    return {"status": "emergency_escalated"}  # LLM never starts
```

**2. Inside NegotiationAgent.resume() (mid-conversation):**
```python
# negotiation_agent.py
if _check_emergency(patient_reply):
    # LLM bypassed, hardcoded CRITICAL escalation logged
    return { final_risk: "CRITICAL", recommended_action: "emergency_escalation" }
```

**3. In DecisionAgent (after pipeline completes):**
```python
# decision_agent.py — runs BEFORE any LLM call
if _check_zone4_keywords(patient_messages) or risk_level == "CRITICAL":
    return emergency_escalation_result  # LLM never invoked
```

---

## The Four Agents

### 1. MonitorAgent — `agents/monitor_agent.py`

**Role:** Reads wearable data and SMS history, decides whether the patient's condition warrants a full risk reassessment.

**How it works:** ReAct loop — calls tools iteratively until it reaches a terminal tool call.

```
LLM → get_latest_vitals → LLM → get_vitals_trend → LLM → lookup_deterioration_patterns → LLM → submit_anomaly
```

**Tools available:**

| Tool | Purpose |
|---|---|
| `get_latest_vitals` | Last 48h of wearable readings |
| `get_vitals_trend` | % change vs prior 48h window |
| `get_checkin_history` | Last 5 inbound/outbound SMS |
| `lookup_deterioration_patterns` | Fuzzy match against 20 clinical patterns |
| `submit_anomaly` | Terminal — triggers risk pipeline |
| `flag_insufficient_signal` | Terminal — insufficient data, no action |

**Clinical thresholds in system prompt:**
- HR trending up > 10% over 48h → concerning
- SpO2 < 96% in post-cardiac patient → very concerning
- Activity < 500 steps for 2+ days → concerning
- No patient reply to outbound SMS > 24h → concerning
- Respiratory rate > 20 → concerning

**Fallback:** If `MAX_ITER=10` is hit without a terminal call, conservatively submits a MODERATE anomaly.

**Output:** `{ status, signals, severity: LOW|MODERATE|HIGH|CRITICAL, confidence }`

---

### 2. RiskAgent — `agents/risk_agent.py`

**Role:** Takes MonitorAgent's anomaly signals and produces a calibrated clinical risk score with reasoning.

**How it works:** Same ReAct loop. Looks at patient profile, vitals trend, prior risk scores, and deterioration patterns, then calls `submit_risk_score`.

**Tools available:**

| Tool | Purpose |
|---|---|
| `get_patient_profile` | Age, diagnosis, comorbidities |
| `get_vitals_trend` | Directional trend data |
| `get_prior_risk_assessments` | Historical risk scores |
| `lookup_deterioration_patterns` | Clinical pattern matching |
| `submit_risk_score` | Terminal — final risk assessment |

**CRITICAL threshold:** Reserved strictly for confirmed immediate emergencies — patient reporting chest pain, can't breathe, HR > 140, SpO2 < 88%. Symptoms like fatigue, shortness of breath on exertion, or poor sleep alone are **HIGH**, not CRITICAL. This prevents the RiskAgent from short-circuiting the NegotiationAgent conversation for non-emergency cases.

**Fallback:** If `MAX_ITER` is hit, returns HIGH conservatively (never CRITICAL as a fallback).

**Output:** `{ risk_level: LOW|MODERATE|HIGH|CRITICAL, confidence, reasoning }`

---

### 3. NegotiationAgent — `agents/negotiation_agent.py`

**Role:** Conducts a multi-turn SMS conversation with the patient to gather clinical information and update the risk assessment based on what the patient says.

**How it works:** A stateful class with `start()` and `resume(patient_reply)` methods. Accepts `patient_name` at init so it addresses patients by first name rather than ID.

```python
class NegotiationAgent:
    def __init__(patient_id, risk_assessment, patient_name=None)
    def start() -> { status: "awaiting_reply", sent_message, exchange_count }
    def resume(patient_reply) -> { status: "awaiting_reply" | "completed", final_risk, summary }
```

The LangGraph orchestrator calls `interrupt()` after each `send_sms` tool call, checkpointing the entire pipeline state. When the patient replies via the API, `resume_negotiation()` resumes from exactly that checkpoint. Execution is truly suspended — not polling, not sleeping.

**Emergency bypass in resume():** If the patient reply contains any emergency keyword, the LLM is bypassed entirely. The agent immediately sets `final_risk=CRITICAL` with `confidence=0.99` and logs a Zone 4 action.

**Max exchanges:** 3. After the third exchange, the LLM is forced to call `submit_negotiation_result`.

**Tools available:**

| Tool | Purpose |
|---|---|
| `send_sms` | Send message to patient — triggers interrupt |
| `get_latest_patient_reply` | Read most recent inbound SMS |
| `lookup_deterioration_patterns` | Interpret patient words clinically |
| `update_risk_assessment` | Mid-conversation risk update |
| `submit_negotiation_result` | Terminal — end conversation with final assessment |

**Output:** `{ final_risk, summary, recommended_action }`

---

### 4. DecisionAgent — `agents/decision_agent.py`

**Role:** Takes the final risk score and decides what action to take, then executes it using tools.

**Phase 1 — Hardcoded Python (no LLM):**
```python
if _check_zone4_keywords(patient_messages) or risk_level == "CRITICAL":
    log_agent_action(patient_id, "emergency_escalation", zone=4, ...)
    return { action_type: "emergency_escalation", zone: 4, pending_approval: False }
```

**Phase 2 — LLM ReAct loop (zones 1–3 only):**
The LLM picks an action appropriate to the risk level, calls tools to execute it, and calls `log_action`. When `log_action` records a Zone 3 action, the agent returns with `pending_approval=True` and the orchestrator calls `interrupt()` for coordinator approval.

**Tools available:**

| Tool | Purpose |
|---|---|
| `get_available_appointments` | Find slots by specialty and urgency |
| `book_appointment` | Reserve a slot for the patient |
| `notify_coordinator` | Create a dashboard alert |
| `send_patient_notification` | SMS the patient with outcome or next step |
| `log_action` | Terminal — audit log entry, triggers zone check |

**Output:** `{ action_type, zone: 1-4, pending_approval, booked_appointment }`

---

## Orchestrator — `agents/orchestrator.py`

### Pipeline Topology

```
START
  │
  ▼
monitor_node
  │
  ▼
risk_node ──[risk == CRITICAL]──────────────────────┐
  │                                                  │
  │ [else]                                           │
  ▼                                                  │
negotiation_node                                     │
  │   ▲                                              │
  │   └── interrupt() ◀── patient SMS reply          │
  │                                                  │
  ▼                                                  ▼
decision_node ◀─────────────────────────────────────┘
  │
  └── interrupt() ◀── coordinator approval (zone 3 only)
  │
  ▼
END
```

### State — `VigilState` (TypedDict)

```python
class VigilState(TypedDict):
    patient_id: str
    patient_name: Optional[str]    # Passed to NegotiationAgent for personalised SMS
    signals: dict                  # MonitorAgent output
    risk_assessment: dict          # RiskAgent output
    negotiation_result: dict       # NegotiationAgent output
    decision: dict                 # DecisionAgent output
    conversation_history: list     # All SMS messages
    agent_log: list                # Append-only log across all nodes
    pending_approval: dict         # Zone 3 proposed action awaiting approval
    thread_id: str                 # LangGraph checkpoint key
    _neg_agent_state: dict         # Reserved for future agent state serialisation
```

`MemorySaver` checkpoints this state between `interrupt()` calls (in-process memory — resets on server restart).

### Public API

```python
orchestrator.run(patient_id, signals, thread_id, patient_name)
# Starts a new pipeline. Returns { status: "completed" | "interrupted", thread_id, ... }

orchestrator.resume_negotiation(patient_reply, thread_id)
# Feeds patient SMS into suspended negotiation_node

orchestrator.resume_decision(coordinator_decision, thread_id)
# Feeds coordinator approval/override into suspended decision_node

orchestrator.get_thread_state(thread_id)
# Returns { has_interrupt: bool, interrupt: dict }
# Uses state.next (not state.tasks) — the correct LangGraph field for detecting suspension
```

---

## API — `main.py`

All pipeline-triggering endpoints are **fire-and-forget**: they return immediately and run the pipeline in the background via `asyncio.create_task`. WebSocket broadcasts `pipeline_update` when the pipeline finishes, triggering a feed refresh on the frontend.

| Method | Endpoint | Response | Purpose |
|---|---|---|---|
| GET | `/patients` | immediate | List all patients with latest risk |
| GET | `/patients/{id}` | immediate | Full patient detail (vitals, messages, actions, risk) |
| GET | `/patients/{id}/vitals` | immediate | Vitals time series |
| POST | `/patients/{id}/run_monitor` | immediate | Trigger full agent pipeline in background |
| POST | `/patients/{id}/reply` | immediate | Log patient SMS, resume or start pipeline in background |
| POST | `/patients/{id}/approve` | blocking | Coordinator approves/overrides Zone 3 action |
| GET | `/thread/{id}/state` | immediate | Debug: check if LangGraph thread has active interrupt |
| WS | `/ws/{id}` | — | Real-time updates — broadcasts `patient_reply_received` and `pipeline_update` |

### `/patients/{id}/reply` — detailed flow

```
1. Log inbound message to DB immediately (always appears in feed)
2. Check for emergency keywords
   ├── YES → log outbound emergency SMS + CRITICAL risk + zone4 action → return in <100ms
   └── NO  → broadcast patient_reply_received, start background pipeline:
              ├── get_thread_state(thread_id)
              │   ├── has_interrupt=True  → resume_negotiation(message, thread_id)
              │   └── has_interrupt=False → orchestrator.run(patient_id, ...) [fresh pipeline]
              └── on complete → broadcast pipeline_update → frontend refreshes
```

---

## Frontend — `frontend/src/VigilDashboard.jsx`

Single React file (~1100 lines). Three-column layout, full-viewport height, no outer scroll.

### Layout

```
┌─────────────┬──────────────────────────┬──────────────────┐
│ LEFT RAIL   │ MIDDLE COLUMN            │ RIGHT RAIL       │
│             │                          │                  │
│ Patient     │ Patient header           │ Vitals cards     │
│ list with   │ Risk alert banner        │ (5 metrics,      │
│ risk badges │ Zone 3 approval card     │  sparklines)     │
│             │ Activity feed            │                  │
│             │  ├─ SMS bubbles          │ Care plan        │
│             │  └─ Agent action cards   │                  │
│             │ Reply compose box        │ Audit log        │
└─────────────┴──────────────────────────┴──────────────────┘
```

### Key components

**`VitalCard`** — warm cream background (`#fdf6ee`), full-bleed sparkline, baseline row. Sparklines use `bioNoise()` with seeded PRNG (`seededRand`) for stable renders — same data always produces the same organic-looking line.

**Reply compose box** — always visible below the activity tabs. Shows patient avatar, first name, and an "agents running…" spinner badge. Sends POST to `/patients/{id}/reply`. On submit: logs message immediately (appears in feed), shows spinner, clears when WebSocket fires `pipeline_update`.

**`agentsRunning` state** — set to `true` on both "Run monitor" click and reply send. Cleared by the WebSocket `pipeline_update` event. Shows an amber spinning badge in the reply box header.

**Zone 3 approval card** — appears when any agent action has `action_type === "zone3_interrupt"` or (`zone === 3` and `outcome.includes("pending")`). Dismissed by `z3Dismissed` state (set on approve/override click).

### Environment variables

```
VITE_API_URL=https://your-vigil-api.onrender.com   # empty string = same origin (dev)
VITE_WS_URL=wss://your-vigil-api.onrender.com      # empty string = ws://{window.location.host}
```

### Dev proxy (Vite)

```js
// vite.config.js
proxy: {
  "/patients": "http://localhost:8000",
  "/health":   "http://localhost:8000",
  "/ws":       { target: "ws://localhost:8000", ws: true },
}
```

---

## Groq Client — `utils/groq_client.py`

```python
PRIMARY_MODEL  = "llama-3.3-70b-versatile"
FALLBACK_MODEL = "llama-3.1-8b-instant"
MAX_RETRIES    = 3
BASE_DELAY     = 2   # seconds, cap at 8s per wait

def chat_with_retry(messages, tools=None, tool_choice="auto", max_tokens=1024):
    # Attempt 0–1: use PRIMARY_MODEL
    # Attempt 2+:  switch to FALLBACK_MODEL
    # Parses "try again in Xm Ys" from Groq 429 error body
    # Exponential backoff, capped at 8s
```

---

## Deployment

### Backend — Render

`render.yaml` provisions a web service with a 1 GB persistent disk mounted at `/data`. SQLite lives at `/data/vigil.db` (set via `DB_PATH` env var) so it survives deploys.

```yaml
services:
  - type: web
    name: vigil-api
    runtime: python
    buildCommand: pip install -r requirements.txt
    startCommand: python3 -m uvicorn main:app --host 0.0.0.0 --port $PORT
    disk:
      name: vigil-db
      mountPath: /data
      sizeGB: 1
    envVars:
      - key: GROQ_API_KEY
        sync: false        # set manually in Render dashboard
      - key: DB_PATH
        value: /data/vigil.db
```

### Frontend — Vercel

Root directory: `frontend/`. Build command: `npm run build`. Output: `dist/`.

Environment variables to set in Vercel dashboard:
```
VITE_API_URL = https://vigil-api.onrender.com
VITE_WS_URL  = wss://vigil-api.onrender.com
```

---

## Zone 3 Flow — Step by Step

To trigger the **Approve & book** coordinator card:

1. Send a non-emergency symptom message (e.g. "I've been feeling off") → pipeline starts
2. Wait ~1–2 min for the Vigil outbound SMS to appear in the activity feed
3. Reply with concerning but non-emergency symptoms (e.g. "tired, heart racing, not sleeping")
4. NegotiationAgent concludes HIGH risk → DecisionAgent recommends telehealth booking → `zone3_interrupt` logged with `outcome="pending_approval"`
5. Approve & book card appears; WebSocket has already refreshed the feed

Messages that **skip Zone 3** and go straight to Zone 4:
- `chest pain`, `chest pressure`, `can't breathe`, `cannot breathe`
- `heart attack`, `dying`, `call 911`, `stroke`, `suicide`
- `can't catch my breath`, `severe pain`, `crushing pain`

These are intercepted at the API endpoint level — emergency response sent in <100ms, no LLM involved.

---

## Are These Actually Agents or Just Function Calls?

**Honest answer: they are weak agents using the ReAct pattern — not raw function calls, but not autonomous goal-seeking systems either.**

| Property | MonitorAgent | RiskAgent | NegotiationAgent | DecisionAgent |
|---|---|---|---|---|
| LLM decides tool call order | Yes | Yes | Yes | Yes |
| Multi-step reasoning loop | Yes | Yes | Yes | Yes |
| Stateful across time | No | No | Yes | No |
| Can suspend + resume | No | No | Yes | Yes (zone 3) |
| Persistent memory / goals | No | No | No | No |
| Can spawn sub-tasks | No | No | No | No |

**NegotiationAgent** is the most genuinely agentlike — stateful, makes judgment calls mid-conversation, truly asynchronous via LangGraph checkpoint.

**MonitorAgent and RiskAgent** are ReAct tool-callers with conservative fallbacks. They complete in a single run, have no memory, and make no decisions that persist beyond their output dict.

**DecisionAgent** is a hybrid. Zone 4 (the most safety-critical path) is pure Python with zero LLM involvement. The LLM only runs for zones 1–3.

**Orchestrator** is not an agent — it's a directed graph that routes data between agents and manages human-in-the-loop interrupts.

In production clinical AI, this split is intentional: the higher the stakes, the less you rely on LLM autonomy and the more you rely on hardcoded Python guarantees. Zone 4 exists precisely because no LLM should be the sole decision-maker for a potential cardiac emergency.
