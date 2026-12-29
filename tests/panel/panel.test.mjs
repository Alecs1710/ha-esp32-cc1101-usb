// Opens every page and dialog of the panel with a minimal stand-in for the browser, so an error that only shows
// when a page is drawn fails here and not in Home Assistant.
import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import vm from "node:vm";

// The panel is a module that imports its copy of ha-panel-kit; for this stand-in the kit is put in front of it as
// plain script (its imports and exports taken out, in dependency order).
const FRONTEND = "../../custom_components/esp32_cc1101_usb/frontend/";
const read = (rel) => fs.readFileSync(new URL(FRONTEND + rel, import.meta.url), "utf8");
const plain = (text) => text.replace(/^import .*$/gm, "").replace(/^export \{[^}]*\}.*$/gm, "").replace(/^export /gm, "");
const SOURCE = ["dom", "style", "guard", "dialogs", "files", "router"].map((f) => plain(read(`kit/js/${f}.js`))).join("\n") + "\n" + plain(read("rf-remotes-panel.js"));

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
  *all() { yield this; for (const k of this.kids) if (k instanceof Node && !k.removed) yield* k.all(); }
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

function fakeHistory(path, dispatch) {
  const entries = [{ path, state: { scrollPosition: 42, ha: "keep" } }];
  let index = 0;
  function go(delta) {
    if (!entries[index + delta]) return;
    index += delta;
    dispatch({ type: "popstate", state: entries[index].state });
  }
  return {
    get state() { return entries[index].state; },
    get path() { return entries[index].path; },
    get length() { return entries.length; },
    pushState(state, _, url = this.path) {
      entries.splice(index + 1, Infinity, { path: url, state: structuredClone(state) });
      index++;
    },
    replaceState(state, _, url = this.path) { entries[index] = { path: url, state: structuredClone(state) }; },
    back() { go(-1); },
    forward() { go(1); },
  };
}

async function open(tab, { language = "en", data = overview(), answers = {}, prefix = "/rf-remotes", native = false, fab = true } = {}) {
  let Panel;
  const calls = [], toasts = [], listeners = new Map();
  const dispatch = (event) => {
    for (const [fn, once] of [...(listeners.get(event.type) || [])]) {
      if (once) listeners.get(event.type).delete(fn);
      fn(event);
    }
  };
  const history = fakeHistory(prefix + "/" + tab, dispatch);
  const sandbox = { console, setTimeout, clearTimeout, HTMLElement: Node, CustomEvent: class { constructor(type, o) { Object.assign(this, { type }, o); } },
    document: { createElement: (x) => new Node(x) }, customElements: { get: (tag) => tag === "rf-remotes-panel" ? Panel :
      (tag === "ha-fab" && !fab || !native && ["ha-switch", "ha-slider"].includes(tag)) ? undefined : class {}, define: (_, c) => { Panel = c; } },
    history, dispatchEvent: dispatch,
    addEventListener(type, fn, options) {
      if (!listeners.has(type)) listeners.set(type, new Map());
      listeners.get(type).set(fn, options?.once);
    },
    removeEventListener(type, fn) { listeners.get(type)?.delete(fn); } };
  sandbox.window = sandbox;
  sandbox.URL = URL;
  vm.runInNewContext(SOURCE, sandbox);
  const p = new Panel();
  p.connectedCallback();
  let push;
  p.addEventListener("hass-notification", (e) => toasts.push(e.detail.message));
  const route = () => { p.route = { prefix, path: history.path.slice(prefix.length) }; };
  sandbox.addEventListener("location-changed", route);
  sandbox.addEventListener("popstate", route);
  route();
  p.hass = { language, states: {}, connected: true, callService: async (...a) => { calls.push(a); },
    connection: { addEventListener() {}, subscribeMessage: async (f) => { push = f; return async () => {}; } },
    callWS: async ({ type, entry_id, ...m }) => {
      const command = type.replace("esp32_cc1101_usb/", "");
      calls.push([command, m]);
      const answer = { get: data, send: { confirmed: true }, "signal/send": { confirmed: true }, "learn/start": heard(), "learn/save": { key: "Fan - New" }, export: { content: "{}" },
        "radio/get": { schema: [{ name: "port", required: true, default: "COM7", selector: {} }, { name: "repeats", required: true, default: 6, selector: {} }] }, ...answers }[command];
      if (typeof answer === "function") return answer(m);
      if (answer instanceof Error) throw { code: "home_assistant_error", message: answer.message };
      return structuredClone(answer);
    } };
  await settle();
  const all = () => [...p.shadowRoot.all()].filter((n) => !n.removed);
  return { p, sandbox, calls, toasts, history, dispatch, push: (e) => push(e), all,
    page: () => p._body.text, modal: () => p._modalEl?.text,
    find: (tag, text, root = p.shadowRoot) => [...root.all()].find((n) => n.tag === tag && (n.text.trim() === text || n.label === text)),
    last: (command) => calls.filter(([c]) => c === command).at(-1)?.[1] };
}
const settle = () => new Promise((r) => setTimeout(r, 5));

