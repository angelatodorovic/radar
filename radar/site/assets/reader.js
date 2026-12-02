/* Shock reader: the language model extracts facts; this file turns them into a score.
   The severity rule is identical to pipeline/shock.py. */
window.Reader = (function () {
  const FEATURES = [
    ["origin_government_action", "An origin-market government takes an official step"],
    ["explicit_travel_warning", "Someone with authority or reach tells people to avoid or resume travel"],
    ["transport_action", "Airlines or airports cut, add, refund or close"],
    ["mass_cancellations_or_boycott", "Large-scale cancellations, boycott or booking surge"],
    ["physical_disruption_in_japan", "A disaster or physical event in Japan disrupts travel"],
  ];

  function severity(f) {
    let s = 1;
    if (f.explicit_travel_warning || f.mass_cancellations_or_boycott) s += 1;
    if (f.transport_action) s += 1;
    return Math.min(s, 3);
  }

  function extractJSON(text) {
    const start = text.indexOf("{");
    const end = text.lastIndexOf("}");
    if (start < 0 || end < start) throw new Error("The model did not return JSON.");
    return JSON.parse(text.slice(start, end + 1));
  }

  function validate(r) {
    const okKinds = ["travel", "shopping", "none"];
    if (!Array.isArray(r.origins)) r.origins = [];
    r.origins = r.origins.filter((o) => ["CN", "KR", "TW"].includes(o));
    if (!okKinds.includes(r.kind)) throw new Error("Unexpected kind: " + r.kind);
    r.direction = r.direction >= 0 ? 1 : -1;
    r.persistence = r.persistence === "transient" ? "transient" : "persistent";
    r.features = r.features || {};
    FEATURES.forEach(([k]) => { r.features[k] = Boolean(r.features[k]); });
    return r;
  }

  async function callClaude({ key, model, prompt, text }) {
    const res = await fetch("https://api.anthropic.com/v1/messages", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "x-api-key": key,
        "anthropic-version": "2023-06-01",
        "anthropic-dangerous-direct-browser-access": "true",
      },
      body: JSON.stringify({
        model,
        max_tokens: 600,
        system: prompt,
        messages: [{ role: "user", content: text }],
      }),
    });
    if (!res.ok) {
      let msg = res.status + " " + res.statusText;
      try { const j = await res.json(); msg = (j.error && j.error.message) || msg; } catch (e) { /* keep status */ }
      throw new Error(msg);
    }
    const data = await res.json();
    const out = (data.content || []).filter((c) => c.type === "text").map((c) => c.text).join("");
    return validate(extractJSON(out));
  }

  return { FEATURES, severity, callClaude, validate };
})();
