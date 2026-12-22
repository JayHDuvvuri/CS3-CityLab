const $ = (id) => document.getElementById(id);
const NS = "http://www.w3.org/2000/svg";
const OPTIONS = { today: "Today", curb: "Trucks in the curb lane", side: "Trucks on side streets" };
const MAP_PX_PER_M = 0.58;

const state = {
  corridors: [], corridor: null, blocks: new Set(),
  test: null, replay: null, replayFor: null,
  measure: "slow_trip", poll: 0,
};

// ---------------------------------------------------------------- helpers
async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }).catch(() => { throw new Error("CityLab is not answering. Start it again with: .venv/bin/python scripts/app.py"); });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || `The server answered ${res.status}.`);
  return data;
}

function svg(tag, attrs = {}, ...kids) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  el.append(...kids);
  return el;
}

function html(tag, props = {}, ...kids) {
  const el = Object.assign(document.createElement(tag), props);
  el.append(...kids);
  return el;
}

const mmss = (s) => `${Math.floor(Math.round(s) / 60)}:${String(Math.round(s) % 60).padStart(2, "0")}`;
const signed = (v, unit = "%") => `${v > 0 ? "+" : v < 0 ? "\u2212" : ""}${Math.abs(v)}${unit}`;
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const list = (a) => a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} and ${a.at(-1)}`;
const chip = (k) => { const i = html("i", { className: `chip c-${k}` }); i.setAttribute("aria-hidden", "true"); return i; };
const announce = (text) => { if ($("status").textContent !== text) $("status").textContent = text; };
const HINT = "Click the blocks where trucks could stop.";

function showError(message) {
  $("form-error").textContent = message || "";
  $("form-error").hidden = !message;
}

// ---------------------------------------------------------------- map
/** Corridor frame (along, across) to map metres, north up. */
function mapPoint([along, across]) {
  const c = state.corridor;
  return c.flip ? [-across, along] : [across, c.length_m - along];
}
const path = (shape, f = mapPoint) => "M" + shape.map((p) => f(p).map((v) => v.toFixed(1)).join(" ")).join("L");

function drawMap() {
  const c = state.corridor, map = $("map");
  const width = map.parentElement.clientWidth / MAP_PX_PER_M, half = width / 2, top = -70;
  map.setAttribute("viewBox", `${-half} ${top} ${width} ${c.length_m + 130}`);
  map.replaceChildren();
  const avenues = {};
  for (const s of c.streets) {
    map.append(svg("path", { class: "road", d: path(s.shape), "stroke-width": 6 + 3 * s.lanes }));
    if (/ Av$|^Broadway$/.test(s.name)) {
      for (const p of s.shape) {
        const [x, y] = mapPoint(p);
        if (y > 0 && y < 400) (avenues[s.name] ??= []).push(x);
      }
    }
  }
  for (const [name, xs] of Object.entries(avenues)) {
    const x = xs.reduce((a, b) => a + b, 0) / xs.length;
    if (Math.abs(x) < 60 || Math.abs(x) > half - 30) continue;
    map.append(svg("text", { class: "av-name", transform: `translate(${x + 9} 190) rotate(-90)` }, name));
  }
  const spine = c.blocks.flatMap((b) => b.shape);
  map.append(svg("path", { class: "avenue", d: path(spine) }), svg("path", { class: "avenue-in", d: path(spine) }));
  map.append(svg("g", { id: "alts" }));

  for (const b of c.blocks) {
    const pts = b.shape.map(mapPoint), a = pts[0], z = pts.at(-1);
    const y0 = Math.min(a[1], z[1]) + 8, y1 = Math.max(a[1], z[1]) - 8, x = (a[0] + z[0]) / 2;
    const g = svg("g", {
      class: "block", role: "checkbox", tabindex: -1, "data-edge": b.edge,
      "aria-label": b.label + (b.blocked ? `. ${b.blocked}` : ""), "aria-disabled": !!b.blocked, "aria-checked": false,
    },
    svg("title", {}, b.blocked ? `${b.label}: ${b.blocked.toLowerCase()}` : b.label),
    svg("rect", { class: "hit", x: x - 60, y: y0 - 8, width: 120, height: y1 - y0 + 16 }),
    svg("path", { class: "face", d: `M${a[0]} ${a[1] < z[1] ? y0 : y1}L${z[0]} ${a[1] < z[1] ? y1 : y0}` }));
    map.append(g);
  }
  for (const s of c.stops) {
    const [x, y] = mapPoint(s);
    map.append(svg("circle", { class: "bus-stop", cx: x, cy: y, r: 11 }));
  }
  const signs = [[c.blocks[0].start, c.blocks[0].shape[0]], ...c.blocks.map((b) => [b.end, b.shape.at(-1)])];
  for (const [name, p] of signs) {
    if (!name || name === "End" || name === "Start") continue;
    const [x, y] = mapPoint(p), w = 20 + name.length * 13, cx = x - 44 - w / 2;
    map.append(svg("g", { class: "sign" }, svg("rect", { x: cx - w / 2, y: y - 16, width: w, height: 32, rx: 5 }),
      svg("text", { x: cx, y: y + 9 }, name)));
  }
  paintBlocks();
  const g = map.querySelector("[aria-checked=true]") ?? map.querySelector(".block[aria-disabled=false]");
  g?.setAttribute("tabindex", 0);
}

/** Same rule as side_street_change() on the server: side streets at the far end of the chosen blocks. */
function sideStreets() {
  const chosen = state.corridor.blocks.filter((b) => state.blocks.has(b.edge));
  return [...new Map(chosen.filter((b) => b.side).map((b) => [b.side.lane, b.side])).values()];
}

function paintBlocks() {
  for (const g of $("map").querySelectorAll(".block")) g.setAttribute("aria-checked", state.blocks.has(g.dataset.edge));
  const alts = $("map").querySelector("#alts");
  alts.replaceChildren(...sideStreets().map((s) => {
    const [a, z] = [mapPoint(s.shape[0]), mapPoint(s.shape.at(-1))];
    const d = Math.hypot(z[0] - a[0], z[1] - a[1]), at = (m) => [a[0] + (z[0] - a[0]) * m / d, a[1] + (z[1] - a[1]) * m / d];
    return svg("path", { class: "alt", d: `M${at(12)}L${at(Math.min(d, 124))}` });
  }));
  describeSetup();
}

let painting = null;
function setBlock(g, on) {
  if (!g) return;
  if (g.getAttribute("aria-disabled") === "true") { $("map-hint").textContent = `${g.getAttribute("aria-label")}.`; return; }
  $("map-hint").textContent = HINT;
  state.blocks[on ? "add" : "delete"](g.dataset.edge);
  paintBlocks();
}
$("map").addEventListener("pointerdown", (e) => {
  const g = e.target.closest(".block");
  if (!g || e.button) return;
  painting = e.pointerType === "mouse" ? !state.blocks.has(g.dataset.edge) : null;
  if (painting !== null) setBlock(g, painting);
});
$("map").addEventListener("pointerover", (e) => { if (painting !== null && e.buttons) setBlock(e.target.closest(".block"), painting); });
addEventListener("pointerup", () => { painting = null; });
$("map").addEventListener("click", (e) => {   // touch: a tap toggles, a drag scrolls
  const g = e.target.closest(".block");
  if (g && e.pointerType && e.pointerType !== "mouse") setBlock(g, !state.blocks.has(g.dataset.edge));
});
$("map").addEventListener("keydown", (e) => {
  const g = e.target.closest(".block");
  if (!g) return;
  if (e.key === " " || e.key === "Enter") { e.preventDefault(); setBlock(g, !state.blocks.has(g.dataset.edge)); return; }
  // one tab stop for the whole map; arrows move up and down the avenue as drawn
  const all = [...$("map").querySelectorAll(".block")], i = all.indexOf(g), down = state.corridor.flip ? 1 : -1;
  const to = { ArrowDown: i + down, ArrowRight: i + down, ArrowUp: i - down, ArrowLeft: i - down, Home: 0, End: all.length - 1 }[e.key];
  if (to === undefined) return;
  e.preventDefault();
  if (!all[to]) return;
  g.setAttribute("tabindex", -1);
  all[to].setAttribute("tabindex", 0);
  all[to].focus({ preventScroll: true });
  all[to].scrollIntoView({ block: "nearest" });
});

// ---------------------------------------------------------------- setup
async function showCorridor(id, blocks) {
  const c = await api(`/api/corridors/${id}`);
  state.corridor = c;
  state.blocks = new Set(blocks ?? c.blocks.filter((b) => !b.blocked).slice(0, 6).map((b) => b.edge));
  for (const b of $("corridors").children) b.setAttribute("aria-pressed", b.dataset.id === id);
  $("street-name").textContent = c.street;
  $("traffic").replaceChildren(...c.traffic.map((t) => html("option", { value: t.factor },
    t.share >= 0.99 ? "the full traffic NYC counted" : `${Math.round(t.share * 100)}% of the traffic NYC counted`)));
  $("traffic").value = c.traffic.at(-1).factor;
  $("map-hint").textContent = HINT;
  drawMap();
  showChosen();
}

function showChosen() {
  const chosen = $("map").querySelectorAll("[aria-checked=true] .hit");
  if (chosen.length) {
    const box = $("map").parentElement, mid = chosen[chosen.length >> 1].getBoundingClientRect();
    box.scrollTop += mid.top - box.getBoundingClientRect().top - box.clientHeight / 2;
  }
}

function setup() {
  return {
    corridor: state.corridor.id, blocks: state.corridor.blocks.filter((b) => state.blocks.has(b.edge)).map((b) => b.edge),
    level: Number($("level").value), minutes: Number($("minutes").value), period: $("period").value,
    traffic: Number($("traffic").value), precision: document.querySelector("[name=precision]:checked").value,
  };
}

function describeSetup() {
  if (!state.corridor) return;
  const s = setup(), n = s.blocks.length;
  $("n-blocks").textContent = plural(n, "block");
  const room = n && s.minutes ? Math.round(n * 60 / s.minutes) : 0;
  $("capacity").textContent = !n ? "Choose at least one block on the map."
    : s.level > room ? `Each block has room for one truck at a time, so ${plural(n, "block")} can take about ${room} deliveries an hour. The rest will find every spot full.`
    : `Each block has room for one truck at a time. Spots would be full about ${Math.round(100 * s.level / room)}% of the time.`;
  savePlan(s);
  const r = state.test?.request;
  const same = !r || ["corridor", "level", "minutes", "period", "traffic"].every((k) => r[k] === s[k]) && r.blocks.join() === s.blocks.join();
  $("stale").hidden = same;
  if (!same) $("stale-for").textContent = describeRequest(state.test);
}

/** Keep an unfinished setup in the address, so a reload or a copied link brings it back. */
function savePlan(s) {
  if (location.hash.startsWith("#test=")) return;
  const picked = state.corridor.blocks.flatMap((b, i) => state.blocks.has(b.edge) ? [i] : []);
  history.replaceState(null, "", `#plan=${[s.corridor, s.level, s.minutes, s.period, s.traffic, s.precision, picked.join(".")].join(",")}`);
}

