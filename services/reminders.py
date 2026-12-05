"""Step 2b: reminders. Only create rows for what is coming up soon (default next 24 h),
not days of rows upfront. Doses for plans that fail the allergy check are skipped."""
from datetime import timedelta

import db
from services import safety
from services.schedule import dose_times, format_ts, parse_ts


def _deceased(plan):
    return plan["discharge_status"] == "Expired" or plan["discharge_location"] == "Death"


def channel_for(phone):
    return "SMS" if phone else "push"


def create_dose_reminders(conn, now, horizon_hours=24):
    """Create pending reminders for doses in [now, now + horizon). Idempotent.
    Returns {'created': n, 'blocked_plans': [...]}."""
    now_dt = parse_ts(now)
    end_dt = now_dt + timedelta(hours=horizon_hours)
    created, blocked = 0, set()
    blocked_cache = {}
    for plan in db.get_plans_overlapping_all(conn, format_ts(now_dt), format_ts(end_dt)):
        if _deceased(plan):
            continue   # never remind a deceased patient
        pid = plan["patient_id"]
        if pid not in blocked_cache:
            blocked_cache[pid] = safety.blocked_plan_ids(conn, pid)
        if plan["plan_id"] in blocked_cache[pid]:
            blocked.add(plan["plan_id"])
            continue
        for t in dose_times(plan, now_dt, end_dt):
            ts = format_ts(t)
            if not db.reminder_exists(conn, ts, plan_id=plan["plan_id"]):
                db.insert_reminder(conn, pid, ts, channel_for(plan["phone"]), plan_id=plan["plan_id"])
                created += 1
    return {"created": created, "blocked_plans": sorted(blocked)}
