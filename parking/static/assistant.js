import { $, api, busy, h, t, understood } from "./app.js";

const form = $("#chat"), log = $("#log");

async function ask(message) {
  log.append(h("div", { class: "msg me" }, h("p", {}, message)));
  const a = await api("POST", "/api/chat", { message });
  if (!a) return;
  const reply = h("div", { class: "msg bot" }, h("p", {}, a.reply), a.link && h("p", {}, h("a", { href: a.link.url }, a.link.label)),
    h("details", { open: true }, h("summary", {}, t.understood), understood(a)));
  log.append(reply);
  reply.scrollIntoView({ block: "nearest" });
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const message = $("#message").value.trim();
  if (!message) return;
  $("#message").value = "";
  busy(event.submitter, () => ask(message)).then(() => $("#message").focus());
});
$("#examples").addEventListener("click", (event) => { if (event.target.matches("button")) busy(event.target, () => ask(event.target.textContent)); });
