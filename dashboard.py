"""
Vigil — Care Coordinator Dashboard
Matches design mockup exactly.
"""
from __future__ import annotations

import hashlib
import html as _html
import os
from datetime import datetime, timedelta

import streamlit as st
from dotenv import load_dotenv

load_dotenv()

st.set_page_config(
    page_title="Vigil — Care Coordinator",
    layout="wide",
    initial_sidebar_state="expanded",
)

from db.database import init_db
from db.tools import (
    get_all_patients, get_patient_profile, get_all_vitals,
    get_vitals_trend, get_checkin_history, get_agent_actions,
    get_latest_risk_assessment, log_agent_action,
    get_available_appointments, book_appointment,
)

init_db()

# ── Constants ─────────────────────────────────────────────────────────────────

COORDINATOR = {"name": "Rina Mehta, RN", "role": "Care Coordinator · on shift", "initials": "RM"}

RISK_COLOR  = {"CRITICAL": "#dc2626", "HIGH": "#d97706", "MODERATE": "#6b7280", "LOW": "#16a34a"}
RISK_BG     = {"CRITICAL": "#fef2f2", "HIGH": "#fff7ed", "MODERATE": "#f9fafb", "LOW": "#f0fdf4"}
RISK_BORDER = {"CRITICAL": "#fecaca", "HIGH": "#fed7aa", "MODERATE": "#e5e7eb", "LOW": "#bbf7d0"}

ZONE_LBL    = {1: "Z1 · Auto", 2: "Z2 · Advisory", 3: "Z3 · Approval", 4: "Z4 · Emergency"}
ZONE_COLOR  = {1: "#16a34a", 2: "#2563eb", 3: "#d97706", 4: "#dc2626"}
ZONE_CSS    = {1: "fz1", 2: "fz2", 3: "fz3", 4: "fz4"}

VITAL_ICON  = {"heart_rate": "♡", "spo2": "◎", "respiratory_rate": "≋", "sleep_score": "☽", "activity_steps": "↑"}
VITAL_LBL   = {"heart_rate": "HEART RATE", "spo2": "SPO₂", "respiratory_rate": "RESP RATE",
               "sleep_score": "SLEEP SCORE", "activity_steps": "ACTIVITY"}
VITAL_UNIT  = {"heart_rate": "bpm", "spo2": "%", "respiratory_rate": "/min", "sleep_score": "", "activity_steps": "steps"}

if "selected_patient" not in st.session_state:
    st.session_state.selected_patient = "pt_001"

# ── CSS ───────────────────────────────────────────────────────────────────────

