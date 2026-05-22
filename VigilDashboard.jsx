import React, { useState } from "react";
import {
  LineChart,
  Line,
  ResponsiveContainer,
  AreaChart,
  Area,
} from "recharts";
import {
  Search,
  Bell,
  Phone,
  Mail,
  MoreHorizontal,
  Check,
  X,
  AlertTriangle,
} from "lucide-react";

// ── Seed-based pseudo-random for stable sparklines ─────────────────────────
function seededRand(seed) {
  let s = seed;
  return () => {
    s = (s * 1664525 + 1013904223) & 0xffffffff;
    return (s >>> 0) / 0xffffffff;
  };
}

function mkSpark(base, len = 14, trend = 0, noise = 2, seed = 1) {
  const rand = seededRand(seed);
  return Array.from({ length: len }, (_, i) => ({
    v: base + trend * i + (rand() - 0.5) * noise,
  }));
}

// ── Zone badge config ──────────────────────────────────────────────────────
const ZONE_CLS = {
  1: "bg-green-50 text-green-700",
  2: "bg-blue-50 text-blue-700",
  3: "bg-orange-50 text-orange-700",
  4: "bg-red-50 text-red-700",
};

const ZONE_DOT = {
  1: "bg-green-400",
  2: "bg-blue-400",
  3: "bg-orange-400",
  4: "bg-red-500",
};

// ── Static data ────────────────────────────────────────────────────────────
const PATIENTS = {
  critical: [
    {
      id: "eleanor",
      name: "Eleanor Vasquez",
      age: 81,
      sex: "F",
      diag: "Hip replacement",
      day: 1,
      lastSeen: "1m ago",
      newCount: 2,
      badge: "ESCALATING",
      spark: mkSpark(88, 14, 1.4, 4, 11),
      sparkColor: "#dc2626",
    },
  ],
  high: [
    {
      id: "james",
      name: "James Whitfield",
      age: 72,
      sex: "M",
      diag: "Post-cardiac surgery (CABG)",
      day: 4,
      lastSeen: "8m ago",
      newCount: 1,
      badge: "APPROVAL",
      spark: mkSpark(80, 14, 1.5, 2, 22),
      sparkColor: "#d97706",
    },
  ],
  moderate: [
    {
      id: "robert",
      name: "Robert Okafor",
      age: 58,
      sex: "M",
      diag: "Pulmonary COPD",
      day: 3,
      lastSeen: "2h ago",
      newCount: 0,
      spark: mkSpark(75, 14, 0.3, 2, 33),
      sparkColor: "#9ca3af",
    },
    {
      id: "david",
      name: "David Torres",
      age: 45,
      sex: "M",
      diag: "Cardiac atrial fibrillation",
      day: 2,
      lastSeen: "44m ago",
      newCount: 0,
      spark: mkSpark(78, 14, 0.4, 2, 44),
      sparkColor: "#9ca3af",
    },
    {
      id: "marcus",
      name: "Marcus Heller",
      age: 61,
      sex: "M",
      diag: "Cardiac stent placement",
      day: 5,
      lastSeen: "3h ago",
      newCount: 0,
      spark: mkSpark(72, 14, -0.2, 1.5, 55),
      sparkColor: "#9ca3af",
    },
  ],
  stable: [
    {
      id: "margaret",
      name: "Margaret Chen",
      age: 67,
      sex: "F",
      diag: "Orthopedic total knee",
      day: 6,
      lastSeen: "4h ago",
      newCount: 0,
      spark: mkSpark(68, 14, 0, 1, 66),
      sparkColor: "#d1d5db",
    },
    {
      id: "sandra",
      name: "Sandra Kim",
      age: 54,
      sex: "F",
      diag: "General appendectomy",
      day: 2,
      lastSeen: "1h ago",
      newCount: 0,
      spark: mkSpark(70, 14, 0, 0.8, 77),
      sparkColor: "#d1d5db",
    },
    {
      id: "priya",
      name: "Priya Nair",
      age: 38,
      sex: "F",
      diag: "Orthopedic ACL",
      day: 3,
      lastSeen: "30m ago",
      newCount: 0,
      spark: mkSpark(72, 14, 0.1, 0.6, 88),
      sparkColor: "#d1d5db",
    },
  ],
};

