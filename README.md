# MedReminder 💊

**A medication and appointment reminder system built on real, de-identified EHR data.**

MedReminder calculates every dose from a patient's prescriptions, reminds patients about doses and follow-up appointments, records whether each dose was taken, and warns clinicians when a medication may not be safe for a patient. Instead of invented data, it is built on the [eICU Collaborative Research Database Demo](https://physionet.org/content/eicu-crd-demo/2.0.1/), a public set of real ICU records.

Built as a Health Informatics course project.

![Nurse dashboard](docs/images/dashboard.png)

---

## Features

- **EHR data pipeline**: a config-driven mapping engine that loads ~193,000 eICU records into a clean SQLite database, with a data quality report on every run
- **Dose schedules**: dose times calculated from each prescription's start, end and dosing interval
- **Reminders**: dose reminders for the next 24 hours, and appointment reminders 24 hours before each visit
- **Dose logging and adherence**: doses marked taken, or missed if not confirmed within 60 minutes; adherence per patient
- **Safety checks**: allergy matches block the reminder and are listed for clinicians; abnormal kidney function or INR raises a warning
- **Follow-up appointments**: booked 14 days after discharge, only for patients discharged home and alive
- **REST API** (FastAPI) and a **nurse dashboard** (Streamlit)

## Architecture

```
eICU files ──► Mapping engine (ETL) ──► SQLite ◄── Data access (db.py) ◄── Services ◄── API (FastAPI) ◄── Dashboard (Streamlit)
                                                                              ▲
                                                                          Scheduler
```

Each layer only talks to the next one. The dashboard never accesses the database directly, so another frontend (for example a patient app) can reuse the same API.

![Entity relationship diagram](docs/images/erd.png)

*Blue tables are loaded from the EHR; green tables are created by the system at run time.*

## Getting started

### 1. Install

Requires Python 3.10+.

```bash
git clone https://github.com/Fatima-Angawi/MedReminder.git
cd MedReminder
pip install -r requirements.txt
```

### 2. Get the data

The data is **not included** in this repository. Download it from PhysioNet (open access, no registration needed):

1. Go to the [eICU-CRD Demo v2.0.1](https://physionet.org/content/eicu-crd-demo/2.0.1/) page
2. Download these files into `data/raw/`:
   `patient.csv.gz`, `medication.csv.gz`, `allergy.csv.gz`, `lab.csv.gz`, `diagnosis.csv.gz`

### 3. Build the database

```bash
python run_engine.py
```

This validates the mapping configuration, maps and checks the data, writes a quality report to `data/mapped/`, and creates `medreminder.db`.

### 4. Run the application

```bash
uvicorn api:app              # terminal 1: the API (docs at http://127.0.0.1:8000/docs)
streamlit run dashboard.py   # terminal 2: the nurse dashboard
```

### 5. Run the tests

```bash
pytest
```

## The mapping engine

The mapping from eICU to the internal database is defined in **`mapping_config.json`**, not in code. For every field, the config gives its source column, data type, whether it is required, and the transform to apply. One generic engine applies it in seven stages:

| Stage | Step | Purpose |
|---|---|---|
| 1 | Validate config | Stop if a transform, file or column in the config doesn't exist |
| 2 | Read and rename | Apply row filters and rename source columns |
| 3 | Transform | Value mapping, offsets to datetimes, frequency parsing, lookups |
| 4 | Handle missing values | Turn empty markers into nulls, replace unknown values |
| 5 | Validate data | Types, required fields, primary and foreign keys |
| 6 | Report | Save every issue and the rejected rows |
| 7 | Load | Create the tables and insert the data in one transaction |

**Config errors stop the run** before any data is touched. **Data errors only affect the row**: it is rejected and reported, and the rest of the data still loads.

Results on the eICU Demo: 6 tables, 192,823 rows loaded, 3 rows rejected, 0 foreign key violations.

## Key design decisions

| Decision | Reason |
|---|---|
| Reminders are calculated from prescriptions, not stored in the data | A changed prescription is reflected automatically |
| No schedule is invented for orders without a dosing interval | Guessing how often to take a drug would be unsafe |
| A missing end date, or one before the start, ends the plan after 7 days | Reminders shouldn't continue indefinitely |
| An allergy match blocks the reminder **and** lists it for clinicians | The drug may have been prescribed on purpose, so a withheld dose must be visible |
| No reminders or appointments for deceased patients | Hospital discharge status is checked, so deaths after leaving the ICU are included |
| The current time is always passed in, never read from the clock | eICU dates are reference dates, and fixed times keep the logic testable |

## Project structure

```
MedReminder/
├── mapping_config.json        # source-to-target mapping (the engine's instructions)
├── run_engine.py              # runs the full pipeline (stages 1–7)
├── stage1_validate_config.py  # stage 1
├── mapping_engine.py          # stages 2–5
├── stage6_report.py           # stage 6
├── stage7_load.py             # stage 7
├── system_schema.sql          # Appointment, Reminder and DoseLog tables + indexes
├── db.py                      # data access layer (all SQL queries)
├── services/                  # dose schedule, reminders, dose logging, safety checks
├── scheduler.py               # creates and sends due reminders
├── api.py                     # FastAPI application
├── dashboard.py               # Streamlit nurse dashboard
├── tests/                     # pytest test suite
├── docs/                      # report, ERD, mapping table
└── data/
    ├── raw/                   # eICU files (not committed)
    └── mapped/                # pipeline output and quality report (not committed)
```

## Limitations

- **De-identified dates**: eICU replaces real dates with offsets, so the system uses a reference date (2026-12-05) with each patient's real admission time.
- **ICU data**: eICU covers intensive care stays, so it has no outpatient appointments or patient contact details; follow-ups are generated from discharge data.
- **Simulated delivery**: reminders are printed by the scheduler and shown in the dashboard; they are not yet sent to patients.
- **Drug names** are only normalized for case and spacing; a drug terminology such as RxNorm would be needed to match the same drug written differently.

## Roadmap

- [ ] Expose Patient, MedicationRequest, AllergyIntolerance and MedicationAdministration in **HL7 FHIR R4B** format
- [ ] Real reminder delivery (Telegram or email), with minimum-necessary message content
- [ ] A patient-facing view using the same API
- [ ] Pharmacogenomic alerts based on CPIC guidelines (e.g. CYP2C19 and clopidogrel)

## Data and acknowledgments

This project uses the eICU Collaborative Research Database Demo, available on PhysioNet under the [Open Data Commons Open Database License v1.0](https://opendatacommons.org/licenses/odbl/1-0/).

- Johnson, A., Pollard, T., Badawi, O., & Raffa, J. (2021). eICU Collaborative Research Database Demo (version 2.0.1). PhysioNet. https://doi.org/10.13026/4mxk-na84
- Pollard, T. J., Johnson, A. E. W., Raffa, J. D., Celi, L. A., Mark, R. G., & Badawi, O. (2018). The eICU Collaborative Research Database, a freely available multi-center database for critical care research. *Scientific Data*. https://doi.org/10.1038/sdata.2018.178

## Disclaimer

This is an educational project. It is not a medical device and must not be used for real patient care.
