"""Step 3: time-driven worker. Every tick: create reminders for the next 24 h, mark
overdue doses missed, then 'send' due reminders (printed to the terminal; real SMS is
future work) and set their status to sent / failed.

Run:  python scheduler.py --start "2026-12-05 08:00:00" --tick-seconds 1   (simulated clock)
      python scheduler.py                                                (real clock)
The simulated clock advances 1 minute per tick, so the demo does not wait in real time.
"""
import argparse
import time
from datetime import datetime, timedelta

import db
from services import doselog, reminders
from services.schedule import format_ts, parse_ts


def send(reminder):
    """Deliver a reminder. Returns True on success. Terminal output stands in for SMS/push."""
    if reminder["channel"] is None:
        return False
    what = f"plan {reminder['plan_id']}" if reminder["plan_id"] else f"appointment {reminder['appointment_id']}"
    print(f"[{reminder['channel']}] patient {reminder['patient_id']}: reminder for {what} "
          f"at {reminder['scheduled_at']}")
    return True


def run_once(conn, now, sender=send):
    """One scheduler tick at time `now`. Returns a summary dict."""
    res = reminders.create_dose_reminders(conn, now)
    created = res["created"]
    sent = failed = 0
    for r in db.get_due_reminders(conn, now):
        try:
            ok = sender(r)
        except Exception:
            ok = False
        db.update_reminder_status(conn, r["reminder_id"], "sent" if ok else "failed")
        sent += ok
        failed += not ok
    return {"created": created, "sent": sent, "failed": failed, "blocked_plans": len(res["blocked_plans"])}


def mark_missed_all(conn, now):
    return sum(doselog.mark_missed(conn, pid, now) for pid in db.get_all_active_patient_ids(conn))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", help="simulated start time 'YYYY-MM-DD HH:MM:SS' (default: real clock)")
    ap.add_argument("--tick-seconds", type=float, default=60)
    ap.add_argument("--ticks", type=int, default=0, help="stop after N ticks (0 = run forever)")
    args = ap.parse_args()
    sim = parse_ts(args.start) if args.start else None
    n = 0
    while True:
        now = format_ts(sim if sim else datetime.now().replace(microsecond=0))
        with db.connect() as conn:
            print(now, run_once(conn, now), "missed:", mark_missed_all(conn, now))
        n += 1
        if args.ticks and n >= args.ticks:
            break
        if sim:
            sim += timedelta(minutes=1)
        time.sleep(args.tick_seconds)


if __name__ == "__main__":
    main()