const backArrow = (x) => x.all().find((node) => node.tag === "hass-tabs-subpage").backCallback();
const formFor = (x, name) => x.all().find((n) => n.tag === "ha-form" && n.schema.some((f) => f.name === name));

test("ordinary tab clicks push history and leave other links and modified clicks alone", async () => {
  const x = await open("remotes", { prefix: "/custom" });
  const click = (href, extra = {}) => {
    const event = { type: "click", button: 0, ...extra, preventDefault() { this.defaultPrevented = true; },
      stopPropagation() { this.stopped = true; }, composedPath: () => [{}, { tagName: "A", getAttribute: () => href }] };
    x.p.shadowRoot.dispatchEvent(event);
    return event.stopped;
  };
  assert.ok(!click("/custom/signals", { ctrlKey: true }));
  assert.ok(!click("/custom/signals", { button: 1 }));
  assert.ok(!click("/custom/remotes/button/Test"));
  assert.ok(!click("/elsewhere/virtual"));
  assert.ok(click("/custom/remotes"));
  assert.ok(click("/custom/virtual"));
  assert.ok(click("/custom/signals"));
  assert.equal(x.history.length, 3);
  x.history.back();
  assert.equal(x.p._tab, "virtual");
  x.history.back();
  assert.equal(x.p._tab, "remotes");
  x.history.forward();
  assert.equal(x.p._tab, "virtual");
  x.history.forward();
  assert.equal(x.p._tab, "signals");
});

test("extended HA fab uses the icon slot and falls back when unavailable", async () => {
  const x = await open("remotes");
  const fab = x.find("ha-fab", "Learn button");
  assert.equal(fab.attrs.slot, "fab");
  assert.equal(fab.attrs.extended, "");
  assert.equal(fab.kids[0].attrs.slot, "icon");
  const old = await open("virtual", { fab: false });
  await old.find("button", "Add virtual device").click();
  assert.ok(old.find("button", "Save"));
});

test("a new panel version loads the open page again only once", () => {
  let registered, reloads = 0, last = null;
  const load = () => vm.runInNewContext(SOURCE, {
    HTMLElement: Node, sessionStorage: { getItem: () => last, setItem: (_, v) => { last = v; } },
    customElements: { get: () => registered, define: (_, panel) => { assert.equal(registered, undefined); registered = panel; } },
    location: { reload: () => { reloads++; } },
  });
  load();
  assert.equal(reloads, 0);
  load(); load();
  assert.equal(reloads, 1);
});

test("features can be added, combined and removed", async () => {
  const x = await open("virtual/new");
  formFor(x, "name").type({ name: "Lamp" });
  formFor(x, "type").type({ type: "light" });
  await x.find("ha-button", "Add Power").click();
  formFor(x, "button").type({ button: "Fan - Light" });
  await x.find("ha-button", "Add Effect").click();
  await x.find("ha-icon-button", "Remove Effect").click();
  await x.find("ha-button", "Add Brightness").click();
  formFor(x, "levels").type({ levels: 4 });
  formFor(x, "up").type({ up: "Fan - Speed" });
  formFor(x, "wrap").type({ wrap: true });
  assert.equal(formFor(x, "down").schema[0].required, undefined);
  await x.find("ha-fab", "Save").click();
  const features = x.last("virtual/save").config.features;
  assert.equal(features.length, 2);
  assert.equal(features[1].levels, 4);
  assert.deepEqual({ ...features[1].control[0] }, { type: "steps", up: "Fan - Speed", wrap: true });
});