async function openPlan(text) {
  const [id, level, minutes, period, traffic, precision, picked = ""] = decodeURIComponent(text).split(",");
  await showCorridor(state.corridors.some((c) => c.id === id) ? id : state.corridors[0].id, []);
  const free = state.corridor.blocks;
  state.blocks = new Set(picked.split(".").filter(Boolean).map((i) => free[i]).filter((b) => b && !b.blocked).map((b) => b.edge));
  $("level").value = level;
  $("minutes").value = minutes;
  for (const [el, v] of [["period", period], ["traffic", traffic]]) if ([...$(el).options].some((o) => o.value === v)) $(el).value = v;
  document.querySelector(`[name=precision][value=${precision === "full" ? "full" : "quick"}]`).checked = true;
  drawMap();
  showChosen();
}

function describeRequest(t) {
  const r = t.request, street = state.corridors.find((c) => c.id === r.corridor)?.street;
  return `${street}, ${plural(r.blocks.length, "block")}, ${r.level} deliveries an hour, ${r.minutes} minutes each, ${r.period === "peak" ? "rush hour" : "off-peak"}`;
}

async function run(precision) {
  showError();
  if (!$("setup").reportValidity()) return;
  if (!state.blocks.size) { showError("Choose at least one block on the map, then run the test."); return; }
  $("run").disabled = true;
  try {
    const { id } = await api("/api/tests", { ...setup(), ...(precision && { precision }) });
    location.hash = `test=${id}`;
  } catch (e) { showError(e.message); }
  $("run").disabled = false;
}

