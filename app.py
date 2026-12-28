from flask import Flask, jsonify, render_template, request, redirect, url_for, session
import re
import sqlite3
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from dateutil.relativedelta import relativedelta
import json
import plotly
import plotly.graph_objs as go
import os
import uuid

app = Flask(__name__)
app.secret_key = 'your_secret_key_change_this_in_production'  # Change this to a secure key
app.permanent_session_lifetime = timedelta(days=365)  # counted from the last visit, so daily use never signs out

# Create data directory if it doesn't exist
DATA_DIR = os.path.join(os.path.dirname(__file__), 'data')
os.makedirs(DATA_DIR, exist_ok=True)
DB_NAME = os.path.join(DATA_DIR, 'cat_data.db')

# Simple user credentials (in production, use a real database with hashed passwords)
USERS = {
    'moudimash99': 'mashaka99'
}

CATS = ('Simba', 'Nala')
ASK_ABOVE = 0.10  # a weight further than this from the cat's last one is asked about before it is saved

# --- Logic Functions ---
def open_db():
    conn = sqlite3.connect(DB_NAME)
    # One row per weight saved from the page: Undo removes that weight and never another one,
    # and a weight sent twice (a double tap, a lost answer) is saved once
    conn.execute("CREATE TABLE IF NOT EXISTS entry_tokens (token TEXT PRIMARY KEY, weight_id INTEGER)")
    return conn

def parse_weight(text):
    """'4.5' and '4,5' are both 4.5, whatever the phone's language. None if it is not a weight (0, negative, words)."""
    text = (text or '').strip().replace(',', '.')
    if not re.fullmatch(r'[0-9]+\.?[0-9]*|\.[0-9]+', text):
        return None
    return round(float(text), 3) or None

def kg_text(kg):
    return f"{kg:.3f}".rstrip('0').rstrip('.') + ' kg'

def day_text(date_str):
    day = datetime.strptime(date_str[:10], '%Y-%m-%d')
    return f"{day.day} {day:%b %Y}"

def last_weight(conn, cat, date_str='9999'):
    """(kg, date) of the cat's weigh-in before this moment, or the first one after it; None if there is none."""
    return conn.execute("SELECT weight, date_str FROM weights WHERE cat_name = ? AND date_str <= ? "
                        "ORDER BY date_str DESC LIMIT 1", (cat, date_str)).fetchone() \
        or conn.execute("SELECT weight, date_str FROM weights WHERE cat_name = ? ORDER BY date_str LIMIT 1",
                        (cat,)).fetchone()

def question(cat, kg, last):
    """What to ask before saving, or None when the weight is close to the last one. weigh.js asks the same."""
    if not last or (last[0] > 0 and abs(kg / last[0] - 1) <= ASK_ABOVE + 1e-9):
        return None
    return f"Really {kg_text(kg)}? {cat} was {kg_text(last[0])} on {day_text(last[1])}."

def calculate_age_months(current_date, birth_date):
    if current_date < birth_date: return 0.0
    rd = relativedelta(current_date, birth_date)
    full_months = rd.years * 12 + rd.months
    start_of_month = birth_date + pd.DateOffset(months=full_months)
    end_of_month = birth_date + pd.DateOffset(months=full_months + 1)
    days_in_month = (end_of_month - start_of_month).days
    fraction = rd.days / days_in_month if days_in_month > 0 else 0
    return full_months + fraction

def saved_line(conn, token):
    """'Nala 4.6 kg, 20 g less than on 26 Dec 2026' for a weight just saved; None once it is gone."""
    row = conn.execute("SELECT id, cat_name, date_str, weight FROM weights "
                       "WHERE id = (SELECT weight_id FROM entry_tokens WHERE token = ?)", (token,)).fetchone()
    if not row:
        return None
    before = conn.execute("SELECT weight, date_str FROM weights WHERE cat_name = ? AND date_str <= ? AND id != ? "
                          "ORDER BY date_str DESC, id DESC LIMIT 1", (row[1], row[2], row[0])).fetchone()
    text = f"{row[1]} {kg_text(row[3])}"
    if before:
        grams = round((row[3] - before[0]) * 1000)
        size = f"{abs(grams)} g" if abs(grams) < 1000 else kg_text(abs(grams) / 1000)
        text += f", {size} {'more' if grams > 0 else 'less'} than" if grams else ", the same as"
        text += f" on {day_text(before[1])}"
    return text

