from fastapi.testclient import TestClient

import api

client = TestClient(api.app)


def test_doses_and_log_flow(conn):
    r = client.get("/patients/2/doses", params={"date": "2026-12-05"})
    assert r.status_code == 200 and [d["status"] for d in r.json()] == ["pending"] * 3
    ok = client.post("/doses/13/log", json={"scheduled_time": "2026-12-05 08:00:00", "taken_at": "2026-12-05 08:02:00"})
    assert ok.status_code == 201
    dup = client.post("/doses/13/log", json={"scheduled_time": "2026-12-05 08:00:00", "taken_at": "2026-12-05 08:03:00"})
    assert dup.status_code == 400
    assert client.get("/patients/2/doses", params={"date": "2026-12-05"}).json()[0]["status"] == "taken"


def test_alerts_adherence_meds_appointment(conn):
    assert client.get("/patients/1/alerts", params={"now": "2026-12-06 00:00:00"}).json()[0]["type"] == "allergy"
    assert len(client.get("/patients/1/medications").json()) == 4      # includes unscheduled plan 12
    a = client.get("/patients/2/adherence", params={"start": "2026-12-05 00:00:00",
                   "end": "2026-12-06 00:00:00", "now": "2026-12-05 07:00:00"})
    assert a.json()["adherence_percent"] is None
    assert client.post("/appointments", json={"patient_id": 1, "date": "2026-12-20", "time": "09:30"}).status_code == 201
    assert client.post("/appointments", json={"patient_id": 99, "date": "2026-12-20", "time": "09:30"}).status_code == 400
    assert client.post("/patients/1/followup").status_code == 201
    assert client.post("/patients/3/followup").status_code == 400          # deceased
    assert client.get("/clinician/blocked-reminders", params={"now": "2026-12-05 08:00:00"}).json()[0]["plan_id"] == 11
    assert client.get("/patients/99/doses", params={"date": "2026-12-05"}).status_code == 404
    assert client.get("/patients/1/doses", params={"date": "bad"}).status_code in (404, 422)
