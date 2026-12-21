import { $, api, busy, clock, drawMap, drawRoutes, fill, glyphs, h, money, plate, put, sim, t, table, toast, trace, when } from "./app.js";

const form = $("#gate"), result = $("#result"), mapBox = result.firstElementChild, map = $("#map");

async function refresh() {
  const d = await api("GET", "/api/dashboard");
  if (!d) return;
  drawMap(map, d.spots);
  put($("#inside"), ...d.spots.filter((s) => s.status === "occupied").map((s) => h("option", { value: s.plate })));
}

async function read(file) {
  if (!file) return;
  const preview = $("#preview");
  URL.revokeObjectURL(preview.src);
  preview.src = URL.createObjectURL(file);
  preview.hidden = false;
  put($("#reading"), h("p", { class: "muted" }, t.photo_reading));
  const data = new FormData();
  data.append("photo", file);
  const found = await api("POST", "/api/plate", data);
  if (found) form.plate.value = found.plate;
  put($("#reading"), ...(found
    ? [glyphs(found.characters), h("p", { class: "small" }, fill(t.photo_read, { p: Math.round(found.confidence * 100) }))]
    : found === null ? [h("p", { class: "bad" }, t.photo_none)] : []));
}

$("#photo").addEventListener("change", (event) => read(event.target.files[0]));
const drop = $("#drop");
drop.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (event) => { event.preventDefault(); drop.classList.remove("over"); read(event.dataTransfer.files[0]); });
document.querySelectorAll("[data-sample]").forEach((button) => button.addEventListener("click", async () =>
  read(new File([await (await fetch(button.dataset.sample)).blob()], "sample.jpg"))));

async function enter(data) {
  const d = await api("POST", "/api/arrive", data);
  if (!d) return;
  await refresh();
  const delta = d.delta_minutes;
  const timing = delta === null || delta === undefined ? null
    : `${Math.abs(delta) <= 5 ? t.on_time : fill(delta < 0 ? t.early : t.late, { n: Math.abs(delta) })} (${t.booked_for}: ${when(d.booked_for)})`;
  put(result,
    h("p", { class: `verdict ${d.admitted ? "good" : "bad"}` }, d.admitted ? fill(t.admitted, { spot: d.spot_id }) : t.refused),
    h("p", {}, plate(d.plate), " ", t["reason_" + d.reason]),
    timing && h("p", {}, timing),
    d.admitted && h("p", {}, `${t[d.category]}. ${fill(t.walk_to, { place: t["building_" + d.building], n: d.walk })}`),
    mapBox, h("h2", { style: "margin-top:1rem" }, t.why), trace(d.fired));
  if (d.admitted) {
    drawRoutes(map, [d.route]);
    map.querySelector(`[data-spot="${d.spot_id}"]`).setAttribute("aria-pressed", "true");
  }
}

async function leave(data) {
  const bill = await api("GET", "/api/bill?" + new URLSearchParams({ plate: data.plate, at: data.at }));
  if (!bill) return;
  const parts = h("table");
  table(parts, [t.time, t.duration, t.price], bill.parts.map((p) => [`${when(p.from)} – ${clock(p.to)}`, `${p.minutes} ${t.min}`, money(p.price)]));
  const pay = h("button", { class: "primary", type: "button", onclick: () => busy(pay, async () => {
    const done = await api("POST", "/api/leave", { plate: bill.plate, at: bill.exited, paid: bill.fee });
    if (!done) return;
    await refresh();
    const message = fill(t.paid, { plate: done.plate, spot: done.spot_id });
    put(result, h("p", { class: "verdict good" }, message), mapBox);
    toast(message);
  }) }, `${t.pay} ${money(bill.fee)}`);
  put(result, h("h2", {}, t.bill), h("p", { class: "total" }, money(bill.fee)), h("p", {}, plate(bill.plate), ` ${t.spot} ${bill.spot_id}`),
    h("div", { class: "table-scroll" }, parts), h("p", { style: "margin-top:1rem" }, pay), h("p", { class: "muted small" }, sim(), " ", t.pay_note));
  pay.focus();
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(form));
  busy(event.submitter, () => (event.submitter.value === "enter" ? enter : leave)(data));
});
refresh();
