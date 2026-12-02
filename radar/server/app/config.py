"""Settings from environment variables (see .env.example)."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]          # repo root

# Load ROOT/.env if present (so you don't need Docker or exported variables).
_env = ROOT / ".env"
if _env.exists():
    for _line in _env.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))
PIPELINE = ROOT / "pipeline"
SITE = ROOT / "site"
DATA_DIR = Path(os.environ.get("RADAR_DATA_DIR", ROOT / "server" / "var" / "data"))
DB_PATH = Path(os.environ.get("RADAR_DB", ROOT / "server" / "var" / "radar.db"))

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip().strip('"').strip("'")  # pasted keys often carry a newline
MODEL_TRIAGE = os.environ.get("MODEL_TRIAGE", "claude-haiku-5-5")
MODEL_READER = os.environ.get("MODEL_READER", "claude-sonnet-5-5")
MODEL_COPILOT = os.environ.get("MODEL_COPILOT", "claude-sonnet-5-5")
MODEL_BRIEF = os.environ.get("MODEL_BRIEF", "claude-sonnet-5-5")

ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "")
VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "")
VAPID_SUBJECT = os.environ.get("VAPID_SUBJECT", "mailto:team@example.com")

RUN_SCHEDULER = os.environ.get("RUN_SCHEDULER", "1") == "1"
DAILY_RUN_HOUR_UTC = int(os.environ.get("DAILY_RUN_HOUR_UTC", "5"))   # 06:00 Paris, 14:00 Tokyo
FETCH_TIMEOUT = float(os.environ.get("FETCH_TIMEOUT", "20"))
MAX_ARTICLES_PER_RUN = int(os.environ.get("MAX_ARTICLES_PER_RUN", "300"))
ALLOWED_ORIGINS = [o for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o]
