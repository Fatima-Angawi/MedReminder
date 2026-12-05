-- Tables created and filled by the system at run time (not mapped from the EHR).

CREATE TABLE IF NOT EXISTS Appointment (
    appointment_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id      INTEGER NOT NULL REFERENCES Patient(patient_id),
    date            TEXT    NOT NULL,          -- YYYY-MM-DD
    time            TEXT    NOT NULL,          -- HH:MM
    status          TEXT    NOT NULL DEFAULT 'scheduled'
                    CHECK (status IN ('scheduled', 'completed', 'cancelled'))
);

CREATE TABLE IF NOT EXISTS Reminder (
    reminder_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id      INTEGER NOT NULL REFERENCES Patient(patient_id),
    appointment_id  INTEGER REFERENCES Appointment(appointment_id),
    plan_id         INTEGER REFERENCES MedicationPlan(plan_id),
    scheduled_at    TEXT    NOT NULL,
    status          TEXT    NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'sent', 'failed')),
    channel         TEXT    CHECK (channel IN ('SMS', 'push', 'email')),
    -- a reminder belongs to exactly one appointment OR one medication plan
    CHECK ((appointment_id IS NULL) <> (plan_id IS NULL))
);

CREATE TABLE IF NOT EXISTS DoseLog (
    log_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id         INTEGER NOT NULL REFERENCES MedicationPlan(plan_id),
    scheduled_time  TEXT    NOT NULL,
    taken_at        TEXT,
    status          TEXT    NOT NULL CHECK (status IN ('taken', 'missed'))
);

-- speeds up the duplicate check and the "due reminders" query used every scheduler tick
CREATE INDEX IF NOT EXISTS idx_reminder_plan_time ON Reminder(plan_id, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_reminder_appt_time ON Reminder(appointment_id, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_reminder_status_time ON Reminder(status, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_doselog_plan_time ON DoseLog(plan_id, scheduled_time);

-- lookups on the mapped EHR tables (per-patient access by the services)
CREATE INDEX IF NOT EXISTS idx_plan_patient ON MedicationPlan(patient_id);
CREATE INDEX IF NOT EXISTS idx_plan_start ON MedicationPlan(start_date);
CREATE INDEX IF NOT EXISTS idx_allergy_patient ON Allergy(patient_id);
CREATE INDEX IF NOT EXISTS idx_lab_patient_name_time ON LabResult(patient_id, lab_name, result_at);
