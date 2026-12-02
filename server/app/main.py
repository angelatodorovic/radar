"""Borrowed Demand Radar API + static app.

Run locally:   uvicorn app.main:app --reload   (from the server/ folder)
"""
from __future__ import annotations

import json
import threading
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, copilot, db, jobs, llm, model, push, tools
from .data_feeds import upsert_monthly

_scheduler = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _scheduler
    model.bootstrap()
    threading.Thread(target=model.recompute, daemon=True).start()
    if config.RUN_SCHEDULER:
        from apscheduler.schedulers.background import BackgroundScheduler
        _scheduler = BackgroundScheduler(timezone="UTC")
        _scheduler.add_job(jobs.daily_run, "cron", hour=config.DAILY_RUN_HOUR_UTC, minute=7, id="daily")
        _scheduler.start()
    yield
    if _scheduler:
        _scheduler.shutdown(wait=False)


app = FastAPI(title="Borrowed Demand Radar", version="1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.ALLOWED_ORIGINS, allow_methods=["*"], allow_headers=["*"])


def _admin(auth: str | None):
    if not config.ADMIN_TOKEN or auth != f"Bearer {config.ADMIN_TOKEN}":
        raise HTTPException(401, "Admin token required")


# ---------------------------------------------------------------- read
@app.get("/api/health")
def health():
    with db.conn() as c:
        last = c.execute("SELECT finished_at, stats, error FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    return {"ok": True, "mode": "live", "llm": bool(config.ANTHROPIC_API_KEY),
            "models": {"triage": config.MODEL_TRIAGE, "reader": config.MODEL_READER, "copilot": config.MODEL_COPILOT},
            "last_run": dict(last) if last else None, "push": True}


@app.get("/api/radar")
def radar():
    return model.payload()


@app.get("/api/articles")
def articles(limit: int = 40, origin: str = ""):
    with db.conn() as c:
        rows = c.execute("SELECT id,title,source,url,published,lang,reading,event_id FROM articles WHERE triage='relevant' "
                         "ORDER BY published DESC LIMIT ?", (limit * 2,)).fetchall()
    out = []
    for r in rows:
        rd = json.loads(r["reading"]) if r["reading"] else None
        if origin and (not rd or origin not in rd.get("origins", [])):
            continue
        out.append({**{k: r[k] for k in ("id", "title", "source", "url", "published", "lang", "event_id")}, "reading": rd})
    return out[:limit]


@app.get("/api/alerts")
def alerts(limit: int = 30):
    with db.conn() as c:
        rows = c.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) | {"payload": json.loads(r["payload"] or "{}")} for r in rows]


@app.get("/api/brief")
def brief():
    with db.conn() as c:
        r = c.execute("SELECT created_at, model, text FROM briefs ORDER BY id DESC LIMIT 1").fetchone()
    if r:
        return dict(r)
    return {"created_at": None, "model": "template", "text": jobs.template_brief(model.payload())}


class BriefIn(BaseModel):
    instruction: str = ""


@app.post("/api/brief")
def brief_rewrite(body: BriefIn):
    """Write a fresh brief now. An instruction ("focus on Korea", "three bullets for the CFO") shapes it."""
    ins = body.instruction.strip()
    if len(ins) > 300:
        raise HTTPException(413, "Instruction too long (300 characters max)")
    try:
        return jobs.write_brief(model.payload(), instruction=ins or None)
    except llm.LLMUnavailable as ex:
        raise HTTPException(503, str(ex))
    except Exception as ex:  # API error from Claude: report it instead of a bare 500
        raise HTTPException(502, f"Claude could not write the brief: {ex}")


class ReadIn(BaseModel):
    text: str


@app.post("/api/read")
def read(body: ReadIn):
    if len(body.text) > 6000:
        raise HTTPException(413, "Text too long (6000 characters max)")
    try:
        rd = llm.read(body.text, "today", [])
    except llm.LLMUnavailable as ex:
        raise HTTPException(503, str(ex))
    rd["severity"] = jobs.severity(rd["features"])
    rd["model"] = config.MODEL_READER
    return rd


class ChatIn(BaseModel):
    messages: list[dict]


@app.post("/api/chat")
def chat(body: ChatIn):
    msgs = body.messages[-12:]
    def gen():
        for ev in copilot.run(msgs):
            yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/tools/{name}")
def tool(name: str, request: Request):
    if name not in tools.REGISTRY:
        raise HTTPException(404)
    args = {k: (float(v) if k == "yen_change_pct" else int(v) if k.startswith("event_") else v) for k, v in request.query_params.items()}
    out = tools.call(name, args)
    return out


# ---------------------------------------------------------------- push
@app.get("/api/push/key")
def push_key():
    return {"publicKey": push.keys()["public"]}


@app.post("/api/push/subscribe")
def push_subscribe(sub: dict):
    if "endpoint" not in sub:
        raise HTTPException(400, "Not a push subscription")
    push.subscribe(sub)
    return {"ok": True}


@app.post("/api/push/test")
def push_test():
    return {"sent": push.send("Borrowed Demand Radar", "Alerts are on. You'll hear from us when demand is about to move.")}


# ---------------------------------------------------------------- admin
@app.post("/api/admin/run")
def admin_run(bg: BackgroundTasks, authorization: str | None = Header(None)):
    _admin(authorization)
    bg.add_task(jobs.daily_run)
    return {"started": True}


class MonthlyIn(BaseModel):
    kind: str
    month: str
    values: dict
    source: str = ""


@app.post("/api/admin/monthly")
def admin_monthly(body: MonthlyIn, authorization: str | None = Header(None)):
    _admin(authorization)
    upsert_monthly(body.kind, body.month, body.values, body.source)
    return {"ok": True, "radar": model.recompute()["meta"]}


@app.post("/api/admin/events/{event_id}/{action}")
def admin_event(event_id: str, action: str, authorization: str | None = Header(None)):
    _admin(authorization)
    if action not in ("confirm", "reject"):
        raise HTTPException(400)
    with db.conn() as c:
        c.execute("UPDATE events SET status=? WHERE id=? AND origin='live'", ("confirmed" if action == "confirm" else "rejected", event_id))
    model.recompute()
    return {"ok": True}


@app.exception_handler(Exception)
async def err(_: Request, ex: Exception):
    return JSONResponse({"error": str(ex)}, status_code=500)


# ---------------------------------------------------------------- the app itself
app.mount("/", StaticFiles(directory=config.SITE, html=True), name="site")
