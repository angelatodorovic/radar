/* Borrowed Demand Radar app: routing, views, PWA install and push. */
(function () {
  "use strict";
  const { C, NAME, ORIGINS, f, el, baseOpt, chart, line, covidArea, state, api, store } = R;
  const pct = f.pct, lp = f.lp, k = f.k, sgn = f.sgn, monthName = f.month, esc = f.esc, int = f.int;
  let D = null;

  const VIEWS = ["today", "copilot", "signals", "forecast", "evidence", "how", "settings"];
  const RENDER = { today: renderToday, copilot: () => Copilot.mount(), signals: renderSignals, forecast: renderForecast, evidence: renderEvidence, how: renderHow, settings: renderSettings };
  const rendered = {};
  function route() {
    const v = (location.hash || "#today").slice(1);
    const view = VIEWS.includes(v) ? v : "today";
    document.querySelectorAll(".view").forEach((s) => s.classList.toggle("active", s.id === "view-" + view));
    document.querySelectorAll("#nav a, #tabbar a").forEach((a) => a.setAttribute("aria-current", a.dataset.v === view ? "page" : "false"));
    if (!rendered[view]) { RENDER[view](); rendered[view] = true; }
    requestAnimationFrame(R.resizeAll);
    window.scrollTo(0, 0);
  }
  function seg(id, onChange) {
    const g = el(id);
    g.addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      g.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false"));
      onChange(b.dataset.v);
    });
    return () => g.querySelector('[aria-pressed="true"]').dataset.v;
  }

  // =====================================================================
  // TODAY
  // =====================================================================
  async function renderToday() {
    el("today-date").textContent = new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
    // brief
    todayBrief = { text: templateBrief(), model: "template" };
    showBrief(todayBrief);
    wireBriefAsk();
    if (state.mode === "live") {
      if (state.health && state.health.llm) { el("brief").classList.add("is-busy"); el("brief-meta").innerHTML = `<span class="ai">Claude is writing today's brief…</span>`; }
      api("/api/brief").then((b) => { if (b && b.text && !el("brief").dataset.custom) { todayBrief = b; showBrief(b); } })
        .catch(() => showBrief(todayBrief))
        .finally(() => el("brief").classList.remove("is-busy"));
    }
    GlobeView.mount();
    renderNowcast();
    renderAlerts();
  }
  // ---- the brief can be rewritten on request: server Claude, else Claude from this browser with the user's key ----
  let todayBrief = null, briefWired = false;
  const BRIEF_SYSTEM = "You write the morning brief for the Asia-Pacific merchandising team of a European luxury house. "
    + "Use only the facts in the JSON; never invent a number. Default form: 120 words at most, first the one thing that "
    + "matters today, then each origin market in one line, then one recommended check (stock, price or clienteling). "
    + "Months marked proj are model projections, not published data: say so when you use them. "
    + "State uncertainty with the typical error. Plain British English, no headings, no hype, plain text without markdown "
    + "(use '• ' at the start of a line if bullets are asked for). "
    + "If the reader adds an instruction (focus, audience, length, format or language), follow it within these rules; "
    + "if the facts cannot answer it, say so in one sentence.";
  function briefFacts() {
    const last = D.meta.last_data_month, latest = D.monthly.find((r) => r.month === last) || {};
    const pick = (o, ks) => Object.fromEntries(ks.map((k) => [k, o[k]]));
    return { today: new Date().toISOString().slice(0, 10), last_published_month: last,
      latest_actuals: pick(latest, ["arr_CN", "arr_KR", "arr_TW", "df_sales_bn", "df_shoppers", "spend_per_shopper"]),
      board: D.board, dutyfree_forecast: D.nowcast.slice(0, 2), arrivals_projection: D.arrivals_proj || [],
      recent_events: [...D.events].sort((a, b) => a.date.localeCompare(b.date)).slice(-6),
      backtest_china_after_advisory: D.backtest.arrivals.transfer_korea.by_origin.CN.window_mean_err_shock };
  }
  function showBrief(b) {
    el("brief-text").textContent = b.text;
    const when = b.created_at ? ", " + f.date(b.created_at, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
    el("brief-meta").innerHTML = b.model === "template"
      ? `<span>Written from the model's numbers by a fixed template.</span> <a href="#copilot">Ask the copilot</a>`
      : `<span class="ai">Written by ${esc(b.model)} from the model's numbers${b.instruction ? `, asked to: “${esc(b.instruction)}”` : when}</span> <a href="#copilot">Ask a follow-up</a>`;
    el("brief-reset").hidden = !b.instruction;
  }
  async function rewriteBrief(instruction) {
    instruction = (instruction || "").trim().slice(0, 300);
    if (!instruction) return;
    const box = el("brief"), go = el("brief-go");
    box.classList.add("is-busy"); go.disabled = true; go.textContent = "Writing…";
    el("brief-meta").innerHTML = `<span class="ai">Claude is rewriting the brief: “${esc(instruction)}”</span>`;
    try {
      let b;
      const key = store.get("bdr_key");
      if (state.mode === "live" && state.health && state.health.llm) {
        const ctl = new AbortController(); const t = setTimeout(() => ctl.abort(), 90000);
        try {
          b = await api("/api/brief", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ instruction }), signal: ctl.signal });
        } catch (e) { throw new Error(e.name === "AbortError" ? "Claude took longer than 90 seconds. Try again." : e.message); }
        finally { clearTimeout(t); }
      } else if (key) {
        const model = store.get("bdr_model") || "claude-sonnet-5-5";
        const r = await fetch("https://api.anthropic.com/v1/messages", { method: "POST",
          headers: { "content-type": "application/json", "x-api-key": key, "anthropic-version": "2023-06-01", "anthropic-dangerous-direct-browser-access": "true" },
          body: JSON.stringify({ model, max_tokens: 900, system: BRIEF_SYSTEM,
            messages: [{ role: "user", content: JSON.stringify(briefFacts()) + "\n\nReader's instruction: " + instruction }] }) });
        if (!r.ok) { let m = r.status + ""; try { m = (await r.json()).error.message; } catch (e) { /* keep */ } throw new Error(m); }
        const d = await r.json();
        b = { text: d.content.filter((x) => x.type === "text").map((x) => x.text).join("").trim(), model, instruction };
      } else {
        throw new Error(state.mode === "live" ? "the server has no Anthropic API key. Add ANTHROPIC_API_KEY under Environment on Render, then redeploy." : "this copy of the app has no API key. Run it on the server with ANTHROPIC_API_KEY set.");
      }
      if (!b || !b.text) throw new Error("Claude returned an empty answer. Try again.");
      el("brief").dataset.custom = "1";
      showBrief(b);
    } catch (e) {
      showBrief(todayBrief);
      el("brief-meta").innerHTML = `<span class="brief-err">Could not rewrite the brief: ${esc(e.message)}</span>`;
    } finally {
      box.classList.remove("is-busy"); go.disabled = false; go.textContent = "Rewrite";
    }
  }
  function wireBriefAsk() {
    if (briefWired) return; briefWired = true;
    el("brief-ask").addEventListener("submit", (e) => { e.preventDefault(); rewriteBrief(el("brief-q").value); });
    el("brief-chips").addEventListener("click", (e) => {
      const b = e.target.closest("button.chip"); if (!b) return;
      if (b.id === "brief-reset") { el("brief-q").value = ""; delete el("brief").dataset.custom; showBrief(todayBrief); return; }
      el("brief-q").value = b.textContent; rewriteBrief(b.textContent);
    });
  }
  function templateBrief() {
    const n = D.nowcast[0], lead = D.board.find((b) => b.status === "Leaving") || D.board[0];
    const others = D.board.filter((b) => b !== lead);
    return `${lead.name} is the market to watch: arrivals are ${pct(lead.arrivals_yoy, 0)} on a year earlier and the shock index stands at ${lead.shock_level.toFixed(1)}, even though the yen is ${pct(1 - 1 / (1 + lead.fx_yoy), 0, false)} cheaper for its shoppers. `
      + `${others.map((b) => `${b.name} is ${b.status.toLowerCase()} (${pct(b.arrivals_yoy, 0)})`).join(" and ")}. `
      + `Duty-free sales at department stores are expected at ¥${n.sales.level.toFixed(1)}bn in ${f.monthLong(n.month)}, give or take ${Math.round(n.sales.band * 100)}%. `
      + `Check: hold Japan replenishment until the next arrivals release.`;
  }
  function renderNowcast() {
    const last = D.meta.last_data_month, n0 = D.nowcast[0];
    const mm = Object.fromEntries(D.monthly.map((r) => [r.month, r]));
    const lastYear = (ym) => `${+ym.slice(0, 4) - 1}${ym.slice(4)}`;
    const ly = mm[lastYear(n0.month)];
    el("nc-title").textContent = `${f.monthLong(n0.month)}: duty-free sales forecast`;
    el("nc-hero").textContent = `¥${n0.sales.level.toFixed(1)}bn`;
    el("nc-sub").textContent = ly ? `${pct(n0.sales.level / ly.df_sales_bn - 1, 0)} vs ${monthName(lastYear(n0.month))}` : "";
    el("nc-stats").innerHTML = `<div class="stat"><div class="v num">${k(n0.shoppers.level)}</div><div class="l">Shoppers, ${lp(n0.shoppers.dl)} on ${monthName(last)}</div></div>
      <div class="stat"><div class="v num">¥${int(n0.spend.level)}</div><div class="l">Spend per shopper, ${lp(n0.spend.dl)}</div></div>`;
    const parts = [["Normal season", n0.sales.season], ["Yen", n0.sales.yen], ["Shock index", n0.sales.shock]];
    const maxAbs = Math.max(0.12, ...parts.map((p) => Math.abs(p[1])));
    el("nc-decomp").innerHTML = `<div class="small muted">Change on ${monthName(last)}, by driver</div>` + parts.map(([lab, v]) => {
      const w = Math.abs(v) / maxAbs * 50, left = v >= 0 ? 50 : 50 - w;
      return `<div class="decomp-row"><span>${lab}</span><div class="decomp-track"><div class="zero"></div><div class="bar ${v < 0 ? "neg" : ""}" style="left:${left}%;width:${Math.max(w, 0.6)}%"></div></div><span class="num" style="text-align:right">${lp(v)}</span></div>`;
    }).join("");
    el("nc-note").textContent = `Season + yen + shock model fitted on all months to ${monthName(last)}. Yen: ECB rates to ${D.meta.fx_last_date}, then held flat. Band: ± one typical monthly error.`;
    const hist = D.monthly.filter((r) => r.month >= "2023-01" && r.month <= last && r.df_sales_bn != null);
    const fm = D.nowcast.map((n) => n.month), xs = hist.map((r) => r.month).concat(fm);
    const actual = hist.map((r) => r.df_sales_bn).concat(fm.map(() => null));
    const fc = hist.map((r, i) => (i === hist.length - 1 ? r.df_sales_bn : null)).concat(D.nowcast.map((n) => +n.sales.level.toFixed(2)));
    const lo = hist.map(() => null).concat(D.nowcast.map((n, i) => +(n.sales.level * Math.exp(-n.sales.band * Math.sqrt(i + 1))).toFixed(2)));
    const hi = hist.map(() => null).concat(D.nowcast.map((n, i) => +(n.sales.level * Math.exp(n.sales.band * Math.sqrt(i + 1))).toFixed(2)));
    const o = baseOpt();
    o.grid = { left: 44, right: 12, top: 30, bottom: 26 };
    o.xAxis.data = xs; o.xAxis.axisLabel.formatter = (v) => v.endsWith("-01") ? v.slice(0, 4) : ""; o.xAxis.axisLabel.interval = 0;
    o.yAxis.axisLabel.formatter = "¥{value}bn";
    o.tooltip.formatter = (ps) => `<b>${monthName(ps[0].axisValue)}</b>` + ps.filter((p) => p.value != null && ["Actual", "Forecast"].includes(p.seriesName)).map((p) => `<br>${p.marker}${p.seriesName}: ¥${(+p.value).toFixed(1)}bn`).join("");
    o.legend.data = ["Actual", "Forecast"];
    o.series = [
      line("lower", lo, "transparent", { stack: "band", lineStyle: { width: 0 } }),
      line("band", hi.map((v, i) => (v == null ? null : +(v - lo[i]).toFixed(2))), "transparent", { stack: "band", lineStyle: { width: 0 }, areaStyle: { color: "rgba(36,52,95,.12)" } }),
      line("Actual", actual, C.ink),
      line("Forecast", fc, C.indigo, { lineStyle: { width: 2, type: [6, 4], color: C.indigo }, showSymbol: true, symbolSize: 6 }),
    ];
    chart("ch-nowcast").setOption(o);
  }
  async function renderAlerts() {
    let items = [];
    if (state.mode === "live") {
      try { items = (await api("/api/alerts?limit=8")).map((a) => ({ date: a.created_at, title: a.title, text: a.body, url: a.payload && a.payload.url, score: a.payload && a.payload.signed_score })); } catch (e) { /* use events */ }
    }
    if (!items.length) items = [...D.events].sort((a, b) => b.date.localeCompare(a.date)).slice(0, 8).map(eventItem);
    el("feed").innerHTML = items.map((x) => `<li><div class="meta"><span class="num">${f.date(x.date)}</span>${x.badge || ""}${x.chips || ""}</div><div>${esc(x.text || x.title)} ${x.url ? `<a href="${esc(x.url)}" target="_blank" rel="noopener">Source</a>` : ""}</div></li>`).join("");
  }
  function eventItem(e) {
    return { date: e.date, text: e.text, url: e.source,
      badge: e.kind === "shopping" ? '<span class="sev shop">Shopping rule</span>' : `<span class="sev ${e.direction < 0 ? "neg" : "pos"}">${e.direction < 0 ? "▼" : "▲"} ${sgn(e.signed_score, 0)}</span>`,
      chips: e.origins.map((o) => `<span class="o-chip"><i style="background:${C[o]}"></i>${o}</span>`).join("") + `<span class="tag">${esc(e.category.replace(/_/g, " "))}</span>` + (e.id.startsWith("L") ? '<span class="tag">found live</span>' : "") };
  }

  // =====================================================================
  // SIGNALS
  // =====================================================================
  function renderSignals() {
    const getO = seg("sg-origin", (o) => drawArticles(o));
    drawArticles(getO());
    async function drawArticles(origin) {
      const box = el("sg-articles");
      if (state.mode !== "live") {
        box.innerHTML = `<li class="empty">Live news appears here when the server is running: it pulls feeds in Chinese, Korean, Japanese and English every morning, Claude Haiku screens every headline and Claude Sonnet reads the relevant ones. Below: the scored event history.</li>` +
          [...D.events].filter((e) => !origin || e.origins.includes(origin)).sort((a, b) => b.date.localeCompare(a.date)).map((e) => { const x = eventItem(e); return `<li><div class="meta"><span class="num">${f.date(x.date)}</span>${x.badge}${x.chips}</div><div>${esc(x.text)} <a href="${esc(x.url)}" target="_blank" rel="noopener">Source</a></div></li>`; }).join("");
        return;
      }
      box.innerHTML = '<li class="empty">Loading</li>';
      try {
        const arts = await api(`/api/articles?limit=60&origin=${origin}`);
        box.innerHTML = arts.length ? arts.map((a) => {
          const r = a.reading || {}; const sev = r.severity ? r.direction * r.severity : null;
          return `<li><div class="meta"><span class="num">${f.date(a.published)}</span><span class="lang">${esc(a.lang)}</span>${sev != null && r.kind !== "none" ? `<span class="sev ${sev < 0 ? "neg" : "pos"}">${sev < 0 ? "▼" : "▲"} ${sgn(sev, 0)}</span>` : ""}${(r.origins || []).map((o) => `<span class="o-chip"><i style="background:${C[o]}"></i>${o}</span>`).join("")}${a.event_id ? `<span class="tag">${esc(a.event_id)}</span>` : ""}<span>${esc(a.source)}</span></div>
            <div class="title"><a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title)}</a></div>${r.summary_en ? `<div class="small muted">${esc(r.summary_en)}</div>` : ""}</li>`;
        }).join("") : '<li class="empty">No relevant news yet. The pipeline runs every morning; an admin can run it now in Settings.</li>';
      } catch (e) { box.innerHTML = `<li class="empty">Could not load news: ${esc(e.message)}</li>`; }
    }
    renderReader();
  }
  function renderReader() {
    el("rd-prompt").textContent = D.meta.prompt;
    if (state.mode === "live") el("rd-keyrow").hidden = true;
    const sel = el("rd-example");
    const EXTRA = { zh1: "外交部和中国驻日本使领馆郑重提醒中国公民近期避免前往日本。国航、东航、南航宣布赴日航班可免费退改。", ko1: "일본의 수출 규제 이후 불매운동이 확산되면서 일본 여행 예약 취소가 급증하고 있다. 대한항공과 아시아나항공은 일본 노선 운항을 줄이기로 했다.", ja1: "南海トラフ地震臨時情報(巨大地震注意)の発表を受け、九州・四国の宿泊施設でキャンセルが相次いでいる。" };
    sel.innerHTML = `<option value="">Your own text</option><option value="zh1">中文: 外交部提醒避免前往日本</option><option value="ko1">한국어: 일본 여행 취소 급증</option><option value="ja1">日本語: 巨大地震注意でキャンセル</option>` + [...D.events].reverse().map((e) => `<option value="${esc(e.id)}">${esc(e.date.slice(0, 7))}: ${esc(e.text.slice(0, 60))}…</option>`).join("");
    const k0 = store.get("bdr_key"); if (k0) el("rd-key").value = k0;
    sel.addEventListener("change", () => { const v = sel.value, ev = D.events.find((e) => e.id === v); el("rd-text").value = ev ? ev.text : (EXTRA[v] || ""); if (ev) show(ev, "Stored reading for " + ev.id); });
    sel.value = "zh1"; el("rd-text").value = EXTRA.zh1;
    const e15 = D.events.find((e) => e.id === "E15"); if (e15) show(e15, "Stored reading (E15, the same event)");
    el("rd-offline").addEventListener("click", () => { const ev = D.events.find((e) => e.id === sel.value); if (ev) show(ev, "Stored reading for " + ev.id); else el("rd-status").textContent = "Stored readings exist for history events only."; });
    el("rd-run").addEventListener("click", async () => {
      const text = el("rd-text").value.trim(); if (!text) { el("rd-status").textContent = "Paste some text first."; return; }
      el("rd-run").disabled = true; el("rd-status").textContent = "Reading…";
      try {
        let r;
        if (state.mode === "live") r = await api("/api/read", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ text }) });
        else {
          const key = el("rd-key").value.trim(); if (!key) throw new Error("No server is running here: add an Anthropic API key, or use a stored reading");
          store.set("bdr_key", key);
          r = await Reader.callClaude({ key, model: "claude-sonnet-5-5", prompt: D.meta.prompt, text });
        }
        show(r, `Read by ${r.model || "Claude Sonnet 5.5"}`); el("rd-status").textContent = "Done.";
      } catch (e) { el("rd-status").textContent = "Could not read: " + e.message; } finally { el("rd-run").disabled = false; }
    });
    function show(r, label) {
      const fe = r.features, sev = Reader.severity(fe), signed = r.direction * sev;
      el("rd-origin").textContent = label;
      el("rd-checks").innerHTML = Reader.FEATURES.map(([key, lab]) => `<li class="${fe[key] ? "on" : ""}"><span class="box">${fe[key] ? "✓" : ""}</span><span>${lab}</span></li>`).join("")
        + `<li><span class="box" style="border:0"></span><span class="muted">Origins: ${r.origins.length ? r.origins.map((o) => NAME[o]).join(", ") : "none"}. Kind: ${esc(r.kind)}. ${r.persistence === "transient" ? "Transient (half-life 1 month)" : "Persistent (half-life 12 months)"}.${r.rationale ? " " + esc(r.rationale) : ""}</span></li>`;
      el("rd-formula").textContent = `severity = 1\n  + 1 if travel warning or mass cancellations → ${fe.explicit_travel_warning || fe.mass_cancellations_or_boycott ? "+1" : "+0"}\n  + 1 if airlines or airports act             → ${fe.transport_action ? "+1" : "+0"}\n  = ${sev}  ×  direction ${r.direction > 0 ? "+1" : "−1"}  =  score ${sgn(signed, 0)}`;
      const g = D.arrivals_model.gamma_korea, gs = g[0] + g[1], c = D.coef.dl_df_sales_bn, gdf = c.gamma0 + c.gamma1;
      if (r.kind !== "travel" || !r.origins.length) { el("rd-impact").innerHTML = `<div class="stat"><div class="v">Alert only</div><div class="l">${r.kind === "shopping" ? "Shopping-rule events are shown but kept out of the index" : "No travel effect detected"}</div></div>`; el("rd-impact-note").textContent = ""; return; }
      const w = r.origins.reduce((s, o) => s + D.weights_last[o], 0);
      el("rd-impact").innerHTML = r.origins.map((o) => `<div class="stat"><div class="v num">${lp(gs * signed)}</div><div class="l">${NAME[o]} arrivals, two months</div></div>`).join("") + `<div class="stat"><div class="v num">${lp(gdf * signed * w)}</div><div class="l">Duty-free sales, two months</div></div>`;
      el("rd-impact-note").textContent = `Arrivals response learned from Korea's 2019 boycott. Duty-free effect weighted by current share of arrivals (${r.origins.map((o) => o + " " + pct(D.weights_last[o], 0, false)).join(", ")}).`;
    }
    const dot = (b) => (b ? "●" : "○");
    el("corpus").innerHTML = `<thead><tr><th>Date</th><th>Origins</th><th>Event</th><th style="white-space:nowrap" title="Government, Warning, Transport, Mass cancellations, Disaster">Facts G W T M D</th><th class="r">Score</th><th>Source</th></tr></thead><tbody>` +
      [...D.events].sort((a, b) => b.date.localeCompare(a.date)).map((e) => `<tr><td class="num" style="white-space:nowrap">${e.date_precision === "month" ? e.date.slice(0, 7) : e.date}</td><td>${e.origins.join(" ")}</td><td>${esc(e.text)}${e.kind === "shopping" ? ' <span class="tag">shopping rule, not in index</span>' : ""}${e.id.startsWith("L") ? ' <span class="tag">found live</span>' : ""}</td>
      <td class="num" style="letter-spacing:.2em;white-space:nowrap">${["origin_government_action", "explicit_travel_warning", "transport_action", "mass_cancellations_or_boycott", "physical_disruption_in_japan"].map((x) => dot(e.features[x])).join("")}</td><td class="r">${sgn(e.signed_score, 0)}</td><td><a href="${esc(e.source)}" target="_blank" rel="noopener">Link</a></td></tr>`).join("") + "</tbody>";
  }

  // =====================================================================
  // FORECAST + SCENARIOS
  // =====================================================================
  function renderForecast() {
    const ids = ["sc-yen", "sc-cn", "sc-kr", "sc-tw"];
    const fmtSev = (v) => (v == 0 ? "None" : (v < 0 ? "Negative, " : "Positive, ") + (v > 0 ? "+" : "−") + Math.abs(v));
    ids.forEach((i) => el(i).addEventListener("input", calc));
    document.querySelectorAll("[data-preset]").forEach((b) => b.addEventListener("click", () => {
      const p = { advisory: [0, -3, 0, 0], lift: [0, 2, 0, 0], boycott: [0, 0, -3, 0], yen10: [-10, 0, 0, 0], reset: [0, 0, 0, 0] }[b.dataset.preset];
      ids.forEach((i, j) => (el(i).value = p[j])); calc();
    }));
    el("sc-ask").addEventListener("click", () => {
      const y = +el("sc-yen").value, s = { CN: +el("sc-cn").value, KR: +el("sc-kr").value, TW: +el("sc-tw").value };
      const parts = [y ? `the yen ${y > 0 ? "weakens" : "strengthens"} ${Math.abs(y)}%` : "", ...ORIGINS.filter((o) => s[o]).map((o) => `a ${s[o] < 0 ? "negative" : "positive"} event in ${NAME[o]} scored ${s[o]}`)].filter(Boolean);
      location.hash = "#copilot"; setTimeout(() => Copilot.ask(`What does it mean for our stores if ${parts.join(" and ") || "nothing changes"}? What should we do?`), 150);
    });
    function calc() {
      const yen = +el("sc-yen").value, s = { CN: +el("sc-cn").value, KR: +el("sc-kr").value, TW: +el("sc-tw").value };
      el("sc-yen-v").textContent = yen === 0 ? "No change" : (yen > 0 ? `Yen ${yen}% weaker` : `Yen ${-yen}% stronger`);
      ORIGINS.forEach((o) => (el("sc-" + o.toLowerCase() + "-v").textContent = fmtSev(s[o])));
      const out = R.tools.run_scenario({ yen_change_pct: yen, event_cn: s.CN, event_kr: s.KR, event_tw: s.TW });
      el("sc-out").innerHTML = [["dutyfree_sales", "Duty-free sales"], ["dutyfree_shoppers", "Shoppers"], ["spend_per_shopper", "Spend per shopper"]].map(([key, lab]) =>
        `<div class="stat"><div class="v num">${out[key].change_pct > 0 ? "+" : ""}${out[key].change_pct.toFixed(1)}%</div><div class="l">${lab}<br><span class="muted">± ${Math.round(out[key].typical_error_pct)}% typical error</span></div></div>`).join("");
      const arr = out.arrivals_change_pct;
      const o = baseOpt(); o.grid = { left: 64, right: 56, top: 10, bottom: 20 }; o.legend = { show: false };
      o.tooltip = Object.assign(o.tooltip, { trigger: "item", formatter: (p) => `${p.name}: ${p.value > 0 ? "+" : ""}${p.value}%` });
      const lim = Math.ceil(Math.max(20, ...ORIGINS.map((x) => Math.abs(arr[x]) * 1.25)) / 10) * 10;
      o.xAxis = { type: "value", min: -lim, max: lim, axisLabel: { color: C.ink3, formatter: "{value}%" }, splitLine: { lineStyle: { color: C.line } } };
      o.yAxis = { type: "category", data: ["China", "Korea", "Taiwan"], axisLine: { lineStyle: { color: C.axis } }, axisTick: { show: false }, axisLabel: { color: C.ink2 } };
      o.series = [{ type: "bar", barWidth: 16, data: ORIGINS.map((x) => ({ value: arr[x], itemStyle: { color: C[x], borderRadius: arr[x] >= 0 ? [0, 4, 4, 0] : [4, 0, 0, 4] } })),
        label: { show: true, position: "right", color: C.ink2, formatter: (p) => (p.value > 0 ? "+" : "") + p.value + "%" }, markLine: { silent: true, symbol: "none", lineStyle: { color: C.ink3 }, label: { show: false }, data: [{ xAxis: 0 }] } }];
      chart("ch-sc").setOption(o, true);
      const v = out.dutyfree_sales.change_pct / 100, rec = [];
      if (v <= -0.10) rec.push("<b>Review Japan allocation.</b> The expected fall is larger than a typical month's error: hold back replenishment to Tokyo and Osaka flagships.");
      else if (v <= -0.04) rec.push("<b>Watch.</b> Sales are expected to soften; check open orders for Japan before committing.");
      else if (v >= 0.08) rec.push("<b>Add stock to Japan.</b> Expect stronger tourist demand; check the price gap with home markets.");
      else rec.push(ORIGINS.some((o) => arr[o] <= -20) ? "<b>Japan total within normal range.</b> This market is small enough in today's mix that total sales absorb it." : "<b>No action.</b> The expected change is within a normal month's error.");
      ORIGINS.forEach((o) => { if (arr[o] <= -20) rec.push(`<b>Brief ${NAME[o]} stores.</b> Clients who stop travelling to Japan may buy at home instead.`); });
      if (yen < -5) rec.push("<b>Pricing.</b> A stronger yen narrows the Japan discount; spend per shopper falls before visitor numbers do.");
      el("sc-rec").innerHTML = rec.join("<br>");
    }
    calc();
    const getRange = seg("seg-range", drawArrivals);
    function drawArrivals(from) {
      const rows = D.monthly.filter((r) => r.month >= from + "-01" && r.arr_CN != null), xs = rows.map((r) => r.month);
      const o1 = baseOpt(); o1.xAxis.data = xs; o1.xAxis.axisLabel.formatter = (v) => v.endsWith("-01") ? v.slice(0, 4) : ""; o1.xAxis.axisLabel.interval = 0;
      o1.yAxis.axisLabel.formatter = (v) => (v / 1e6).toFixed(1) + "m"; o1.tooltip.valueFormatter = (v) => int(v);
      o1.series = ORIGINS.map((oo) => line(NAME[oo], rows.map((r) => r["arr_" + oo]), C[oo])); o1.series[0].markArea = covidArea(xs);
      chart("ch-arrivals").setOption(o1, true);
      const o2 = baseOpt(); o2.grid.top = 30; o2.xAxis.data = xs; o2.xAxis.axisLabel.formatter = (v) => v.endsWith("-01") ? v.slice(0, 4) : ""; o2.xAxis.axisLabel.interval = 0;
      o2.tooltip.valueFormatter = (v) => (v == null ? "–" : sgn(v, 2));
      o2.series = ORIGINS.map((oo) => line(NAME[oo], rows.map((r) => r["S_" + oo]), C[oo], { step: "end" })); o2.series[0].markArea = covidArea(xs);
      o2.series[0].markLine = { silent: true, symbol: "none", lineStyle: { color: C.ink3, type: "dashed" }, label: { show: false }, data: [{ yAxis: 0 }] };
      chart("ch-shock").setOption(o2, true);
      echarts.connect([chart("ch-arrivals"), chart("ch-shock")]);
    }
    drawArrivals(getRange());
  }

  // =====================================================================
  // EVIDENCE (backtest + statistics)
  // =====================================================================
  function btResult(target, spec, scheme) {
    if (ORIGINS.includes(target)) { const a = spec === "transfer_korea" ? D.backtest.arrivals.transfer_korea : D.backtest.arrivals[spec][scheme]; return { kind: "arr", all: a, o: a.by_origin[target] }; }
    const sp = spec === "transfer_korea" ? "with_lag" : spec;
    return { kind: "df", r: D.backtest.duty_free[sp].find((x) => x.target === target && x.scheme === scheme) };
  }
  function renderEvidence() {
    const st = { target: "CN", spec: "transfer_korea", scheme: "fixed" };
    seg("bt-target", (v) => { st.target = v; draw(); }); seg("bt-spec", (v) => { st.spec = v; draw(); }); seg("bt-scheme", (v) => { st.scheme = v; draw(); });
    function draw() {
      const res = btResult(st.target, st.spec, st.scheme), series = res.kind === "arr" ? res.o.series : res.r.series, xs = series.map((s) => s.month);
      const o = baseOpt(); if (innerWidth < 600) o.grid.top = 62; o.xAxis.data = xs; o.xAxis.axisLabel.formatter = (v) => monthName(v).replace(" 20", " ’");
      o.yAxis.axisLabel.formatter = (v) => Math.round(v * 100) + "%"; o.tooltip.valueFormatter = (v) => lp(v);
      o.series = [Object.assign(line("Actual", series.map((s) => s.actual), C.ink), { showSymbol: true, symbolSize: 7 }),
        line("Yen regression (Part 2)", series.map((s) => s.base), C.base, { lineStyle: { width: 2, type: [5, 4], color: C.base } }),
        line("Yen + AI shock signal", series.map((s) => s.shock), C.shock, { lineStyle: { width: 2.5, color: C.shock } })];
      const a = xs.indexOf("2025-11"), b = xs.indexOf("2026-03");
      if (a >= 0) o.series[0].markArea = { silent: true, itemStyle: { color: "rgba(220,60,61,.07)" }, label: { show: true, position: "insideTop", color: "#b42b2c", fontSize: 11, formatter: "China travel advisory" }, data: [[{ xAxis: xs[a] }, { xAxis: xs[b] }]] };
      o.series[0].markLine = { silent: true, symbol: "none", lineStyle: { color: C.ink3, type: "dashed" }, label: { show: false }, data: [{ yAxis: 0 }] };
      chart("ch-bt").setOption(o, true);
      let rb, rs, wb, ws, note;
      if (res.kind === "arr") { rb = res.o.rmse_base; rs = res.o.rmse_shock; wb = res.o.window_mean_err_base; ws = res.o.window_mean_err_shock; note = `Pooled across the three markets: RMSE ${pct(res.all.rmse_base, 1, false)} → ${pct(res.all.rmse_shock, 1, false)}; DM p = ${res.all.dm_p_one_sided.toFixed(2)}.`; }
      else { rb = res.r.rmse_base; rs = res.r.rmse_shock; wb = res.r.window_mean_err_base; ws = res.r.window_mean_err_shock; note = (st.spec === "transfer_korea" ? "Duty-free data have no nationality split, so the Korea transfer applies to arrivals only; showing the booking-lag model. " : "") + `DM p = ${res.r.dm_p_one_sided.toFixed(2)}.`; }
      const cls = (x, y) => (Math.abs(y) < Math.abs(x) ? "better" : "worse");
      el("bt-metrics").innerHTML = `<thead><tr><th></th><th class="r">Yen regression</th><th class="r">+ AI shock</th></tr></thead><tbody><tr><td>Typical monthly error</td><td class="r">${pct(rb, 1, false)}</td><td class="r ${cls(rb, rs)}">${pct(rs, 1, false)}</td></tr>${wb != null ? `<tr class="hl"><td>Average error, Nov 2025–Mar 2026</td><td class="r">${pct(wb, 1)}</td><td class="r ${cls(wb, ws)}">${pct(ws, 1)}</td></tr>` : ""}</tbody>`;
      const txt = { CN: "After the advisory, the yen regression kept expecting Chinese visitors who never came. The AI signal, calibrated only on Korea's 2019 boycott, removes most of that bias. December and March still surprise: the model cannot see escalations before they are in the news.",
        KR: "No major Korean shock in the test window, so the signal should change little here, and it does.", TW: "Taiwan saw only the 2025 manga rumour; little to gain, little lost.",
        dl_df_sales_bn: "Totals mix all nationalities, so the China shock is diluted by its share of arrivals. Smaller gain, right direction.", dl_spend_per_shopper: "Shocks don't change how much each shopper spends; the yen does. No gain here, as expected." }[st.target];
      el("bt-read").innerHTML = `<b>What this shows.</b> ${txt}<br><br><span class="muted">${note}</span>`;
    }
    draw();
    const rows = [], A = D.backtest.arrivals, lab = { same_month: "Same month (pre-specified)", with_lag: "Booking lag (added after first test)", transfer_korea: "Learned from Korea 2019" };
    for (const sp of ["same_month", "with_lag"]) for (const sc of ["fixed", "expanding"]) { const a = A[sp][sc]; rows.push(["Arrivals CN+KR+TW", lab[sp], sc, a.rmse_base, a.rmse_shock, a.rmse_reduction_vs_base, a.dm_p_one_sided, a.by_origin.CN.window_mean_err_base, a.by_origin.CN.window_mean_err_shock]); }
    const t = A.transfer_korea; rows.push(["Arrivals CN+KR+TW", lab.transfer_korea, "fixed", t.rmse_base, t.rmse_shock, t.rmse_reduction_vs_base, t.dm_p_one_sided, t.by_origin.CN.window_mean_err_base, t.by_origin.CN.window_mean_err_shock]);
    const tn = { dl_df_sales_bn: "Duty-free sales", dl_df_shoppers: "Shoppers", dl_spend_per_shopper: "Spend per shopper" };
    for (const sp of ["same_month", "with_lag"]) for (const r of D.backtest.duty_free[sp]) rows.push([tn[r.target], lab[sp], r.scheme, r.rmse_base, r.rmse_shock, r.rmse_reduction_vs_base, r.dm_p_one_sided, r.window_mean_err_base, r.window_mean_err_shock]);
    el("bt-all").innerHTML = `<thead><tr><th>Series</th><th>Shock model</th><th>Estimation</th><th class="r">RMSE yen</th><th class="r">RMSE + shock</th><th class="r">Change</th><th class="r">DM p</th><th class="r">Nov–Mar yen</th><th class="r">Nov–Mar + shock</th></tr></thead><tbody>` +
      rows.map((r) => `<tr><td>${r[0]}</td><td>${r[1]}</td><td>${r[2] === "fixed" ? "Fixed" : "Monthly"}</td><td class="r">${pct(r[3], 1, false)}</td><td class="r">${pct(r[4], 1, false)}</td><td class="r ${r[5] > 0 ? "better" : "worse"}">${pct(-r[5], 1)}</td><td class="r">${r[6].toFixed(2)}</td><td class="r">${pct(r[7], 1)}</td><td class="r">${pct(r[8], 1)}</td></tr>`).join("") + "</tbody>";

    const titles = { spend_per_shopper: "The yen and spending per shopper", sales: "The yen and total duty-free sales", shoppers: "The yen and the number of shoppers" };
    seg("ev-target", drawEv);
    function drawEv(key) {
      const e = D.evidence[key]; el("ev-title").textContent = titles[key];
      const xs = e.points.map((p) => p.x), xmin = Math.min(...xs), xmax = Math.max(...xs);
      const o = baseOpt(); o.grid = { left: 56, right: 18, top: 20, bottom: 46 }; o.legend = { show: false };
      o.tooltip = Object.assign(o.tooltip, { trigger: "item", formatter: (p) => p.seriesName === "fit" ? "" : `<b>${monthName(p.data[2])}</b><br>Yen per yuan: ${lp(p.data[0])}<br>${titles[key].split(" and ")[1]}: ${lp(p.data[1])}` });
      o.xAxis = { type: "value", name: "Monthly change in yen per yuan", nameLocation: "middle", nameGap: 28, nameTextStyle: { color: C.ink2 }, axisLabel: { color: C.ink3, formatter: (v) => Math.round(v * 100) + "%" }, splitLine: { show: false }, axisLine: { lineStyle: { color: C.axis } } };
      o.yAxis.axisLabel.formatter = (v) => Math.round(v * 100) + "%";
      o.series = [{ name: "months", type: "scatter", symbolSize: 9, data: e.points.map((p) => [p.x, p.y, p.month]), itemStyle: { color: C.CN, opacity: 0.8, borderColor: "#fff", borderWidth: 1.5 } },
        { name: "fit", type: "line", data: [[xmin, e.intercept + e.slope * xmin], [xmax, e.intercept + e.slope * xmax]], showSymbol: false, lineStyle: { color: C.ink, width: 2 }, tooltip: { show: false } }];
      chart("ch-scatter").setOption(o, true);
      el("ev-stats").innerHTML = `<div class="stat"><div class="v num">${e.slope.toFixed(2)}</div><div class="l">% change for a 1% weaker yen</div></div><div class="stat"><div class="v num">${e.r.toFixed(2)}</div><div class="l">Correlation, ${e.n} months, p ${e.p < 0.001 ? "< 0.001" : "= " + e.p.toFixed(3)}</div></div><div class="stat"><div class="v num">${Math.round(e.r2 * 100)}%</div><div class="l">Of monthly swings explained</div></div>`;
    }
    drawEv("spend_per_shopper");
    const r = D.evidence.rolling, o = baseOpt(); o.grid = { left: 40, right: 10, top: 14, bottom: 26 }; o.legend = { show: false };
    o.xAxis = { type: "time", axisLine: { lineStyle: { color: C.axis } }, axisLabel: { color: C.ink3, fontSize: 11, formatter: "{yyyy}" }, splitLine: { show: false } };
    o.yAxis.min = 0; o.yAxis.max = 1; o.tooltip.formatter = (ps) => `24 months to ${monthName(ps[0].value[0].slice(0, 7))}<br>r = ${ps[0].value[1].toFixed(2)}`;
    const pts = []; r.forEach((x, i) => { if (i && x.month.slice(0, 4) - r[i - 1].month.slice(0, 4) > 1) pts.push([r[i - 1].month + "-15", null]); pts.push([x.month + "-01", x.r]); });
    o.series = [line("24-month correlation", pts, C.CN, { areaStyle: { color: "rgba(37,125,224,.10)" } })];
    chart("ch-rolling").setOption(o);
    el("ev-rolling-note").textContent = `Positive in ${r.filter((x) => x.r > 0).length} of ${r.length} rolling 24-month windows (lowest ${Math.min(...r.map((x) => x.r)).toFixed(2)}).`;
    const pl = D.evidence.placebo_us;
    el("ev-placebo").innerHTML = `<b>Placebo.</b> US arrivals don't follow the dollar: r = ${Math.abs(pl.r) < 0.005 ? "0.00" : pl.r.toFixed(2)} over ${pl.n} months. The number of shoppers barely follows the yen (r = ${D.evidence.shoppers.r.toFixed(2)}): the yen changes what visitors spend, not whether they come.`;
    const hm = D.hermes, oh = baseOpt(); oh.xAxis.data = hm.map((x) => x.quarter.replace("Q", " Q")); oh.xAxis.axisLabel.interval = 1;
    oh.yAxis.axisLabel.formatter = (v) => Math.round(v * 100) + "%"; oh.tooltip.valueFormatter = (v) => pct(v, 1);
    oh.series = [{ name: "Japan", type: "bar", data: hm.map((x) => x.japan), itemStyle: { color: C.indigo, borderRadius: [4, 4, 0, 0] }, barGap: "8%" }, { name: "Asia-Pacific excl. Japan", type: "bar", data: hm.map((x) => x.apac_ex_japan), itemStyle: { color: C.base, borderRadius: [4, 4, 0, 0] } }];
    chart("ch-hermes").setOption(oh);
    el("ev-hermes-note").textContent = `Japan outgrew the rest of Asia-Pacific in ${hm.filter((x) => x.japan > x.apac_ex_japan).length} of ${hm.length} quarters. Consistent with borrowed demand, but one brand cannot prove displacement.`;
    const op = baseOpt(), rows2 = D.price_advantage.CN.filter((x) => x.month >= "2018-01");
    op.xAxis.data = rows2.map((x) => x.month); op.xAxis.axisLabel.formatter = (v) => v.endsWith("-01") ? v.slice(0, 4) : ""; op.xAxis.axisLabel.interval = 0;
    op.yAxis.axisLabel.formatter = (v) => Math.round(v * 100) + "%"; op.tooltip.valueFormatter = (v) => pct(v, 1);
    op.series = ORIGINS.map((oo) => { const m = Object.fromEntries(D.price_advantage[oo].map((x) => [x.month, x.advantage])); return line(NAME[oo], rows2.map((x) => m[x.month]), C[oo]); });
    op.series[0].markLine = { silent: true, symbol: "none", lineStyle: { color: C.ink3, type: "dashed" }, label: { show: false }, data: [{ yAxis: 0 }] };
    chart("ch-pai").setOption(op);
  }

  // =====================================================================
  // SETTINGS
  // =====================================================================
  function renderSettings() {
    const h = state.health;
    el("st-conn").innerHTML = state.mode === "live"
      ? `<p><b>Live.</b> Server at ${esc(R.API || location.origin)}. Claude: ${h.llm ? "connected" : "no API key on the server"} (triage ${esc(h.models.triage)}, reader ${esc(h.models.reader)}, copilot ${esc(h.models.copilot)}). Last pipeline run: ${h.last_run && h.last_run.finished_at ? f.date(h.last_run.finished_at, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "not yet"}.</p>`
      : `<p><b>Demo data.</b> No server found, so the app uses the bundled data (to ${monthName(D.meta.last_data_month)}). Run the server for live news, alerts and the Claude copilot.</p>`;
    // push
    const btn = el("push-on");
    if (state.mode !== "live" || !("serviceWorker" in navigator) || !("PushManager" in window)) { btn.disabled = true; el("push-status").textContent = state.mode !== "live" ? "Needs the server." : "This browser does not support push."; }
    btn.addEventListener("click", async () => {
      try {
        el("push-status").textContent = "Asking permission…";
        const perm = await Notification.requestPermission(); if (perm !== "granted") throw new Error("permission was not granted");
        const reg = await navigator.serviceWorker.ready; const { publicKey } = await api("/api/push/key");
        const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64(publicKey) });
        await api("/api/push/subscribe", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(sub) });
        el("push-status").textContent = "Alerts are on for this device."; el("push-test").hidden = false;
      } catch (e) { el("push-status").textContent = "Could not turn on alerts: " + e.message; }
    });
    el("push-test").addEventListener("click", async () => { const r = await api("/api/push/test", { method: "POST" }); el("push-status").textContent = `Sent to ${r.sent} device(s).`; });
    // admin
    const tok = () => el("ad-token").value.trim();
    const auth = () => ({ "content-type": "application/json", Authorization: "Bearer " + tok() });
    el("ad-run").addEventListener("click", async () => { try { await api("/api/admin/run", { method: "POST", headers: auth() }); el("ad-status").textContent = "Pipeline started. New signals appear in a minute or two."; } catch (e) { el("ad-status").textContent = "Could not start: " + e.message; } });
    const FIELDS = { arrivals: ["China", "South Korea", "Taiwan", "USA", "Total all nationalities"], dutyfree: ["sales_bn", "shoppers", "spend_printed"] };
    const drawFields = () => { el("ad-fields").innerHTML = FIELDS[el("ad-kind").value].map((x) => `<input type="text" inputmode="decimal" data-f="${x}" placeholder="${x.replace(/_/g, " ")}" aria-label="${x}" style="width:130px">`).join(""); };
    el("ad-kind").addEventListener("change", drawFields); drawFields();
    el("ad-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const values = {}; el("ad-fields").querySelectorAll("input").forEach((i) => { if (i.value) values[i.dataset.f] = +i.value; });
      try { await api("/api/admin/monthly", { method: "POST", headers: auth(), body: JSON.stringify({ kind: el("ad-kind").value, month: el("ad-month").value, values, source: el("ad-source").value }) }); el("ad-status").textContent = "Saved. The model has been refitted."; }
      catch (err) { el("ad-status").textContent = "Could not save: " + err.message; }
    });
    if (state.mode !== "live") el("ad-form").querySelectorAll("input,select,button").forEach((x) => (x.disabled = true));
  }
  function renderHow() {
    const g = D.arrivals_model.gamma_korea, c = D.coef.dl_df_sales_bn;
    el("hw-arr").textContent = lp(-3 * (g[0] + g[1]));
    el("hw-arr-note").textContent = "Response learned from Korea's 2019 boycott, applied to a −3 score.";
    el("hw-coef").textContent = `Duty-free sales:  β (yen) = ${c.beta_yen.toFixed(2)}\nArrivals:  γ = ${(g[0] * 100).toFixed(1)} + ${(g[1] * 100).toFixed(1)} log points per score point\nTrained Mar 2015 – Dec 2024, tested Jan 2025 – Aug 2026`;
  }
  function b64(s) { const p = "=".repeat((4 - (s.length % 4)) % 4); const raw = atob((s + p).replace(/-/g, "+").replace(/_/g, "/")); return Uint8Array.from([...raw].map((c) => c.charCodeAt(0))); }
  function renderMethod() {
    const g = D.arrivals_model.gamma_korea, c = D.coef;
    el("me-left").innerHTML = `<h3>How it works</h3>
      <p><b>Every morning</b> the server pulls news in Chinese, Korean, Japanese and English and the latest ECB exchange rates. <b>Claude Haiku</b> screens every headline for travel from China, Korea or Taiwan to Japan. <b>Claude Sonnet</b> reads the relevant ones and returns five yes/no facts, the origin market, the direction, and whether it is a new event or a follow-up.</p>
      <div class="formula">severity = 1 + [travel warning or mass cancellations] + [airlines or airports act]  (max 3)
signed score = direction × severity
shock index S(t) = Σ events  score × weight(t)   (half-life 1 month for disasters and rumours, 12 for politics)</div>
      <p style="margin-top:12px"><b>The forecast is a regression, not AI</b>: monthly change = month effects + β × yen + γ × shock index (this month and last). It beat random forest and gradient boosting out of sample in Part 2. Duty-free sales: β = ${c.dl_df_sales_bn.beta_yen.toFixed(2)}. Shock response learned from Korea 2019: γ₀ = ${(g[0] * 100).toFixed(1)}, γ₁ = ${(g[1] * 100).toFixed(1)} log points per score point.</p>
      <p><b>The copilot</b> is Claude Sonnet with read-only tools over the model (status, series, scenarios, forecast, backtest, evidence, news search). It cannot invent numbers: every figure comes from a tool call, shown as a chip above its answer.</p>`;
    el("me-right").innerHTML = `<h3>Limits</h3><ul>
      <li>One major shock in the 2025–26 test window; gains are large where it matters but not statistically significant overall.</li>
      <li>The booking-lag model was added after the first test; the pre-specified model is shown beside it.</li>
      <li>The 2016–2026 corpus was collected in 2026. It includes events that did not matter, to limit hindsight bias; live events are read without knowledge of outcomes.</li>
      <li>Duty-free sales have no nationality split; brands' own tax-free receipts would sharpen the signal.</li>
      <li>Correlation, not proof that sales were displaced from home markets.</li></ul>
      <h3 style="margin-top:16px">Use of AI in the project</h3><p class="small">Claude collected and entered raw data (checked against source PDFs), suggested workbook formulas, wrote the pipeline, server and app, and drafted text. In the product, Claude triages and reads news, writes the brief and powers the copilot. The group chose the method, checked results and owns the conclusions.</p>
      <p class="small muted">Train ${esc(D.meta.train)}. Test ${esc(D.meta.test)}.</p>`;
  }

  // ---------- shell ----------
  function shell() {
    el("tabbar").innerHTML = ["today", "copilot", "signals", "forecast", "evidence"].map((v) => { const a = document.querySelector(`#nav a[data-v="${v}"]`); return `<a href="#${v}" data-v="${v}">${a.querySelector("svg").outerHTML}<span>${a.textContent.trim()}</span></a>`; }).join("");
    el("conn").innerHTML = state.mode === "live"
      ? `<span class="live"><i></i>Live</span><span>Data to ${monthName(D.meta.last_data_month)}</span><span>${D.meta.live_events || 0} events found live</span>`
      : `<span class="live demo"><i></i>Demo data</span><span>Data to ${monthName(D.meta.last_data_month)}</span>`;
    let deferred = null;
    window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); deferred = e; el("install-btn").hidden = false; });
    el("install-btn").addEventListener("click", async () => { if (!deferred) return; deferred.prompt(); await deferred.userChoice; deferred = null; el("install-btn").hidden = true; });
    if ("serviceWorker" in navigator && location.protocol !== "file:") navigator.serviceWorker.register("sw.js").catch(() => { /* not available in this frame */ });
  }

  R.load().then((s) => {
    D = s.D; shell(); window.addEventListener("hashchange", route); route();
  }).catch((e) => {
    document.querySelector(".main").innerHTML = `<div class="panel"><h2>Data did not load</h2><p>Serve the site over HTTP (for example <span class="kbd">python -m http.server</span> in the site folder). Details: ${esc(e.message)}</p></div>`;
  });
})();
