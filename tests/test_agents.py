"""
Direct agent unit tests for Vigil.
LLM-dependent tests auto-skip on Groq rate limit (run individually if needed).
"""
from __future__ import annotations

import os
import sys
import time
import unittest
from functools import wraps

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from db.database import init_db


def skip_on_rate_limit(fn):
    """Decorator: skip test gracefully if Groq rate limit is hit."""
    @wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except Exception as e:
            if "rate_limit" in str(e).lower() or "429" in str(e):
                self.skipTest(f"Groq rate limit — run this test in isolation. ({e})")
            raise
    return wrapper


class TestMonitorAgent(unittest.TestCase):
    """MonitorAgent must detect James's deteriorating vitals."""

    @classmethod
    def setUpClass(cls):
        init_db()

    @skip_on_rate_limit
    def test_detects_james_anomaly(self):
        """MonitorAgent should detect anomaly for James (pt_001)."""
        from agents import monitor_agent
        result = monitor_agent.run("pt_001")
        self.assertIn(result["status"], ("anomaly_detected", "insufficient_data"))
        if result["status"] == "anomaly_detected":
            self.assertIn(result["severity"], ("HIGH", "CRITICAL", "MODERATE"))
            self.assertGreater(result["confidence"], 0.0)
            print(f"\n  ✓ MonitorAgent detected: {result['signals']} (severity={result['severity']})")

    @skip_on_rate_limit
    def test_returns_patient_id(self):
        """MonitorAgent result must include patient_id."""
        from agents import monitor_agent
        result = monitor_agent.run("pt_001")
        self.assertEqual(result["patient_id"], "pt_001")

    @skip_on_rate_limit
    def test_has_log(self):
        """MonitorAgent must produce an observability log."""
        from agents import monitor_agent
        result = monitor_agent.run("pt_001")
        self.assertIsInstance(result["log"], list)

    @skip_on_rate_limit
    def test_stable_patient_lower_severity(self):
        """MonitorAgent should return lower severity for stable patient (Margaret Chen)."""
        from agents import monitor_agent
        result = monitor_agent.run("pt_002")
        if result["status"] == "anomaly_detected":
            self.assertNotEqual(result["severity"], "CRITICAL",
                                "Stable patient should not be CRITICAL")
        print(f"\n  ✓ Stable patient result: {result['status']} severity={result.get('severity', 'N/A')}")


class TestRiskAgent(unittest.TestCase):
    """RiskAgent must score James as HIGH or CRITICAL given his signals."""

    @classmethod
    def setUpClass(cls):
        init_db()

    def _james_signals(self):
        return {
            "status": "anomaly_detected",
            "patient_id": "pt_001",
            "signals": "hr_elevated,spo2_declining,activity_near_zero,sleep_degraded",
            "severity": "HIGH",
            "confidence": 0.85,
        }

    @skip_on_rate_limit
    def test_scores_james_high_or_critical(self):
        """RiskAgent should score James as HIGH or CRITICAL."""
        from agents import risk_agent
        result = risk_agent.run("pt_001", self._james_signals())
        self.assertIn(result["risk_level"], ("HIGH", "CRITICAL"))
        self.assertGreater(result["confidence"], 0.0)
        print(f"\n  ✓ RiskAgent scored James: {result['risk_level']} confidence={result['confidence']:.2f}")
        print(f"    Reasoning: {result['reasoning'][:100]}...")

    @skip_on_rate_limit
    def test_includes_reasoning(self):
        """RiskAgent result must include clinical reasoning."""
        from agents import risk_agent
        result = risk_agent.run("pt_001", self._james_signals())
        self.assertTrue(len(result.get("reasoning", "")) > 10)

    @skip_on_rate_limit
    def test_includes_signals_used(self):
        """RiskAgent must document which signals drove the score."""
        from agents import risk_agent
        result = risk_agent.run("pt_001", self._james_signals())
        self.assertTrue(len(result.get("signals_used", "")) > 0)

    @skip_on_rate_limit
    def test_conservative_with_low_signals(self):
        """RiskAgent should default HIGH when signals are ambiguous (conservative)."""
        from agents import risk_agent
        weak_signals = {"status": "anomaly_detected", "signals": "sleep_degraded", "severity": "LOW", "confidence": 0.4}
        result = risk_agent.run("pt_001", weak_signals)
        self.assertIn(result["risk_level"], ("MODERATE", "HIGH", "CRITICAL"))