const FEED = [
  {
    type: "agent",
    agent: "RISKAGENT",
    zone: 1,
    zoneLabel: "Z1 · Auto",
    time: "21:02",
    ago: "3m ago",
    title: "Risk updated to HIGH",
    body: "Combined signals: HR +18% above baseline, SpO₂ at 94.4% (below threshold), patient-reported dyspnea and leg heaviness. Escalating risk score from MODERATE.",
  },
  {
    type: "agent",
    agent: "TRIAGEAGENT",
    zone: 3,
    zoneLabel: "Z3 · Approval",
    time: "20:58",
    ago: "7m ago",
    title: "Action awaiting approval",
    body: "Proposed: book telehealth with Dr. Aronson (Cardiology) — next available slot 14:30. Awaiting coordinator review.",
  },
  {
    type: "sms-in",
    from: "James",
    initials: "JW",
    time: "20:54",
    ago: "11m ago",
    text: "Yeah I noticed it more today — even just getting up from the couch feels like a lot. Legs feel puffy too.",
  },
  {
    type: "sms-out",
    time: "20:51",
    ago: "14m ago",
    text: "Hi James, hope you're feeling okay! We've noticed your heart rate has been a bit elevated. How are you feeling overall — any shortness of breath or fatigue?",
  },
  {
    type: "agent",
    agent: "NEGOTIATIONAGENT",
    zone: 2,
    zoneLabel: "Z2 · Advisory",
    time: "20:50",
    ago: "15m ago",
    title: "Outreach initiated",
    body: "Sent SMS check-in to James Whitfield based on HR anomaly detection.",
  },
  {
    type: "agent",
    agent: "MONITORAGENT",
    zone: 1,
    zoneLabel: "Z1 · Auto",
    time: "20:46",
    ago: "19m ago",
    title: "Anomaly detected",
    body: "Heart rate crossed threshold: 96 bpm (+18% vs 48h baseline). Activity steps < 200 for 3+ days. SpO₂ at 94.4%.",
  },
  {
    type: "sms-in",
    from: "James",
    initials: "JW",
    time: "18:12",
    ago: "2h ago",
    text: "Doing alright, thanks. A bit tired but nothing too unusual.",
  },
  {
    type: "sms-out",
    time: "18:10",
    ago: "2h ago",
    text: "Morning James — quick check-in from your care team. How are you feeling today?",
  },
  {
    type: "agent",
    agent: "MONITORAGENT",
    zone: 1,
    zoneLabel: "Z1 · Auto",
    time: "08:00",
    ago: "13h ago",
    title: "Daily check-in scheduled",
    body: "Routine morning check-in queued for 08:00 AM.",
  },
];

const VITALS = [
  {
    key: "hr",
    label: "HEART RATE",
    value: 96,
    unit: "bpm",
    delta: 3.4,
    dir: "up",
    bad: true,
    color: "#d97706",
    baseline: "78 bpm",
    period: "48h",
    spark: mkSpark(78, 14, 1.5, 2, 1),
  },
  {
    key: "spo2",
    label: "SPO₂",
    value: 94.4,
    unit: "%",
    delta: 0.8,
    dir: "down",
    bad: true,
    color: "#2563eb",
    baseline: "96%",
    period: "48h",
    spark: mkSpark(96, 14, -0.8, 0.3, 2),
  },
  {
    key: "rr",
    label: "RESP RATE",
    value: 20,
    unit: "/min",
    delta: 8.6,
    dir: "up",
    bad: true,
    color: "#7c3aed",
    baseline: "16/min",
    period: "48h",
    spark: mkSpark(16, 14, 0.8, 0.5, 3),
  },
  {
    key: "sleep",
    label: "SLEEP SCORE",
    value: 58,
    unit: "",
    delta: 4.5,
    dir: "down",
    bad: true,
    color: "#6b7280",
    baseline: "72",
    period: "48h",
    spark: mkSpark(72, 14, -0.9, 1, 4),
  },
];

const ACTIVITY = {
  key: "activity",
  label: "ACTIVITY",
  value: 91,
  unit: "steps",
  delta: 65.3,
  dir: "down",
  bad: true,
  color: "#d97706",
  baseline: "950 steps",
  period: "48h",
  spark: mkSpark(950, 14, -65, 20, 5),
};

