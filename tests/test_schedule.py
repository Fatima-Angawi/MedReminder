from datetime import datetime

from services.schedule import dose_times, doses_on_day, has_schedule

D = datetime


def plan(start, end, interval):
    return {"plan_id": 1, "start_date": start, "end_date": end, "interval_hours": interval}


def test_q6h_gives_four_doses_a_day():
    p = plan("2026-12-05 08:00:00", "2026-12-07 00:00:00", 6)
    got = dose_times(p, D(2026, 12, 5), D(2026, 12, 6))
    assert [t.strftime("%H:%M") for t in got] == ["08:00", "14:00", "20:00"]
    got = dose_times(p, D(2026, 12, 6), D(2026, 12, 7))
    assert [t.strftime("%H:%M") for t in got] == ["02:00", "08:00", "14:00", "20:00"]


def test_end_is_inclusive_and_stops():
    p = plan("2026-12-05 08:00:00", "2026-12-05 20:00:00", 6)
    got = dose_times(p, D(2026, 12, 5), D(2026, 12, 6))
    assert [t.strftime("%H:%M") for t in got] == ["08:00", "14:00", "20:00"]


def test_no_interval_means_no_schedule():
    for iv in (None, 0, -4):
        p = plan("2026-12-05 08:00:00", "2026-12-07 00:00:00", iv)
        assert not has_schedule(p)
        assert dose_times(p, D(2026, 12, 5), D(2026, 12, 8)) == []


def test_window_after_plan_ended_is_empty():
    p = plan("2026-12-05 08:00:00", "2026-12-05 20:00:00", 6)
    assert dose_times(p, D(2026, 12, 9), D(2026, 12, 10)) == []


def test_open_ended_plan_stops_after_7_days():
    p = plan("2026-12-05 08:00:00", None, 12)
    assert dose_times(p, D(2026, 12, 20), D(2026, 12, 21)) == []          # months later: nothing
    got = dose_times(p, D(2026, 12, 5), D(2027, 3, 1))
    assert len(got) == 15 and got[-1] == D(2026, 12, 12, 8)               # 7 days, inclusive


def test_end_before_start_uses_start_plus_7_days():
    # eICU drugstopoffset=0 case: start 09:30, end 09:00 same day, Q12H
    p = plan("2026-12-05 09:30:00", "2026-12-05 09:00:00", 12)
    got = dose_times(p, D(2026, 12, 5), D(2027, 1, 1))
    assert got[0] == D(2026, 12, 5, 9, 30) and got[1] == D(2026, 12, 5, 21, 30)
    assert len(got) == 15 and got[-1] == D(2026, 12, 12, 9, 30)


def test_end_equal_start_also_uses_start_plus_7_days():
    p = plan("2026-12-05 09:30:00", "2026-12-05 09:30:00", 12)
    got = dose_times(p, D(2026, 12, 5), D(2027, 1, 1))
    assert len(got) == 15 and got[-1] == D(2026, 12, 12, 9, 30)


def test_doses_on_day_with_db(tmp_path):
    import db
    path = tmp_path / "t.db"
    with db.connect(path) as c:
        c.executescript("""
            CREATE TABLE Medication (medication_id INTEGER PRIMARY KEY, name TEXT, dosage_unit TEXT);
            CREATE TABLE MedicationPlan (plan_id INTEGER PRIMARY KEY, patient_id INT, medication_id INT,
                daily_dose TEXT, interval_hours REAL, route TEXT, start_date TEXT, end_date TEXT);
            CREATE TABLE DoseLog (log_id INTEGER PRIMARY KEY AUTOINCREMENT, plan_id INT,
                scheduled_time TEXT, taken_at TEXT, status TEXT);
            INSERT INTO Medication VALUES (1,'DrugA','mg'),(2,'DrugB','mg');
            INSERT INTO MedicationPlan VALUES
              (10,7,1,'25 mg',6,'PO','2026-12-05 08:00:00','2026-12-09 00:00:00'),
              (11,7,2,'5 mg',NULL,'PO','2026-12-05 08:00:00','2026-12-09 00:00:00');
            INSERT INTO DoseLog (plan_id,scheduled_time,taken_at,status)
              VALUES (10,'2026-12-05 08:00:00','2026-12-05 08:10:00','taken');
        """)
    with db.connect(path) as c:
        doses = doses_on_day(c, 7, "2026-12-05")
    assert [(d["scheduled_time"][11:16], d["status"]) for d in doses] == [
        ("08:00", "taken"), ("14:00", "pending"), ("20:00", "pending")]
    assert all(d["plan_id"] == 10 for d in doses)  # plan 11 has no interval -> skipped


def test_display_status_missed_after_grace(tmp_path):
    import db
    path = tmp_path / "t.db"
    with db.connect(path) as c:
        c.executescript("""
            CREATE TABLE Medication (medication_id INTEGER PRIMARY KEY, name TEXT, dosage_unit TEXT);
            CREATE TABLE MedicationPlan (plan_id INTEGER PRIMARY KEY, patient_id INT, medication_id INT,
                daily_dose TEXT, interval_hours REAL, route TEXT, start_date TEXT, end_date TEXT);
            CREATE TABLE DoseLog (log_id INTEGER PRIMARY KEY AUTOINCREMENT, plan_id INT,
                scheduled_time TEXT, taken_at TEXT, status TEXT);
            INSERT INTO Medication VALUES (1,'DrugA','mg');
            INSERT INTO MedicationPlan VALUES (10,7,1,'25 mg',6,'PO','2026-12-05 08:00:00','2026-12-09 00:00:00');
        """)
    with db.connect(path) as c:
        st = lambda now: [d["status"] for d in doses_on_day(c, 7, "2026-12-05", now)]
        assert st("2026-12-05 08:59:00") == ["pending"] * 3        # inside the 60 min grace
        assert st("2026-12-05 09:00:00") == ["missed", "pending", "pending"]
        assert st(None) == ["pending"] * 3                          # no clock given -> never guesses
