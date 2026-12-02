/* Analyst copilot UI. Three engines, chosen automatically:
   1. live    - the server runs Claude with tools (/api/chat, streamed)
   2. browser - no server but an API key in this browser: the same agent loop runs here, tools in core.js
   3. offline - neither: a small router answers the suggested questions with the same tools, clearly labelled */
window.Copilot = (function () {
  "use strict";
  const { f, el, state, tools, TOOL_SCHEMAS, store } = R;
  const SUGG = [
    "What should the APAC team watch this month?",
    "What happens if Beijing lifts the travel advisory?",
    "How much would a 10% stronger yen cost us?",
    "Did the AI signal beat the yen model after the advisory?",
    "Show China arrivals against the yuan since 2024",
    "Which events moved Korean demand?",
  ];
  const SYSTEM = `You are the analyst copilot inside Borrowed Demand Radar, an early-warning service for the Asia-Pacific teams of European luxury houses. It tracks whether tourist demand in Japan from mainland China, South Korea and Taiwan is about to move, and why: the yen (which moves spending per visitor) and political, safety or travel shocks read from news (which move the number of visitors).
Rules: every number you state must come from a tool result in this conversation. Prefer one or two tool calls, then answer. Charts returned by tools are shown automatically. For what-ifs use run_scenario (a travel advisory with airline refunds is about -3; a diplomatic protest -1; a reopening or visa easing +1 to +2). Give the typical error next to forecasts. Cite events by ID and date. Answer like a sharp analyst briefing an executive: conclusion first, short paragraphs, then what to check. Use the user's language. Today is ${new Date().toISOString().slice(0, 10)}.`;
  let history = [];
  let busy = false;

  // ---------- rendering ----------
  function md(text) {
    const esc = f.esc(text);
    const inline = (s) => s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    return esc.split(/\n{2,}/).map((blk) => {
      const lines = blk.split("\n");
      if (lines.every((l) => /^\s*[-•*]\s+/.test(l))) return "<ul>" + lines.map((l) => "<li>" + inline(l.replace(/^\s*[-•*]\s+/, "")) + "</li>").join("") + "</ul>";
      return "<p>" + inline(lines.join("<br>")) + "</p>";
    }).join("");
  }
  const TOOL_LABEL = { get_status: "Checked status", get_series: "Pulled data", run_scenario: "Ran scenario", get_forecast: "Read forecast", get_backtest: "Checked backtest", get_evidence: "Checked evidence", search_news: "Searched signals" };
  function bot() {
    const m = document.createElement("div"); m.className = "msg bot";
    m.innerHTML = '<div class="chips"></div><div class="charts"></div><div class="bubble"><span class="typing"><i></i><i></i><i></i></span></div><div class="note"></div>';
    el("chat").appendChild(m); m.scrollIntoView({ block: "end", behavior: "smooth" });
    let texts = [];
    return {
      tool(name, input) {
        const args = Object.entries(input || {}).filter(([, v]) => v !== "" && v != null && !(Array.isArray(v) && !v.length)).map(([k, v]) => `${k.replace(/_/g, " ")} ${Array.isArray(v) ? v.join(", ") : v}`).join(", ");
        m.querySelector(".chips").insertAdjacentHTML("beforeend", `<span class="chip"><svg viewBox="0 0 24 24"><path d="M14 7l3 3-7 7H7v-3z"/></svg>${TOOL_LABEL[name] || name}${args ? ": " + f.esc(args) : ""}</span>`);
      },
      chart(spec) {
        const box = document.createElement("div"); box.className = "chart"; m.querySelector(".charts").appendChild(box);
        requestAnimationFrame(() => R.renderSpec(box, spec));
      },
      text(t) { texts.push(t); m.querySelector(".bubble").innerHTML = md(texts.join("\n\n")); m.scrollIntoView({ block: "end", behavior: "smooth" }); },
      note(t) { m.querySelector(".note").textContent = t; },
      error(t) { m.querySelector(".bubble").innerHTML = `<p class="worse">${f.esc(t)}</p>`; },
      done() { const b = m.querySelector(".bubble"); if (b.querySelector(".typing")) b.innerHTML = md(texts.join("\n\n") || "No answer."); return texts.join("\n\n"); },
    };
  }

  // ---------- engines ----------
  async function liveEngine(msgs, ui) {
    const res = await fetch(R.API + "/api/chat", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ messages: msgs }) });
    if (!res.ok || !res.body) throw new Error("Server answered " + res.status);
    const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = "";
    for (;;) {
      const { value, done } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const line = buf.slice(0, i).trim(); buf = buf.slice(i + 2);
        if (!line.startsWith("data:")) continue;
        const ev = JSON.parse(line.slice(5));
        if (ev.type === "tool") ui.tool(ev.name, ev.input);
        else if (ev.type === "chart") ui.chart(ev.chart);
        else if (ev.type === "text") ui.text(ev.text);
        else if (ev.type === "error") ui.error(ev.message);
      }
    }
    ui.note(`Claude (${(state.health && state.health.models.copilot) || "server"}) with the Radar's tools`);
  }

  async function browserEngine(msgs, ui, key) {
    const convo = msgs.map((m) => ({ role: m.role, content: m.content }));
    for (let step = 0; step < 5; step++) {
      const r = await fetch("https://api.anthropic.com/v1/messages", { method: "POST",
        headers: { "content-type": "application/json", "x-api-key": key, "anthropic-version": "2023-06-01", "anthropic-dangerous-direct-browser-access": "true" },
        body: JSON.stringify({ model: store.get("bdr_model") || "claude-sonnet-5-5", max_tokens: 1500, system: SYSTEM, tools: TOOL_SCHEMAS, messages: convo }) });
      if (!r.ok) { let m = r.status + ""; try { m = (await r.json()).error.message; } catch (e) { /* keep */ } throw new Error(m); }
      const d = await r.json();
      d.content.filter((b) => b.type === "text" && b.text.trim()).forEach((b) => ui.text(b.text));
      const calls = d.content.filter((b) => b.type === "tool_use");
      if (d.stop_reason !== "tool_use" || !calls.length) break;
      convo.push({ role: "assistant", content: d.content.filter((b) => b.type === "tool_use" || (b.type === "text" && b.text.trim())) });
      const results = calls.map((c) => {
        ui.tool(c.name, c.input);
        let out; try { out = tools[c.name](c.input || {}); } catch (e) { out = { error: e.message }; }
        if (out && out._chart) { ui.chart(out._chart); delete out._chart; }
        return { type: "tool_result", tool_use_id: c.id, content: JSON.stringify(out).slice(0, 12000) };
      });
      convo.push({ role: "user", content: results });
    }
    ui.note("Claude, called from this browser with your key, using the Radar's tools");
  }

  function offlineEngine(q, ui) {
    const t = q.toLowerCase();
    const run = (name, args) => { ui.tool(name, args); const out = tools[name](args); if (out._chart) ui.chart(out._chart); return out; };
    const num = (t.match(/(\d+(?:\.\d+)?)\s*%/) || [])[1];
    const origin = /korea|korean|한국/.test(t) ? "KR" : /taiwan|台灣|台湾/.test(t) ? "TW" : "CN";
    let text;
    if (/lift|reopen|resum|end(s|ed)? the|恢复|解除/.test(t)) {
      const s = run("run_scenario", { [`event_${origin.toLowerCase()}`]: 2 });
      text = `If the advisory is lifted, the model expects **${R.NAME[origin]} arrivals ${s.arrivals_change_pct[origin] > 0 ? "+" : ""}${s.arrivals_change_pct[origin]}%** over two months, and duty-free sales ${s.dutyfree_sales.change_pct > 0 ? "+" : ""}${s.dutyfree_sales.change_pct}% (typical error ±${s.dutyfree_sales.typical_error_pct}%).\n\nThe sales effect is small because ${R.NAME[origin]} is now only ${Math.round(state.D.weights_last[origin] * 100)}% of arrivals. Six months into the 2019 Korean boycott, Korean arrivals were still 59% below a year earlier, so treat a lift as the start of a slow return, not a switch. Check: replenishment for Ginza and Shinsaibashi flagships two months out, and brief home-market stores that some clients will shop in Japan again.`;
    } else if (/advisory|boycott|ban|sanction|warning/.test(t)) {
      const s = run("run_scenario", { [`event_${origin.toLowerCase()}`]: -3 });
      text = `A full travel advisory with airline refunds would cut **${R.NAME[origin]} arrivals by about ${Math.abs(s.arrivals_change_pct[origin])}%** over two months, based on how Korean travel responded in 2019. Duty-free sales: ${s.dutyfree_sales.change_pct}% (typical error ±${s.dutyfree_sales.typical_error_pct}%).`;
    } else if (/yen|円|엔|currency|stronger|weaker/.test(t)) {
      const pctv = num ? +num : 10, stronger = !/weaker/.test(t);
      const s = run("run_scenario", { yen_change_pct: stronger ? -pctv : pctv });
      text = `A ${pctv}% ${stronger ? "stronger" : "weaker"} yen moves **spend per shopper ${s.spend_per_shopper.change_pct > 0 ? "+" : ""}${s.spend_per_shopper.change_pct}%** and duty-free sales ${s.dutyfree_sales.change_pct > 0 ? "+" : ""}${s.dutyfree_sales.change_pct}% (typical error ±${s.dutyfree_sales.typical_error_pct}%). Visitor numbers barely react to the currency: the yen changes what people spend, not whether they come.`;
    } else if (/beat|backtest|accura|test|did the/.test(t)) {
      const b = run("get_backtest", {});
      text = `After the November 2025 advisory the yen model over-forecast Chinese arrivals by **${Math.abs(b.china_arrivals_after_advisory.mean_error_yen_model_pct)}% a month**. With the AI shock signal, learned only from Korea's 2019 boycott, the error is **${b.china_arrivals_after_advisory.mean_error_with_shock_pct}%**.\n\nAcross all three markets, typical error falls from ${b.arrivals_pooled_rmse_pct.yen_model}% to ${b.arrivals_pooled_rmse_pct.with_shock}% (p = ${b.arrivals_pooled_rmse_pct.dm_p_value}). ${b.caveat}`;
    } else if (/show|chart|against|versus| vs /.test(t)) {
      run("get_series", { series: ["arrivals_CN", "yen_per_yuan"], start: "2024-01" });
      const st = tools.get_status();
      text = `Both series are indexed to 100 in January 2024. The yen kept getting cheaper for Chinese shoppers through 2026, yet arrivals from China fell ${f.pct(st.board[0].arrivals_yoy, 0)} on a year earlier by ${f.month(st.data_through)}. That gap is the shock signal at work: politics, not price.`;
    } else if (/event|news|signal|happen/.test(t)) {
      const s = run("search_news", { origin });
      text = `Events that moved ${R.NAME[origin]} demand, newest first:\n\n` + s.events.slice(0, 5).map((e) => `- **${e.id}** (${e.date}, score ${e.signed_score > 0 ? "+" : ""}${e.signed_score}): ${e.text}`).join("\n");
    } else {
      const s = run("get_status", {}); const n = s.next_month_forecast;
      const lead = s.board.find((b) => b.status === "Leaving") || s.board[0];
      text = `**${lead.name} is the market to watch**: status ${lead.status.toLowerCase()}, arrivals ${f.pct(lead.arrivals_yoy, 0)} on a year earlier, shock index ${lead.shock_level.toFixed(1)}.\n\nDuty-free sales are expected at **¥${n.dutyfree_sales_bn}bn in ${f.month(n.month)}** (season ${n.drivers_pct.season}%, yen ${n.drivers_pct.yen}%, shocks ${n.drivers_pct.shock}%; typical error ±${n.typical_error_pct}%).\n\n` +
        s.board.filter((b) => b !== lead).map((b) => `- ${b.name}: ${b.status.toLowerCase()}, arrivals ${f.pct(b.arrivals_yoy, 0)} on a year earlier`).join("\n") +
        `\n\nCheck: hold Japan replenishment until the next arrivals release; Korean and Taiwanese demand is carrying the stores.`;
    }
    ui.text(text);
    ui.note("Offline demo: computed by the app's own tools, without Claude. Run the server, or add an API key in Signals, for Claude's answers to any question.");
  }

  async function ask(q) {
    if (busy || !q.trim()) return;
    busy = true; el("cp-send").disabled = true;
    el("chat-empty").hidden = true;
    const u = document.createElement("div"); u.className = "msg user"; u.textContent = q; el("chat").appendChild(u);
    history.push({ role: "user", content: q });
    const ui = bot();
    try {
      const key = store.get("bdr_key");
      if (state.mode === "live" && state.health && state.health.llm) await liveEngine(history.slice(-12), ui);
      else if (key) await browserEngine(history.slice(-12), ui, key);
      else offlineEngine(q, ui);
    } catch (e) {
      ui.error("Could not answer: " + e.message + (state.mode !== "live" ? ". Falling back to the offline demo." : ""));
      if (state.mode !== "live") offlineEngine(q, bot());
    }
    history.push({ role: "assistant", content: ui.done() || "(answer shown above)" });
    busy = false; el("cp-send").disabled = false;
  }

  function mount() {
    const mode = state.mode === "live" && state.health.llm ? "Live: Claude on the server with the Radar's tools." : store.get("bdr_key") ? "Claude from this browser with your API key." : "Offline demo. Suggested questions are answered by the model's tools; start the server for open questions.";
    el("cp-mode").textContent = mode;
    el("sugg").innerHTML = SUGG.map((s) => `<button type="button">${f.esc(s)}</button>`).join("");
    el("sugg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) ask(b.textContent); });
    el("composer").addEventListener("submit", (e) => { e.preventDefault(); const v = el("cp-input").value; el("cp-input").value = ""; ask(v); });
    el("cp-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); el("composer").requestSubmit(); } });
    el("cp-input").addEventListener("input", (e) => { e.target.style.height = "auto"; e.target.style.height = Math.min(160, e.target.scrollHeight) + "px"; });
    el("cp-clear").addEventListener("click", () => { history = []; el("chat").querySelectorAll(".msg").forEach((m) => m.remove()); el("chat-empty").hidden = false; });
  }
  return { mount, ask };
})();