st.html("""<style>
/* ── Base ── */
html,body,[class*="css"]{font-family:-apple-system,BlinkMacSystemFont,'Inter','Segoe UI',sans-serif!important;background:#f1f3f5!important;}
.main{padding-top:0!important;}
.block-container{padding:0!important;max-width:100%!important;}
header[data-testid="stHeader"]{display:none!important;}
footer{display:none!important;}

/* ── Sidebar ── */
section[data-testid="stSidebar"]{background:#fff!important;border-right:1px solid #e5e7eb!important;min-width:248px!important;max-width:256px!important;}
section[data-testid="stSidebar"]>div:first-child{padding:0!important;overflow-y:auto;}

/* Sidebar buttons become invisible touch targets */
div[data-testid="stSidebar"] .stButton>button{
    text-align:left!important;background:transparent!important;border:none!important;
    border-radius:0!important;padding:7px 14px 2px!important;
    font-weight:600!important;font-size:0.82rem!important;color:#111827!important;
    line-height:1.3!important;height:auto!important;min-height:0!important;
    box-shadow:none!important;width:100%!important;justify-content:flex-start!important;
}
div[data-testid="stSidebar"] .stButton>button:hover{background:#f9fafb!important;}
div[data-testid="stSidebar"] .stButton>button[kind="primary"]{
    color:#1d4ed8!important;background:#eff6ff!important;
}

/* ── Columns gap reset ── */
div[data-testid="stHorizontalBlock"]{gap:0!important;}
div[data-testid="column"]{padding:0!important;}

/* ── Nav ── */
.vnav{display:flex;align-items:center;gap:12px;padding:9px 18px;background:#fff;border-bottom:1px solid #e5e7eb;position:sticky;top:0;z-index:200;}
.vnav-logo{font-weight:700;font-size:0.92rem;color:#111827;display:flex;align-items:center;gap:8px;white-space:nowrap;}
.vnav-dot{width:14px;height:14px;border-radius:50%;border:2px solid #111827;display:flex;align-items:center;justify-content:center;}
.vnav-dot-inner{width:5px;height:5px;border-radius:50%;background:#111827;}
.vnav-fac{font-size:0.69rem;color:#16a34a;background:#f0fdf4;border:1px solid #bbf7d0;border-radius:20px;padding:2px 9px;display:flex;align-items:center;gap:4px;white-space:nowrap;}
.vnav-search{flex:1;max-width:440px;background:#f3f4f6;border:1px solid #e5e7eb;border-radius:7px;padding:7px 12px;font-size:0.79rem;color:#9ca3af;display:flex;align-items:center;justify-content:space-between;gap:8px;}
.vnav-kbd{background:#e5e7eb;border-radius:3px;padding:1px 5px;font-size:0.65rem;color:#6b7280;font-family:monospace;}
.vnav-time{font-size:0.71rem;color:#6b7280;text-align:right;line-height:1.35;white-space:nowrap;}
.vnav-time strong{font-size:1.1rem;font-weight:700;color:#111827;display:block;line-height:1.1;}
.vnav-bell{font-size:1rem;color:#6b7280;cursor:pointer;position:relative;}
.vnav-avatar{width:32px;height:32px;border-radius:50%;background:#1e3a5f;color:#fff;font-size:0.64rem;font-weight:700;display:flex;align-items:center;justify-content:center;flex-shrink:0;}
.vnav-who{font-size:0.71rem;line-height:1.35;}
.vnav-name{font-weight:600;color:#111827;}
.vnav-role{color:#6b7280;}

/* ── Patient panel ── */
.pp-hdr{font-size:0.6rem;font-weight:700;letter-spacing:0.09em;text-transform:uppercase;color:#6b7280;padding:13px 14px 5px;display:flex;justify-content:space-between;align-items:center;}
.pp-cnt{background:#374151;color:#fff;border-radius:20px;padding:1px 7px;font-size:0.58rem;}
.pp-filters{display:flex;flex-wrap:wrap;gap:4px;padding:4px 10px 9px;}
.pp-chip{font-size:0.66rem;font-weight:500;border-radius:20px;padding:2px 9px;border:1px solid #e5e7eb;background:#fff;color:#374151;white-space:nowrap;cursor:pointer;}
.pp-chip-on{background:#111827!important;color:#fff!important;border-color:#111827!important;}
.pp-chip-r{color:#dc2626!important;border-color:#fecaca!important;background:#fef2f2!important;}
.pp-grp{font-size:0.6rem;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;padding:7px 14px 2px;display:flex;align-items:center;gap:5px;}
.pp-grp-critical{color:#dc2626;}
.pp-grp-high{color:#374151;}
.pp-grp-moderate,.pp-grp-low{color:#6b7280;}
.pp-tag{display:inline-block;font-size:0.56rem;font-weight:700;letter-spacing:0.03em;text-transform:uppercase;border-radius:3px;padding:1px 5px;margin-left:5px;vertical-align:middle;}
.pp-tag-e{background:#fef2f2;color:#dc2626;}
.pp-tag-a{background:#fff7ed;color:#d97706;}
.pp-sub{font-size:0.68rem;color:#6b7280;padding:1px 14px 7px;border-bottom:1px solid #f3f4f6;line-height:1.4;}
.pp-new{color:#2563eb;font-weight:600;}
.pp-legend{display:flex;gap:10px;padding:10px 14px;font-size:0.65rem;color:#6b7280;align-items:center;}
.pp-ld{width:7px;height:7px;border-radius:50%;display:inline-block;flex-shrink:0;}
.pp-ld-f{border:none;}
.pp-ld-e{border:1.5px solid #6b7280;background:transparent;}

/* ── Main area wrapper ── */
.main-wrap{background:#f1f3f5;padding:0;}

/* ── Patient header ── */
.pt-hdr{background:#fff;border-bottom:1px solid #e5e7eb;padding:16px 20px 14px;}
.pt-name-row{display:flex;align-items:center;justify-content:space-between;margin-bottom:11px;}
.pt-name{font-size:1.45rem;font-weight:700;color:#111827;display:flex;align-items:center;gap:9px;}
.rp{display:inline-flex;align-items:center;gap:5px;font-size:0.66rem;font-weight:700;letter-spacing:0.04em;text-transform:uppercase;border-radius:20px;padding:3px 10px;}
.rp-CRITICAL{background:#fef2f2;color:#dc2626;border:1px solid #fecaca;}
.rp-HIGH{background:#fff7ed;color:#d97706;border:1px solid #fed7aa;}
.rp-MODERATE{background:#f9fafb;color:#6b7280;border:1px solid #e5e7eb;}
.rp-LOW{background:#f0fdf4;color:#16a34a;border:1px solid #bbf7d0;}
.rp-dot{width:7px;height:7px;border-radius:50%;flex-shrink:0;}
.pt-actions{display:flex;align-items:center;gap:6px;}
.pt-btn{display:inline-flex;align-items:center;gap:5px;border:1px solid #d1d5db;border-radius:6px;padding:6px 13px;font-size:0.77rem;font-weight:500;color:#374151;background:#fff;cursor:pointer;white-space:nowrap;}
.pt-btn-icon{width:28px;height:28px;border:1px solid #d1d5db;border-radius:6px;display:inline-flex;align-items:center;justify-content:center;color:#374151;cursor:pointer;font-size:0.9rem;background:#fff;}
.pt-meta{display:flex;flex-wrap:wrap;gap:22px;}
.pm-i{display:flex;flex-direction:column;gap:2px;}
.pm-l{font-size:0.57rem;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:#9ca3af;}
.pm-v{font-size:0.8rem;font-weight:500;color:#111827;}

/* ── Alert banner ── */
.al-wrap{margin:10px 20px 0;}
.al-box{border-radius:6px;padding:11px 15px;}
.al-HIGH{background:#fffbeb;border:1px solid #fcd34d;}
.al-CRITICAL{background:#fef2f2;border:1px solid #fca5a5;}
.al-top{display:flex;align-items:center;gap:8px;font-size:0.75rem;font-weight:600;margin-bottom:4px;}
.al-top-HIGH{color:#d97706;}
.al-top-CRITICAL{color:#dc2626;}
.al-agent{font-size:0.62rem;background:#f3f4f6;border-radius:10px;padding:2px 7px;color:#6b7280;font-weight:500;}
.al-body{font-size:0.75rem;color:#374151;line-height:1.45;}

/* ── Zone 3 card ── */
.z3{border:1.5px solid #fcd34d;border-radius:8px;margin:10px 20px;background:#fff;padding:18px 20px;}
.z3-top{display:flex;align-items:center;justify-content:space-between;margin-bottom:13px;}
.z3-tl{display:flex;align-items:center;gap:10px;}
.z3-pill{background:#fff7ed;color:#d97706;border:1px solid #fed7aa;border-radius:20px;font-size:0.63rem;font-weight:700;padding:3px 10px;white-space:nowrap;}
.z3-conf{font-size:0.67rem;color:#6b7280;display:flex;align-items:center;gap:5px;}
.z3-hint{font-size:0.67rem;color:#6b7280;display:flex;align-items:center;gap:5px;white-space:nowrap;}
.z3-reddot{width:7px;height:7px;border-radius:50%;background:#dc2626;display:inline-block;flex-shrink:0;}
.z3-title{font-size:1.22rem;font-weight:400;color:#111827;margin-bottom:15px;line-height:1.3;}
.z3-title strong{font-weight:700;}
.z3-row{display:flex;gap:14px;margin-bottom:11px;align-items:flex-start;}
.z3-lbl{font-size:0.57rem;font-weight:700;letter-spacing:0.1em;text-transform:uppercase;color:#9ca3af;min-width:88px;flex-shrink:0;padding-top:2px;line-height:1.4;}
.z3-body{font-size:0.79rem;color:#374151;line-height:1.5;}
.z3-body ol{margin:2px 0 0;padding-left:18px;}
.z3-body li{margin-bottom:4px;}
.z3-btns{display:flex;align-items:center;gap:8px;margin-top:17px;}
.z3-hints{display:flex;align-items:center;gap:6px;margin-left:auto;}
.z3-hint-k{font-size:0.6rem;color:#9ca3af;display:flex;align-items:center;gap:3px;}
.z3-kbdkey{background:#f3f4f6;border:1px solid #e5e7eb;border-radius:3px;padding:1px 4px;font-family:monospace;font-size:0.58rem;color:#6b7280;}

/* ── Section separator ── */
.sep{height:8px;background:#f1f3f5;}

/* ── Activity feed ── */
.feed-hdr-row{display:flex;align-items:center;justify-content:space-between;padding:14px 20px 0;background:#fff;}
.feed-title{font-size:0.95rem;font-weight:700;color:#111827;}
.feed-area{background:#fff;padding:0 20px;}
.feed-item{padding:11px 0;border-bottom:1px solid #f3f4f6;}
.feed-arow{display:flex;align-items:center;justify-content:space-between;margin-bottom:4px;}
.feed-al{display:flex;align-items:center;gap:6px;}
.feed-dot{width:7px;height:7px;border-radius:50%;flex-shrink:0;}
.feed-dot-h{border:1.5px solid #9ca3af;background:transparent;}
.feed-aname{font-size:0.63rem;font-weight:700;letter-spacing:0.07em;color:#6b7280;}
.feed-zb{font-size:0.59rem;font-weight:600;border-radius:10px;padding:2px 7px;}
.fz1{background:#f0fdf4;color:#16a34a;}
.fz2{background:#eff6ff;color:#2563eb;}
.fz3{background:#fff7ed;color:#d97706;}
.fz4{background:#fef2f2;color:#dc2626;}
.feed-ts{font-size:0.63rem;color:#9ca3af;white-space:nowrap;}
.feed-ft{font-size:0.83rem;font-weight:600;color:#111827;margin-bottom:2px;}
.feed-fd{font-size:0.73rem;color:#6b7280;line-height:1.4;}

/* ── SMS bubbles ── */
.sms-row{padding:8px 0;border-bottom:1px solid #f3f4f6;}
.sms-meta{display:flex;align-items:center;gap:6px;margin-bottom:5px;font-size:0.64rem;color:#9ca3af;}
.av-pt{width:25px;height:25px;border-radius:50%;background:#e5e7eb;color:#374151;font-size:0.57rem;font-weight:700;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;}
.av-vg{width:25px;height:25px;border-radius:50%;background:#374151;color:#fff;font-size:0.6rem;font-weight:700;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;}
.bbl-pt{background:#f3f4f6;color:#111827;border-radius:2px 12px 12px 12px;padding:9px 13px;font-size:0.8rem;line-height:1.45;max-width:90%;display:inline-block;}
.bbl-vg{background:#374151;color:#fff;border-radius:12px 12px 12px 2px;padding:9px 13px;font-size:0.8rem;line-height:1.45;max-width:90%;display:inline-block;}

/* ── Right rail ── */
.rr{background:#fff;border-left:1px solid #e5e7eb;padding:0 14px;min-height:100vh;}
.rr-hdr{font-size:0.59rem;font-weight:700;letter-spacing:0.1em;text-transform:uppercase;color:#6b7280;display:flex;justify-content:space-between;align-items:center;padding:13px 0 7px;}
.rr-link{font-size:0.67rem;color:#2563eb;font-weight:500;text-transform:none;letter-spacing:0;}
.rr-stream{font-size:0.62rem;color:#16a34a;font-weight:500;text-transform:none;letter-spacing:0;}

/* ── Vital card ── */
.vc{border:1px solid #e5e7eb;border-radius:8px;padding:11px 12px 8px;background:#fff;margin-bottom:8px;}
.vc-name{font-size:0.59rem;font-weight:600;letter-spacing:0.06em;text-transform:uppercase;color:#6b7280;margin-bottom:3px;}
.vc-val{font-size:1.45rem;font-weight:700;color:#111827;line-height:1.1;}
.vc-unit{font-size:0.7rem;color:#6b7280;font-weight:400;}
.vc-tr-up{font-size:0.67rem;font-weight:600;color:#dc2626;}
.vc-tr-dn{font-size:0.67rem;font-weight:600;color:#dc2626;}
.vc-tr-ok{font-size:0.67rem;font-weight:600;color:#16a34a;}
.vc-base{font-size:0.59rem;color:#9ca3af;margin-top:2px;}

/* ── Care plan ── */
.cp-item{display:flex;align-items:center;justify-content:space-between;padding:7px 0;border-bottom:1px solid #f3f4f6;}
.cp-l{display:flex;align-items:center;gap:7px;font-size:0.76rem;}
.cp-box{width:14px;height:14px;border-radius:3px;border:1.5px solid #d1d5db;display:inline-block;flex-shrink:0;}
.cp-box-done{background:#0f766e;border-color:#0f766e;display:inline-flex;align-items:center;justify-content:center;font-size:0.55rem;color:#fff;}
.cp-name{color:#111827;font-weight:500;}
.cp-done-name{color:#9ca3af;text-decoration:line-through;font-weight:400;}
.cp-stat{font-size:0.67rem;color:#9ca3af;}
.cp-stat-p{color:#d97706;}

/* ── Audit ── */
.au-item{display:flex;gap:8px;padding:5px 0;border-bottom:1px solid #f3f4f6;}
.au-time{font-size:0.62rem;color:#9ca3af;min-width:30px;flex-shrink:0;padding-top:2px;font-variant-numeric:tabular-nums;}
.au-body{}
.au-act{font-size:0.73rem;color:#111827;font-weight:500;}
.au-agt{font-size:0.63rem;color:#6b7280;}

/* ── Tabs tweak ── */
div[data-testid="stTabs"] [data-baseweb="tab-list"]{background:#fff!important;border-bottom:1px solid #e5e7eb!important;padding:0 20px!important;gap:4px!important;}
div[data-testid="stTabs"] button[role="tab"]{font-size:0.77rem!important;padding:8px 10px!important;color:#6b7280!important;border-bottom:2px solid transparent!important;}
div[data-testid="stTabs"] button[role="tab"][aria-selected="true"]{color:#111827!important;font-weight:600!important;border-bottom-color:#111827!important;}
div[data-testid="stTabs"] [data-baseweb="tab-panel"]{padding:0!important;}

/* ── Run button ── */
.stButton>button[kind="primary"]{background:#111827!important;border-color:#111827!important;color:#fff!important;font-size:0.79rem!important;border-radius:6px!important;}
</style>""")

