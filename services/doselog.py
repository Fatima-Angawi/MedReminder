"""Step 2c: dose logging and adherence.

'now' is always passed in (no system clock), so results are reproducible.
A dose is 'missed' if it is not confirmed within GRACE_MINUTES of its scheduled time.
"""
from datetime import datetime, timedelta

import db
from services.schedule import GRACE_MINUTES, dose_times, format_ts, parse_ts


class DoseError(ValueError):
    pass


def log_taken(conn, plan_id, scheduled_time, taken_at):
    """Record a dose as taken. scheduled_time must be a real calculated dose time."""
    plan = db.get_plan(conn, plan_id)
    if not plan:
        raise DoseError(f"Unknown plan {plan_id}")
    st = parse_ts(scheduled_time)
    if st not in dose_times(plan, st, st + timedelta(seconds=1)):
        raise DoseError("scheduled_time is not a scheduled dose of this plan")
    if db.dose_log_exists(conn, plan_id, scheduled_time):
        raise DoseError("This dose is already logged")
    # store the canonical 'YYYY-MM-DD HH:MM:SS' so it always matches calculated dose times
    scheduled_time = format_ts(st)
    taken_at = format_ts(parse_ts(taken_at))
    if db.dose_log_exists(conn, plan_id, scheduled_time):
        raise DoseError("This dose is already logged")
    return db.insert_dose_log(conn, plan_id, scheduled_time, "taken", taken_at)


def mark_missed(conn, patient_id, now, lookback_hours=24):
    """Insert 'missed' for doses older than GRACE_MINUTES with no log. Returns count."""
    now_dt = parse_ts(now)
    cutoff = now_dt - timedelta(minutes=GRACE_MINUTES)
    count = 0
    for plan in db.get_plans_overlapping(
            conn, patient_id, format_ts(now_dt - timedelta(hours=lookback_hours)), format_ts(now_dt)):
        for t in dose_times(plan, now_dt - timedelta(hours=lookback_hours), cutoff + timedelta(seconds=1)):
            ts = format_ts(t)
            if t <= cutoff and not db.dose_log_exists(conn, plan["plan_id"], ts):
                db.insert_dose_log(conn, plan["plan_id"], ts, "missed")
                count += 1
    return count


def adherence(conn, patient_id, start, end, now):
    """Adherence % = taken / due, over doses scheduled in [start, end) whose grace period
    has passed by `now`. Unlogged overdue doses count as missed. None if nothing was due."""
    start_dt, end_dt, now_dt = parse_ts(start), parse_ts(end), parse_ts(now)
    due_before = now_dt - timedelta(minutes=GRACE_MINUTES)
    logs = {(l["plan_id"], l["scheduled_time"]): l["status"]
            for l in db.get_dose_logs(conn, patient_id=patient_id, start=start, end=end)}
    due = taken = 0
    for plan in db.get_plans_overlapping(conn, patient_id, start, end):
        for t in dose_times(plan, start_dt, end_dt):
            if t > due_before and logs.get((plan["plan_id"], format_ts(t))) != "taken":
                continue  # still within grace period, not yet counted
            due += 1
            taken += logs.get((plan["plan_id"], format_ts(t))) == "taken"
    return {"due": due, "taken": taken, "missed": due - taken,
            "adherence_percent": round(100 * taken / due, 1) if due else None}