test("a button has its own URL and history preserves the list scroll and HA fields", async () => {
  const key = "Fan - A/B #1% á", data = overview();
  data.devices[1].buttons.push(button(key));
  const x = await open("remotes", { data, prefix: "/custom" });
  const h = x.history;
  x.p._open(key);
  assert.equal(h.path, "/custom/remotes/button/" + encodeURIComponent(key));
  assert.equal(h.length, 2);
  assert.equal(h.state.ha, "keep");
  assert.equal(h.state.scrollPosition, 0);
  assert.equal(x.p._editing.key, key);
  h.back();
  assert.equal(h.path, "/custom/remotes");
  assert.equal(x.p._editing, null);
  assert.equal(h.state.scrollPosition, 42);
  h.forward();
  assert.equal(x.p._editing.key, key);
  backArrow(x);
  assert.equal(h.path, "/custom/remotes");
  assert.equal(h.state.scrollPosition, 42);
  h.forward();
  assert.equal(x.p._editing.key, key);
});

test("Home Assistant route changes open and close a button without pushing history", async () => {
  const x = await open("remotes");
  x.p.route = { prefix: "/rf-remotes", path: "/remotes/button/Fan%20-%20Light" };
  assert.match(x.page(), /Codes.*Details/);
  x.p.route = { prefix: "/rf-remotes", path: "/remotes" };
  assert.equal(x.p._editing, null);
  assert.equal(x.history.length, 1);
});

test("a deep link waits for data and the arrow replaces it with the list", async () => {
  const x = await open("remotes/button/Fan%20-%20Light");
  assert.equal(x.p._editing.key, "Fan - Light");
  backArrow(x);
  assert.equal(x.history.path, "/rf-remotes/remotes");
  assert.equal(x.history.length, 1);
  assert.equal(x.history.state.ha, "keep");
  assert.equal(x.p._editing, null);
  for (const path of ["remotes/button/missing", "remotes/button/%bad", "virtual/device/missing"]) {
    const y = await open(path);
    assert.equal(y.history.path, "/rf-remotes/" + path.split("/")[0]);
    assert.equal(y.history.length, 1);
    assert.equal(y.p._editing, null);
  }
});

test("new and existing virtual devices can be reached with Back, Forward and reload", async () => {
  const config = { type: "switch", name: "Desk", features: [powerFeature()] };
  const v = { id: "desk/1", name: config.name, type: config.type, config, state: {} };
  const data = { ...overview(), virtual: [v] };
  const x = await open("virtual", { data });
  await x.find("ha-fab", "Add virtual device").click();
  assert.equal(x.history.path, "/rf-remotes/virtual/new");
  x.history.back();
  assert.equal(x.p._editing, null);
  x.history.forward();
  assert.ok(formFor(x, "device"));
  backArrow(x);
  await x.find("ha-icon-button", "Edit").click();
  assert.equal(x.history.path, "/rf-remotes/virtual/device/desk%2F1");
  const y = await open("virtual/device/desk%2F1", { data });
  assert.equal(y.p._editing.id, v.id);
  y.push({ what: "virtual", data: [] });
  assert.equal(y.history.path, "/rf-remotes/virtual");
  assert.equal(y.p._editing, null);
});

test("a rename replaces the editor URL even if the buttons event arrives first", async () => {
  const data = overview(), key = "Fan - Dim/2";
  const x = await open("remotes", { data, answers: { "button/edit": async () => {
    data.devices[1].buttons[0] = button(key);
    x.push({ what: "buttons" });
    await settle();
    return { key };
  } } });
  x.p._open("Fan - Light");
  await x.find("ha-fab", "Save").click();
  assert.equal(x.history.path, "/rf-remotes/remotes/button/" + encodeURIComponent(key));
  assert.equal(x.history.length, 2);
  assert.equal(x.p._editing.key, key);
  backArrow(x);
  assert.equal(x.history.path, "/rf-remotes/remotes");
  assert.equal(x.history.state.scrollPosition, 42);
});