// ---------------------------------------------------------------- test lifecycle
async function openTest(id) {
  const ticket = ++state.poll;
  stopReplay();
  Object.assign(state, { test: null, replay: null, replayFor: null });
  $("result").hidden = true;
  let first = true;
  while (ticket === state.poll) {
    let t;
    try { t = await api(`/api/tests/${id}`); } catch (e) {
      if (ticket === state.poll) { $("progress").hidden = true; showError(e.message); }
      return;
    }
    if (ticket !== state.poll) return;
    if (first) {
      first = false;
      await showCorridor(t.request.corridor, t.request.blocks);
      if (ticket !== state.poll) return;
      state.testCorridor = state.corridor;
      for (const k of ["level", "minutes", "period", "traffic"]) $(k).value = t.request[k];
      document.querySelector(`[name=precision][value=${t.request.precision}]`).checked = true;
      $("progress").hidden = false;
    }
    state.test = t;
    describeSetup();
    showProgress(t);
    if (t.has_replay && state.replayFor !== id) {
      state.replayFor = id;
      api(`/api/tests/${id}/replay`).then((r) => { if (ticket === state.poll) startReplay(r); }).catch((e) => showError(e.message));
    }
    if (t.status === "done") { showResult(t); loadHistory(); return; }
    if (t.status === "failed") { showError(`The test stopped early: ${t.error} Run it again; if it fails twice, the terminal running CityLab has the details.`); return; }
    if (t.status === "cancelled") return;
    await new Promise((r) => setTimeout(r, 600));
  }
}

function showProgress(t) {
  const active = t.status === "queued" || t.status === "running";
  $("progress").hidden = !active;
  if (!active) return;
  const done = t.stage === "sweep" ? 0.06 + 0.94 * t.done / t.total : 0.03;
  $("bar").style.transform = `scaleX(${done})`;
  $("bar-box").setAttribute("aria-valuenow", Math.round(100 * done));
  let text = "Waiting for the test before this one to finish\u2026";
  if (t.stage === "replay") text = "Simulating the street with and without the deliveries\u2026";
  if (t.stage === "sweep") text = `Finding the limit: ${t.done} of ${t.total} simulated hours done\u2026`;
  announce(t.stage === "sweep" ? "Finding the limit. The replay is ready below." : text);
  if ($("progress-text").textContent !== text) $("progress-text").textContent = text;
}

