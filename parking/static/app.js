// Shared by every page: DOM helper, API calls, formatting, the lot map and the line chart.
export const t = JSON.parse(document.getElementById("strings").textContent);
export const lot = JSON.parse(document.getElementById("lot").textContent);
export const $ = (selector) => document.querySelector(selector);
export const now = document.body.dataset.now;

const SVG = "http://www.w3.org/2000/svg";
/** Create an element. Children are inserted as text or nodes, never as HTML. */
export function h(tag, props = {}, ...children) {
  const [name, svg] = tag.startsWith("svg:") ? [tag.slice(4), true] : [tag, false];
  const el = svg ? document.createElementNS(SVG, name) : document.createElement(name);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value === true ? "" : value);
  }
  el.append(...present(children));
  return el;
}
const present = (children) => children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false);
/** Replace the contents of an element; empty values are skipped. */
export const put = (el, ...children) => el.replaceChildren(...present(children));
export const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => values[key]);

export function toast(message, isError = false) {
  const el = $("#toast");
  el.className = isError ? "error" : "";
  el.textContent = message;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (el.textContent = ""), 6000);
}

/** Call the API. Failures are shown to the user and return undefined. */
export async function api(method, url, data) {
  const isFile = data instanceof FormData;
  try {
    const response = await fetch(url, {
      method,
      body: data === undefined || isFile ? data : JSON.stringify(data),
      headers: data === undefined || isFile ? {} : { "Content-Type": "application/json" },
    });
    const result = await response.json();
    if (response.ok) return result;
    toast(result.error, true);
  } catch {
    toast(t.err_network, true);
  }
}

/** Run an async handler with its button disabled, so a double click cannot submit twice. */
export async function busy(button, work) {
  button.disabled = true;
  try { await work(); } finally { button.disabled = false; }
}

const months = t.months.split(" ");
export const money = (tetri) => `${(tetri / 100).toFixed(2)} ₾`;
export const clock = (iso) => iso.slice(11, 16);
export const when = (iso) => iso.slice(0, 10) === now.slice(0, 10) ? clock(iso)
  : `${Number(iso.slice(8, 10))} ${months[iso.slice(5, 7) - 1]}, ${clock(iso)}`;
export const percent = (p) => `${Math.round(p * 100)}%`;
export function plate(value) {
  const text = value.replace(/^([A-Z]{2})(\d{3})([A-Z]{2})$/, "$1-$2-$3").replace(/^([A-Z]{3})(\d{3})$/, "$1-$2");
  return h("span", { class: "plate" }, h("span", {}, text));
}
export const sim = () => h("span", { class: "sim" }, t.simulated);
export function table(el, heads, rows) {
  el.replaceChildren(
    h("thead", {}, h("tr", {}, heads.map((head) => h("th", { scope: "col" }, head)))),
    h("tbody", {}, rows.map((cells) => h("tr", {}, cells.map((cell) => h("td", {}, cell))))),
  );
}

// --- Lot map
const BAY = { S: "standard", V: "vip", D: "disabled", E: "ev" };
const KIND = { ".": "road", "~": "crossing", "#": "kerb", G: "gate" };

/** Draw the car park. `spots` come from the API; onPick makes the bays selectable. */
export function drawMap(el, spots, onPick) {
  const byCell = Object.fromEntries(spots.map((s) => [s.cell.join(), s]));
  el.replaceChildren(...lot.map.flatMap((line, r) => [...line].map((ch, c) => {
    if (!BAY[ch]) {
      const building = "ABC".includes(ch);
      return h("span", {
        class: building ? "building" : KIND[ch], "data-cell": `${r},${c}`,
        title: building ? t["building_" + ch] : ch === "G" ? t.gate : undefined,
      }, building ? ch : ch === "G" ? "↑" : "");
    }
    const spot = byCell[`${r},${c}`];
    const opensDown = ".~G".includes(lot.map[r + 1]?.[c] ?? "#");
    return h(onPick ? "button" : "span", {
      type: onPick && "button", class: `bay ${spot.category} ${spot.status} ${opensDown ? "up" : "down"}`,
      "data-cell": `${r},${c}`, "data-spot": spot.id, onclick: onPick && (() => onPick(spot)),
      "aria-pressed": onPick && "false", "aria-label": `${spot.id}, ${t[spot.category]}, ${t[spot.status]}`,
    }, h("span", { class: "label" }, spot.id),
    ["disabled", "ev"].includes(spot.category) && h("svg:svg", { "aria-hidden": "true" }, h("svg:use", { href: `#i-${spot.category}` })));
  })));
}

