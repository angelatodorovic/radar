"""Bridge between the server and the statistical pipeline (pipeline/*.py).

The pipeline is the single source of truth for every number. The server only
feeds it the current event list (corpus + live events from the database) and
the latest data files, then caches the resulting payload.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import time

from . import config, db

# The pipeline reads these at import time.
os.environ.setdefault("RADAR_DATA_DIR", str(config.DATA_DIR))
os.environ.setdefault("RADAR_OUT_DIR", str(config.DB_PATH.parent / "out"))
sys.path.insert(0, str(config.PIPELINE))


def bootstrap() -> None:
    """First boot: copy the seed data into the writable data dir and load the event corpus."""
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    for f in (config.PIPELINE / "data").iterdir():
        dst = config.DATA_DIR / f.name
        if not dst.exists():
            shutil.copy(f, dst)
    db.init()
    with db.conn() as c:
        n = c.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    if n == 0:
        corpus = json.loads((config.DATA_DIR / "events.json").read_text())["events"]
        for e in corpus:
            db.upsert_event(e, origin="corpus")
    import shock  # noqa: E402  (pipeline module)
    shock.set_event_provider(lambda: db.event_rows("confirmed"))


_cache: dict = {}
_lock = threading.Lock()


def recompute() -> dict:
    import export  # pipeline
    with _lock:
        t0 = time.time()
        payload = export.build_payload()
        payload["meta"]["mode"] = "live"
        payload["meta"]["computed_in_s"] = round(time.time() - t0, 2)
        with db.conn() as c:
            last = c.execute("SELECT finished_at, stats FROM runs WHERE error IS NULL ORDER BY id DESC LIMIT 1").fetchone()
            payload["meta"]["live_events"] = c.execute("SELECT COUNT(*) FROM events WHERE origin='live' AND status='confirmed'").fetchone()[0]
            payload["meta"]["articles_scored"] = c.execute("SELECT COUNT(*) FROM articles WHERE reading IS NOT NULL").fetchone()[0]
        payload["meta"]["last_run"] = last["finished_at"] if last else None
        _cache["payload"] = payload
        (config.DATA_DIR / "radar.json").write_text(json.dumps(payload, separators=(",", ":")))
        return payload


def payload() -> dict:
    """Serve the cached payload. On a cold start, answer at once from the last saved
    (or bundled) result while the background thread recomputes (about 20 s on small instances)."""
    if "payload" in _cache:
        return _cache["payload"]
    for f in (config.DATA_DIR / "radar.json", config.SITE / "data" / "radar.json"):
        if f.exists():
            p = json.loads(f.read_text())
            p["meta"]["mode"] = "live"
            p["meta"]["warming_up"] = True
            return p
    return recompute()
