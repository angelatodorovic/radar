"""SQLite storage. One file, no ORM: easy to inspect with any SQLite browser."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS articles (
  id INTEGER PRIMARY KEY,
  url_hash TEXT UNIQUE,
  url TEXT, source TEXT, feed TEXT, lang TEXT,
  title TEXT, summary TEXT, published TEXT, fetched_at TEXT,
  triage TEXT,              -- 'relevant' | 'irrelevant' | NULL (not yet triaged)
  triage_origins TEXT,
  reading TEXT,             -- JSON from the shock reader
  event_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_articles_pub ON articles(published);
CREATE TABLE IF NOT EXISTS events (
  id TEXT PRIMARY KEY,
  date TEXT, end_date TEXT, date_precision TEXT,
  origins TEXT, kind TEXT, category TEXT, text TEXT,
  features TEXT, direction INTEGER, persistence TEXT,
  source TEXT, origin TEXT,      -- 'corpus' (hand-checked history) | 'live' (found by the pipeline)
  status TEXT,                   -- 'confirmed' | 'pending' (live events need review if configured)
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY,
  created_at TEXT, kind TEXT, title TEXT, body TEXT, event_id TEXT, payload TEXT
);
CREATE TABLE IF NOT EXISTS push_subs (
  endpoint TEXT PRIMARY KEY, sub TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY, started_at TEXT, finished_at TEXT, stats TEXT, error TEXT
);
CREATE TABLE IF NOT EXISTS briefs (
  id INTEGER PRIMARY KEY, created_at TEXT, model TEXT, text TEXT, payload TEXT
);
"""

_lock = threading.Lock()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def conn():
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(config.DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    try:
        with _lock:
            yield c
            c.commit()
    finally:
        c.close()


def init() -> None:
    with conn() as c:
        c.executescript(SCHEMA)


def event_rows(status: str | None = "confirmed") -> list[dict]:
    with conn() as c:
        q = "SELECT * FROM events" + (" WHERE status = ?" if status else "") + " ORDER BY date"
        rows = c.execute(q, (status,) if status else ()).fetchall()
    out = []
    for r in rows:
        e = dict(r)
        e["origins"] = json.loads(e["origins"])
        e["features"] = json.loads(e["features"])
        if not e.get("end_date"):
            e.pop("end_date", None)
        else:
            e["end"] = e.pop("end_date")
        if not e.get("date_precision"):
            e.pop("date_precision", None)
        out.append(e)
    return out


def upsert_event(e: dict, origin: str, status: str = "confirmed") -> None:
    with conn() as c:
        c.execute(
            """INSERT INTO events (id,date,end_date,date_precision,origins,kind,category,text,features,direction,persistence,source,origin,status,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET date=excluded.date,end_date=excluded.end_date,origins=excluded.origins,kind=excluded.kind,
               category=excluded.category,text=excluded.text,features=excluded.features,direction=excluded.direction,
               persistence=excluded.persistence,source=excluded.source,status=excluded.status""",
            (e["id"], e["date"], e.get("end"), e.get("date_precision"), json.dumps(e["origins"]), e["kind"], e["category"],
             e["text"], json.dumps(e["features"]), int(e["direction"]), e["persistence"], e.get("source", ""), origin, status, now()))


def add_alert(kind: str, title: str, body: str, event_id: str | None = None, payload: dict | None = None) -> int:
    with conn() as c:
        cur = c.execute("INSERT INTO alerts (created_at,kind,title,body,event_id,payload) VALUES (?,?,?,?,?,?)",
                        (now(), kind, title, body, event_id, json.dumps(payload or {})))
        return cur.lastrowid


def j(row) -> dict:
    return dict(row) if row is not None else {}