test("Back dismisses a dialog without leaving the editor, and Escape pops only once", async () => {
  const x = await open("remotes");
  x.p._open("Fan - Light");
  const url = x.history.path;
  x.p._deleteButton("Fan - Light");
  assert.equal(x.history.path, url);
  assert.equal(x.history.state.rfDialog, true);
  x.history.back();
  assert.equal(x.modal(), undefined);
  assert.equal(x.p._editing.key, "Fan - Light");
  x.p._deleteButton("Fan - Light");
  x.dispatch({ type: "keydown", key: "Escape" });
  assert.equal(x.modal(), undefined);
  assert.equal(x.history.state.rfDialog, undefined);
  assert.equal(x.history.path, url);
  x.history.back();
  assert.equal(x.p._editing, null);
});

test("opening the sidebar replaces its empty path and keeps the list scroll", async () => {
  const x = await open("");
  assert.equal(x.history.path, "/rf-remotes/remotes");
  assert.equal(x.history.length, 1);
  assert.equal(x.history.state.scrollPosition, 42);
});

test("Back during a pending learning request prevents the dialog from reopening", async () => {
  let finish;
  const x = await open("remotes", { answers: { "learn/start": () => new Promise((resolve) => { finish = resolve; }) } });
  x.p._learnDialog({});
  const pending = x.p._listen({ device: "Fan", name: "Example" });
  x.history.back();
  finish(heard());
  await pending;
  assert.equal(x.modal(), undefined);
  assert.equal(x.history.state.rfDialog, undefined);
  assert.equal(x.calls.at(-1)[0], "learn/stop");
});

test("closing a dialog leaves a newer history entry alone", async () => {
  const x = await open("remotes");
  x.p._learnDialog({});
  x.history.pushState({ ha: "new" }, "", "/elsewhere");
  await x.find("ha-icon-button", "Close", x.p._modalEl).click();
  assert.equal(x.history.path, "/elsewhere");
  assert.equal(x.modal(), undefined);
});

test("switching dialogs uses one entry and navigation consumes it", async () => {
  const x = await open("remotes");
  x.p._learnDialog({});
  x.p._installDialog();
  assert.equal(x.history.length, 2);
  await x.find("ha-button", "Install").click();
  assert.equal(x.history.path, "/rf-remotes/radio");
  assert.equal(x.history.state.rfDialog, undefined);
  assert.equal(x.modal(), undefined);
  x.history.back();
  assert.equal(x.history.path, "/rf-remotes/remotes");
  assert.equal(x.history.state.rfDialog, undefined);
});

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
    await x.find("ha-fab", "Save").click();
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
  await x.find("ha-fab", "Learn button").click();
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

test("renaming and deleting ask first", async () => {
  const x = await open("remotes");
  x.p._renameDevice("Fan");
  x.all().find((n) => n.tag === "ha-form").type({ name: "Ceiling" });
  await x.find("ha-button", "Save").click();
  assert.deepEqual({ ...x.last("device/rename") }, { device: "Fan", name: "Ceiling" });
  x.p._deleteDevice("Fan");
  assert.equal(x.last("device/delete"), undefined);
  await x.find("ha-button", "Delete", x.p._modalEl).click();
  assert.equal(x.last("device/delete").device, "Fan");
});

const preview = { buttons: { new: ["A - B", "A - C"], replaced: ["Fan - Light"], deleted: ["Fan - Old"] }, virtual: { new: [], replaced: [], deleted: [], missing: ["Lamp"] } };

