/* Shared core: data loading (live server or bundled demo data), formatting, charts, and the model's tools in JS.
   The JS tools mirror server/app/tools.py so the app works offline and the copilot can run in the browser. */
window.R = (function () {
  "use strict";
  const C = {
    CN: "#257de0", KR: "#f47230", TW: "#00b894", CNd: "#4d9bff", KRd: "#ff8a4c", TWd: "#1fd1a8",
    ink: "#161b26", ink2: "#4f5868", ink3: "#7a8396", line: "#e8ecf1", axis: "#c9d0db",
    base: "#98a1b1", shock: "#24345f", indigo: "#24345f",
  };
  const NAME = { CN: "Mainland China", KR: "South Korea", TW: "Taiwan" };
  const ORIGINS = ["CN", "KR", "TW"];
  const API = (window.RADAR_API || "").replace(/\/$/, "");
  const state = { D: null, mode: "demo", health: null };

  // ---------- format ----------
  const f = {
    pct: (v, d = 1, sign = true) => v == null || isNaN(v) ? "–" : (sign && v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v * 100).toFixed(d) + "%",
    lp: (v) => f.pct(Math.exp(v) - 1),
    int: (v) => v == null ? "–" : Math.round(v).toLocaleString("en-GB"),
    k: (v) => v == null ? "–" : (v >= 1e6 ? (v / 1e6).toFixed(2) + "m" : Math.round(v / 1000) + "k"),
    sgn: (v, d = 2) => (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(d),
    month: (ym) => { const [y, m] = ym.split("-"); return new Date(+y, +m - 1, 1).toLocaleString("en-GB", { month: "short", year: "numeric" }); },
    monthLong: (ym) => { const [y, m] = ym.split("-"); return new Date(+y, +m - 1, 1).toLocaleString("en-GB", { month: "long", year: "numeric" }); },
    esc: (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])),
    date: (d, opt) => new Date(d).toLocaleDateString("en-GB", opt || { day: "numeric", month: "short", year: "numeric" }),
  };
  const el = (id) => document.getElementById(id);

  // ---------- charts ----------
  const charts = {};
  const baseOpt = () => ({
    animation: true, animationDuration: 450,
    textStyle: { fontFamily: getComputedStyle(document.body).fontFamily, color: C.ink2 },
    grid: { left: 52, right: 16, top: 34, bottom: 30 },
    tooltip: { trigger: "axis", backgroundColor: "#fff", borderColor: "#d9dee6", borderWidth: 1, textStyle: { color: C.ink, fontSize: 12 },
      extraCssText: "box-shadow:0 4px 14px rgba(22,27,38,.12);border-radius:8px;", axisPointer: { type: "line", lineStyle: { color: C.ink3, width: 1 } } },
    legend: { top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 4, textStyle: { color: C.ink2, fontSize: 12 } },
    xAxis: { type: "category", axisLine: { lineStyle: { color: C.axis } }, axisTick: { show: false }, axisLabel: { color: C.ink3, fontSize: 11 } },
    yAxis: { type: "value", splitLine: { lineStyle: { color: C.line } }, axisLine: { show: false }, axisLabel: { color: C.ink3, fontSize: 11 } },
  });
  function chart(idOrEl) {
    const node = typeof idOrEl === "string" ? el(idOrEl) : idOrEl;
    const key = typeof idOrEl === "string" ? idOrEl : (node.dataset.cid = node.dataset.cid || "c" + Math.random().toString(36).slice(2));
    if (!charts[key] || charts[key].getDom() !== node) charts[key] = echarts.init(node, null, { renderer: "svg" });
    return charts[key];
  }
  const line = (name, data, color, extra = {}) => Object.assign({ name, type: "line", data, showSymbol: false, symbolSize: 8, connectNulls: false,
    lineStyle: { width: 2, color }, itemStyle: { color }, emphasis: { focus: "series" } }, extra);
  const covidArea = (months) => {
    const a = months.find((m) => m >= "2020-01"), b = [...months].reverse().find((m) => m <= "2022-12");
    return a && b ? { silent: true, itemStyle: { color: "rgba(122,131,150,.10)" }, data: [[{ xAxis: a }, { xAxis: b }]] } : undefined;
  };
  window.addEventListener("resize", () => Object.values(charts).forEach((c) => c.resize()));
  const resizeAll = () => Object.values(charts).forEach((c) => { try { c.resize(); } catch (e) { /* detached */ } });

  // Render a chart spec produced by a tool (server or JS)
  function renderSpec(node, spec) {
    const o = baseOpt();
    if (spec.type === "bar") {
      o.grid = { left: 120, right: 56, top: 10, bottom: 24 };
      o.legend = { show: false };
      o.tooltip = Object.assign(o.tooltip, { trigger: "item", formatter: (p) => `${p.name}: ${p.value > 0 ? "+" : ""}${p.value}%` });
      const lim = Math.ceil(Math.max(10, ...spec.values.map((v) => Math.abs(v) * 1.25)) / 10) * 10;
      o.xAxis = { type: "value", min: -lim, max: lim, axisLabel: { color: C.ink3, formatter: "{value}%" }, splitLine: { lineStyle: { color: C.line } } };
      o.yAxis = { type: "category", data: spec.labels, inverse: true, axisLine: { lineStyle: { color: C.axis } }, axisTick: { show: false }, axisLabel: { color: C.ink2 } };
      const colors = [C.CN, C.KR, C.TW, C.indigo, C.base];
      o.series = [{ type: "bar", barWidth: 14, data: spec.values.map((v, i) => ({ value: v, itemStyle: { color: colors[i % 5], borderRadius: v >= 0 ? [0, 4, 4, 0] : [4, 0, 0, 4] } })),
        label: { show: true, position: "right", color: C.ink2, formatter: (p) => (p.value > 0 ? "+" : "") + p.value + "%" },
        markLine: { silent: true, symbol: "none", lineStyle: { color: C.ink3 }, label: { show: false }, data: [{ xAxis: 0 }] } }];
      node.style.height = 60 + spec.labels.length * 34 + "px";
    } else {
      const palette = [C.CN, C.KR, C.TW];
      const byKey = { arrivals_CN: C.CN, arrivals_KR: C.KR, arrivals_TW: C.TW, shock_CN: C.CN, shock_KR: C.KR, shock_TW: C.TW };
      o.xAxis.data = spec.x; o.xAxis.axisLabel.formatter = (v) => v.endsWith("-01") ? v.slice(0, 4) : ""; o.xAxis.axisLabel.interval = 0;
      const units = [...new Set(spec.series.map((s) => s.unit))];
      if (units.length > 1) {
        // different units: index each series to 100 at its first value (one axis, never dual-axis)
        o.series = spec.series.map((s, i) => { const b = s.data.find((v) => v != null); return line(s.name + " (index, first month = 100)", s.data.map((v) => v == null ? null : +(v / b * 100).toFixed(1)), byKey[s.key] || palette[i]); });
      } else {
        o.series = spec.series.map((s, i) => line(s.name, s.data, byKey[s.key] || palette[i]));
        o.yAxis.axisLabel.formatter = (v) => (Math.abs(v) >= 1e6 ? (v / 1e6).toFixed(1) + "m" : Math.abs(v) >= 1e4 ? Math.round(v / 1e3) + "k" : v);
      }
      if (o.series[0]) o.series[0].markArea = covidArea(spec.x);
    }
    const c = echarts.init(node, null, { renderer: "svg" });
    c.setOption(o);
    charts["spec" + Math.random()] = c;
    return c;
  }

  // ---------- tools (mirror of server/app/tools.py) ----------
  const L = (v) => +((Math.exp(v) - 1) * 100).toFixed(1);
  const SERIES = {
    arrivals_CN: ["arr_CN", "Arrivals from mainland China", "people"], arrivals_KR: ["arr_KR", "Arrivals from South Korea", "people"],
    arrivals_TW: ["arr_TW", "Arrivals from Taiwan", "people"], arrivals_US: ["arr_US", "Arrivals from the USA", "people"],
    arrivals_total: ["arr_total", "Arrivals, all nationalities", "people"], dutyfree_sales: ["df_sales_bn", "Duty-free sales at department stores", "¥bn"],
    dutyfree_shoppers: ["df_shoppers", "Duty-free shoppers", "people"], spend_per_shopper: ["spend_per_shopper", "Spend per duty-free shopper", "¥"],
    yen_per_yuan: ["jpy_cny", "Yen per yuan", "JPY"], yen_per_100_won: ["jpy_100krw", "Yen per 100 won", "JPY"], yen_per_dollar: ["jpy_usd", "Yen per US dollar", "JPY"],
    shock_CN: ["S_CN", "Shock index, China", "index"], shock_KR: ["S_KR", "Shock index, Korea", "index"], shock_TW: ["S_TW", "Shock index, Taiwan", "index"],
  };
  const tools = {
    get_status() {
      const D = state.D, n = D.nowcast[0];
      return { data_through: D.meta.last_data_month, fx_through: D.meta.fx_last_date,
        board: D.board.map((b) => ({ origin: b.origin, name: b.name, status: b.status, shock_level: b.shock_level, arrivals_last: b.arrivals_last, arrivals_yoy: b.arrivals_yoy, fx_yoy: b.fx_yoy })),
        next_month_forecast: { month: n.month, dutyfree_sales_bn: +n.sales.level.toFixed(2), change_vs_previous_month_pct: L(n.sales.dl),
          drivers_pct: { season: L(n.sales.season), yen: L(n.sales.yen), shock: L(n.sales.shock) }, typical_error_pct: +(n.sales.band * 100).toFixed(1) } };
    },
    get_series({ series = ["arrivals_CN"], start = "2019-01", end = "2030-12" } = {}) {
      const rows = state.D.monthly.filter((r) => r.month >= start && r.month <= end);
      const chart = { type: "line", x: rows.map((r) => r.month), series: [] }, data = {};
      series.forEach((s) => {
        if (!SERIES[s]) { data[s] = "unknown series"; return; }
        const [col, label, unit] = SERIES[s]; const vals = rows.map((r) => r[col]);
        data[s] = { label, unit, points: chart.x.map((m, i) => [m, vals[i]]).filter((p) => p[1] != null).slice(-60) };
        chart.series.push({ key: s, name: label, unit, data: vals });
      });
      chart.title = chart.series.map((s) => s.name).join(" vs ");
      return { data, _chart: chart };
    },
    run_scenario({ yen_change_pct = 0, event_cn = 0, event_kr = 0, event_tw = 0 } = {}) {
      const D = state.D, dfx = Math.log(1 + yen_change_pct / 100), cl = (x) => Math.max(-3, Math.min(3, Math.round(x || 0)));
      const sev = { CN: cl(event_cn), KR: cl(event_kr), TW: cl(event_tw) };
      const g = D.arrivals_model.gamma_korea, gs = g[0] + g[1];
      const arr = {}; ORIGINS.forEach((o) => (arr[o] = L(gs * sev[o])));  // visitor numbers do not respond to the yen (r = 0.15, n.s.), so no FX term
      const sw = ORIGINS.reduce((t, o) => t + D.weights_last[o] * sev[o], 0);
      const r = {};
      [["dutyfree_sales", "dl_df_sales_bn"], ["dutyfree_shoppers", "dl_df_shoppers"], ["spend_per_shopper", "dl_spend_per_shopper"]].forEach(([k, t]) => {
        const c = D.coef[t]; r[k] = { change_pct: L(c.beta_yen * dfx + (c.gamma0 + c.gamma1) * sw), typical_error_pct: +(c.rmse_in_sample * Math.SQRT2 * 100).toFixed(1) };
      });
      return { inputs: { yen_change_pct, events: sev }, arrivals_change_pct: arr, ...r,
        _chart: { type: "bar", title: "Expected change over two months", labels: ["China arrivals", "Korea arrivals", "Taiwan arrivals", "Duty-free sales", "Spend per shopper"],
          values: [arr.CN, arr.KR, arr.TW, r.dutyfree_sales.change_pct, r.spend_per_shopper.change_pct], unit: "%" } };
    },
    get_forecast() {
      const D = state.D;
      return { months: D.nowcast.map((n) => ({ month: n.month, yen_basis: n.fx_basis, dutyfree_sales_bn: +n.sales.level.toFixed(2), sales_change_pct: L(n.sales.dl),
        shoppers: Math.round(n.shoppers.level), spend_per_shopper_yen: Math.round(n.spend.level), drivers_pct: { season: L(n.sales.season), yen: L(n.sales.yen), shock: L(n.sales.shock) } })),
        typical_monthly_error_pct: +(D.nowcast[0].sales.band * 100).toFixed(1) };
    },
    get_backtest() {
      const D = state.D, a = D.backtest.arrivals, t = a.transfer_korea;
      const out = { test_window: D.meta.test,
        china_arrivals_after_advisory: { mean_error_yen_model_pct: +(t.by_origin.CN.window_mean_err_base * 100).toFixed(1), mean_error_with_shock_pct: +(t.by_origin.CN.window_mean_err_shock * 100).toFixed(1) },
        arrivals_pooled_rmse_pct: { yen_model: +(a.with_lag.fixed.rmse_base * 100).toFixed(1), with_shock: +(a.with_lag.fixed.rmse_shock * 100).toFixed(1), dm_p_value: +a.with_lag.fixed.dm_p_one_sided.toFixed(2) },
        caveat: "One major shock in 20 test months; gains are not statistically significant overall." };
      D.backtest.duty_free.with_lag.filter((r) => r.scheme === "fixed").forEach((r) => { out[r.target] = { rmse_yen_pct: +(r.rmse_base * 100).toFixed(1), rmse_shock_pct: +(r.rmse_shock * 100).toFixed(1), dm_p_value: +r.dm_p_one_sided.toFixed(2) }; });
      return out;
    },
    get_evidence() {
      const e = state.D.evidence, out = {};
      ["spend_per_shopper", "sales", "shoppers"].forEach((k) => (out[k] = { elasticity: +e[k].slope.toFixed(2), r: +e[k].r.toFixed(2), n_months: e[k].n, p_value: e[k].p }));
      out.placebo_us_arrivals_vs_dollar = { r: +e.placebo_us.r.toFixed(2), p_value: +e.placebo_us.p.toFixed(2) };
      const h = state.D.hermes; out.hermes_quarters_japan_faster = `${h.filter((x) => x.japan > x.apac_ex_japan).length} of ${h.length}`;
      return out;
    },
    search_news({ query = "", origin = "" } = {}) {
      let evs = [...state.D.events].sort((a, b) => b.date.localeCompare(a.date));
      if (origin) evs = evs.filter((e) => e.origins.includes(origin));
      const q = query.toLowerCase().trim();
      if (q) { const m = evs.filter((e) => q.split(/\s+/).some((w) => (e.text + " " + e.category).toLowerCase().includes(w))); if (m.length) evs = m; }
      return { events: evs.slice(0, 12).map((e) => ({ id: e.id, date: e.date, origins: e.origins, kind: e.kind, category: e.category, text: e.text, signed_score: e.signed_score, source: e.source })) };
    },
  };
  const TOOL_SCHEMAS = [
    { name: "get_status", description: "Current status by origin market, data dates and next month's duty-free forecast with its drivers.", input_schema: { type: "object", properties: {} } },
    { name: "get_series", description: "Monthly data series; returns points and draws a chart for the user.", input_schema: { type: "object", properties: { series: { type: "array", items: { type: "string", enum: Object.keys(SERIES) }, minItems: 1, maxItems: 3 }, start: { type: "string" }, end: { type: "string" } }, required: ["series"] } },
    { name: "run_scenario", description: "What-if: yen move in % (positive = weaker yen) and new events per origin scored -3 (travel advisory with airline refunds) to +3. Two-month effects with typical errors; draws a chart.", input_schema: { type: "object", properties: { yen_change_pct: { type: "number" }, event_cn: { type: "integer" }, event_kr: { type: "integer" }, event_tw: { type: "integer" } } } },
    { name: "get_forecast", description: "Four-month forecast of duty-free sales, shoppers and spend per shopper with drivers.", input_schema: { type: "object", properties: {} } },
    { name: "get_backtest", description: "Out-of-sample accuracy of the yen model with and without the shock signal.", input_schema: { type: "object", properties: {} } },
    { name: "get_evidence", description: "Yen elasticities, correlations, placebo test, Hermès check.", input_schema: { type: "object", properties: {} } },
    { name: "search_news", description: "Scored events, filterable by keyword and origin (CN, KR, TW).", input_schema: { type: "object", properties: { query: { type: "string" }, origin: { type: "string", enum: ["", "CN", "KR", "TW"] } } } },
  ];

  // ---------- loading ----------
  async function withTimeout(p, ms) { return Promise.race([p, new Promise((_, rej) => setTimeout(() => rej(new Error("timeout")), ms))]); }
  function banner(text) {
    let b = document.getElementById("boot-banner");
    if (!text) { if (b) b.remove(); return; }
    if (!b) { b = document.createElement("div"); b.id = "boot-banner"; b.setAttribute("role", "status");
      b.style.cssText = "position:fixed;left:50%;top:16px;transform:translateX(-50%);z-index:99;background:#24345f;color:#fff;padding:10px 16px;border-radius:10px;font-size:14px;box-shadow:0 6px 20px rgba(0,0,0,.2)";
      document.body.appendChild(b); }
    b.textContent = text;
  }
  async function load() {
    const sameOrigin = !API;
    const t0 = Date.now();
    banner("Loading the Radar…");
    const slow = setTimeout(() => banner("Waking up the server. Free hosting sleeps when idle; this takes up to a minute."), 3000);
    try {
      // On a sleeping host the first request waits while it starts, so allow up to 70 s when the site and API share a host.
      const h = await withTimeout(fetch(API + "/api/health"), sameOrigin && location.hostname !== "localhost" ? 70000 : 4000);
      if (h.ok) {
        state.health = await h.json();
        state.D = await (await fetch(API + "/api/radar")).json();
        state.mode = "live";
        clearTimeout(slow); banner("");
        return state;
      }
    } catch (e) { /* no server: demo mode */ }
    clearTimeout(slow); banner("");
    state.D = await (await fetch("data/radar.json")).json();
    state.mode = "demo";
    return state;
  }
  async function api(path, opts) {
    const r = await fetch(API + path, opts);
    if (!r.ok) { let m = r.status + ""; try { m = (await r.json()).detail || m; } catch (e) { /* keep */ } throw new Error(m); }
    return r.json();
  }
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* storage unavailable */ } },
  };

  return { C, NAME, ORIGINS, API, state, f, el, baseOpt, chart, line, covidArea, renderSpec, resizeAll, tools, TOOL_SCHEMAS, load, api, store };
})();
