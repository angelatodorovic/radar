"""Out-of-sample test: does the AI shock signal improve the yen regression?

Same design as the workbook's Forecast_Test sheet:
  train = in-sample months Mar 2015 - Dec 2024 (COVID months excluded)
  test  = Jan 2025 - Aug 2026 (20 months)
Baseline (Part 2):  dlog(y) = month effects + beta * dlog(FX)
Shock model (P3):   ... + gamma * change in the shock index
Two evaluation schemes: fixed (estimate once on train) and expanding
(re-estimate every month with all data available before it, as the live tool would).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from math import erf, sqrt
from pathlib import Path

import numpy as np
import pandas as pd

from core import TEST_START, TRAIN_START, load_monthly, role
from shock import shock_index

import os
OUT = Path(os.environ.get("RADAR_OUT_DIR", Path(__file__).resolve().parent / "out"))
OUT.mkdir(parents=True, exist_ok=True)

# Lunar New Year: 1 if the holiday falls in that month (moves demand between Jan and Feb)
LNY = {2015: 2, 2016: 2, 2017: 1, 2018: 2, 2019: 2, 2020: 1, 2021: 2, 2022: 2,
       2023: 1, 2024: 2, 2025: 1, 2026: 2}
ADVISORY_WINDOW = (pd.Timestamp("2025-11-01"), pd.Timestamp("2026-03-01"))


def build() -> pd.DataFrame:
    m = load_monthly()
    m["role"] = role(m)
    s = shock_index(m.index)
    m = m.join(s)
    m["lny"] = [1.0 if LNY.get(d.year) == d.month else 0.0 for d in m.index]
    m["d_lny"] = m["lny"].diff()
    # Exposure-weighted shock for duty-free targets: weights = origin share of
    # total arrivals in the same month a year earlier (known in real time).
    tot = m["arr_total"].shift(12)
    m["S_w"] = sum(m[f"arr_{o}"].shift(12) / tot * m[f"S_{o}"] for o in ("CN", "KR", "TW"))
    m["S_w"] = m["S_w"].fillna(0.0)
    m["dS_w"] = m["S_w"].diff().fillna(0.0)
    fxmap = {"CN": "dl_jpy_cny", "KR": "dl_jpy_100krw", "TW": "dl_jpy_twd_proxy"}
    m["dl_jpy_twd_proxy"] = np.log(m["jpy_twd_proxy"] / m["jpy_twd_proxy"].shift(1))
    m.attrs["fxmap"] = fxmap
    return m


def design(df: pd.DataFrame, regs: list[str]) -> np.ndarray:
    X = pd.get_dummies(df["cal_month"].astype(int), prefix="m").reindex(
        columns=[f"m_{i}" for i in range(1, 13)], fill_value=0).astype(float)
    for r in regs:
        X[r] = df[r].values
    return X.values


def ols(X, y):
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    return beta


@dataclass
class Spec:
    name: str
    target: str
    regs: list[str]


def forecast(m: pd.DataFrame, spec: Spec, scheme: str) -> pd.Series:
    tr = m[(m["role"] == "Train") & m[spec.target].notna()]
    te = m[(m["role"] == "Test") & m[spec.target].notna()]
    preds = {}
    if scheme == "fixed":
        b = ols(design(tr, spec.regs), tr[spec.target].values)
        p = design(te, spec.regs) @ b
        return pd.Series(p, index=te.index)
    for t in te.index:  # expanding window
        hist = m[(m.index < t) & m["role"].isin(["Train", "Test"]) & m[spec.target].notna()]
        b = ols(design(hist, spec.regs), hist[spec.target].values)
        preds[t] = float((design(m.loc[[t]], spec.regs) @ b)[0])
    return pd.Series(preds)


def norm_cdf(x):
    return 0.5 * (1 + erf(x / sqrt(2)))


def dm_test(e1: np.ndarray, e2: np.ndarray) -> tuple[float, float]:
    """Diebold-Mariano (squared loss, h=1) with Harvey-Leybourne-Newbold correction.
    Positive statistic = model 2 more accurate. One-sided p-value via t(n-1) approx (normal)."""
    d = e1 ** 2 - e2 ** 2
    n = len(d)
    dbar = d.mean()
    var = d.var(ddof=0) / n
    if var <= 0:
        return 0.0, 0.5
    stat = dbar / np.sqrt(var) * np.sqrt((n - 1) / n)
    from scipy import stats  # small-sample t distribution
    p = 1 - stats.t.cdf(stat, df=n - 1)
    return float(stat), float(p)


def evaluate(m, base: Spec, aug: Spec, scheme: str) -> dict:
    y = m.loc[m["role"] == "Test", base.target].dropna()
    pb = forecast(m, base, scheme).reindex(y.index)
    pa = forecast(m, aug, scheme).reindex(y.index)
    eb, ea = (y - pb).values, (y - pa).values
    rm = lambda e: float(np.sqrt(np.mean(e ** 2)))
    win = (y.index >= ADVISORY_WINDOW[0]) & (y.index <= ADVISORY_WINDOW[1])
    dm, p = dm_test(eb, ea)
    return {
        "target": base.target, "scheme": scheme, "n_test": int(len(y)),
        "rmse_no_change": rm(y.values), "rmse_base": rm(eb), "rmse_shock": rm(ea),
        "rmse_reduction_vs_base": 1 - rm(ea) / rm(eb),
        "dm_stat": dm, "dm_p_one_sided": p,
        "window_mean_err_base": float(eb[win].mean()), "window_mean_err_shock": float(ea[win].mean()),
        "window_overforecast_base": int((eb[win] < 0).sum()), "window_overforecast_shock": int((ea[win] < 0).sum()),
        "window_rmse_base": rm(eb[win]), "window_rmse_shock": rm(ea[win]),
        "series": [{"month": d.strftime("%Y-%m"), "actual": float(a), "base": float(b), "shock": float(c)}
                   for d, a, b, c in zip(y.index, y.values, pb.values, pa.values)],
    }


def panel(m: pd.DataFrame, origins=("CN", "KR", "TW"), shock_from=None) -> pd.DataFrame:
    """Stack origins: one row per origin-month, origin-specific month effects and FX slope, pooled gamma."""
    rows = []
    fxmap = m.attrs["fxmap"]
    for o in origins:
        d = pd.DataFrame(index=m.index)
        d["origin"] = o
        d["y"] = m[f"dl_arr_{o}"]
        d["role"] = m["role"]
        d["cal_month"] = m["cal_month"]
        d["fx"] = m[fxmap[o]]
        d["dS"] = m[f"dS_{o}"]
        d["dS1"] = m[f"dS_{o}"].shift(1).fillna(0.0)
        d["d_lny"] = m["d_lny"]
        rows.append(d)
    return pd.concat(rows)


def panel_design(p: pd.DataFrame, use_shock, origins) -> np.ndarray:
    """use_shock: False = baseline; 1 = same-month shock; 2 = same month + one-month lag."""
    cols = []
    for o in origins:
        is_o = (p["origin"] == o).astype(float).values
        for k in range(1, 13):
            cols.append(is_o * (p["cal_month"].values == k))
        cols.append(is_o * p["fx"].values)
        cols.append(is_o * p["d_lny"].values)
    if use_shock:
        cols.append(p["dS"].values)
    if use_shock == 2:
        cols.append(p["dS1"].values)
    return np.column_stack(cols).astype(float)


def panel_eval(m, origins=("CN", "KR", "TW"), scheme="fixed", gamma_from=None, lags=1) -> dict:
    p = panel(m, origins).dropna(subset=["y", "fx"])
    tr = p[p["role"] == "Train"]
    te = p[p["role"] == "Test"]
    res = {}
    if scheme == "fixed":
        bb = ols(panel_design(tr, False, origins), tr["y"].values)
        ba = ols(panel_design(tr, lags, origins), tr["y"].values)
        pb = panel_design(te, False, origins) @ bb
        pa = panel_design(te, lags, origins) @ ba
        gamma = [float(x) for x in ba[-lags:]]
        if gamma_from is not None:  # transfer test: gammas fixed from another estimation
            pa = pb + gamma_from[0] * te["dS"].values + (gamma_from[1] * te["dS1"].values if lags == 2 else 0)
            gamma = list(gamma_from)
    else:
        pb, pa = [], []
        for idx, row in te.iterrows():
            hist = p[(p.index < idx) & p["role"].isin(["Train", "Test"])]
            bb = ols(panel_design(hist, False, origins), hist["y"].values)
            ba = ols(panel_design(hist, lags, origins), hist["y"].values)
            r = te.loc[[idx]]
            r = r[r["origin"] == row["origin"]]
            pb.append(float((panel_design(r, False, origins) @ bb)[0]))
            pa.append(float((panel_design(r, lags, origins) @ ba)[0]))
        pb, pa = np.array(pb), np.array(pa)
        gamma = [float(x) for x in ba[-lags:]]
    y = te["y"].values
    eb, ea = y - pb, y - pa
    rm = lambda e: float(np.sqrt(np.mean(e ** 2)))
    out = {"scheme": scheme, "lags": lags, "gamma": gamma, "rmse_base": rm(eb), "rmse_shock": rm(ea),
           "rmse_reduction_vs_base": 1 - rm(ea) / rm(eb)}
    out["dm_stat"], out["dm_p_one_sided"] = dm_test(eb, ea)
    by = {}
    for o in origins:
        k = (te["origin"] == o).values
        win = k & (te.index >= ADVISORY_WINDOW[0]) & (te.index <= ADVISORY_WINDOW[1])
        by[o] = {"rmse_base": rm(eb[k]), "rmse_shock": rm(ea[k]),
                 "window_mean_err_base": float(eb[win].mean()) if win.any() else None,
                 "window_mean_err_shock": float(ea[win].mean()) if win.any() else None,
                 "series": [{"month": d.strftime("%Y-%m"), "actual": float(a), "base": float(b), "shock": float(c)}
                            for d, a, b, c in zip(te.index[k], y[k], pb[k], pa[k])]}
    out["by_origin"] = by
    return out


def gamma_korea_only(m, lags=2) -> list[float]:
    """Estimate gamma using Korea's training data only (2019 boycott, disasters)."""
    p = panel(m, ("KR",)).dropna(subset=["y", "fx"])
    tr = p[p["role"] == "Train"]
    b = ols(panel_design(tr, lags, ("KR",)), tr["y"].values)
    return [float(x) for x in b[-lags:]]


