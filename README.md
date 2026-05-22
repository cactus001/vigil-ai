# Vigil — Post-Discharge Watchdog Agent System

**B2B SaaS for hospitals. Monitors patients after discharge. Prevents readmissions.**

> Hospital readmissions cost the US healthcare system **$26 billion per year**. Most are preventable. The gap is the 30 days between discharge and the next scheduled appointment — patients deteriorate silently, alone at home, with no one watching.
>
> Vigil watches.

---

## What Vigil Does

Vigil is a multi-agent AI system that continuously monitors patients after hospital discharge by:

- **Reading wearable data** (heart rate, SpO₂, sleep score, activity, respiratory rate) and detecting deterioration trends
- **Calling patients via SMS** to gather clinical context through natural conversation
- **Scoring risk** using clinical pattern-matching and LLM reasoning
- **Taking action** — booking telehealth appointments, flagging coordinators, or triggering emergency protocols — all within a tiered autonomy framework

The system handles the primary readmission risk window without requiring constant human attention, escalating only when truly necessary.

---

## Agent Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        VIGIL PIPELINE                            │
│                                                                   │
│  ┌─────────────┐   ┌─────────────┐   ┌──────────────────────┐   │
│  │MonitorAgent │──▶│  RiskAgent  │──▶│  NegotiationAgent    │   │
│  │             │   │             │   │                      │   │
│  │ • Reads     │   │ • Scores    │   │ • Multi-turn SMS     │   │
│  │   vitals    │   │   LOW/MOD/  │   │ • Interprets replies │   │
│  │ • Detects   │   │   HIGH/CRIT │   │ • Updates risk       │   │
│  │   trends    │   │ • Trajectory│   │   mid-conversation   │   │
│  │ • Flags     │   │   weighting │   │ • interrupt() ◄──────┼───│──── Patient SMS
│  │   anomalies │   │             │   │   (true async pause) │   │
│  └─────────────┘   └─────────────┘   └──────────────────────┘   │
│                           │ if CRITICAL                    │     │
│                           └────────────────────┐          │     │
│                                                ▼          ▼     │
│                                         ┌─────────────────────┐ │
│                                         │    DecisionAgent    │ │
│                                         │                     │ │
│                                         │ Zone 1: autonomous  │ │
│                                         │ Zone 2: advisory    │ │
│                                         │ Zone 3: supervised ◄┼─│── Coordinator
│                                         │ Zone 4: HARDCODED  │ │
│                                         └─────────────────────┘ │
└─────────────────────────────────────────────────────────────────┘
```

### The 4 Autonomy Zones

The most important design decision in Vigil is that **autonomy is tiered and hardcoded, not prompt-engineered**.

| Zone | Actions | Approval | Why |
|------|---------|---------|-----|
| **Zone 1** | Send check-in reminder, log observation, update risk score | None — fully autonomous | Low-stakes, reversible, zero harm |
| **Zone 2** | Send concerned follow-up, flag on dashboard, advise coordinator | None — agent acts + notifies | Clinical value from speed outweighs risk |
| **Zone 3** | Book telehealth, escalate to coordinator, contact family | **LangGraph interrupt()** — coordinator must approve before anything happens | Binding actions with cost/privacy implications |
| **Zone 4** | Emergency escalation | **Hardcoded Python — bypasses LLM entirely** | Life-safety cannot depend on LLM output |

Zone 4 is not a prompt. It is not a tool the LLM can call. It is a Python if-statement:

```python
ALWAYS_ESCALATE_KEYWORDS = ["chest pain", "can't breathe", "heart attack", ...]

if _check_zone4_keywords(patient_messages) or risk_level == "CRITICAL":
    # This runs before any LLM call
    return emergency_escalation_result
```

No hallucination can suppress this. No jailbreak reaches it. The LLM literally cannot influence Zone 4.

---

## LangGraph Interrupt — True Async Human-in-the-Loop

Vigil uses LangGraph's `interrupt()` primitive for two suspension points:

### 1. Patient SMS Replies (NegotiationAgent)
```
NegotiationAgent sends SMS
          ↓
    interrupt() called
          ↓
  Execution fully pauses
  State checkpointed via MemorySaver
          ↓
  Patient replies (hours later)
          ↓
  orchestrator.resume_negotiation(reply, thread_id)
          ↓
  Execution resumes exactly where it paused
```

This is **not a polling loop**. The agent is genuinely suspended — no CPU, no memory, no inference cost. The LangGraph state is serialized. When the reply arrives (via API endpoint), the exact conversation state is restored.

### 2. Coordinator Approval (DecisionAgent Zone 3)
Same pattern: agent proposes action → `interrupt()` → coordinator sees approval card in dashboard → approves/modifies/overrides → pipeline resumes.

---

## What Makes Vigil Genuinely Agentic

Most "AI monitoring" products are dashboards with alerts. Vigil is different:

1. **The agents decide what to do** — MonitorAgent chooses whether to query deterioration patterns or submit directly. NegotiationAgent decides what to ask, whether to follow up, and when to conclude.

2. **The agents act** — they book appointments, send SMS messages, log to audit trails, escalate. Not just recommend.

3. **The agents self-correct** — every agent catches `BadRequestError` from Groq and feeds the error back as a user message to let the model self-correct.

4. **Risk evolves mid-conversation** — NegotiationAgent can call `update_risk_assessment()` at any point if a patient reveals something alarming, before the conversation ends.

5. **Conservative fallbacks on every exit** — `MAX_ITER` hit? MonitorAgent submits MODERATE. RiskAgent defaults to HIGH. NegotiationAgent submits HIGH. Nothing silently drops.

---

## How to Run

### Prerequisites
```bash
# Install dependencies
pip install -r requirements.txt

