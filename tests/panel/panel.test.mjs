// Opens every page and dialog of the panel with a minimal stand-in for the browser, so an error that only shows
// when a page is drawn fails here and not in Home Assistant.
import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import vm from "node:vm";

const SOURCE = fs.readFileSync(new URL("../../custom_components/esp32_cc1101_usb/frontend/rf-remotes-panel.js", import.meta.url), "utf8");

class Node {
  constructor(tag = "") { this.tag = tag; this.kids = []; this.attrs = {}; this.on = {}; this.isConnected = true; this.classes = new Set(); this.classList = { add: (c) => this.classes.add(c), remove: (c) => this.classes.delete(c) }; }
  append(...k) { this.kids.push(...k); }
  replaceChildren(...k) { this.kids = k; }
  remove() { this.removed = true; }
  addEventListener(type, f) { (this.on[type] ||= []).push(f); }
  dispatchEvent(e) { (this.on[e.type] || []).forEach((f) => f(e)); return true; }
  setAttribute(k, v) { this.attrs[k] = v; }
  attachShadow() { return (this.shadowRoot = new Node("shadow")); }
  click() { return Promise.all((this.on.click || []).map((f) => f({ target: this, currentTarget: this, stopPropagation() {} }))); }
  type(value) { this.dispatchEvent({ type: "value-changed", detail: { value }, stopPropagation() {} }); } // into an ha-form
  *all() { yield this; for (const k of this.kids) if (k instanceof Node) yield* k.all(); }
  get text() { return [this.textContent || "", ...this.kids.map((k) => (k instanceof Node ? k.text : String(k)))].join(" ").replace(/\s+/g, " "); }
}

const button = (key, more) => ({ key, name: key.split(" - ")[1], entity_id: "button.x", codes: ["0x5A3C4F43"], bits: 32, protocol: 1, pulse_length: 260, repeats: null, send_mode: "code", recording: 65, unsure: false, same: [], ...more });
const signal = (id, more) => ({ id, time: "2026-01-01T10:00:00+00:00", direction: "rx", key: null, count: 1, bits: 32, protocol: 1, rssi: -40, code: "0x5A3C4F52", pulses: 65, similar: null, ...more });
const overview = () => ({
  entry_id: "e1", transceivers: [{ id: "e1", name: "One" }], learning: null,
  status: { connected: true, chip: true, port: "COM7", firmware: "3.8.7", firmware_latest: "4.0.0", update_entity: "update.fw" },
  devices: [{ name: "Empty", buttons: [] }, { name: "Fan", buttons: [
    button("Fan - Light"), button("Fan - Speed", { codes: ["0x10", "0x1F", "0x2E"] }), button("Fan - Old", { unsure: true, same: ["Fan - Light"] }), button("Fan - Raw", { codes: [], bits: null, send_mode: "raw" })] }],
  signals: [signal(3, { similar: "Fan - Speed" }), signal(2, { key: "Fan - Light", count: 4 }), signal(1, { direction: "tx", key: "Fan - Light" }), signal(0, { code: "", bits: null })],
});
const heard = (more) => ({ ok: false, frames: 0, presses: 0, codes: [], reason: "nothing", other: null, why: "no signal was received", rolling: false, recording: false, same: [], min_rssi: -60, ...more });