# Reference Data
MALE_REF = [
    (0.0, 0.08, 0.17), (7/30.44, 0.18, 0.29), (14/30.44, 0.29, 0.43), (21/30.44, 0.42, 0.60),
    (1.0, 0.61, 0.82), (2.0, 0.9, 1.8), (3.0, 1.7, 2.3), (4.0, 2.9, 4.1),
    (5.0, 3.3, 5.4), (6.0, 3.4, 5.9), (7.0, 4.1, 6.3), (8.0, 4.4, 6.8), (9.0, 5.0, 7.3), (10.0, 5.1, 7.7)
]
FEMALE_REF = [
    (0.0, 0.08, 0.15), (7/30.44, 0.15, 0.26), (14/30.44, 0.27, 0.41), (21/30.44, 0.41, 0.55),
    (1.0, 0.55, 0.74), (2.0, 0.9, 1.4), (3.0, 1.4, 2.3), (4.0, 2.5, 3.6),
    (5.0, 2.7, 4.2), (6.0, 3.1, 4.5), (7.0, 3.3, 4.5), (8.0, 3.7, 5.0), (9.0, 4.1, 5.4), (10.0, 4.0, 5.4)
]

def create_interactive_plot(df, cat_name, ref_data, birth_date):
    """Generates a Plotly JSON graph object"""
    
    # 1. Filter Data
    cat_df = df[df['cat_name'] == cat_name].sort_values('date')
    
    # 2. Determine View Limits (Global Min/Max + 7 days)
    min_date = df['date'].min()
    max_date = df['date'].max()
    start_view = calculate_age_months(min_date - timedelta(days=7), birth_date)
    end_view = calculate_age_months(max_date + timedelta(days=7), birth_date)

    # 3. Create Reference Band (Interpolation)
    ref_months = [x[0] for x in ref_data]
    ref_min = [x[1] for x in ref_data]
    ref_max = [x[2] for x in ref_data]
    
    max_interp_x = max(end_view, max(ref_months))
    interp_months = np.linspace(0, max_interp_x, 300)
    interp_min = np.interp(interp_months, ref_months, ref_min)
    interp_max = np.interp(interp_months, ref_months, ref_max)

    # 4. Build Plotly Figure
    fig = go.Figure()

    # Reference Band (Upper and Lower bound trick)
    # We plot the lower bound (invisible) and then fill the upper bound down to it
    fig.add_trace(go.Scatter(
        x=interp_months, y=interp_min,
        mode='lines', line=dict(width=0),
        showlegend=False, hoverinfo='skip',
        name='Lower Bound'
    ))
    fig.add_trace(go.Scatter(
        x=interp_months, y=interp_max,
        mode='lines', line=dict(width=0),
        fill='tonexty', # Fills down to the previous trace
        fillcolor='rgba(173, 216, 230, 0.4)', # Light blue, transparent
        name='Reference Range',
        hoverinfo='skip'
    ))

    # Cat Data Line
    if not cat_df.empty:
        # Create custom hover text
        hover_text = [
            f"Date: {d.strftime('%Y-%m-%d')}<br>Age: {m:.2f} months<br>Weight: {w}kg"
            for d, m, w in zip(cat_df['date'], cat_df['age_months'], cat_df['weight'])
        ]
        
        fig.add_trace(go.Scatter(
            x=cat_df['age_months'], 
            y=cat_df['weight'],
            mode='lines+markers',
            name=cat_name,
            marker=dict(size=8, color='green'),
            line=dict(color='green', width=2),
            text=hover_text,
            hoverinfo='text'
        ))

    # Layout Settings
    fig.update_layout(
        title=f"{cat_name} Growth Chart",
        xaxis_title="Age (Months)",
        yaxis_title="Weight (kg)",
        xaxis=dict(range=[start_view, end_view], fixedrange=False), # fixedrange=False allows zoom
        yaxis=dict(fixedrange=False),
        hovermode="closest",
        template="simple_white",
        margin=dict(l=40, r=40, t=40, b=40),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
    )

    # Convert to JSON for HTML
    return json.dumps(fig, cls=plotly.utils.PlotlyJSONEncoder)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        if username in USERS and USERS[username] == password:
            session['user'] = username
            session.permanent = True  # stay signed in after the browser is closed
            return redirect(url_for('index'))
        else:
            return render_template('login.html', error='Invalid username or password')
    
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.pop('user', None)
    return redirect(url_for('login'))

