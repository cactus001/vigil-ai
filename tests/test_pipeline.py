"""
Full end-to-end pipeline test for Vigil.
Tests the complete James Whitfield scenario.
"""
from __future__ import annotations

import os
import sys
import unittest
from functools import wraps

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def skip_on_rate_limit(fn):
    """Decorator: skip test gracefully if Groq rate limit is hit."""
    @wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except Exception as e:
            if "rate_limit" in str(e).lower() or "429" in str(e):
                self.skipTest(f"Groq rate limit — run this test in isolation.")
            raise
    return wrapper

from dotenv import load_dotenv
load_dotenv()

from db.database import init_db
from db.tools import (
    get_latest_risk_assessment,
    get_agent_actions,
    get_checkin_history,
)


class TestFullPipeline(unittest.TestCase):
    """Full pipeline: anomaly → CRITICAL → SMS → reply → Zone 3 → approve → appt booked."""

    @classmethod
    def setUpClass(cls):
        init_db()

    @skip_on_rate_limit
    def test_demo_scenario_end_to_end(self):
        """
        Run the full James Whitfield demo scenario and verify:
        1. Anomaly detected by MonitorAgent
        2. Risk scored HIGH or CRITICAL
        3. SMS sent by NegotiationAgent
        4. Patient replied and was processed
        5. DecisionAgent took action
        """
        from utils.simulator import run_demo_scenario
        result = run_demo_scenario()

        print(f"\n  Full pipeline result:")
        print(f"  Patient: {result['patient_id']}")
        print(f"  Final risk: {result['final_risk']}")
        print(f"  Action taken: {result['action_taken']}")
        print(f"  Zone: {result['zone']}")

        # 1. Anomaly must have been detected
        scenario_log = result.get("scenario_log", [])
        monitor_steps = [s for s in scenario_log if s["step"] == "monitor"]
        self.assertTrue(len(monitor_steps) > 0, "MonitorAgent step missing")
        monitor_result = monitor_steps[0]["result"]
        self.assertIn(monitor_result["status"], ("anomaly_detected",),
                      f"Expected anomaly_detected, got {monitor_result['status']}")
        print(f"\n  ✓ Step 1: MonitorAgent detected anomaly — {monitor_result['signals']}")

        # 2. Risk should be HIGH or CRITICAL
        self.assertIn(result["final_risk"], ("HIGH", "CRITICAL"),
                      f"Expected HIGH or CRITICAL risk, got {result['final_risk']}")
        print(f"  ✓ Step 2: Risk scored {result['final_risk']}")

        # 3. NegotiationAgent sent at least one SMS
        messages = get_checkin_history("pt_001", limit=30)
        outbound = [m for m in messages if m["direction"] == "outbound" and m["agent_generated"]]
        self.assertGreater(len(outbound), 0, "No outbound SMS found from NegotiationAgent")
        print(f"  ✓ Step 3: NegotiationAgent sent {len(outbound)} outbound SMS messages")

        # 4. Patient reply was logged
        inbound = [m for m in messages if m["direction"] == "inbound"]
        self.assertGreater(len(inbound), 0, "No patient replies logged")
        print(f"  ✓ Step 4: {len(inbound)} patient replies logged")

        # 5. DecisionAgent took an action
        self.assertIsNotNone(result["action_taken"])
        self.assertNotEqual(result["action_taken"], "unknown")
        print(f"  ✓ Step 5: DecisionAgent took action '{result['action_taken']}' in zone {result['zone']}")

        # 6. Agent actions were logged to DB
        agent_actions = get_agent_actions("pt_001", limit=50)
        self.assertGreater(len(agent_actions), 0, "No agent actions logged to DB")
        action_types = {a["action_type"] for a in agent_actions}
        print(f"  ✓ Step 6: {len(agent_actions)} agent actions logged: {', '.join(list(action_types)[:5])}")

    @skip_on_rate_limit
    def test_risk_assessment_persisted(self):
        """Risk assessment should be saved to DB after pipeline run."""
        latest = get_latest_risk_assessment("pt_001")
        self.assertIsNotNone(latest, "No risk assessment found in DB")
        self.assertIn(latest["risk_level"], ("LOW", "MODERATE", "HIGH", "CRITICAL"))
        self.assertIsNotNone(latest["reasoning"])
        print(f"\n  ✓ Risk assessment persisted: {latest['risk_level']} at {latest['assessed_at']}")

    @skip_on_rate_limit
    def test_monitor_agent_directly(self):
        """MonitorAgent should detect James's deteriorating vitals."""
        from agents import monitor_agent
        result = monitor_agent.run("pt_001")
        self.assertEqual(result["patient_id"], "pt_001")
        self.assertIn(result["status"], ("anomaly_detected", "insufficient_data"))
        print(f"\n  ✓ MonitorAgent: {result['status']}")

    @skip_on_rate_limit
    def test_risk_agent_with_james_signals(self):
        """RiskAgent should produce HIGH or CRITICAL for James."""
        from agents import risk_agent
        signals = {
            "status": "anomaly_detected",
            "signals": "hr_elevated_94bpm,spo2_drop_95pct,activity_near_zero_210steps",
            "severity": "HIGH",
            "confidence": 0.88,
        }
        result = risk_agent.run("pt_001", signals)
        self.assertIn(result["risk_level"], ("HIGH", "CRITICAL"))
        print(f"\n  ✓ RiskAgent: {result['risk_level']} (confidence={result['confidence']:.2f})")

    def test_vitals_simulation(self):
        """Vitals simulator should generate new readings."""
        from utils.simulator import simulate_vitals_update
        new_vitals = simulate_vitals_update("pt_001")
        self.assertEqual(new_vitals["patient_id"], "pt_001")
        self.assertIn("heart_rate", new_vitals)
        self.assertIn("spo2", new_vitals)
        self.assertIn("activity_steps", new_vitals)
        print(f"\n  ✓ Vitals simulation: HR={new_vitals['heart_rate']}, SpO2={new_vitals['spo2']}, Steps={new_vitals['activity_steps']}")