test("import takes pasted text, tells what it would do, and only then does it", async () => {
  const x = await open("radio", { answers: { "import/preview": preview, import: { buttons: 3, virtual: 1 } } });
  await x.find("ha-button", "Import…").click();
  const form = x.find("ha-form", "", x.p._modalEl);
  assert.equal(form.schema[0].label, "Or paste the export here");
  assert.equal(form.schema[0].selector.text.multiline, true);
  await x.find("ha-button", "Next").click();
  assert.ok(x.toasts.includes("Choose a file or paste an export."));
  assert.equal(x.last("import/preview"), undefined);
  form.type({ content: '{"version":2}', replace: true });
  await x.find("ha-button", "Next").click();
  assert.deepEqual({ ...x.last("import/preview") }, { content: '{"version":2}', replace: true });
  assert.equal(x.last("import"), undefined);
  for (const text of ["2 new · 1 replaced · 1 deleted", "none", "These are deleted: Fan - Old.", "to be chosen again afterwards: Lamp."]) assert.ok(x.modal().includes(text), text);
  await x.find("ha-button", "Back").click(); // with what was typed
  assert.equal(x.find("ha-form", "", x.p._modalEl).data.content, '{"version":2}');
  await x.find("ha-button", "Next").click();
  await x.find("ha-button", "Import").click();
  assert.deepEqual({ ...x.last("import") }, { content: '{"version":2}', replace: true });
  assert.equal(x.modal(), undefined);
  assert.ok(x.toasts.includes("Imported: 3 buttons and 1 virtual devices."));
  assert.equal(x.history.length, 2); // one entry for all its steps, gone back from
});

test("export asks what, and saves or copies it", async () => {
  const x = await open("radio", { answers: { export: ({ what }) => ({ content: `{"what":"${what}"}` }) } });
  const files = [], copied = [];
  Object.assign(x.sandbox, { Blob: class { constructor(parts) { this.text = parts.join(""); } }, navigator: { clipboard: { writeText: async (text) => copied.push(text) } },
    URL: { createObjectURL: (blob) => blob.text, revokeObjectURL() {} }, setTimeout: () => 0 });
  const create = x.sandbox.document.createElement;
  x.sandbox.document.createElement = (tag) => { const e = create(tag); if (tag === "a") e.click = () => files.push([e.attrs.download, e.attrs.href]); return e; };
  for (const [what, name] of [["complete", "rf-remotes.json"], ["buttons", "rf-buttons.json"], ["virtual", "rf-virtual.json"]]) {
    await x.find("ha-button", "Export…").click();
    if (what !== "complete") x.find("ha-form", "", x.p._modalEl).type({ what });
    await x.find("ha-button", "Copy").click();
    assert.equal(copied.at(-1), `{"what":"${what}"}`);
    await x.find("ha-button", "Save file").click();
    assert.deepEqual(files.at(-1), [name, `{"what":"${what}"}`]);
    assert.equal(x.modal(), undefined);
  }
});

test("the signals are copied as text", async () => {
  const x = await open("signals");
  const copied = [];
  x.sandbox.navigator = { clipboard: { writeText: async (text) => copied.push(text) } };
  await x.find("ha-button", "Copy log").click();
  await settle();
  const [head, ...lines] = copied[0].trimEnd().split("\n");
  assert.match(head, /newest first\. Firmware 3\.8\.7/);
  assert.equal(lines.length, 4);
  assert.match(lines[0], /^2026-01-01 \d\d:00:00\treceived\tunknown\t0x5A3C4F52\t32 bits\tprotocol 1\t65 pulses\t-40 dBm$/);
  assert.match(lines[1], /\treceived\tFan - Light\t.*\tx4$/);
  assert.match(lines[2], /\tsent\tFan - Light\t/);
  assert.match(lines[3], /\treceived\tno code\tprotocol 1/);
  assert.ok(x.toasts.includes("Copied."));
  x.p._data.signals = [];
  await x.find("ha-button", "Copy log").click();
  assert.equal(copied.length, 1);
  assert.ok(x.toasts.includes("Nothing to copy yet."));
});

test("Choose file fills the editable backup field and keeps Replace", async () => {
  const x = await open("radio", { answers: { "import/preview": preview, import: { buttons: 1, virtual: 0 } } });
  x.p._importDialog();
  const modal = x.p._modalEl, file = x.find("input", "", modal), form = x.find("ha-form", "", modal);
  assert.equal(file.attrs.type, "file");
  assert.equal(file.attrs.accept, ".json,application/json");
  assert.equal(file.attrs.style, "display:none");
  const choose = x.find("ha-button", "Choose file…", modal);
  assert.equal(choose.attrs.appearance, "plain");
  assert.equal(x.find("ha-svg-icon", "", choose).attrs.slot, "start");
  let clicked = false;
  file.addEventListener("click", () => { clicked = true; });
  await choose.click();
  assert.ok(clicked);
  form.type({ content: "", replace: true });
  file.files = [{ name: "example.json", text: async () => '{"version":1}' }];
  file.dispatchEvent({ type: "change" });
  await settle();
  assert.ok(x.modal().includes("example.json"));
  assert.equal(form.data.content, '{"version":1}');
  assert.equal(form.data.replace, true);
  form.type({ ...form.data, content: '{"version":2}' });
  await x.find("ha-button", "Next").click();
  await x.find("ha-button", "Import").click();
  assert.deepEqual({ ...x.last("import") }, { content: '{"version":2}', replace: true });
});

