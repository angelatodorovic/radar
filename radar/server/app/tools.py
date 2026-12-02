"""Read-only analysis tools over the model. Used by the copilot (Claude tool use) and the API.

Every number the copilot states must come from one of these functions.
"""
from __future__ import annotations

import json
import math

from . import db, model

NAME = {"CN": "Mainland China", "KR": "South Korea", "TW": "Taiwan"}
SERIES = {
    "arrivals_CN": ("arr_CN", "Arrivals from mainland China", "people"),
    "arrivals_KR": ("arr_KR", "Arrivals from South Korea", "people"),
    "arrivals_TW": ("arr_TW", "Arrivals from Taiwan", "people"),
    "arrivals_US": ("arr_US", "Arrivals from the USA", "people"),
    "arrivals_total": ("arr_total", "Arrivals, all nationalities", "people"),
    "dutyfree_sales": ("df_sales_bn", "Duty-free sales at department stores", "¥bn"),
    "dutyfree_shoppers": ("df_shoppers", "Duty-free shoppers", "people"),
    "spend_per_shopper": ("spend_per_shopper", "Spend per duty-free shopper", "¥"),
    "yen_per_yuan": ("jpy_cny", "Yen per yuan", "JPY"),
    "yen_per_100_won": ("jpy_100krw", "Yen per 100 won", "JPY"),
    "yen_per_dollar": ("jpy_usd", "Yen per US dollar", "JPY"),
    "shock_CN": ("S_CN", "Shock index, China", "index"),
    "shock_KR": ("S_KR", "Shock index, Korea", "index"),
    "shock_TW": ("S_TW", "Shock index, Taiwan", "index"),
}


def _pct(v): return round((math.exp(v) - 1) * 100, 1)


def get_status() -> dict:
    p = model.payload()
    n = p["nowcast"][0]
    return {
        "data_through": p["meta"]["last_data_month"], "fx_through": p["meta"]["fx_last_date"],
        "last_pipeline_run": p["meta"].get("last_run"),
        "board": [{k: b[k] for k in ("origin", "name", "status", "shock_level", "arrivals_last", "arrivals_yoy", "fx_yoy")} for b in p["board"]],
        "next_month_forecast": {"month": n["month"], "dutyfree_sales_bn": round(n["sales"]["level"], 2),
                                 "change_vs_previous_month_pct": _pct(n["sales"]["dl"]),
                                 "drivers_pct": {"season": _pct(n["sales"]["season"]), "yen": _pct(n["sales"]["yen"]), "shock": _pct(n["sales"]["shock"])},
                                 "typical_error_pct": round(n["sales"]["band"] * 100, 1)},
    }


def get_series(series: list[str], start: str = "2019-01", end: str = "2030-12") -> dict:
    p = model.payload()
    rows = [r for r in p["monthly"] if start <= r["month"] <= end]
    out, chart = {}, {"type": "line", "x": [r["month"] for r in rows], "series": []}
    for s in series:
        if s not in SERIES:
            out[s] = "unknown series; choose from " + ", ".join(SERIES)
            continue
        col, label, unit = SERIES[s]
        vals = [r.get(col) for r in rows]
        out[s] = {"label": label, "unit": unit, "points": [[m, v] for m, v in zip(chart["x"], vals) if v is not None][-60:]}
        chart["series"].append({"key": s, "name": label, "unit": unit, "data": vals})
    chart["title"] = " vs ".join(x["name"] for x in chart["series"])
    return {"data": out, "_chart": chart}


