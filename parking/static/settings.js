import { $, api, busy, h, plate, t, table, toast } from "./app.js";

const input = (name, value, props) => h("input", { type: "number", name, value, required: true, ...props });

function addBand(band = { start_hour: "", price: 0, vip_price: 0 }) {
  const row = h("tr", {},
    h("td", {}, input("start_hour", band.start_hour, { min: 0, max: 23, "aria-label": t.from_hour })),
    h("td", {}, input("price", (band.price / 100).toFixed(2), { min: 0, max: 1000, step: 0.05, "aria-label": t.price })),
    h("td", {}, input("vip_price", (band.vip_price / 100).toFixed(2), { min: 0, max: 1000, step: 0.05, "aria-label": t.vip_price })),
    h("td", {}, h("button", { type: "button", class: "plain", onclick: () => row.remove() }, t.remove)));
  $("#bands tbody").append(row);
}

function showBands(bands) {
  table($("#bands"), [`${t.from_hour}, ${t.hour}`, t.price, t.vip_price, ""], []);
  bands.forEach(addBand);
}

$("#add").addEventListener("click", () => addBand());
$("#tariffs").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.submitter, async () => {
    const bands = [...$("#bands tbody").rows].map((row) => {
      const [start, price, vip] = [...row.querySelectorAll("input")].map((i) => Number(i.value));
      return { start_hour: start, price: Math.round(price * 100), vip_price: Math.round(vip * 100) };
    });
    const saved = await api("PUT", "/api/tariffs", { bands });
    if (saved) { showBands(saved); toast(t.saved); }
  });
});

const form = $("#vehicle"), PERMITS = ["vip", "disabled", "electric", "blocked"];
async function loadVehicles() {
  const vehicles = await api("GET", "/api/vehicles");
  if (!vehicles) return;
  table($("#vehicles"), [t.plate, t.owner, "", ""], vehicles.map((v) => [
    plate(v.plate), v.owner, PERMITS.filter((p) => v[p]).map((p) => t["permit_" + p]).join(", "),
    h("button", { type: "button", class: "plain", "aria-label": `${t.edit} ${v.plate}`, onclick: () => {
      form.plate.value = v.plate;
      form.owner.value = v.owner;
      PERMITS.forEach((p) => (form[p].checked = v[p]));
      form.plate.focus();
    } }, t.edit),
  ]));
}
form.addEventListener("submit", (event) => {
  event.preventDefault();
  busy(event.submitter, async () => {
    const data = { plate: form.plate.value, owner: form.owner.value, ...Object.fromEntries(PERMITS.map((p) => [p, form[p].checked])) };
    if (await api("POST", "/api/vehicles", data)) { form.reset(); toast(t.saved); loadVehicles(); }
  });
});

const bands = await api("GET", "/api/tariffs");
if (bands) showBands(bands);
loadVehicles();