# ── Helpers ───────────────────────────────────────────────────────────────────

def mrn(pid: str) -> str:
    return f"MRN-{int(hashlib.md5(pid.encode()).hexdigest()[:5], 16) % 90000 + 10000}"

def discharge_day(p: dict) -> int:
    d = p.get("discharge_date", "")
    if not d:
        return 0
    try:
        return max(0, (datetime.utcnow() - datetime.strptime(d[:10], "%Y-%m-%d")).days)
    except Exception:
        return 0

def ago(ts: str) -> str:
    if not ts:
        return ""
    try:
        dt  = datetime.fromisoformat(str(ts).replace("Z", "").split(".")[0])
        sec = int((datetime.utcnow() - dt).total_seconds())
        if sec < 60:   return "just now"
        if sec < 3600: return f"{sec // 60}m ago"
        if sec < 86400: return f"{sec // 3600}h ago"
        return f"{sec // 86400}d ago"
    except Exception:
        return ""

def hhmm(ts: str) -> str:
    if not ts:
        return ""
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "").split(".")[0]).strftime("%H:%M")
    except Exception:
        return ""

def spark(vals: list, w: int = 78, h: int = 26, color: str = "#dc2626", sw: float = 1.5) -> str:
    v = [float(x) for x in vals if x is not None]
    if len(v) < 2:
        return f'<svg width="{w}" height="{h}"></svg>'
    mn, mx = min(v), max(v)
    r = (mx - mn) or 1.0
    pts = [(i / (len(v) - 1) * w, h - (x - mn) / r * (h - 4) - 2) for i, x in enumerate(v)]
    pd  = "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in pts)
    fd  = pd + f" L {w} {h} L 0 {h} Z"
    return (
        f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg" style="display:block">'
        f'<path d="{fd}" fill="{color}" fill-opacity="0.08"/>'
        f'<path d="{pd}" stroke="{color}" stroke-width="{sw}" fill="none" stroke-linecap="round" stroke-linejoin="round"/>'
        f'</svg>'
    )

