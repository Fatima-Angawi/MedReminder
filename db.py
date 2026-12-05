"""Data access layer (repository pattern).

All SQL in the project lives in this file. Services and the API call these
functions and never write SQL themselves. Timestamps are 'YYYY-MM-DD HH:MM:SS'
strings, which sort correctly as text.
"""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).parent / "medreminder.db"


@contextmanager
def connect(db_path=None):
    """Open a connection, commit on success, roll back on error, always close."""
    conn = sqlite3.connect(db_path or DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _all(conn, sql, params=()):
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _one(conn, sql, params=()):
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None


# ---------- Patients ----------
def get_patient(conn, patient_id):
    return _one(conn, "SELECT * FROM Patient WHERE patient_id = ?", (patient_id,))


# ---------- Medication plans ----------
def get_active_plans(conn, patient_id, at):
    """Plans whose [start_date, end_date] window contains `at`."""
    return _all(
        conn,
        """SELECT p.*, m.name AS medication_name, m.dosage_unit
           FROM MedicationPlan p JOIN Medication m USING (medication_id)
           WHERE p.patient_id = ? AND p.start_date <= ?
             AND (p.end_date IS NULL OR p.end_date <= p.start_date OR p.end_date >= ?)
           ORDER BY p.start_date""",
        (patient_id, at, at),
    )


def get_plans_overlapping(conn, patient_id, window_start, window_end):
    """Plans active at any moment in [window_start, window_end). Includes plans
    with no interval_hours (callers decide whether they can be scheduled)."""
    return _all(
        conn,
        """SELECT p.*, m.name AS medication_name, m.dosage_unit
           FROM MedicationPlan p JOIN Medication m USING (medication_id)
           WHERE p.patient_id = ? AND p.start_date < ?
             AND (p.end_date IS NULL OR p.end_date <= p.start_date OR p.end_date >= ?)
           ORDER BY p.start_date""",
        (patient_id, window_end, window_start),
    )


def get_plan(conn, plan_id):
    return _one(
        conn,
        """SELECT p.*, m.name AS medication_name, m.dosage_unit
           FROM MedicationPlan p JOIN Medication m USING (medication_id)
           WHERE p.plan_id = ?""",
        (plan_id,),
    )


# ---------- Allergies ----------
def get_allergies(conn, patient_id):
    return _all(conn, "SELECT * FROM Allergy WHERE patient_id = ?", (patient_id,))


# ---------- Labs ----------
def get_latest_lab(conn, patient_id, lab_name, at=None):
    """Most recent result for one lab, optionally not later than `at`."""
    sql = "SELECT * FROM LabResult WHERE patient_id = ? AND lab_name = ?"
    params = [patient_id, lab_name]
    if at:
        sql += " AND result_at <= ?"
        params.append(at)
    sql += " ORDER BY result_at DESC LIMIT 1"
    return _one(conn, sql, params)


# ---------- Dose log ----------
def insert_dose_log(conn, plan_id, scheduled_time, status, taken_at=None):
    cur = conn.execute(
        "INSERT INTO DoseLog (plan_id, scheduled_time, taken_at, status) VALUES (?, ?, ?, ?)",
        (plan_id, scheduled_time, taken_at, status),
    )
    return cur.lastrowid


def get_dose_logs(conn, plan_id=None, patient_id=None, start=None, end=None):
    """Dose logs filtered by plan or patient and by scheduled_time range."""
    sql = """SELECT d.* FROM DoseLog d JOIN MedicationPlan p USING (plan_id)
             WHERE 1 = 1"""
    params = []
    if plan_id is not None:
        sql += " AND d.plan_id = ?"
        params.append(plan_id)
    if patient_id is not None:
        sql += " AND p.patient_id = ?"
        params.append(patient_id)
    if start:
        sql += " AND d.scheduled_time >= ?"
        params.append(start)
    if end:
        sql += " AND d.scheduled_time < ?"
        params.append(end)
    return _all(conn, sql + " ORDER BY d.scheduled_time", params)


def dose_log_exists(conn, plan_id, scheduled_time):
    return _one(
        conn,
        "SELECT log_id FROM DoseLog WHERE plan_id = ? AND scheduled_time = ?",
        (plan_id, scheduled_time),
    ) is not None


# ---------- Appointments ----------
def insert_appointment(conn, patient_id, date, time):
    cur = conn.execute(
        "INSERT INTO Appointment (patient_id, date, time) VALUES (?, ?, ?)",
        (patient_id, date, time),
    )
    return cur.lastrowid


def get_appointments(conn, patient_id, status="scheduled"):
    return _all(
        conn,
        "SELECT * FROM Appointment WHERE patient_id = ? AND status = ? ORDER BY date, time",
        (patient_id, status),
    )


def get_appointment(conn, appointment_id):
    return _one(conn, "SELECT * FROM Appointment WHERE appointment_id = ?", (appointment_id,))


# ---------- Reminders ----------
def insert_reminder(conn, patient_id, scheduled_at, channel, plan_id=None, appointment_id=None):
    cur = conn.execute(
        """INSERT INTO Reminder (patient_id, appointment_id, plan_id, scheduled_at, channel)
           VALUES (?, ?, ?, ?, ?)""",
        (patient_id, appointment_id, plan_id, scheduled_at, channel),
    )
    return cur.lastrowid


def reminder_exists(conn, scheduled_at, plan_id=None, appointment_id=None):
    """Avoid creating the same reminder twice."""
    return _one(
        conn,
        """SELECT reminder_id FROM Reminder
           WHERE scheduled_at = ? AND plan_id IS ? AND appointment_id IS ?""",
        (scheduled_at, plan_id, appointment_id),
    ) is not None


def get_due_reminders(conn, now):
    """Pending reminders whose time has come."""
    return _all(
        conn,
        "SELECT * FROM Reminder WHERE status = 'pending' AND scheduled_at <= ? ORDER BY scheduled_at",
        (now,),
    )


def update_reminder_status(conn, reminder_id, status):
    conn.execute("UPDATE Reminder SET status = ? WHERE reminder_id = ?", (status, reminder_id))


# ---------- Added for Steps 2b-4 ----------
def get_plans_overlapping_all(conn, window_start, window_end):
    """Every patient's plans active in [window_start, window_end), with phone number."""
    return _all(
        conn,
        """SELECT p.*, m.name AS medication_name, pt.phone, pt.discharge_status, pt.discharge_location
           FROM MedicationPlan p
           JOIN Medication m USING (medication_id)
           JOIN Patient pt USING (patient_id)
           WHERE p.start_date < ? AND (p.end_date IS NULL OR p.end_date <= p.start_date OR p.end_date >= ?)""",
        (window_end, window_start),
    )


def get_patient_plans(conn, patient_id):
    """All of a patient's plans (scheduled or not), e.g. for allergy checks."""
    return _all(
        conn,
        """SELECT p.*, m.name AS medication_name FROM MedicationPlan p
           JOIN Medication m USING (medication_id) WHERE p.patient_id = ?""",
        (patient_id,),
    )


def get_reminders(conn, patient_id):
    return _all(conn, "SELECT * FROM Reminder WHERE patient_id = ? ORDER BY scheduled_at", (patient_id,))


def get_all_active_patient_ids(conn):
    return [r["patient_id"] for r in _all(conn, "SELECT patient_id FROM Patient")]


def list_patients(conn, limit=200, with_schedule=True):
    where = "WHERE EXISTS (SELECT 1 FROM MedicationPlan p WHERE p.patient_id = pt.patient_id AND p.interval_hours > 0)" if with_schedule else ""
    return _all(conn, f"SELECT patient_id, gender, age, discharge_location, discharge_status FROM Patient pt {where} ORDER BY patient_id LIMIT ?", (limit,))
