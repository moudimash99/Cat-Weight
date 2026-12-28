// Saves weights from the page: checks them, asks about an unlikely one, then sends them.
const $ = id => document.getElementById(id);

const newToken = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('');
let token = newToken();  // goes with what is typed now: the site saves it once, however often it is sent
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
    let answer = await send(entry);
    if (answer.question) {
        if (!await ask(answer.question)) return false;
        answer = await send({...entry, confirmed: 1});
    }
    if (answer.signed_out) location.assign('/login');
    if (answer.refused) say(answer.refused);
    return answer.saved || false;
}

async function saveAll(entries) {
    if (busy) return;
    say('');
    setBusy(true);
    try {
        for (const entry of entries) {
            entry.token = token + entry.cat_name;
            const text = question(entry.cat_name, entry.weight);
            if (!text) continue;
            if (!await ask(text)) return setBusy(false);  // nothing is saved yet: correct it and save again
            entry.confirmed = 1;
        }
        const saved = [];
        for (const entry of entries) saved.push(await save(entry));
        const done = saved.filter(Boolean);
        if (done.length) return location.assign('/?saved=' + done.join('&saved='));  // stays busy until the new page is there
    } catch (error) {
        say('Not saved: no answer from the site. The number is still here, try again.');
    }
    setBusy(false);
}

$('weigh-form').addEventListener('submit', event => {
    event.preventDefault();
    const entry = Object.fromEntries(new FormData(event.target));
    entry.cat_name = event.submitter.value;
    entry.weight = parseWeight(entry.weight);
    if (entry.weight === null) return say('Type a weight in kg, above 0, like 4.5 or 4,5.');
    saveAll([entry]);
});

// Me, me with a cat: the cats' weights are worked out here. Your own weight is not sent, kept or logged.
function catsFromMe() {  // {cats: [[name, kg], ...]} or {problem}
    const me = $('me').value.trim();
    const withCat = [...document.querySelectorAll('[data-with]')].filter(input => input.value.trim());
    if (!me || !withCat.length) return {problem: 'Type your own weight and at least one with a cat.'};
    const cats = [];
    for (const input of withCat) {
        const alone = parseWeight(me), both = parseWeight(input.value), cat = input.dataset.with;
        if (alone === null || both === null) return {problem: 'Type weights in kg, like 72.4 or 72,4.'};
        const kg = Math.round((both - alone) * 1000) / 1000;
        if (kg <= 0) return {problem: `You with ${cat} must weigh more than you alone.`};
        cats.push([cat, kg]);
    }
    return {cats};
}

const hint = $('me-result').textContent;
$('me-form').addEventListener('input', () => {
    const {cats} = catsFromMe();
    $('me-result').textContent = cats ? cats.map(([cat, kg]) => `${cat} ${kg} kg`).join(', ') : hint;
});

$('me-form').addEventListener('submit', event => {
    event.preventDefault();
    const {cats, problem} = catsFromMe();
    if (problem) return say(problem);
    const now = new Date(), two = n => String(n).padStart(2, '0');
    const date = `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`;
    saveAll(cats.map(([cat_name, weight]) => ({cat_name, weight, date})));
});

// Enter goes to the next number, or closes the keyboard so the Save button is in view; it never saves
document.querySelectorAll('#weigh-form [name=weight], #me-form input').forEach(input => {
    input.addEventListener('input', () => { token = newToken(); });
    input.addEventListener('keydown', event => {
        if (event.key !== 'Enter') return;
        event.preventDefault();
        const label = input.closest('label'), next = label && label.nextElementSibling;
        if (next) next.querySelector('input').focus(); else input.blur();
    });
});

// Back to a page kept as it was when it was left: start it afresh
addEventListener('pageshow', event => { if (event.persisted) location.reload(); });

// "Saved" and "Removed" are shown once: opening the page again later starts clean
if (/[?&](saved|removed)=/.test(location.search)) history.replaceState(null, '', '/');
