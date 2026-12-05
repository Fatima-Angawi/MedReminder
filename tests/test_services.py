import pytest

import db
import scheduler
from services import appointments, doselog, reminders, safety


# ---- 2d safety
def test_allergy_alias_blocks_amoxicillin_but_not_magnesium_sulfate(conn):
    blocked = safety.blocked_plan_ids(conn, 1)
    assert blocked == {11, 15}          # PCN covers amoxicillin; 'sulfa' must NOT match 'sulfate'


def test_lab_alerts(conn):
    labs = safety.check_labs(conn, 1, "2026-12-06 00:00:00")
    assert [a["lab"] for a in labs] == ["creatinine", "INR"]   # INR 1.4 < 2.0 while on warfarin
    assert safety.check_labs(conn, 2, "2026-12-06 00:00:00")[0]["lab"] == "INR"


def test_lab_not_visible_before_it_exists(conn):
    assert safety.check_labs(conn, 1, "2026-12-05 00:00:00") == []


# ---- 2b reminders
def test_reminders_only_next_24h_skip_blocked_and_unscheduled(conn):
    r = reminders.create_dose_reminders(conn, "2026-12-05 08:00:00")
    assert r["blocked_plans"] == [11]
    plans = {x["plan_id"] for x in db.get_reminders(conn, 1)} | {x["plan_id"] for x in db.get_reminders(conn, 2)}
    assert plans == {10, 13}                      # 11 blocked (allergy), 12 has no interval
    assert len(db.get_reminders(conn, 1)) == 2    # Q12H from 08:00 -> 08:00, 20:00
    assert {x["channel"] for x in db.get_reminders(conn, 2)} == {"push"}   # no phone


def test_reminders_idempotent(conn):
    reminders.create_dose_reminders(conn, "2026-12-05 08:00:00")
    assert reminders.create_dose_reminders(conn, "2026-12-05 08:00:00")["created"] == 0


# ---- 2c dose log & adherence
def test_log_taken_validates(conn):
    assert doselog.log_taken(conn, 10, "2026-12-05 08:00:00", "2026-12-05 08:05:00")
    with pytest.raises(doselog.DoseError):
        doselog.log_taken(conn, 10, "2026-12-05 08:00:00", "2026-12-05 08:06:00")   # duplicate
    with pytest.raises(doselog.DoseError):
        doselog.log_taken(conn, 10, "2026-12-05 09:00:00", "2026-12-05 09:00:00")   # not a dose time
    with pytest.raises(doselog.DoseError):
        doselog.log_taken(conn, 12, "2026-12-05 08:00:00", "2026-12-05 08:00:00")   # no schedule


def test_missed_after_60_min(conn):
    assert doselog.mark_missed(conn, 2, "2026-12-05 08:59:00") == 0     # inside grace
    assert doselog.mark_missed(conn, 2, "2026-12-05 09:00:00") == 1     # 08:00 dose now missed
    assert doselog.mark_missed(conn, 2, "2026-12-05 09:00:00") == 0     # not duplicated


def test_adherence(conn):
    doselog.log_taken(conn, 13, "2026-12-05 08:00:00", "2026-12-05 08:10:00")
    a = doselog.adherence(conn, 2, "2026-12-05 00:00:00", "2026-12-06 00:00:00", "2026-12-05 21:00:00")
    # doses 08,14,20 (20:00 grace ends 21:00 -> counted); 1 taken of 3
    assert (a["due"], a["taken"], a["adherence_percent"]) == (3, 1, 33.3)
    early = doselog.adherence(conn, 1, "2026-12-05 00:00:00", "2026-12-06 00:00:00", "2026-12-05 07:00:00")
    assert early["adherence_percent"] is None


# ---- 2e appointments
def test_appointment_creates_reminder_24h_before(conn):
    aid = appointments.book(conn, 1, "2026-12-20", "09:30")
    rem = db.get_reminders(conn, 1)[0]
    assert rem["appointment_id"] == aid and rem["scheduled_at"] == "2026-12-19 09:30:00"


def test_followup_is_14_days_after_discharge_for_home_patients(conn):
    appointments.book_followup(conn, 1)
    a = db.get_appointments(conn, 1)[0]
    assert (a["date"], a["time"]) == ("2026-12-24", "09:00")
    assert db.get_reminders(conn, 1)[0]["scheduled_at"] == "2026-12-23 09:00:00"


@pytest.mark.parametrize("pid", [3, 4, 5])     # deceased, other hospital, unknown discharge
def test_no_followup_unless_discharged_home_alive(conn, pid):
    with pytest.raises(appointments.AppointmentError):
        appointments.book_followup(conn, pid)
    assert db.get_appointments(conn, pid) == [] and db.get_reminders(conn, pid) == []


def test_no_appointment_or_dose_reminder_for_deceased(conn):
    with pytest.raises(appointments.AppointmentError):
        appointments.book(conn, 3, "2026-12-20", "09:30")
    reminders.create_dose_reminders(conn, "2026-12-05 08:00:00")
    assert db.get_reminders(conn, 3) == []          # patient 3 has an active scheduled plan


def test_clinician_sees_blocked_allergy_plans(conn):
    rows = safety.blocked_report(conn, "2026-12-05 08:00:00")
    assert [(r["patient_id"], r["plan_id"], r["reminders_blocked"]) for r in rows] == [(1, 11, True)]   # plan 15 starts after the 24 h window


def test_bad_appointment(conn):
    with pytest.raises(appointments.AppointmentError):
        appointments.book(conn, 99, "2026-12-20", "09:30")


# ---- 3 scheduler
def test_scheduler_sends_due_and_marks_failed(conn):
    out = []
    s = scheduler.run_once(conn, "2026-12-05 08:00:00", sender=lambda r: out.append(r) or True)
    assert s["created"] > 0 and s["sent"] == len(out) and out[0]["scheduled_at"] <= "2026-12-05 08:00:00"
    # remaining reminders are still pending until their time
    assert any(r["status"] == "pending" for r in db.get_reminders(conn, 2))
    s2 = scheduler.run_once(conn, "2026-12-05 14:00:00", sender=lambda r: False)
    assert s2["failed"] > 0


def test_log_matches_even_if_client_sends_unpadded_time(conn):
    doselog.log_taken(conn, 13, "2026-12-5 8:0:0", "2026-12-5 8:5:0")     # strptime accepts this
    assert db.get_dose_logs(conn, plan_id=13)[0]["scheduled_time"] == "2026-12-05 08:00:00"
    from services.schedule import doses_on_day
    assert doses_on_day(conn, 2, "2026-12-05")[0]["status"] == "taken"


def test_same_drug_allergy_is_one_alert_with_count_but_all_plans_blocked(conn):
    alerts = safety.check_allergies(conn, 1)
    assert len(alerts) == 1 and alerts[0]["count"] == 2 and sorted(alerts[0]["plan_ids"]) == [11, 15]
    assert alerts[0]["message"].endswith("(2 orders).")
    assert safety.blocked_plan_ids(conn, 1) == {11, 15}