def tr_html(pct: float | None, metric: str = "") -> str:
    if pct is None: return ""
    arrow = "↑" if pct > 0 else "↓"
    bad = (pct > 0 and metric in ("heart_rate", "respiratory_rate")) or \
          (pct < 0 and metric in ("spo2", "sleep_score", "activity_steps"))
    cls = "vc-tr-dn" if bad else ("vc-tr-up" if pct > 0 else "vc-tr-ok")
    return f'<span class="{cls}">{arrow}{abs(pct):.1f}%</span>'

def zone_of(action_type: str, zone: int | None) -> int:
    if zone: return int(zone)
    at = action_type.lower()
    if "emergency" in at: return 4
    if any(k in at for k in ("telehealth", "escalate", "contact_family", "zone3")): return 3
    if any(k in at for k in ("sms", "negotiation", "risk_updated", "outreach", "coordinator")): return 2
    return 1

def agent_lbl(action_type: str) -> str:
    at = action_type.lower()
    if any(k in at for k in ("monitor", "anomaly", "signal", "check_in", "daily")): return "@MONITORAGENT"
    if any(k in at for k in ("risk", "scored")):                                    return "@RISKAGENT"
    if any(k in at for k in ("sms", "negotiation", "outreach", "patient_sms")):     return "@NEGOTIATIONAGENT"
    if any(k in at for k in ("decision", "telehealth", "book", "triage")):          return "@TRIAGEAGENT"
    if any(k in at for k in ("coordinator", "approved", "override")):               return "@COORDINATOR"
    if "emergency" in at:                                                            return "@EMERGENCY"
    return "@AGENT"

def action_title(at: str) -> str:
    M = {
        "anomaly_detected":              "Anomaly detected",
        "anomaly_detected_fallback":     "Anomaly detected",
        "insufficient_signal":           "Insufficient signal",
        "risk_scored":                   "Risk updated to HIGH",
        "risk_node_run":                 "Risk scored",
        "risk_updated_mid_conversation": "Risk updated mid-conversation",
        "sms_sent":                      "Outreach initiated",
        "negotiation_started":           "Outreach initiated",
        "negotiation_completed":         "Conversation concluded",
        "patient_sms_received":          "Patient replied",
        "emergency_escalation":          "Emergency escalation triggered",
        "zone3_interrupt":               "Action awaiting approval",
        "coordinator_approved":          "Action approved",
        "coordinator_notified":          "Coordinator notified",
        "coordinator_override":          "Action overridden",
        "decision_completed":            "Decision recorded",
        "monitor_run":                   "Monitor completed",
        "daily_check_in":                "Daily check-in scheduled",
    }
    return M.get(at, at.replace("_", " ").title())

def care_plan(patient: dict) -> list[dict]:
    diag = patient.get("diagnosis", "").lower()
    day  = discharge_day(patient)
    items = [
        {"name": "Daily SMS check-in",        "done": True,  "status": "8:00 AM"},
        {"name": "Cardio follow-up",           "done": False, "status": "Pending approval", "pending": True},
    ]
    if any(k in diag for k in ("cardiac", "cabg", "heart", "coronary")):
        items.append({"name": "Cardiology review", "done": False, "status": f"Day {max(day + 3, 7)}"})
    else:
        items.append({"name": "PT consult",       "done": False, "status": "Day 7"})
    items.append({"name": "Discharge from monitoring", "done": False, "status": "Day 14"})
    return items

