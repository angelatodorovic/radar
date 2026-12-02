"""Structured data refresh: ECB exchange rates (automatic) and monthly JNTO/JDSA rows (admin upload)."""
from __future__ import annotations

import csv
import io
from datetime import date, timedelta

import httpx
import pandas as pd

from . import config

ECB_URL = ("https://data-api.ecb.europa.eu/service/data/EXR/D.JPY+CNY+KRW+USD.EUR.SP00.A"
           "?startPeriod={start}&format=csvdata")
FX_COLS = ["Date", "JPY per EUR", "CNY per EUR", "KRW per EUR", "USD per EUR (added P2)"]


def parse_ecb_csv(text: str) -> pd.DataFrame:
    df = pd.read_csv(io.StringIO(text))
    df = df[["TIME_PERIOD", "CURRENCY", "OBS_VALUE"]].dropna()
    wide = df.pivot_table(index="TIME_PERIOD", columns="CURRENCY", values="OBS_VALUE").reset_index()
    wide = wide.dropna(subset=["JPY", "CNY", "KRW", "USD"])
    wide.columns.name = None
    return pd.DataFrame({FX_COLS[0]: pd.to_datetime(wide["TIME_PERIOD"]), FX_COLS[1]: wide["JPY"],
                         FX_COLS[2]: wide["CNY"], FX_COLS[3]: wide["KRW"], FX_COLS[4]: wide["USD"]})


def append_fx(new: pd.DataFrame) -> int:
    path = config.DATA_DIR / "raw_fx.csv"
    old = pd.read_csv(path, parse_dates=["Date"])
    add = new[new["Date"] > old["Date"].max()]
    if len(add):
        pd.concat([old, add]).to_csv(path, index=False, date_format="%Y-%m-%d")
    return len(add)


def refresh_fx() -> int:
    path = config.DATA_DIR / "raw_fx.csv"
    last = pd.read_csv(path, parse_dates=["Date"])["Date"].max().date()
    start = (last + timedelta(days=1)).isoformat()
    r = httpx.get(ECB_URL.format(start=start), timeout=config.FETCH_TIMEOUT)
    if r.status_code == 404 or not r.text.strip():  # ECB answers 404 when there is nothing new
        return 0
    r.raise_for_status()
    return append_fx(parse_ecb_csv(r.text))


def upsert_monthly(kind: str, month: str, values: dict, source: str = "") -> None:
    """kind='arrivals': values = {China, South Korea, Taiwan, USA, Total all nationalities}
       kind='dutyfree': values = {sales_bn, shoppers, spend_printed}"""
    first = pd.Timestamp(month + "-01")
    if kind == "arrivals":
        path = config.DATA_DIR / "raw_arrivals.csv"
        df = pd.read_csv(path, parse_dates=[0])
        row = {df.columns[0]: first, "China": values["China"], "South Korea": values["South Korea"], "Taiwan": values["Taiwan"],
               "USA": values["USA"], "Total all nationalities": values["Total all nationalities"],
               df.columns[6]: source, df.columns[7]: values.get("provisional", "")}
    elif kind == "dutyfree":
        path = config.DATA_DIR / "raw_dutyfree.csv"
        df = pd.read_csv(path, parse_dates=[0])
        row = {df.columns[0]: first, df.columns[1]: values["sales_bn"], df.columns[2]: values["shoppers"],
               df.columns[3]: source, df.columns[4]: values.get("spend_printed", ""), df.columns[5]: ""}
    else:
        raise ValueError("kind must be 'arrivals' or 'dutyfree'")
    df = df[df.iloc[:, 0] != first]
    df = pd.concat([df, pd.DataFrame([row])]).sort_values(df.columns[0])
    df.to_csv(path, index=False, date_format="%Y-%m-%d")
