"""The page in a real browser, at two phone sizes. Skipped without playwright (pip install playwright)."""
import sqlite3
import threading
from datetime import datetime, timedelta

import pytest

import app as site

sync_api = pytest.importorskip('playwright.sync_api')
from werkzeug.serving import make_server

PHONES = ['Pixel 7', 'iPhone SE']


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / 'cat_data.db'
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE weights (id INTEGER PRIMARY KEY, cat_name TEXT, date_str TEXT, weight REAL)')
    now = datetime.now()
    for days in range(40, 0, -1):
        when = (now - timedelta(days=days)).strftime('%Y-%m-%d 09:00')
        conn.executemany('INSERT INTO weights (cat_name, date_str, weight) VALUES (?, ?, ?)',
                         [('Simba', when, 6.2), ('Nala', when, 4.6)])
    conn.commit()
    monkeypatch.setattr(site, 'DB_NAME', str(path))
    monkeypatch.setattr(site, 'USERS', {'u': 'p'})
    yield conn
    conn.close()


@pytest.fixture
def url(db):
    server = make_server('127.0.0.1', 0, site.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{server.port}'
    server.shutdown()


@pytest.fixture(scope='session')
def browser():
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        b.devices = p.devices
        yield b
        b.close()


def open_page(browser, url, device, **more):
    settings = {k: v for k, v in browser.devices[device].items() if k != 'default_browser_type'}
    context = browser.new_context(**settings, **more)
    # The chart library comes from the installed plotly instead of the internet
    from plotly.offline import get_plotlyjs
    context.route('https://cdn.plot.ly/**',
                  lambda route: route.fulfill(body=get_plotlyjs(), content_type='application/javascript'))
    page = context.new_page()
    page.set_default_timeout(5000)
    page.goto(url + '/login')
    page.fill('#username', 'u')
    page.fill('#password', 'p')
    page.click('.login-btn')
    page.wait_for_url(url + '/')
    return page


@pytest.fixture(params=PHONES)
def page(request, browser, url):
    page = open_page(browser, url, request.param)
    yield page
    page.context.close()


def new_rows(db):
    return db.execute('SELECT cat_name, weight FROM weights WHERE id > 80 ORDER BY id').fetchall()


def type_weight(page, text):
    page.tap('[name=weight]')
    page.keyboard.type(text)


def tap_save(page, cat='Simba'):
    page.tap(f'button:has-text("Save {cat}")')


def test_comma_typed_on_an_english_phone(page, db):
    type_weight(page, '6,1')
    with page.expect_navigation():
        tap_save(page)
    assert new_rows(db) == [('Simba', 6.1)]


def test_45_is_asked_about_and_can_be_corrected(page, db):
    type_weight(page, '45')
    tap_save(page)
    assert 'Really 45 kg? Simba was 6.2 kg on ' in page.inner_text('#ask-text')
    page.tap('#ask-no')
    assert new_rows(db) == [] and page.input_value('[name=weight]') == '45'


def test_a_real_change_takes_one_more_tap(page, db):
    type_weight(page, '5.4')
    tap_save(page)
    with page.expect_navigation():
        page.tap('#ask-yes')
    assert new_rows(db) == [('Simba', 5.4)]


@pytest.mark.parametrize('typed', ['0', '-4.5'])
def test_zero_and_negative_are_refused(page, db, typed):
    type_weight(page, typed)
    tap_save(page)
    page.wait_for_selector('#note:has-text("above 0")')
    assert new_rows(db) == []


def test_each_cat_has_its_button_and_a_saved_message(page, db):
    for cat, kg in (('Nala', '4.62'), ('Simba', '6.2')):
        type_weight(page, kg)
        with page.expect_navigation():
            tap_save(page, cat)
        assert f'Saved: {cat} {kg} kg' in page.inner_text('.saved')
    assert new_rows(db) == [('Nala', 4.62), ('Simba', 6.2)]
    page.reload()
    assert page.locator('.saved').count() == 0


def test_undo(page, db):
    type_weight(page, '4.6')
    with page.expect_navigation():
        tap_save(page, 'Simba')  # Nala's weight under the wrong cat, confirmed too quickly
        page.tap('#ask-yes')
    with page.expect_navigation():
        page.tap('.saved button')
    assert 'Removed: Simba 4.6 kg' in page.inner_text('body')
    assert new_rows(db) == []


def test_enter_does_not_pick_a_cat(page, db):
    type_weight(page, '6.2')
    page.keyboard.press('Enter')
    page.wait_for_timeout(500)
    assert new_rows(db) == [] and page.input_value('[name=weight]') == '6.2'


def test_field_and_both_buttons_are_in_view_without_scrolling(page):
    height = page.viewport_size['height']
    for what in ('[name=weight]', 'button:has-text("Save Simba")', 'button:has-text("Save Nala")'):
        box = page.locator(what).bounding_box()
        assert box['y'] + box['height'] <= height and box['height'] >= 41, (what, box)


def slow(page, latency):
    cdp = page.context.new_cdp_session(page)
    cdp.send('Network.enable')
    cdp.send('Network.emulateNetworkConditions',
             dict(offline=False, latency=latency, downloadThroughput=-1, uploadThroughput=-1))


@pytest.mark.parametrize('latency', [0, 300])
@pytest.mark.parametrize('gap', [60, 250])
def test_a_double_tap_saves_one_row(page, db, latency, gap):
    slow(page, latency)
    type_weight(page, '6.2')
    box = page.locator('button:has-text("Save Simba")').bounding_box()
    for _ in range(2):
        page.touchscreen.tap(box['x'] + 30, box['y'] + 20)
        page.wait_for_timeout(gap)
    page.wait_for_selector('.saved')
    page.wait_for_timeout(700)
    assert new_rows(db) == [('Simba', 6.2)]


def test_a_double_tap_does_not_answer_yes(page, db):
    type_weight(page, '45')
    tap_save(page)
    box = page.locator('#ask-yes').bounding_box()
    page.touchscreen.tap(box['x'] + 20, box['y'] + 20)
    page.wait_for_timeout(700)
    assert new_rows(db) == [] and page.is_visible('#ask')
    page.touchscreen.tap(box['x'] + 20, box['y'] + 20)  # a moment later it does answer
    page.wait_for_selector('.saved')
    assert new_rows(db) == [('Simba', 45)]


def fill_me(page, me, **cats):
    """Types the numbers the way a thumb does: one tap, then the keyboard's Next key."""
    page.tap('#me')
    page.keyboard.type(me)
    for cat in ('Simba', 'Nala'):
        page.keyboard.press('Enter')
        page.keyboard.type(cats.get(cat, ''))


def test_me_with_and_without_the_cats(page, db):
    fill_me(page, '72.4', Simba='78,7', Nala='77')
    assert page.inner_text('#me-result') == 'Simba 6.3 kg, Nala 4.6 kg'
    with page.expect_navigation():
        page.tap('text=Save the cats')
    assert new_rows(db) == [('Simba', 6.3), ('Nala', 4.6)]
    assert page.locator('.saved').count() == 2


def test_me_form_in_another_order_and_with_one_cat(page, db):
    page.fill('[data-with=Nala]', '77.1')
    page.fill('#me', '72.4')
    with page.expect_navigation():
        page.tap('text=Save the cats')
    assert new_rows(db) == [('Nala', 4.7)]


@pytest.mark.parametrize('me, simba, why', [('72.4', '', 'at least one with a cat'), ('', '78.6', 'your own weight'),
                                            ('78.6', '72.4', 'must weigh more'), ('abc', '72.4', 'like 72.4')])
def test_me_form_says_what_is_missing(page, db, me, simba, why):
    fill_me(page, me, Simba=simba)
    page.tap('text=Save the cats')
    assert why in page.inner_text('#note')
    assert new_rows(db) == []


def test_no_to_one_cat_saves_nothing_and_keeps_the_numbers(page, db):
    fill_me(page, '72.4', Simba='78.6', Nala='87')
    page.tap('text=Save the cats')
    assert 'Really 14.6 kg? Nala was 4.6 kg' in page.inner_text('#ask-text')
    page.tap('#ask-no')
    assert new_rows(db) == [] and page.input_value('#me') == '72.4'
    page.fill('[data-with=Nala]', '77')
    with page.expect_navigation():
        page.tap('text=Save the cats')
    assert new_rows(db) == [('Simba', 6.2), ('Nala', 4.6)]


def test_my_own_weight_is_not_sent_kept_or_logged(page, db, caplog):
    caplog.set_level('DEBUG')
    sent, printed = [], []
    page.on('request', lambda r: sent.append(f'{r.url} {r.post_data}'))
    page.on('console', lambda m: printed.append(m.text))
    fill_me(page, '71.37', Simba='77.57', Nala='75.97')
    with page.expect_navigation():
        page.tap('text=Save the cats')
    page.go_back()
    page.wait_for_selector('#me')
    kept = page.evaluate("""async () => JSON.stringify([{...localStorage}, {...sessionStorage}, document.cookie, location.href,
        [...document.querySelectorAll('input')].map(i => i.value), await indexedDB.databases()])""")
    stored = '\n'.join(db.iterdump())
    log = caplog.text
    assert 'POST /add' in log and 'weight=6.2' in ' '.join(sent) and '6.2' in stored  # the check looks in the right places
    for place in (' '.join(sent), ' '.join(printed), kept, stored, log):
        for own in ('71.37', '77.57', '75.97'):
            assert own not in place


def test_still_signed_in_after_the_browser_was_closed(page, browser, url):
    kept = [c for c in page.context.cookies() if c['expires'] != -1]  # what a browser keeps when it is closed
    context = browser.new_context()
    context.add_cookies(kept)
    assert context.request.get(url).url == url + '/'
    context.close()


def test_chrome_accepts_the_home_screen_icon(page):
    cdp = page.context.new_cdp_session(page)
    manifest = cdp.send('Page.getAppManifest')
    assert manifest['url'].endswith('/static/manifest.json') and manifest['errors'] == []
    problems = [e['errorId'] for e in cdp.send('Page.getInstallabilityErrors')['installabilityErrors']]
    assert [p for p in problems if p != 'in-incognito'] == []