def run_scenario(yen_change_pct: float = 0.0, event_cn: int = 0, event_kr: int = 0, event_tw: int = 0) -> dict:
    """Two-month effect of a yen move and new events scored -3..+3 per origin. The yen moves spending; events move visitor numbers."""
    p = model.payload()
    dfx = math.log(1 + yen_change_pct / 100)
    sev = {"CN": max(-3, min(3, int(event_cn))), "KR": max(-3, min(3, int(event_kr))), "TW": max(-3, min(3, int(event_tw)))}
    g = p["arrivals_model"]["gamma_korea"]; gs = g[0] + g[1]
    arr = {o: gs * sev[o] for o in sev}  # visitor numbers do not respond to the yen (r = 0.15, n.s.)
    sw = sum(p["weights_last"][o] * sev[o] for o in sev)
    res = {}
    for key, tgt in (("dutyfree_sales", "dl_df_sales_bn"), ("dutyfree_shoppers", "dl_df_shoppers"), ("spend_per_shopper", "dl_spend_per_shopper")):
        c = p["coef"][tgt]
        v = c["beta_yen"] * dfx + (c["gamma0"] + c["gamma1"]) * sw
        res[key] = {"change_pct": _pct(v), "typical_error_pct": round(c["rmse_in_sample"] * math.sqrt(2) * 100, 1)}
    out = {"inputs": {"yen_change_pct": yen_change_pct, "events": sev},
           "arrivals_change_pct": {o: _pct(v) for o, v in arr.items()}, **res,
           "method": "Elasticities estimated on 2015-2026 in-sample months; shock response learned from Korea 2019; duty-free shock weighted by each origin's current share of arrivals."}
    out["_chart"] = {"type": "bar", "title": "Expected change over two months",
                     "labels": ["China arrivals", "Korea arrivals", "Taiwan arrivals", "Duty-free sales", "Spend per shopper"],
                     "values": [out["arrivals_change_pct"]["CN"], out["arrivals_change_pct"]["KR"], out["arrivals_change_pct"]["TW"],
                                res["dutyfree_sales"]["change_pct"], res["spend_per_shopper"]["change_pct"]], "unit": "%"}
    return out


def get_forecast() -> dict:
    p = model.payload()
    return {"months": [{"month": n["month"], "yen_basis": n["fx_basis"],
                        "dutyfree_sales_bn": round(n["sales"]["level"], 2), "sales_change_pct": _pct(n["sales"]["dl"]),
                        "shoppers": round(n["shoppers"]["level"]), "spend_per_shopper_yen": round(n["spend"]["level"]),
                        "drivers_pct": {"season": _pct(n["sales"]["season"]), "yen": _pct(n["sales"]["yen"]), "shock": _pct(n["sales"]["shock"])}}
                       for n in p["nowcast"]],
            "typical_monthly_error_pct": round(p["nowcast"][0]["sales"]["band"] * 100, 1)}


def get_backtest() -> dict:
    p = model.payload(); a = p["backtest"]["arrivals"]
    t = a["transfer_korea"]
    out = {"test_window": p["meta"]["test"],
           "china_arrivals_after_advisory": {"mean_error_yen_model_pct": round(t["by_origin"]["CN"]["window_mean_err_base"] * 100, 1),
                                             "mean_error_with_shock_pct": round(t["by_origin"]["CN"]["window_mean_err_shock"] * 100, 1)},
           "arrivals_pooled_rmse_pct": {"yen_model": round(a["with_lag"]["fixed"]["rmse_base"] * 100, 1),
                                        "with_shock": round(a["with_lag"]["fixed"]["rmse_shock"] * 100, 1),
                                        "dm_p_value": round(a["with_lag"]["fixed"]["dm_p_one_sided"], 2)}}
    for r in p["backtest"]["duty_free"]["with_lag"]:
        if r["scheme"] == "fixed":
            out[r["target"]] = {"rmse_yen_pct": round(r["rmse_base"] * 100, 1), "rmse_shock_pct": round(r["rmse_shock"] * 100, 1),
                                "dm_p_value": round(r["dm_p_one_sided"], 2)}
    out["caveat"] = "One major shock in 20 test months; gains are not statistically significant overall."
    return out


