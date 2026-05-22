import React, { useState, useEffect, useRef, useCallback } from "react";
import { LineChart, Line, ResponsiveContainer } from "recharts";
import {
  Search, Bell, Phone, Mail, MoreHorizontal,
  Check, X, AlertTriangle, RefreshCw, Send,
} from "lucide-react";

// ── Seeded PRNG — stable across renders ───────────────────────────────────────
function seededRand(seed) {
  let s = seed;
  return () => {
    s = (s * 1664525 + 1013904223) & 0xffffffff;
    return (s >>> 0) / 0xffffffff;
  };
}

// ── API helpers ───────────────────────────────────────────────────────────────
const BASE_URL = import.meta.env.VITE_API_URL || "";
const API = `${BASE_URL}/patients`;
const WS_BASE = import.meta.env.VITE_WS_URL || `ws://${window.location.host}`;

async function apiFetch(path) {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
  return r.json();
}

// ── Time helpers ──────────────────────────────────────────────────────────────
function ago(ts) {
  if (!ts) return "";
  const sec = Math.max(0, Math.floor((Date.now() - new Date(ts + "Z").getTime()) / 1000));
  if (sec < 60)    return "just now";
  if (sec < 3600)  return `${Math.floor(sec / 60)}m ago`;
  if (sec < 86400) return `${Math.floor(sec / 3600)}h ago`;
  return `${Math.floor(sec / 86400)}d ago`;
}

function hhmm(ts) {
  if (!ts) return "";
  return new Date(ts + "Z").toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false });
}

function dischargeDay(dateStr) {
  if (!dateStr) return 0;
  return Math.max(0, Math.floor((Date.now() - new Date(dateStr).getTime()) / 86400000));
}

// ── Risk colors ───────────────────────────────────────────────────────────────
const RISK_DOT   = { CRITICAL: "bg-red-500",    HIGH: "bg-orange-400",  MODERATE: "bg-gray-400",  LOW: "bg-green-400" };
const RISK_PILL  = { CRITICAL: "bg-red-50 text-red-600 border-red-200",
                     HIGH:     "bg-orange-50 text-orange-600 border-orange-200",
                     MODERATE: "bg-gray-100 text-gray-600 border-gray-200",
                     LOW:      "bg-green-50 text-green-700 border-green-200" };
const RISK_BORDER = { CRITICAL: "#dc2626", HIGH: "#d97706", MODERATE: "transparent", LOW: "transparent" };
const RISK_ALERT_BG     = { HIGH: "bg-amber-50 border-amber-200 border-l-amber-400", CRITICAL: "bg-red-50 border-red-200 border-l-red-400" };
const RISK_ALERT_TEXT   = { HIGH: "text-amber-700", CRITICAL: "text-red-700" };
const RISK_ALERT_BADGE  = { HIGH: "border-amber-200 text-amber-700", CRITICAL: "border-red-200 text-red-700" };

// ── Zone badge ────────────────────────────────────────────────────────────────
const ZONE_CLS = {
  1: "bg-green-50 text-green-700",
  2: "bg-blue-50  text-blue-700",
  3: "bg-orange-50 text-orange-700",
  4: "bg-red-50   text-red-700",
};
const ZONE_DOT = { 1: "bg-green-400", 2: "bg-blue-400", 3: "bg-orange-400", 4: "bg-red-500" };
const ZONE_LBL = { 1: "Z1 · Auto", 2: "Z2 · Advisory", 3: "Z3 · Approval", 4: "Z4 · Emergency" };

// ── Vital config ──────────────────────────────────────────────────────────────
const VITAL_CFG = {
  heart_rate:        { label: "HEART RATE",   unit: "bpm",   color: "#c2692a", badDir: "up",   noise: 3.5, baseline: "78 bpm"    },
  spo2:              { label: "SPO₂",          unit: "%",     color: "#c2692a", badDir: "down", noise: 0.4, baseline: "96%"       },
  respiratory_rate:  { label: "RESP RATE",     unit: "/min",  color: "#c2692a", badDir: "up",   noise: 1.2, baseline: "16/min"    },
  sleep_score:       { label: "SLEEP SCORE",   unit: "",      color: "#9ca3af", badDir: "down", noise: 0.7, baseline: "72"        },
  activity_steps:    { label: "ACTIVITY",      unit: "steps", color: "#c2692a", badDir: "down", noise: 30,  baseline: "950 steps" },
};

// ── Agent label inference ─────────────────────────────────────────────────────
function agentLabel(actionType = "") {
  const a = actionType.toLowerCase();
  if (a.includes("monitor") || a.includes("anomaly") || a.includes("check_in") || a.includes("daily")) return "MONITORAGENT";
  if (a.includes("risk") || a.includes("scored"))                                                       return "RISKAGENT";
  if (a.includes("sms") || a.includes("negotiation") || a.includes("outreach"))                        return "NEGOTIATIONAGENT";
  if (a.includes("telehealth") || a.includes("book") || a.includes("triage") || a.includes("decision")) return "TRIAGEAGENT";
  if (a.includes("coordinator") || a.includes("approved") || a.includes("override"))                   return "COORDINATOR";
  if (a.includes("emergency"))                                                                          return "EMERGENCY";
  return "AGENT";
}

function actionTitle(at = "") {
  const M = {
    anomaly_detected:              "Anomaly detected",
    risk_scored:                   "Risk updated",
    risk_updated_mid_conversation: "Risk updated mid-conversation",
    sms_sent:                      "Outreach initiated",
    negotiation_started:           "Outreach initiated",
    negotiation_completed:         "Conversation concluded",
    patient_sms_received:          "Patient replied",
    emergency_escalation:          "Emergency escalation triggered",
    zone3_interrupt:               "Action awaiting approval",
    coordinator_approved:          "Action approved",
    coordinator_notified:          "Coordinator notified",
    coordinator_override:          "Action overridden",
    decision_completed:            "Decision recorded",
    monitor_run:                   "Monitor completed",
    daily_check_in:                "Daily check-in scheduled",
    patient_notified:              "Patient notified",
  };
  return M[at] || at.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
}

