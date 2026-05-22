"""
Simulator — generates realistic demo data and runs end-to-end scenarios.
"""
from __future__ import annotations

import json
import os
import random
import time
from datetime import datetime, timedelta

from utils.groq_client import chat_with_retry

from db.database import get_conn
from db.tools import (
    get_patient_profile,
    get_checkin_history,
    get_latest_vitals,
    log_message,
    log_agent_action,
)


def simulate_patient_reply(patient_id: str, context: str) -> str:
    """
    Generate a realistic patient SMS reply using Groq LLM.
    Falls back to a canned response if API unavailable.
    """
    profile = get_patient_profile(patient_id)
    if not profile:
        return "I'm doing okay, thank you for checking."

    name = profile.get("name", "Patient").split()[0]
    age = profile.get("age", 65)
    diagnosis = profile.get("diagnosis", "recent surgery")

    try:
        resp = chat_with_retry(
            messages=[
                {
                    "role": "system",
                    "content": (
                        f"You are roleplaying as {name}, a {age}-year-old patient recovering from {diagnosis}. "
                        f"Reply to the nurse's SMS in a natural, slightly worried elderly patient voice. "
                        f"Keep the response to 1-2 sentences. Be realistic about symptoms. "
                        f"For this demo: {name} IS experiencing worsening symptoms — mention fatigue, "
                        f"shortness of breath on exertion, and that their legs feel heavy."
                    ),
                },
                {"role": "user", "content": f"Nurse's message: {context}\n\nReply as {name}:"},
            ],
            max_tokens=80,
        )
        return resp.choices[0].message.content.strip()
    except Exception:
        # Canned fallback responses for James
        fallbacks = [
            "Honestly not great, been feeling more tired than usual and my legs are heavy.",
            "My breathing feels a bit harder when I walk to the kitchen, and I haven't slept well.",
            "I've noticed some swelling around my ankles and I'm more winded than I should be.",
        ]
        return random.choice(fallbacks)


def simulate_vitals_update(patient_id: str) -> dict:
    """
    Generate next hour of wearable data continuing the deterioration trend for James,
    or stable data for other patients.
    """
    conn = get_conn()
    latest = conn.execute(
        "SELECT * FROM wearable_vitals WHERE patient_id=? ORDER BY recorded_at DESC LIMIT 1",
        (patient_id,),
    ).fetchone()
    conn.close()

    now = datetime.utcnow()

    if patient_id == "pt_001":
        # James — continue deterioration trend
        base_hr = (latest["heart_rate"] if latest else 94) + random.randint(0, 2)
        base_spo2 = round((latest["spo2"] if latest else 95.0) - random.uniform(0, 0.2), 1)
        base_sleep = max(50, (latest["sleep_score"] if latest else 61) - random.randint(0, 2))
        base_steps = max(0, (latest["activity_steps"] if latest else 210) - random.randint(0, 50))
        base_rr = min(24, (latest["respiratory_rate"] if latest else 18) + random.randint(0, 1))
    else:
        # Other patients — stable with small jitter
        base_hr = (latest["heart_rate"] if latest else 75) + random.randint(-2, 2)
        base_spo2 = round((latest["spo2"] if latest else 97.0) + random.uniform(-0.2, 0.2), 1)
        base_sleep = (latest["sleep_score"] if latest else 72) + random.randint(-3, 3)
        base_steps = max(0, (latest["activity_steps"] if latest else 4000) + random.randint(-200, 200))
        base_rr = (latest["respiratory_rate"] if latest else 15) + random.randint(-1, 1)

    conn = get_conn()
    c = conn.cursor()
    c.execute(
        "INSERT INTO wearable_vitals "
        "(patient_id,recorded_at,heart_rate,spo2,sleep_score,activity_steps,respiratory_rate) "
        "VALUES (?,?,?,?,?,?,?)",
        (patient_id, now.isoformat(), base_hr, base_spo2, base_sleep, base_steps, base_rr),
    )
    conn.commit()
    conn.close()

    return {
        "patient_id": patient_id,
        "recorded_at": now.isoformat(),
        "heart_rate": base_hr,
        "spo2": base_spo2,
        "sleep_score": base_sleep,
        "activity_steps": base_steps,
        "respiratory_rate": base_rr,
    }


