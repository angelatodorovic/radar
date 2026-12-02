"""Export everything the web app needs into site/data/radar.json.

Run:  python backtest.py && python export.py
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

import backtest as B
from core import DATA as DATA_DIR
from shock import load_events, severity, HALF_LIFE

ROOT = Path(__file__).resolve().parent
SITE = ROOT.parent / "site" / "data"
SITE.mkdir(parents=True, exist_ok=True)


def r_and_p(x, y):
    from scipy import stats
    ok = x.notna() & y.notna()
    r, p = stats.pearsonr(x[ok], y[ok])
    return float(r), float(p), int(ok.sum())


def seasonal_adjust(m, col):
    s = m.loc[m["in_sample"], col]
    means = s.groupby(m.loc[m["in_sample"], "cal_month"]).mean()
    return (m[col] - m["cal_month"].map(means)).where(m["in_sample"])


def num(v):
    if v is None or (isinstance(v, float) and (np.isnan(v) or np.isinf(v))):
        return None
    return round(float(v), 6)


def build_payload(write_files: bool = False) -> dict:
    res, m = B.main()
    fx_ins = m["dl_jpy_cny"].where(m["in_sample"])

    # ---------- evidence: yen vs spending (monthly log changes, seasonally adjusted) ----------
    ev = {}
    for key, col in [("spend_per_shopper", "dl_spend_per_shopper"), ("sales", "dl_df_sales_bn"),
                     ("shoppers", "dl_df_shoppers")]:
        y = seasonal_adjust(m, col)
        r, p, n = r_and_p(fx_ins, y)
        ok = fx_ins.notna() & y.notna()
        slope, icpt = np.polyfit(fx_ins[ok], y[ok], 1)
        ev[key] = {"r": r, "p": p, "n": n, "slope": float(slope), "intercept": float(icpt), "r2": r * r,
                   "points": [{"month": d.strftime("%Y-%m"), "x": num(a), "y": num(b)}
                              for d, a, b in zip(m.index[ok], fx_ins[ok], y[ok])]}
    us = seasonal_adjust(m, "dl_arr_US")
    r, p, n = r_and_p(m["dl_jpy_usd"].where(m["in_sample"]), us)
    ev["placebo_us"] = {"r": r, "p": p, "n": n}
    # rolling 24-month windows (>=18 sample months)
    y = seasonal_adjust(m, "dl_spend_per_shopper")
    roll = []
    for i in range(24, len(m) + 1):
        w = slice(i - 24, i)
        xx, yy = fx_ins.iloc[w], y.iloc[w]
        ok = xx.notna() & yy.notna()
        if ok.sum() >= 18:
            roll.append({"month": m.index[i - 1].strftime("%Y-%m"), "r": float(np.corrcoef(xx[ok], yy[ok])[0, 1])})
    ev["rolling"] = roll

    # ---------- Hermès home-market check ----------
    h = pd.read_csv(DATA_DIR / "raw_hermes.csv")
    h = h[h.iloc[:, 0].astype(str).str.match(r"^\d{4}Q\d$")]
    hermes = [{"quarter": q, "japan": num(j), "apac_ex_japan": num(a)}
              for q, j, a in zip(h.iloc[:, 0], h["Japan growth, constant FX"], h["APAC excl. Japan growth, constant FX"])]

    # ---------- monthly series ----------
    cols = {"jpy_cny": "jpy_cny", "jpy_100krw": "jpy_100krw", "jpy_usd": "jpy_usd",
            "arr_CN": "arr_CN", "arr_KR": "arr_KR", "arr_TW": "arr_TW", "arr_US": "arr_US", "arr_total": "arr_total",
            "df_sales_bn": "df_sales_bn", "df_shoppers": "df_shoppers", "spend_per_shopper": "spend_per_shopper",
            "S_CN": "S_CN", "S_KR": "S_KR", "S_TW": "S_TW", "S_w": "S_w"}
    monthly = []
    for d, row in m.iterrows():
        rec = {"month": d.strftime("%Y-%m"), "period": row["period"], "role": row["role"]}
        for k, c in cols.items():
            rec[k] = num(row[c])
        monthly.append(rec)

    # ---------- coefficients for scenarios + nowcast ----------
    tr = m[m["role"] == "Train"]
    allin = m[m["role"].isin(["Train", "Test", "Live"])]
    m["dS_w_l1"] = m["dS_w"].shift(1).fillna(0.0)
    coef = {}
    for tgt in ["dl_df_sales_bn", "dl_df_shoppers", "dl_spend_per_shopper"]:
        regs = ["dl_jpy_cny", "dS_w", "dS_w_l1"]
        b = B.ols(B.design(allin.assign(dS_w_l1=m["dS_w_l1"]), regs), allin[tgt].values)
        resid = allin[tgt].values - B.design(allin.assign(dS_w_l1=m["dS_w_l1"]), regs) @ b
        coef[tgt] = {"season": [float(x) for x in b[:12]], "beta_yen": float(b[12]), "gamma0": float(b[13]),
                     "gamma1": float(b[14]), "rmse_in_sample": float(np.sqrt(np.mean(resid ** 2)))}
    # arrival FX betas per origin (panel baseline, all in-sample months)
    pnl = B.panel(m).dropna(subset=["y", "fx"])
    pin = pnl[pnl["role"].isin(["Train", "Test", "Live"])]
    bb = B.ols(B.panel_design(pin, 2, ("CN", "KR", "TW")), pin["y"].values)
    arr = {}
    for i, o in enumerate(("CN", "KR", "TW")):
        arr[o] = {"season": [float(x) for x in bb[i * 14:i * 14 + 12]], "beta_fx": float(bb[i * 14 + 12]),
                  "beta_lny": float(bb[i * 14 + 13])}
    arr["gamma_pooled"] = [float(bb[-2]), float(bb[-1])]
    arr["gamma_korea"] = res["arrivals"]["gamma_korea_only"]

    # ---------- nowcast: next months after the last duty-free observation ----------
    last = m[["df_sales_bn", "df_shoppers", "arr_CN", "arr_KR", "arr_TW", "arr_total"]].dropna().index.max()  # last fully observed month
    fx_daily = pd.read_csv(DATA_DIR / "raw_fx.csv", parse_dates=["Date"])
    fx_daily["jpy_cny"] = fx_daily.iloc[:, 1] / fx_daily.iloc[:, 2]
    fx_last_date = fx_daily["Date"].max()
    horizon = pd.date_range(last + pd.offsets.MonthBegin(1), periods=4, freq="MS")
    from shock import shock_index
    full_idx = m.index.union(horizon)
    s_full = shock_index(full_idx)
    tot = m["arr_total"]
    w_last = {o: float(m[f"arr_{o}"].loc[last] / tot.loc[last]) for o in ("CN", "KR", "TW")}
    S_w_f = sum(w_last[o] * s_full[f"S_{o}"] for o in ("CN", "KR", "TW"))
    dS_w_f = S_w_f.diff().fillna(0.0)
    nowcast = []
    prev_fx = m.loc[last, "jpy_cny"]
    level = {"sales": m.loc[last, "df_sales_bn"], "shoppers": m.loc[last, "df_shoppers"],
             "spend": m.loc[last, "spend_per_shopper"]}
    for t in horizon:
        mfx = fx_daily[(fx_daily["Date"] >= t) & (fx_daily["Date"] < t + pd.offsets.MonthBegin(1))]["jpy_cny"]
        fx_now = float(mfx.mean()) if len(mfx) else float(prev_fx)
        dfx = float(np.log(fx_now / prev_fx))
        rec = {"month": t.strftime("%Y-%m"), "fx_basis": "ECB daily average" if len(mfx) else "held at last rate",
               "jpy_cny": fx_now, "dl_fx": dfx, "dS_w": float(dS_w_f.loc[t]),
               "dS_w_l1": float(dS_w_f.shift(1).fillna(0).loc[t])}
        for key, tgt, lvl in (("sales", "dl_df_sales_bn", "sales"), ("shoppers", "dl_df_shoppers", "shoppers"),
                              ("spend", "dl_spend_per_shopper", "spend")):
            c = coef[tgt]
            season = c["season"][t.month - 1]
            yen = c["beta_yen"] * dfx
            shock = c["gamma0"] * rec["dS_w"] + c["gamma1"] * rec["dS_w_l1"]
            dl = season + yen + shock
            level[lvl] = level[lvl] * np.exp(dl)
            rec[key] = {"dl": dl, "season": season, "yen": yen, "shock": shock, "level": float(level[lvl]),
                        "band": c["rmse_in_sample"]}
        nowcast.append(rec)
        prev_fx = fx_now

    # ---------- arrivals projection: months JNTO has not published yet, up to the current month ----------
    now_m = pd.Timestamp.now().to_period("M").to_timestamp()
    proj_months = [t for t in horizon if t <= now_m]
    g0, g1 = arr["gamma_korea"]
    dS = {o: s_full[f"S_{o}"].diff().fillna(0.0) for o in ("CN", "KR", "TW")}
    lny = lambda t: 1.0 if B.LNY.get(t.year) == t.month else 0.0
    lvl = {o: float(m.loc[last, f"arr_{o}"]) for o in ("CN", "KR", "TW")}
    arrivals_proj = []
    for t in proj_months:
        rec = {"month": t.strftime("%Y-%m"), "proj": True}
        prev_t = t - pd.offsets.MonthBegin(1)
        for o in ("CN", "KR", "TW"):
            a = arr[o]
            dl = (a["season"][t.month - 1] + a["beta_lny"] * (lny(t) - lny(prev_t))
                  + g0 * float(dS[o].loc[t]) + g1 * float(dS[o].loc[prev_t]))   # no FX term: visitor numbers do not respond to the yen
            lvl[o] *= float(np.exp(dl))
            rec[f"arr_{o}"] = round(lvl[o])
            rec[f"S_{o}"] = num(s_full[f"S_{o}"].loc[t])
        arrivals_proj.append(rec)

    # ---------- departure board: status per origin ----------
    board = []
    for o, name in (("CN", "Mainland China"), ("KR", "South Korea"), ("TW", "Taiwan")):
        S_now = round(float(s_full[f"S_{o}"].loc[horizon[0]]), 3) + 0.0
        S_now = 0.0 if abs(S_now) < 0.05 else S_now
        a = m[f"arr_{o}"]
        yoy = float(a.loc[last] / a.loc[last - pd.DateOffset(years=1)] - 1)
        fxcol = {"CN": "jpy_cny", "KR": "jpy_100krw", "TW": "jpy_usd"}[o]
        fx_yoy = float(m.loc[last, fxcol] / m.loc[last - pd.DateOffset(years=1), fxcol] - 1)
        if S_now <= -2:
            status = "Leaving"
        elif S_now <= -0.75:
            status = "Watch"
        elif S_now >= 0.75:
            status = "Arriving"
        else:
            status = "Stable"
        recent = [e for e in load_events("travel") if o in e["origins"]]
        recent = sorted(recent, key=lambda e: e["date"])[-1]
        board.append({"origin": o, "name": name, "status": status, "shock_level": S_now,
                      "arrivals_last": float(a.loc[last]), "arrivals_yoy": yoy, "fx_yoy": fx_yoy,
                      "fx_label": {"CN": "JPY per CNY", "KR": "JPY per 100 KRW", "TW": "JPY per USD (TWD proxy)"}[o],
                      "share_of_arrivals": w_last[o], "last_event": recent["id"]})

    # ---------- price advantage index (list prices held fixed) ----------
    base = m.loc[(m.index.year >= 2015) & (m.index.year <= 2019)]
    pai = {}
    for o, fxcol in (("CN", "jpy_cny"), ("KR", "jpy_100krw"), ("TW", "jpy_usd")):
        b0 = base[fxcol].mean()
        pai[o] = [{"month": d.strftime("%Y-%m"), "advantage": num(1 - b0 / v)} for d, v in m[fxcol].items() if pd.notna(v)]

    events = load_events()
    for e in events:
        e["half_life_months"] = HALF_LIFE[e["persistence"]]

    out = {
        "meta": {"generated": pd.Timestamp.now().strftime("%Y-%m-%d"), "last_data_month": last.strftime("%Y-%m"),
                 "fx_last_date": fx_last_date.strftime("%Y-%m-%d"),
                 "train": "Mar 2015 - Dec 2024 (COVID months excluded)", "test": "Jan 2025 - Aug 2026",
                 "prompt": (ROOT / "prompt.md").read_text()},
        "monthly": monthly, "events": events, "evidence": ev, "hermes": hermes,
        "backtest": res, "coef": coef, "arrivals_model": arr, "nowcast": nowcast, "board": board,
        "price_advantage": pai, "weights_last": w_last, "arrivals_proj": arrivals_proj,
    }
    out = json.loads(json.dumps(out, default=float))
    return out


def main():
    out = build_payload()
    (SITE / "radar.json").write_text(json.dumps(out, separators=(",", ":")))
    print("wrote", SITE / "radar.json", round((SITE / "radar.json").stat().st_size / 1024), "KB")


if __name__ == "__main__":
    main()