// ── Bio-noise interpolation — turns raw data into organic-looking signal ──────
function bioNoise(vals, noise = 2, targetLen = 20, seed = 1) {
  if (!vals || vals.length < 2) return [];
  const rand = seededRand(seed);
  return Array.from({ length: targetLen }, (_, i) => {
    const t   = i / (targetLen - 1);
    const idx = t * (vals.length - 1);
    const lo  = Math.floor(idx);
    const hi  = Math.min(lo + 1, vals.length - 1);
    const interp = vals[lo] * (1 - (idx - lo)) + vals[hi] * (idx - lo);
    return { v: interp + (rand() - 0.5) * noise * 2 };
  });
}

// ── Sparkline ─────────────────────────────────────────────────────────────────
function Spark({ data, color, h = 48 }) {
  if (!data || data.length < 2) return <div style={{ height: h }} />;
  return (
    <ResponsiveContainer width="100%" height={h}>
      <LineChart data={data} margin={{ top: 3, right: 0, bottom: 3, left: 0 }}>
        <Line type="monotone" dataKey="v" stroke={color} strokeWidth={1.5}
              dot={false} isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}

// ── Vital card ────────────────────────────────────────────────────────────────
function VitalCard({ vitalKey, current, delta, dir, bad, series, fullWidth = false }) {
  const cfg = VITAL_CFG[vitalKey] || {};
  const displayVal = Number.isInteger(current) ? current : current?.toFixed(1);
  const seedMap = { heart_rate: 11, spo2: 22, respiratory_rate: 33, sleep_score: 44, activity_steps: 55 };
  const pts = bioNoise(series, cfg.noise || 2, 20, seedMap[vitalKey] || 1);

  return (
    <div
      className={`rounded-xl p-3 flex flex-col gap-1 ${fullWidth ? "col-span-2" : ""}`}
      style={{ background: "#fdf6ee", border: "1px solid #e8d5bf" }}
    >
      {/* Label + delta */}
      <div className="flex items-center justify-between">
        <span className="text-[10px] font-bold tracking-widest uppercase text-gray-400">{cfg.label}</span>
        <span className={`text-[11px] font-semibold ${bad ? "text-red-500" : "text-green-600"}`}>
          {dir === "up" ? "↑" : "↓"}{delta}%
        </span>
      </div>

      {/* Value */}
      <div className="leading-none">
        <span className="text-2xl font-bold text-gray-900">{displayVal}</span>
        {cfg.unit && <span className="text-xs text-gray-400 ml-1">{cfg.unit}</span>}
      </div>

      {/* Sparkline — full width, no side padding */}
      <div className="w-full" style={{ height: 48, marginLeft: -12, marginRight: -12, width: "calc(100% + 24px)" }}>
        <Spark data={pts} color={cfg.color} h={48} />
      </div>

      {/* Baseline row */}
      <div className="flex items-center justify-between mt-0.5">
        <span className="text-[10px] text-gray-400">baseline {cfg.baseline}</span>
        <span className="text-[10px] text-gray-400">48h</span>
      </div>
    </div>
  );
}

function SidebarSpark({ data, color }) {
  return (
    <div className="flex-shrink-0" style={{ width: 52, height: 20 }}>
      <Spark data={data} color={color} h={20} />
    </div>
  );
}

// ── TOP BAR ───────────────────────────────────────────────────────────────────
function TopBar({ patientCount }) {
  const [time, setTime] = useState(new Date());
  useEffect(() => {
    const t = setInterval(() => setTime(new Date()), 10000);
    return () => clearInterval(t);
  }, []);

  return (
    <div className="h-12 flex-shrink-0 bg-white border-b border-gray-200 flex items-center px-4 gap-4 z-10">
      <div className="flex items-center gap-2 flex-shrink-0">
        <div className="w-5 h-5 rounded-full border-2 border-gray-900 flex items-center justify-center">
          <div className="w-2 h-2 rounded-full bg-gray-900" />
        </div>
        <span className="text-sm font-bold text-gray-900">Vigil</span>
        <span className="flex items-center gap-1 text-[11px] text-green-700 bg-green-50 border border-green-200 px-2.5 py-0.5 rounded-full">
          <span className="w-1.5 h-1.5 rounded-full bg-green-500 inline-block" />
          Live · Mercy West
        </span>
      </div>

      <div className="flex-1 max-w-md">
        <div className="flex items-center gap-2 bg-gray-100 border border-gray-200 rounded-lg px-3 py-1.5">
          <Search className="w-3.5 h-3.5 text-gray-400 flex-shrink-0" />
          <span className="text-sm text-gray-400 flex-1 whitespace-nowrap">Search patients, MRN, procedure…</span>
          <kbd className="text-[10px] bg-gray-200 text-gray-500 px-1.5 py-0.5 rounded font-mono flex-shrink-0">⌘K</kbd>
        </div>
      </div>

      <div className="flex-1" />

      <div className="text-right flex-shrink-0">
        <div className="text-base font-bold text-gray-900 leading-none">
          {time.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false })}
        </div>
        <div className="text-[10px] text-gray-400 mt-0.5">UTC · auto-refresh 30s</div>
      </div>

      <button className="relative p-1 text-gray-500 hover:text-gray-700 flex-shrink-0">
        <Bell className="w-5 h-5" />
        <span className="absolute top-0.5 right-0.5 w-2 h-2 bg-red-500 rounded-full" />
      </button>

      <div className="flex items-center gap-2 flex-shrink-0">
        <div className="w-8 h-8 rounded-full bg-slate-800 flex items-center justify-center text-white text-xs font-bold">RM</div>
        <div>
          <div className="text-xs font-semibold text-gray-900 leading-none">Rina Mehta, RN</div>
          <div className="text-[10px] text-gray-400 mt-0.5">Care Coordinator · on shift</div>
        </div>
      </div>
    </div>
  );
}

