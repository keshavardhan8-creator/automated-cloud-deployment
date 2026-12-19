
from flask import Flask, jsonify

app = Flask(__name__)

@app.route("/")
def home():
    return """
    <h1>Automated Cloud Deployment and Monitoring System</h1>
    <p>Welcome to our DevOps project!</p>
    <p>Application is running successfully.</p>
    """

@app.route("/health")
def health():
    return jsonify({
        "status": "healthy",
        "message": "Application is running"
    })

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
