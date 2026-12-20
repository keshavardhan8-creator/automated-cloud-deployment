
from flask import Flask, request, jsonify
import requests
import sqlite3
import time
import os
import secrets
import smtplib
from email.message import EmailMessage
from apscheduler.schedulers.background import BackgroundScheduler

app = Flask(__name__)

DATABASE = "/app/data/monitoring.db"
os.makedirs(os.path.dirname(DATABASE), exist_ok=True)


def get_db():
    return sqlite3.connect(DATABASE, timeout=30)


def init_db():
    conn = get_db()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS websites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT UNIQUE NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL,
            status TEXT NOT NULL,
            response_time REAL,
            checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL,
            alert_type TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.commit()
    conn.close()


def send_email(subject, body):
    recipient = os.getenv("ALERT_EMAIL")
    resend_key = os.getenv("RESEND_API_KEY")
    resend_from = os.getenv(
        "RESEND_FROM_EMAIL",
        "onboarding@resend.dev"
    )

    print("EMAIL: Starting alert delivery.", flush=True)

    if not recipient:
        print("EMAIL ERROR: ALERT_EMAIL is missing.", flush=True)
        return False

    # Cloud email delivery using HTTPS
    if resend_key:
        try:
            print("EMAIL: Sending through Resend HTTPS API.", flush=True)

            response = requests.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {resend_key}",
                    "Content-Type": "application/json"
                },
                json={
                    "from": resend_from,
                    "to": [recipient],
                    "subject": subject,
                    "text": body
                },
                timeout=20
            )

            if response.status_code in (200, 201):
                print("EMAIL SUCCESS: Resend accepted the email.",
                      flush=True)
                return True

            print(
                "EMAIL ERROR: Resend response:",
                response.status_code,
                response.text,
                flush=True
            )
            return False

        except Exception as error:
            print(
                "EMAIL ERROR:",
                type(error).__name__,
                str(error),
                flush=True
            )
            return False

    # Gmail SMTP fallback for local testing
    gmail = os.getenv("GMAIL_ADDRESS")
    password = os.getenv("GMAIL_APP_PASSWORD")

    if not gmail or not password:
        print(
            "EMAIL ERROR: Configure RESEND_API_KEY for cloud email.",
            flush=True
        )
        return False

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = gmail
    message["To"] = recipient
    message.set_content(body)

    try:
        print("EMAIL: Trying Gmail SMTP port 465.", flush=True)

        with smtplib.SMTP_SSL(
            "smtp.gmail.com",
            465,
            timeout=20
        ) as server:
            server.login(gmail, password)
            server.send_message(message)

        print("EMAIL SUCCESS: Gmail sent the alert.", flush=True)
        return True

    except Exception as error:
        print(
            "EMAIL ERROR:",
            type(error).__name__,
            str(error),
            flush=True
        )
        return False


def check_website(url):
    start_time = time.time()

    try:
        response = requests.get(
            url,
            timeout=10,
            allow_redirects=True
        )

        response_time = round(
            (time.time() - start_time) * 1000, 2
        )

        status = (
            "Online" if response.status_code < 400 else "Offline"
        )

    except requests.RequestException:
        response_time = round(
            (time.time() - start_time) * 1000, 2
        )
        status = "Offline"

    conn = get_db()

    previous = conn.execute("""
        SELECT status
        FROM history
        WHERE url = ?
        ORDER BY id DESC
        LIMIT 1
    """, (url,)).fetchone()

    conn.execute("""
        INSERT INTO history (url, status, response_time)
        VALUES (?, ?, ?)
    """, (url, status, response_time))

    conn.commit()
    conn.close()

    if status == "Offline":
        if previous is None or previous[0] != "Offline":
            alert_message = f"Website became unavailable: {url}"
            alert_conn = get_db()
            alert_conn.execute(
                "INSERT INTO alerts (url, alert_type, message) VALUES (?, ?, ?)",
                (url, "DOWN", alert_message)
            )
            alert_conn.commit()
            alert_conn.close()

            send_email(
                "Website DOWN Alert",
                f"Your monitored website is offline:\n\n{url}"
            )

    elif status == "Online":
        if previous is not None and previous[0] == "Offline":
            alert_message = f"Website recovered and is responding: {url}"
            alert_conn = get_db()
            alert_conn.execute(
                "INSERT INTO alerts (url, alert_type, message) VALUES (?, ?, ?)",
                (url, "RECOVERED", alert_message)
            )
            alert_conn.commit()
            alert_conn.close()

            send_email(
                "Website RECOVERED",
                f"Your monitored website is back online:\n\n{url}"
            )

    return {
        "website": url,
        "status": status,
        "response_time": response_time
    }


def automatic_monitoring():
    conn = get_db()

    websites = conn.execute(
        "SELECT url FROM websites"
    ).fetchall()

    conn.close()

    for website in websites:
        try:
            check_website(website[0])
        except Exception as error:
            print(
                "MONITORING ERROR:",
                str(error),
                flush=True
            )


@app.route("/")
def home():
    return """
    <h1>Automated Cloud Deployment and Monitoring System</h1>
    <p>Application is running successfully.</p>
    <a href="/dashboard">Open Dashboard</a><br><br>
    <a href="/monitor">Add Website</a><br><br>
    <a href="/history">Monitoring History</a>
    """