function limitCell(d, r) {
  const td = html("td", {}, d.limit === null ? `none up to ${r.max_level}` : `about ${d.limit}`);
  const [lo, hi] = d.limit_range ?? [null, null];
  if (lo !== null) td.append(html("small", { className: "sub" }, hi === null ? `could be ${lo} or more` : lo === hi ? "" : `likely ${lo} to ${hi}`));
  return td;
}

function showResult(t) {
  const r = t.result, o = r.options;
  $("result").hidden = false;
  $("answer").hidden = false;
  for (const el of document.querySelectorAll(".needs-sweep")) el.hidden = false;
  $("headline").textContent = r.headline;
  $("alternative").textContent = r.alternative;
  document.title = `${r.headline} | CityLab`;
  announce(`Test finished. ${r.headline} ${r.alternative}`);

  const row = (k) => {
    const d = o[k], base = k === "today";
    const cell = (value, change, bad) => {
      const td = html("td", { className: bad ? "bad" : "" }, value);
      if (!base) td.append(html("small", {}, signed(change)));
      return td;
    };
    return html("tr", {}, html("th", { scope: "row" }, chip(k), OPTIONS[k]),
      cell(mmss(d.trip_s), Math.round(100 * (d.trip_s - o.today.trip_s) / o.today.trip_s), -d.speed_change_pct > r.limits.speed_drop_pct),
      cell(mmss(d.slow_trip_s), Math.round(d.slow_trip_change_pct), d.slow_trip_change_pct > r.limits.slow_trip_rise_pct),
      html("td", {}, base ? "0" : String(Math.round(d.served_per_h))),
      base ? html("td") : limitCell(d, r));
  };
  $("compare").replaceChildren(
    html("thead", {}, html("tr", {}, html("td"), ...["Average bus trip", "Slowest 1 in 10 trips", "Trucks that got a spot, per hour", "Limit, deliveries an hour"].map((h) => html("th", { scope: "col" }, h)))),
    html("tbody", {}, ...Object.keys(OPTIONS).map(row)));
  $("compare-note").textContent = `Trip times are for the whole ${r.trip_miles}-mile stretch, at ${t.request.level} deliveries an hour. ` +
    `Buses count as unreliable when average speed drops more than ${r.limits.speed_drop_pct}% or the slowest trips take more than ${r.limits.slow_trip_rise_pct}% longer. ` +
    "The likely range shows how far the limit moves when the random events in the simulation change. It does not cover errors in the model itself.";

  state.measure = crossing(r, "speed") < crossing(r, "slow_trip") ? "speed" : "slow_trip";   // the one that sets the limit
  drawChart();
  drawBars(r);
  drawCaveats(t);
}

function drawBars(r) {
  const lost = r.options.curb.lost_by_block, chosen = new Set(state.test.block_labels);
  // with no overall slowdown, per-block differences are noise
  $("where").hidden = !lost.length || r.options.curb.speed_change_pct > -2;
  if ($("where").hidden) return;
  const [a, b] = r.options.curb.lane_changes, max = lost[0][1];
  const onSite = lost.filter(([k]) => chosen.has(k)).length;
  $("where-title").textContent = `Buses lose the most time from ${lost[0][0]}`;
  $("where-note").textContent = `Extra delay per bus trip with trucks in the curb lane. ${onSite === lost.length ? "All of these are blocks you chose" : `${onSite} of these ${lost.length} are blocks you chose`}. ` +
    `Buses have to pull out around the trucks: ${b.toFixed(0)} lane changes per trip, up from ${a.toFixed(0)}.`;
  $("bars").replaceChildren(...lost.flatMap(([k, v]) => {
    const bar = html("i");
    bar.style.width = `${82 * v / max}%`;
    return [html("span", {}, k), html("div", {}, bar, `${Math.round(v)} s`)];
  }));
}

function drawCaveats(t) {
  const r = t.result, q = t.request, c = state.testCorridor, items = [];
  const quick = q.precision === "quick";
  if (quick) items.push("This was a quick test: 4 simulated hours per point. The limit can move by several deliveries an hour in the full test, which uses 12.");
  const share = c.traffic.find((x) => x.factor === q.traffic)?.share ?? 1;
  items.push(`Traffic matters more than anything else here. You used ${Math.round(share * 100)}% of the volume NYC DOT counted. The model matched real bus speeds best at ${Math.round(c.traffic[0].share * 100)}%, so the true level is uncertain. Try both.`);
  items.push(`The model was tuned to MTA bus speeds on this stretch from August to December 2024 (typical error ${c.fit_error_mph} mph) and uses conditions from October 2025.`);
  for (const [k, where] of [["curb", "in the curb lane"], ["side", "on side streets"]]) {
    const o = r.options[k];
    if (o.served_per_h < 0.9 * q.level) items.push(`Only about ${Math.round(o.served_per_h)} of ${q.level} deliveries an hour found a spot ${where}. The others are left out of the simulation; in real life they might double-park.`);
    if (o.trips_missing > 0) items.push(`${plural(o.trips_missing, "bus trip")} did not finish with trucks ${where} and are missing from the averages, so real delays would be worse.`);
  }
  const empty = r.side_streets.filter((s) => !s.has_traffic).map((s) => s.name);
  if (empty.length) items.push(`The model has no traffic of its own on ${list(empty)}, so it can\u2019t show how trucks there would hold up other drivers.`);
  items.push("Pedestrians, right turns across the curb lane and signal timing are simplified.");
  $("caveat-list").replaceChildren(...items.map((i) => html("li", {}, i)));
  $("run-full").hidden = !quick;
}