async function open(tab, { language = "en", data = overview(), answers = {} } = {}) {
  let Panel;
  const calls = [], toasts = [];
  const sandbox = { console, setTimeout, clearTimeout, HTMLElement: Node, CustomEvent: class { constructor(type, o) { Object.assign(this, { type }, o); } },
    document: { createElement: (x) => new Node(x) }, customElements: { get: () => class {}, define: (_, c) => { Panel = c; } }, history: { pushState() {}, replaceState() {} }, addEventListener() {}, removeEventListener() {} };
  sandbox.window = sandbox;
  sandbox.dispatchEvent = () => {};
  vm.runInNewContext(SOURCE, sandbox);
  const p = new Panel();
  let push;
  p.addEventListener("hass-notification", (e) => toasts.push(e.detail.message));
  p.route = { prefix: "/rf-remotes", path: `/${tab}` };
  p.hass = { language, states: {}, connected: true, callService: async (...a) => { calls.push(a); },
    connection: { addEventListener() {}, subscribeMessage: async (f) => { push = f; return async () => {}; } },
    callWS: async ({ type, entry_id, ...m }) => {
      const command = type.replace("esp32_cc1101_usb/", "");
      calls.push([command, m]);
      const answer = { get: data, send: { confirmed: true }, "signal/send": { confirmed: true }, "learn/start": heard(), "learn/save": { key: "Fan - New" }, export: { content: "{}" },
        "radio/get": { schema: [{ name: "port", required: true, default: "COM7", selector: {} }, { name: "repeats", required: true, default: 6, selector: {} }] }, ...answers }[command];
      if (answer instanceof Error) throw { code: "home_assistant_error", message: answer.message };
      return structuredClone(answer);
    } };
  await settle();
  const all = () => [...p.shadowRoot.all()].filter((n) => !n.removed);
  return { p, calls, toasts, push: (e) => push(e), all,
    page: () => p._body.text, modal: () => p._modalEl?.text,
    find: (tag, text, root = p.shadowRoot) => [...root.all()].find((n) => n.tag === tag && (n.text.trim() === text || n.label === text)),
    last: (command) => calls.filter(([c]) => c === command).at(-1)?.[1] };
}
const settle = () => new Promise((r) => setTimeout(r, 5));

test("remotes are listed with what is wrong with them", async () => {
  const x = await open("remotes");
  for (const text of ["Empty", "No buttons yet.", "Fan", "0x5A3C4F43", "3 codes", "recording", "same code", "check", "firmware 3.8.7; 4.0.0 is available"]) assert.ok(x.page().includes(text), text);
});

test("a received button lights up, and Send sends it", async () => {
  const x = await open("remotes");
  x.push({ what: "signals", data: signal(4, { key: "Fan - Light" }) });
  const item = x.all().find((n) => n.className === "item" && n.text.includes("Light"));
  assert.ok(item.classes.has("heard"));
  await x.find("ha-button", "Send", item).click();
  assert.equal(x.last("send").key, "Fan - Light");
  assert.deepEqual(x.toasts, ["Sent."]);
});

for (const key of ["Fan - Light", "Fan - Speed", "Fan - Old", "Fan - Raw"]) {
  test(`the page of ${key} opens and saves`, async () => {
    const x = await open("remotes");
    x.p._open(key);
    assert.match(x.page(), /Codes.*Details/);
    const form = x.all().find((n) => n.tag === "ha-form");
    form.type({ ...form.data, name: "New", repeats: 4 });
    await x.find("button", "Save").click();
    assert.deepEqual({ ...x.last("button/edit") }, { key, name: "New", device: "Fan", repeats: 4, send_mode: key === "Fan - Raw" ? "raw" : "code" });
    assert.equal(x.p._editing, null);
  });
}

test("forgetting a code keeps the others", async () => {
  const x = await open("remotes");
  x.p._open("Fan - Speed");
  await x.find("ha-icon-button", "Forget this code").click();
  assert.deepEqual([...x.last("button/edit").codes], ["0x1F", "0x2E"]);
  assert.equal(x.p._editing.key, "Fan - Speed");
});

