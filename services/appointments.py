"""Step 2e: appointments. Business rules (match the mapping table, Appointment.date):
- a follow-up is booked FOLLOWUP_DAYS (14) after hospital discharge, ONLY for patients
  discharged Home and alive (not Expired, not transferred to another facility);
- a reminder is created 24 h before every appointment;
- no appointment or reminder is ever created for an Expired patient.
"""
from datetime import datetime, timedelta

import db
from services.reminders import channel_for
from services.schedule import format_ts, parse_ts

REMINDER_LEAD_HOURS = 24
FOLLOWUP_DAYS = 14
FOLLOWUP_TIME = "09:00"


class AppointmentError(ValueError):
    pass


def is_deceased(patient):
    return patient.get("discharge_status") == "Expired" or patient.get("discharge_location") == "Death"


def followup_eligibility(patient):
    """(eligible, reason). Unknown discharge info is NOT eligible (fail safe)."""
    if is_deceased(patient):
        return False, "patient is deceased"
    if patient.get("discharge_location") != "Home":
        return False, f"discharge location is {patient.get('discharge_location')!r}, not Home"
    if not patient.get("discharge_date"):
        return False, "no discharge date"
    return True, ""


def book(conn, patient_id, date, time):
    patient = db.get_patient(conn, patient_id)
    if not patient:
        raise AppointmentError(f"Unknown patient {patient_id}")
    if is_deceased(patient):
        raise AppointmentError("Patient is deceased; no appointments or reminders")
    try:
        when = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M")
    except ValueError:
        raise AppointmentError("date must be YYYY-MM-DD and time HH:MM")
    date, time = when.strftime("%Y-%m-%d"), when.strftime("%H:%M")   # canonical format
    appt_id = db.insert_appointment(conn, patient_id, date, time)
    db.insert_reminder(conn, patient_id, format_ts(when - timedelta(hours=REMINDER_LEAD_HOURS)),
                       channel_for(patient["phone"]), appointment_id=appt_id)
    return appt_id


def book_followup(conn, patient_id):
    """Book the post-discharge follow-up from the patient's discharge_date, if eligible."""
    patient = db.get_patient(conn, patient_id)
    if not patient:
        raise AppointmentError(f"Unknown patient {patient_id}")
    ok, reason = followup_eligibility(patient)
    if not ok:
        raise AppointmentError(f"No follow-up: {reason}")
    d = parse_ts(patient["discharge_date"]) + timedelta(days=FOLLOWUP_DAYS)
    return book(conn, patient_id, d.strftime("%Y-%m-%d"), FOLLOWUP_TIME)
