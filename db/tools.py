"""
Query functions exposed as agent tools.
All functions return plain Python dicts/lists (JSON-serialisable).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from db.database import get_conn


# ── vitals ────────────────────────────────────────────────────────────────────

def get_latest_vitals(patient_id: str) -> list[dict]:
    """Return wearable readings from the last 48 hours."""
    cutoff = (datetime.utcnow() - timedelta(hours=48)).isoformat()
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM wearable_vitals WHERE patient_id=? AND recorded_at>=? ORDER BY recorded_at DESC",
        (patient_id, cutoff),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_vitals_trend(patient_id: str) -> dict:
    """
    Return percentage change over last 48 h vs previous 48 h for each metric.
    Positive change = value went up; negative = went down.
    """
    conn = get_conn()
    now = datetime.utcnow()
    cutoff_48 = (now - timedelta(hours=48)).isoformat()
    cutoff_96 = (now - timedelta(hours=96)).isoformat()

    recent = conn.execute(
        "SELECT * FROM wearable_vitals WHERE patient_id=? AND recorded_at>=? ORDER BY recorded_at DESC LIMIT 3",
        (patient_id, cutoff_48),
    ).fetchall()
    previous = conn.execute(
        "SELECT * FROM wearable_vitals WHERE patient_id=? AND recorded_at>=? AND recorded_at<? ORDER BY recorded_at DESC LIMIT 3",
        (patient_id, cutoff_96, cutoff_48),
    ).fetchall()

    # Also grab the oldest reading for full trend context
    oldest = conn.execute(
        "SELECT * FROM wearable_vitals WHERE patient_id=? ORDER BY recorded_at ASC LIMIT 1",
        (patient_id,),
    ).fetchone()
    newest = conn.execute(
        "SELECT * FROM wearable_vitals WHERE patient_id=? ORDER BY recorded_at DESC LIMIT 1",
        (patient_id,),
    ).fetchone()
    conn.close()

    def avg(rows, key):
        vals = [r[key] for r in rows if r[key] is not None]
        return sum(vals) / len(vals) if vals else None

    def pct_change(new, old):
        if new is None or old is None or old == 0:
            return None
        return round((new - old) / old * 100, 1)

    metrics = ["heart_rate", "spo2", "sleep_score", "activity_steps", "respiratory_rate"]
    trend: dict[str, Any] = {}
    for m in metrics:
        r_avg = avg(recent, m)
        p_avg = avg(previous, m)
        trend[m] = {
            "recent_avg": round(r_avg, 1) if r_avg else None,
            "previous_avg": round(p_avg, 1) if p_avg else None,
            "pct_change": pct_change(r_avg, p_avg),
        }

    # Add absolute values from oldest → newest for full context
    if oldest and newest:
        trend["overall"] = {
            "hr_start": oldest["heart_rate"],
            "hr_end": newest["heart_rate"],
            "spo2_start": oldest["spo2"],
            "spo2_end": newest["spo2"],
            "activity_start": oldest["activity_steps"],
            "activity_end": newest["activity_steps"],
            "days_span": (
                (datetime.fromisoformat(newest["recorded_at"]) -
                 datetime.fromisoformat(oldest["recorded_at"])).days
            ),
        }

    return trend


def get_all_vitals(patient_id: str, days: int = 7) -> list[dict]:
    """Return all vitals for past N days."""
    cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM wearable_vitals WHERE patient_id=? AND recorded_at>=? ORDER BY recorded_at ASC",
        (patient_id, cutoff),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ── messages ──────────────────────────────────────────────────────────────────

def get_checkin_history(patient_id: str, limit: int = 5) -> list[dict]:
    """Return last N check-in messages."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM checkin_messages WHERE patient_id=? ORDER BY sent_at DESC LIMIT ?",
        (patient_id, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in reversed(rows)]


def get_latest_patient_reply(patient_id: str) -> dict | None:
    """Return the most recent inbound message from the patient."""
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM checkin_messages WHERE patient_id=? AND direction='inbound' ORDER BY sent_at DESC LIMIT 1",
        (patient_id,),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def log_message(patient_id: str, direction: str, text: str, agent_generated: bool = False) -> int:
    conn = get_conn()
    c = conn.cursor()
    c.execute(
        "INSERT INTO checkin_messages (patient_id,sent_at,direction,message_text,agent_generated) "
        "VALUES (?,?,?,?,?)",
        (patient_id, datetime.utcnow().isoformat(), direction, text, int(agent_generated)),
    )
    conn.commit()
    row_id = c.lastrowid
    conn.close()
    return row_id


# ── patients ──────────────────────────────────────────────────────────────────