test("learning a new button", async () => {
  const x = await open("remotes");
  await x.find("button", "Learn button").click();
  await x.find("ha-button", "Next").click();
  assert.deepEqual(x.toasts, ["Fill in the remote and the button."]);
  x.all().find((n) => n.tag === "ha-form").type({ device: "Fan", name: "New" });
  await x.find("ha-button", "Next").click();
  await settle();
  assert.match(x.modal(), /5 times.*Listening….*−?60 dBm/);
  const save = () => x.find("ha-button", "Save", x.p._modalEl);
  x.push({ what: "learning", data: heard({ frames: 4, ok: true, presses: 1, codes: ["0x1"], why: null }) });
  assert.match(x.modal(), /Press it 3 more times/);
  assert.ok(save().disabled, "one press does not show whether the code changes");
  x.push({ what: "learning", data: heard({ frames: 16, ok: false, presses: 4, reason: "mixed", why: "more than one button was received" }) });
  assert.match(x.modal(), /More than one button was received\./);
  assert.ok(save().disabled);
  x.push({ what: "learning", data: heard({ frames: 16, ok: true, presses: 4, codes: ["0x1", "0x2", "0x3"], rolling: true, why: null, same: ["Fan - Light"] }) });
  assert.match(x.modal(), /3 codes were heard.*0x3.*code of Fan - Light/);
  assert.ok(!save().disabled);
  await save().click();
  assert.deepEqual({ ...x.last("learn/save") }, { device: "Fan", name: "New" });
  assert.match(x.modal(), /Fan - New is saved/);
  assert.ok(!x.calls.some(([c]) => c === "learn/stop"), "saving already stopped listening");
});

test("closing the dialog stops listening, starting over does not", async () => {
  const x = await open("remotes");
  x.p._open("Fan - Light");
  await x.find("ha-button", "Learn again").click();
  await settle();
  await x.find("ha-button", "Accept weaker signals").click();
  await settle();
  assert.deepEqual({ ...x.last("learn/start") }, { key: "Fan - Light", min_rssi: -75 });
  assert.equal(x.calls.filter(([c]) => c === "learn/stop").length, 0);
  await x.find("ha-button", "Cancel").click();
  assert.equal(x.calls.filter(([c]) => c === "learn/stop").length, 1);
});

test("a failed save tells why and keeps listening", async () => {
  const x = await open("remotes", { answers: { "learn/save": new Error("'Fan - New' already exists.") } });
  x.p._listen({ device: "Fan", name: "New" });
  await settle();
  x.push({ what: "learning", data: heard({ frames: 16, ok: true, presses: 5, codes: ["0x1"], why: null }) });
  await x.find("ha-button", "Save", x.p._modalEl).click();
  assert.deepEqual(x.toasts, ["Not saved: 'Fan - New' already exists."]);
  assert.ok(x.p._learn.listening);
});

test("signals: every kind opens, and an unknown one can be saved", async () => {
  const x = await open("signals");
  assert.match(x.page(), /Unknown signal.*Fan - Light.*×4.*sent.*Unreadable signal/);
  for (const s of overview().signals) { x.p._signalDialog(s); assert.ok(x.modal().includes("Send it again")); }
  x.p._signalDialog(overview().signals[0]);
  await x.find("ha-button", "Yes, it was Fan - Speed").click();
  assert.deepEqual({ ...x.last("signal/add") }, { signal: 3, key: "Fan - Speed" });
  x.push({ what: "signals", data: signal(9, { code: "0xABC" }) });
  await new Promise((r) => setTimeout(r, 320));
  assert.ok(x.page().includes("0xABC"));
});

test("radio: status, settings and firmware", async () => {
  const x = await open("radio");
  assert.match(x.page(), /COM7.*Connected.*4\.0\.0 available.*Settings.*Backup/);
  const form = x.all().find((n) => n.tag === "ha-form");
  form.type({ port: "COM8", repeats: 9 });
  await x.find("ha-button", "Save").click();
  assert.deepEqual({ ...x.last("radio/set").settings }, { port: "COM8", repeats: 9 });
  x.p._installDialog();
  await x.find("ha-button", "Install").click();
  assert.equal(x.calls.at(-1)[1], "install");
  x.push({ what: "status", data: { ...overview().status, connected: false } });
  assert.match(x.page(), /not connected \(COM7\).*Not connected/);
});