# ── Data ──────────────────────────────────────────────────────────────────────

@st.cache_data(ttl=30)
def all_patients_data():
    ps = get_all_patients()
    out = []
    for p in ps:
        risk    = get_latest_risk_assessment(p["id"]) or {}
        actions = get_agent_actions(p["id"], limit=6)
        vitals  = get_all_vitals(p["id"], days=7)
        out.append({**p, "_risk": risk, "_actions": actions, "_vitals": vitals})
    return out

@st.cache_data(ttl=15)
def patient_detail(pid: str):
    profile  = get_patient_profile(pid) or {}
    vitals   = get_all_vitals(pid, days=7)
    trend    = get_vitals_trend(pid)
    messages = get_checkin_history(pid, limit=30)
    actions  = get_agent_actions(pid, limit=40)
    risk     = get_latest_risk_assessment(pid) or {}
    return profile, vitals, trend, messages, actions, risk

def merged_feed(messages, actions):
    items = []
    for m in messages:
        items.append({"_type": "sms",   "_ts": m.get("sent_at", ""),   **m})
    for a in actions:
        items.append({"_type": "agent", "_ts": a.get("taken_at", ""), **a})
    items.sort(key=lambda x: x["_ts"] or "", reverse=True)
    return items

# ══════════════════════════════════════════════════════════════════════════════
# RENDER
# ══════════════════════════════════════════════════════════════════════════════

patients = all_patients_data()

# ── Top nav ───────────────────────────────────────────────────────────────────

now = datetime.utcnow()
st.html(
    '<div class="vnav">'
    '<div class="vnav-logo">'
    '<div class="vnav-dot"><div class="vnav-dot-inner"></div></div>'
    'Vigil'
    '<span class="vnav-fac">&#9679; Live &nbsp;·&nbsp; Mercy West</span>'
    '</div>'
    '<div class="vnav-search">'
    '<span>&#128269;&nbsp; Search patients, MRN, procedure…</span>'
    '<span class="vnav-kbd">⌘K</span>'
    '</div>'
    '<div style="flex:1"></div>'
    f'<div class="vnav-time"><strong>{now.strftime("%H:%M")}</strong>UTC &nbsp;·&nbsp; auto-refresh 30s</div>'
    '<div class="vnav-bell">&#128276;</div>'
    '<div style="display:flex;align-items:center;gap:8px">'
    f'<div class="vnav-avatar">{COORDINATOR["initials"]}</div>'
    '<div class="vnav-who">'
    f'<div class="vnav-name">{COORDINATOR["name"]}</div>'
    f'<div class="vnav-role">{COORDINATOR["role"]}</div>'
    '</div></div></div>'
)

# ── Sidebar ───────────────────────────────────────────────────────────────────

total      = len(patients)
n_crit     = sum(1 for p in patients if (p["_risk"] or {}).get("risk_level") == "CRITICAL")
n_high     = sum(1 for p in patients if (p["_risk"] or {}).get("risk_level") == "HIGH")
n_mod      = sum(1 for p in patients if (p["_risk"] or {}).get("risk_level") == "MODERATE")
n_stable   = sum(1 for p in patients if (p["_risk"] or {}).get("risk_level") in ("LOW", None))
n_review   = n_crit + n_high

with st.sidebar:
    st.html(
        f'<div class="pp-hdr">Patient Panel <span class="pp-cnt">{total}</span></div>'
        f'<div class="pp-filters">'
        f'<span class="pp-chip pp-chip-on">All {total}</span>'
        f'<span class="pp-chip pp-chip-r">&#9679; Needs review {n_review}</span>'
        f'<span class="pp-chip pp-chip-r">&#9679; Critical {n_crit}</span>'
        f'<span class="pp-chip">Watching {n_high}</span>'
        f'<span class="pp-chip">Stable {n_mod + n_stable}</span>'
        f'</div>'
    )

    ORDER = [("CRITICAL","critical"), ("HIGH","high"), ("MODERATE","moderate"), ("LOW","low")]
    for level, css in ORDER:
        group = [p for p in patients if (p["_risk"] or {}).get("risk_level") == level]
        if level == "LOW":
            group += [p for p in patients if not (p["_risk"] or {}).get("risk_level")]
        if not group:
            continue
        dot = "&#9679;" if level in ("CRITICAL", "HIGH") else "&#9675;"
        display = level if level != "LOW" else "STABLE"
        st.html(f'<div class="pp-grp pp-grp-{css}">{dot} {display} {len(group)}</div>')

        for p in group:
            pid      = p["id"]
            name     = p["name"]
            age      = p.get("age", "")
            sex      = "M" if str(p.get("sex", "")).startswith("M") else "F"
            diag     = (p.get("diagnosis") or "")[:30]
            day      = discharge_day(p)
            actions  = p["_actions"]
            latest   = actions[0].get("taken_at", "") if actions else ""
            time_ago = ago(latest)
            rc       = RISK_COLOR.get(level, "#9ca3af")
            hr_vals  = [v["heart_rate"] for v in p["_vitals"] if v.get("heart_rate")]
            sp_html  = spark(hr_vals[-10:], 56, 20, rc) if len(hr_vals) >= 2 else ""

            has_pend = any(a.get("zone") == 3 and "pending" in (a.get("outcome") or "").lower() for a in actions)
            has_emrg = any("emergency" in (a.get("action_type") or "") for a in actions[:3])
            tag = ""
            if has_emrg:
                tag = '<span class="pp-tag pp-tag-e">ESCALATING</span>'
            elif has_pend or level == "HIGH":
                tag = '<span class="pp-tag pp-tag-a">APPROVAL</span>'

            new_count = sum(1 for a in actions if "m ago" in ago(a.get("taken_at","")) and int(ago(a.get("taken_at","")).replace("m ago","").strip() or "99") < 120)
            new_html  = f' · <span class="pp-new">{new_count} new</span>' if new_count else ""
            is_sel    = st.session_state.selected_patient == pid

            col_n, col_sp = st.columns([4, 1], gap="small")
            with col_n:
                lbl = f"{'▸ ' if is_sel else ''}{name}"
                if st.button(lbl, key=f"pt_{pid}", use_container_width=True,
                             type="primary" if is_sel else "secondary"):
                    st.session_state.selected_patient = pid
                    st.cache_data.clear()
                    st.rerun()
            with col_sp:
                st.html(sp_html)

            st.html(
                f'<div class="pp-sub">'
                f'{age}{sex} · {_html.escape(diag)}{tag}<br>'
                f'Day {day} · {time_ago}{new_html}'
                f'</div>'
            )

    # Legend
    st.html(
        '<div class="pp-legend">'
        '<div class="pp-ld pp-ld-f" style="background:#dc2626"></div> Critical &nbsp;'
        '<div class="pp-ld pp-ld-f" style="background:#d97706"></div> High &nbsp;'
        '<div class="pp-ld pp-ld-e"></div> Mod &nbsp;'
        '<div class="pp-ld pp-ld-e"></div> Stable'
        '</div>'
    )
    st.html("<div style='height:8px'></div>")
    if st.button("↻  Refresh", use_container_width=True, key="refresh_all"):
        st.cache_data.clear()
        st.rerun()