/** Paint routes over the map: [{path, alt}]. Positions are measured, so it follows any screen size. */
export function drawRoutes(el, routes) {
  el.routes = routes;
  const paint = (moving) => {
    el.querySelector(".route")?.remove();
    const point = ([r, c]) => {
      const cell = el.querySelector(`[data-cell="${r},${c}"]`);
      return `${cell.offsetLeft + cell.offsetWidth / 2} ${cell.offsetTop + cell.offsetHeight / 2}`;
    };
    el.append(h("svg:svg", { class: moving ? "route moving" : "route", "aria-hidden": "true" }, el.routes.map(({ path, alt }) =>
      h("svg:path", { d: "M" + path.map(point).join("L"), pathLength: 1, class: alt && "alt" }))));
  };
  paint(true);
  if (!el.observer) {
    let width = el.offsetWidth;
    el.observer = new ResizeObserver(() => { if (el.offsetWidth !== width) { width = el.offsetWidth; paint(); } });
    el.observer.observe(el);
  }
}

// --- Line chart: one series, crosshair, table view
/** points: [{x, label, value}]; x is the short axis text, label the full one. limit: {value, label}. */
export function lineChart(el, { points, limit, heads, name }) {
  const box = h("div", { class: "chart" });
  const data = h("table");
  table(data, heads, points.map((p) => [p.label, String(p.value)]));
  el.replaceChildren(box, h("details", {}, h("summary", {}, t.show_table), h("div", { class: "table-scroll" }, data)));

  const paint = () => {
    const W = box.clientWidth, H = 220, left = 32, right = 12, top = 18, bottom = 24;
    const raw = Math.max(limit?.value ?? 0, ...points.map((p) => p.value), 4);
    const unit = [1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000, 2000].find((u) => raw / u <= 5) ?? raw;
    const max = Math.ceil(raw / unit) * unit;
    const x = (i) => left + (i * (W - left - right)) / (points.length - 1);
    const y = (v) => H - bottom - (v * (H - top - bottom)) / max;
    const line = points.map((p, i) => `${x(i)} ${y(p.value)}`).join("L");
    const ticks = Array.from({ length: Math.round(max / unit) + 1 }, (_, i) => i * unit);
    const every = Math.ceil(points.length / Math.max(2, Math.floor(W / 70)));
    const cross = h("svg:line", { class: "cross", y1: top, y2: H - bottom });
    const dot = h("svg:circle", { class: "dot", r: 5 });
    const pointer = h("svg:g", { visibility: "hidden" }, cross, dot);
    const tip = h("div", { class: "tip", hidden: true });
    const show = (event) => {
      const at = (event.clientX - box.getBoundingClientRect().left - left) / (W - left - right);
      const i = Math.max(0, Math.min(points.length - 1, Math.round(at * (points.length - 1))));
      cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i));
      dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(points[i].value));
      pointer.setAttribute("visibility", "visible");
      tip.hidden = false;
      tip.textContent = `${points[i].label}: ${points[i].value}`;
      tip.style.left = `${Math.max(70, Math.min(W - 70, x(i)))}px`;
    };
    const hide = () => { pointer.setAttribute("visibility", "hidden"); tip.hidden = true; };
    box.replaceChildren(h("svg:svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img", "aria-label": name, onpointermove: show, onpointerleave: hide },
      ticks.map((v) => [h("svg:line", { class: "grid", x1: left, x2: W - right, y1: y(v), y2: y(v) }), h("svg:text", { x: left - 8, y: y(v) + 4, "text-anchor": "end" }, String(v))]),
      limit && [h("svg:line", { class: "limit", x1: left, x2: W - right, y1: y(limit.value), y2: y(limit.value) }), h("svg:text", { x: W - right, y: y(limit.value) - 5, "text-anchor": "end" }, `${limit.label}: ${limit.value}`)],
      h("svg:path", { class: "area", d: `M${left} ${y(0)}L${line}L${x(points.length - 1)} ${y(0)}Z` }),
      h("svg:path", { class: "line", d: "M" + line }),
      points.map((p, i) => i % every === 0 && h("svg:text", { x: x(i), y: H - 6, "text-anchor": "middle" }, p.x)),
      pointer), tip);
  };
  paint();
  let width = box.clientWidth;
  new ResizeObserver(() => { if (box.clientWidth && box.clientWidth !== width) { width = box.clientWidth; paint(); } }).observe(box);
}