@app.route('/')
def index():
    # Check if user is logged in
    if 'user' not in session:
        return redirect(url_for('login'))
    
    # Get duration from query parameters (default to 2 months)
    duration_months = float(request.args.get('duration', 2.0))
    
    today = datetime.today()
    start_date = today - timedelta(days=duration_months * 30)  # Approximate: 1 month = 30 days
    
    conn = open_db()
    # Weights saved a moment ago, each with its Undo
    saved = [(token, line) for token in request.args.getlist('saved') if (line := saved_line(conn, token))]
    try:
        df = pd.read_sql_query("SELECT * FROM weights ORDER BY date_str DESC", conn)
        # Only for the question asked before saving: the cat's last weight and its day
        last = {cat: (row[0], day_text(row[1])) for cat in CATS if (row := last_weight(conn, cat))}
    except:
        df = pd.DataFrame()
        last = {}
    finally:
        conn.close()
    
    simba_json = None
    nala_json = None
    table_data = []

    if not df.empty:
        # Filter by duration
        df['date'] = pd.to_datetime(df['date_str'])
        df_filtered = df[df['date'] >= start_date]
        
        birth_date = pd.Timestamp("2025-08-30")
        df_filtered['age_months'] = df_filtered['date'].apply(lambda x: calculate_age_months(x, birth_date))
        
        if not df_filtered.empty:
            # Generate two separate interactive plots
            simba_json = create_interactive_plot(df_filtered, "Simba", MALE_REF, birth_date)
            nala_json = create_interactive_plot(df_filtered, "Nala", FEMALE_REF, birth_date)
            
            # Pass raw data to template for custom rendering (ordered by most recent)
            table_data = df_filtered.sort_values('date_str', ascending=False)[['id', 'cat_name', 'date_str', 'weight']].values.tolist()

    # Pass today's date for the input field default
    today_str = datetime.today().strftime('%Y-%m-%d')

    return render_template('index.html', 
                           simba_plot=simba_json, 
                           nala_plot=nala_json, 
                           table_data=table_data,
                           today=today_str,
                           username=session['user'],
                           cats=CATS,
                           saved=saved,
                           removed=request.args.get('removed'),
                           last=last,
                           ask_above=ASK_ABOVE,
                           duration=duration_months)

@app.route('/add', methods=['POST'])
def add_entry():
    # The page's script asks for JSON; a plain form post gets a page or a line of text
    from_script = request.accept_mimetypes.best == 'application/json'
    if 'user' not in session:
        return (jsonify(signed_out=True), 401) if from_script else redirect(url_for('login'))

    def not_saved(status, **why):
        return (jsonify(why), status) if from_script else ('Not saved. ' + ' '.join(why.values()), status)

    cat = request.form.get('cat_name')
    if cat not in CATS:
        return not_saved(400, refused='Choose a cat.')
    weight = parse_weight(request.form.get('weight'))
    if weight is None:
        return not_saved(400, refused='Type a weight in kg, above 0, like 4.5 or 4,5.')

    # Logic: If time is provided by user, use it. Otherwise default to current time
    time = request.form.get('time') or datetime.now().strftime('%H:%M')
    date_str = f"{request.form.get('date')} {time}"
    try:
        date_str = datetime.strptime(date_str, '%Y-%m-%d %H:%M').strftime('%Y-%m-%d %H:%M')
    except ValueError:
        return not_saved(400, refused='That date or time cannot be read.')

    token = request.form.get('token') or uuid.uuid4().hex

    def done():
        return jsonify(saved=token) if from_script else redirect(url_for('index', saved=token))

    conn = open_db()
    try:
        if conn.execute("SELECT 1 FROM entry_tokens WHERE token = ?", (token,)).fetchone():
            return done()
        ask = question(cat, weight, last_weight(conn, cat, date_str))
        if ask and not request.form.get('confirmed'):
            return not_saved(409, question=ask)
        with conn:
            row = conn.execute("INSERT INTO weights (cat_name, date_str, weight) VALUES (?, ?, ?)", (cat, date_str, weight))
            conn.execute("INSERT INTO entry_tokens VALUES (?, ?)", (token, row.lastrowid))
    except sqlite3.IntegrityError:
        pass  # the same weight arrived twice at the same moment: the other one is saved, this one is rolled back
    finally:
        conn.close()
    return done()

@app.route('/undo', methods=['POST'])
def undo_entry():
    if 'user' not in session:
        return redirect(url_for('login'))
    token = request.form.get('token')
    conn = open_db()
    try:
        row = conn.execute("SELECT id, cat_name, weight FROM weights WHERE id = "
                           "(SELECT weight_id FROM entry_tokens WHERE token = ?)", (token,)).fetchone()
        if row:
            remove_weight(conn, row[0])
    finally:
        conn.close()
    return redirect(url_for('index', removed=f"{row[1]} {kg_text(row[2])}" if row else None))

def remove_weight(conn, weight_id):
    with conn:
        conn.execute("DELETE FROM weights WHERE id = ?", (weight_id,))
        # The number can be given to a later weight, so the token lets go of it
        conn.execute("UPDATE entry_tokens SET weight_id = NULL WHERE weight_id = ?", (weight_id,))

@app.route('/delete/<int:entry_id>', methods=['POST'])
def delete_entry(entry_id):
    if 'user' not in session:
        return redirect(url_for('login'))
    
    conn = open_db()
    try:
        remove_weight(conn, entry_id)
    finally:
        conn.close()
    return redirect(url_for('index'))

if __name__ == '__main__':
    app.run(debug=True, port=5000)