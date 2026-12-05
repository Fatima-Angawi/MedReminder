import shutil
from pathlib import Path

import pytest

import db

SCHEMA = """
CREATE TABLE Patient (patient_id INTEGER PRIMARY KEY, ehr_stay_id INT, gender TEXT, age INT, phone TEXT,
  discharge_location TEXT, discharge_status TEXT, discharge_date TEXT);
CREATE TABLE Medication (medication_id INTEGER PRIMARY KEY, name TEXT, dosage_unit TEXT);
CREATE TABLE MedicationPlan (plan_id INTEGER PRIMARY KEY, patient_id INT, medication_id INT,
  daily_dose TEXT, interval_hours REAL, route TEXT, start_date TEXT, end_date TEXT);
CREATE TABLE Allergy (allergy_id INTEGER PRIMARY KEY, patient_id INT, allergen TEXT, allergy_type TEXT);
CREATE TABLE LabResult (lab_id INTEGER PRIMARY KEY, patient_id INT, lab_name TEXT, result REAL, unit TEXT, result_at TEXT);
""" + Path(__file__).parent.parent.joinpath("system_schema.sql").read_text()

DATA = """
INSERT INTO Patient VALUES
 (1,1,'female',50,'555','Home','Alive','2026-12-10 12:00:00'),
 (2,2,'male',60,NULL,'Home','Alive','2026-12-10 12:00:00'),
 (3,3,'male',70,'777','Death','Expired','2026-12-08 12:00:00'),
 (4,4,'male',70,'888','Other Hospital','Alive','2026-12-08 12:00:00'),
 (5,5,'male',70,'999',NULL,NULL,NULL);
INSERT INTO Medication VALUES (1,'WARFARIN 5 MG',  'mg'),(2,'AMOXICILLIN 500 MG','mg'),(3,'MAGNESIUM SULFATE','mg'),(4,'DRUGX','mg');
INSERT INTO MedicationPlan VALUES
 (10,1,1,'5 mg',12,'PO','2026-12-05 08:00:00','2026-12-10 00:00:00'),
 (11,1,2,'500 mg',8,'PO','2026-12-05 08:00:00','2026-12-10 00:00:00'),
 (12,1,3,'1 g',NULL,'IV','2026-12-05 08:00:00','2026-12-10 00:00:00'),
 (13,2,4,'1 mg',6,'PO','2026-12-05 08:00:00','2026-12-10 00:00:00'),
 (14,3,4,'1 mg',6,'PO','2026-12-05 08:00:00','2026-12-10 00:00:00'),
 (15,1,2,'250 mg',8,'PO','2026-12-06 08:00:00','2026-12-10 00:00:00');
INSERT INTO Allergy VALUES (1,1,'PCN','Non Drug'),(2,1,'sulfa','Drug');
INSERT INTO LabResult VALUES (1,1,'creatinine',2.1,'mg/dL','2026-12-05 06:00:00'),
 (2,1,'PT - INR',1.4,'','2026-12-05 06:00:00'),(3,2,'PT - INR',4.2,'','2026-12-05 06:00:00');
"""


@pytest.fixture
def conn(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    with db.connect(path) as c:
        c.executescript(SCHEMA + DATA)
    with db.connect(path) as c:
        yield c
