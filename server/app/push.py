"""Web Push notifications to the installed app (VAPID). Keys are generated on first boot if not configured."""
from __future__ import annotations

import base64
import json

from . import config, db

_KEYS: dict = {}


def keys() -> dict:
    if _KEYS:
        return _KEYS
    if config.VAPID_PRIVATE_KEY and config.VAPID_PUBLIC_KEY:
        _KEYS.update(private=config.VAPID_PRIVATE_KEY, public=config.VAPID_PUBLIC_KEY)
        return _KEYS
    path = config.DB_PATH.parent / "vapid.json"
    if path.exists():
        _KEYS.update(json.loads(path.read_text()))
        return _KEYS
    from cryptography.hazmat.primitives import serialization
    from py_vapid import Vapid01
    v = Vapid01(); v.generate_keys()
    priv = v.private_pem().decode()
    pub = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    _KEYS.update(private=priv, public=base64.urlsafe_b64encode(pub).decode().rstrip("="))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_KEYS))
    return _KEYS


def subscribe(sub: dict) -> None:
    with db.conn() as c:
        c.execute("INSERT OR REPLACE INTO push_subs (endpoint, sub, created_at) VALUES (?,?,?)", (sub["endpoint"], json.dumps(sub), db.now()))


def send(title: str, body: str, url: str = "/app.html#today") -> int:
    from pywebpush import WebPushException, webpush
    k = keys()
    with db.conn() as c:
        subs = [json.loads(r["sub"]) for r in c.execute("SELECT sub FROM push_subs").fetchall()]
    sent = 0
    for s in subs:
        try:
            webpush(subscription_info=s, data=json.dumps({"title": title, "body": body, "url": url}),
                    vapid_private_key=k["private"], vapid_claims={"sub": config.VAPID_SUBJECT})
            sent += 1
        except WebPushException as ex:
            if ex.response is not None and ex.response.status_code in (404, 410):  # expired subscription
                with db.conn() as c:
                    c.execute("DELETE FROM push_subs WHERE endpoint=?", (s["endpoint"],))
        except Exception:
            pass
    return sent


def send_alerts(alert_ids: list[int]) -> int:
    if not alert_ids:
        return 0
    with db.conn() as c:
        rows = c.execute(f"SELECT title, body FROM alerts WHERE id IN ({','.join('?' * len(alert_ids))})", alert_ids).fetchall()
    return sum(send(r["title"], r["body"][:180]) for r in rows)
