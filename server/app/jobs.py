"""The daily run: data refresh -> news ingestion -> Claude triage -> Claude reading -> events -> model -> alerts -> brief."""
from __future__ import annotations

import json
import logging
import threading
import traceback
from datetime import datetime, timedelta, timezone

from . import config, db, feeds, llm, model, push
from .data_feeds import refresh_fx

log = logging.getLogger("radar.jobs")

AUTO_CONFIRM = True     # live events enter the index immediately; set False to require review in Settings


def severity(f: dict) -> int:
    s = 1 + (1 if f["explicit_travel_warning"] or f["mass_cancellations_or_boycott"] else 0) + (1 if f["transport_action"] else 0)
    return min(s, 3)


def store_articles(arts: list[dict]) -> int:
    n = 0
    with db.conn() as c:
        for a in arts[: config.MAX_ARTICLES_PER_RUN]:
            try:
                c.execute("INSERT INTO articles (url_hash,url,source,feed,lang,title,summary,published,fetched_at) VALUES (?,?,?,?,?,?,?,?,?)",
                          (a["url_hash"], a["url"], a["source"], a["feed"], a["lang"], a["title"], a["summary"], a["published"], db.now()))
                n += 1
            except Exception:
                pass  # duplicate
    return n


def triage_pending(batch: int = 40) -> dict:
    with db.conn() as c:
        rows = c.execute("SELECT id, title FROM articles WHERE triage IS NULL ORDER BY published DESC LIMIT 400").fetchall()
    rel = 0
    for i in range(0, len(rows), batch):
        chunk = rows[i:i + batch]
        res = llm.triage([r["title"] for r in chunk])
        marks = {int(x["i"]): x for x in res}
        with db.conn() as c:
            for k, r in enumerate(chunk):
                m = marks.get(k, {"relevant": False, "origins": []})
                c.execute("UPDATE articles SET triage=?, triage_origins=? WHERE id=?",
                          ("relevant" if m["relevant"] else "irrelevant", json.dumps(m.get("origins", [])), r["id"]))
                rel += bool(m["relevant"])
    return {"triaged": len(rows), "relevant": rel}


def next_live_id(day: str) -> str:
    with db.conn() as c:
        n = c.execute("SELECT COUNT(*) FROM events WHERE id LIKE ?", (f"L{day.replace('-', '')}%",)).fetchone()[0]
    return f"L{day.replace('-', '')}-{n + 1:02d}"


def read_pending() -> dict:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=90)).date().isoformat()
    with db.conn() as c:
        rows = c.execute("SELECT * FROM articles WHERE triage='relevant' AND reading IS NULL ORDER BY published LIMIT 60").fetchall()
    new_events, attached = [], 0
    for r in rows:
        open_events = [e for e in db.event_rows("confirmed") if e["date"] >= cutoff]
        text = f"{r['title']}\n{r['summary']}\nSource: {r['source']}"
        rd = llm.read(text, r["published"][:10], open_events)
        rd["severity"] = severity(rd["features"])
        event_id = None
        if rd["kind"] != "none" and rd["origins"]:
            match = next((e for e in open_events if e["id"] == rd.get("same_event_as")), None)
            if match and rd["severity"] <= severity(match["features"]) and rd["direction"] == match["direction"]:
                event_id = match["id"]; attached += 1          # follow-up report of a known event
            else:
                # new event, or an escalation of a known one (higher severity) -> its own dated event
                day = rd.get("event_date") or r["published"][:10]
                event_id = next_live_id(day)
                e = {"id": event_id, "date": day, "origins": rd["origins"], "kind": rd["kind"],
                     "category": rd["category"] + ("_escalation" if match else ""), "text": rd["summary_en"],
                     "features": rd["features"], "direction": rd["direction"], "persistence": rd["persistence"], "source": r["url"]}
                db.upsert_event(e, origin="live", status="confirmed" if AUTO_CONFIRM else "pending")
                new_events.append(e | {"severity": rd["severity"]})
        with db.conn() as c:
            c.execute("UPDATE articles SET reading=?, event_id=? WHERE id=?", (json.dumps(rd, ensure_ascii=False), event_id, r["id"]))
    return {"read": len(rows), "new_events": new_events, "attached": attached}


def alerts_for(new_events: list[dict], before: dict | None, after: dict) -> list[int]:
    ids = []
    for e in new_events:
        signed = e["direction"] * e["severity"]
        if e["kind"] == "shopping" or e["severity"] >= 2:
            title = ("▼ " if signed < 0 else "▲ ") + f"{', '.join(e['origins'])}: {e['category'].replace('_', ' ')}"
            ids.append(db.add_alert("event", title, e["text"], e["id"], {"signed_score": signed, "url": e["source"]}))
    if before:
        old = {b["origin"]: b["status"] for b in before["board"]}
        for b in after["board"]:
            if old.get(b["origin"]) and old[b["origin"]] != b["status"]:
                ids.append(db.add_alert("status", f"{b['name']}: {old[b['origin']]} → {b['status']}",
                                        f"Shock index {b['shock_level']:+.1f}. Arrivals {b['arrivals_yoy'] * 100:+.0f}% on a year earlier.", None,
                                        {"origin": b["origin"]}))
    return ids