// ---------------------------------------------------------------- chart
/** Deliveries an hour at which curb lane loading passes one measure's limit; Infinity if it never does. */
function crossing(r, measure) {
  const slow = measure === "slow_trip", limit = slow ? r.limits.slow_trip_rise_pct : r.limits.speed_drop_pct;
  const pts = r.options.curb.curve.map((p) => [p.level, slow ? p.slow_trip : -p.speed]);
  const i = pts.findIndex(([, v]) => v > limit);
  if (i < 1) return Infinity;
  const [[x0, v0], [x1, v1]] = [pts[i - 1], pts[i]];
  return x0 + (x1 - x0) * (limit - v0) / (v1 - v0);
}

function drawChart() {
  const r = state.test?.result;
  if (!r) return;
  const m = state.measure, slow = m === "slow_trip", o = r.options;
  const limit = slow ? r.limits.slow_trip_rise_pct : r.limits.speed_drop_pct;
  for (const b of document.querySelectorAll("[data-measure]")) b.setAttribute("aria-pressed", b.dataset.measure === m);
  $("chart-note").textContent = `${slow ? "How much longer the slowest 1 in 10 bus trips take" : "How much slower the average bus is"} than today, as deliveries increase. Above the red line, buses count as unreliable. Shading shows the likely range.`;
  const at = crossing(r, m), other = crossing(r, slow ? "speed" : "slow_trip");
  const subject = slow ? "The slowest trips" : "Average bus speed";
  $("chart-title").textContent = at === Infinity ? `${subject} ${slow ? "stay" : "stays"} within the limit up to ${r.max_level} deliveries an hour`
    : `${subject} ${slow ? "pass" : "passes"} the limit at about ${Math.round(at)} deliveries an hour`;
  if (other < at) $("chart-note").textContent += ` ${slow ? "Average speed passes its limit" : "The slowest trips pass their limit"} first, at about ${Math.round(other)}.`;
  $("chart-source").textContent = `Source: CityLab simulation in SUMO, ${state.test.request.precision === "full" ? 12 : 4} simulated hours per point, October 2025 conditions.`;
  const val = (p) => slow ? p.slow_trip : -p.speed;
  const W = Math.max(320, $("chart").clientWidth), narrow = W < 620, H = 330;
  const L = 52, R = narrow ? 14 : 190, T = 14, B = 52;
  /** Likely range of a point, low to high as drawn. Tests saved before ranges existed have none. */
  const band = (p) => slow ? p.slow_trip_range : p.speed_range && [-p.speed_range[1], -p.speed_range[0]];
  const all = [...o.curb.curve, ...o.side.curve].flatMap((p) => [val(p), ...(band(p) ?? [])]);
  const hi = Math.max(limit * 1.4, ...all) * 1.08, lo = Math.min(0, ...all) * 1.15;
  const x = (v) => L + (W - L - R) * Math.sqrt(v / r.max_level), y = (v) => T + (H - T - B) * (hi - v) / (hi - lo);
  const el = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${r.headline} ${r.alternative}` });
  const step = hi - lo > 50 ? 20 : hi - lo > 25 ? 10 : 5;
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) {
    el.append(svg("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: v ? "#e4e8e3" : "#9aa59e" }),
      svg("text", { x: L - 8, y: y(v) + 5, "text-anchor": "end" }, signed(v)));
  }
  const level = state.test.request.level;
  let lastX = -99;
  for (const { level: v } of o.curb.curve) {
    if (x(v) - lastX < 30) continue;
    lastX = x(v);
    el.append(svg("text", { x: x(v), y: H - B + 20, "text-anchor": "middle", class: v === level ? "strong" : "" }, v));
  }
  el.append(svg("text", { x: L, y: H - 8 }, narrow ? "Deliveries an hour" : "Deliveries an hour (spacing narrows to the right)"));
  el.append(svg("line", { x1: x(level), x2: x(level), y1: T, y2: H - B, stroke: "#1c2b27", "stroke-dasharray": "2 4" }),
    svg("text", { x: x(level) + 6, y: T + 10, class: "strong halo" }, `Your setup: ${level}`));
  el.append(svg("line", { x1: L, x2: W - R, y1: y(limit), y2: y(limit), stroke: "#c42f2f", "stroke-width": 2 }),
    svg("text", { x: L + 6, y: y(limit) - 7, class: "limit" }, `Limit ${signed(limit)}`));
  for (const [k, color] of [["side", "#1baf7a"], ["curb", "#eb6834"]]) {
    const c = o[k].curve;
    if (!band(c[0])) continue;
    const edge = [...c.map((p) => [p.level, band(p)[1]]), ...[...c].reverse().map((p) => [p.level, band(p)[0]])];
    el.append(svg("path", { d: `M${edge.map(([a, b]) => `${x(a)} ${y(b)}`).join("L")}Z`, fill: color, "fill-opacity": 0.16 }));
  }
  const ends = [];
  for (const [k, color, dash] of [["side", "#1baf7a", "7 5"], ["curb", "#eb6834", ""]]) {
    const pts = o[k].curve.map((p) => [x(p.level), y(val(p))]);
    el.append(svg("path", { d: "M" + pts.map((p) => p.join(" ")).join("L"), fill: "none", stroke: color, "stroke-width": 3, "stroke-linejoin": "round", "stroke-dasharray": dash }));
    for (const [cx, cy] of pts) el.append(svg("circle", { cx, cy, r: 5, fill: color, stroke: "#fff", "stroke-width": 2 }));
    ends.push([k, pts.at(-1)[1]]);
  }
  if (!narrow) {
    ends.sort((a, b) => a[1] - b[1]);
    if (ends[1][1] - ends[0][1] < 20) { ends[0][1] -= 10; ends[1][1] += 10; }
    for (const [k, ey] of ends) el.append(svg("text", { x: W - R + 12, y: ey + 5, class: "strong" }, OPTIONS[k]));
  }
  const cross = svg("line", { y1: T, y2: H - B, stroke: "#1c2b27", visibility: "hidden" });
  el.append(cross);
  const tip = html("div", { className: "tip", hidden: true });
  el.addEventListener("pointermove", (e) => {
    const box = el.getBoundingClientRect(), px = (e.clientX - box.left) * W / box.width;
    let i = 0;
    o.curb.curve.forEach((p, j) => { if (Math.abs(x(p.level) - px) < Math.abs(x(o.curb.curve[i].level) - px)) i = j; });
    const at = x(o.curb.curve[i].level);
    cross.setAttribute("x1", at); cross.setAttribute("x2", at); cross.setAttribute("visibility", "visible");
    tip.hidden = false;
    tip.style.left = `${Math.max(0, at > W / 2 ? at - 262 : at + 12)}px`;
    tip.replaceChildren(html("b", {}, `${o.curb.curve[i].level} deliveries an hour`), ...["curb", "side"].map((k) => {
      const p = o[k].curve[i];
      return html("div", {}, chip(k), `${signed(Math.round(val(p)))}${band(p) ? ` (${band(p).map((v) => signed(Math.round(v))).join(" to ")})` : ""}, ${Math.round(p.served)} trucks`);
    }));
  });
  el.addEventListener("pointerleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); });
  $("chart").replaceChildren(el, tip);
  if (narrow) $("chart").append(html("p", { className: "note" }, chip("curb"), OPTIONS.curb, " \u2002", chip("side"), OPTIONS.side));

  $("numbers").replaceChildren(
    html("thead", {}, html("tr", {}, ...["Deliveries an hour", "Curb lane: slowest trips", "average speed", "trucks served", "Side streets: slowest trips", "average speed", "trucks served"].map((h) => html("th", { scope: "col" }, h)))),
    html("tbody", {}, ...o.curb.curve.map((p, i) => html("tr", {}, html("th", { scope: "row" }, String(p.level)),
      ...[p, o.side.curve[i]].flatMap((q) => [signed(+q.slow_trip.toFixed(1)), signed(+q.speed.toFixed(1)), String(Math.round(q.served))]).map((v) => html("td", {}, v))))));
}
for (const b of document.querySelectorAll("[data-measure]")) b.addEventListener("click", () => { state.measure = b.dataset.measure; drawChart(); });

// ---------------------------------------------------------------- replay
const LENGTH = { bus: 12, loading_vehicle: 6.5, bus_lane_blocker: 6.5, background: 4.5 };
const COLOR = { bus: "#2a78d6", loading_vehicle: "#eb6834", bus_lane_blocker: "#3d3c39", background: "#a3aaa4" };
const player = { t: 0, playing: false, raf: 0, last: 0, rows: [] };

function stopReplay() { cancelAnimationFrame(player.raf); player.playing = false; player.rows = []; $("replay").hidden = true; }

function startReplay(r) {
  state.replay = r;
  for (const run of Object.values(r.runs)) run.passages.sort((a, b) => a[0] - b[0]);
  $("result").hidden = false;
  $("answer").hidden = !state.test.result;
  for (const el of document.querySelectorAll(".needs-sweep")) if (!state.test.result) el.hidden = true;
  $("replay").hidden = false;
  $("strips").replaceChildren();
  player.rows = Object.keys(OPTIONS).map((k) => {
    const stat = html("span"), canvas = html("canvas");
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", `Animated street: ${OPTIONS[k]}`);
    $("strips").append(html("div", { className: "strip" }, html("p", {}, html("b", {}, chip(k), OPTIONS[k]), stat), canvas));
    return { k, stat, canvas };
  });
  $("scrub").max = r.t1 - r.t0;
  layoutReplay();
  player.t = 0;
  setPlaying(!matchMedia("(prefers-reduced-motion: reduce)").matches);
}

/** Scales and a static street layer, shared by the three strips. */
function layoutReplay() {
  const r = state.replay;
  if (!r) return;
  const view = $("strips").clientWidth, sx = Math.max(view / (r.hi - r.lo), 0.9);
  $("strips").style.setProperty("--view", `${view}px`);
  const av = r.lanes.filter((l) => l.avenue).flatMap((l) => l.shape.map((p) => [p[1] - l.width / 2, p[1] + l.width / 2]));
  const a0 = Math.min(...av.map((p) => p[0])), a1 = Math.max(...av.map((p) => p[1]));
  const side = r.spots.side.map((p) => p[1]);
  const out0 = Math.max(14, ...side.map((v) => a0 - v + 14)), out1 = Math.max(14, ...side.map((v) => v - a1 + 14));
  const inner = 4.4, outer = 1.3, pad = 22;
  const g = { sx, inner, outer, width: Math.round((r.hi - r.lo) * sx), y0: pad + out0 * outer };
  g.height = Math.round(pad + (out0 + out1) * outer + (a1 - a0) * inner);
  g.X = (v) => (v - r.lo) * sx;
  g.Y = (v) => v < a0 ? g.y0 - (a0 - v) * outer : v > a1 ? g.y0 + (a1 - a0) * inner + (v - a1) * outer : g.y0 + (v - a0) * inner;
  player.g = g;
  const dpr = devicePixelRatio || 1;
  const base = player.base = document.createElement("canvas");
  for (const c of [base, ...player.rows.map((p) => p.canvas)]) {
    c.width = g.width * dpr; c.height = g.height * dpr;
    c.style.width = `${g.width}px`; c.style.height = `${g.height}px`;
  }
  const ctx = base.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.fillStyle = "#eef1ed";
  ctx.fillRect(0, 0, g.width, g.height);
  for (const l of [...r.lanes].sort((a, b) => a.avenue - b.avenue)) {
    ctx.beginPath();
    l.shape.forEach((p, i) => ctx[i ? "lineTo" : "moveTo"](g.X(p[0]), g.Y(p[1])));
    ctx.lineWidth = l.avenue ? l.width * inner - 1 : Math.max(5, l.width * sx);
    ctx.strokeStyle = l.bus_only ? "#f0cdc2" : l.avenue ? "#d3d8d2" : "#dde2dc";
    ctx.stroke();
  }
  ctx.fillStyle = "#51605b";
  ctx.font = "500 14px Overpass, sans-serif";
  ctx.textAlign = "center";
  let last = -99;
  for (const s of r.streets) {
    const x = g.X(s.along);
    if (x - last < 58 || x < 24 || x > g.width - 24) continue;
    last = x;
    ctx.lineWidth = 6; ctx.strokeStyle = "#eef1ed";
    ctx.strokeText(s.name, x, 15);
    ctx.fillText(s.name, x, 15);
  }
  drawReplay();
}

function drawFrame(row, t) {
  const r = state.replay, run = r.runs[row.k], g = player.g, dpr = devicePixelRatio || 1;
  const ctx = row.canvas.getContext("2d");
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.drawImage(player.base, 0, 0);
  ctx.scale(dpr, dpr);
  if (row.k !== "today") {
    ctx.strokeStyle = row.k === "curb" ? "#eb6834" : "#1baf7a";
    ctx.lineWidth = 2;
    for (const [a, c] of r.spots[row.k]) {
      if (row.k === "curb") ctx.strokeRect(g.X(a) - 5, g.Y(c) - 10, 8 + LENGTH.loading_vehicle * g.sx + 3, 20);
      else ctx.strokeRect(g.X(a) - 7, Math.min(g.Y(c), g.Y(c + Math.sign(c) * 6.5)) - 2, 14, 6.5 * g.outer + 4);
    }
  }
  const f = Math.min(t / r.step, run.frames.length - 1), i = Math.floor(f), mix = f - i;
  const now = run.frames[i], next = new Map(), nx = run.frames[i + 1] || [];
  for (let j = 0; j < nx.length; j += 4) next.set(nx[j], j);
  for (let j = 0; j < now.length; j += 4) {
    const type = r.types[run.types[now[j]]], n = next.get(now[j]);
    let a = now[j + 1], c = now[j + 2];
    if (n !== undefined) { a += (nx[n + 1] - a) * mix; c += (nx[n + 2] - c) * mix; }
    const h = now[j + 3] * Math.PI / 180, cos = Math.cos(h), sin = Math.sin(h), len = LENGTH[type];
    // SUMO positions are the front bumper
    const x = g.X(a / 10 - cos * len / 2), y = g.Y(c / 10 - sin * len / 2);
    const wide = type === "background" ? 1.3 : 2.1;
    const w = Math.abs(cos) * Math.max(len * g.sx, 5) + Math.abs(sin) * 5, d = Math.abs(cos) * wide * g.inner + Math.abs(sin) * len * g.outer;
    ctx.fillStyle = COLOR[type];
    ctx.beginPath();
    ctx.roundRect(x - w / 2, y - d / 2, w, d, 2);
    ctx.fill();
  }
}

function drawReplay() {
  const r = state.replay, t = player.t, abs = r.t0 + t;
  for (const row of player.rows) drawFrame(row, t);
  $("scrub").value = t;
  $("clock").textContent = mmss(t);
  // compare the same first n buses in every run, so an unfinished slow bus can't flatter a row
  const n = Math.min(...Object.values(r.runs).map((run) => { let k = 0; while (k < run.passages.length && run.passages[k][1] <= abs) k++; return k; }));
  for (const { k, stat } of player.rows) {
    if (!n) { stat.textContent = "Waiting for the first bus to get through"; continue; }
    const mean = (name) => r.runs[name].passages.slice(0, n).reduce((s, p) => s + p[1] - p[0], 0) / n;
    const extra = Math.round(mean(k) - mean("today"));
    stat.replaceChildren(html("strong", {}, mmss(mean(k))), ` through this section, first ${n === 1 ? "bus" : `${n} buses`}` + (k === "today" ? "" : `, ${extra < 0 ? "\u2212" : "+"}${mmss(Math.abs(extra))}`));
  }
}

function tick(now) {
  if (!player.playing) return;
  player.t += Math.max(0, Math.min(0.1, (now - player.last) / 1000)) * Number($("speed").value);
  player.last = now;
  const end = state.replay.t1 - state.replay.t0;
  if (player.t >= end) { player.t = end; setPlaying(false); }
  drawReplay();
  if (player.playing) player.raf = requestAnimationFrame(tick);
}

function setPlaying(on) {
  if (on && player.t >= state.replay.t1 - state.replay.t0) player.t = 0;
  player.playing = on;
  $("play").textContent = on ? "Pause" : "Play";
  cancelAnimationFrame(player.raf);
  if (on) { player.last = performance.now(); player.raf = requestAnimationFrame(tick); } else drawReplay();
}
$("play").addEventListener("click", () => setPlaying(!player.playing));
$("scrub").addEventListener("input", () => { player.t = Number($("scrub").value); drawReplay(); });

// ---------------------------------------------------------------- history and start
const when = (s) => new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(s.replace(" ", "T")));

async function loadHistory() {
  const tests = (await api("/api/tests")).filter((t) => t.id !== state.test?.id);
  $("history").hidden = !tests.length;
  $("history-list").replaceChildren(...tests.map((t) => html("li", {}, html("a", { href: `#test=${t.id}` },
    html("b", {}, t.headline || "Still running"), html("span", {}, when(t.created)),
    html("span", {}, `${describeRequest(t)}${t.request.precision === "full" ? ", full test" : ""}`)))));
}