test("when the integration does not answer, the page says why", async () => {
  const x = await open("remotes", { data: new Error("No ESP32 CC1101 transceiver is set up.") });
  assert.match(x.page(), /No ESP32 CC1101 transceiver is set up/);
  x.p.disconnectedCallback();
});

function powerFeature() {
  return { role: "power", kind: "binary", control: [{ type: "toggle", button: "Fan - Light" }] };
}
const range = (role) => ({ role, kind: "range", min: 1, max: 5, levels: 5,
  control: [{ type: "steps", up: "Fan - Speed", down: "Fan - Old" }] });
const mode = { role: "preset", kind: "mode", options: ["Quiet", "Night"], control: [{ type: "cycle", button: "Fan - Raw", values: ["Quiet", "Night"] }] };
for (const [type, features] of Object.entries({
  switch: [powerFeature()],
  fan: [powerFeature(), range("speed"), mode],
  light: [powerFeature(), range("brightness")],
  number: [range("value")],
  cover: [{ role: "position", kind: "range", control: [{ type: "timed", open: "Fan - Speed", close: "Fan - Old", stop: "Fan - Light", travel_s: 20 }] }],
})) {
  test("virtual " + type + " opens, syncs without sending and edits", async () => {
    const config = { type, name: "Example", features };
    const v = { id: "example", name: config.name, type, config, state: {} };
    const x = await open("virtual", { data: { ...overview(), virtual: [v] } });
    assert.match(x.page(), /Example.*Unknown/);
    await x.find("ha-button", "Sync…").click();
    assert.match(x.modal(), /actually/);
    await x.find("ha-button", "Sync", x.p._modalEl).click();
    assert.equal(x.last("virtual/set_state").virtual_id, v.id);
    assert.equal(x.last("virtual/send"), undefined);
    for (const { role, kind } of features) {
      const field = formFor(x, role);
      const value = kind === "binary" ? true : kind === "mode" ? "Night" : 2;
      if (kind === "range") assert.equal(field.schema[0].selector.number.mode, "slider");
      field.type({ [role]: value });
      assert.equal(x.last("virtual/send").state[role], value);
    }
    await x.find("ha-icon-button", "Edit").click();
    assert.ok(formFor(x, "device"));
    assert.equal(formFor(x, "delay_ms").schema[0].selector.number.mode, "box");
    const options = x.all().flatMap((n) => n.schema || []).flatMap((f) => f.selector.select?.options || []);
    assert.ok(options.some((o) => o.value === "Fan - Light" && o.label === "Fan › Light"));
    assert.ok(!x.all().some((n) => ["input", "select", "option", "output", "button"].includes(n.tag)));
    await x.find("ha-fab", "Save").click();
    assert.equal(x.last("virtual/save").replacing_id, v.id);
    x.push({ what: "virtual", data: [{ ...v, broken: true }] });
    assert.match(x.page(), /Missing button/);
    await x.find("ha-fab", "Add virtual device").click();
    assert.ok(x.find("ha-button", "Add Power"));
  });
}

