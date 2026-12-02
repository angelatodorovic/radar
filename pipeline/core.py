"""Core data preparation for the Borrowed Demand Radar.

Rebuilds the workbook's Monthly sheet from the raw CSV exports so every number
in the app can be traced back to GroupC07_P3_Workbook.xlsx.
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(os.environ.get("RADAR_DATA_DIR", Path(__file__).resolve().parent / "data"))

# Period boundaries (Stats!B4:B6 in the workbook)
COVID_START, BOOM_START, BUST_START = 2020, 2023, 2025
TRAIN_START = pd.Timestamp("2015-03-01")
TEST_START = pd.Timestamp("2025-01-01")
TEST_END = pd.Timestamp("2026-08-01")   # evaluation window is fixed; later months are "Live" (used for the forecast, not the test)
ORIGINS = {"CN": "China", "KR": "South Korea", "TW": "Taiwan"}


def period(year: int) -> str:
    if year < COVID_START:
        return "Pre-COVID"
    if year < BOOM_START:
        return "COVID"
    if year < BUST_START:
        return "Boom"
    return "Bust"


def load_monthly() -> pd.DataFrame:
    fx = pd.read_csv(DATA / "raw_fx.csv", parse_dates=["Date"])
    fx.columns = ["date", "jpy_eur", "cny_eur", "krw_eur", "usd_eur"]
    fx["month"] = fx["date"].dt.to_period("M").dt.to_timestamp()
    fxm = fx.groupby("month")[["jpy_eur", "cny_eur", "krw_eur", "usd_eur"]].mean()

    ar = pd.read_csv(DATA / "raw_arrivals.csv", parse_dates=[0])
    ar = ar.iloc[:, :6]
    ar.columns = ["month", "arr_CN", "arr_KR", "arr_TW", "arr_US", "arr_total"]
    ar = ar.set_index("month")

    dfr = pd.read_csv(DATA / "raw_dutyfree.csv", parse_dates=[0])
    dfr = dfr.iloc[:, [0, 1, 2, 4]]
    dfr.columns = ["month", "df_sales_bn", "df_shoppers", "df_spend_printed"]
    dfr = dfr.set_index("month")

    m = ar.join(dfr, how="outer").join(fxm, how="left")
    m = m.sort_index()
    m["year"] = m.index.year
    m["cal_month"] = m.index.month
    m["period"] = m["year"].map(period)
    m["jpy_cny"] = m["jpy_eur"] / m["cny_eur"]
    m["jpy_100krw"] = m["jpy_eur"] / m["krw_eur"] * 100
    m["jpy_twd_proxy"] = m["jpy_eur"] / m["usd_eur"]  # TWD is quasi-pegged to USD; ECB has no TWD rate
    m["jpy_usd"] = m["jpy_eur"] / m["usd_eur"]
    m["spend_per_shopper"] = m["df_sales_bn"] * 1e9 / m["df_shoppers"]

    for col in ["jpy_cny", "jpy_100krw", "jpy_usd", "df_sales_bn", "spend_per_shopper",
                "df_shoppers", "arr_CN", "arr_KR", "arr_TW", "arr_US", "arr_total"]:
        m[f"dl_{col}"] = np.log(m[col] / m[col].shift(1))

    prev_covid = m["period"].shift(1).eq("COVID")
    m["in_sample"] = (~m["period"].eq("COVID")) & (~prev_covid) & m["dl_jpy_cny"].notna() \
        & m["dl_df_sales_bn"].notna() & m["dl_spend_per_shopper"].notna()
    return m


def role(m: pd.DataFrame) -> pd.Series:
    r = pd.Series("", index=m.index)
    r[m["in_sample"] & (m.index >= TRAIN_START) & (m.index < TEST_START)] = "Train"
    r[m["in_sample"] & (m.index >= TEST_START) & (m.index <= TEST_END)] = "Test"
    r[m["in_sample"] & (m.index > TEST_END)] = "Live"
    return r