# ── Patient detail ────────────────────────────────────────────────────────────

pid = st.session_state.selected_patient
profile, vitals, trend, messages, actions, risk = patient_detail(pid)

rl     = (risk or {}).get("risk_level", "LOW")
rconf  = (risk or {}).get("confidence", 0.0)
rreason= (risk or {}).get("reasoning", "")

pending_z3 = next(
    (a for a in actions if a.get("zone") == 3 and "pending" in (a.get("outcome") or "").lower()),
    None,
)

# ── Two columns: main | right rail ───────────────────────────────────────────

col_main, col_rr = st.columns([2.65, 1.1], gap="small")

# ════════════════════════
# MAIN COLUMN
# ════════════════════════
with col_main:

    # ── Patient header ────────────────────────────────────────────────────────
    name     = profile.get("name", "Unknown")
    age      = profile.get("age", "")
    sex      = "M" if str(profile.get("sex","")).startswith("M") else "F"
    diag     = profile.get("diagnosis","")
    phone    = profile.get("phone","")
    day_n    = discharge_day(profile)
    lc       = ago(actions[0]["taken_at"] if actions else "")
    rl_dot   = f'<span class="rp-dot" style="background:{RISK_COLOR.get(rl,"#9ca3af")}"></span>'

    st.html(
        '<div class="pt-hdr">'
        '<div class="pt-name-row">'
        f'<div class="pt-name">{_html.escape(name)}'
        f'<span class="rp rp-{rl}">{rl_dot} {rl}</span>'
        '</div>'
        '<div class="pt-actions">'
        '<span class="pt-btn">&#128222; Call</span>'
        '<span class="pt-btn">&#9993; Message</span>'
        '<span class="pt-btn-icon">···</span>'
        '</div>'
        '</div>'
        '<div class="pt-meta">'
        f'<div class="pm-i"><div class="pm-l">MRN</div><div class="pm-v">{mrn(pid)}</div></div>'
        f'<div class="pm-i"><div class="pm-l">Age / Sex</div><div class="pm-v">{age} · {sex}</div></div>'
        f'<div class="pm-i"><div class="pm-l">Procedure</div><div class="pm-v">{_html.escape(diag[:26])}…</div></div>'
        f'<div class="pm-i"><div class="pm-l">Discharge</div><div class="pm-v">Day {day_n}</div></div>'
        f'<div class="pm-i"><div class="pm-l">Phone</div><div class="pm-v">{_html.escape(phone)}</div></div>'
        f'<div class="pm-i"><div class="pm-l">Last Contact</div><div class="pm-v">{lc}</div></div>'
        '</div></div>'
    )

    # ── Alert banner ──────────────────────────────────────────────────────────
    if rl in ("HIGH","CRITICAL"):
        icon  = "⚠" if rl == "HIGH" else "🚨"
        label = "High risk — coordinator review" if rl == "HIGH" else "Critical risk — immediate action required"
        short = rreason[:180] + ("…" if len(rreason) > 180 else "")
        st.html(
            f'<div class="al-wrap"><div class="al-box al-{rl}">'
            f'<div class="al-top al-top-{rl}">{icon} {label}'
            f'<span class="al-agent">&#9675; RiskAgent &nbsp;·&nbsp; confidence {rconf:.2f}</span>'
            '</div>'
            f'<div class="al-body">{_html.escape(short)}</div>'
            '</div></div>'
        )

    # ── Zone 3 approval card ──────────────────────────────────────────────────
    show_z3 = pending_z3 is not None or rl in ("HIGH", "CRITICAL")
    if show_z3:
        pend_desc = (pending_z3 or {}).get("description", rreason) or rreason
        pend_ts   = (pending_z3 or {}).get("taken_at", "")
        mins_since = 0
        if pend_ts:
            try:
                mins_since = int((datetime.utcnow() - datetime.fromisoformat(pend_ts.split(".")[0])).total_seconds() / 60)
            except Exception:
                pass
        resp_in = max(1, 30 - mins_since)

        diag_lower = diag.lower()
        if any(k in diag_lower for k in ("cardiac","cabg","heart","coronary","atrial","stent")):
            act_str   = "book telehealth visit"
            why_text  = pend_desc[:250] or "Heart rate trending up vs baseline, SpO₂ declining over 48h, and patient-reported dyspnea and leg heaviness. Pattern consistent with early fluid retention post-CABG. Recommend cardiology telehealth within 4 hours."
            what_items= ["Schedule with Dr. Aronson — next slot 14:30","SMS confirmation sent to patient with calendar link","Note pushed to EHR · order routed to Dr. Aronson"]
        elif any(k in diag_lower for k in ("pulmonary","copd","lung")):
            act_str   = "escalate to pulmonology"
            why_text  = pend_desc[:250] or "Respiratory rate elevated, SpO₂ declining. Consistent with COPD exacerbation pattern."
            what_items= ["Alert pulmonology team","SMS sent to patient","Note logged in EHR"]
        else:
            act_str   = "escalate to coordinator"
            why_text  = pend_desc[:250]
            what_items= ["Coordinator alerted via dashboard","Patient notified by SMS","Referral logged"]

        what_html = "".join(f"<li>{_html.escape(i)}</li>" for i in what_items)
        st.html(
            '<div class="z3">'
            '<div class="z3-top">'
            '<div class="z3-tl">'
            '<span class="z3-pill">Zone 3 &nbsp;·&nbsp; Approval required</span>'
            f'<span class="z3-conf">&#9675; TriageAgent &nbsp; confidence {rconf:.2f}</span>'
            '</div>'
            f'<span class="z3-hint"><span class="z3-reddot"></span>Suggested response in {resp_in}m</span>'
            '</div>'
            f'<div class="z3-title">The AI wants to <strong>{_html.escape(act_str)}</strong></div>'
            '<div class="z3-row">'
            '<div class="z3-lbl">WHY</div>'
            f'<div class="z3-body">{_html.escape(why_text)}</div>'
            '</div>'
            '<div class="z3-row">'
            '<div class="z3-lbl">WHAT WILL<br>HAPPEN</div>'
            f'<div class="z3-body"><ol>{what_html}</ol></div>'
            '</div>'
            '</div>'
        )

        b1, b2, b3 = st.columns([1.3, 1, 2.5], gap="small")
        with b1:
            if st.button("✓ &nbsp;Approve &amp; book", type="primary",
                         use_container_width=True, key="z3_approve"):
                avail = get_available_appointments(specialty="Cardiology", urgency="urgent")
                if avail:
                    booked = book_appointment(avail[0]["id"], pid)
                    log_agent_action(pid, "coordinator_approved",
                                     f"Approved: booked {booked.get('confirmation_number','')}",
                                     zone=3, outcome="Approved by coordinator",
                                     approved_by="dashboard_coordinator")
                else:
                    log_agent_action(pid, "coordinator_approved",
                                     "Coordinator approved Zone 3 (no slot available)",
                                     zone=3, outcome="Approved by coordinator",
                                     approved_by="dashboard_coordinator")
                st.cache_data.clear(); st.rerun()
        with b2:
            if st.button("✕ &nbsp;Override", use_container_width=True, key="z3_override"):
                log_agent_action(pid, "coordinator_override", "Overrode Zone 3 action",
                                 zone=3, outcome="Overridden by coordinator",
                                 approved_by="dashboard_coordinator")
                st.cache_data.clear(); st.rerun()
        with b3:
            st.html(
                '<div style="display:flex;align-items:center;gap:14px;padding:8px 0">'
                '<span style="font-size:0.76rem;color:#6b7280;cursor:pointer">More options</span>'
                '<span style="font-size:0.6rem;color:#9ca3af;display:flex;align-items:center;gap:5px">'
                '<span class="z3-kbdkey">A</span> appr&nbsp;&nbsp;'
                '<span class="z3-kbdkey">X</span> overr'
                '</span>'
                '</div>'
            )

    # ── Activity feed ─────────────────────────────────────────────────────────
    st.html('<div class="sep"></div>')
    st.html('<div class="feed-hdr-row"><span class="feed-title">Activity</span></div>')

    feed = merged_feed(messages, actions)

    def render_agent(item: dict):
        at    = item.get("action_type","")
        zone  = zone_of(at, item.get("zone"))
        zc    = ZONE_COLOR.get(zone,"#9ca3af")
        zcss  = ZONE_CSS.get(zone,"fz1")
        zlbl  = ZONE_LBL.get(zone,f"Z{zone}")
        albl  = agent_lbl(at)
        title = action_title(at)
        desc  = _html.escape((item.get("description") or "")[:180])
        ts    = hhmm(item.get("taken_at",""))
        ag    = ago(item.get("taken_at",""))
        dot_class = "feed-dot" if zone in (3,4) else "feed-dot feed-dot-h"
        dot_style = f'background:{zc}' if zone in (3,4) else f'border-color:{zc}'
        st.html(
            f'<div class="feed-item">'
            f'<div class="feed-arow">'
            f'<div class="feed-al">'
            f'<div class="{dot_class}" style="{dot_style}"></div>'
            f'<span class="feed-aname">{albl}</span>'
            f'<span class="feed-zb {zcss}">{zlbl}</span>'
            '</div>'
            f'<span class="feed-ts">{ts} &nbsp;·&nbsp; {ag}</span>'
            '</div>'
            f'<div class="feed-ft">{title}</div>'
            f'<div class="feed-fd">{desc}</div>'
            '</div>'
        )

    def render_sms(item: dict):
        direction = item.get("direction","outbound")
        text      = _html.escape(item.get("message_text",""))
        ts        = hhmm(item.get("sent_at",""))
        ag        = ago(item.get("sent_at",""))
        if direction == "inbound":
            st.html(
                f'<div class="sms-row">'
                f'<div class="sms-meta"><div class="av-pt">PT</div> Patient &nbsp; {ts} &nbsp;·&nbsp; {ag}</div>'
                f'<span class="bbl-pt">{text}</span>'
                '</div>'
            )
        else:
            st.html(
                f'<div class="sms-row">'
                f'<div class="sms-meta"><div class="av-vg">&#9685;</div> Vigil via SMS &nbsp; {ts} &nbsp;·&nbsp; {ag}</div>'
                f'<span class="bbl-vg">{text}</span>'
                '</div>'
            )

    tab_all, tab_sms, tab_agents, tab_audit = st.tabs(["All", "SMS", "Agents", "Audit"])

    with tab_all:
        st.html('<div class="feed-area">')
        for item in feed[:30]:
            if item["_type"] == "sms":
                render_sms(item)
            else:
                render_agent(item)
        st.html('</div>')

    with tab_sms:
        st.html('<div class="feed-area">')
        for item in [i for i in feed if i["_type"] == "sms"][:20]:
            render_sms(item)
        st.html('</div>')

    with tab_agents:
        st.html('<div class="feed-area">')
        for item in [i for i in feed if i["_type"] == "agent"][:20]:
            render_agent(item)
        st.html('</div>')

    with tab_audit:
        st.html('<div class="feed-area">')
        for item in [i for i in feed if i["_type"] == "agent"][:15]:
            at    = item.get("action_type","")
            ts    = hhmm(item.get("taken_at",""))
            title = action_title(at)
            albl2 = agent_lbl(at).lstrip("@").title()
            st.html(
                f'<div class="au-item">'
                f'<div class="au-time">{ts}</div>'
                '<div class="au-body">'
                f'<div class="au-act">{title}</div>'
                f'<div class="au-agt">Vigil · {albl2}</div>'
                '</div></div>'
            )
        st.html('</div>')

    st.html("<div style='height:10px;background:#fff'></div>")
    if st.button("▶  Run Monitor Agent", use_container_width=True, key="run_mon", type="primary"):
        with st.spinner("Running pipeline…"):
            try:
                import agents.orchestrator as orch
                orch.run(pid)
                st.cache_data.clear(); st.rerun()
            except Exception as e:
                st.error(f"Pipeline error: {e}")

