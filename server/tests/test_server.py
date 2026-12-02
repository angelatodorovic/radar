"""End-to-end tests with a fake Claude client and fixture feeds (no network, no API key needed).

Run from the server/ folder:  python -m pytest -q
"""
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

TMP = Path(tempfile.mkdtemp())
os.environ.update(RADAR_DATA_DIR=str(TMP / "data"), RADAR_DB=str(TMP / "radar.db"), RADAR_OUT_DIR=str(TMP / "out"),
                  ANTHROPIC_API_KEY="test-key", RUN_SCHEDULER="0", ADMIN_TOKEN="secret")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import data_feeds, db, feeds, jobs, llm, main, model  # noqa: E402

RSS = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>test</title>
<item><title>[TEST] 外交部再次提醒中国公民避免前往日本 多家航空公司延长免费退票</title><link>https://example.org/a1</link>
<pubDate>Mon, 30 Nov 2026 08:00:00 GMT</pubDate><source url="https://example.org">Example News</source></item>
<item><title>[TEST] 东京今日天气晴朗</title><link>https://example.org/a2</link><pubDate>Mon, 30 Nov 2026 09:00:00 GMT</pubDate></item>
</channel></rss>"""

ECB = """KEY,FREQ,CURRENCY,CURRENCY_DENOM,EXR_TYPE,EXR_SUFFIX,TIME_PERIOD,OBS_VALUE
EXR.D.JPY.EUR.SP00.A,D,JPY,EUR,SP00,A,2026-12-02,178.10
EXR.D.CNY.EUR.SP00.A,D,CNY,EUR,SP00,A,2026-12-02,7.7400
EXR.D.KRW.EUR.SP00.A,D,KRW,EUR,SP00,A,2026-12-02,1550.0
EXR.D.USD.EUR.SP00.A,D,USD,EUR,SP00,A,2026-12-02,1.1560
"""


def fake_triage(headlines):
    return [{"i": i, "relevant": "日本" in h and "提醒" in h, "origins": ["CN"] if "提醒" in h else []} for i, h in enumerate(headlines)]


def fake_read(text, published, open_events):
    return {"origins": ["CN"], "kind": "travel", "direction": -1, "persistence": "persistent",
            "features": {"origin_government_action": True, "explicit_travel_warning": True, "transport_action": True,
                         "mass_cancellations_or_boycott": False, "physical_disruption_in_japan": False},
            "category": "official_advisory", "summary_en": "Test: China renews its advice to avoid Japan; airlines extend refunds.",
            "event_date": "2026-11-30", "same_event_as": None, "rationale": "test"}


class FakeBlock(SimpleNamespace):
    pass


def fake_agent_turn(model_name, system, messages, tools, max_tokens=1500):
    if messages[-1]["role"] == "user" and isinstance(messages[-1]["content"], str):
        return SimpleNamespace(stop_reason="tool_use", content=[
            FakeBlock(type="tool_use", id="t1", name="run_scenario", input={"event_cn": -3})])
    payload = json.loads(messages[-1]["content"][0]["content"])
    return SimpleNamespace(stop_reason="end_turn", content=[FakeBlock(type="text", text=f"China arrivals {payload['arrivals_change_pct']['CN']}%")])


@pytest.fixture(scope="module")
def client():
    llm.triage = fake_triage
    llm.read = fake_read
    llm.agent_turn = fake_agent_turn
    llm.write = lambda *a, **k: "Test brief."
    feeds.fetch_all = lambda: (feeds.parse(RSS, "fixture", "zh-CN"), [])
    jobs.refresh_fx = lambda: data_feeds.append_fx(data_feeds.parse_ecb_csv(ECB))
    with TestClient(main.app) as c:
        yield c


def test_health_and_radar(client):
    h = client.get("/api/health").json()
    assert h["ok"] and h["llm"]
    r = client.get("/api/radar").json()
    assert r["board"][0]["origin"] == "CN"
    assert len(r["events"]) >= 17          # corpus loaded into the database


def test_daily_run_creates_event_alert_and_brief(client):
    stats = jobs.daily_run()
    assert "error" not in stats, stats
    assert stats["fx_rows_added"] == 1
    assert stats["relevant"] == 1 and stats["read"] == 1 and len(stats["new_events"]) == 1
    r = client.get("/api/radar").json()
    live = [e for e in r["events"] if e["id"].startswith("L")]
    assert live and live[0]["signed_score"] == -3
    assert r["meta"]["fx_last_date"] == "2026-12-02"
    al = client.get("/api/alerts").json()
    assert any(a["kind"] == "event" for a in al)
    assert client.get("/api/brief").json()["text"] == "Test brief."
    arts = client.get("/api/articles").json()
    assert arts[0]["reading"]["severity"] == 3


def test_second_run_is_idempotent(client):
    stats = jobs.daily_run()
    assert stats["articles_new"] == 0 and stats.get("new_events", []) == []


def test_copilot_streams_tool_chart_and_answer(client):
    res = client.post("/api/chat", json={"messages": [{"role": "user", "content": "What if China issues a travel advisory?"}]})
    evs = [json.loads(l[6:]) for l in res.text.splitlines() if l.startswith("data: ")]
    kinds = [e["type"] for e in evs]
    assert kinds[:3] == ["tool", "chart", "text"] and kinds[-1] == "done"
    assert "China arrivals -" in evs[2]["text"]


def test_tools_endpoint_and_admin(client):
    s = client.get("/api/tools/run_scenario?event_cn=-3").json()
    assert s["arrivals_change_pct"]["CN"] < -20
    assert client.post("/api/admin/run").status_code == 401
    ok = client.post("/api/admin/monthly", headers={"Authorization": "Bearer secret"},
                     json={"kind": "dutyfree", "month": "2026-11", "values": {"sales_bn": 40.0, "shoppers": 420000}})
    assert ok.status_code == 200 and ok.json()["radar"]["last_data_month"] == "2026-10"  # arrivals for Nov still missing


def test_brief_can_be_prompted(client, monkeypatch):
    seen = {}
    def fake_write(model_name, system, user, max_tokens=900):
        seen["user"] = user
        return "Korea first: arrivals up 19% on a year earlier."
    monkeypatch.setattr(llm, "write", fake_write)
    r = client.post("/api/brief", json={"instruction": "Focus on Korea"})
    assert r.status_code == 200 and r.json()["instruction"] == "Focus on Korea"
    assert "Reader's instruction: Focus on Korea" in seen["user"] and "arrivals_projection" in seen["user"]
    assert client.get("/api/brief").json()["text"] != r.json()["text"]  # prompted briefs are not stored as today's brief
    assert client.post("/api/brief", json={"instruction": "x" * 301}).status_code == 413


def test_static_app_is_served(client):
    assert client.get("/").status_code == 200
    assert client.get("/app.html").status_code == 200


def test_first_visit_of_the_day_writes_the_brief(client, monkeypatch):
    from app import config
    calls = []
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setattr(llm, "write", lambda *a, **k: calls.append(1) or "Today's brief by Claude.")
    with db.conn() as c:
        c.execute("DELETE FROM briefs")
    b1 = client.get("/api/brief").json(); b2 = client.get("/api/brief").json()
    assert b1["text"] == "Today's brief by Claude." and b1["model"] != "template"
    assert b2["text"] == b1["text"] and len(calls) == 1      # written once, then reused all day
