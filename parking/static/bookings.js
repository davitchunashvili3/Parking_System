import { $, api, arrivalBars, busy, fill, h, optimize, percent, plate, put, sim, t, table, when } from "./app.js";

const form = $("#book");
for (const [key, value] of new URLSearchParams(location.search)) if (form.elements[key]) form.elements[key].value = value; // from the assistant

async function load() {
  const list = await api("GET", "/api/bookings");
  if (!list) return;
  if (!list.length) return put($("#list"), h("caption", { class: "muted" }, t.bookings_none));
  table($("#list"), [t.starts, t.plate, t.spot, t.building, t.no_show_risk, t.hold, ""], list.map((r) => [
    when(r.starts), plate(r.plate), r.category === "standard" ? r.spot_id : `${r.spot_id}, ${t[r.category]}`, t["building_" + r.building], percent(r.no_show_risk), `${r.hold_minutes} ${t.min}`,
    h("span", {}, h("button", { class: "plain", type: "button", "aria-label": `${t.cancel} ${r.plate}`, onclick: async (event) => {
      event.target.disabled = true;
      await api("DELETE", `/api/bookings/${r.id}`);
      load();
    } }, t.cancel), r.simulated ? sim() : ""),
  ]));
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.submitter, async () => {
    const r = await api("POST", "/api/bookings", Object.fromEntries(new FormData(form)));
    if (!r) return;
    const message = fill(t.booked, { spot: r.spot_id, hold: r.hold_minutes });
    put($("#risk"), h("p", { class: "good", style: "margin-top:1rem" }, message), arrivalBars(r.arrival));
    form.plate.value = "";
    load();
  });
});
$("#optimize").addEventListener("click", (event) => busy(event.target, async () => { await optimize($("#optimized")); await load(); }));
load();
