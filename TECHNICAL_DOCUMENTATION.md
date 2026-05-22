# Vigil — Technical Documentation

## What It Is

Vigil is a B2B SaaS system that monitors patients after hospital discharge and alerts care coordinators before the patient deteriorates enough to be readmitted. It runs automatically in the background: wearable data streams in, an LLM pipeline interprets clinical signals, sends SMS check-ins to the patient, and decides what action to take — from a routine log to an emergency escalation — with different levels of human oversight depending on severity.

---

## System Architecture

```
Wearable data / SMS replies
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
              Streamlit Dashboard
```

**Stack:**

| Layer | Technology |
|---|---|
| LLM (primary) | Groq `llama-3.3-70b-versatile` |
| LLM (rate-limit fallback) | Groq `llama-3.1-8b-instant` |
| Orchestration | LangGraph `StateGraph` + `MemorySaver` |
| Database | SQLite with WAL mode |
| API | FastAPI with WebSocket support |
| Dashboard | Streamlit 1.57 |

---

## Project Structure

```
vigil-ai/
├── main.py                  # FastAPI server
├── dashboard.py             # Streamlit care coordinator dashboard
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

Demo data is seeded with `random.seed(42)`: 6 patients, James Whitfield (`pt_001`) has 7 days of synthetic deteriorating vitals (HR 76→94 bpm, SpO2 98→95%, steps 3,200→210/day).

---

## Autonomy Zones

The most important architectural decision — **hardcoded in Python, not in any LLM prompt:**

| Zone | Actions | Oversight |
|---|---|---|
| 1 | `send_checkin_reminder`, `log_observation`, `update_risk_score` | Fully autonomous |
| 2 | `send_concerned_followup`, `flag_on_dashboard`, `suggest_action_to_coordinator` | Advisory — LLM acts, human informed |
| 3 | `book_telehealth`, `escalate_to_coordinator`, `contact_family` | Supervised — LangGraph `interrupt()`, coordinator must approve |
| 4 | `emergency_escalation` | Hardcoded Python bypass — LLM never called |

Zone 4 is triggered before any LLM call by checking `ALWAYS_ESCALATE_KEYWORDS` against patient messages, or if `risk_level == "CRITICAL"`. The LLM cannot reach Zone 4, override it, or affect it in any way.

```python
# decision_agent.py — runs BEFORE any LLM call
ALWAYS_ESCALATE_KEYWORDS = [
    "chest pain", "can't breathe", "heart attack", "dying",
    "call 911", "stroke", "suicide", "crushing", ...
]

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

**Hardcoded safety rule:** If the LLM returns `confidence < 0.70`, the risk level is bumped up one tier automatically in Python. The LLM cannot prevent this.

**Fallback:** If `MAX_ITER` is hit, returns HIGH risk conservatively.

**Output:** `{ risk_level: LOW|MODERATE|HIGH|CRITICAL, confidence, reasoning }`

---

### 3. NegotiationAgent — `agents/negotiation_agent.py`

**Role:** Conducts a multi-turn SMS conversation with the patient to gather clinical information and update the risk assessment based on what the patient says.

**How it works:** This is structurally different from the other agents. It is a **stateful class** with `start()` and `resume(patient_reply)` methods. It does not run to completion in one call — it suspends execution after each SMS sent and waits for the patient's reply.

```python
class NegotiationAgent:
    def start() -> { status: "awaiting_reply", sent_message, exchange_count }
    def resume(patient_reply) -> { status: "awaiting_reply" | "completed", final_risk, summary }
```

The LangGraph orchestrator calls `interrupt()` after each `send_sms` tool call, checkpointing the entire pipeline state. When the patient replies via the API, `resume_negotiation()` resumes from exactly that checkpoint. Execution is truly suspended — not polling, not sleeping.

**Emergency bypass:** If `resume()` receives a patient reply containing any emergency keyword, the LLM is bypassed entirely. The agent immediately sets `final_risk=CRITICAL` with `confidence=0.99` and logs a Zone 4 action.

**Max exchanges:** 3. After the third exchange, the LLM is forced to call `submit_negotiation_result` regardless of what it thinks it wants to do.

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

**How it works:** Two phases — hardcoded Python runs first, LLM only runs for non-emergency cases.

**Phase 1 — Hardcoded Python (no LLM):**
```python
if _check_zone4_keywords(patient_messages) or risk_level == "CRITICAL":
    log_agent_action(patient_id, "emergency_escalation", zone=4, ...)
    return { action_type: "emergency_escalation", zone: 4, pending_approval: False }
```

**Phase 2 — LLM ReAct loop (zones 1–3 only):**
The LLM picks an action appropriate to the risk level, calls tools to execute it (book appointment, notify coordinator, etc.), and then calls `log_action`. When `log_action` records a Zone 3 action, the agent immediately returns with `pending_approval=True` and the orchestrator calls `interrupt()` for coordinator approval.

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

The LangGraph `StateGraph` that wires all agents together and manages human-in-the-loop suspension.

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
    signals: dict               # MonitorAgent output
    risk_assessment: dict       # RiskAgent output
    negotiation_result: dict    # NegotiationAgent output
    decision: dict              # DecisionAgent output
    conversation_history: list  # All SMS messages
    agent_log: list             # Append-only log across all nodes
    pending_approval: dict      # Zone 3 proposed action awaiting approval
    thread_id: str              # LangGraph checkpoint key
```

`MemorySaver` checkpoints this state between `interrupt()` calls, so the pipeline can suspend for minutes (waiting for a patient SMS reply) and resume exactly where it left off.

### Public API

```python
orchestrator.run(patient_id, thread_id)
# Starts the pipeline. Returns { status: "completed" | "interrupted", ... }