test("renaming, deleting and importing ask first", async () => {
  const x = await open("remotes");
  x.p._renameDevice("Fan");
  x.all().find((n) => n.tag === "ha-form").type({ name: "Ceiling" });
  await x.find("ha-button", "Save").click();
  assert.deepEqual({ ...x.last("device/rename") }, { device: "Fan", name: "Ceiling" });
  x.p._deleteDevice("Fan");
  assert.equal(x.last("device/delete"), undefined);
  await x.find("ha-button", "Delete", x.p._modalEl).click();
  assert.equal(x.last("device/delete").device, "Fan");
  x.p._importDialog();
  await x.find("ha-button", "Import").click();
  assert.ok(x.toasts.includes("Choose a file."));
});

test("when the integration does not answer, the page says why", async () => {
  const x = await open("remotes", { data: new Error("No ESP32 CC1101 transceiver is set up.") });
  assert.match(x.page(), /No ESP32 CC1101 transceiver is set up/);
  x.p.disconnectedCallback();
});

for (const [type, fields] of Object.entries({
  switch: { power: { toggle: "Fan - Light" } },
  fan: { level: { mode: "direct", buttons: ["Fan - Speed", "Fan - Old"] } },
  light: { level: { mode: "steps", up: "Fan - Speed", down: "Fan - Old", steps: 3 } },
  number: { min: -2, max: 8, unit: "°", level: { mode: "steps", up: "Fan - Speed", wrap: true, steps: 5 } },
  cover: { open: "Fan - Speed", close: "Fan - Old", stop: "Fan - Light", travel_s: 20 },
})) {
  test("virtual " + type + " opens, syncs without sending and edits", async () => {
    const config = { type, name: "Example", ...fields };
    const v = { id: "example", name: config.name, type, config, state: {} };
    const x = await open("virtual", { data: { ...overview(), virtual: [v] } });
    assert.match(x.page(), /Example.*Unknown/);
    await x.find("ha-button", "Sync").click();
    assert.match(x.modal(), /actually/);
    await x.find("ha-button", "Sync", x.p._modalEl).click();
    assert.equal(x.last("virtual/set_state").virtual_id, v.id);
    assert.equal(x.last("virtual/send"), undefined);
    if (type === "switch") {
      await x.find("ha-button", "On").click();
      assert.equal(x.last("virtual/send").state.on, true);
    }
    await x.find("ha-icon-button", "Edit").click();
    assert.match(x.page(), /Attach to remote.*Delay between presses/);
    assert.ok(x.all().some((n) => n.tag === "optgroup" && n.attrs.label === "Fan"));
    if (type === "fan") await x.find("ha-icon-button", "Move down").click();
    await x.find("button", "Save").click();
    assert.equal(x.last("virtual/save").replacing_id, v.id);
    if (type === "fan") assert.equal(x.last("virtual/save").config.level.buttons[0], "Fan - Old");
    x.push({ what: "virtual", data: [{ ...v, broken: true }] });
    assert.match(x.page(), /Missing button/);
    await x.find("button", "Add virtual device").click();
    assert.match(x.page(), /Toggle/);
  });
}

test("every text has its Spanish, with the same values in it", async () => {
  const table = Object.fromEntries([...SOURCE.slice(SOURCE.indexOf("const ES = {"), SOURCE.indexOf("let spanish")).matchAll(/"((?:[^"\\]|\\.)*)": "((?:[^"\\]|\\.)*)"/g)].map((m) => [m[1], m[2]]));
  const used = new Set([...SOURCE.matchAll(/\bt\("((?:[^"\\]|\\.)*)"/g)].map((m) => m[1]));
  for (const tab of ["Remotes", "Virtual devices", "Signals", "Radio"]) used.add(tab);
  assert.deepEqual([...used].filter((x) => !table[x]), [], "without Spanish");
  assert.deepEqual(Object.keys(table).filter((x) => !used.has(x)), [], "no longer used");
  const values = (s) => (s.match(/\{\w+\}/g) || []).sort().join();
  for (const [en, es] of Object.entries(table)) assert.equal(values(en), values(es), en);
  assert.match((await open("remotes", { language: "es-ES" })).page(), /Aún no hay botones/);
});