// --- Pieces used on two pages
export async function showForecast(el) {
  const data = await api("GET", "/api/forecast");
  if (data === undefined) return;
  if (data === null) return el.replaceChildren(h("p", { class: "muted" }, t.forecast_none));
  const chart = h("div");
  el.replaceChildren(chart, h("p", { class: "muted small" }, fill(t.forecast_note, { ...data, n: data.trained_on }), " ", sim()));
  lineChart(chart, {
    name: t.forecast_title, heads: [t.time, t.occupied], limit: { value: lot.bays, label: t.capacity },
    points: data.points.map((p) => ({ x: clock(p.at), label: when(p.at), value: p.occupied })),
  });
}

export async function optimize(el) {
  const r = await api("POST", "/api/optimize", {});
  if (!r) return;
  if (!r.moved.length) return el.replaceChildren(h("p", {}, fill(t.optimized_none, r)));
  const chart = h("div");
  el.replaceChildren(h("p", { class: "good" }, fill(t.optimized, { ...r, n: r.moved.length })), h("p", { class: "muted small" }, t.optimize_chart), chart);
  lineChart(chart, {
    name: t.optimize_chart, heads: [t.step, t.cells],
    points: r.history.map((v, i) => ({ x: String(i * 100), label: `${t.step} ${i * 100}`, value: v })),
  });
}

export function arrivalBars(arrival) {
  return h("div", { class: "bars" }, Object.entries(arrival).flatMap(([key, p]) => [
    h("span", {}, t["arrival_" + key]), h("span", {}, h("i", { style: `width:${p * 100}%` })), h("span", { class: "num" }, percent(p)),
  ]));
}

export function trace(fired) {
  return h("ol", { class: "trace" }, fired.map((step) => h("li", {}, h("b", {}, step.rule),
    `${step.if.map((f) => t["fact_" + f]).join(" ∧ ")} ⇒ ${t["fact_" + step.then]}`)));
}

export function glyphs(characters) {
  return h("ol", { class: "glyphs" }, characters.map((c) => h("li", {}, h("img", { src: c.image, alt: "" }), h("b", {}, c.char), percent(c.p))));
}

export function understood(answer) {
  const names = { at: t.time, minutes: t.duration, plate: t.plate, category: t.category, building: t.building };
  const show = { at: when, minutes: (m) => `${m} ${t.min}`, category: (c) => t[c], building: (b) => t["building_" + b] };
  return h("dl", { class: "facts small" }, h("dt", {}, t.intent), h("dd", {}, `${t["intent_" + answer.intent]}, ${percent(answer.confidence)}`),
    Object.entries(answer.entities).flatMap(([k, v]) => [h("dt", {}, names[k]), h("dd", {}, show[k] ? show[k](v) : v)]));
}

$("#theme").addEventListener("click", () => {
  const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = localStorage.theme = theme;
});
$("nav [aria-current]")?.scrollIntoView({ block: "nearest", inline: "center" });
