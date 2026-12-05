"""Step 2a: dose schedule.

The schedule is CALCULATED from a MedicationPlan, never stored:
    dose times = start + n * interval_hours, for n = 0, 1, 2, ... up to end (inclusive).

Rules:
- A plan with no interval_hours has no schedule. It is skipped here (no doses,
  no reminders) but stays in the database for allergy checks and medication lists.
  We never guess a frequency from daily_dose: that field says HOW MUCH, not how often.
- End date rule (matches mapping_config.json, MedicationPlan.end_date note): if end_date is
  missing, or is AT OR BEFORE start_date (eICU drugstopoffset=0 is common and means "no stop
  time recorded"), the plan runs for DEFAULT_DURATION_DAYS (7) from start_date. Open-ended
  plans never run forever. Genuine one-time orders ("Once") have no interval and are excluded.
- Nothing here reads the system clock. The day is always passed in, because
  eICU dates are shifted and are not real calendar dates.
"""
from datetime import datetime, timedelta

import db

TS_FORMAT = "%Y-%m-%d %H:%M:%S"
DAY_FORMAT = "%Y-%m-%d"
GRACE_MINUTES = 60   # a dose not confirmed within this many minutes is missed


def parse_ts(value):
    return datetime.strptime(value, TS_FORMAT)


def format_ts(dt):
    return dt.strftime(TS_FORMAT)


DEFAULT_DURATION_DAYS = 7


def effective_end(plan):
    """Last moment doses may be scheduled (inclusive)."""
    start = parse_ts(plan["start_date"])
    end = parse_ts(plan["end_date"]) if plan.get("end_date") else None
    if end is None or end <= start:
        return start + timedelta(days=DEFAULT_DURATION_DAYS)
    return end


def has_schedule(plan):
    interval = plan.get("interval_hours")
    return interval is not None and interval > 0


def dose_times(plan, window_start, window_end):
    """Dose datetimes of one plan inside [window_start, window_end).

    Returns [] if the plan has no usable interval. See effective_end for missing/invalid end dates.
    """
    if not has_schedule(plan):
        return []
    start = parse_ts(plan["start_date"])
    end = effective_end(plan)
    step = timedelta(hours=plan["interval_hours"])

    # first dose index n that falls at or after window_start (no looping from plan start)
    if window_start <= start:
        n = 0
    else:
        n = -(-(window_start - start) // step)  # ceiling division of timedeltas

    times = []
    t = start + n * step
    while t < window_end and t <= end:
        times.append(t)
        n += 1
        t = start + n * step
    return times


def doses_on_day(conn, patient_id, day, now=None):
    """All scheduled doses for one patient on one day (a 'YYYY-MM-DD' string or date).

    Each dose is joined with its DoseLog entry; status is 'taken', 'missed',
    or 'pending' (no log yet). Plans with no interval are left out.
    If `now` is given, an unlogged dose older than GRACE_MINUTES is shown as 'missed'
    (display only; doselog.mark_missed is what stores it).
    """
    now_dt = parse_ts(now) if now else None
    day_start = datetime.strptime(day, DAY_FORMAT) if isinstance(day, str) else datetime(day.year, day.month, day.day)
    day_end = day_start + timedelta(days=1)

    plans = db.get_plans_overlapping(conn, patient_id, format_ts(day_start), format_ts(day_end))
    logs = {
        (l["plan_id"], l["scheduled_time"]): l
        for l in db.get_dose_logs(conn, patient_id=patient_id, start=format_ts(day_start), end=format_ts(day_end))
    }

    doses = []
    for plan in plans:
        for t in dose_times(plan, day_start, day_end):
            ts = format_ts(t)
            log = logs.get((plan["plan_id"], ts))
            status = log["status"] if log else "pending"
            if status == "pending" and now_dt and t + timedelta(minutes=GRACE_MINUTES) <= now_dt:
                status = "missed"
            doses.append({
                "plan_id": plan["plan_id"],
                "medication_name": plan["medication_name"],
                "daily_dose": plan["daily_dose"],
                "route": plan["route"],
                "scheduled_time": ts,
                "status": status,
                "taken_at": log["taken_at"] if log else None,
            })
    doses.sort(key=lambda d: (d["scheduled_time"], d["plan_id"]))
    return doses