const CARE_PLAN = [
  { name: "Daily SMS check-in", done: true, status: "8:00 AM", pending: false },
  { name: "Cardio follow-up", done: false, status: "Pending approval", pending: true },
  { name: "PT consult", done: false, status: "Day 7", pending: false },
  { name: "Discharge from monitoring", done: false, status: "Day 14", pending: false },
];

const AUDIT = [
  { time: "20:58", event: "Proposed telehealth", agent: "Vigil-TriageAgent" },
  { time: "20:51", event: "Sent SMS check-in", agent: "Vigil-NegotiationAgent" },
  { time: "20:46", event: "Flagged HR anomaly", agent: "Vigil-MonitorAgent" },
  { time: "20:42", event: "Opened patient panel", agent: "Rina Mehta, RN" },
];

// ── Sparkline ──────────────────────────────────────────────────────────────
function Spark({ data, color, h = 20 }) {
  return (
    <ResponsiveContainer width="100%" height={h}>
      <LineChart data={data} margin={{ top: 2, right: 0, bottom: 2, left: 0 }}>
        <Line
          type="monotone"
          dataKey="v"
          stroke={color}
          strokeWidth={1.5}
          dot={false}
          isAnimationActive={false}
        />
      </LineChart>
    </ResponsiveContainer>
  );
}

// ── SidebarSpark (fixed-width container) ───────────────────────────────────
function SidebarSpark({ data, color }) {
  return (
    <div className="flex-shrink-0" style={{ width: 52, height: 20 }}>
      <Spark data={data} color={color} h={20} />
    </div>
  );
}

// ── Patient card ───────────────────────────────────────────────────────────
function PatientCard({ patient, selected, onSelect, borderColor, dimText }) {
  const badgeCls =
    patient.badge === "ESCALATING"
      ? "bg-red-50 text-red-600"
      : "bg-orange-50 text-orange-600";

  return (
    <button
      onClick={() => onSelect(patient.id)}
      className={[
        "w-full text-left px-3.5 py-2.5 border-l-2 transition-colors",
        selected ? "bg-orange-50" : "hover:bg-gray-50",
      ].join(" ")}
      style={{ borderLeftColor: borderColor || "transparent" }}
    >
      <div className="flex items-center justify-between gap-1.5">
        <div className="flex items-center gap-1.5 min-w-0 flex-1">
          <span
            className={[
              "text-sm font-semibold truncate",
              dimText ? "text-gray-400" : "text-gray-900",
            ].join(" ")}
          >
            {patient.name}
          </span>
          {patient.badge && (
            <span
              className={`flex-shrink-0 text-[10px] font-bold tracking-wide uppercase px-1.5 py-px rounded ${badgeCls}`}
            >
              {patient.badge}
            </span>
          )}
        </div>
        <SidebarSpark data={patient.spark} color={patient.sparkColor} />
      </div>
      <div
        className={[
          "text-xs mt-0.5",
          dimText ? "text-gray-400" : "text-gray-500",
        ].join(" ")}
      >
        {patient.age}
        {patient.sex} · {patient.diag}
      </div>
      <div className="text-xs text-gray-400 mt-0.5">
        Day {patient.day} · {patient.lastSeen}
        {patient.newCount > 0 && (
          <span className="text-orange-500 font-semibold">
            {" "}· {patient.newCount} new
          </span>
        )}
      </div>
    </button>
  );
}

// ── Group label ────────────────────────────────────────────────────────────
function GroupLabel({ label, count, dotColor }) {
  return (
    <div className="flex items-center gap-1.5 px-3.5 pt-3 pb-1">
      <span
        className="w-1.5 h-1.5 rounded-full flex-shrink-0"
        style={{ background: dotColor }}
      />
      <span className="text-[10px] font-bold tracking-widest uppercase text-gray-400">
        {label} {count}
      </span>
    </div>
  );
}

