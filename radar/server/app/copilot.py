"""Analyst copilot: Claude as an agent over the model's tools, streamed to the app as server-sent events.

Event types sent to the browser:
  {"type": "tool", "name", "input"}      Claude called a tool (shown as a chip)
  {"type": "chart", "chart"}             a chart produced by a tool
  {"type": "text", "text"}               Claude's answer (one per turn)
  {"type": "done"} / {"type": "error", "message"}
"""
from __future__ import annotations

import json
from datetime import date
from typing import Iterator

from . import config, llm, tools

SYSTEM = f"""You are the analyst copilot inside Borrowed Demand Radar, an early-warning service for the Asia-Pacific teams of
European luxury houses. It tracks whether tourist demand in Japan from mainland China, South Korea and Taiwan is about to move,
and why: the yen (which moves spending per visitor) and political, safety or travel shocks read from news in Chinese, Korean
and Japanese (which move the number of visitors).

Rules:
- Every number you state must come from a tool result in this conversation. Never estimate or recall figures yourself.
- Prefer one or two tool calls, then answer. Charts returned by tools are shown to the user automatically; refer to them, do not describe every point.
- For what-if questions use run_scenario. A government travel advisory with airline refunds is about -3; a diplomatic protest -1; a reopening or visa easing +1 to +2.
- Always give the typical error next to a forecast, and say plainly when the model cannot answer (for example, nationality splits of duty-free sales are not in the data).
- When you cite an event, give its ID and date.
- Answer like a sharp analyst briefing a busy executive: short paragraphs, the conclusion first, then what to check or do. Use the user's language.
Today is {date.today().isoformat()}."""


def run(messages: list[dict], max_steps: int = 5) -> Iterator[dict]:
    convo = [{"role": m["role"], "content": m["content"]} for m in messages if m.get("content")]
    try:
        for _ in range(max_steps):
            resp = llm.agent_turn(config.MODEL_COPILOT, SYSTEM, convo, tools.schemas())
            texts = [b.text for b in resp.content if b.type == "text" and b.text.strip()]
            calls = [b for b in resp.content if b.type == "tool_use"]
            if texts:
                yield {"type": "text", "text": "\n\n".join(texts)}
            if resp.stop_reason != "tool_use" or not calls:
                break
            convo.append({"role": "assistant", "content": [
                {"type": "text", "text": b.text} if b.type == "text" else {"type": "tool_use", "id": b.id, "name": b.name, "input": b.input}
                for b in resp.content if b.type in ("text", "tool_use") and (b.type != "text" or b.text.strip())]})
            results = []
            for call in calls:
                yield {"type": "tool", "name": call.name, "input": call.input}
                try:
                    out = tools.call(call.name, call.input)
                except Exception as ex:
                    out = {"error": str(ex)}
                chart = out.pop("_chart", None) if isinstance(out, dict) else None
                if chart:
                    yield {"type": "chart", "chart": chart}
                results.append({"type": "tool_result", "tool_use_id": call.id, "content": json.dumps(out, default=str)[:12000]})
            convo.append({"role": "user", "content": results})
        yield {"type": "done"}
    except llm.LLMUnavailable as ex:
        yield {"type": "error", "message": f"The copilot needs an Anthropic API key on the server ({ex})."}
    except Exception as ex:
        cause = ex.__cause__ or ex.__context__
        yield {"type": "error", "message": f"{ex}" + (f" ({type(cause).__name__}: {cause})" if cause else "")}
