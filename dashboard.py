"""Step 5: Streamlit nurse dashboard (Option B). Talks ONLY to the API, never to SQLite.
Run:  uvicorn api:app          (one terminal)
      streamlit run dashboard.py   (another terminal)
There is no real calendar in the data, so the user picks the day and the 'current time'.
Style rules: light theme (.streamlit/config.toml), one blue accent, red only for safety.
Status is always shown as icon + word, never colour alone."""
import os
from datetime import date, datetime, time, timedelta

import httpx
import pandas as pd
import streamlit as st

API = os.environ.get("MEDREMINDER_API", "http://127.0.0.1:8000")
TS = "%Y-%m-%d %H:%M:%S"

st.set_page_config(page_title="MedReminder", page_icon="💊", layout="wide")

STATUS = {   # key -> (label, text colour, background)
    "taken": ("✅ Taken", "#17643B", "#E3F4EA"),
    "pending": ("🕒 Pending", "#8A5A00", "#FFF1D6"),
    "missed": ("❌ Missed", "#A31D1D", "#FBE3E3"),
    "blocked": ("⛔ Blocked: allergy", "#A31D1D", "#FBE3E3"),
}


def call(method, path, **kw):
    try:
        r = httpx.request(method, API + path, timeout=60, **kw)
    except httpx.HTTPError:
        st.error(f"Cannot reach the API at {API}. Start it with: uvicorn api:app")
        st.stop()
    if r.status_code >= 400:
        return None, r.json().get("detail", r.text)
    return r.json(), None


def dose_state(d):
    return "blocked" if d["blocked"] else d["status"]


def paint_status(label):
    for text, fg, bg in STATUS.values():
        if label == text:
            return f"color: {fg}; background-color: {bg}; font-weight: 600"
    return ""


# ---------- sidebar: who and when ----------
st.sidebar.title("💊 MedReminder")
patients, _ = call("GET", "/patients", params={"limit": 5000})
ids = [p["patient_id"] for p in patients]
pid = st.sidebar.selectbox("Patient", ids, format_func=lambda i: next(
    f"{p['patient_id']}  ({p['gender']}, {p['age']})" for p in patients if p["patient_id"] == i))
day = st.sidebar.date_input("Day to view", value=date(2026, 12, 5))
clock = st.sidebar.time_input("Current time (simulated)", value=time(12, 0))
now = datetime.combine(day, clock).strftime(TS)
st.sidebar.caption("Dates in this dataset are shifted (base date 2026-12-05); they are not real calendar dates.")

# ---------- data for the header ----------
patient, _ = call("GET", f"/patients/{pid}")
doses, _ = call("GET", f"/patients/{pid}/doses", params={"date": day.isoformat(), "now": now})
alerts, _ = call("GET", f"/patients/{pid}/alerts", params={"now": now})
week_start = datetime.combine(day, time(0)) - timedelta(days=6)
week_end = datetime.combine(day, time(0)) + timedelta(days=1)
week, _ = call("GET", f"/patients/{pid}/adherence",
               params={"start": week_start.strftime(TS), "end": week_end.strftime(TS), "now": now})
n_taken = sum(d["status"] == "taken" for d in doses)
n_missed = sum(d["status"] == "missed" for d in doses)

# ---------- patient header ----------
with st.container(border=True):
    st.subheader(f"Patient {pid}")
    st.caption(f"{patient['gender']}, age {patient['age']} · discharged to {patient['discharge_location']} "
               f"({patient['discharge_status']}) · discharge date {patient['discharge_date']}")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Doses on this day", len(doses))
    c2.metric("Taken", n_taken, delta=f"{n_missed} missed" if n_missed else None, delta_color="inverse")
    pct = week["adherence_percent"]
    c3.metric("Adherence (7 days)", "–" if pct is None else f"{pct:.0f}%")
    c4.metric("Active alerts", len(alerts))

# ---------- safety information is never hidden behind a tab ----------
for a in alerts:
    if a["severity"] == "high":
        st.error(f"⛔ {a['message']}" if a["type"] == "allergy" else f"🚨 {a['message']}")
    else:
        st.warning(f"⚠️ {a['message']}")
if any(a["type"] == "allergy" for a in alerts):
    st.caption("Reminders for the conflicting medication are withheld until a clinician reviews it.")