@app.route("/health")
def health():
    return jsonify({
        "status": "healthy",
        "message": "Application is running"
    })


@app.route("/monitor", methods=["GET", "POST"])
def monitor():
    if request.method == "POST":
        url = request.form.get("url", "").strip()

        if not url:
            return "Please enter a website URL.", 400

        if not url.startswith(("http://", "https://")):
            url = "https://" + url

        conn = get_db()

        try:
            conn.execute(
                "INSERT OR IGNORE INTO websites (url) VALUES (?)",
                (url,)
            )
            conn.commit()
        finally:
            conn.close()

        result = check_website(url)
        return jsonify(result)

    return """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Add Website</title>
    </head>
    <body>
        <h1>Add Website for Monitoring</h1>
        <form method="POST">
            <input type="text" name="url"
                   placeholder="https://example.com" required>
            <button type="submit">Monitor Website</button>
        </form>
        <br>
        <a href="/dashboard">Dashboard</a>
    </body>
    </html>
    """


@app.route("/history")
def history():
    conn = get_db()

    records = conn.execute("""
        SELECT url, status, response_time, checked_at
        FROM history
        ORDER BY id DESC
        LIMIT 50
    """).fetchall()

    conn.close()

    rows = ""

    for record in records:
        rows += f"""
        <tr>
            <td>{record[0]}</td>
            <td>{record[1]}</td>
            <td>{record[2]} ms</td>
            <td>{record[3]}</td>
        </tr>
        """

    return f"""
    <h1>Website Monitoring History</h1>
    <table border="1" cellpadding="10">
        <tr>
            <th>Website</th>
            <th>Status</th>
            <th>Response Time</th>
            <th>Checked At</th>
        </tr>
        {rows}
    </table>
    <br>
    <a href="/dashboard">Back to Dashboard</a>
    """



