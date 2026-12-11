# AI disclosure: drafted with help from Claude (Anthropic), using patterns from my
# Assignment 2 app.py; reviewed and tested by the student.
"""Rideau Canal Skateway monitoring dashboard (CST8916 final project).

A small Flask app:
  - serves the dashboard page and its files from public/
  - exposes JSON endpoints that read Stream Analytics summaries from Cosmos DB

Settings come from environment variables (a local .env file, or App Service
app settings in Azure): COSMOS_ENDPOINT, COSMOS_KEY, COSMOS_DATABASE,
COSMOS_CONTAINER. The browser never sees the Cosmos key.

Run locally:  python app.py           -> http://localhost:8000
On Azure App Service, Gunicorn loads this module as app:app.
"""

import os
from datetime import datetime, timezone

from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory

from cosmos_reader import LOCATIONS, CosmosSummaries

load_dotenv()  # Local development only; App Service provides real env vars.

PUBLIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "public")
app = Flask(__name__, static_folder=PUBLIC_DIR, static_url_path="")
summaries = CosmosSummaries.from_environment()

NOT_CONFIGURED = {
    "configured": False,
    "message": "Set COSMOS_ENDPOINT and COSMOS_KEY to read data from Cosmos DB.",
}


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_failed(error):
    """Log the real error on the server; send the browser a safe message only."""
    app.logger.error("Cosmos DB read failed: %s: %s", type(error).__name__, error)
    return jsonify({
        "configured": True,
        "error": True,
        "message": f"Unable to read from Cosmos DB ({type(error).__name__}). Retrying automatically.",
    }), 503


@app.route("/")
def index():
    return send_from_directory(PUBLIC_DIR, "index.html")


@app.route("/api/latest")
def latest():
    """Newest 5-minute summary for each location, plus the overall status."""
    if not summaries.configured:
        return jsonify(NOT_CONFIGURED), 503
    try:
        rows = summaries.latest()
        status = summaries.status()
    except Exception as error:
        return read_failed(error)
    locations = [
        row or {"location": loc, "displayName": name, "missing": True}
        for (loc, name), row in zip(LOCATIONS.items(), rows)
    ]
    return jsonify({"configured": True, "locations": locations,
                    "status": status, "readAt": now_iso()})


@app.route("/api/history")
def history():
    """Summaries for the trend charts. ?minutes=60 (5-1440), optional ?location=nac."""
    if not summaries.configured:
        return jsonify(NOT_CONFIGURED), 503
    try:
        minutes = max(5, min(int(request.args.get("minutes", 60)), 1440))
    except ValueError:
        minutes = 60
    location = request.args.get("location") or None
    if location and location not in LOCATIONS:
        return jsonify({"error": True,
                        "message": f"Unknown location. Use one of: {', '.join(LOCATIONS)}."}), 400
    try:
        rows = summaries.history(minutes, location)
    except Exception as error:
        return read_failed(error)
    series = {loc: [] for loc in ([location] if location else LOCATIONS)}
    for row in rows:
        series.setdefault(row["location"], []).append(row)
    return jsonify({"configured": True, "minutes": minutes, "series": series,
                    "names": LOCATIONS, "readAt": now_iso()})


@app.route("/api/status")
def status():
    """Overall system status: worst safety status and whether data is still arriving."""
    if not summaries.configured:
        return jsonify(NOT_CONFIGURED), 503
    try:
        result = summaries.status()
    except Exception as error:
        return read_failed(error)
    return jsonify({"configured": True, **result, "readAt": now_iso()})


@app.route("/health")
def health():
    """Is the web app running and configured? (Does not query Cosmos DB.)"""
    return jsonify({"status": "running", "cosmosConfigured": summaries.configured,
                    "time": now_iso()})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)), debug=False)
