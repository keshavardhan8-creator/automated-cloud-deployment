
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
            send_email(
                "Website DOWN Alert",
                f"Your monitored website is offline:\n\n{url}"
            )

    elif status == "Online":
        if previous is not None and previous[0] == "Offline":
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


@app.route("/dashboard")
def dashboard():
    conn = get_db()

    total = conn.execute(
        "SELECT COUNT(*) FROM websites"
    ).fetchone()[0]

    records = conn.execute("""
        SELECT h.url, h.status, h.response_time
        FROM history h
        INNER JOIN (
            SELECT url, MAX(id) AS latest_id
            FROM history
            GROUP BY url
        ) latest ON h.id = latest.latest_id
    """).fetchall()

    conn.close()

    online = sum(1 for r in records if r[1] == "Online")
    offline = sum(1 for r in records if r[1] == "Offline")

    rows = ""

    for record in records:
        status_color = (
            "#22c55e" if record[1] == "Online" else "#ef4444"
        )

        rows += f"""
        <tr>
            <td>{record[0]}</td>
            <td style="color:{status_color};font-weight:bold;">
                {record[1]}
            </td>
            <td>{record[2]} ms</td>
        </tr>
        """

    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>DevOps Monitoring Dashboard</title>
        <style>
            body {{
                margin: 0;
                padding: 30px;
                font-family: Arial, sans-serif;
                background: #101827;
                color: white;
            }}
            h1 {{
                text-align: center;
                color: #60a5fa;
                margin-bottom: 35px;
            }}
            .cards {{
                display: flex;
                gap: 20px;
                margin-bottom: 35px;
                flex-wrap: wrap;
            }}
            .card {{
                flex: 1;
                min-width: 160px;
                padding: 25px;
                border-radius: 12px;
                background: #1e293b;
                text-align: center;
            }}
            .card h2 {{
                font-size: 36px;
            }}
            .green {{ color: #22c55e; }}
            .red {{ color: #ef4444; }}
            table {{
                width: 100%;
                border-collapse: collapse;
                background: #1e293b;
            }}
            th, td {{
                padding: 15px;
                border: 1px solid #475569;
                text-align: left;
                overflow-wrap: anywhere;
            }}
            th {{ background: #334155; }}
            a {{
                color: #60a5fa;
                margin-right: 20px;
                text-decoration: none;
            }}
            a:hover {{ text-decoration: underline; }}
            .navigation {{ margin-top: 25px; }}
        </style>
    </head>
    <body>
        <h1>DevOps Website Monitoring Dashboard</h1>

        <div class="cards">
            <div class="card">
                <h3>Total Websites</h3>
                <h2>{total}</h2>
            </div>
            <div class="card">
                <h3>Online Websites</h3>
                <h2 class="green">{online}</h2>
            </div>
            <div class="card">
                <h3>Offline Websites</h3>
                <h2 class="red">{offline}</h2>
            </div>
        </div>

        <h2>Website Monitoring Status</h2>

        <table>
            <tr>
                <th>Website</th>
                <th>Status</th>
                <th>Response Time</th>
            </tr>
            {rows}
        </table>

        <div class="navigation">
            <a href="/monitor">Add Website</a>
            <a href="/history">Monitoring History</a>
            <a href="/">Home</a>
        </div>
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