@app.route("/alerts")
def alerts():
    from html import escape

    search_text = request.args.get("q", "").strip()
    event_filter = request.args.get("type", "ALL").upper()
    if event_filter not in ("ALL", "DOWN", "RECOVERED"):
        event_filter = "ALL"

    conn = get_db()
    total_alerts = conn.execute(
        "SELECT COUNT(*) FROM alerts"
    ).fetchone()[0]
    down_count = conn.execute(
        "SELECT COUNT(*) FROM alerts WHERE alert_type = 'DOWN'"
    ).fetchone()[0]
    recovered_count = conn.execute(
        "SELECT COUNT(*) FROM alerts WHERE alert_type = 'RECOVERED'"
    ).fetchone()[0]

    conditions = []
    params = []
    if event_filter in ("DOWN", "RECOVERED"):
        conditions.append("alert_type = ?")
        params.append(event_filter)
    if search_text:
        conditions.append("(url LIKE ? OR message LIKE ?)")
        params.extend([f"%{search_text}%", f"%{search_text}%"])

    where_sql = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    records = conn.execute(f"""
        SELECT url, alert_type, message, created_at
        FROM alerts
        {where_sql}
        ORDER BY id DESC
        LIMIT 200
    """, params).fetchall()
    conn.close()

    rows = ""
    for url, alert_type, message, created_at in records:
        safe_url = escape(str(url))
        safe_message = escape(str(message))
        safe_time = escape(str(created_at or ""))
        css_class = "down" if alert_type == "DOWN" else "recovered"
        label = "WEBSITE DOWN" if alert_type == "DOWN" else "RECOVERED"
        rows += f"""
        <tr>
            <td><span class="pill {css_class}">{label}</span></td>
            <td class="url">{safe_url}</td>
            <td>{safe_message}</td>
            <td class="time">{safe_time}</td>
        </tr>
        """

    if not rows:
        rows = """
        <tr><td colspan="4" class="empty">
            No matching alerts found. Try changing the event filter or search text.
        </td></tr>
        """

    safe_search = escape(search_text, quote=True)
    all_selected = "selected" if event_filter == "ALL" else ""
    down_selected = "selected" if event_filter == "DOWN" else ""
    recovered_selected = "selected" if event_filter == "RECOVERED" else ""

    return f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
      <meta charset="UTF-8">
      <meta name="viewport" content="width=device-width, initial-scale=1.0">
      <title>NEXUS | Alert History</title>
      <style>
        * {{ box-sizing: border-box; }}
        body {{ margin: 0; background: #080d19; color: #eef4ff;
                font-family: Inter, system-ui, -apple-system, "Segoe UI", sans-serif; }}
        .wrap {{ max-width: 1180px; margin: 0 auto; padding: 34px 22px 50px; }}
        .top {{ display:flex; justify-content:space-between; align-items:center;
                gap:16px; flex-wrap:wrap; margin-bottom:26px; }}
        .eyebrow {{ color:#8b9cff; font-size:10px; letter-spacing:1.8px;
                    font-weight:800; text-transform:uppercase; }}
        h1 {{ margin:8px 0 5px; font-size:30px; }}
        .sub {{ color:#91a1b9; font-size:13px; }}
        .actions {{ display:flex; gap:9px; flex-wrap:wrap; }}
        a {{ text-decoration:none; }}
        .btn {{ display:inline-block; padding:11px 15px; border-radius:9px;
                color:#eef4ff; background:#17243b; border:1px solid #2a3a54;
                font-size:12px; font-weight:700; }}
        .btn.primary {{ color:#071323; border:0;
                        background:linear-gradient(135deg,#9aa8ff,#61e1cc); }}
        .stats {{ display:grid; grid-template-columns:repeat(3,minmax(0,1fr));
                  gap:14px; margin-bottom:18px; }}
        .stat, .panel {{ background:linear-gradient(145deg,#142139,#101a2d);
                         border:1px solid #2a3a54; border-radius:14px; }}
        .stat {{ padding:19px; }}
        .stat-label {{ color:#91a1b9; font-size:12px; }}
        .stat-value {{ font-size:28px; font-weight:800; margin-top:9px; }}
        .panel {{ overflow:hidden; }}
        .panel-head {{ padding:20px; border-bottom:1px solid #223149; }}
        .panel-title {{ font-size:14px; font-weight:750; }}
        .panel-sub {{ color:#91a1b9; font-size:11px; margin-top:5px; }}
        .filters {{ display:flex; gap:10px; flex-wrap:wrap; margin-top:16px; }}
        .filters input, .filters select {{ min-height:40px; border-radius:8px;
          border:1px solid #30415d; background:#0c1729; color:#eef4ff;
          padding:0 12px; font-size:12px; }}
        .filters input {{ flex:1; min-width:190px; }}
        .filters select {{ min-width:145px; }}
        .filters button {{ border:0; border-radius:8px; padding:0 16px;
          min-height:40px; color:#071323; font-weight:800; cursor:pointer;
          background:linear-gradient(135deg,#9aa8ff,#61e1cc); }}
        .clear {{ color:#aab8ce; font-size:12px; align-self:center; padding:0 5px; }}
        .table-wrap {{ overflow-x:auto; }}
        table {{ width:100%; border-collapse:collapse; min-width:720px; }}
        th {{ text-align:left; color:#7f91aa; background:#111d30;
              font-size:10px; letter-spacing:1px; text-transform:uppercase;
              padding:14px 17px; }}
        td {{ padding:15px 17px; border-top:1px solid #223149;
              font-size:12px; vertical-align:top; }}
        .pill {{ display:inline-block; border-radius:20px; padding:6px 9px;
                 font-size:9px; font-weight:850; white-space:nowrap; }}
        .down {{ color:#ff718b; background:#402331; }}
        .recovered {{ color:#39d6a3; background:#123a36; }}
        .url {{ overflow-wrap:anywhere; font-weight:650; }}
        .time {{ color:#91a1b9; white-space:nowrap; }}
        .empty {{ color:#91a1b9; text-align:center; padding:34px; line-height:1.6; }}
        .note {{ color:#71829b; font-size:11px; line-height:1.6; margin-top:15px; }}
        @media(max-width:650px) {{
          .stats {{ grid-template-columns:1fr; }}
          .wrap {{ padding:24px 13px; }}
          h1 {{ font-size:25px; }}
        }}
      </style>
    </head>
    <body>
      <main class="wrap">
        <header class="top">
          <div>
            <div class="eyebrow">OBSERVABILITY / EVENTS</div>
            <h1>Alert history</h1>
            <div class="sub">Search and filter website outages and recovery events.</div>
          </div>
          <div class="actions">
            <a class="btn" href="/dashboard">← Dashboard</a>
            <a class="btn primary" href="/monitor">＋ Add website</a>
          </div>
        </header>

        <section class="stats">
          <div class="stat"><div class="stat-label">Total alerts</div>
            <div class="stat-value">{total_alerts}</div></div>
          <div class="stat"><div class="stat-label">Website down events</div>
            <div class="stat-value" style="color:#ff718b">{down_count}</div></div>
          <div class="stat"><div class="stat-label">Recovery events</div>
            <div class="stat-value" style="color:#39d6a3">{recovered_count}</div></div>
        </section>

        <section class="panel">
          <div class="panel-head">
            <div class="panel-title">Recent alerts</div>
            <div class="panel-sub">Showing up to 200 matching alerts, newest first.</div>
            <form class="filters" method="get" action="/alerts">
              <input type="search" name="q" value="{safe_search}"
                     placeholder="Search website or alert details">
              <select name="type" aria-label="Filter alert type">
                <option value="ALL" {all_selected}>All events</option>
                <option value="DOWN" {down_selected}>Website down</option>
                <option value="RECOVERED" {recovered_selected}>Recovered</option>
              </select>
              <button type="submit">Apply filters</button>
              <a class="clear" href="/alerts">Clear</a>
            </form>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>Event</th><th>Website</th><th>Details</th><th>Date and time</th></tr></thead>
              <tbody>{rows}</tbody>
            </table>
          </div>
        </section>
        <p class="note">An alert is recorded when a monitored website changes status. Routine checks that remain Online or remain Offline are not added to this list.</p>
      </main>
    </body>
    </html>
    """



@app.route("/dashboard")
def dashboard():
    conn = get_db()

    total = conn.execute(
        "SELECT COUNT(*) FROM websites"
    ).fetchone()[0]

    records = conn.execute("""
        SELECT h.url, h.status, h.response_time, h.checked_at
        FROM history h
        INNER JOIN (
            SELECT url, MAX(id) AS latest_id
            FROM history
            GROUP BY url
        ) latest ON h.id = latest.latest_id
        ORDER BY h.url
    """).fetchall()

    # Recent response-time readings for the chart.
    chart_records = conn.execute("""
        SELECT url, response_time, checked_at
        FROM history
        WHERE checked_at >= datetime('now', '-24 hours')
        ORDER BY id DESC
        LIMIT 120
    """).fetchall()

    # Summary statistics from real checks recorded in the last 24 hours.
    daily_stats = conn.execute("""
        SELECT
            COUNT(*) AS total_checks,
            SUM(CASE WHEN status = 'Online' THEN 1 ELSE 0 END) AS successful_checks,
            AVG(response_time) AS average_response,
            MIN(response_time) AS fastest_response,
            MAX(response_time) AS slowest_response
        FROM history
        WHERE checked_at >= datetime('now', '-24 hours')
    """).fetchone()

    # Recent status events for the alert panel.
    recent_events = conn.execute("""
        SELECT url, status, response_time, checked_at
        FROM history
        ORDER BY id DESC
        LIMIT 8
    """).fetchall()

    conn.close()

    online = sum(1 for r in records if r[1] == "Online")
    offline = sum(1 for r in records if r[1] == "Offline")
    checked = len(records)
    uptime = round((online / checked) * 100, 1) if checked else 0
    average_response = (
        round(daily_stats[2], 1) if daily_stats and daily_stats[2] is not None else 0
    )
    fastest_response = (
        round(daily_stats[3], 1) if daily_stats and daily_stats[3] is not None else 0
    )
    slowest_response = (
        round(daily_stats[4], 1) if daily_stats and daily_stats[4] is not None else 0
    )
    checks_24h = daily_stats[0] or 0 if daily_stats else 0
    successful_24h = daily_stats[1] or 0 if daily_stats else 0
    availability_24h = (
        round((successful_24h / checks_24h) * 100, 1) if checks_24h else 0
    )

    rows = ""
    for record in records:
        status_class = "online" if record[1] == "Online" else "offline"
        response_value = f"{record[2]:.1f} ms" if record[2] is not None else "—"
        checked_at = record[3] or "Not available"
        rows += f"""
        <tr>
            <td class="website-cell">
                <span class="site-dot {status_class}"></span>
                <span>{record[0]}</span>
            </td>
            <td><span class="status-pill {status_class}">{record[1]}</span></td>
            <td class="number-cell">{response_value}</td>
            <td class="muted">{checked_at}</td>
        </tr>
        """

    if not rows:
        rows = """
        <tr><td colspan="4" class="empty-state">
            No websites monitored yet. Choose “Add website” to get started.
        </td></tr>
        """

    labels = [
        (r[2] or "")[11:19] if len(r[2] or "") >= 19 else (r[2] or "")
        for r in reversed(chart_records)
    ]
    response_values = [
        round(r[1] or 0, 1) for r in reversed(chart_records)
    ]

    import json
    chart_labels_json = json.dumps(labels)
    response_values_json = json.dumps(response_values)

    event_rows = ""
    for event in recent_events:
        event_class = "online" if event[1] == "Online" else "offline"
        event_rows += f"""
        <div class="event-row">
            <span class="event-icon {event_class}">{'✓' if event[1] == 'Online' else '!'}</span>
            <div class="event-copy">
                <strong>{event[0]}</strong>
                <span>{'Website is online' if event[1] == 'Online' else 'Website is offline'}</span>
            </div>
            <span class="event-time">{event[3] or ''}</span>
        </div>
        """

    if not event_rows:
        event_rows = '<div class="empty-state">No monitoring events yet.</div>'

    return f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>NEXUS | Website Observability</title>
        <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
        <style>
            :root {{
                --bg: #080d19;
                --panel: #101a2b;
                --panel2: #17243b;
                --border: #2a3a54;
                --text: #eef4ff;
                --muted: #91a1b9;
                --blue: #8b9cff;
                --cyan: #55d9c7;
                --green: #39d6a3;
                --red: #ff718b;
                --purple: #b49aff;
            }}
            * {{ box-sizing: border-box; }}
            body {{
                margin: 0;
                background: var(--bg);
                color: var(--text);
                font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            }}
            .app {{ min-height: 100vh; display: flex; }}
            .sidebar {{
                width: 238px; flex-shrink: 0; padding: 28px 18px;
                background: #0e1728; border-right: 1px solid var(--border);
            }}
            .brand {{ display: flex; align-items: center; gap: 11px; padding: 0 10px 34px; }}
            .brand-mark {{
                width: 38px; height: 38px; border-radius: 12px;
                display: grid; place-items: center; color: #081323;
                font-weight: 900; background: linear-gradient(135deg, #8b9cff, #55d9c7);
            }}
            .brand-name {{ font-size: 16px; font-weight: 750; letter-spacing: .2px; }}
            .brand-sub {{ color: var(--muted); font-size: 11px; margin-top: 3px; }}
            .nav-label {{ color: #667892; font-size: 10px; letter-spacing: 1.5px; font-weight: 800; padding: 0 12px 12px; }}
            .nav a {{
                display: flex; align-items: center; gap: 12px; color: #a9b8ce;
                text-decoration: none; padding: 12px 13px; margin: 4px 0;
                border-radius: 10px; font-size: 13px; font-weight: 600;
            }}
            .nav a.active, .nav a:hover {{ color: #fff; background: #1b2b46; }}
            .nav a.active {{ box-shadow: inset 3px 0 var(--blue); }}
            .nav-icon {{ width: 18px; text-align: center; color: var(--blue); }}
            .sidebar-note {{
                margin: 38px 5px 0; padding: 14px; border: 1px solid var(--border);
                border-radius: 12px; background: #111d31; color: var(--muted);
                font-size: 11px; line-height: 1.6;
            }}
            .sidebar-note strong {{ display: block; color: var(--text); margin-bottom: 4px; }}
            .main {{ flex: 1; min-width: 0; padding: 30px 36px 42px; max-width: 1600px; }}
            .topbar {{ display: flex; align-items: center; justify-content: space-between; gap: 18px; margin-bottom: 30px; }}
            .eyebrow {{ color: var(--blue); text-transform: uppercase; font-size: 10px; font-weight: 800; letter-spacing: 1.8px; }}
            h1 {{ margin: 7px 0 5px; font-size: clamp(24px, 3vw, 31px); letter-spacing: -.8px; }}
            .subtitle {{ color: var(--muted); font-size: 13px; }}
            .top-actions {{ display: flex; align-items: center; gap: 10px; }}
            .live-indicator {{
                display: inline-flex; align-items: center; gap: 8px;
                color: #9fb2ca; font-size: 11px; font-weight: 700;
                padding: 9px 11px; border: 1px solid var(--border);
                border-radius: 9px; background: rgba(18,30,49,.75);
            }}
            .live-indicator::before {{
                content: ""; width: 7px; height: 7px; border-radius: 50%;
                background: var(--green); box-shadow: 0 0 12px var(--green);
            }}
            .card, .panel {{
                backdrop-filter: blur(12px);
            }}
            .metric {{
                position: relative; overflow: hidden;
            }}
            .metric::after {{
                content: ""; position: absolute; right: -28px; bottom: -42px;
                width: 105px; height: 105px; border-radius: 50%;
                background: radial-gradient(circle, rgba(139,156,255,.12), transparent 70%);
                pointer-events: none;
            }}
            .panel-title {{ letter-spacing: -.15px; }}
            tbody tr:hover {{ background: rgba(139,156,255,.045); }}
            .button {{ transition: transform .18s ease, border-color .18s ease, background .18s ease; }}
            .button:hover {{ transform: translateY(-1px); border-color: #60749a; }}
            .button.primary:hover {{ filter: brightness(1.08); }}
            @media (prefers-reduced-motion: no-preference) {{
                .metric {{ animation: rise-in .45s ease both; }}
                .metric:nth-child(2) {{ animation-delay: .05s; }}
                .metric:nth-child(3) {{ animation-delay: .1s; }}
                .metric:nth-child(4) {{ animation-delay: .15s; }}
                @keyframes rise-in {{
                    from {{ opacity: 0; transform: translateY(7px); }}
                    to {{ opacity: 1; transform: translateY(0); }}
                }}
            }}
            .button {{
                display: inline-flex; align-items: center; justify-content: center;
                text-decoration: none; border-radius: 10px; padding: 11px 15px;
                font-size: 12px; font-weight: 750; border: 1px solid var(--border);
                color: var(--text); background: var(--panel2);
            }}
            .button.primary {{ color: #071323; background: linear-gradient(135deg, #9aa8ff, #61e1cc); border: 0; }}
            .grid-cards {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 15px; margin-bottom: 18px; }}
            .card, .panel {{
                background: linear-gradient(145deg, #142139, #101a2d);
                border: 1px solid var(--border); border-radius: 15px;
                box-shadow: 0 12px 32px rgba(0,0,0,.12);
            }}
            .metric {{ padding: 19px 20px; min-height: 132px; }}
            .metric-head {{ display: flex; justify-content: space-between; align-items: center; color: var(--muted); font-size: 12px; font-weight: 650; }}
            .metric-icon {{ width: 32px; height: 32px; display: grid; place-items: center; border-radius: 9px; background: #202f4c; color: var(--blue); font-size: 15px; }}
            .metric-value {{ font-size: 30px; font-weight: 800; margin-top: 13px; letter-spacing: -.8px; }}
            .metric-foot {{ color: var(--muted); font-size: 11px; margin-top: 4px; }}
            .green-text {{ color: var(--green); }} .red-text {{ color: var(--red); }}
            .content-grid {{ display: grid; grid-template-columns: minmax(0, 1.65fr) minmax(260px, .9fr); gap: 17px; margin-bottom: 17px; }}
            .panel {{ padding: 20px; min-width: 0; }}
            .panel-head {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin-bottom: 17px; }}
            .panel-title {{ font-size: 14px; font-weight: 750; }}
            .panel-sub {{ color: var(--muted); font-size: 11px; margin-top: 5px; }}
            .tag {{ color: #9ec6ff; background: #28345b; padding: 6px 9px; border-radius: 7px; font-size: 10px; font-weight: 750; }}
            .chart-wrap {{ height: 220px; position: relative; }}
            .status-layout {{ display: flex; align-items: center; gap: 20px; min-height: 220px; }}
            .donut-wrap {{ width: 55%; max-width: 190px; height: 190px; }}
            .legend {{ flex: 1; display: grid; gap: 15px; }}
            .legend-item {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; color: var(--muted); font-size: 11px; }}
            .legend-name {{ display: flex; align-items: center; gap: 8px; }}
            .legend-dot {{ width: 8px; height: 8px; border-radius: 50%; }}
            .legend strong {{ color: var(--text); font-size: 14px; }}
            .table-panel {{ padding: 0; overflow: hidden; }}
            .table-panel .panel-head {{ padding: 20px 20px 0; }}
            table {{ width: 100%; border-collapse: collapse; }}
            th {{ color: #7f91aa; text-align: left; font-size: 10px; text-transform: uppercase; letter-spacing: 1px; padding: 13px 20px; background: #111d30; }}
            td {{ border-top: 1px solid #223149; padding: 15px 20px; font-size: 12px; }}
            .website-cell {{ display: flex; align-items: center; gap: 10px; font-weight: 650; overflow-wrap: anywhere; }}
            .site-dot {{ width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; }}
            .site-dot.online {{ background: var(--green); box-shadow: 0 0 10px #39d6a388; }}
            .site-dot.offline {{ background: var(--red); box-shadow: 0 0 10px #ff718b88; }}
            .status-pill {{ border-radius: 20px; padding: 5px 9px; font-size: 10px; font-weight: 800; }}
            .status-pill.online {{ color: var(--green); background: #123a36; }}
            .status-pill.offline {{ color: var(--red); background: #402331; }}
            .number-cell {{ font-variant-numeric: tabular-nums; }}
            .muted {{ color: var(--muted); }}
            .empty-state {{ color: var(--muted); text-align: center; padding: 25px; }}
            .events {{ display: grid; gap: 0; }}
            .event-row {{ display: flex; align-items: center; gap: 11px; padding: 12px 0; border-bottom: 1px solid #223149; min-width: 0; }}
            .event-row:last-child {{ border-bottom: 0; }}
            .event-icon {{ width: 27px; height: 27px; border-radius: 8px; display: grid; place-items: center; font-weight: 900; flex-shrink: 0; }}
            .event-icon.online {{ color: var(--green); background: #123a36; }}
            .event-icon.offline {{ color: var(--red); background: #402331; }}
            .event-copy {{ min-width: 0; flex: 1; display: grid; gap: 3px; }}
            .event-copy strong {{ font-size: 11px; overflow-wrap: anywhere; }}
            .event-copy span, .event-time {{ color: var(--muted); font-size: 10px; }}
            .event-time {{ white-space: nowrap; }}
            .footer-note {{ color: #64758e; font-size: 10px; margin-top: 18px; text-align: center; }}
            @media (max-width: 1050px) {{
                .grid-cards {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
                .content-grid {{ grid-template-columns: 1fr; }}
            }}
            @media (max-width: 720px) {{
                .sidebar {{ width: 64px; padding: 20px 8px; }}
                .brand {{ padding: 0 4px 28px; }}
                .brand-name, .brand-sub, .nav-label, .nav-text, .sidebar-note {{ display: none; }}
                .brand-mark {{ width: 42px; height: 42px; }}
                .nav a {{ justify-content: center; padding: 13px 5px; }}
                .main {{ padding: 22px 14px; }}
                .topbar {{ align-items: flex-start; flex-direction: column; }}
                .top-actions {{ width: 100%; }}
                .button {{ flex: 1; }}
                .grid-cards {{ gap: 10px; }}
                .metric {{ padding: 14px; min-height: 115px; }}
                .metric-value {{ font-size: 25px; }}
                .panel {{ padding: 15px; }}
                .table-panel {{ overflow-x: auto; }}
                table {{ min-width: 620px; }}
                .status-layout {{ flex-direction: column; }}
                .donut-wrap {{ width: 180px; }}
            }}
            /* Extra small-screen layout and touch-friendly controls */
            @media (max-width: 480px) {{
                .sidebar {{ width: 54px; padding: 15px 5px; }}
                .brand {{ padding: 0 1px 22px; }}
                .brand-mark {{ width: 38px; height: 38px; border-radius: 11px; }}
                .nav a {{ min-height: 43px; margin: 5px 0; }}
                .nav-icon {{ font-size: 16px; }}
                .main {{ padding: 18px 10px 28px; }}
                .topbar {{ gap: 12px; margin-bottom: 19px; }}
                h1 {{ font-size: 23px; }}
                .subtitle {{ font-size: 12px; line-height: 1.5; }}
                .top-actions {{ flex-wrap: wrap; }}
                .live-indicator {{ width: 100%; justify-content: center; }}
                .top-actions .button {{ min-height: 42px; }}
                .grid-cards {{ grid-template-columns: minmax(0, 1fr); gap: 9px; }}
                .metric {{ min-height: 96px; padding: 14px 15px; }}
                .metric-value {{ margin-top: 8px; font-size: 24px; }}
                .metric-icon {{ width: 29px; height: 29px; }}
                .content-grid {{ gap: 11px; margin-bottom: 11px; }}
                .panel {{ padding: 13px; border-radius: 12px; }}
                .panel-head {{ flex-wrap: wrap; }}
                .chart-wrap {{ height: 190px; }}
                .status-layout {{ gap: 12px; min-height: 0; }}
                .donut-wrap {{ width: 155px; height: 155px; }}
                .legend {{ width: 100%; }}
                .table-panel {{ padding: 0; }}
                .table-panel .panel-head {{ padding: 15px 13px 0; }}
                table {{ min-width: 560px; }}
                th {{ padding: 11px 13px; }}
                td {{ padding: 12px 13px; }}
                .event-time {{ white-space: normal; text-align: right; }}
                .footer-note {{ line-height: 1.5; padding: 0 5px; }}
            }}
            @media (max-width: 360px) {{
                .sidebar {{ width: 48px; }}
                .main {{ padding-left: 8px; padding-right: 8px; }}
                .metric-head {{ font-size: 11px; }}
                .metric-value {{ font-size: 22px; }}
                .panel-title {{ font-size: 13px; }}
            }}
        </style>
    </head>
    <body>
        <div class="app">
            <aside class="sidebar">
                <div class="brand">
                    <div class="brand-mark">P</div>
                    <div><div class="brand-name">NEXUS</div><div class="brand-sub">WEBSITE OBSERVABILITY</div></div>
                </div>
                <div class="nav-label">WORKSPACE</div>
                <nav class="nav">
                    <a class="active" href="/dashboard"><span class="nav-icon">▦</span><span class="nav-text">Overview</span></a>
                    <a href="/monitor"><span class="nav-icon">＋</span><span class="nav-text">Add website</span></a>
                    <a href="/history"><span class="nav-icon">◷</span><span class="nav-text">Monitoring history</span></a>
                    <a href="/alerts"><span class="nav-icon">⚑</span><span class="nav-text">Alert history</span></a>
                    <a href="/"><span class="nav-icon">⌂</span><span class="nav-text">Home</span></a>
                </nav>
                <div class="sidebar-note"><strong>Monitoring is active</strong>Websites are checked automatically every 60 seconds.</div>
            </aside>

            <main class="main">
                <header class="topbar">
                    <div>
                        <div class="eyebrow">OBSERVABILITY / OVERVIEW</div>
                        <h1>Website observability</h1>
                        <div class="subtitle">Monitor availability, latency, and service health from one place.</div>
                    </div>
                    <div class="top-actions">
                        <span class="live-indicator">Monitoring active</span>
                        <a class="button" href="/history">View history</a>
                        <a class="button primary" href="/monitor">＋ Add website</a>
                    </div>
                </header>

                <section class="grid-cards">
                    <div class="card metric">
                        <div class="metric-head"><span>Total websites</span><span class="metric-icon">◎</span></div>
                        <div class="metric-value">{total}</div>
                        <div class="metric-foot">Websites added for monitoring</div>
                    </div>
                    <div class="card metric">
                        <div class="metric-head"><span>Online now</span><span class="metric-icon">↗</span></div>
                        <div class="metric-value green-text">{online}</div>
                        <div class="metric-foot">Currently reporting healthy</div>
                    </div>
                    <div class="card metric">
                        <div class="metric-head"><span>Offline now</span><span class="metric-icon">!</span></div>
                        <div class="metric-value red-text">{offline}</div>
                        <div class="metric-foot">Need attention</div>
                    </div>
                    <div class="card metric">
                        <div class="metric-head"><span>Current availability</span><span class="metric-icon">％</span></div>
                        <div class="metric-value">{uptime}%</div>
                        <div class="metric-foot">Based on latest status of each website</div>
                    </div>
                    <div class="card metric">
                        <div class="metric-head"><span>24h check success</span><span class="metric-icon">24h</span></div>
                        <div class="metric-value">{availability_24h}%</div>
                        <div class="metric-foot">{successful_24h} successful of {checks_24h} checks</div>
                    </div>
                    <div class="card metric">
                        <div class="metric-head"><span>Average response</span><span class="metric-icon">↔</span></div>
                        <div class="metric-value">{average_response}<span style="font-size:14px"> ms</span></div>
                        <div class="metric-foot">Across checks in the last 24 hours</div>
                    </div>
                    <div class="card metric">
                        <div class="metric-head"><span>Fastest response</span><span class="metric-icon">↗</span></div>
                        <div class="metric-value">{fastest_response}<span style="font-size:14px"> ms</span></div>
                        <div class="metric-foot">Lowest recorded response time · 24h</div>
                    </div>
                    <div class="card metric">
                        <div class="metric-head"><span>Slowest response</span><span class="metric-icon">↘</span></div>
                        <div class="metric-value">{slowest_response}<span style="font-size:14px"> ms</span></div>
                        <div class="metric-foot">Highest recorded response time · 24h</div>
                    </div>
                </section>

                <section class="content-grid">
                    <div class="panel">
                        <div class="panel-head">
                            <div><div class="panel-title">Response time</div><div class="panel-sub">Last 24 hours · milliseconds</div></div>
                            <span class="tag">LAST 24 HOURS</span>
                        </div>
                        <div class="chart-wrap"><canvas id="responseChart"></canvas></div>
                    </div>
                    <div class="panel">
                        <div class="panel-head">
                            <div><div class="panel-title">Current website status</div><div class="panel-sub">Latest result for each website</div></div>
                        </div>
                        <div class="status-layout">
                            <div class="donut-wrap"><canvas id="statusChart"></canvas></div>
                            <div class="legend">
                                <div class="legend-item"><span class="legend-name"><i class="legend-dot" style="background:#39d6a3"></i>Online</span><strong>{online}</strong></div>
                                <div class="legend-item"><span class="legend-name"><i class="legend-dot" style="background:#ff718b"></i>Offline</span><strong>{offline}</strong></div>
                                <div class="legend-item"><span class="legend-name">24h avg. response</span><strong>{average_response} ms</strong></div>
                            </div>
                        </div>
                    </div>
                </section>

                <section class="content-grid">
                    <div class="panel table-panel">
                        <div class="panel-head">
                            <div><div class="panel-title">Monitored websites</div><div class="panel-sub">Latest health check for every registered website</div></div>
                            <span class="tag">{checked} TRACKED</span>
                        </div>
                        <table>
                            <thead><tr><th>Website</th><th>Status</th><th>Response time</th><th>Last checked</th></tr></thead>
                            <tbody>{rows}</tbody>
                        </table>
                    </div>
                    <div class="panel">
                        <div class="panel-head">
                            <div><div class="panel-title">Recent monitoring activity</div><div class="panel-sub">Latest recorded checks</div></div>
                        </div>
                        <div class="events">{event_rows}</div>
                    </div>
                </section>
                <div class="footer-note">NEXUS · Automated Cloud Deployment and Monitoring System · Automatic checks every 60 seconds</div>
            </main>
        </div>

        <script>
            const chartLabels = {chart_labels_json};
            const responseValues = {response_values_json};

            Chart.defaults.color = '#91a1b9';
            Chart.defaults.font.family = 'Inter, system-ui, sans-serif';

            new Chart(document.getElementById('responseChart'), {{
                type: 'line',
                data: {{
                    labels: chartLabels,
                    datasets: [{{
                        label: 'Response time (ms)',
                        data: responseValues,
                        borderColor: '#8b9cff',
                        backgroundColor: 'rgba(105,167,255,.13)',
                        fill: true,
                        tension: .35,
                        borderWidth: 2,
                        pointRadius: 2,
                        pointHoverRadius: 5
                    }}]
                }},
                options: {{
                    responsive: true, maintainAspectRatio: false,
                    plugins: {{ legend: {{ display: false }} }},
                    scales: {{
                        x: {{ grid: {{ display: false }}, ticks: {{ maxTicksLimit: 7 }} }},
                        y: {{ beginAtZero: true, grid: {{ color: 'rgba(145,161,185,.10)' }} }}
                    }}
                }}
            }});

            new Chart(document.getElementById('statusChart'), {{
                type: 'doughnut',
                data: {{
                    labels: ['Online', 'Offline'],
                    datasets: [{{
                        data: [{online}, {offline}],
                        backgroundColor: ['#39d6a3', '#ff718b'],
                        borderColor: '#142139',
                        borderWidth: 5,
                        hoverOffset: 5
                    }}]
                }},
                options: {{
                    responsive: true, maintainAspectRatio: false, cutout: '72%',
                    plugins: {{ legend: {{ display: false }} }}
                }}
            }});
        </script>
        <script>
            // Refresh the dashboard so cards, charts, and tables stay current.
            setInterval(function () {{
                window.location.reload();
            }}, 30000);
        </script>
    </body>
    </html>
    """

@app.route("/test-recovery-email", methods=["GET", "POST"])
def test_recovery_email():
    # This test route is protected by EMAIL_TEST_TOKEN.
    expected_token = os.getenv("EMAIL_TEST_TOKEN", "")

    if not expected_token:
        return "Email test is not enabled. Configure EMAIL_TEST_TOKEN first.", 503

    if request.method == "POST":
        supplied_token = request.form.get("token", "")

        if not secrets.compare_digest(supplied_token, expected_token):
            return "Invalid test token.", 403

        sent = send_email(
            "Website RECOVERED - Test",
            "This is a test recovery notification. "
            "It confirms that the email delivery function can send a recovery-style message."
        )

        if sent:
            return "Test recovery email request accepted. Check your inbox."
        return "Email sending failed. Check the Render service logs.", 502

    return """
    <!DOCTYPE html>
    <html>
    <head><title>Test Recovery Email</title></head>
    <body>
        <h1>Test Recovery Email</h1>
        <p>Enter the EMAIL_TEST_TOKEN configured in your Render environment.</p>
        <form method="POST">
            <input type="password" name="token" placeholder="Test token" required>
            <button type="submit">Send test recovery email</button>
        </form>
        <p><a href="/dashboard">Back to Dashboard</a></p>
    </body>
    </html>
    """




init_db()

scheduler = BackgroundScheduler()

scheduler.add_job(
    automatic_monitoring,
    "interval",
    seconds=60,
    id="website_monitoring",
    replace_existing=True,
    max_instances=1
)

scheduler.start()


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=False
    )