# ════════════════════════
# RIGHT RAIL
# ════════════════════════
with col_rr:
    st.html('<div class="rr">')

    # ── Live vitals ───────────────────────────────────────────────────────────
    st.html(
        '<div class="rr-hdr">Live Vitals'
        '<span class="rr-stream">&#9679; streaming &nbsp;·&nbsp; 12s lag</span>'
        '</div>'
    )

    sorted_v = sorted(vitals, key=lambda x: x.get("recorded_at",""))
    latest   = sorted_v[-1] if sorted_v else {}
    oldest   = sorted_v[0]  if sorted_v else {}

    def vc_html(metric: str, full_width: bool = False) -> str:
        val  = latest.get(metric)
        if val is None: return ""
        unit = VITAL_UNIT[metric]
        icon = VITAL_ICON[metric]
        lbl  = VITAL_LBL[metric]
        pct  = (trend.get(metric) or {}).get("pct_change")
        base = oldest.get(metric)
        vals = [v[metric] for v in sorted_v if v.get(metric) is not None]
        sc   = RISK_COLOR.get(rl, "#6b7280")
        if metric == "activity_steps": sc = "#d97706"
        sp   = spark(vals[-20:], 100 if full_width else 75, 22, sc) if len(vals) >= 2 else ""
        vstr = str(int(val)) if metric in ("heart_rate","activity_steps","respiratory_rate","sleep_score") else f"{val:.1f}"
        bstr = f"baseline {int(base)}{unit} &nbsp;·&nbsp; 48h" if base else ""
        tr   = tr_html(pct, metric)
        return (
            f'<div class="vc">'
            f'<div class="vc-name">{icon} {lbl}</div>'
            f'<div style="display:flex;align-items:baseline;gap:4px;margin-bottom:2px">'
            f'<span class="vc-val">{vstr}</span>'
            f'<span class="vc-unit">{unit}</span>'
            f'&nbsp;{tr}</div>'
            f'{sp}'
            f'<div class="vc-base">{bstr}</div>'
            f'</div>'
        )

    # 2×2 grid
    for m1, m2 in [("heart_rate","spo2"), ("respiratory_rate","sleep_score")]:
        c1, c2 = st.columns(2, gap="small")
        with c1:
            h = vc_html(m1)
            if h: st.html(h)
        with c2:
            h = vc_html(m2)
            if h: st.html(h)

    # Activity full-width
    h = vc_html("activity_steps", full_width=True)
    if h: st.html(h)

    # ── Care plan ─────────────────────────────────────────────────────────────
    st.html('<div class="rr-hdr">Care Plan <span class="rr-link">Edit</span></div>')
    for item in care_plan(profile):
        done = item.get("done", False)
        pend = item.get("pending", False)
        box  = '<div class="cp-box cp-box-done">✓</div>' if done else '<div class="cp-box"></div>'
        nc   = "cp-done-name" if done else "cp-name"
        sc   = "cp-stat-p" if pend else "cp-stat"
        st.html(
            f'<div class="cp-item">'
            f'<div class="cp-l">{box}<span class="{nc}">{_html.escape(item["name"])}</span></div>'
            f'<span class="{sc}">{_html.escape(item["status"])}</span>'
            '</div>'
        )

    # ── Audit trail last 30m ──────────────────────────────────────────────────
    st.html('<div style="margin-top:4px"></div>')
    st.html('<div class="rr-hdr">Audit &nbsp;·&nbsp; Last 30m <span class="rr-link">Full log</span></div>')

    cutoff30 = datetime.utcnow() - timedelta(minutes=30)
    recent30 = [
        a for a in actions
        if a.get("taken_at") and
           datetime.fromisoformat(str(a["taken_at"]).split(".")[0]) > cutoff30
    ]
    audit_show = recent30 if recent30 else actions[:5]

    for a in audit_show[:6]:
        ts    = hhmm(a.get("taken_at",""))
        title = action_title(a.get("action_type",""))
        albl2 = agent_lbl(a.get("action_type","")).lstrip("@").title()
        st.html(
            f'<div class="au-item">'
            f'<div class="au-time">{ts}</div>'
            '<div class="au-body">'
            f'<div class="au-act">{title}</div>'
            f'<div class="au-agt">Vigil &nbsp;·&nbsp; {albl2}</div>'
            '</div></div>'
        )

    st.html("<div style='height:10px'></div>")
    if st.button("🚨 Manual ER Escalation", use_container_width=True, key="er_esc"):
        log_agent_action(pid, "emergency_escalation",
                         "Manual ER escalation by care coordinator",
                         zone=4, outcome="Coordinator initiated ER escalation",
                         approved_by="dashboard_coordinator")
        st.cache_data.clear(); st.rerun()

    st.html('</div>')
