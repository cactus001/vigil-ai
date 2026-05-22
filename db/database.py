import sqlite3
import os
import random
from datetime import datetime, timedelta, date

DB_PATH = os.environ.get("DB_PATH", os.path.join(os.path.dirname(__file__), "vigil.db"))


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_conn()
    c = conn.cursor()

    c.executescript("""
    CREATE TABLE IF NOT EXISTS patients (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        age INTEGER,
        sex TEXT,
        diagnosis TEXT,
        discharge_date TEXT,
        discharge_day_number INTEGER,
        risk_baseline TEXT,
        phone TEXT,
        insurance_plan TEXT
    );

    CREATE TABLE IF NOT EXISTS wearable_vitals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id TEXT NOT NULL,
        recorded_at TEXT NOT NULL,
        heart_rate INTEGER,
        spo2 REAL,
        sleep_score INTEGER,
        activity_steps INTEGER,
        respiratory_rate INTEGER,
        FOREIGN KEY (patient_id) REFERENCES patients(id)
    );

    CREATE TABLE IF NOT EXISTS checkin_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id TEXT NOT NULL,
        sent_at TEXT NOT NULL,
        direction TEXT NOT NULL,
        message_text TEXT NOT NULL,
        agent_generated INTEGER DEFAULT 0,
        FOREIGN KEY (patient_id) REFERENCES patients(id)
    );

    CREATE TABLE IF NOT EXISTS risk_assessments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id TEXT NOT NULL,
        assessed_at TEXT NOT NULL,
        risk_level TEXT NOT NULL,
        confidence REAL,
        reasoning TEXT,
        signals_used TEXT,
        agent_action_taken TEXT,
        FOREIGN KEY (patient_id) REFERENCES patients(id)
    );

    CREATE TABLE IF NOT EXISTS agent_actions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id TEXT NOT NULL,
        action_type TEXT NOT NULL,
        taken_at TEXT NOT NULL,
        description TEXT,
        outcome TEXT,
        approved_by TEXT,
        zone INTEGER,
        FOREIGN KEY (patient_id) REFERENCES patients(id)
    );

    CREATE TABLE IF NOT EXISTS deterioration_patterns (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        keywords TEXT NOT NULL,
        risk_hint TEXT,
        red_flags TEXT,
        notes TEXT
    );

    CREATE TABLE IF NOT EXISTS facilities (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        type TEXT,
        address TEXT,
        phone TEXT,
        wait_minutes INTEGER,
        accepts_walkins INTEGER DEFAULT 0
    );

    CREATE TABLE IF NOT EXISTS appointments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id TEXT,
        facility_id INTEGER,
        provider_name TEXT,
        specialty TEXT,
        scheduled_date TEXT,
        scheduled_time TEXT,
        booked INTEGER DEFAULT 0,
        appointment_type TEXT,
        confirmation_number TEXT,
        FOREIGN KEY (patient_id) REFERENCES patients(id),
        FOREIGN KEY (facility_id) REFERENCES facilities(id)
    );

    CREATE TABLE IF NOT EXISTS patient_memory (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id TEXT NOT NULL,
        key TEXT NOT NULL,
        value TEXT,
        updated_at TEXT NOT NULL,
        UNIQUE(patient_id, key),
        FOREIGN KEY (patient_id) REFERENCES patients(id)
    );

    CREATE TABLE IF NOT EXISTS seeded (
        done INTEGER DEFAULT 0
    );
    """)
    conn.commit()

    row = c.execute("SELECT done FROM seeded LIMIT 1").fetchone()
    if not row or row["done"] == 0:
        _seed(conn)
        c.execute("INSERT OR REPLACE INTO seeded (rowid, done) VALUES (1, 1)")
        conn.commit()

    conn.close()


