"""All calls to Claude live here.

Three jobs, three model settings (config.py):
  triage   - Haiku: is this headline about travel from CN/KR/TW to Japan?   (cheap, high volume)
  read     - Sonnet: extract the five yes/no facts + match to an open event (structured, via a forced tool)
  copilot  - Sonnet: agent with tools over the model (see copilot.py)
Structured outputs use a forced tool call, so the response is always schema-shaped JSON.
"""
from __future__ import annotations

import json
from typing import Any

from . import config

PROMPT_READER = (config.PIPELINE / "prompt.md").read_text()

FEATURES_SCHEMA = {
    "type": "object",
    "properties": {
        "origin_government_action": {"type": "boolean"},
        "explicit_travel_warning": {"type": "boolean"},
        "transport_action": {"type": "boolean"},
        "mass_cancellations_or_boycott": {"type": "boolean"},
        "physical_disruption_in_japan": {"type": "boolean"},
    },
    "required": ["origin_government_action", "explicit_travel_warning", "transport_action",
                 "mass_cancellations_or_boycott", "physical_disruption_in_japan"],
}
READING_TOOL = {
    "name": "record_reading",
    "description": "Record the facts extracted from the news item.",
    "input_schema": {
        "type": "object",
        "properties": {
            "origins": {"type": "array", "items": {"type": "string", "enum": ["CN", "KR", "TW"]}},
            "kind": {"type": "string", "enum": ["travel", "shopping", "none"]},
            "direction": {"type": "integer", "enum": [-1, 1]},
            "persistence": {"type": "string", "enum": ["transient", "persistent"]},
            "features": FEATURES_SCHEMA,
            "category": {"type": "string", "enum": ["official_advisory", "boycott", "diplomatic_dispute", "diplomatic_thaw",
                                                     "natural_disaster", "social_media_rumour", "policy_easing",
                                                     "policy_tightening", "transport", "recovery_signal", "other"]},
            "summary_en": {"type": "string", "description": "One neutral English sentence summarising the event, in your own words."},
            "event_date": {"type": "string", "description": "Date the event happened, YYYY-MM-DD, if stated; else the article date."},
            "same_event_as": {"type": ["string", "null"], "description": "ID of an open event this item reports on, or null if it is new."},
            "rationale": {"type": "string"},
        },
        "required": ["origins", "kind", "direction", "persistence", "features", "category", "summary_en", "event_date",
                     "same_event_as", "rationale"],
    },
}
TRIAGE_TOOL = {
    "name": "record_triage",
    "description": "Mark which headlines are about travel or tourist shopping from mainland China, South Korea or Taiwan to Japan.",
    "input_schema": {
        "type": "object",
        "properties": {
            "items": {"type": "array", "items": {"type": "object", "properties": {
                "i": {"type": "integer"},
                "relevant": {"type": "boolean"},
                "origins": {"type": "array", "items": {"type": "string", "enum": ["CN", "KR", "TW"]}}},
                "required": ["i", "relevant", "origins"]}}
        },
        "required": ["items"],
    },
}
TRIAGE_SYSTEM = (
    "You screen news headlines for a demand early-warning service used by luxury retailers in Japan. "
    "A headline is relevant if it could change whether people from mainland China, South Korea or Taiwan travel to Japan "
    "or how much they spend there: travel advisories, diplomatic disputes or thaws, boycotts, visa or tax-free rules, flight cuts "
    "or additions, disasters or safety scares in Japan, viral rumours. Routine tourism statistics are relevant only if they report "
    "a sharp change. Headlines may be in Chinese, Korean, Japanese or English. Record every headline index."
)


class LLMUnavailable(RuntimeError):
    pass


_client = None


def client():
    global _client
    if not config.ANTHROPIC_API_KEY:
        raise LLMUnavailable("ANTHROPIC_API_KEY is not set")
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    return _client


def _forced(model: str, system: str, user: str, tool: dict, max_tokens: int = 1200) -> dict:
    msg = client().messages.create(
        model=model, max_tokens=max_tokens, system=system, tools=[tool],
        tool_choice={"type": "tool", "name": tool["name"]},
        messages=[{"role": "user", "content": user}],
    )
    for b in msg.content:
        if b.type == "tool_use":
            return b.input
    raise RuntimeError("Model returned no tool call")


def triage(headlines: list[str]) -> list[dict]:
    """Return [{'i', 'relevant', 'origins'}] for a batch of headlines (max ~40)."""
    lines = "\n".join(f"{i}. {h}" for i, h in enumerate(headlines))
    out = _forced(config.MODEL_TRIAGE, TRIAGE_SYSTEM, lines, TRIAGE_TOOL, max_tokens=2000)
    return out.get("items", [])


def read(text: str, published: str, open_events: list[dict]) -> dict:
    """Extract facts from one article and match it to an open event if it reports on one."""
    ev_lines = "\n".join(f"- {e['id']} ({e['date']}, {', '.join(e['origins'])}): {e['text']}" for e in open_events[-25:]) or "none"
    user = (f"Article date: {published}\n\nOpen events (match only if this article reports the same development, "
            f"not merely the same topic):\n{ev_lines}\n\nArticle:\n{text}")
    system = PROMPT_READER + "\n\nUse the record_reading tool. Also give a category, a one-sentence English summary, the event date, and same_event_as."
    return _forced(config.MODEL_READER, system, user, READING_TOOL)


def write(model: str, system: str, user: str, max_tokens: int = 900) -> str:
    msg = client().messages.create(model=model, max_tokens=max_tokens, system=system,
                                   messages=[{"role": "user", "content": user}])
    return "".join(b.text for b in msg.content if b.type == "text")


def agent_turn(model: str, system: str, messages: list[dict], tools: list[dict], max_tokens: int = 1500) -> Any:
    return client().messages.create(model=model, max_tokens=max_tokens, system=system, tools=tools, messages=messages)
