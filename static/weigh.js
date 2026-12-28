// Saves a weight from the page: checks it, asks about an unlikely one, then sends it.
const $ = id => document.getElementById(id);

const newToken = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('');
let token = newToken();  // goes with one weight: the site saves it once, however often it is sent
let busy = false;        // from the first tap until the answer, so a double tap is one tap

function setBusy(on) {
    busy = on;
    document.querySelectorAll('.save-row button').forEach(button => { button.disabled = on; });
}

function parseWeight(text) {  // "4,5" and "4.5" are both 4.5, whatever the phone's language; null if not a weight
    text = text.trim().replace(',', '.');
    const kg = /^([0-9]+\.?[0-9]*|\.[0-9]+)$/.test(text) ? Math.round(parseFloat(text) * 1000) / 1000 : 0;
    return kg > 0 ? kg : null;
}

function question(cat, kg) {  // the same question as question() in app.py, which asks again if this page is out of date
    const last = LAST[cat];
    if (!last || (last[0] > 0 && Math.abs(kg / last[0] - 1) <= ASK_ABOVE + 1e-9)) return null;
    return `Really ${kg} kg? ${cat} was ${last[0]} kg on ${last[1]}.`;
}

function say(text) {
    $('note').textContent = text;
    $('note').hidden = !text;
}

function ask(text) {  // resolves to true for "Yes, save"
    $('ask-text').textContent = text;
    $('ask').hidden = false;
    $('ask').scrollIntoView({block: 'nearest'});
    // The second tap of a double tap must not land on "Yes"
    $('ask-yes').disabled = true;
    setTimeout(() => { $('ask-yes').disabled = false; }, 600);
    return new Promise(done => {
        const answer = yes => { $('ask').hidden = true; done(yes); };
        $('ask-yes').onclick = () => answer(true);
        $('ask-no').onclick = () => answer(false);
    });
}

async function send(entry) {  // {saved}, {question}, {refused} or {signed_out}
    const reply = await fetch('/add', {
        method: 'POST', headers: {Accept: 'application/json'}, body: new URLSearchParams(entry),
    });
    return reply.json();
}

async function save(entry) {  // the saved weight's token, or false
    const text = question(entry.cat_name, entry.weight);
    if (text) {
        if (!await ask(text)) return false;
        entry.confirmed = 1;
    }
    let answer = await send(entry);
    if (answer.question) {
        if (!await ask(answer.question)) return false;
        answer = await send({...entry, confirmed: 1});
    }
    if (answer.signed_out) location.assign('/login');
    if (answer.refused) say(answer.refused);
    return answer.saved || false;
}

$('weigh-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (busy) return;
    const form = event.target, entry = Object.fromEntries(new FormData(form));
    entry.cat_name = event.submitter.value;
    entry.weight = parseWeight(entry.weight);
    if (entry.weight === null) return say('Type a weight in kg, above 0, like 4.5 or 4,5.');
    say('');
    entry.token = token;
    setBusy(true);
    try {
        const saved = await save(entry);
        if (saved) return location.assign('/?saved=' + saved);  // stays busy until the new page is there
        setBusy(false);
        form.weight.focus();
    } catch (error) {
        setBusy(false);
        say('Not saved: no answer from the site. The number is still here, try again.');
    }
});
$('weigh-form').weight.addEventListener('input', () => { token = newToken(); });

// Back to a page kept as it was when it was left: start it afresh
addEventListener('pageshow', event => { if (event.persisted) location.reload(); });

// Enter closes the keyboard, so the two Save buttons are in view
$('weigh-form').weight.addEventListener('keydown', event => { if (event.key === 'Enter') event.target.blur(); });

// "Saved" and "Removed" are shown once: opening the page again later starts clean
if (/[?&](saved|removed)=/.test(location.search)) history.replaceState(null, '', '/');
