"""Daily check on the logged data: is each cat eating and keeping its weight?

    python health_check.py [--db data/cat_data.db] [--bowl Simba=log.csv] [--now "2026-01-12 08:00"]

Three answers, never mixed up: OK, ALERT (visits stopped, or weight clearly below its band) and UNKNOWN
(nothing logged: the scale is silent or nobody weighed). UNKNOWN is alerted too; it never reads as healthy.
Alerts are only sent with CAT_ALERTS=1 (off by default), and send() is still a stub that prints.
Exit code: 1 when there is something to alert, else 0. A cat without a connected bowl log prints as UNKNOWN every
day but does not count as something to alert.
"""
import argparse
import csv
import math
import os
import sqlite3
import statistics as st
from datetime import datetime, timedelta

CATS = ("Simba", "Nala")
BASELINE_DAYS = 28       # weigh-ins used for the cat's own trend...
BASELINE_POINTS = 12     # ...or this many weighed days if that reaches further back (weekly weighing)
MIN_BASELINE = 5         # weighed days needed before the trend means anything
MIN_SCATTER = 0.025      # measured scatter around the trend: 2.4% (Nala), 2.7% (Simba)
Z = 3.0                  # "clearly outside": 3 times the scatter of the mean being tested
RECENT = (1, 2, 3, 4, 5, 7, 10)  # judge the last n weighed days together: small losses need several
WEIGH_SILENT_DAYS = 14   # no weigh-in for this long: weight unknown
BOWL_SILENT_HOURS = 6    # no reading from the bowl scale for this long: scale silent
MIN_COVERAGE = 0.8       # share of the last 24 h the scale must have logged to say anything
VISIT_GRAMS = 3.0        # a minute in which the bowl moves more than this is a cat at the bowl
VISIT_GAP_MIN = 5        # active minutes closer than this are one visit
FEW_VISITS = 0.25        # below this share of the usual counts as stopped: one bump is not a meal
MIN_USUAL_DAYS = 3       # fully logged days needed before "usual" is used for that

OK, ALERT, UNKNOWN = "OK", "ALERT", "UNKNOWN"


def by_day(weighins):
    """[(datetime, kg)] -> [(day number, median kg)]: same-day repeats differ by up to 6.6%."""
    days = {}
    for t, kg in weighins:
        days.setdefault(t.date().toordinal(), []).append(kg)
    return [(d, st.median(v)) for d, v in sorted(days.items())]


def fit(points):
    """Straight line through log weight: (value at the last point, slope per day, scatter)."""
    xs, ys = [p[0] for p in points], [math.log(p[1]) for p in points]
    mx, my = st.mean(xs), st.mean(ys)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    left = [y - my - slope * (x - mx) for x, y in zip(xs, ys)]
    scatter = math.sqrt(sum(r * r for r in left) / (len(xs) - 2))
    return my + slope * (xs[-1] - mx), slope, scatter


def check_weight(weighins, now):
    seen = by_day([w for w in weighins if w[0] <= now])
    if not seen:
        return UNKNOWN, "no weigh-in logged"
    age = now.date().toordinal() - seen[-1][0]
    if age > WEIGH_SILENT_DAYS:
        return UNKNOWN, f"not weighed for {age} days, weight unknown"
    result = None
    for n in RECENT:
        recent, before = seen[-n:], seen[:-n]
        if len(before) < MIN_BASELINE:
            break
        base = [p for p in before if p[0] > before[-1][0] - BASELINE_DAYS]
        base = max(base, before[-BASELINE_POINTS:], key=len)
        # Compared with the level the trend had reached, not with where it was heading: growth that
        # slows down is normal, a level that drops is not.
        level, slope, scatter = fit(base)
        scatter = max(scatter, MIN_SCATTER)
        change = st.mean(math.log(kg) for _, kg in recent) - level
        limit = Z * scatter * math.sqrt(1 / n + 4 / len(base))  # 4/N: error of a line at its end
        if change < -limit:
            return ALERT, (f"weight {100 * (math.exp(change) - 1):.1f}% against its own trend over the last "
                           f"{n} weighed day(s); normal scatter is {100 * scatter:.1f}%")
        if result is None:
            result = (f"{seen[-1][1]:.2f} kg, {100 * (math.exp(change) - 1):+.1f}% against its trend "
                      f"(alert below -{100 * (1 - math.exp(-limit)):.1f}%), weighed {age} day(s) ago")
    if result is None:
        return UNKNOWN, f"too few weigh-ins for a trend ({len(seen)} weighed days)"
    return OK, result


