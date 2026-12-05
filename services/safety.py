"""Step 2d: safety checks (clinical decision support).

Allergy: a plan whose drug matches a recorded allergen is BLOCKED (no reminder is
created, an alert is raised). Matching is whole-word, case-insensitive, plus a small
alias table for brand names / drug classes. This is a teaching-scale matcher, not a
full drug database (RxNorm/ATC would be future work); it can miss unlisted aliases.

Labs: creatinine and INR produce WARNINGS only (they never block a reminder), because
the right action depends on the drug and the doctor. Thresholds are simple adult
reference limits and are constants below so they are easy to review.
"""
import re

import db

CREATININE_HIGH = 1.5   # mg/dL
INR_HIGH = 3.0
INR_LOW_ON_WARFARIN = 2.0

# allergen word -> drug words it also covers
ALIASES = {
    "pcn": ["penicillin", "amoxicillin", "ampicillin", "piperacillin", "nafcillin"],
    "penicillins": ["penicillin", "amoxicillin", "ampicillin", "piperacillin", "nafcillin"],
    "penicillin": ["amoxicillin", "ampicillin", "piperacillin", "nafcillin"],
    "bactrim": ["sulfamethoxazole", "trimethoprim"],
    "sulfa": ["sulfamethoxazole"],
    "levaquin": ["levofloxacin"],
    "asa": ["aspirin"],
    "codeine phosphate": ["codeine"],
}


def _words(allergen):
    a = allergen.strip().lower()
    return [a] + ALIASES.get(a, [])


def allergy_conflict(medication_name, allergies):
    """Return the matching allergy dict, or None."""
    med = (medication_name or "").lower()
    for al in allergies:
        for w in _words(al["allergen"]):
            if w and re.search(rf"\b{re.escape(w)}\b", med):
                return al
    return None


def check_allergies(conn, patient_id):
    """One alert per (drug, allergen), with the number of orders (plans) it covers.
    Every plan id is kept in plan_ids so all of them are still blocked."""
    allergies = db.get_allergies(conn, patient_id)
    groups = {}
    for plan in db.get_patient_plans(conn, patient_id):
        al = allergy_conflict(plan["medication_name"], allergies)
        if al:
            key = ((plan["medication_name"] or "").strip().lower(), al["allergen"].strip().lower())
            g = groups.setdefault(key, {"plan": plan, "al": al, "plan_ids": []})
            g["plan_ids"].append(plan["plan_id"])
    alerts = []
    for g in groups.values():
        n = len(g["plan_ids"])
        msg = f"Patient is allergic to {g['al']['allergen']}; {g['plan']['medication_name']} is prescribed"
        alerts.append({
            "type": "allergy", "severity": "high", "blocks_reminder": True,
            "plan_ids": g["plan_ids"], "count": n, "medication": g["plan"]["medication_name"],
            "message": msg + (f" ({n} orders)." if n > 1 else "."),
        })
    return alerts


def check_labs(conn, patient_id, at):
    """Warnings from the latest creatinine and INR on or before `at`."""
    alerts = []
    cr = db.get_latest_lab(conn, patient_id, "creatinine", at)
    if cr and cr["result"] is not None and cr["result"] > CREATININE_HIGH:
        alerts.append({
            "type": "lab", "severity": "medium", "blocks_reminder": False, "lab": "creatinine",
            "value": cr["result"], "result_at": cr["result_at"],
            "message": f"Creatinine {cr['result']} {cr['unit']} is high (> {CREATININE_HIGH}): "
                       "review dosing of kidney-cleared drugs.",
        })
    inr = db.get_latest_lab(conn, patient_id, "PT - INR", at)
    if inr and inr["result"] is not None:
        on_warfarin = any("warfarin" in (p["medication_name"] or "").lower()
                          for p in db.get_patient_plans(conn, patient_id))
        if inr["result"] > INR_HIGH:
            alerts.append({
                "type": "lab", "severity": "high", "blocks_reminder": False, "lab": "INR",
                "value": inr["result"], "result_at": inr["result_at"],
                "message": f"INR {inr['result']} is above {INR_HIGH}: bleeding risk.",
            })
        elif on_warfarin and inr["result"] < INR_LOW_ON_WARFARIN:
            alerts.append({
                "type": "lab", "severity": "medium", "blocks_reminder": False, "lab": "INR",
                "value": inr["result"], "result_at": inr["result_at"],
                "message": f"INR {inr['result']} is below {INR_LOW_ON_WARFARIN} on warfarin: under-anticoagulated.",
            })
    return alerts


def get_alerts(conn, patient_id, at):
    return check_allergies(conn, patient_id) + check_labs(conn, patient_id, at)


def blocked_plan_ids(conn, patient_id):
    return {pid for a in check_allergies(conn, patient_id) for pid in a["plan_ids"]}


def blocked_report(conn, now, horizon_hours=24):
    """Clinician review list: every allergy conflict among plans active in [now, now+horizon).
    These plans get NO reminders until a clinician reviews them (design decision: block + alert)."""
    from datetime import timedelta
    from services.schedule import format_ts, has_schedule, parse_ts
    start = parse_ts(now)
    plans = db.get_plans_overlapping_all(conn, format_ts(start), format_ts(start + timedelta(hours=horizon_hours)))
    cache, rows = {}, []
    for p in plans:
        pid = p["patient_id"]
        if pid not in cache:
            cache[pid] = db.get_allergies(conn, pid)
        al = allergy_conflict(p["medication_name"], cache[pid])
        if al:
            rows.append({"patient_id": pid, "plan_id": p["plan_id"], "medication": p["medication_name"],
                         "allergen": al["allergen"], "allergy_type": al["allergy_type"],
                         "has_schedule": has_schedule(p), "reminders_blocked": has_schedule(p),
                         "start_date": p["start_date"]})
    return rows