# Set up environment
echo "GROQ_API_KEY=your_key_here" > .env
```

### Start the API server
```bash
uvicorn main:app --reload --port 8000
```

### Start the dashboard
```bash
streamlit run dashboard.py
```

### Run the demo scenario (end-to-end)
```bash
python -m utils.simulator
```

### Run tests
```bash
# All tests
python -m pytest tests/ -v

# Specific test class
python -m pytest tests/test_agents.py::TestDecisionAgent -v
python -m pytest tests/test_pipeline.py::TestDatabaseIntegrity -v
```

---

## Tech Stack

| Component | Technology |
|-----------|-----------|
| LLM | Groq — llama-3.3-70b-versatile |
| Agent orchestration | LangGraph StateGraph + MemorySaver |
| API | FastAPI + uvicorn |
| Dashboard | Streamlit |
| Database | SQLite (WAL mode) |
| Config | python-dotenv |

---

## Repository Structure

```
vigil/
├── main.py                    # FastAPI server
├── dashboard.py               # Streamlit care coordinator dashboard
├── agents/
│   ├── monitor_agent.py       # Vitals + check-in monitoring
│   ├── risk_agent.py          # Clinical risk scoring
│   ├── negotiation_agent.py   # Multi-turn SMS conversations
│   ├── decision_agent.py      # Action selection + autonomy zones
│   └── orchestrator.py        # LangGraph pipeline
├── db/
│   ├── database.py            # Schema + seeding
│   ├── tools.py               # DB query functions (agent tools)
│   └── vigil.db               # Auto-created on first run
├── utils/
│   └── simulator.py           # Demo scenario + data simulation
├── tests/
│   ├── test_agents.py         # Unit tests per agent
│   └── test_pipeline.py       # End-to-end pipeline tests
├── requirements.txt
└── .env
```

---

## API Reference

| Method | Endpoint | Description |
|--------|---------|-------------|
| `GET` | `/patients` | All patients with latest risk |
| `GET` | `/patients/{id}` | Full patient detail |
| `POST` | `/patients/{id}/run_monitor` | Trigger MonitorAgent |
| `POST` | `/patients/{id}/reply` | Submit patient SMS reply |
| `POST` | `/patients/{id}/approve` | Coordinator approves Zone 3 action |
| `GET` | `/patients/{id}/vitals` | Last 7 days of wearable data |
| `WS` | `/ws/{id}` | Real-time agent activity stream |

---

## Primary Patient: James Whitfield

The demo scenario centers on James Whitfield, 72M, 4 days post-CABG cardiac surgery.

His seeded wearable data shows a clear deterioration trend across all metrics:

| Day | HR | SpO₂ | Sleep | Steps |
|-----|----|------|-------|-------|
| -7 | 76 bpm | 98.0% | 78 | 3,200 |
| -6 | 78 | 97.5% | 75 | 2,800 |
| -5 | 80 | 97.0% | 72 | 2,100 |
| -4 | 83 | 96.5% | 70 | 1,600 |
| -3 | 87 | 96.0% | 67 | 900 |
| -2 | 91 | 95.5% | 64 | 450 |
| **-1** | **94** | **95.0%** | **61** | **210** |

This is a textbook post-cardiac decompensation trajectory. Vigil detects it, scores it, calls James, and arranges care — before he ends up back in the ER.

---

## Known Limitations & Production Roadmap

### Current limitations
- **Simulated SMS** — NegotiationAgent conversation is simulated. Production would use Twilio.
- **Simulated wearables** — vitals are synthetic. Production would use Fitbit/Apple Watch/Withings APIs.
- **SQLite** — single-file DB, not for multi-hospital scale. Production would use PostgreSQL.
- **No HIPAA compliance** — demo system. Production needs encryption at rest, audit logging, BAA, etc.
- **No authentication** — dashboard has no auth. Production needs SSO/RBAC.
- **LLM in decision path** — Zone 1-3 uses an LLM. Production should add fallback rule-based scoring for LLM downtime.

### What a production version would add
- **Twilio** for real SMS delivery and inbound webhook handling
- **EHR integration** (Epic FHIR, Cerner) for medication lists, procedure notes, prior admissions
- **Real wearable APIs** (Fitbit Web API, Apple HealthKit, Withings) with OAuth
- **PostgreSQL** with row-level security and audit triggers
- **HIPAA compliance** — encryption, audit trail, BAA, PHI handling
- **Multi-tenancy** — each hospital as a separate org with isolated data
- **Fine-tuned risk model** — trained on actual readmission outcomes data
- **Alerting integrations** — PagerDuty, Slack for critical escalations
- **Family portal** — secure web view for designated family members

---

## Why This Architecture

The design deliberately separates concerns by risk:

- **Low-stakes actions are fully autonomous** — speed matters, reversibility is high
- **High-stakes actions require human eyes** — the coordinator is never bypassed for Zone 3
- **Life-safety actions are pure Python** — the LLM is not in the loop for Zone 4

This isn't just a technical constraint. It's a regulatory and liability design. When a patient calls 911 because Vigil flagged them, no court should need to understand what token logprobs the LLM assigned. The Zone 4 trigger is auditable, deterministic, and human-readable.