def get_patient_profile(patient_id: str) -> dict | None:
    conn = get_conn()
    row = conn.execute("SELECT * FROM patients WHERE id=?", (patient_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_all_patients() -> list[dict]:
    conn = get_conn()
    rows = conn.execute("SELECT * FROM patients ORDER BY id").fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ── risk ──────────────────────────────────────────────────────────────────────

def get_prior_risk_assessments(patient_id: str, limit: int = 3) -> list[dict]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM risk_assessments WHERE patient_id=? ORDER BY assessed_at DESC LIMIT ?",
        (patient_id, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_latest_risk_assessment(patient_id: str) -> dict | None:
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM risk_assessments WHERE patient_id=? ORDER BY assessed_at DESC LIMIT 1",
        (patient_id,),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def save_risk_assessment(
    patient_id: str,
    risk_level: str,
    confidence: float,
    reasoning: str,
    signals_used: str,
    agent_action_taken: str = "",
) -> int:
    conn = get_conn()
    c = conn.cursor()
    c.execute(
        "INSERT INTO risk_assessments (patient_id,assessed_at,risk_level,confidence,reasoning,signals_used,agent_action_taken) "
        "VALUES (?,?,?,?,?,?,?)",
        (patient_id, datetime.utcnow().isoformat(), risk_level, confidence, reasoning, signals_used, agent_action_taken),
    )
    conn.commit()
    row_id = c.lastrowid
    conn.close()
    return row_id


# ── deterioration patterns ────────────────────────────────────────────────────

def lookup_deterioration_patterns(keywords: str) -> list[dict]:
    """
    Fuzzy keyword match against deterioration_patterns.
    Splits on comma/space and checks if any keyword appears in the stored keywords field.
    """
    conn = get_conn()
    all_patterns = conn.execute("SELECT * FROM deterioration_patterns").fetchall()
    conn.close()

    search_terms = [k.strip().lower() for k in keywords.replace(",", " ").split() if k.strip()]
    results = []
    for p in all_patterns:
        stored = p["keywords"].lower()
        if any(term in stored for term in search_terms):
            results.append(dict(p))
    return results


# ── agent actions ─────────────────────────────────────────────────────────────

def log_agent_action(
    patient_id: str,
    action_type: str,
    description: str,
    zone: int,
    outcome: str = "",
    approved_by: str = "",
) -> int:
    conn = get_conn()
    c = conn.cursor()
    c.execute(
        "INSERT INTO agent_actions (patient_id,action_type,taken_at,description,outcome,approved_by,zone) "
        "VALUES (?,?,?,?,?,?,?)",
        (patient_id, action_type, datetime.utcnow().isoformat(), description, outcome, approved_by, zone),
    )
    conn.commit()
    row_id = c.lastrowid
    conn.close()
    return row_id


def get_agent_actions(patient_id: str, limit: int = 20) -> list[dict]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM agent_actions WHERE patient_id=? ORDER BY taken_at DESC LIMIT ?",
        (patient_id, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ── appointments ──────────────────────────────────────────────────────────────

def get_available_appointments(specialty: str = "", urgency: str = "routine") -> list[dict]:
    conn = get_conn()
    if specialty:
        rows = conn.execute(
            "SELECT a.*, f.name as facility_name, f.type as facility_type, f.wait_minutes "
            "FROM appointments a JOIN facilities f ON a.facility_id=f.id "
            "WHERE a.booked=0 AND a.specialty LIKE ? ORDER BY a.scheduled_date, a.scheduled_time",
            (f"%{specialty}%",),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT a.*, f.name as facility_name, f.type as facility_type, f.wait_minutes "
            "FROM appointments a JOIN facilities f ON a.facility_id=f.id "
            "WHERE a.booked=0 ORDER BY a.scheduled_date, a.scheduled_time",
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def book_appointment(appointment_id: int, patient_id: str) -> dict:
    import random, string
    confirmation = "VG-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=8))
    conn = get_conn()
    conn.execute(
        "UPDATE appointments SET booked=1, patient_id=?, confirmation_number=? WHERE id=?",
        (patient_id, confirmation, appointment_id),
    )
    conn.commit()
    row = conn.execute("SELECT a.*, f.name as facility_name FROM appointments a JOIN facilities f ON a.facility_id=f.id WHERE a.id=?", (appointment_id,)).fetchone()
    conn.close()
    return dict(row) if row else {"appointment_id": appointment_id, "confirmation_number": confirmation}


# ── patient memory ─────────────────────────────────────────────────────────────

def get_patient_memory(patient_id: str) -> dict[str, str]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT key, value FROM patient_memory WHERE patient_id=?", (patient_id,)
    ).fetchall()
    conn.close()
    return {r["key"]: r["value"] for r in rows}


def set_patient_memory(patient_id: str, key: str, value: str):
    conn = get_conn()
    conn.execute(
        "INSERT INTO patient_memory (patient_id,key,value,updated_at) VALUES (?,?,?,?) "
        "ON CONFLICT(patient_id,key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (patient_id, key, value, datetime.utcnow().isoformat()),
    )
    conn.commit()
    conn.close()


# ── facilities ─────────────────────────────────────────────────────────────────

def get_all_facilities() -> list[dict]:
    conn = get_conn()
    rows = conn.execute("SELECT * FROM facilities").fetchall()
    conn.close()
    return [dict(r) for r in rows]