$("setup").addEventListener("submit", (e) => { e.preventDefault(); run(); });
$("setup").addEventListener("input", describeSetup);
$("clear").addEventListener("click", () => { state.blocks.clear(); paintBlocks(); });
$("cancel").addEventListener("click", () => state.test && api(`/api/tests/${state.test.id}/cancel`, {}).catch((e) => showError(e.message)));
$("run-full").addEventListener("click", () => {
  $("run-full").disabled = true;
  const r = state.test.request;   // the setup these results are for, not later edits
  api("/api/tests", { ...r, precision: "full" }).then(({ id }) => { location.hash = `test=${id}`; scrollTo(0, 0); }).catch((e) => showError(e.message)).finally(() => { $("run-full").disabled = false; });
});
let resizing;
addEventListener("resize", () => { clearTimeout(resizing); resizing = setTimeout(() => { if (state.corridor) drawMap(); layoutReplay(); drawChart(); }, 120); });

function route() {
  showError();
  const m = location.hash.match(/^#test=([\w-]+)$/);
  if (m) return openTest(m[1]).then(() => loadHistory());
  const plan = location.hash.match(/^#plan=(.+)$/);
  if (plan) { state.poll++; return openPlan(plan[1]).then(() => loadHistory()); }
  return null;
}
addEventListener("hashchange", () => {
  scrollTo(0, 0);
  route()?.catch((e) => showError(e.message));
});
document.querySelector(".skip").addEventListener("click", (e) => { e.preventDefault(); $("level").focus(); });

async function start() {
  await document.fonts.load("500 13px Overpass");
  state.corridors = await api("/api/corridors");
  $("corridors").replaceChildren(...state.corridors.map((c) => {
    const b = html("button", { type: "button" }, c.street, html("small", {}, c.direction));
    b.dataset.id = c.id;
    b.addEventListener("click", () => { showError(); showCorridor(c.id).catch((e) => showError(e.message)); });
    return b;
  }));
  if (!route()) { await showCorridor(state.corridors[0].id); await loadHistory(); }
}
start().catch((e) => showError(e.message));
