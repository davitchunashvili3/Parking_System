import { $, api, clock, drawMap, drawRoutes, fill, h, lot, money, plate, put, showForecast, sim, t, table, when } from "./app.js";

const map = $("#map");
let picked = new URLSearchParams(location.search).get("spot");

async function pick(spot, moveFocus = false) {
  picked = spot.id;
  map.querySelectorAll("[data-spot]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.spot === spot.id));
  const category = h("select", {
    onchange: async (event) => { if (await api("PUT", `/api/spots/${spot.id}`, { category: event.target.value })) { await load(); } },
  }, lot.categories.map((c) => h("option", { value: c, selected: c === spot.category }, t[c])));
  const cost = h("dd", {}, "…");
  put($("#spot"),
    h("h2", { tabindex: "-1" }, `${t.spot} ${spot.id}`), h("p", {}, t[spot.status]),
    spot.plate && h("p", {}, plate(spot.plate), " ", `${spot.status === "occupied" ? t.since : t.expected} ${when(spot.since)}`),
    h("dl", { class: "facts" }, h("dt", {}, t.route_cost), cost),
    h("label", { class: "field" }, h("span", {}, t.change_category), category),
  );
  if (moveFocus) $("#spot h2").focus();
  const routes = await api("GET", `/api/route/${spot.id}`);
  if (!routes || picked !== spot.id) return;
  cost.textContent = routes.astar.cost;
  drawRoutes(map, [routes.astar]);
}

async function load() {
  const d = await api("GET", "/api/dashboard");
  if (!d) return;
  put($("#counter"),
    h("span", {}, h("strong", {}, String(d.counts.free)), `${t.free_now}, ${fill(t.of_total, { n: d.spots.length })}`),
    ...lot.categories.map((c) => h("span", {}, `${t[c]} `, h("b", {}, String(d.free_by_category[c])))),
    h("span", { class: "key" }, h("i", { style: "background:repeating-linear-gradient(135deg,#f5b301 0 3px,transparent 3px 6px)" }), `${t.reserved} `, h("b", {}, String(d.counts.reserved))),
    h("span", { class: "key" }, h("i", { style: "background:#dfe5ea" }), `${t.occupied} `, h("b", {}, String(d.counts.occupied))),
  );
  drawMap(map, d.spots, (spot) => pick(spot, true));
  const again = d.spots.find((s) => s.id === picked);
  if (again) pick(again);
  put($("#today"), h("dt", {}, t.revenue), h("dd", {}, money(d.revenue)), h("dt", {}, t.visits), h("dd", {}, String(d.visits)));
  put($("#waiting"), ...(d.waiting.length
    ? d.waiting.map((r) => h("p", {}, plate(r.plate), " ", fill(t.late_by, { n: r.minutes_late, hold: r.hold_minutes })))
    : [h("p", { class: "muted" }, t.waiting_none)]));
  table($("#movements"), [t.time, t.plate, "", t.spot, "", ""], d.movements.map((m) => [
    clock(m.at), plate(m.plate), t[m.kind], m.spot_id, m.fee === null ? "" : money(m.fee), m.simulated ? sim() : "",
  ]));
}

await load();
showForecast($("#forecast"));
// Refresh quietly, but never while someone is using the bay panel.
setInterval(() => { if (!document.hidden && !$("#spot").contains(document.activeElement) && !map.contains(document.activeElement)) load(); }, 20000);