def template_brief(p: dict) -> str:
    n = p["nowcast"][0]
    lines = [f"Duty-free sales at Japanese department stores are expected at ¥{n['sales']['level']:.1f}bn in {n['month']} "
             f"(typical error ±{n['sales']['band'] * 100:.0f}%)."]
    for b in p["board"]:
        lines.append(f"{b['name']}: {b['status'].lower()}, arrivals {b['arrivals_yoy'] * 100:+.0f}% on a year earlier, "
                     f"shock index {b['shock_level']:+.1f}.")
    recent = sorted(p["events"], key=lambda e: e["date"])[-2:]
    lines.append("Latest signals: " + " ".join(f"{e['date']}: {e['text']}" for e in recent))
    return " ".join(lines)


BRIEF_SYSTEM = ("You write the morning brief for the Asia-Pacific merchandising team of a European luxury house. "
                "Use only the facts in the JSON; never invent a number. Default form: 120 words at most, first the one thing that "
                "matters today, then each origin market in one line, then one recommended check (stock, price or clienteling). "
                "Months marked proj are model projections, not published data: say so when you use them. "
                "State uncertainty with the typical error. Plain British English, no headings, no hype, plain text without markdown "
                "(use '• ' at the start of a line if bullets are asked for). "
                "If the reader adds an instruction (focus, audience, length, format or language), follow it within these rules; "
                "if the facts cannot answer it, say so in one sentence.")


def brief_facts(p: dict) -> dict:
    last = p["meta"]["last_data_month"]
    latest = next((r for r in p["monthly"] if r["month"] == last), {})
    return {"today": db.now()[:10], "last_published_month": last,
            "latest_actuals": {k: latest.get(k) for k in ("arr_CN", "arr_KR", "arr_TW", "df_sales_bn", "df_shoppers", "spend_per_shopper")},
            "board": p["board"], "dutyfree_forecast": p["nowcast"][:2], "arrivals_projection": p.get("arrivals_proj", []),
            "recent_events": sorted(p["events"], key=lambda e: e["date"])[-6:],
            "backtest_china_after_advisory": p["backtest"]["arrivals"]["transfer_korea"]["by_origin"]["CN"]["window_mean_err_shock"]}


def write_brief(p: dict, instruction: str | None = None, store: bool = True) -> dict:
    """Write the brief with Claude. With an instruction, the reader's request shapes it; such briefs are not stored."""
    user = json.dumps(brief_facts(p), ensure_ascii=False, default=str)
    if instruction:
        user += "\n\nReader's instruction: " + instruction.strip()[:300]
    try:
        text = llm.write(config.MODEL_BRIEF, BRIEF_SYSTEM, user).strip()
        model_name = config.MODEL_BRIEF
    except llm.LLMUnavailable:
        if instruction:
            raise
        text, model_name = template_brief(p), "template"
    created = db.now()
    if store and not instruction:
        with db.conn() as c:
            c.execute("INSERT INTO briefs (created_at, model, text, payload) VALUES (?,?,?,?)", (created, model_name, text, "{}"))
    return {"text": text, "model": model_name, "created_at": created, "instruction": instruction or None}


_brief_lock = threading.Lock()


def todays_brief(p: dict) -> dict:
    def latest():
        with db.conn() as c:
            r = c.execute("SELECT created_at, model, text FROM briefs ORDER BY id DESC LIMIT 1").fetchone()
        return dict(r) if r else None
    today = db.now()[:10]
    b = latest()
    if b and b["created_at"][:10] == today and b["model"] != "template":
        return b
    if not config.ANTHROPIC_API_KEY:
        return b or {"created_at": None, "model": "template", "text": template_brief(p)}
    with _brief_lock:                      # one writer; parallel requests wait and reuse the result
        b = latest()
        if b and b["created_at"][:10] == today and b["model"] != "template":
            return b
        try:
            return write_brief(p)
        except Exception as ex:            # Claude unreachable: never leave the page empty
            log.warning("brief failed: %s", ex)
            return b or {"created_at": None, "model": "template", "text": template_brief(p)}


def daily_run() -> dict:
    stats: dict = {"started": db.now()}
    with db.conn() as c:
        run_id = c.execute("INSERT INTO runs (started_at) VALUES (?)", (stats["started"],)).lastrowid
    err = None
    try:
        before = model.payload()
        try:
            stats["fx_rows_added"] = refresh_fx()
        except Exception as ex:
            stats["fx_error"] = str(ex)
        arts, ferr = feeds.fetch_all()
        stats["articles_fetched"], stats["feed_errors"] = len(arts), len(ferr)
        stats["articles_new"] = store_articles(arts)
        try:
            stats |= triage_pending()
            r = read_pending()
            stats["read"], stats["attached"] = r["read"], r["attached"]
            stats["new_events"] = [e["id"] for e in r["new_events"]]
        except llm.LLMUnavailable as ex:
            stats["llm"] = str(ex); r = {"new_events": []}
        after = model.recompute()
        alert_ids = alerts_for(r["new_events"], before, after)
        stats["alerts"] = len(alert_ids)
        stats["brief_model"] = write_brief(after)["model"]
        stats["push_sent"] = push.send_alerts(alert_ids)
    except Exception:
        err = traceback.format_exc()
    with db.conn() as c:
        c.execute("UPDATE runs SET finished_at=?, stats=?, error=? WHERE id=?", (db.now(), json.dumps(stats, default=str), err, run_id))
    if err:
        stats["error"] = err.splitlines()[-1]
    else:
        model.recompute()  # refresh meta.last_run
    return stats
