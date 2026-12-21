import { $, api, arrivalBars, busy, drawMap, drawRoutes, fill, glyphs, h, optimize, percent, put, showForecast, t, table, trace, understood } from "./app.js";

// Search: both strategies on the same map
const map = $("#map");
async function compare() {
  const spot = $("#goal").value;
  const r = await api("GET", `/api/route/${spot}`);
  if (!r) return;
  map.querySelectorAll(".seen").forEach((c) => c.classList.remove("seen"));
  r.astar.explored.forEach(([row, col]) => map.querySelector(`[data-cell="${row},${col}"]`).classList.add("seen"));
  drawRoutes(map, [r.astar, { ...r.bfs, alt: true }]);
  table($("#compare"), ["", t.path_cost, t.explored], [["A*", r.astar, "#f5b301"], ["BFS", r.bfs, "#fff"]].map(([name, x, color]) => [
    h("span", { class: "key" }, h("i", { style: `background:${color}` }), name), String(x.cost), String(x.explored.length)]));
}
const dashboard = await api("GET", "/api/dashboard");
if (dashboard) { drawMap(map, dashboard.spots); compare(); }
$("#goal").addEventListener("change", compare);

// Knowledge
async function infer() {
  const facts = new FormData($("#facts")).getAll("fact");
  const r = await api("GET", "/api/infer?" + new URLSearchParams(facts.map((f) => ["fact", f])));
  if (r) put($("#fired"), r.fired.length ? trace(r.fired) : h("p", { class: "muted" }, t.nothing_follows));
}
$("#facts").addEventListener("change", infer);
infer();

// Uncertainty
async function posterior() {
  const r = await api("GET", "/api/arrival?" + new URLSearchParams(new FormData($("#evidence"))));
  if (r) put($("#posterior"), arrivalBars(r.arrival), h("p", {}, fill(t.hold_result, { n: r.hold_minutes })));
}
$("#evidence").addEventListener("change", posterior);
posterior();

$("#optimize").addEventListener("click", (event) => busy(event.target, () => optimize($("#optimized"))));
showForecast($("#forecast"));

// Neural network: read one of the drawn samples
const sample = "/static/samples/KA482TV.jpg";
const photo = new FormData();
photo.append("photo", await (await fetch(sample)).blob(), "sample.jpg");
const found = await api("POST", "/api/plate", photo);
if (found) put($("#reading"), h("p", {}, h("img", { src: sample, alt: found.plate, width: 260 })), glyphs(found.characters), h("p", { class: "muted small" }, percent(found.confidence), " ", h("span", { class: "sim" }, t.simulated)));

// NLP
$("#chat").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.submitter, async () => {
    const a = await api("POST", "/api/chat", { message: $("#message").value });
    if (a) put($("#log"), understood(a), h("p", {}, a.reply));
  });
});
