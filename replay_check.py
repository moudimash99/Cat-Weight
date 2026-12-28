"""Replay health_check on the logs: alerts per month, and days until a made-up loss is seen.

    python replay_check.py cat_data.db [bowl_log.csv ...]
"""
import math
import random
import statistics as st
import sys
from datetime import datetime, timedelta

import health_check as h


def first_alert(weighins, start, days):
    """Days from start to the first morning check that alerts, or None."""
    for d in range(days):
        if h.check_weight(weighins, start + timedelta(days=d))[0] == h.ALERT:
            return d
    return None


def lose(weighins, start, loss, over):
    """A loss that builds up evenly over `over` days (1 = from one day to the next) and then stays."""
    return [(t, kg * (1 - loss * min(1, max(0, ((t - start).total_seconds() / 86400 + 1) / over)))) for t, kg in weighins]


def summary(found):
    """The half-way day counts the losses never seen, so it is not flattered by leaving them out."""
    seen = sum(d is not None for d in found)
    half = st.median_high([math.inf if d is None else d for d in found])
    return (f"seen in {seen}/{len(found)}, {sum(d is not None and d <= 7 for d in found)} within 7 days, "
            + (f"half seen by day {half}" if half < math.inf else "half of them never seen"))


def replay_weights(db):
    for cat in h.CATS:
        w = h.read_weighins(db, cat)
        first, last = min(w)[0].replace(hour=23, minute=59), max(w)[0].replace(hour=23, minute=59)
        mornings = [first + timedelta(days=d) for d in range((last - first).days + 1)]
        states = [h.check_weight(w, m)[0] for m in mornings]
        judged = [m for m, s in zip(mornings, states) if s == h.OK]
        print(f"{cat}, real log, {len(states)} days: {states.count(h.ALERT)} days with a weight alert "
              f"({30 * states.count(h.ALERT) / len(states):.1f} a month), {states.count(h.UNKNOWN)} unknown")
        starts = [m.replace(hour=0, minute=0) for m in judged if (last - m).days >= 14]
        for loss in (0.05, 0.10):
            found = [first_alert(lose(w, s, loss, 1), s.replace(hour=23, minute=59), 14) for s in starts]
            print(f"  made-up {loss:.0%} loss, looked at for 14 days: {summary(found)}")


def simulate(every, runs=200):
    """Grown cat, flat weight, 2.7% scatter: what the real log (growing kittens) cannot show."""
    rng, start = random.Random(1), datetime(2026, 1, 1, 9)
    alerts, found = 0, {(0.05, 1): [], (0.05, 14): [], (0.10, 1): []}
    for _ in range(runs):
        w = [(start + timedelta(days=d), 5 * math.exp(rng.gauss(0, 0.027))) for d in range(0, 120, every)]
        before = None
        for d in range(60, 120):
            state = h.check_weight(w, start + timedelta(days=d, hours=12))[0]
            alerts += state == h.ALERT and before != h.ALERT
            before = state
        for loss, over in found:
            s = start + timedelta(days=60)
            found[loss, over].append(first_alert(lose(w, s, loss, over), s + timedelta(hours=12), 60))
    print(f"simulated grown cat, weighed every {every} day(s): {alerts / runs / 2:.2f} false alerts a month")
    for (loss, over), f in found.items():
        print(f"  {loss:.0%} loss over {over} day(s), looked at for 60 days: {summary(f)}")


def replay_bowl(path):
    m = h.read_bowl(path)
    if not m:
        print(f"{path}: empty, says:", h.check_visits(m, datetime.now()))
        return
    t, last, states = min(m), max(m) + timedelta(days=1), []
    while t <= last:
        states.append(h.check_visits(m, t))
        t += timedelta(hours=1)
    print(f"{path}: {min(m)} to {max(m)}, {len(m) / 60:.0f} h logged, checked every hour for {len(states)} h:",
          {s: sum(x[0] == s for x in states) for s in (h.OK, h.ALERT, h.UNKNOWN)})
    for state in (h.OK, h.ALERT):
        print(f"  {state} says:", sorted({x[1] for x in states if x[0] == state})[:6])


if __name__ == "__main__":
    replay_weights(sys.argv[1])
    for n in (1, 3, 7):
        simulate(n)
    for p in sys.argv[2:]:
        replay_bowl(p)
