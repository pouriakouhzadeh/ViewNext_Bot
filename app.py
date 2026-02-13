from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from storage import init_db, get_latest, get_latest_dashboard
from runner import run_once
from logging_setup import setup_logging

# Make sure logging + DB are ready when the API starts
setup_logging()

app = FastAPI(title="Gold News Signal API (Local)")

# CORS: allow UI to be opened from other machines on the LAN.
# If you serve the UI from the same FastAPI app, this mostly doesn't matter,
# but it helps if you open index.html directly from Windows.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup():
    init_db()

    # Mount UI (static)
    ui_dir = os.path.join(os.path.dirname(__file__), "webui")
    if os.path.isdir(ui_dir):
        app.mount("/ui", StaticFiles(directory=ui_dir, html=True), name="ui")


@app.get("/")
def root():
    # Redirect to UI
    return RedirectResponse(url="/ui/")


@app.get("/signal")
def signal():
    """Existing endpoint used by the trading bot. Do NOT change its schema."""

    latest = get_latest()
    if not latest:
        return {
            "timestamp": None,
            "score": 0.0,
            "label": "NOT",
            "disable_trading": False,
            "risk_mode": True,
            "risk_confidence": 0.0,
            "reasons": [],
            "top_sources": [],
            "price": None,
        }
    return latest


@app.get("/dashboard")
def dashboard():
    """New endpoint for the web dashboard."""

    d = get_latest_dashboard()
    if not d:
        return {
            "timestamp": None,
            "action": "WAIT",
            "action_fa": "صبر / عدم ورود",
            "confidence": "LOW",
            "fundamental_summary": "داده‌ای برای نمایش وجود ندارد.",
            "technical_summary": "داده‌ای برای نمایش وجود ندارد.",
            "important_headlines": [],
            "fundamental_headlines": [],
            "technical_headlines": [],
            "bot": None,
            "llm": None,
            "pressure": None,
            "price": None,
            "indicators": None,
        }
    return d


@app.post("/run")
def run_now():
    """Runs one cycle immediately (for testing)."""

    ts, out = run_once()
    return {"timestamp": ts, **out}