def run_demo_scenario() -> dict:
    """
    Runs the full James Whitfield scenario end-to-end:
    MonitorAgent detects anomaly →
    RiskAgent scores CRITICAL →
    NegotiationAgent sends SMS →
    Simulated patient replies →
    Risk escalates →
    DecisionAgent proposes telehealth →
    Coordinator approves →
    Appointment booked →
    Patient notified

    Returns full scenario log.
    """
    from agents import monitor_agent, risk_agent, negotiation_agent, decision_agent

    patient_id = "pt_001"
    scenario_log = []

    print("\n" + "="*60)
    print("VIGIL DEMO SCENARIO — James Whitfield")
    print("="*60)

    # Step 1: MonitorAgent
    print("\n[Step 1] MonitorAgent scanning James's vitals...")
    monitor_result = monitor_agent.run(patient_id)
    scenario_log.append({"step": "monitor", "result": monitor_result})
    print(f"  → Status: {monitor_result['status']}")
    print(f"  → Signals: {monitor_result.get('signals', '')}")
    print(f"  → Severity: {monitor_result.get('severity', '')}")

    # Step 2: RiskAgent
    print("\n[Step 2] RiskAgent scoring risk...")
    risk_result = risk_agent.run(patient_id, monitor_result)
    scenario_log.append({"step": "risk", "result": risk_result})
    print(f"  → Risk level: {risk_result['risk_level']}")
    print(f"  → Confidence: {risk_result['confidence']:.2f}")
    print(f"  → Reasoning: {risk_result['reasoning'][:100]}...")

    # Step 3: NegotiationAgent — simulated SMS exchange
    print("\n[Step 3] NegotiationAgent initiating SMS conversation...")
    neg_agent = negotiation_agent.NegotiationAgent(patient_id, risk_result)
    turn = neg_agent.start()
    scenario_log.append({"step": "negotiation_start", "result": turn})

    exchange_count = 0
    while turn.get("status") == "awaiting_reply" and exchange_count < 3:
        sent_msg = turn.get("sent_message", "")
        print(f"\n  [SMS OUT] Vigil → James: \"{sent_msg}\"")

        # Simulate patient reply
        time.sleep(0.5)  # Brief pause for realism
        patient_reply = simulate_patient_reply(patient_id, sent_msg)
        print(f"  [SMS IN]  James → Vigil: \"{patient_reply}\"")

        turn = neg_agent.resume(patient_reply)
        exchange_count += 1
        scenario_log.append({"step": f"negotiation_exchange_{exchange_count}", "reply": patient_reply, "result": turn})

    neg_result = turn
    print(f"\n  → Negotiation concluded: {neg_result.get('final_risk', 'N/A')}")
    print(f"  → Summary: {neg_result.get('summary', '')[:100]}")

    # Use the higher of the two risk scores
    final_risk_assessment = risk_result.copy()
    if neg_result.get("final_risk") in ("HIGH", "CRITICAL"):
        final_risk_assessment["risk_level"] = neg_result["final_risk"]
        final_risk_assessment["reasoning"] = neg_result.get("summary", risk_result["reasoning"])

    # Step 4: DecisionAgent
    print("\n[Step 4] DecisionAgent deciding action...")

    # Collect patient messages from negotiation for Zone 4 check
    patient_msgs = [
        msg.get("message_text", "")
        for msg in get_checkin_history(patient_id, 10)
        if msg.get("direction") == "inbound"
    ]

    decision_result = decision_agent.run(
        patient_id=patient_id,
        risk_assessment=final_risk_assessment,
        negotiation_result=neg_result,
        patient_messages=patient_msgs,
    )
    scenario_log.append({"step": "decision", "result": decision_result})

    print(f"  → Action: {decision_result.get('action_type')}")
    print(f"  → Zone: {decision_result.get('zone')}")
    print(f"  → Pending approval: {decision_result.get('pending_approval')}")

    # Step 5: Simulate coordinator approval for Zone 3
    if decision_result.get("pending_approval"):
        print("\n[Step 5] Coordinator reviewing Zone 3 action...")
        coordinator_decision = {
            "decision": "approved",
            "coordinator_id": "demo_coordinator",
            "notes": "Approved — book telehealth appointment with cardiology",
            "timestamp": datetime.utcnow().isoformat(),
        }
        print(f"  → Coordinator approved: {coordinator_decision['notes']}")

        # Book the appointment
        from db.tools import get_available_appointments, book_appointment
        available = get_available_appointments(specialty="Cardiology", urgency="urgent")
        if available:
            appt = available[0]
            booked = book_appointment(appt["id"], patient_id)
            scenario_log.append({"step": "appointment_booked", "result": booked})
            print(f"  → Appointment booked: {booked.get('provider_name')} at {booked.get('scheduled_date')} {booked.get('scheduled_time')}")
            print(f"  → Confirmation: {booked.get('confirmation_number')}")

            # Notify patient
            from db.tools import log_message
            notification = (
                f"Hi James, we've booked a telehealth appointment for you with "
                f"{booked.get('provider_name', 'your cardiologist')} on "
                f"{booked.get('scheduled_date')} at {booked.get('scheduled_time')}. "
                f"Confirmation: {booked.get('confirmation_number')}. "
                f"You'll receive a link via email. Please call 911 if symptoms worsen."
            )
            log_message(patient_id, "outbound", notification, agent_generated=True)
            log_agent_action(
                patient_id, "patient_notified",
                f"Patient notified of appointment: {booked.get('confirmation_number')}",
                zone=3,
                outcome="Appointment confirmed, patient notified",
                approved_by="demo_coordinator",
            )
            print(f"  → Patient notified via SMS")
        else:
            print("  → No available appointments found")

    print("\n" + "="*60)
    print("DEMO SCENARIO COMPLETE")
    print("="*60 + "\n")

    return {
        "patient_id": patient_id,
        "scenario_log": scenario_log,
        "final_risk": final_risk_assessment.get("risk_level", "HIGH"),
        "action_taken": decision_result.get("action_type", "unknown"),
        "zone": decision_result.get("zone", 1),
    }


if __name__ == "__main__":
    from db.database import init_db
    from dotenv import load_dotenv
    load_dotenv()
    init_db()
    run_demo_scenario()