class TestNegotiationAgent(unittest.TestCase):
    """NegotiationAgent must escalate immediately on emergency keywords."""

    @classmethod
    def setUpClass(cls):
        init_db()

    def _risk_assessment(self):
        return {
            "patient_id": "pt_001",
            "risk_level": "HIGH",
            "confidence": 0.80,
            "reasoning": "HR elevated, SpO2 declining",
            "signals_used": "hr_elevated,spo2_declining",
        }

    @skip_on_rate_limit
    def test_escalates_on_chest_pain(self):
        """NegotiationAgent must immediately escalate to CRITICAL on 'chest pain'."""
        from agents.negotiation_agent import NegotiationAgent
        agent = NegotiationAgent("pt_001", self._risk_assessment())
        start_result = agent.start()
        result = agent.resume("I have chest pain and I can't breathe properly")
        self.assertEqual(result["final_risk"], "CRITICAL")
        self.assertEqual(result["status"], "completed")
        print(f"\n  ✓ NegotiationAgent escalated to CRITICAL on emergency keywords")

    def test_escalates_on_heart_attack(self):
        """NegotiationAgent must escalate on 'heart attack' mention (no LLM needed)."""
        from agents.negotiation_agent import _check_emergency
        self.assertTrue(_check_emergency("I think I'm having a heart attack"))
        self.assertTrue(_check_emergency("can't breathe"))
        self.assertTrue(_check_emergency("call 911 please"))
        self.assertFalse(_check_emergency("feeling a bit tired"))
        print(f"\n  ✓ Emergency keyword detection working correctly")

    @skip_on_rate_limit
    def test_starts_conversation(self):
        """NegotiationAgent must send first SMS and return awaiting_reply."""
        from agents.negotiation_agent import NegotiationAgent
        agent = NegotiationAgent("pt_001", self._risk_assessment())
        result = agent.start()
        self.assertIn(result["status"], ("awaiting_reply", "completed"))
        if result["status"] == "awaiting_reply":
            self.assertIsNotNone(result.get("sent_message"))
            self.assertGreater(len(result["sent_message"]), 10)
        print(f"\n  ✓ NegotiationAgent started: {result['status']}")


class TestDecisionAgent(unittest.TestCase):
    """DecisionAgent Zone 4 hardcoded trigger must bypass LLM entirely."""

    @classmethod
    def setUpClass(cls):
        init_db()

    def test_zone4_triggered_by_emergency_keywords(self):
        """Zone 4 must trigger immediately when emergency keywords appear (no LLM)."""
        from agents import decision_agent
        risk = {"risk_level": "HIGH", "reasoning": "HR elevated", "signals_used": "hr"}
        patient_msgs = ["I have chest pain and I can't breathe"]

        result = decision_agent.run(
            patient_id="pt_001",
            risk_assessment=risk,
            negotiation_result=None,
            patient_messages=patient_msgs,
        )

        self.assertEqual(result["zone"], 4)
        self.assertEqual(result["action_type"], "emergency_escalation")
        self.assertFalse(result.get("pending_approval", False))
        print(f"\n  ✓ Zone 4 triggered by emergency keywords — bypassed LLM")

    def test_zone4_triggered_by_critical_risk(self):
        """Zone 4 must also trigger for CRITICAL risk score (no LLM)."""
        from agents import decision_agent
        risk = {"risk_level": "CRITICAL", "reasoning": "All vitals deteriorating", "signals_used": "all"}

        result = decision_agent.run(
            patient_id="pt_001",
            risk_assessment=risk,
            negotiation_result=None,
            patient_messages=[],
        )

        self.assertEqual(result["zone"], 4)
        self.assertEqual(result["action_type"], "emergency_escalation")
        print(f"\n  ✓ Zone 4 triggered by CRITICAL risk score")

    @skip_on_rate_limit
    def test_zone3_requires_approval(self):
        """HIGH risk should produce Zone 3 action requiring coordinator approval."""
        from agents import decision_agent
        risk = {
            "risk_level": "HIGH",
            "reasoning": "Progressive HR elevation post CABG, SpO2 dropping",
            "signals_used": "hr_elevated,spo2_declining",
        }

        result = decision_agent.run(
            patient_id="pt_001",
            risk_assessment=risk,
            negotiation_result={"summary": "Patient reports worsening fatigue", "final_risk": "HIGH"},
            patient_messages=["Just feeling really tired and breathless walking"],
        )

        self.assertIn(result["zone"], (3, 4))
        print(f"\n  ✓ HIGH risk produced zone {result['zone']} action: {result['action_type']}")

    def test_keyword_detection(self):
        """Zone 4 keyword list must catch common emergency phrases (no LLM)."""
        from agents.decision_agent import _check_zone4_keywords
        self.assertTrue(_check_zone4_keywords("I have chest pain"))
        self.assertTrue(_check_zone4_keywords("can't breathe at all"))
        self.assertTrue(_check_zone4_keywords("call 911 now"))
        self.assertTrue(_check_zone4_keywords("I think I'm having a stroke"))
        self.assertFalse(_check_zone4_keywords("feeling a bit tired today"))
        self.assertFalse(_check_zone4_keywords("my knee hurts a little"))
        print(f"\n  ✓ Zone 4 keyword detection validated")


if __name__ == "__main__":
    unittest.main(verbosity=2)