test("a fan offers the unused direction button of its remote", async () => {
  const data = overview();
  const fan = data.devices[1];
  fan.buttons.push(button("Fan - Cambio de Dirección"));
  data.devices.push({ name: "Other", buttons: [button("Other - Oscillate")] });
  const config = { type: "fan", name: "Example", delay_ms: 600, features: [powerFeature()] };
  const v = { id: "example", name: "Example", type: "fan", config, state: {} };
  data.virtual = [v];
  const x = await open("virtual", { data });
  assert.match(x.page(), /Cambio de Dirección/);
  assert.ok(!x.find("ha-button", "Add Oscillation")); // that one is on another remote
  await x.find("ha-button", "Add Direction").click();
  const sent = x.last("virtual/save");
  assert.equal(sent.replacing_id, "example");
  assert.deepEqual([...sent.config.features.map((f) => f.role)], ["power", "direction"]);
  const [control] = sent.config.features[1].control;
  assert.equal(control.type + " " + control.button, "toggle Fan - Cambio de Dirección");
  assert.equal(config.features.length, 1); // unchanged until the integration confirms it
  x.push({ what: "virtual", data: [{ ...v, config: sent.config }] });
  assert.ok(!x.find("ha-button", "Add Direction"));

  // The editor fills it in as well.
  const y = await open("virtual/device/example", { data: { ...data, virtual: [v] } });
  await y.find("ha-button", "Add Direction").click();
  assert.equal(formFor(y, "button").data.button, "Fan - Light");
  await y.find("ha-fab", "Save").click();
  assert.equal(y.last("virtual/save").config.features[1].control[0].button, "Fan - Cambio de Dirección");

  // Two candidates: nothing is guessed.
  fan.buttons.push(button("Fan - Reverse"));
  const z = await open("virtual", { data });
  assert.ok(!z.find("ha-button", "Add Direction"));
});

test("native feature rows and ordered temperature presets", async () => {
  const temp = { ...range("color_temp"), min: 3000, max: 6000, unit: "K", levels: 10 };
  temp.control.push({ type: "cycle", button: "Fan - Raw", values: [10, 6, 1] });
  const config = { type: "light", name: "Lamp", features: [powerFeature(), temp, { ...mode, role: "effect" }] };
  const v = { id: "lamp", name: config.name, type: "light", config, state: { power: true, color_temp: 10 } };
  const x = await open("virtual", { native: true, data: { ...overview(), virtual: [v] } });
  assert.match(x.page(), /6000 K/);
  for (const tag of ["ha-slider", "ha-switch"]) assert.ok(x.all().some((n) => n.tag === tag));
  await x.find("ha-button", "Sync…").click();
  const slider = [...x.p._modalEl.all()].find((n) => n.tag === "ha-slider");
  slider.value = 6;
  slider.dispatchEvent({ type: "change", currentTarget: slider });
  await x.find("ha-button", "Sync", x.p._modalEl).click();
  assert.equal(x.last("virtual/set_state").state.color_temp, 6);
  assert.equal(x.last("virtual/send"), undefined);
  await x.find("ha-icon-button", "Edit").click();
  await x.find("ha-icon-button", "Move down").click();
  await x.find("ha-icon-button", "Remove level").click();
  await x.find("ha-button", "Add").click();
  const inputs = x.all().filter((n) => n.schema?.[0].name === "value" && n.schema[0].selector.number);
  inputs[2].type({ value: 5 });
  await x.find("ha-fab", "Save").click();
  assert.deepEqual([...x.last("virtual/save").config.features[1].control[1].values], [10, 1, 5]);
});

test("the switch that cuts the power of a virtual device", async () => {
  const config = { type: "light", name: "Lamp", features: [powerFeature()] };
  const v = { id: "lamp", name: "Lamp", type: "light", config, state: {} };
  const x = await open("virtual/device/lamp", { data: { ...overview(), virtual: [v] } });
  assert.ok(!formFor(x, "boots"));
  formFor(x, "entity").type({ entity: "switch.relay" });
  formFor(x, "boots").type({ boots: "on" });
  formFor(x, "restore").type({ restore: true });
  await x.find("ha-fab", "Save").click();
  assert.equal(JSON.stringify(x.last("virtual/save").config.mains), JSON.stringify({ boots: "on", restore: true, delay_ms: 2000, ignore_ms: 0, entity: "switch.relay" }));
  const y = await open("virtual/device/lamp", { data: { ...overview(), virtual: [v] } });
  formFor(y, "entity").type({ entity: "switch.relay" });
  formFor(y, "entity").type({});
  assert.ok(!formFor(y, "boots"));
  await y.find("ha-fab", "Save").click();
  assert.equal(y.last("virtual/save").config.mains, undefined);
});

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
