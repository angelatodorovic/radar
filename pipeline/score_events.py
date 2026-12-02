"""Re-run the shock reader on the event corpus with Claude and compare with the stored readings.

Usage:
    export ANTHROPIC_API_KEY=sk-ant-...
    python score_events.py                    # default model
    python score_events.py --model claude-haiku-5-5 --text "外交部提醒中国公民近期避免前往日本"

Prints field-by-field agreement between the model's extraction and data/events.json,
which is how the group verifies the AI-generated columns.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from shock import severity

ROOT = Path(__file__).resolve().parent
PROMPT = (ROOT / "prompt.md").read_text()
FIELDS = ["origin_government_action", "explicit_travel_warning", "transport_action",
          "mass_cancellations_or_boycott", "physical_disruption_in_japan"]


def read(client, model: str, text: str) -> dict:
    msg = client.messages.create(model=model, max_tokens=600, system=PROMPT,
                                 messages=[{"role": "user", "content": text}])
    out = "".join(b.text for b in msg.content if b.type == "text")
    return json.loads(out[out.index("{"): out.rindex("}") + 1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--text", help="Read a single text instead of the corpus")
    args = ap.parse_args()
    try:
        import anthropic
    except ImportError:
        sys.exit("pip install anthropic")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Set ANTHROPIC_API_KEY first.")
    client = anthropic.Anthropic()

    if args.text:
        r = read(client, args.model, args.text)
        r["severity"] = severity(r["features"])
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return

    events = json.loads((ROOT / "data" / "events.json").read_text())["events"]
    agree = {f: 0 for f in FIELDS + ["direction", "kind", "persistence", "severity"]}
    rows = []
    for e in events:
        r = read(client, args.model, e["text"])
        same = {f: r["features"].get(f) == e["features"][f] for f in FIELDS}
        same["direction"] = r.get("direction") == e["direction"]
        same["kind"] = r.get("kind") == e["kind"]
        same["persistence"] = r.get("persistence") == e["persistence"]
        same["severity"] = severity(r["features"]) == severity(e["features"])
        for k, v in same.items():
            agree[k] += v
        rows.append({"id": e["id"], "model": r, "matches": same})
        print(e["id"], "".join("✓" if v else "✗" for v in same.values()))
    n = len(events)
    print("\nAgreement with stored readings:")
    for k, v in agree.items():
        print(f"  {k:32s} {v}/{n}  ({v / n:.0%})")
    (ROOT / "out").mkdir(exist_ok=True)
    (ROOT / "out" / f"rescore_{args.model}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