// ── PATIENT PANEL (LEFT) ──────────────────────────────────────────────────────
function PatientPanel({ patients, selected, onSelect }) {
  const total      = patients.length;
  const nCritical  = patients.filter(p => p.latest_risk?.risk_level === "CRITICAL").length;
  const nHigh      = patients.filter(p => p.latest_risk?.risk_level === "HIGH").length;
  const nModerate  = patients.filter(p => p.latest_risk?.risk_level === "MODERATE").length;
  const nStable    = patients.filter(p => !["CRITICAL","HIGH","MODERATE"].includes(p.latest_risk?.risk_level)).length;
  const needsReview = nCritical + nHigh;

  const ORDER = [
    { key: "CRITICAL", levels: ["CRITICAL"], dotColor: "#dc2626" },
    { key: "HIGH",     levels: ["HIGH"],     dotColor: "#d97706" },
    { key: "MODERATE", levels: ["MODERATE"], dotColor: "#9ca3af" },
    { key: "STABLE",   levels: ["LOW", null, undefined], dotColor: "#d1d5db" },
  ];

  return (
    <div className="w-60 xl:w-64 flex-shrink-0 border-r border-gray-200 bg-white flex flex-col overflow-hidden">
      <div className="flex items-center justify-between px-3.5 py-3 border-b border-gray-100 flex-shrink-0">
        <span className="text-[10px] font-bold tracking-widest uppercase text-gray-400">Patient Panel</span>
        <span className="bg-gray-700 text-white text-[10px] font-bold px-2 py-0.5 rounded-full">{total}</span>
      </div>

      <div className="px-3 pt-2.5 pb-2 flex flex-wrap gap-1.5 flex-shrink-0">
        <button className="text-[11px] font-semibold px-2.5 py-1 rounded-full bg-gray-900 text-white">All {total}</button>
        <button className="flex items-center gap-1 text-[11px] font-medium px-2.5 py-1 rounded-full border border-orange-200 text-orange-600 bg-orange-50">
          <span className="w-1.5 h-1.5 rounded-full bg-orange-500 inline-block" />Needs review {needsReview}
        </button>
        <button className="flex items-center gap-1 text-[11px] font-medium px-2.5 py-1 rounded-full border border-red-200 text-red-600 bg-red-50">
          <span className="w-1.5 h-1.5 rounded-full bg-red-500 inline-block" />Critical {nCritical}
        </button>
        <button className="text-[11px] font-medium px-2.5 py-1 rounded-full border border-gray-200 text-gray-600">Watching {nHigh}</button>
        <button className="text-[11px] font-medium px-2.5 py-1 rounded-full border border-gray-200 text-gray-600">Stable {nModerate + nStable}</button>
      </div>

      <div className="flex-1 overflow-y-auto min-h-0">
        {ORDER.map(({ key, levels, dotColor }) => {
          const group = patients.filter(p =>
            levels.includes(p.latest_risk?.risk_level ?? null)
          );
          if (!group.length) return null;
          const dimText = key === "STABLE";

          return (
            <div key={key}>
              <div className="flex items-center gap-1.5 px-3.5 pt-3 pb-1">
                <span className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: dotColor }} />
                <span className="text-[10px] font-bold tracking-widest uppercase text-gray-400">
                  {key} {group.length}
                </span>
              </div>
              {group.map(p => (
                <PatientCard key={p.id} patient={p} selected={selected === p.id}
                             onSelect={onSelect} dotColor={dotColor} dimText={dimText} />
              ))}
            </div>
          );
        })}
        <div className="h-2" />
      </div>

      <div className="border-t border-gray-100 px-3.5 py-2.5 flex items-center gap-3 flex-shrink-0">
        {[
          { color: "#dc2626", label: "Critical", filled: true },
          { color: "#d97706", label: "High",     filled: true },
          { color: "#9ca3af", label: "Mod",      filled: false },
          { color: "#d1d5db", label: "Stable",   filled: false },
        ].map(({ color, label, filled }) => (
          <div key={label} className="flex items-center gap-1">
            <span className="w-2 h-2 rounded-full flex-shrink-0"
                  style={filled ? { background: color } : { border: `1.5px solid ${color}`, background: "transparent" }} />
            <span className="text-[10px] text-gray-400">{label}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function PatientCard({ patient, selected, onSelect, dotColor, dimText }) {
  const rl      = patient.latest_risk?.risk_level;
  const actions = patient._actions || [];
  const hasPend = actions.some(a => a.zone === 3 && (a.outcome || "").toLowerCase().includes("pending"));
  const hasEmrg = actions.slice(0, 3).some(a => (a.action_type || "").includes("emergency"));
  const badge   = hasEmrg ? "ESCALATING" : (hasPend || rl === "HIGH") ? "APPROVAL" : null;
  const badgeCls = badge === "ESCALATING" ? "bg-red-50 text-red-600" : "bg-orange-50 text-orange-600";

  const vitals  = patient._vitals || [];
  const hrVals  = vitals.map(v => v.heart_rate).filter(Boolean).slice(-12);
  const sparkColor = dotColor;

  const lastAction = actions[0];
  const timeAgo = lastAction ? ago(lastAction.taken_at) : "";
  const day     = dischargeDay(patient.discharge_date);
  const newCnt  = actions.filter(a => {
    const sec = (Date.now() - new Date((a.taken_at || "") + "Z").getTime()) / 1000;
    return sec < 7200;
  }).length;

  return (
    <button
      onClick={() => onSelect(patient.id)}
      className={[
        "w-full text-left px-3.5 py-2.5 border-l-2 transition-colors",
        selected ? "bg-orange-50" : "hover:bg-gray-50",
      ].join(" ")}
      style={{ borderLeftColor: RISK_BORDER[rl] || "transparent" }}
    >
      <div className="flex items-center justify-between gap-1.5">
        <div className="flex items-center gap-1.5 min-w-0 flex-1">
          <span className={["text-sm font-semibold truncate", dimText ? "text-gray-400" : "text-gray-900"].join(" ")}>
            {patient.name}
          </span>
          {badge && (
            <span className={`flex-shrink-0 text-[10px] font-bold uppercase px-1.5 py-px rounded ${badgeCls}`}>{badge}</span>
          )}
        </div>
        <SidebarSpark data={hrVals} color={sparkColor} />
      </div>
      <div className={["text-xs mt-0.5", dimText ? "text-gray-400" : "text-gray-500"].join(" ")}>
        {patient.age}{patient.sex?.charAt(0)} · {(patient.diagnosis || "").slice(0, 28)}
      </div>
      <div className="text-xs text-gray-400 mt-0.5">
        Day {day} · {timeAgo}
        {newCnt > 0 && <span className="text-orange-500 font-semibold"> · {newCnt} new</span>}
      </div>
    </button>
  );
}

// ── MIDDLE COLUMN ─────────────────────────────────────────────────────────────
function PatientDetail({ patientId, onApprove }) {
  const [data, setData]         = useState(null);
  const [loading, setLoading]   = useState(true);
  const [tab, setTab]           = useState("All");
  const [threadId, setThreadId]   = useState(null);
  const [running, setRunning]     = useState(false);
  const [approving, setApproving] = useState(false);
  const [toast, setToast]         = useState(null); // { msg, type }
  const [z3Dismissed, setZ3Dismissed] = useState(false);
  const [replyText, setReplyText]     = useState("");
  const [sending, setSending]         = useState(false);
  const [agentsRunning, setAgentsRunning] = useState(false);

  function showToast(msg, type = "success") {
    setToast({ msg, type });
    setTimeout(() => setToast(null), 3500);
  }

  const load = useCallback(() => {
    if (!patientId) return;
    setLoading(true);
    apiFetch(`${API}/${patientId}`)
      .then(d => { setData(d); setLoading(false); })
      .catch(() => setLoading(false));
  }, [patientId]);

  useEffect(() => { load(); }, [load]);

  // WebSocket live updates
  useEffect(() => {
    if (!patientId) return;
    const ws = new WebSocket(`${WS_BASE}/ws/${patientId}`);
    ws.onmessage = (e) => {
      try {
        const msg = JSON.parse(e.data);
        if (msg.type === "pipeline_update") setAgentsRunning(false);
      } catch {}
      load();
    };
    return () => ws.close();
  }, [patientId, load]);

  // Reset dismissed state when patient changes
  useEffect(() => { setZ3Dismissed(false); }, [patientId]);

  // Keyboard shortcuts A / X for approve / override
  useEffect(() => {
    function onKey(e) {
      if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
      if (e.key === "a" || e.key === "A") handleApprove("approved");
      if (e.key === "x" || e.key === "X") handleApprove("override");
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [patientId, threadId]); // eslint-disable-line

  if (loading || !data) {
    return (
      <div className="flex-1 bg-gray-50 flex items-center justify-center">
        <RefreshCw className="w-5 h-5 text-gray-400 animate-spin" />
      </div>
    );
  }

  const rl       = data.latest_risk?.risk_level || "LOW";
  const rconf    = data.latest_risk?.confidence || 0;
  const rreason  = data.latest_risk?.reasoning  || "";
  const day      = dischargeDay(data.discharge_date);
  const lc       = data.agent_actions?.[0] ? ago(data.agent_actions[0].taken_at) : "—";

  const pendingZ3 = (data.agent_actions || []).find(
    a => a.action_type === "zone3_interrupt" ||
         (a.zone === 3 && (a.outcome || "").toLowerCase().includes("pending"))
  );

  // Build unified feed
  const feed = [
    ...(data.messages || []).map(m => ({ _type: "sms", _ts: m.sent_at, ...m })),
    ...(data.agent_actions || []).map(a => ({ _type: "agent", _ts: a.taken_at, ...a })),
  ].sort((a, b) => (b._ts || "") > (a._ts || "") ? 1 : -1);

  const filteredFeed = tab === "All"    ? feed
    : tab === "SMS"    ? feed.filter(f => f._type === "sms")
    : tab === "Agents" ? feed.filter(f => f._type === "agent")
    : feed.filter(f => f._type === "agent");

  const showAlert = ["HIGH", "CRITICAL"].includes(rl);
  const showZ3    = !z3Dismissed && !!pendingZ3;

  const diag = (data.diagnosis || "").toLowerCase();
  const isCardiac = ["cardiac", "cabg", "heart", "coronary", "atrial", "stent"].some(k => diag.includes(k));
  const z3Why = pendingZ3?.description || rreason.slice(0, 280) ||
    "Heart rate trending up vs baseline, SpO₂ declining, and patient-reported dyspnea. Recommend clinical review.";
  const z3What = isCardiac
    ? ["Schedule telehealth with Cardiology — next available slot", "SMS confirmation sent to patient with calendar link", "Note pushed to EHR · order routed to attending"]
    : ["Schedule urgent follow-up appointment", "Notify care team of risk escalation", "Update care plan and log action"];

  async function runMonitor() {
    setRunning(true);
    try {
      const res = await fetch(`${API}/${patientId}/run_monitor`, { method: "POST" });
      const d   = await res.json();
      const tid = d.thread_id;
      if (tid) setThreadId(tid);
      setAgentsRunning(true);
      showToast("Pipeline started — agents running…");
      load();
    } catch {
      showToast("Failed to start pipeline", "error");
    } finally {
      setRunning(false); // button stops spinning immediately
    }
  }

  async function handleApprove(decision) {
    if (approving) return;
    setApproving(true);
    try {
      const res = await fetch(`${API}/${patientId}/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          decision,
          coordinator_id: "rina_mehta",
          notes: decision === "approved" ? "Approved via dashboard" : "Overridden by coordinator",
          thread_id: threadId,
        }),
      });
      if (!res.ok) throw new Error(res.statusText);
      setZ3Dismissed(true);
      showToast(decision === "approved" ? "✓ Approved — booking in progress" : "Action overridden");
      load();
      onApprove?.();
    } catch {
      showToast("Approval failed — check backend", "error");
    } finally {
      setApproving(false);
    }
  }

  async function sendReply() {
    const msg = replyText.trim();
    if (!msg || sending) return;
    setSending(true);
    try {
      const res = await fetch(`${API}/${patientId}/reply`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: msg, thread_id: threadId }),
      });
      const d = await res.json().catch(() => ({}));
      const tid = d.thread_id || threadId;
      if (tid) setThreadId(tid);
      setReplyText("");
      setAgentsRunning(true);
      showToast("Message sent — agents running…");
      load(); // Show the logged inbound message immediately
    } catch {
      showToast("Failed to send — check backend", "error");
    } finally {
      setSending(false);
    }
  }

  const mrn = `MRN-${((patientId || "").split("_")[1] || "0").padStart(5, "4")}`;

  return (
    <div className="flex-1 min-w-0 bg-gray-50 overflow-y-auto relative">
      {/* Toast */}
      {toast && (
        <div className={`fixed bottom-6 left-1/2 -translate-x-1/2 z-50 px-4 py-2.5 rounded-xl shadow-lg text-sm font-medium flex items-center gap-2 transition-all ${
          toast.type === "error" ? "bg-red-600 text-white" : "bg-gray-900 text-white"
        }`}>
          {toast.type !== "error" && <Check className="w-4 h-4 text-green-400" />}
          {toast.msg}
        </div>
      )}
      <div className="p-4 space-y-3">

        {/* Patient header */}
        <div className="bg-white rounded-xl border border-gray-200 p-4">
          <div className="flex items-start justify-between gap-3 mb-3">
            <div className="flex items-center gap-2.5 flex-wrap">
              <span className="text-2xl font-bold text-gray-900">{data.name}</span>
              <span className={`flex items-center gap-1.5 text-xs font-bold px-2.5 py-1 rounded-full border ${RISK_PILL[rl] || RISK_PILL.LOW}`}>
                <span className={`w-2 h-2 rounded-full inline-block ${RISK_DOT[rl] || "bg-gray-400"}`} />
                {rl}
              </span>
            </div>
            <div className="flex items-center gap-2 flex-shrink-0">
              <button
                onClick={runMonitor}
                disabled={running}
                className="flex items-center gap-1.5 px-3 py-1.5 bg-gray-900 text-white rounded-lg text-sm font-medium hover:bg-gray-800 disabled:opacity-50 transition-colors"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${running ? "animate-spin" : ""}`} />
                {running ? "Running…" : "Run monitor"}
              </button>
              <button className="flex items-center gap-1.5 px-3 py-1.5 border border-gray-200 rounded-lg text-sm text-gray-700 hover:bg-gray-50">
                <Phone className="w-3.5 h-3.5" />Call
              </button>
              <button className="flex items-center gap-1.5 px-3 py-1.5 border border-gray-200 rounded-lg text-sm text-gray-700 hover:bg-gray-50">
                <Mail className="w-3.5 h-3.5" />Message
              </button>
              <button className="px-2.5 py-1.5 border border-gray-200 rounded-lg text-gray-500 hover:bg-gray-50">
                <MoreHorizontal className="w-4 h-4" />
              </button>
            </div>
          </div>
          <div className="flex flex-wrap gap-x-6 gap-y-2.5">
            {[
              ["MRN", mrn],
              ["AGE / SEX", `${data.age} · ${data.sex?.charAt(0) || "?"}`],
              ["PROCEDURE", (data.diagnosis || "").slice(0, 26) + (data.diagnosis?.length > 26 ? "…" : "")],
              ["DISCHARGE", `Day ${day}`],
              ["PHONE", data.phone || "—"],
              ["LAST CONTACT", lc],
            ].map(([label, value]) => (
              <div key={label} className="flex flex-col gap-0.5">
                <span className="text-[10px] font-bold tracking-widest uppercase text-gray-400">{label}</span>
                <span className="text-sm font-medium text-gray-900">{value}</span>
              </div>
            ))}
          </div>
        </div>

        {/* Alert banner */}
        {showAlert && (
          <div className={`border border-l-4 rounded-xl p-3.5 ${RISK_ALERT_BG[rl]}`}>
            <div className="flex items-center gap-2 mb-1.5">
              <AlertTriangle className={`w-4 h-4 flex-shrink-0 ${RISK_ALERT_TEXT[rl]}`} />
              <span className={`text-sm font-semibold ${RISK_ALERT_TEXT[rl]}`}>
                {rl === "CRITICAL" ? "Critical risk — immediate action required" : "High risk · coordinator review"}
              </span>
              <span className={`ml-auto text-xs bg-white/60 border px-2 py-0.5 rounded-full flex-shrink-0 ${RISK_ALERT_BADGE[rl]}`}>
                RiskAgent · confidence {rconf.toFixed(2)}
              </span>
            </div>
            <p className={`text-sm leading-relaxed ${RISK_ALERT_TEXT[rl]}`}>{rreason.slice(0, 200)}{rreason.length > 200 ? "…" : ""}</p>
          </div>
        )}

        {/* Zone 3 approval card */}
        {showZ3 && (
          <div className="bg-white rounded-xl border border-gray-200 p-4">
            <div className="flex items-center justify-between gap-2 mb-3">
              <div className="flex items-center gap-2">
                <span className="text-xs font-bold px-2.5 py-1 rounded-full bg-orange-50 text-orange-600 border border-orange-200">
                  Zone 3 · Approval required
                </span>
                <span className="text-xs text-gray-400">TriageAgent · confidence {rconf.toFixed(2)}</span>
              </div>
              <span className="text-xs text-gray-400 flex-shrink-0">Requires coordinator review</span>
            </div>

            <h3 className="text-xl font-normal text-gray-900 mb-4 leading-snug">
              The AI wants to <strong className="font-bold">
                {isCardiac ? "book telehealth visit" : "escalate to coordinator"}
              </strong>
            </h3>

            <div className="space-y-3 mb-4">
              <div className="flex gap-4">
                <span className="text-[10px] font-bold tracking-widest uppercase text-gray-400 w-28 flex-shrink-0 pt-0.5">WHY</span>
                <p className="text-sm text-gray-700 leading-relaxed">{z3Why}</p>
              </div>
              <div className="flex gap-4">
                <span className="text-[10px] font-bold tracking-widest uppercase text-gray-400 w-28 flex-shrink-0 pt-0.5">WHAT WILL HAPPEN</span>
                <ol className="text-sm text-gray-700 leading-relaxed list-decimal pl-4 space-y-1">
                  {z3What.map((item, i) => <li key={i}>{item}</li>)}
                </ol>
              </div>
            </div>

            <div className="flex items-center gap-2 pt-3 border-t border-gray-100">
              <button
                onClick={() => handleApprove("approved")}
                disabled={approving}
                className="flex items-center gap-1.5 px-4 py-2 bg-gray-900 text-white text-sm font-semibold rounded-lg hover:bg-gray-800 disabled:opacity-60 transition-colors"
              >
                {approving ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
                {approving ? "Booking…" : "Approve & book"}
              </button>
              <button
                onClick={() => handleApprove("override")}
                disabled={approving}
                className="flex items-center gap-1.5 px-4 py-2 border border-gray-200 text-sm text-gray-700 rounded-lg hover:bg-gray-50 disabled:opacity-60 transition-colors"
              >
                <X className="w-3.5 h-3.5" />Override
              </button>
              <button className="text-sm text-gray-400 px-2 py-2 hover:text-gray-600">More options</button>
              <div className="ml-auto flex items-center gap-3 text-[11px] text-gray-400">
                <span className="flex items-center gap-1">
                  <kbd className="bg-gray-100 border border-gray-200 rounded px-1.5 py-0.5 font-mono text-[10px] text-gray-500">A</kbd> approve
                </span>
                <span className="flex items-center gap-1">
                  <kbd className="bg-gray-100 border border-gray-200 rounded px-1.5 py-0.5 font-mono text-[10px] text-gray-500">X</kbd> reject
                </span>
              </div>
            </div>
          </div>
        )}

        {/* Activity feed */}
        <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
          <div className="px-4 pt-4 pb-0">
            <span className="text-sm font-bold text-gray-900">Activity</span>
          </div>
          <div className="flex border-b border-gray-200 px-4 mt-2 gap-1">
            {["All", "SMS", "Agents", "Audit"].map(t => (
              <button key={t} onClick={() => setTab(t)}
                className={[
                  "text-sm px-3 py-2 border-b-2 transition-colors -mb-px",
                  tab === t ? "border-gray-900 text-gray-900 font-semibold" : "border-transparent text-gray-500 hover:text-gray-700",
                ].join(" ")}>
                {t}
              </button>
            ))}
          </div>

          {/* Reply compose — always visible so you can simulate patient replies */}
          <div className="px-4 py-3 border-b border-gray-100 bg-gray-50/60">
            <div className="flex items-center gap-2 mb-1.5">
              <div className="w-6 h-6 rounded-full bg-gray-200 flex items-center justify-center text-[10px] font-bold text-gray-600 flex-shrink-0">
                {(data.name || "P").split(" ").map(w => w[0]).join("").slice(0, 2)}
              </div>
              <span className="text-[11px] text-gray-500 font-medium">Reply as {data.name?.split(" ")[0] || "Patient"}</span>
              {agentsRunning && (
                <span className="flex items-center gap-1 text-[10px] bg-amber-50 text-amber-600 border border-amber-100 rounded-full px-2 py-0.5">
                  <RefreshCw className="w-2.5 h-2.5 animate-spin" />agents running…
                </span>
              )}
            </div>
            <div className="flex gap-2 ml-8">
              <input
                type="text"
                value={replyText}
                onChange={e => setReplyText(e.target.value)}
                onKeyDown={e => e.key === "Enter" && sendReply()}
                placeholder="Type a patient reply…"
                className="flex-1 text-sm border border-gray-200 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-gray-900/10 bg-white placeholder-gray-400"
              />
              <button
                onClick={sendReply}
                disabled={!replyText.trim() || sending}
                className="flex items-center gap-1.5 px-3.5 py-2 bg-gray-800 text-white text-sm font-semibold rounded-lg hover:bg-gray-700 disabled:opacity-50 transition-colors"
              >
                {sending ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
                {sending ? "Sending…" : "Send"}
              </button>
            </div>
          </div>

          <div className="divide-y divide-gray-100">
            {filteredFeed.slice(0, 20).map((item, i) => {
              if (item._type === "agent") {
                const zone  = item.zone || 1;
                const label = agentLabel(item.action_type);
                return (
                  <div key={i} className="px-4 py-3">
                    <div className="flex items-center justify-between mb-1.5">
                      <div className="flex items-center gap-2">
                        <span className={`w-2 h-2 rounded-full flex-shrink-0 ${ZONE_DOT[zone] || ZONE_DOT[1]}`} />
                        <span className="text-[10px] font-bold tracking-wider text-gray-500">{label}</span>
                        <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${ZONE_CLS[zone] || ZONE_CLS[1]}`}>
                          {ZONE_LBL[zone] || "Z1 · Auto"}
                        </span>
                      </div>
                      <span className="text-[11px] text-gray-400 flex-shrink-0">
                        {hhmm(item._ts)} · {ago(item._ts)}
                      </span>
                    </div>
                    <p className="text-sm font-semibold text-gray-900 mb-0.5">{actionTitle(item.action_type)}</p>
                    {item.description && (
                      <p className="text-xs text-gray-500 leading-relaxed">{item.description.slice(0, 180)}</p>
                    )}
                  </div>
                );
              }
              if (item._type === "sms") {
                const isIn = item.direction === "inbound";
                if (isIn) {
                  return (
                    <div key={i} className="px-4 py-3">
                      <div className="flex items-center gap-2 mb-2">
                        <div className="w-6 h-6 rounded-full bg-gray-200 flex items-center justify-center text-[10px] font-bold text-gray-600 flex-shrink-0">
                          {(data.name || "P").split(" ").map(w => w[0]).join("").slice(0, 2)}
                        </div>
                        <span className="text-[11px] text-gray-400">{data.name?.split(" ")[0]} · {hhmm(item._ts)} · {ago(item._ts)}</span>
                      </div>
                      <div className="ml-8">
                        <span className="inline-block bg-gray-100 text-gray-900 text-sm rounded-2xl rounded-tl-sm px-3.5 py-2.5 max-w-sm leading-relaxed">
                          {item.message_text}
                        </span>
                      </div>
                    </div>
                  );
                } else {
                  return (
                    <div key={i} className="px-4 py-3">
                      <div className="flex items-center justify-end gap-2 mb-2">
                        <span className="text-[11px] text-gray-400">Vigil via SMS · {hhmm(item._ts)} · {ago(item._ts)}</span>
                        <div className="w-6 h-6 rounded-full bg-gray-700 flex items-center justify-center text-[10px] font-bold text-white flex-shrink-0">VG</div>
                      </div>
                      <div className="flex justify-end">
                        <span className="inline-block bg-gray-800 text-white text-sm rounded-2xl rounded-tr-sm px-3.5 py-2.5 max-w-sm leading-relaxed">
                          {item.message_text}
                        </span>
                      </div>
                    </div>
                  );
                }
              }
              return null;
            })}
            {filteredFeed.length === 0 && (
              <div className="px-4 py-6 text-sm text-gray-400 text-center">No activity yet</div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

// ── RIGHT RAIL ────────────────────────────────────────────────────────────────
function RightRail({ patientId }) {
  const [data, setData] = useState(null);

  useEffect(() => {
    if (!patientId) return;
    apiFetch(`${API}/${patientId}`).then(setData).catch(() => {});
    const t = setInterval(() => apiFetch(`${API}/${patientId}`).then(setData).catch(() => {}), 30000);
    return () => clearInterval(t);
  }, [patientId]);

  const vitals  = data?.vitals || [];
  const actions = data?.agent_actions || [];
  const risk    = data?.latest_risk || {};
  const profile = data || {};
  const day     = dischargeDay(profile.discharge_date);

  // Build trend per metric: compare last 24h avg vs prior 24h avg
  function trendInfo(key) {
    const vals = vitals.map(v => v[key]).filter(Boolean);
    if (!vals.length) return { current: null, delta: null, dir: null, bad: false, series: [] };
    const current = vals[vals.length - 1];
    const half = Math.floor(vals.length / 2);
    const recent = vals.slice(half);
    const prior  = vals.slice(0, half);
    const rAvg = recent.reduce((s, v) => s + v, 0) / recent.length;
    const pAvg = prior.reduce((s, v) => s + v, 0) / (prior.length || 1);
    const pct = pAvg ? Math.abs(((rAvg - pAvg) / pAvg) * 100) : 0;
    const dir = rAvg >= pAvg ? "up" : "down";
    const cfg = VITAL_CFG[key] || {};
    const bad = cfg.badDir === dir;
    return { current: Math.round(current * 10) / 10, delta: Math.round(pct * 10) / 10, dir, bad, series: vals.slice(-14) };
  }

  const carePlan = [
    { name: "Daily SMS check-in", done: true,  status: "8:00 AM",        pending: false },
    { name: "Cardio follow-up",   done: false, status: "Pending approval", pending: true  },
    { name: "PT consult",         done: false, status: "Day 7",           pending: false },
    { name: "Discharge from monitoring", done: false, status: "Day 14",   pending: false },
  ];

  const auditRows = actions.slice(0, 4).map(a => ({
    time:  hhmm(a.taken_at),
    event: actionTitle(a.action_type),
    agent: `Vigil-${agentLabel(a.action_type).charAt(0) + agentLabel(a.action_type).slice(1).toLowerCase()}`,
  }));

  const metricKeys = ["heart_rate", "spo2", "respiratory_rate", "sleep_score", "activity_steps"];

  return (
    <div className="w-72 lg:w-80 xl:w-96 flex-shrink-0 border-l border-gray-200 bg-white overflow-y-auto">
      <div className="p-4 space-y-6">

        {/* Live Vitals */}
        <section>
          <div className="flex items-center justify-between mb-3">
            <span className="text-[10px] font-bold tracking-widest uppercase text-gray-500">Live Vitals</span>
            <span className="flex items-center gap-1 text-[10px] text-green-600 font-semibold">
              <span className="w-1.5 h-1.5 rounded-full bg-green-500 inline-block" />streaming · 30s
            </span>
          </div>
          <div className="grid grid-cols-2 gap-2">
            {metricKeys.slice(0, 4).map(key => {
              const { current, delta, dir, bad, series } = trendInfo(key);
              if (current === null) return null;
              return (
                <VitalCard key={key} vitalKey={key}
                  current={current} delta={delta} dir={dir} bad={bad} series={series} />
              );
            })}
            {(() => {
              const { current, delta, dir, bad, series } = trendInfo("activity_steps");
              if (current === null) return null;
              return (
                <VitalCard vitalKey="activity_steps"
                  current={current} delta={delta} dir={dir} bad={bad} series={series} fullWidth />
              );
            })()}
          </div>
        </section>

        {/* Care Plan */}
        <section>
          <div className="flex items-center justify-between mb-2.5">
            <span className="text-[10px] font-bold tracking-widest uppercase text-gray-500">Care Plan</span>
            <button className="text-xs text-blue-600 font-medium hover:text-blue-700">Edit</button>
          </div>
          <div className="divide-y divide-gray-100">
            {carePlan.map((item, i) => (
              <div key={i} className="flex items-center justify-between py-2 first:pt-0 last:pb-0">
                <div className="flex items-center gap-2">
                  {item.done ? (
                    <div className="w-4 h-4 rounded bg-teal-600 flex items-center justify-center flex-shrink-0">
                      <Check className="w-2.5 h-2.5 text-white" strokeWidth={3} />
                    </div>
                  ) : (
                    <div className="w-4 h-4 rounded border-2 border-gray-300 flex-shrink-0" />
                  )}
                  <span className={`text-xs ${item.done ? "text-gray-400 line-through" : "text-gray-800 font-medium"}`}>
                    {item.name}
                  </span>
                </div>
                <span className={`text-[10px] flex-shrink-0 ml-2 ${item.pending ? "text-orange-500 font-medium" : "text-gray-400"}`}>
                  {item.status}
                </span>
              </div>
            ))}
          </div>
        </section>

        {/* Audit */}
        <section>
          <div className="flex items-center justify-between mb-2.5">
            <span className="text-[10px] font-bold tracking-widest uppercase text-gray-500">Audit — Last 30m</span>
            <button className="text-xs text-blue-600 font-medium hover:text-blue-700">Full log</button>
          </div>
          <div className="divide-y divide-gray-100">
            {auditRows.map((item, i) => (
              <div key={i} className="flex gap-2.5 py-2 first:pt-0 last:pb-0">
                <span className="text-[10px] text-gray-400 font-mono w-9 flex-shrink-0 pt-px tabular-nums">{item.time}</span>
                <div>
                  <div className="text-xs text-gray-800 font-medium leading-tight">{item.event}</div>
                  <div className="text-[10px] text-gray-400 mt-0.5">{item.agent}</div>
                </div>
              </div>
            ))}
            {auditRows.length === 0 && (
              <p className="text-xs text-gray-400 py-1">No recent activity</p>
            )}
          </div>
        </section>

      </div>
    </div>
  );
}

// ── ROOT ──────────────────────────────────────────────────────────────────────
export default function VigilDashboard() {
  const [patients, setPatients] = useState([]);
  const [selected, setSelected] = useState(null);
  const [loadingList, setLoadingList] = useState(true);

  const loadList = useCallback(() => {
    apiFetch(API).then(ps => {
      // Attach recent actions + vitals (needed for sidebar sparklines & badges)
      Promise.all(ps.map(p =>
        apiFetch(`${API}/${p.id}`).then(d => ({
          ...p,
          latest_risk: d.latest_risk,
          _actions: d.agent_actions || [],
          _vitals:  d.vitals || [],
        }))
      )).then(enriched => {
        setPatients(enriched);
        if (!selected) {
          const first = enriched[0];
          if (first) setSelected(first.id);
        }
        setLoadingList(false);
      });
    }).catch(() => setLoadingList(false));
  }, [selected]);

  useEffect(() => { loadList(); }, []);

  // Auto-refresh patient list every 30s
  useEffect(() => {
    const t = setInterval(loadList, 30000);
    return () => clearInterval(t);
  }, [loadList]);

  if (loadingList) {
    return (
      <div className="flex h-screen items-center justify-center bg-gray-50">
        <RefreshCw className="w-6 h-6 text-gray-400 animate-spin mr-2" />
        <span className="text-sm text-gray-500">Connecting to Vigil…</span>
      </div>
    );
  }

  return (
    <div className="flex flex-col h-screen overflow-hidden bg-gray-50 antialiased">
      <TopBar patientCount={patients.length} />
      <div className="flex flex-1 min-h-0 overflow-hidden">
        {/* Left panel — hidden below md */}
        <div className="hidden md:flex md:flex-col md:flex-shrink-0">
          <PatientPanel patients={patients} selected={selected} onSelect={setSelected} />
        </div>
        {/* Middle — always visible, takes remaining space */}
        <PatientDetail patientId={selected} onApprove={loadList} />
        {/* Right rail — hidden below lg */}
        <div className="hidden lg:flex lg:flex-col lg:flex-shrink-0">
          <RightRail patientId={selected} />
        </div>
      </div>
    </div>
  );
}
