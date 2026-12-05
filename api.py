"""Step 4: REST API. The single door into the backend; the frontend never touches SQLite.
Run: uvicorn api:app --reload      then open http://127.0.0.1:8000/docs
`now`/`date` are always supplied by the caller (eICU dates are not real calendar dates)."""
from typing import Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

import db
from services import appointments, doselog, safety
from services.schedule import doses_on_day

app = FastAPI(title="MedReminder API")
TS_PATTERN = r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$"


def _patient_or_404(conn, patient_id):
    if not db.get_patient(conn, patient_id):
        raise HTTPException(404, f"Patient {patient_id} not found")


class DoseLogIn(BaseModel):
    scheduled_time: str = Field(pattern=TS_PATTERN)
    taken_at: str = Field(pattern=TS_PATTERN)


class AppointmentIn(BaseModel):
    patient_id: int
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str = Field(pattern=r"^\d{2}:\d{2}$")


@app.get("/patients")
def list_patients(limit: int = 200, with_schedule: bool = True):
    """Patients for the picker. with_schedule=True keeps only those having a scheduled medication."""
    with db.connect() as conn:
        return db.list_patients(conn, limit, with_schedule)


@app.get("/patients/{patient_id}")
def get_patient(patient_id: int):
    with db.connect() as conn:
        _patient_or_404(conn, patient_id)
        return db.get_patient(conn, patient_id)


@app.get("/patients/{patient_id}/doses")
def get_doses(patient_id: int, date: str, now: Optional[str] = None):
    """Day's doses. With `now`, overdue unlogged doses are shown as 'missed'; doses of plans
    withheld for an allergy conflict carry blocked=true."""
    with db.connect() as conn:
        _patient_or_404(conn, patient_id)
        try:
            doses = doses_on_day(conn, patient_id, date, now)
            blocked = safety.blocked_plan_ids(conn, patient_id)
            return [{**d, "blocked": d["plan_id"] in blocked} for d in doses]
        except ValueError:
            raise HTTPException(422, "date must be YYYY-MM-DD")


@app.post("/doses/{plan_id}/log", status_code=201)
def log_dose(plan_id: int, body: DoseLogIn):
    with db.connect() as conn:
        try:
            return {"log_id": doselog.log_taken(conn, plan_id, body.scheduled_time, body.taken_at)}
        except doselog.DoseError as e:
            raise HTTPException(400, str(e))


@app.get("/patients/{patient_id}/alerts")
def get_alerts(patient_id: int, now: str):
    with db.connect() as conn:
        _patient_or_404(conn, patient_id)
        return safety.get_alerts(conn, patient_id, now)


@app.get("/patients/{patient_id}/adherence")
def get_adherence(patient_id: int, start: str, end: str, now: str):
    with db.connect() as conn:
        _patient_or_404(conn, patient_id)
        return doselog.adherence(conn, patient_id, start, end, now)


@app.get("/patients/{patient_id}/medications")
def get_medications(patient_id: int):
    """Full medication list, including plans that have no schedule."""
    with db.connect() as conn:
        _patient_or_404(conn, patient_id)
        return db.get_patient_plans(conn, patient_id)


@app.get("/clinician/blocked-reminders")
def blocked_reminders(now: str, horizon_hours: int = 24):
    """Clinician review list: medications whose reminders are withheld because of a recorded allergy."""
    with db.connect() as conn:
        return safety.blocked_report(conn, now, horizon_hours)


@app.post("/patients/{patient_id}/followup", status_code=201)
def post_followup(patient_id: int):
    """Book the post-discharge follow-up (14 days after discharge; home-discharged, living patients only)."""
    with db.connect() as conn:
        try:
            return {"appointment_id": appointments.book_followup(conn, patient_id)}
        except appointments.AppointmentError as e:
            raise HTTPException(400, str(e))


@app.post("/appointments", status_code=201)
def post_appointment(body: AppointmentIn):
    with db.connect() as conn:
        try:
            return {"appointment_id": appointments.book(conn, body.patient_id, body.date, body.time)}
        except appointments.AppointmentError as e:
            raise HTTPException(400, str(e))