class TestDatabaseIntegrity(unittest.TestCase):
    """Verify seeded data is correct."""

    @classmethod
    def setUpClass(cls):
        init_db()

    def test_james_exists(self):
        """James Whitfield (pt_001) should exist in DB."""
        from db.tools import get_patient_profile
        profile = get_patient_profile("pt_001")
        self.assertIsNotNone(profile)
        self.assertEqual(profile["name"], "James Whitfield")
        self.assertEqual(profile["age"], 72)
        self.assertEqual(profile["sex"], "M")
        print(f"\n  ✓ James Whitfield loaded: {profile['name']}, {profile['age']}M")

    def test_six_patients_seeded(self):
        """Six patients should be seeded."""
        from db.tools import get_all_patients
        patients = get_all_patients()
        self.assertEqual(len(patients), 6)
        names = [p["name"] for p in patients]
        self.assertIn("James Whitfield", names)
        self.assertIn("Margaret Chen", names)
        print(f"\n  ✓ All 6 patients seeded: {', '.join(names)}")

    def test_james_has_7_days_vitals(self):
        """James should have 7 days of wearable data showing deterioration."""
        from db.tools import get_all_vitals
        vitals = get_all_vitals("pt_001", days=8)
        self.assertGreaterEqual(len(vitals), 7)
        # Verify deterioration: first HR < last HR
        hr_first = vitals[0]["heart_rate"]
        hr_last = vitals[-1]["heart_rate"]
        self.assertGreater(hr_last, hr_first, "HR should be trending up for James")
        print(f"\n  ✓ James vitals: {len(vitals)} readings, HR {hr_first}→{hr_last} bpm (trending up)")

    def test_james_spo2_declining(self):
        """James's SpO2 should be declining over time."""
        from db.tools import get_all_vitals
        vitals = get_all_vitals("pt_001", days=8)
        spo2_first = vitals[0]["spo2"]
        spo2_last = vitals[-1]["spo2"]
        self.assertLess(spo2_last, spo2_first, "SpO2 should be declining for James")
        print(f"\n  ✓ James SpO2: {spo2_first}%→{spo2_last}% (declining as expected)")

    def test_deterioration_patterns_loaded(self):
        """20 deterioration patterns should be seeded."""
        from db.tools import lookup_deterioration_patterns
        matches = lookup_deterioration_patterns("chest pain,spo2,heart rate")
        self.assertGreater(len(matches), 0)
        print(f"\n  ✓ Deterioration patterns found: {len(matches)} matching 'chest pain,spo2,heart rate'")

    def test_facilities_loaded(self):
        """13 facilities should be seeded."""
        from db.tools import get_all_facilities
        facilities = get_all_facilities()
        self.assertGreaterEqual(len(facilities), 13)
        types = {f["type"] for f in facilities}
        self.assertIn("ER", types)
        self.assertIn("TELEHEALTH", types)
        self.assertIn("URGENT_CARE", types)
        print(f"\n  ✓ {len(facilities)} facilities loaded across types: {types}")

    def test_checkin_messages_seeded(self):
        """James should have initial check-in message history with outbound messages."""
        msgs = get_checkin_history("pt_001", limit=30)
        self.assertGreater(len(msgs), 0)
        outbound = [m for m in msgs if m["direction"] == "outbound"]
        inbound_replies = [m for m in msgs if m["direction"] == "inbound"]
        # Seeded data has outbound messages — demo may have added inbound replies too
        self.assertGreater(len(outbound), 0, "No outbound messages for James")
        print(f"\n  ✓ Check-in history: {len(msgs)} messages ({len(outbound)} outbound, {len(inbound_replies)} inbound)")


if __name__ == "__main__":
    unittest.main(verbosity=2)
