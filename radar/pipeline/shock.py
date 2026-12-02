"""Shock index: turns scored news events into a monthly number per origin market.

Severity is a fixed rule applied to the yes/no features the language model
extracts (see score_events.py). Keeping the arithmetic outside the model makes
every score auditable and reproducible in a spreadsheet.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(os.environ.get("RADAR_DATA_DIR", Path(__file__).resolve().parent / "data"))
_PROVIDER = None  # optional callable returning the event list (used by the server)


def set_event_provider(fn) -> None:
    global _PROVIDER
    _PROVIDER = fn
HALF_LIFE = {"transient": 1.0, "persistent": 12.0}  # months, fixed a priori


def severity(f: dict) -> int:
    """1 = news only; +1 if a travel warning or mass cancellations/boycott; +1 if airlines/airports act."""
    s = 1
    if f["explicit_travel_warning"] or f["mass_cancellations_or_boycott"]:
        s += 1
    if f["transport_action"]:
        s += 1
    return min(s, 3)


def load_events(kind: str | None = None) -> list[dict]:
    ev = _PROVIDER() if _PROVIDER else json.loads((DATA / "events.json").read_text())["events"]
    ev = [dict(e) for e in ev]
    for e in ev:
        e["severity"] = severity(e["features"])
        e["signed_score"] = e["direction"] * e["severity"]
    if kind:
        ev = [e for e in ev if e["kind"] == kind]
    return ev


def event_weight(month: pd.Timestamp, e: dict) -> float:
    """Weight of event e in a given month (month = first day)."""
    d = pd.Timestamp(e["date"])
    m0 = d.to_period("M").to_timestamp()
    if month < m0:
        return 0.0
    if "end" in e and month > pd.Timestamp(e["end"]).to_period("M").to_timestamp():
        return 0.0
    if month == m0:
        days = m0.days_in_month
        return (days - d.day + 1) / days  # share of the month after the event
    k = (month.year - m0.year) * 12 + month.month - m0.month
    return 0.5 ** (k / HALF_LIFE[e["persistence"]])


def shock_index(months: pd.DatetimeIndex, origins=("CN", "KR", "TW")) -> pd.DataFrame:
    ev = load_events("travel")
    out = pd.DataFrame(0.0, index=months, columns=[f"S_{o}" for o in origins])
    for e in ev:
        for o in e["origins"]:
            if o not in origins:
                continue
            out[f"S_{o}"] += [e["signed_score"] * event_weight(m, e) for m in months]
    for o in origins:
        out[f"dS_{o}"] = out[f"S_{o}"].diff().fillna(0.0)
    return out
