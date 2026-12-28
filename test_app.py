"""The site without a browser: what is saved, asked and refused. Uses its own empty database, never data/."""
import sqlite3
import struct
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest

import app as site


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / 'cat_data.db'
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE weights (id INTEGER PRIMARY KEY, cat_name TEXT, date_str TEXT, weight REAL)')
    conn.executemany('INSERT INTO weights (cat_name, date_str, weight) VALUES (?, ?, ?)',
                     [('Simba', '2026-12-20 09:00', 6.2), ('Nala', '2026-12-20 09:00', 4.6)])
    conn.commit()
    monkeypatch.setattr(site, 'DB_NAME', str(path))
    yield conn
    conn.close()


@pytest.fixture
def web(db):
    client = site.app.test_client()
    with client.session_transaction() as s:
        s['user'] = 'someone'
    return client


def add(web, weight, cat='Simba', date='2026-12-28', time='09:00', **more):
    return web.post('/add', data=dict(cat_name=cat, weight=weight, date=date, time=time, **more),
                    headers={'Accept': 'application/json'})


def weights(db, cat='Simba'):
    return [r[0] for r in db.execute('SELECT weight FROM weights WHERE cat_name = ? ORDER BY id', (cat,))][1:]


@pytest.mark.parametrize('typed', ['6.1', '6,1', ' 6,10 ', '6.100'])
def test_comma_and_point_are_the_same(web, db, typed):
    assert add(web, typed).status_code == 200
    assert weights(db) == [6.1]


@pytest.mark.parametrize('typed', ['0', '0,0', '-4.5', '', 'abc', 'nan', 'inf', '1e3', '6.1.2'])
def test_not_a_weight_is_refused(web, db, typed):
    r = add(web, typed, confirmed=1)
    assert r.status_code == 400 and 'above 0' in r.json['refused']
    assert weights(db) == []


def test_an_unlikely_weight_is_asked_about_first(web, db):
    r = add(web, '45')
    assert r.status_code == 409
    assert r.json['question'] == 'Really 45 kg? Simba was 6.2 kg on 20 Dec 2026.'
    assert weights(db) == []
    assert add(web, '45', confirmed=1).status_code == 200  # a real change needs one more tap, nothing else
    assert weights(db) == [45]


def test_ten_percent_is_the_limit(web, db):
    assert add(web, '6.82').status_code == 200
    assert add(web, '4.13', cat='Nala').status_code == 409


def test_an_old_weight_is_compared_with_its_own_time(web, db):
    db.execute("INSERT INTO weights (cat_name, date_str, weight) VALUES ('Simba', '2026-01-10 09:00', 3.2)")
    db.commit()
    assert add(web, '3.3', date='2026-01-12').status_code == 200


def test_first_weight_of_a_cat_is_not_asked_about(web, db):
    db.execute('DELETE FROM weights')
    db.commit()
    assert add(web, '0.8').status_code == 200


def test_unknown_cat_and_bad_date_are_refused(web, db):
    assert add(web, '6.2', cat='Rex').status_code == 400
    assert add(web, '6.2', date='tomorrow').status_code == 400


def test_signed_out(db):
    assert add(site.app.test_client(), '6.2').status_code == 401


def test_saved_message_names_cat_weight_and_change(web, db):
    token = add(web, '4.58', cat='Nala').json['saved']
    assert 'Saved: Nala 4.58 kg, 20 g less than on 20 Dec 2026' in web.get(f'/?saved={token}').text
    assert 'Saved:' not in web.get('/').text


def test_undo_removes_that_weight_only(web, db):
    token = add(web, '6.1').json['saved']
    add(web, '6.15', time='09:05')
    assert 'Removed: Simba 6.1 kg' in web.post('/undo', data={'token': token}, follow_redirects=True).text
    assert weights(db) == [6.15]


def test_an_old_undo_does_not_remove_a_newer_weight(web, db):
    token = add(web, '6.1').json['saved']
    web.post('/delete/3')  # the same weight, removed in the history: its number is free again
    add(web, '6.15')
    web.post('/undo', data={'token': token})
    assert weights(db) == [6.15]


def test_a_plain_form_post_still_works(web, db):
    r = web.post('/add', data=dict(cat_name='Nala', weight='4,5', date='2026-12-28'), follow_redirects=True)
    assert 'Saved: Nala 4.5 kg' in r.text


def test_the_same_weight_sent_twice_is_saved_once(web, db):
    for _ in range(2):
        r = add(web, '6.1', token='a1')
        assert r.status_code == 200 and r.json['saved'] == 'a1'
    assert weights(db) == [6.1]
    add(web, '6.1', token='a2')  # weighed again, same number: a second row
    assert weights(db) == [6.1, 6.1]


def test_the_same_weight_sent_twice_at_once_is_saved_once(web, db):
    def send(_):
        client = site.app.test_client()
        with client.session_transaction() as s:
            s['user'] = 'someone'
        return add(client, '6.1', token='a1').status_code

    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(send, range(8))) == {200}
    assert weights(db) == [6.1]


def test_an_undone_weight_does_not_come_back_when_sent_again(web, db):
    add(web, '6.1', token='a1')
    web.post('/undo', data={'token': 'a1'})
    add(web, '6.1', token='a1')
    assert weights(db) == []


def test_sign_in_lasts_a_year_and_is_renewed(db, monkeypatch):
    monkeypatch.setattr(site, 'USERS', {'u': 'p'})
    client = site.app.test_client()
    for r in (client.post('/login', data=dict(username='u', password='p')), client.get('/')):
        assert client.get_cookie('session').expires is not None and 'Expires=' in r.headers['Set-Cookie']
    left = client.get_cookie('session').expires.timestamp() - datetime.now().timestamp()
    assert left > 360 * 86400


def test_home_screen_icon(web):
    manifest = web.get('/static/manifest.json').get_json()
    assert manifest['start_url'] == '/' and manifest['display'] == 'standalone'
    for icon in manifest['icons']:
        picture = web.get(icon['src']).data
        size = '{}x{}'.format(*struct.unpack('>II', picture[16:24]))
        assert picture[:4] == b'\x89PNG' and size == icon['sizes']
    for path in ('/', '/login'):
        page = web.get(path).text
        assert '/static/manifest.json' in page and '/static/icon-180.png' in page