def main():
    m = build()
    m["dS_w_l1"] = m["dS_w"].shift(1).fillna(0.0)
    res = {"duty_free": {}, "arrivals": {}}
    specs = {"same_month": ["dl_jpy_cny", "dS_w"], "with_lag": ["dl_jpy_cny", "dS_w", "dS_w_l1"]}
    tr = m[m["role"] == "Train"]
    for sname, regs in specs.items():
        res["duty_free"][sname] = []
        for tgt in ["dl_df_sales_bn", "dl_df_shoppers", "dl_spend_per_shopper"]:
            base = Spec("Season + yen", tgt, ["dl_jpy_cny"])
            aug = Spec("Season + yen + shock", tgt, regs)
            for scheme in ("fixed", "expanding"):
                r = evaluate(m, base, aug, scheme)
                b = ols(design(tr, regs), tr[tgt].values)
                r["coefs"] = {k: float(v) for k, v in zip(regs, b[12:])}
                res["duty_free"][sname].append(r)
    for sname, lags in (("same_month", 1), ("with_lag", 2)):
        res["arrivals"][sname] = {sch: panel_eval(m, scheme=sch, lags=lags) for sch in ("fixed", "expanding")}
    gk = gamma_korea_only(m, 2)
    res["arrivals"]["transfer_korea"] = panel_eval(m, scheme="fixed", gamma_from=gk, lags=2)
    res["arrivals"]["gamma_korea_only"] = gk
    (OUT / "backtest.json").write_text(json.dumps(res, indent=1))
    m.to_pickle(OUT / "monthly.pkl")
    return res, m


if __name__ == "__main__":
    r, m = main()
    for sname, lst in r["duty_free"].items():
        for d in lst:
            print(f"{sname:10s} {d['target']:22s} {d['scheme']:9s} base={d['rmse_base']:.4f} shock={d['rmse_shock']:.4f} "
                  f"red={d['rmse_reduction_vs_base']:+.1%} DMp={d['dm_p_one_sided']:.3f} "
                  f"win {d['window_mean_err_base']:+.3f}->{d['window_mean_err_shock']:+.3f}")
    for k, v in r["arrivals"].items():
        if k == "gamma_korea_only":
            print(k, v); continue
        items = v.items() if "rmse_base" not in v else [("fixed", v)]
        for sch, a in items:
            print(k, sch, a["gamma"], f"{a['rmse_base']:.4f}->{a['rmse_shock']:.4f} red={a['rmse_reduction_vs_base']:+.1%} DMp={a['dm_p_one_sided']:.3f}",
                  {o: (round(x['window_mean_err_base'], 3), round(x['window_mean_err_shock'], 3)) for o, x in a['by_origin'].items()})
