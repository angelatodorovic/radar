/* Flight-flow globe: arcs from China, Korea and Taiwan into Japan, thickness of traffic = monthly arrivals.
   Scrub or play through 2015 to the current month to watch the boom, COVID, the return and China's 2025-26 exit.
   Months JNTO has not published yet are projected by the arrivals model and drawn fainter. */
window.GlobeView = (function () {
  "use strict";
  const { C, f, el, state } = R;
  const CITIES = {
    CN: [[39.9, 116.4], [31.23, 121.47], [23.13, 113.26], [30.57, 104.07], [30.27, 120.15], [22.54, 114.06], [36.07, 120.38]],
    KR: [[37.46, 126.44], [35.18, 129.08], [37.56, 126.8]],
    TW: [[25.08, 121.23], [22.58, 120.35], [24.26, 120.62]],
  };
  const DEST = [[35.55, 139.78], [34.43, 135.23], [33.59, 130.45], [42.78, 141.69], [26.2, 127.65], [34.86, 136.81]];
  const COL = { CN: C.CNd, KR: C.KRd, TW: C.TWd };
  const LAND = { China: "CN", "South Korea": "KR", Taiwan: "TW" };
  const FOCUS = new Set(["Japan", "China", "South Korea", "Taiwan"]);
  const RGBA0 = { CN: "rgba(77,155,255,0.05)", KR: "rgba(255,138,76,0.05)", TW: "rgba(31,209,168,0.05)" };
  const RGBA = { CN: "rgba(77,155,255,0.22)", KR: "rgba(255,138,76,0.35)", TW: "rgba(31,209,168,0.4)" };
  let g = null, months = [], idx = 0, timer = null, rows = [], lastActual = 0;

  function hasWebGL() {
    try { const c = document.createElement("canvas"); return !!(c.getContext("webgl2") || c.getContext("webgl")); } catch (e) { return false; }
  }
  const rnd = (seed) => { const x = Math.sin(seed * 9301 + 49297) * 233280; return x - Math.floor(x); };

  function arcsFor(r) {
    const arcs = [], fade = r.proj ? 0.45 : 1;
    ["CN", "KR", "TW"].forEach((o, oi) => {
      const v = r["arr_" + o] || 0;
      const n = Math.max(0, Math.min(34, Math.round(v / 40000)));
      for (let i = 0; i < n; i++) {
        const s = CITIES[o][Math.floor(rnd(i * 7 + oi * 101) * CITIES[o].length)];
        const d = DEST[Math.floor(rnd(i * 13 + oi * 57) * (o === "CN" ? DEST.length : 4))];
        arcs.push({ startLat: s[0], startLng: s[1], endLat: d[0], endLng: d[1], color: [RGBA0[o], r.proj ? RGBA[o] : COL[o]],
          dash: (0.45 + rnd(i + oi) * 0.35) * fade, time: 1400 + rnd(i * 3 + oi) * 1600, o });
      }
    });
    return arcs;
  }

  function statusFor(S) { return S <= -2 ? "Leaving" : S <= -0.75 ? "Watch" : S >= 0.75 ? "Arriving" : "Stable"; }

  function update(i) {
    idx = i; const r = rows[i]; const D = state.D;
    el("g-month").textContent = f.monthLong(r.month) + (r.proj ? " (projected)" : "");
    el("stage").classList.toggle("is-proj", !!r.proj);
    const covid = r.month >= "2020-03" && r.month <= "2022-10";
    el("g-sub").textContent = r.proj
      ? "Not published yet: the model's projection from season and the shock index. JNTO publishes each month around the 18th of the next."
      : (covid ? "Borders closed (COVID)" : r.month === D.meta.last_data_month ? "Latest published month" : "Visitors to Japan") + ". One arc ≈ 40,000 visitors.";
    const prev = rows.find((x) => x.month === (+r.month.slice(0, 4) - 1) + r.month.slice(4));
    el("g-board").innerHTML = ["CN", "KR", "TW"].map((o) => {
      const v = r["arr_" + o], yoy = prev && prev["arr_" + o] ? v / prev["arr_" + o] - 1 : null;
      const st = statusFor(r["S_" + o] || 0);
      return `<div class="ob"><div class="t"><i style="background:${COL[o]}"></i>${R.NAME[o]}</div>
        <div class="v num">${r.proj ? "≈" : ""}${f.k(v)}</div><div class="s">${yoy == null ? "&nbsp;" : f.pct(yoy, 0) + " on a year earlier"}</div>
        <div class="flap s-${st.toLowerCase()}">${st.toUpperCase().split("").map((c) => `<span>${c}</span>`).join("")}</div></div>`;
    }).join("");
    el("g-range").value = i;
    if (g) {
      g.arcsData(arcsFor(r));
      const evs = D.events.filter((e) => e.kind === "travel" && e.date.slice(0, 7) === r.month);
      const rings = [];
      evs.forEach((e) => e.origins.forEach((o) => rings.push({ lat: CITIES[o][0][0], lng: CITIES[o][0][1], sev: Math.abs(e.signed_score), neg: e.signed_score < 0 })));
      g.ringsData(rings);
    }
  }

  function play() {
    const btn = el("g-play");
    if (timer) { clearInterval(timer); timer = null; btn.innerHTML = '<svg viewBox="0 0 24 24"><path d="M8 5v14l11-7z"/></svg>'; btn.setAttribute("aria-label", "Play the timeline"); return; }
    let i = idx >= lastActual ? 0 : idx;   // from the latest published month, play starts again at 2015 and runs into the projection
    update(i);
    btn.innerHTML = '<svg viewBox="0 0 24 24"><path d="M7 5h4v14H7zM13 5h4v14h-4z"/></svg>'; btn.setAttribute("aria-label", "Pause");
    timer = setInterval(() => {
      if (i >= rows.length - 1) { play(); return; }
      i++; update(i);
    }, matchMedia("(prefers-reduced-motion: reduce)").matches ? 400 : 140);
  }

  async function mount() {
    const D = state.D;
    rows = D.monthly.filter((r) => r.arr_CN != null).concat(D.arrivals_proj || []);
    months = rows.map((r) => r.month);
    const range = el("g-range"); range.max = rows.length - 1;
    range.addEventListener("input", () => { if (timer) play(); update(+range.value); });
    el("g-play").addEventListener("click", play);
    const lastYear = rows[rows.length - 1].month.slice(0, 4);
    const nProj = rows.filter((r) => r.proj).length;
    el("g-ticks").innerHTML = ["2015", "2018", "2020", "2023", lastYear].map((y) => `<span>${y}</span>`).join("")
      + (nProj ? `<i class="proj-band" style="width:${(nProj / Math.max(1, rows.length - 1) * 100).toFixed(2)}%" title="Projected months"></i>` : "");
    lastActual = rows.length - 1 - nProj;
    idx = lastActual;
    update(idx);
    if (!hasWebGL() || !window.Globe) { el("globe-fallback").hidden = false; return; }
    try {
      const node = el("globe");
      const countries = await (await fetch("data/countries.geo.json")).json();
      const mobile = matchMedia("(max-width: 860px)").matches;
      g = Globe({ animateIn: true })(node)
        .width(node.clientWidth).height(node.clientHeight)
        .backgroundColor("rgba(0,0,0,0)")
        .showAtmosphere(true).atmosphereColor("#5f7dff").atmosphereAltitude(0.16)
        .hexPolygonsData(countries.features.filter((ft) => !FOCUS.has(ft.properties.name))).hexPolygonResolution(3).hexPolygonMargin(0.42).hexPolygonUseDots(true)
        .hexPolygonColor(() => "rgba(150,170,230,0.30)")
        .polygonsData(countries.features.filter((ft) => FOCUS.has(ft.properties.name))).polygonAltitude(0.008)
        .polygonCapColor((ft) => ft.properties.name === "Japan" ? "rgba(245,248,255,0.95)" : RGBA[LAND[ft.properties.name]])
        .polygonSideColor(() => "rgba(10,18,48,0.6)").polygonStrokeColor(() => "rgba(255,255,255,0.25)")
        .arcColor("color").arcStroke(0.6).arcDashLength("dash").arcDashGap(0.5).arcDashInitialGap(() => Math.random()).arcDashAnimateTime("time").arcAltitudeAutoScale(0.35)
        .ringColor((d) => (t) => d.neg ? `rgba(255,107,107,${1 - t})` : `rgba(79,211,106,${1 - t})`).ringMaxRadius((d) => 2 + d.sev * 2.2)
        .ringPropagationSpeed(2.2).ringRepeatPeriod(700)
        .labelsData([{ lat: 35.68, lng: 139.76, t: "Tokyo" }, { lat: 34.69, lng: 135.5, t: "Osaka" }, { lat: 31.23, lng: 121.47, t: "Shanghai" }, { lat: 37.56, lng: 126.98, t: "Seoul" }, { lat: 25.03, lng: 121.56, t: "Taipei" }, { lat: 39.9, lng: 116.4, t: "Beijing" }])
        .labelLat("lat").labelLng("lng").labelText("t").labelAltitude(0.014).labelSize(mobile ? 1.1 : 0.8).labelDotRadius(0.25).labelColor((d) => (d.t === "Tokyo" || d.t === "Osaka" ? "#24345f" : "rgba(233,237,247,.9)")).labelResolution(2);
      const mat = g.globeMaterial(); mat.color.set("#0e1a3f"); mat.emissive && mat.emissive.set("#0a1230"); mat.shininess = 0.6;
      g.pointOfView(mobile ? { lat: 24, lng: 128, altitude: 1.9 } : { lat: 31, lng: 127, altitude: 0.95 }, 0);
      const ctl = g.controls(); ctl.enableZoom = false; ctl.autoRotate = false;
      new ResizeObserver(() => g.width(node.clientWidth).height(node.clientHeight)).observe(node);
      update(idx);
    } catch (e) {
      el("globe-fallback").hidden = false;
    }
  }
  return { mount, play };
})();