// ── LEFT COLUMN ────────────────────────────────────────────────────────────
function PatientPanel({ selected, onSelect }) {
  const total =
    PATIENTS.critical.length +
    PATIENTS.high.length +
    PATIENTS.moderate.length +
    PATIENTS.stable.length;
  const needsReview = PATIENTS.critical.length + PATIENTS.high.length;

  return (
    <div className="w-60 flex-shrink-0 border-r border-gray-200 bg-white flex flex-col overflow-hidden">
      {/* Header */}
      <div className="flex items-center justify-between px-3.5 py-3 border-b border-gray-100 flex-shrink-0">
        <span className="text-[10px] font-bold tracking-widest uppercase text-gray-400">
          Patient Panel
        </span>
        <span className="bg-gray-700 text-white text-[10px] font-bold px-2 py-0.5 rounded-full">
          {total}
        </span>
      </div>

      {/* Filters */}
      <div className="px-3 pt-2.5 pb-2 flex flex-wrap gap-1.5 flex-shrink-0">
        <button className="text-[11px] font-semibold px-2.5 py-1 rounded-full bg-gray-900 text-white">
          All {total}
        </button>
        <button className="flex items-center gap-1 text-[11px] font-medium px-2.5 py-1 rounded-full border border-orange-200 text-orange-600 bg-orange-50">
          <span className="w-1.5 h-1.5 rounded-full bg-orange-500 inline-block" />
          Needs review {needsReview}
        </button>
        <button className="flex items-center gap-1 text-[11px] font-medium px-2.5 py-1 rounded-full border border-red-200 text-red-600 bg-red-50">
          <span className="w-1.5 h-1.5 rounded-full bg-red-500 inline-block" />
          Critical {PATIENTS.critical.length}
        </button>
        <button className="text-[11px] font-medium px-2.5 py-1 rounded-full border border-gray-200 text-gray-600">
          Watching {PATIENTS.high.length}
        </button>
        <button className="text-[11px] font-medium px-2.5 py-1 rounded-full border border-gray-200 text-gray-600">
          Stable {PATIENTS.moderate.length + PATIENTS.stable.length}
        </button>
      </div>

      {/* Scrollable list */}
      <div className="flex-1 overflow-y-auto min-h-0">
        <GroupLabel
          label="Critical"
          count={PATIENTS.critical.length}
          dotColor="#dc2626"
        />
        {PATIENTS.critical.map((p) => (
          <PatientCard
            key={p.id}
            patient={p}
            selected={selected === p.id}
            onSelect={onSelect}
            borderColor="#dc2626"
          />
        ))}

        <GroupLabel
          label="High"
          count={PATIENTS.high.length}
          dotColor="#d97706"
        />
        {PATIENTS.high.map((p) => (
          <PatientCard
            key={p.id}
            patient={p}
            selected={selected === p.id}
            onSelect={onSelect}
            borderColor="#d97706"
          />
        ))}

        <GroupLabel
          label="Moderate"
          count={PATIENTS.moderate.length}
          dotColor="#9ca3af"
        />
        {PATIENTS.moderate.map((p) => (
          <PatientCard
            key={p.id}
            patient={p}
            selected={selected === p.id}
            onSelect={onSelect}
            borderColor="transparent"
          />
        ))}

        <GroupLabel
          label="Stable"
          count={PATIENTS.stable.length}
          dotColor="#d1d5db"
        />
        {PATIENTS.stable.map((p) => (
          <PatientCard
            key={p.id}
            patient={p}
            selected={selected === p.id}
            onSelect={onSelect}
            borderColor="transparent"
            dimText
          />
        ))}

        <div className="h-2" />
      </div>

      {/* Legend */}
      <div className="border-t border-gray-100 px-3.5 py-2.5 flex items-center gap-3 flex-shrink-0">
        {[
          { color: "#dc2626", label: "Critical", filled: true },
          { color: "#d97706", label: "High", filled: true },
          { color: "#9ca3af", label: "Mod", filled: false },
          { color: "#d1d5db", label: "Stable", filled: false },
        ].map(({ color, label, filled }) => (
          <div key={label} className="flex items-center gap-1">
            <span
              className="w-2 h-2 rounded-full flex-shrink-0"
              style={
                filled
                  ? { background: color }
                  : { border: `1.5px solid ${color}`, background: "transparent" }
              }
            />
            <span className="text-[10px] text-gray-400">{label}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

// ── MIDDLE COLUMN ──────────────────────────────────────────────────────────
function PatientDetail() {
  const [activeTab, setActiveTab] = useState("All");
  const tabs = ["All", "SMS", "Agents", "Audit"];

  const filteredFeed =
    activeTab === "All"
      ? FEED
      : activeTab === "SMS"
      ? FEED.filter((f) => f.type.startsWith("sms"))
      : activeTab === "Agents"
      ? FEED.filter((f) => f.type === "agent")
      : FEED.filter((f) => f.type === "agent"); // Audit — same for demo

  return (
    <div className="flex-1 min-w-0 bg-gray-50 overflow-y-auto">
      <div className="p-4 space-y-3">
        {/* Patient header */}
        <div className="bg-white rounded-xl border border-gray-200 p-4">
          <div className="flex items-start justify-between gap-3 mb-3">
            <div className="flex items-center gap-2.5 flex-wrap">
              <span className="text-2xl font-bold text-gray-900">
                James Whitfield
              </span>
              <span className="flex items-center gap-1.5 text-xs font-bold px-2.5 py-1 rounded-full bg-orange-50 text-orange-600 border border-orange-200">
                <span className="w-2 h-2 rounded-full bg-orange-500 inline-block" />
                HIGH
              </span>
            </div>
            <div className="flex items-center gap-2 flex-shrink-0">
              <button className="flex items-center gap-1.5 px-3 py-1.5 border border-gray-200 rounded-lg text-sm text-gray-700 hover:bg-gray-50 transition-colors">
                <Phone className="w-3.5 h-3.5" />
                Call
              </button>
              <button className="flex items-center gap-1.5 px-3 py-1.5 border border-gray-200 rounded-lg text-sm text-gray-700 hover:bg-gray-50 transition-colors">
                <Mail className="w-3.5 h-3.5" />
                Message
              </button>
              <button className="px-2.5 py-1.5 border border-gray-200 rounded-lg text-gray-500 hover:bg-gray-50 transition-colors">
                <MoreHorizontal className="w-4 h-4" />
              </button>
            </div>
          </div>
          <div className="flex flex-wrap gap-x-6 gap-y-2.5">
            {[
              ["MRN", "MRN-48211"],
              ["AGE / SEX", "72 · M"],
              ["PROCEDURE", "Post-cardiac surgery (CA…)"],
              ["DISCHARGE", "Day 4"],
              ["PHONE", "+1 (555) 000-1001"],
              ["LAST CONTACT", "8m ago"],
            ].map(([label, value]) => (
              <div key={label} className="flex flex-col gap-0.5">
                <span className="text-[10px] font-bold tracking-widest uppercase text-gray-400">
                  {label}
                </span>
                <span className="text-sm font-medium text-gray-900">{value}</span>
              </div>
            ))}
          </div>
        </div>

        {/* Alert banner */}
        <div className="bg-amber-50 border border-amber-200 border-l-4 border-l-amber-400 rounded-xl p-3.5">
          <div className="flex items-center gap-2 mb-1.5">
            <AlertTriangle className="w-4 h-4 text-amber-600 flex-shrink-0" />
            <span className="text-sm font-semibold text-amber-700">
              High risk · coordinator review
            </span>
            <span className="ml-auto text-xs bg-white/60 border border-amber-200 px-2 py-0.5 rounded-full text-amber-700 flex-shrink-0">
              RiskAgent · confidence 0.84
            </span>
          </div>
          <p className="text-sm text-amber-800 leading-relaxed">
            Patient reports shortness of breath and fatigue when walking. Heart
            rate elevated, SpO₂ trending down. Self-reported leg heaviness —
            possible fluid retention.
          </p>
        </div>

        {/* Zone 3 action card */}
        <div className="bg-white rounded-xl border border-gray-200 p-4">
          <div className="flex items-center justify-between gap-2 mb-3">
            <div className="flex items-center gap-2">
              <span className="text-xs font-bold px-2.5 py-1 rounded-full bg-orange-50 text-orange-600 border border-orange-200">
                Zone 3 · Approval required
              </span>
              <span className="text-xs text-gray-400">
                TriageAgent · confidence 0.84
              </span>
            </div>
            <span className="text-xs text-gray-400 flex-shrink-0">
              Suggested response in 22m
            </span>
          </div>

          <h3 className="text-xl font-normal text-gray-900 mb-4 leading-snug">
            The AI wants to{" "}
            <strong className="font-bold">book telehealth visit</strong>
          </h3>

          <div className="space-y-3 mb-4">
            <div className="flex gap-4">
              <span className="text-[10px] font-bold tracking-widest uppercase text-gray-400 w-28 flex-shrink-0 pt-0.5 leading-relaxed">
                WHY
              </span>
              <p className="text-sm text-gray-700 leading-relaxed">
                Heart rate +18% vs baseline, SpO₂ trending down 0.8% over 48h,
                and patient-reported dyspnea + leg heaviness. Pattern consistent
                with early fluid retention post-CABG. Recommend cardiology
                telehealth within 4 hours.
              </p>
            </div>
            <div className="flex gap-4">
              <span className="text-[10px] font-bold tracking-widest uppercase text-gray-400 w-28 flex-shrink-0 pt-0.5 leading-relaxed">
                WHAT WILL HAPPEN
              </span>
              <ol className="text-sm text-gray-700 leading-relaxed list-decimal pl-4 space-y-1">
                <li>Schedule with Dr. Aronson — next slot 14:30</li>
                <li>SMS confirmation sent to patient with calendar link</li>
                <li>Note pushed to EHR · order routed to Dr. Aronson</li>
              </ol>
            </div>
          </div>

          <div className="flex items-center gap-2 pt-3 border-t border-gray-100">
            <button className="flex items-center gap-1.5 px-4 py-2 bg-gray-900 text-white text-sm font-semibold rounded-lg hover:bg-gray-800 transition-colors">
              <Check className="w-3.5 h-3.5" />
              Approve &amp; book
            </button>
            <button className="flex items-center gap-1.5 px-4 py-2 border border-gray-200 text-sm text-gray-700 rounded-lg hover:bg-gray-50 transition-colors">
              <X className="w-3.5 h-3.5" />
              Override
            </button>
            <button className="text-sm text-gray-400 px-2 py-2 hover:text-gray-600 transition-colors">
              More options
            </button>
            <div className="ml-auto flex items-center gap-3 text-[11px] text-gray-400">
              <span className="flex items-center gap-1">
                <kbd className="bg-gray-100 border border-gray-200 rounded px-1.5 py-0.5 font-mono text-[10px] text-gray-500">
                  A
                </kbd>{" "}
                approve
              </span>
              <span className="flex items-center gap-1">
                <kbd className="bg-gray-100 border border-gray-200 rounded px-1.5 py-0.5 font-mono text-[10px] text-gray-500">
                  X
                </kbd>{" "}
                reject
              </span>
            </div>
          </div>
        </div>

        {/* Activity feed */}
        <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
          <div className="flex items-center justify-between px-4 pt-4 pb-0">
            <span className="text-sm font-bold text-gray-900">Activity</span>
          </div>

          {/* Tabs */}
          <div className="flex border-b border-gray-200 px-4 mt-2 gap-1">
            {tabs.map((t) => (
              <button
                key={t}
                onClick={() => setActiveTab(t)}
                className={[
                  "text-sm px-3 py-2 border-b-2 transition-colors -mb-px",
                  activeTab === t
                    ? "border-gray-900 text-gray-900 font-semibold"
                    : "border-transparent text-gray-500 hover:text-gray-700",
                ].join(" ")}
              >
                {t}
              </button>
            ))}
          </div>

          {/* Feed */}
          <div className="divide-y divide-gray-100">
            {filteredFeed.map((item, i) => {
              if (item.type === "agent") {
                return (
                  <div key={i} className="px-4 py-3">
                    <div className="flex items-center justify-between mb-1.5">
                      <div className="flex items-center gap-2">
                        <span
                          className={`w-2 h-2 rounded-full inline-block flex-shrink-0 ${ZONE_DOT[item.zone]}`}
                        />
                        <span className="text-[10px] font-bold tracking-wider text-gray-500">
                          {item.agent}
                        </span>
                        <span
                          className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${ZONE_CLS[item.zone]}`}
                        >
                          {item.zoneLabel}
                        </span>
                      </div>
                      <span className="text-[11px] text-gray-400 flex-shrink-0">
                        {item.time} · {item.ago}
                      </span>
                    </div>
                    <p className="text-sm font-semibold text-gray-900 mb-0.5">
                      {item.title}
                    </p>
                    {item.body && (
                      <p className="text-xs text-gray-500 leading-relaxed">
                        {item.body}
                      </p>
                    )}
                  </div>
                );
              }
              if (item.type === "sms-in") {
                return (
                  <div key={i} className="px-4 py-3">
                    <div className="flex items-center gap-2 mb-2">
                      <div className="w-6 h-6 rounded-full bg-gray-200 flex items-center justify-center text-[10px] font-bold text-gray-600 flex-shrink-0">
                        {item.initials}
                      </div>
                      <span className="text-[11px] text-gray-400">
                        {item.from} · {item.time} · {item.ago}
                      </span>
                    </div>
                    <div className="ml-8">
                      <span className="inline-block bg-gray-100 text-gray-900 text-sm rounded-2xl rounded-tl-sm px-3.5 py-2.5 max-w-sm leading-relaxed">
                        {item.text}
                      </span>
                    </div>
                  </div>
                );
              }
              if (item.type === "sms-out") {
                return (
                  <div key={i} className="px-4 py-3">
                    <div className="flex items-center justify-end gap-2 mb-2">
                      <span className="text-[11px] text-gray-400">
                        Vigil via SMS · {item.time} · {item.ago}
                      </span>
                      <div className="w-6 h-6 rounded-full bg-gray-700 flex items-center justify-center text-[10px] font-bold text-white flex-shrink-0">
                        VG
                      </div>
                    </div>
                    <div className="flex justify-end">
                      <span className="inline-block bg-gray-800 text-white text-sm rounded-2xl rounded-tr-sm px-3.5 py-2.5 max-w-sm leading-relaxed">
                        {item.text}
                      </span>
                    </div>
                  </div>
                );
              }
              return null;
            })}
          </div>
        </div>
      </div>
    </div>
  );
}

// ── Vital card ─────────────────────────────────────────────────────────────
function VitalCard({ vital }) {
  const arrow = vital.dir === "up" ? "↑" : "↓";
  const deltaColor = vital.bad ? "text-red-500" : "text-green-600";
  const displayVal =
    vital.value === Math.floor(vital.value)
      ? vital.value
      : vital.value.toFixed(1);

  return (
    <div className="border border-gray-200 rounded-lg p-3 bg-white">
      <div className="text-[10px] font-bold tracking-widest uppercase text-gray-400 mb-1.5">
        {vital.label}
      </div>
      <div className="flex items-end justify-between gap-1 mb-1.5">
        <div className="leading-none">
          <span className="text-2xl font-bold text-gray-900">{displayVal}</span>
          {vital.unit && (
            <span className="text-xs text-gray-400 ml-1">{vital.unit}</span>
          )}
        </div>
        <span className={`text-xs font-semibold ${deltaColor}`}>
          {arrow}
          {vital.delta}%
        </span>
      </div>
      <div className="w-full h-5 mb-1">
        <Spark data={vital.spark} color={vital.color} h={20} />
      </div>
      <div className="text-[10px] text-gray-400">
        vs {vital.baseline} · {vital.period}
      </div>
    </div>
  );
}

// ── RIGHT COLUMN ───────────────────────────────────────────────────────────
function RightRail() {
  return (
    <div className="w-64 flex-shrink-0 border-l border-gray-200 bg-white overflow-y-auto">
      <div className="p-4 space-y-6">
        {/* Live Vitals */}
        <section>
          <div className="flex items-center justify-between mb-3">
            <span className="text-[10px] font-bold tracking-widest uppercase text-gray-500">
              Live Vitals
            </span>
            <span className="flex items-center gap-1 text-[10px] text-green-600 font-semibold">
              <span className="w-1.5 h-1.5 rounded-full bg-green-500 inline-block" />
              streaming · 12s lag
            </span>
          </div>
          <div className="grid grid-cols-2 gap-2">
            {VITALS.map((v) => (
              <VitalCard key={v.key} vital={v} />
            ))}
            <div className="col-span-2">
              <VitalCard vital={ACTIVITY} />
            </div>
          </div>
        </section>

        {/* Care Plan */}
        <section>
          <div className="flex items-center justify-between mb-2.5">
            <span className="text-[10px] font-bold tracking-widest uppercase text-gray-500">
              Care Plan
            </span>
            <button className="text-xs text-blue-600 font-medium hover:text-blue-700">
              Edit
            </button>
          </div>
          <div className="divide-y divide-gray-100">
            {CARE_PLAN.map((item, i) => (
              <div
                key={i}
                className="flex items-center justify-between py-2 first:pt-0 last:pb-0"
              >
                <div className="flex items-center gap-2">
                  {item.done ? (
                    <div className="w-4 h-4 rounded bg-teal-600 flex items-center justify-center flex-shrink-0">
                      <Check className="w-2.5 h-2.5 text-white" strokeWidth={3} />
                    </div>
                  ) : (
                    <div className="w-4 h-4 rounded border-2 border-gray-300 flex-shrink-0" />
                  )}
                  <span
                    className={`text-xs ${
                      item.done
                        ? "text-gray-400 line-through"
                        : "text-gray-800 font-medium"
                    }`}
                  >
                    {item.name}
                  </span>
                </div>
                <span
                  className={`text-[10px] flex-shrink-0 ml-2 ${
                    item.pending ? "text-orange-500 font-medium" : "text-gray-400"
                  }`}
                >
                  {item.status}
                </span>
              </div>
            ))}
          </div>
        </section>

        {/* Audit */}
        <section>
          <div className="flex items-center justify-between mb-2.5">
            <span className="text-[10px] font-bold tracking-widest uppercase text-gray-500">
              Audit — Last 30m
            </span>
            <button className="text-xs text-blue-600 font-medium hover:text-blue-700">
              Full log
            </button>
          </div>
          <div className="divide-y divide-gray-100">
            {AUDIT.map((item, i) => (
              <div key={i} className="flex gap-2.5 py-2 first:pt-0 last:pb-0">
                <span className="text-[10px] text-gray-400 font-mono w-9 flex-shrink-0 pt-px tabular-nums">
                  {item.time}
                </span>
                <div>
                  <div className="text-xs text-gray-800 font-medium leading-tight">
                    {item.event}
                  </div>
                  <div className="text-[10px] text-gray-400 mt-0.5">{item.agent}</div>
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}

// ── TOP BAR ────────────────────────────────────────────────────────────────
function TopBar() {
  return (
    <div className="h-12 flex-shrink-0 bg-white border-b border-gray-200 flex items-center px-4 gap-4 z-10">
      {/* Logo */}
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

      {/* Search */}
      <div className="flex-1 max-w-md">
        <div className="flex items-center gap-2 bg-gray-100 border border-gray-200 rounded-lg px-3 py-1.5">
          <Search className="w-3.5 h-3.5 text-gray-400 flex-shrink-0" />
          <span className="text-sm text-gray-400 flex-1 whitespace-nowrap">
            Search patients, MRN, procedure…
          </span>
          <kbd className="text-[10px] bg-gray-200 text-gray-500 px-1.5 py-0.5 rounded font-mono flex-shrink-0">
            ⌘K
          </kbd>
        </div>
      </div>

      <div className="flex-1" />

      {/* Time */}
      <div className="text-right flex-shrink-0">
        <div className="text-base font-bold text-gray-900 leading-none">21:04</div>
        <div className="text-[10px] text-gray-400 mt-0.5">UTC · auto-refresh 30s</div>
      </div>

      {/* Bell */}
      <button className="relative p-1 text-gray-500 hover:text-gray-700 flex-shrink-0">
        <Bell className="w-5 h-5" />
        <span className="absolute top-0.5 right-0.5 w-2 h-2 bg-red-500 rounded-full" />
      </button>

      {/* Avatar */}
      <div className="flex items-center gap-2 flex-shrink-0">
        <div className="w-8 h-8 rounded-full bg-slate-800 flex items-center justify-center text-white text-xs font-bold">
          RM
        </div>
        <div>
          <div className="text-xs font-semibold text-gray-900 leading-none">
            Rina Mehta, RN
          </div>
          <div className="text-[10px] text-gray-400 mt-0.5">
            Care Coordinator · on shift
          </div>
        </div>
      </div>
    </div>
  );
}

// ── ROOT ───────────────────────────────────────────────────────────────────
export default function VigilDashboard() {
  const [selected, setSelected] = useState("james");

  return (
    <div className="flex flex-col h-screen overflow-hidden bg-gray-50 font-sans antialiased">
      <TopBar />
      <div className="flex flex-1 min-h-0">
        <PatientPanel selected={selected} onSelect={setSelected} />
        <PatientDetail />
        <RightRail />
      </div>
    </div>
  );
}