def _seed(conn: sqlite3.Connection):
    rng = random.Random(42)
    c = conn.cursor()
    now = datetime.utcnow()

    # ── patients ──────────────────────────────────────────────────────────────
    patients = [
        ("pt_001", "James Whitfield", 72, "M", "Post-cardiac surgery (CABG)",
         (now - timedelta(days=4)).date().isoformat(), 4, "HIGH",
         "+15550001001", "Medicare Advantage"),
        ("pt_002", "Margaret Chen", 67, "F", "Orthopedic — total knee replacement",
         (now - timedelta(days=6)).date().isoformat(), 6, "LOW",
         "+15550001002", "Blue Cross"),
        ("pt_003", "Robert Okafor", 58, "M", "Pulmonary — COPD exacerbation",
         (now - timedelta(days=3)).date().isoformat(), 3, "MODERATE",
         "+15550001003", "Medicaid"),
        ("pt_004", "Sandra Kim", 54, "F", "General — appendectomy",
         (now - timedelta(days=8)).date().isoformat(), 8, "LOW",
         "+15550001004", "Aetna"),
        ("pt_005", "David Torres", 45, "M", "Cardiac — atrial fibrillation ablation",
         (now - timedelta(days=2)).date().isoformat(), 2, "MODERATE",
         "+15550001005", "United Health"),
        ("pt_006", "Priya Nair", 38, "F", "Orthopedic — ACL reconstruction",
         (now - timedelta(days=10)).date().isoformat(), 10, "LOW",
         "+15550001006", "Cigna"),
    ]
    c.executemany(
        "INSERT OR IGNORE INTO patients VALUES (?,?,?,?,?,?,?,?,?,?)", patients)

    # ── James's wearable vitals — 7 days of deterioration ────────────────────
    james_vitals = [
        # day, hr, spo2, sleep, steps, rr
        (-7, 76, 98.0, 78, 3200, 14),
        (-6, 78, 97.5, 75, 2800, 14),
        (-5, 80, 97.0, 72, 2100, 15),
        (-4, 83, 96.5, 70, 1600, 15),
        (-3, 87, 96.0, 67, 900,  16),
        (-2, 91, 95.5, 64, 450,  17),
        (-1, 94, 95.0, 61, 210,  18),
    ]
    for day_offset, hr, spo2, sleep, steps, rr in james_vitals:
        ts = (now + timedelta(days=day_offset)).replace(
            hour=8, minute=0, second=0, microsecond=0).isoformat()
        c.execute(
            "INSERT INTO wearable_vitals "
            "(patient_id,recorded_at,heart_rate,spo2,sleep_score,activity_steps,respiratory_rate) "
            "VALUES (?,?,?,?,?,?,?)",
            ("pt_001", ts, hr, spo2, sleep, steps, rr),
        )

    # ── stable-ish vitals for other patients ─────────────────────────────────
    other_vitals = {
        "pt_002": (72, 98.0, 74, 4200, 15),
        "pt_003": (82, 94.0, 68, 1800, 18),  # mildly elevated (COPD)
        "pt_004": (70, 99.0, 76, 5100, 14),
        "pt_005": (88, 96.5, 70, 2900, 15),  # mildly elevated post-ablation
        "pt_006": (66, 99.0, 80, 6200, 13),
    }
    for pid, (hr, spo2, sleep, steps, rr) in other_vitals.items():
        for day_offset in range(-7, 0):
            jitter_hr = hr + rng.randint(-3, 3)
            jitter_spo2 = round(spo2 + rng.uniform(-0.3, 0.3), 1)
            jitter_sleep = sleep + rng.randint(-4, 4)
            jitter_steps = steps + rng.randint(-300, 300)
            ts = (now + timedelta(days=day_offset)).replace(
                hour=8, minute=0, second=0, microsecond=0).isoformat()
            c.execute(
                "INSERT INTO wearable_vitals "
                "(patient_id,recorded_at,heart_rate,spo2,sleep_score,activity_steps,respiratory_rate) "
                "VALUES (?,?,?,?,?,?,?)",
                (pid, ts, jitter_hr, jitter_spo2, jitter_sleep, jitter_steps, rr),
            )

    # ── James's check-in message history ─────────────────────────────────────
    msgs = [
        ("pt_001", (now - timedelta(days=3)).isoformat(), "outbound",
         "Hi James, this is Vigil, your hospital's post-discharge monitoring system. "
         "How are you feeling today? Any shortness of breath, chest pain, or unusual fatigue?", 1),
        ("pt_001", (now - timedelta(days=3, hours=-2)).isoformat(), "inbound",
         "Feeling okay I guess. A little tired but doctor said that's normal.", 0),
        ("pt_001", (now - timedelta(days=2)).isoformat(), "outbound",
         "Good to hear from you, James. Are you managing to get up and walk around at all? "
         "And how has your sleep been?", 1),
        ("pt_001", (now - timedelta(days=2, hours=-3)).isoformat(), "inbound",
         "Not much walking, legs feel heavy. Sleep is rough, keep waking up.", 0),
        ("pt_001", (now - timedelta(days=1)).isoformat(), "outbound",
         "Thank you James. Your wearable is showing some changes we want to follow up on. "
         "Can you tell me if you've noticed any swelling in your ankles or feet?", 1),
    ]
    c.executemany(
        "INSERT INTO checkin_messages (patient_id,sent_at,direction,message_text,agent_generated) "
        "VALUES (?,?,?,?,?)", msgs)

    # ── deterioration patterns ────────────────────────────────────────────────
    patterns = [
        ("heart rate increase,tachycardia,pulse elevated",
         "HIGH", "HR > 100 sustained", "Post-cardiac elevation may indicate decompensation"),
        ("spo2 drop,oxygen saturation low,hypoxemia",
         "HIGH", "SpO2 < 90%", "Desaturation post-cardiac or pulm surgery is critical"),
        ("chest pain,chest pressure,chest tightness",
         "CRITICAL", "Any chest pain post-cardiac", "Immediate ER evaluation required"),
        ("shortness of breath,dyspnea,breathing difficulty,short of breath",
         "HIGH", "Shortness of breath on exertion", "Warrants telehealth evaluation; CRITICAL only if severe/at rest"),
        ("ankle swelling,edema,swollen feet,leg swelling",
         "HIGH", "Bilateral edema", "Sign of fluid overload / cardiac decompensation"),
        ("activity decline,not walking,sedentary,bed bound",
         "MODERATE", "Activity < 500 steps for 48h", "Deconditioning and DVT risk"),
        ("sleep disruption,insomnia,waking at night,poor sleep",
         "MODERATE", "Sleep score < 60", "Sleep disruption may signal pain or respiratory issues"),
        ("fever,temperature elevated,chills",
         "HIGH", "Temp > 101.5F", "Post-surgical infection risk"),
        ("wound redness,incision pain,wound drainage,surgical site",
         "HIGH", "Any incision signs", "Surgical site infection"),
        ("nausea,vomiting,not eating,loss of appetite",
         "MODERATE", "Persistent nausea", "GI complications post-anesthesia"),
        ("dizziness,lightheaded,nearly fainted,syncope",
         "HIGH", "Any syncopal episodes", "Orthostatic hypotension or cardiac"),
        ("respiratory rate increase,breathing fast,tachypnea",
         "HIGH", "RR > 22", "Early sign of respiratory or cardiac decompensation"),
        ("confusion,disoriented,not thinking clearly,cognitive change",
         "HIGH", "Any acute confusion", "Delirium or low perfusion"),
        ("palpitations,heart racing,irregular heartbeat",
         "HIGH", "Any arrhythmia symptoms", "Post-cardiac arrhythmia"),
        ("weakness,fatigue severe,exhausted,can't get up",
         "MODERATE", "Severe fatigue beyond expected", "May indicate anemia or infection"),
        ("blood pressure high,hypertension,BP elevated",
         "MODERATE", "BP > 160/100", "Uncontrolled HTN post-surgery"),
        ("blood pressure low,hypotension,BP low,feeling faint",
         "HIGH", "BP < 90/60", "Hypotension post-cardiac is critical"),
        ("pain uncontrolled,pain worse,pain not managed",
         "MODERATE", "Escalating pain", "Pain management failure"),
        ("medication missed,not taking pills,forgot medication",
         "MODERATE", "Medication non-adherence", "High readmission risk without meds"),
        ("depression,feeling hopeless,not coping,mental health",
         "MODERATE", "Psychosocial decline", "Depression correlates with poor outcomes"),
    ]
    c.executemany(
        "INSERT INTO deterioration_patterns (keywords,risk_hint,red_flags,notes) VALUES (?,?,?,?)",
        patterns)

    # ── facilities ────────────────────────────────────────────────────────────
    facilities = [
        ("St. Mary's Emergency Department", "ER", "100 Main St, Boston MA", "617-555-0101", 45, 1),
        ("Boston General ER", "ER", "200 Oak Ave, Boston MA", "617-555-0102", 90, 1),
        ("Tufts Medical Center ER", "ER", "800 Washington St, Boston MA", "617-555-0103", 60, 1),
        ("CareNow Urgent Care — Downtown", "URGENT_CARE", "50 Tremont St, Boston MA", "617-555-0201", 20, 1),
        ("CVS MinuteClinic", "URGENT_CARE", "310 Boylston St, Boston MA", "617-555-0202", 15, 1),
        ("FastMed Urgent Care", "URGENT_CARE", "75 Newbury St, Boston MA", "617-555-0203", 25, 1),
        ("Teladoc Health", "TELEHEALTH", "Online", "1-800-835-2362", 5, 1),
        ("MDLive Telehealth", "TELEHEALTH", "Online", "1-888-635-4836", 10, 1),
        ("Amazon Clinic", "TELEHEALTH", "Online", "1-800-AMAZON-C", 3, 1),
        ("Boston Cardiology Associates", "PRIMARY_CARE", "300 Longwood Ave, Boston MA", "617-555-0301", 0, 0),
        ("Mass General Cardiology", "PRIMARY_CARE", "55 Fruit St, Boston MA", "617-555-0302", 0, 0),
        ("Beth Israel Primary Care", "PRIMARY_CARE", "330 Brookline Ave, Boston MA", "617-555-0303", 0, 0),
        ("Brigham and Women's Cardiac Rehab", "REHAB", "75 Francis St, Boston MA", "617-555-0401", 0, 0),
    ]
    c.executemany(
        "INSERT INTO facilities (name,type,address,phone,wait_minutes,accepts_walkins) "
        "VALUES (?,?,?,?,?,?)", facilities)

    # ── available appointments ────────────────────────────────────────────────
    tomorrow = (now + timedelta(days=1)).date()
    day_after = (now + timedelta(days=2)).date()
    appts = [
        (None, 7, "Dr. Sarah Chen", "Cardiology", tomorrow.isoformat(), "10:00", 0, "follow_up", None),
        (None, 7, "Dr. Michael Ross", "Cardiology", tomorrow.isoformat(), "14:00", 0, "follow_up", None),
        (None, 8, "Dr. Janet Wong", "Internal Medicine", tomorrow.isoformat(), "09:00", 0, "telehealth", None),
        (None, 8, "Dr. Kevin Park", "Cardiology", day_after.isoformat(), "11:00", 0, "telehealth", None),
        (None, 10, "Dr. Amanda Phillips", "Cardiology", day_after.isoformat(), "15:00", 0, "follow_up", None),
        (None, 11, "Dr. James Liu", "Cardiology", (now + timedelta(days=3)).date().isoformat(), "10:00", 0, "follow_up", None),
    ]
    c.executemany(
        "INSERT INTO appointments (patient_id,facility_id,provider_name,specialty,"
        "scheduled_date,scheduled_time,booked,appointment_type,confirmation_number) "
        "VALUES (?,?,?,?,?,?,?,?,?)", appts)

    # ── initial risk assessments ──────────────────────────────────────────────
    risk_seeds = [
        ("pt_001", (now - timedelta(days=1)).isoformat(), "HIGH", 0.80,
         "Wearable trend shows progressive HR elevation and SpO2 decline over 7 days post CABG.",
         "HR trend, SpO2 trend, activity decline", "Scheduled check-in"),
        ("pt_002", (now - timedelta(days=2)).isoformat(), "LOW", 0.90,
         "Stable vitals 6 days post TKR. Walking improving.", "HR stable, SpO2 normal", "None"),
        ("pt_003", (now - timedelta(days=1)).isoformat(), "MODERATE", 0.75,
         "Baseline COPD with SpO2 running 94%. Within expected range but monitoring closely.",
         "SpO2 borderline, RR mildly elevated", "Daily check-in"),
        ("pt_004", (now - timedelta(days=3)).isoformat(), "LOW", 0.92,
         "Uncomplicated appendectomy recovery. No concerning signs.",
         "All vitals normal", "None"),
        ("pt_005", (now - timedelta(days=1)).isoformat(), "MODERATE", 0.70,
         "2 days post ablation. Mild HR elevation expected. Monitoring for recurrence.",
         "HR mildly elevated", "Daily check-in"),
        ("pt_006", (now - timedelta(days=4)).isoformat(), "LOW", 0.95,
         "Young healthy patient 10 days post ACL surgery. Excellent recovery.",
         "All vitals normal, high activity", "None"),
    ]
    c.executemany(
        "INSERT INTO risk_assessments (patient_id,assessed_at,risk_level,confidence,reasoning,"
        "signals_used,agent_action_taken) VALUES (?,?,?,?,?,?,?)",
        risk_seeds)

    # ── seed agent actions ────────────────────────────────────────────────────
    agent_action_seeds = [
        ("pt_001", (now - timedelta(days=6)).isoformat(), "monitor_run", "MonitorAgent completed: status=normal", 1, None, None),
        ("pt_001", (now - timedelta(days=5)).isoformat(), "risk_node_run", "RiskAgent scored: MODERATE (confidence=0.72)", 1, None, None),
        ("pt_001", (now - timedelta(days=4)).isoformat(), "monitor_run", "MonitorAgent completed: status=normal", 1, None, None),
        ("pt_001", (now - timedelta(days=3)).isoformat(), "risk_node_run", "RiskAgent scored: HIGH (confidence=0.75)", 1, "HIGH", None),
        ("pt_001", (now - timedelta(days=2)).isoformat(), "monitor_run", "MonitorAgent completed: status=anomaly_detected", 1, None, None),
        ("pt_001", (now - timedelta(days=2, hours=-1)).isoformat(), "risk_node_run", "RiskAgent scored: HIGH (confidence=0.80)", 1, "HIGH", None),
        ("pt_001", (now - timedelta(days=1)).isoformat(), "sms_sent", "NegotiationAgent sent SMS: Hi James, your wearable is showing some changes.", 2, None, None),
        ("pt_002", (now - timedelta(days=3)).isoformat(), "monitor_run", "MonitorAgent completed: status=normal", 1, None, None),
        ("pt_002", (now - timedelta(days=3)).isoformat(), "risk_node_run", "RiskAgent scored: LOW (confidence=0.90)", 1, "LOW", None),
        ("pt_003", (now - timedelta(days=2)).isoformat(), "monitor_run", "MonitorAgent completed: status=anomaly_detected", 1, None, None),
        ("pt_003", (now - timedelta(days=2)).isoformat(), "risk_node_run", "RiskAgent scored: MODERATE (confidence=0.75)", 1, "MODERATE", None),
    ]
    c.executemany(
        "INSERT INTO agent_actions (patient_id,taken_at,action_type,description,zone,outcome,approved_by) "
        "VALUES (?,?,?,?,?,?,?)",
        agent_action_seeds)

    # ── patient memory ────────────────────────────────────────────────────────
    memories = [
        ("pt_001", "preferred_name", "James", now.isoformat()),
        ("pt_001", "family_contact", "Susan Whitfield (wife) +15550009001", now.isoformat()),
        ("pt_001", "medication_list", "metoprolol 50mg, lisinopril 10mg, aspirin 81mg, atorvastatin 40mg", now.isoformat()),
        ("pt_001", "last_concern", "Ankle swelling mentioned day 2 post discharge", now.isoformat()),
        ("pt_002", "preferred_name", "Margaret", now.isoformat()),
        ("pt_003", "preferred_name", "Robert", now.isoformat()),
        ("pt_004", "preferred_name", "Sandra", now.isoformat()),
        ("pt_005", "preferred_name", "David", now.isoformat()),
        ("pt_006", "preferred_name", "Priya", now.isoformat()),
    ]
    c.executemany(
        "INSERT OR IGNORE INTO patient_memory (patient_id,key,value,updated_at) VALUES (?,?,?,?)",
        memories)