def read_bowl(path):
    """Scale log -> {minute: grams moved in that minute}. A minute without readings is missing, not zero."""
    lo, hi = {}, {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            try:
                t = datetime.fromisoformat(row["Timestamp"]).replace(second=0, microsecond=0)
                g = float(row["Weight_g"])
            except (TypeError, ValueError):
                continue  # half-written line
            lo[t], hi[t] = min(g, lo.get(t, g)), max(g, hi.get(t, g))
    return {t: hi[t] - lo[t] for t in lo}


def visits(minutes, start, end):
    count, last = 0, None
    for t in sorted(t for t, moved in minutes.items() if start < t <= end and moved > VISIT_GRAMS):
        if last is None or t - last > timedelta(minutes=VISIT_GAP_MIN):
            count += 1
        last = t
    return count


def coverage(minutes, start, end):
    return sum(start < t <= end for t in minutes) / ((end - start).total_seconds() / 60)


def check_visits(minutes, now):
    day = timedelta(days=1)
    past = [t for t in minutes if t <= now]
    if not past:
        return UNKNOWN, "bowl scale has logged nothing"
    quiet = (now - max(past)).total_seconds() / 3600
    if quiet > BOWL_SILENT_HOURS:
        return UNKNOWN, f"bowl scale silent for {quiet:.0f} h, visits unknown"
    seen, share = visits(minutes, now - day, now), coverage(minutes, now - day, now)
    if seen == 0 and share >= MIN_COVERAGE:
        return ALERT, "no visit to the bowl in 24 h while the scale was working"
    if share < MIN_COVERAGE:
        return UNKNOWN, f"bowl scale logged only {100 * share:.0f}% of the last 24 h ({seen} visits seen)"
    usual = [visits(minutes, now - (i + 1) * day, now - i * day) for i in range(1, 15)
             if coverage(minutes, now - (i + 1) * day, now - i * day) >= MIN_COVERAGE]
    if len(usual) >= MIN_USUAL_DAYS and seen < FEW_VISITS * st.median(usual):
        return ALERT, f"only {seen} visit(s) to the bowl in 24 h, usual {st.median(usual):.0f}"
    return OK, f"{seen} visits in 24 h, usual " + (f"{st.median(usual):.0f}" if usual else "not known yet")


def read_weighins(db, cat):
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = conn.execute("SELECT date_str, weight FROM weights WHERE cat_name = ? AND weight > 0", (cat,))
        return [(datetime.fromisoformat(d), kg) for d, kg in rows]
    finally:
        conn.close()


def send(lines):
    """Stub: replace with the real mail or push once the owner has chosen one."""
    print("WOULD SEND:", *lines, sep="\n  ")


def run(db, bowls, now, sender=send):
    results = [(cat, "weight", *check_weight(read_weighins(db, cat), now)) for cat in CATS]
    for cat in CATS:
        if cat in bowls:
            log = read_bowl(bowls[cat]) if os.path.exists(bowls[cat]) else {}
            results.append((cat, "visits", *check_visits(log, now)))
        else:
            results.append((cat, "visits", UNKNOWN, "no bowl log connected, eating is not checked"))
    lines = [f"{state}: {cat} {what}: {text}" for cat, what, state, text in results]
    # A bowl that was never connected is printed every day but is not news, so it is not sent.
    news = [line for line, r in zip(lines, results) if r[2] != OK and (r[1] == "weight" or r[0] in bowls)]
    if news and os.environ.get("CAT_ALERTS") == "1":
        sender(news)
    return lines, news


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    p = argparse.ArgumentParser(description="Daily check: eating, weight, silent scales")
    p.add_argument("--db", default=os.path.join(here, "data", "cat_data.db"))
    p.add_argument("--bowl", action="append", default=[], metavar="CAT=LOG.csv")
    p.add_argument("--now", type=datetime.fromisoformat, default=None)
    a = p.parse_args()
    lines, news = run(a.db, dict(b.split("=", 1) for b in a.bowl), a.now or datetime.now())
    print(*lines, sep="\n")
    raise SystemExit(1 if news else 0)