def get_evidence() -> dict:
    p = model.payload(); e = p["evidence"]
    return {k: {"elasticity": round(e[k]["slope"], 2), "r": round(e[k]["r"], 2), "n_months": e[k]["n"], "p_value": e[k]["p"]}
            for k in ("spend_per_shopper", "sales", "shoppers")} | {
        "placebo_us_arrivals_vs_dollar": {"r": round(e["placebo_us"]["r"], 2), "p_value": round(e["placebo_us"]["p"], 2)},
        "hermes_quarters_japan_faster": f'{sum(1 for h in p["hermes"] if h["japan"] > h["apac_ex_japan"])} of {len(p["hermes"])}'}


def search_news(query: str = "", origin: str = "", days: int = 3650, limit: int = 12) -> dict:
    p = model.payload()
    evs = sorted(p["events"], key=lambda e: e["date"], reverse=True)
    q = query.lower().strip()
    if origin:
        evs = [e for e in evs if origin in e["origins"]]
    if q:
        evs = [e for e in evs if any(w in (e["text"] + " " + e["category"]).lower() for w in q.split())] or evs
    events = [{k: e.get(k) for k in ("id", "date", "origins", "kind", "category", "text", "signed_score", "source")} for e in evs[:limit]]
    with db.conn() as c:
        rows = c.execute("SELECT title, source, url, published, lang, reading, event_id FROM articles WHERE triage='relevant' "
                         "ORDER BY published DESC LIMIT 40").fetchall()
    arts = []
    for r in rows:
        rd = json.loads(r["reading"]) if r["reading"] else {}
        if origin and origin not in rd.get("origins", []):
            continue
        if q and not any(w in r["title"].lower() for w in q.split()):
            continue
        arts.append({"title": r["title"], "source": r["source"], "url": r["url"], "published": r["published"][:10],
                     "event_id": r["event_id"], "summary_en": rd.get("summary_en")})
    return {"events": events, "recent_articles": arts[:limit]}


REGISTRY = {
    "get_status": (get_status, "Current status by origin market, data dates and next month's duty-free forecast with its drivers.",
                   {"type": "object", "properties": {}}),
    "get_series": (get_series, "Monthly data series for charts and comparisons. Returns points and draws a chart for the user.",
                   {"type": "object", "properties": {
                       "series": {"type": "array", "items": {"type": "string", "enum": list(SERIES)}, "minItems": 1, "maxItems": 3},
                       "start": {"type": "string", "description": "YYYY-MM"}, "end": {"type": "string", "description": "YYYY-MM"}},
                    "required": ["series"]}),
    "run_scenario": (run_scenario, "What-if: a yen move in % (positive = weaker yen) and new events per origin scored -3 (strong negative, e.g. a travel advisory with airline refunds) to +3. Returns two-month effects with typical errors and draws a chart.",
                     {"type": "object", "properties": {"yen_change_pct": {"type": "number"}, "event_cn": {"type": "integer"},
                                                       "event_kr": {"type": "integer"}, "event_tw": {"type": "integer"}}}),
    "get_forecast": (get_forecast, "Four-month forecast of duty-free sales, shoppers and spend per shopper with driver decomposition.",
                     {"type": "object", "properties": {}}),
    "get_backtest": (get_backtest, "Out-of-sample accuracy of the yen model with and without the shock signal.", {"type": "object", "properties": {}}),
    "get_evidence": (get_evidence, "Statistical evidence: yen elasticities, correlations, placebo test, Hermès home-market check.",
                     {"type": "object", "properties": {}}),
    "search_news": (search_news, "Scored events and recent relevant articles, filterable by keyword and origin (CN, KR, TW).",
                    {"type": "object", "properties": {"query": {"type": "string"}, "origin": {"type": "string", "enum": ["", "CN", "KR", "TW"]}}}),
}


def schemas() -> list[dict]:
    return [{"name": n, "description": d, "input_schema": s} for n, (_, d, s) in REGISTRY.items()]


def call(name: str, args: dict) -> dict:
    fn = REGISTRY[name][0]
    return fn(**(args or {}))
