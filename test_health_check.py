import sqlite3
from datetime import datetime, timedelta

import health_check as h

NOW = datetime(2026, 6, 30, 8)
NOISE = [0.02, -0.025, 0.01, -0.01, 0.025, -0.02, 0.0]


def weighins(days, loss_days=0, loss=0.0):
    return [(NOW - timedelta(days=d), 5.0 * (1 + NOISE[d % 7]) * (1 - loss if d < loss_days else 1))
            for d in range(days)]


def bowl(hours, last_visit=0, skip=0):
    """One reading a minute; a visit every 2 h, none in the last `last_visit` h, no readings in the last `skip` h."""
    return {NOW - timedelta(minutes=m): 40.0 if m % 120 == 60 and m >= last_visit * 60 else 0.2
            for m in range(skip * 60, hours * 60)}


def test_healthy_cat_is_ok():
    assert h.check_weight(weighins(40), NOW)[0] == h.OK
    state, text = h.check_visits(bowl(72), NOW)
    assert state == h.OK and "12 visits in 24 h, usual 12" in text


def test_weight_loss_alerts():
    assert h.check_weight(weighins(40, 1, 0.12), NOW)[0] == h.ALERT
    assert h.check_weight(weighins(40, 5, 0.05), NOW)[0] == h.ALERT


def test_visits_stop_for_a_day():
    assert h.check_visits(bowl(72, last_visit=25), NOW)[0] == h.ALERT


def test_one_bump_is_not_a_meal():
    log = bowl(120, last_visit=25)
    log[NOW - timedelta(minutes=300)] = 5.0
    assert h.check_visits(log, NOW) == (h.ALERT, "only 1 visit(s) to the bowl in 24 h, usual 12")


def test_silence_is_never_ok():
    assert h.check_visits({}, NOW)[0] == h.UNKNOWN
    assert h.check_visits(bowl(72, skip=7), NOW)[0] == h.UNKNOWN
    assert h.check_visits(bowl(10), NOW)[0] == h.UNKNOWN
    assert h.check_weight([], NOW)[0] == h.UNKNOWN
    assert h.check_weight(weighins(40), NOW + timedelta(days=20))[0] == h.UNKNOWN


def test_sends_only_when_switched_on(tmp_path, monkeypatch):
    db = tmp_path / "cat.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE weights (id INTEGER PRIMARY KEY, cat_name TEXT, date_str TEXT, weight REAL)")
    c.executemany("INSERT INTO weights (cat_name, date_str, weight) VALUES ('Simba', ?, ?)",
                  [(t.strftime("%Y-%m-%d %H:%M"), kg) for t, kg in weighins(40)])
    c.commit()
    c.close()
    sent = []
    monkeypatch.delenv("CAT_ALERTS", raising=False)
    bowls = {"Simba": str(tmp_path / "missing.csv")}
    lines, news = h.run(str(db), bowls, NOW, sent.append)
    assert len(news) == 2 and not sent  # Nala never weighed, Simba's bowl log missing
    assert "UNKNOWN: Nala visits" in lines[3]
    monkeypatch.setenv("CAT_ALERTS", "1")
    h.run(str(db), bowls, NOW, sent.append)
    assert sent == [news]