tab_doses, tab_adh, tab_meds, tab_appt, tab_clin = st.tabs(
    ["Doses", "Adherence", "Medications", "Appointments", "Clinician: blocked reminders"])

# ---------- doses ----------
with tab_doses:
    if not doses:
        st.info("No scheduled doses on this day.")
    else:
        df = pd.DataFrame([{
            "Time": d["scheduled_time"][11:16],
            "Medication": d["medication_name"],
            "Dose": d["daily_dose"],
            "Route": d["route"],
            "Status": STATUS[dose_state(d)][0],
            "Taken at": (d["taken_at"] or "")[11:16],
        } for d in doses])
        st.dataframe(df.style.map(paint_status, subset=["Status"]), hide_index=True, width="stretch")
        open_doses = [d for d in doses if d["status"] in ("pending", "missed") and not d["blocked"]]
        if open_doses:
            with st.container(border=True):
                pick = st.selectbox("Mark a dose as taken", open_doses,
                                    format_func=lambda d: f"{d['scheduled_time'][11:16]}  {d['medication_name'][:60]}")
                taken_at = st.text_input("Taken at", value=now)
                if st.button("Confirm taken", type="primary"):
                    _, err = call("POST", f"/doses/{pick['plan_id']}/log",
                                  json={"scheduled_time": pick["scheduled_time"], "taken_at": taken_at})
                    if err:
                        st.error(err)
                    else:
                        st.rerun()

# ---------- adherence ----------
with tab_adh:
    days_back = int(st.slider("Days shown", 2, 14, 7))
    rows = []
    for i in range(days_back - 1, -1, -1):
        d0 = datetime.combine(day, time(0)) - timedelta(days=i)
        a, _ = call("GET", f"/patients/{pid}/adherence", params={
            "start": d0.strftime(TS), "end": (d0 + timedelta(days=1)).strftime(TS), "now": now})
        rows.append({"Day": d0.strftime("%m-%d"), "Taken": a["taken"], "Missed": a["missed"]})
    chart = pd.DataFrame(rows).set_index("Day")
    if chart.sum().sum() == 0:
        st.info("No doses were due in this period yet.")
    else:
        st.bar_chart(chart, color=["#2E9E5B", "#D64545"])
        total = chart.sum()
        st.caption(f"{int(total['Taken'])} taken, {int(total['Missed'])} missed or overdue "
                   f"over {days_back} days ({100 * total['Taken'] / total.sum():.0f}% adherence).")

# ---------- medication list ----------
with tab_meds:
    meds, _ = call("GET", f"/patients/{pid}/medications")
    df = pd.DataFrame(meds)
    df["Schedule"] = df["interval_hours"].apply(
        lambda h: f"every {h:g} h" if pd.notna(h) else "none recorded (no reminders)")
    st.dataframe(df.rename(columns={"medication_name": "Medication", "daily_dose": "Dose", "route": "Route",
                                    "start_date": "Start", "end_date": "End"})
                 [["Medication", "Dose", "Route", "Schedule", "Start", "End"]],
                 hide_index=True, width="stretch")

# ---------- appointments ----------
with tab_appt:
    st.write("Follow-up: 14 days after discharge, for patients discharged home and alive.")
    if st.button("Book follow-up"):
        r, err = call("POST", f"/patients/{pid}/followup")
        if err:
            st.error(err)
        else:
            st.success(f"Booked appointment {r['appointment_id']}")
    st.divider()
    d = st.date_input("Appointment date", value=day + timedelta(days=7), key="ad")
    t = st.time_input("Appointment time", value=time(9, 0), key="at")
    if st.button("Book appointment", type="primary"):
        r, err = call("POST", "/appointments", json={"patient_id": pid, "date": d.isoformat(), "time": t.strftime("%H:%M")})
        if err:
            st.error(err)
        else:
            st.success(f"Booked appointment {r['appointment_id']} (reminder 24 h before)")

# ---------- clinician view ----------
with tab_clin:
    st.write("Medications whose reminders are **withheld** because the patient has a recorded matching allergy. "
             "A clinician should review each one.")
    rows, _ = call("GET", "/clinician/blocked-reminders", params={"now": now})
    if not rows:
        st.success("Nothing blocked in the next 24 hours.")
    else:
        st.error(f"⛔ {len(rows)} medication plans need review")
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