orchestrator.resume_negotiation(patient_reply, thread_id)
# Feeds patient SMS into suspended negotiation_node

orchestrator.resume_decision(coordinator_decision, thread_id)
# Feeds coordinator approval/override into suspended decision_node
```

---

## API — `main.py`

FastAPI server with 6 endpoints:

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/patients` | List all patients with latest risk |
| GET | `/patients/{id}` | Full patient detail (vitals, messages, actions, risk) |
| GET | `/patients/{id}/vitals` | Vitals time series |
| POST | `/patients/{id}/run_monitor` | Manually trigger the full agent pipeline |
| POST | `/patients/{id}/reply` | Submit patient SMS reply — resumes NegotiationAgent |
| POST | `/patients/{id}/approve` | Coordinator approves/modifies/overrides Zone 3 action |
| WS | `/ws/{id}` | WebSocket for real-time dashboard updates |

Agent pipeline runs in a thread pool executor (`run_in_executor`) to avoid blocking the async event loop.

---

## Groq Client — `utils/groq_client.py`

Shared retry wrapper used by all four agents:

```python
PRIMARY_MODEL  = "llama-3.3-70b-versatile"
FALLBACK_MODEL = "llama-3.1-8b-instant"
MAX_RETRIES    = 4
BASE_DELAY     = 5  # seconds

def chat_with_retry(messages, tools=None, tool_choice="auto", max_tokens=1024):
    # Attempt 1–2: use PRIMARY_MODEL
    # Attempt 3–4: switch to FALLBACK_MODEL
    # Parses "try again in Xm Ys" from Groq 429 error body
    # Exponential backoff between retries
```

All agents call `chat_with_retry()` instead of the Groq client directly.

---

## Dashboard — `dashboard.py`

Streamlit 1.57 single-page app. All HTML is rendered via `st.html()` (bypasses the markdown parser, preventing `</div>` from being misinterpreted as code blocks).

**Panels:**
- **Patient list** (left sidebar) — all patients with risk badge, age, diagnosis, discharge day
- **Patient header** — name, demographics, current risk badge
- **Alert banner** — shown for HIGH/CRITICAL with reasoning
- **Vitals panel** — current readings with 48h trend arrows and percentages
- **Heart rate chart** — 7-day time series
- **SMS history** — full inbound/outbound conversation
- **Agent activity timeline** — every agent action as a card with zone dot, agent pill, timestamp
- **Zone 3 approval card** — appears when a supervised action is pending, with Approve/Override buttons
- **Zone distribution** — counts of actions per zone
- **Risk history** — last 5 risk assessments

**CSS theme:** Light white/gray (`#f9fafb` background, `#0f766e` teal accent). Zone colors: Zone 1 `#16a34a`, Zone 2 `#2563eb`, Zone 3 `#d97706`, Zone 4 `#dc2626`.

---

## Demo Scenario — `utils/simulator.py`

`run_demo_scenario()` runs the full James Whitfield pipeline end-to-end:

```
[Step 1] MonitorAgent scans vitals      → anomaly_detected, MODERATE
[Step 2] RiskAgent scores risk          → CRITICAL, confidence 0.90
[Step 3] NegotiationAgent sends SMS     → patient replies with worsening symptoms
         NegotiationAgent concludes     → CRITICAL (escalated mid-conversation)
[Step 4] DecisionAgent checks Zone 4   → CRITICAL triggers emergency_escalation
         (LLM never called for step 4)
```

`simulate_patient_reply(patient_id, nurse_message)` uses Groq to roleplay as James (warm, worried elderly patient voice). Falls back to canned responses if the API is unavailable.

`simulate_vitals_update(patient_id)` generates the next hour of deteriorating wearable data for James and stable jitter for all other patients.

---

## Are These Actually Agents or Just Function Calls?

**Honest answer: they are weak agents using the ReAct pattern — not raw function calls, but not autonomous goal-seeking systems either.**

A raw function call has no choices: input goes in, output comes out, the code path is fixed. These systems are different — the LLM decides at each step which tool to call next, in what order, with what arguments, and when to stop. That decision loop is the ReAct (Reasoning + Acting) pattern, which is the standard definition of an LLM agent.

But they are bounded and task-scoped:

| Property | MonitorAgent | RiskAgent | NegotiationAgent | DecisionAgent |
|---|---|---|---|---|
| LLM decides tool call order | Yes | Yes | Yes | Yes |
| Multi-step reasoning loop | Yes | Yes | Yes | Yes |
| Stateful across time | No | No | Yes | No |
| Can suspend + resume | No | No | Yes | Yes (zone 3) |
| Persistent memory / goals | No | No | No | No |
| Can spawn sub-tasks | No | No | No | No |

**NegotiationAgent** is the most genuinely agentlike. It is stateful, makes judgment calls mid-conversation (ask a follow-up vs. conclude based on what the patient said), and is truly asynchronous — execution is actually suspended via LangGraph checkpoint and re-entered from scratch when the patient replies. It doesn't poll or sleep.

**MonitorAgent and RiskAgent** are ReAct tool-callers with conservative fallbacks. They complete in a single run, have no memory, and make no decisions that persist beyond their output dict. Closer to "structured LLM call with a loop and tool routing" than an autonomous agent.

**DecisionAgent** is a hybrid. Its most safety-critical behavior (Zone 4) is pure Python with zero LLM involvement. The LLM only runs for the lower-stakes zones 1–3 decisions.

**Orchestrator** is not an agent — it's a directed graph that routes data between agents and manages human-in-the-loop interrupts.

In production clinical AI, this split is intentional: the higher the stakes, the less you rely on LLM autonomy and the more you rely on hardcoded Python guarantees. Zone 4 exists precisely because no LLM — no matter how capable — should be the sole decision-maker for a potential cardiac emergency.
