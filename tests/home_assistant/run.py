"""Starts a real Home Assistant as it is after updating from 3.8.7, with a simulated transceiver, and uses the
integration the way a person does. Linux, with the homeassistant package installed: python tests/home_assistant/run.py

Home Assistant installs what the integration needs, as it does for everybody. Run by .github/workflows/home-assistant.yml.
"""

import asyncio
import json
import logging
import pathlib
import shutil
import sys
import tempfile
import traceback

from esp32 import Esp32, changing, old_store

from homeassistant import bootstrap
from homeassistant.const import __version__
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.runner import RuntimeConfig

DOMAIN = "esp32_cc1101_usb"
ENTRY = "01TESTENTRY0000000000000000"
INTEGRATION = pathlib.Path(__file__).parents[2] / "custom_components" / DOMAIN
URL = "http://127.0.0.1:8129"

failures = []
log = []


class Log(logging.Handler):
    def emit(self, record):
        log.append(record)


def check(what, ok, detail=""):
    print(("  ok   " if ok else "  FAIL ") + what + (f"  [{detail}]" if not ok else ""), flush=True)
    if not ok:
        failures.append(what)


def write_config(config, port):
    shutil.copytree(INTEGRATION, config / "custom_components" / DOMAIN, ignore=shutil.ignore_patterns("__pycache__"))
    (config / "configuration.yaml").write_text("http:\n  server_port: 8129\n  server_host: 127.0.0.1\nfrontend:\nconfig:\n")
    (config / ".storage").mkdir()

    def store(key, data, version=1):
        (config / ".storage" / key).write_text(json.dumps({"version": version, "minor_version": 1, "key": key, "data": data}))

    store("onboarding", {"done": ["user", "core_config", "analytics", "integration"]}, 4)
    store("core.config_entries", {"entries": [{
        "entry_id": ENTRY, "version": 1, "domain": DOMAIN, "title": "ESP32 CC1101", "source": "user", "unique_id": port, "options": {},
        "data": {"port": port, "baudrate": 460800, "frequency": 433.92, "modulation": "ASK/OOK", "bandwidth": 650.0, "tx_power": 10, "repeats": 6},
    }]})
    store(f"{DOMAIN}_codes_{ENTRY}", old_store())


class Browser:
    """Logged in like the frontend."""

    def __init__(self, hass):
        self.hass, self.n, self.events = hass, 0, []

    async def log_in(self):
        """A new user's tokens: (refresh token, access token)."""
        user = await self.hass.auth.async_create_user("Test", group_ids=["system-admin"])
        refresh = await self.hass.auth.async_create_refresh_token(user, client_id=URL + "/")
        return refresh.token, self.hass.auth.async_create_access_token(refresh)

    async def open(self):
        import aiohttp
        _, token = await self.log_in()
        self.session = aiohttp.ClientSession(headers={"Authorization": f"Bearer {token}"})
        self.ws = await self.session.ws_connect(URL + "/api/websocket")
        await self.ws.receive_json()
        await self.ws.send_json({"type": "auth", "access_token": token})
        assert (await self.ws.receive_json())["type"] == "auth_ok"
        return self

    async def __call__(self, command, **values):
        """A websocket command; "rf/..." are the integration's."""
        self.n += 1
        me = self.n
        await self.ws.send_json({"id": me, "type": command.replace("rf/", DOMAIN + "/", 1) if command.startswith("rf/") else command, **values})
        while True:
            m = await self.ws.receive_json(timeout=30)
            if m["type"] == "event":
                self.events.append(m["event"])
            elif m["id"] == me:
                if not m["success"]:
                    raise HomeAssistantError(m["error"]["message"])
                return m["result"]

    async def http(self, method, path, data=None):
        async with self.session.request(method, URL + path, json=data) as r:
            return r.status, (await r.json() if r.content_type == "application/json" else await r.text())


async def fails(coroutine):
    try:
        await coroutine
    except HomeAssistantError as e:
        return str(e)
    return ""


async def scenario(hass, esp):
    entry = hass.config_entries.async_get_entry(ENTRY)
    check("the integration is loaded", entry.state.value == "loaded", entry.state)
    if failures:
        return
    hub = hass.data[DOMAIN][ENTRY]
    entities = er.async_get(hass)
    devices = lambda: {d.name: d for d in dr.async_entries_for_config_entry(dr.async_get(hass), ENTRY)}
    sent = lambda: [c.get("code") for c in esp.sent]
    state = lambda entity: (s := hass.states.get(entity)) and s.state

    async def press(entity):
        await hass.services.async_call("button", "press", {"entity_id": entity}, blocking=True)

    async def hear(code, wait=0.15, **how):
        esp.hear(code, **how)
        await asyncio.sleep(wait)

    print("what 3.8.7 broke is repaired")
    codes = {k: v.get("code") for k, v in hub.saved.items() if isinstance(v, dict)}
    check("changed codes are back to the ones they were learned with", (codes["Fan - Light"], codes["Desk - On"]) == (0x5A3C4F43, 0xA5170F3A3), codes)
    check("the rest is unchanged", (codes["Fan - Power"], codes["Desk - Off"], codes["Gate - On"]) == (0x5A3C45D0, 0xA5170B6EE, 1234567), codes)
    notes = hass.data.get("persistent_notification", {})
    text = " ".join(n["message"] for n in notes.values())
    check("a notification tells which were repaired and which to learn again", all(b in text for b in ("Fan - Light", "Desk - On", "Gate - Old")), text)
    kept = await type(hub.store)(hass, 1, f"{DOMAIN}_codes_{ENTRY}_before_4").async_load()
    check("the old file is kept", kept["Fan - Light"]["code"] == 0x5A3C4F16, kept)
    states = {s.entity_id: s.state for s in hass.states.async_all()}
    check("entities exist", {"button.fan_light", "button.desk_on", "button.blind_up", "sensor.fan_last_button_pressed"} <= set(states), sorted(states))
    check("none is unavailable", "unavailable" not in states.values(), states)

    print("sending")
    for _ in range(8):
        await press("button.desk_on")
    check("pressing a button 8 times sends its own code 8 times", sent() == [0xA5170F3A3] * 8, sent())
    esp.sent.clear()
    for code in (0x5A3C4F16, 0x5A3C4F61, 0x5A3C45C1):
        await hear(code)
    check("a remote's other codes are recognised", (state("sensor.fan_last_button_pressed") or "").startswith("Power"), state("sensor.fan_last_button_pressed"))
    for _ in range(3):
        await press("button.fan_light")
        await press("button.fan_power")
    check("but do not change what is sent", sent() == [0x5A3C4F43, 0x5A3C45D0] * 3, sent())
    check("with the button's own number of repeats", esp.sent[-1]["repeats"] == 8, esp.sent[-1])
    esp.sent.clear()
    await hass.services.async_call("remote", "send_command", {"entity_id": hass.states.async_entity_ids("remote")[0], "device": "Fan", "command": ["Light", "Power"]}, blocking=True)
    check("remote.send_command", sent() == [0x5A3C4F43, 0x5A3C45D0], sent())
    said = await fails(hass.services.async_call(DOMAIN, "send_command", {"name": "On"}, blocking=True))
    check("a name two remotes have is refused, not guessed", "Desk - On" in said and "Gate - On" in said, said)
    esp.sent.clear()
    await hass.services.async_call(DOMAIN, "send_command", {"name": "On", "device": "Gate"}, blocking=True)
    check("send_command with a device", sent() == [1234567], sent())
    esp.sent.clear()
    esp.damage = 1
    await press("button.fan_light")
    check("a command that arrived damaged is sent once more", sent() == [0x5A3C4F43], sent())
    esp.damage = 2
    said = await fails(press("button.fan_light"))
    check("and is an error if it keeps arriving damaged", "damaged" in said, said)
    esp.sent.clear()
    await press("button.blind_up")
    check("a recording starts with the carrier on", (esp.sent[0]["pulses"][0], esp.sent[0]["gap"], max(esp.sent[0]["pulses"])) == (500, 9000, 1500), esp.sent)
    await hass.services.async_call(DOMAIN, "send_raw", {"code": "350,1050,350,1050,1050,350"}, blocking=True)
    check("send_raw sends what was written", esp.sent[-1]["pulses"] == [350, 1050, 350, 1050, 1050, 350], esp.sent[-1])

    print("the panel")
    ws = await Browser(hass).open()
    panel = next((p for p in (await ws("get_panels")).values() if p["url_path"] == "rf-remotes"), None)
    check("it is in the sidebar", panel and panel["title"], panel)
    status, script = await ws.http("GET", panel["config"]["_panel_custom"]["module_url"])
    check("its script is served", status == 200 and "rf-remotes-panel" in script, status)
    data = await ws("rf/get")
    check("overview", [d["name"] for d in data["devices"]] == ["Blind", "Desk", "Empty", "Fan", "Gate"] and data["status"]["connected"] and data["status"]["firmware"] == "3.8.7", data)
    buttons = {b["key"]: b for d in data["devices"] for b in d["buttons"]}
    light = buttons["Fan - Light"]
    check("a button in it", light["codes"] == ["0x5A3C4F43"] and light["entity_id"] == "button.fan_light" and not light["unsure"], light)
    check("one that could not be checked is marked", buttons["Gate - Old"]["unsure"], buttons)
    await ws("rf/subscribe")
    await hear(0xA5170F3A3, bits=36, protocol=13, pulse=300)
    await hear(0xABCDE, bits=24)
    signals = (await ws("rf/get"))["signals"]
    check("signals are listed with their button", [s["key"] for s in signals[:2]] == [None, "Desk - On"], signals[:2])
    check("and pushed", any(e["what"] == "signals" and e["data"]["key"] == "Desk - On" for e in ws.events), ws.events)

    print("learning")
    speed = [changing(n, 0x5A3C77, 5) for n in range(8)]
    await ws("rf/learn/start")
    await asyncio.sleep(0.15)
    check("the radio is in learn mode", (esp.config["rx_mode"], esp.config["min_rssi"]) == (2, -60), esp.config)
    said = await fails(ws("rf/learn/save", device="Fan", name="Speed"))
    check("nothing heard, nothing saved", "no signal" in said, said)
    for code in speed[:5]:
        for _ in range(4):
            await hear(code, 0.1)
        await asyncio.sleep(0.6)
    learning = (await ws("rf/get"))["learning"]
    check("5 presses of a remote that changes its code", learning["ok"] and learning["presses"] == 5 and learning["rolling"] and len(learning["codes"]) == 5, learning)
    r = await ws("rf/learn/save", device="fan", name="Speed")
    check("saved under the device as it was spelled", r["key"] == "Fan - Speed", r)
    await hass.async_block_till_done()
    await asyncio.sleep(0.15)
    check("the radio is back as it was", (esp.config["rx_mode"], esp.config["min_rssi"]) == (1, -75), esp.config)
    esp.sent.clear()
    for _ in range(7):
        await press("button.fan_speed")
    check("it only sends the codes heard, in turn", set(sent()) == set(speed[:5]) and all(a != b for a, b in zip(sent(), sent()[1:])), sent())
    await hear(speed[6])
    s = (await ws("rf/get"))["signals"][0]
    check("another code of it is recognised, but not added", s["key"] == "Fan - Speed" and speed[6] not in hub.saved["Fan - Speed"]["codes"], s)
    await ws("rf/learn/start", key="Gate - Old")
    for _ in range(4):
        for _ in range(3):
            await hear(0x6A3C4F43, 0.1)
        await asyncio.sleep(0.6)
    await ws("rf/learn/save")
    check("learning again clears the doubt", not hub.saved["Gate - Old"].get("unsure") and hub.saved["Gate - Old"]["type"] == "code", hub.saved["Gate - Old"])
    await ws("rf/learn/start")
    for code in (0xA5170F3A3, 0xA5170B6EE) * 4:
        await hear(code, 0.6, bits=36)
    learning = (await ws("rf/get"))["learning"]
    check("two different buttons are refused", not learning["ok"] and learning["why"], learning)
    await ws("rf/learn/stop")

    print("changing buttons and devices")
    old = entities.async_get("button.fan_light")
    r = await ws("rf/button/edit", key="Fan - Light", name="Lamp", device="Ceiling", repeats=3, send_mode="code")
    await hass.async_block_till_done()
    new = entities.async_get("button.fan_light")
    check("a renamed and moved button keeps its entity", r["key"] == "Ceiling - Lamp" and new and new.id == old.id and state("button.fan_light") not in (None, "unavailable"), (r, new))
    esp.sent.clear()
    await press("button.fan_light")
    check("and sends the same code, 3 times", sent() == [0x5A3C4F43] and esp.sent[0]["repeats"] == 3, esp.sent)
    await ws("rf/button/edit", key="Ceiling - Lamp", repeats=None)
    await press("button.fan_light")
    check("without a number of its own: the radio's", esp.sent[-1]["repeats"] == 6, esp.sent[-1])
    said = await fails(ws("rf/button/edit", key="Ceiling - Lamp", device="Gate", name="on"))
    check("a name in use is refused", "already exists" in said, said)
    await ws("rf/device/rename", device="Desk", name="Office")
    await hass.async_block_till_done()
    check("a renamed device keeps its entities", all(state(e) not in (None, "unavailable") for e in ("button.desk_on", "sensor.desk_last_button_pressed")), hass.states.async_all())
    transceiver = next(d for d in devices().values() if (DOMAIN, ENTRY) in d.identifiers)
    check("and there is one device of it", set(devices()) == {"Blind", "Ceiling", "Empty", "Fan", "Gate", "Office", transceiver.name}, set(devices()))
    check("connected through the transceiver", all(d.via_device_id == transceiver.id for d in devices().values() if d.id != transceiver.id), devices())
    await hear(0xA5170F3A3, bits=36)
    check("its sensor still follows it", state("sensor.desk_last_button_pressed").startswith("On"), state("sensor.desk_last_button_pressed"))
    await ws("rf/button/delete", key="Gate - On")
    await hass.async_block_till_done()
    check("deleting a button leaves the one with that name of another remote", entities.async_get("button.gate_on") is None and entities.async_get("button.desk_on") and "Office - On" in hub.saved, list(hub.saved))
    entities.async_remove("button.gate_old")
    await hass.async_block_till_done()
    check("deleting the entity in Home Assistant deletes the button", "Gate - Old" not in hub.saved, list(hub.saved))
    # Remotes are deleted in the RF panel, which asks first. The device page offers no Remove button.
    check("the device page shows no Remove button", entry.supports_remove_device is False, entry.supports_remove_device)
    refused = await fails(ws("config/device_registry/remove_config_entry", config_entry_id=ENTRY, device_id=devices()["Gate"].id))
    await hass.async_block_till_done()
    check("and the device registry cannot delete a remote", refused and "Gate" in hub.devices(), (refused, hub.devices()))
    await ws("rf/device/delete", device="Gate")
    await hass.async_block_till_done()
    check("the panel deletes the remote and its device", "Gate" not in hub.devices() and "Gate" not in devices(), hub.devices())

    print("signals and backup")
    for _ in range(3):
        await hear(0xABCDEF, 0.05, bits=24)
    await asyncio.sleep(0.15)
    s = (await ws("rf/get"))["signals"][0]
    check("a held button is one signal, counted", s["count"] == 3, s)
    await ws("rf/signal/save", signal=s["id"], device="Door", name="Bell")
    await hass.async_block_till_done()
    esp.sent.clear()
    await press("button.door_bell")
    await ws("rf/signal/send", signal=s["id"])
    check("saved as a button, and sent again", sent() == [0xABCDEF] * 2, sent())
    export = (await ws("rf/export"))["content"]
    await ws("rf/signal/save", signal=s["id"], device="Fan", name="Extra")
    await ws("rf/signal/save", signal=s["id"], device="Extra", name="Extra")
    before = {e.entity_id: e.id for e in er.async_entries_for_config_entry(entities, ENTRY) if "extra" not in e.entity_id}
    await ws("rf/import", content=export, replace=True)
    await hass.async_block_till_done()
    check("export and import give the same", json.loads((await ws("rf/export"))["content"])["buttons"] == json.loads(export)["buttons"])
    after = {e.entity_id: e.id for e in er.async_entries_for_config_entry(entities, ENTRY)}
    check("and keep the entities", after == before and all(state(e) not in (None, "unavailable") for e in ("button.door_bell", "button.desk_on")), (before, after))
    said = await fails(ws("rf/import", content="{}"))
    check("something else is refused", "not an export" in said, said)

    print("settings")
    form = (await ws("rf/radio/get"))["schema"]
    settings = {f["name"]: f["default"] for f in form}
    check("the panel's form", set(settings) == {"port", "frequency", "modulation", "tx_power", "repeats", "min_rssi", "min_repeats", "bandwidth", "rx_mode"} and all(f["selector"] for f in form), form)
    await ws("rf/radio/set", settings={**settings, "tx_power": 5, "min_rssi": -80, "repeats": 9})
    await hass.async_block_till_done()
    await asyncio.sleep(0.2)
    check("saved, and sent to the radio", (esp.config["pa"], esp.config["min_rssi"], entry.options["repeats"], hub.client.repeats) == (5, -80, 9, 9), (esp.config, dict(entry.options)))
    status, flow = await ws.http("POST", "/api/config/config_entries/options/flow", {"handler": ENTRY})
    check("Configure shows the same form", status == 200 and [f["name"] for f in flow["data_schema"]] == [f["name"] for f in form], flow)
    settings = {f["name"]: f["default"] for f in flow["data_schema"]}
    status, done = await ws.http("POST", f"/api/config/config_entries/options/flow/{flow['flow_id']}", {**settings, "port": esp.ports[1]})
    await hass.async_block_till_done()
    await asyncio.sleep(0.6)
    check("another port is used at once", done["type"] == "create_entry" and hub.client.port == esp.ports[1] and hub.client.connected, (done, hub.client.port))
    esp.sent.clear()
    await press("button.desk_on")
    check("and sends", sent() == [0xA5170F3A3], sent())
    await ws("rf/radio/reset")

    print("adding another, and reloading")
    status, flow = await ws.http("POST", "/api/config/config_entries/flow", {"handler": DOMAIN})
    check("the form to add one by hand opens", status == 200 and flow["type"] == "form" and len(flow["data_schema"]) == 4, flow)
    from homeassistant.helpers.service_info.usb import UsbServiceInfo
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "usb"}, data=UsbServiceInfo(device=esp.ports[2], vid="10C4", pid="EA60", serial_number="1", manufacturer="x", description="CP2102"))
    status, flow = await ws.http("GET", f"/api/config/config_entries/flow/{flow['flow_id']}")
    check("one is found on USB", status == 200 and flow["step_id"] == "discovery_confirm", flow)
    status, done = await ws.http("POST", f"/api/config/config_entries/flow/{flow['flow_id']}", {f["name"]: f["default"] for f in flow["data_schema"]})
    await hass.async_block_till_done()
    await asyncio.sleep(0.5)
    check("and can be added", done["type"] == "create_entry" and len(hass.data[DOMAIN]) == 2, done)
    second = next(e for e in hass.data[DOMAIN] if e != ENTRY)
    r = await ws("rf/get", entry_id=second)
    check("with its own remotes", r["devices"] == [] and len(r["transceivers"]) == 2, r)
    # The button belongs to the second transceiver even though the first is the default.
    await ws("rf/import", entry_id=second, content=json.dumps({"version": 2, "buttons": {
        "Spare - Toggle": {"type": "code", "code": 0xD30017, "bits": 24, "protocol": 1, "pulse_length": 260}}}))
    await hass.async_block_till_done()
    toggle = (await ws("rf/get", entry_id=second))["devices"][0]["buttons"][0]["entity_id"]
    fields = {"name": "Spare switch", "type": "switch", "toggle": toggle}
    await hass.services.async_call(DOMAIN, "save_virtual_device", fields, blocking=True)
    check("the button selects its own transceiver", not (await ws("rf/get", entry_id=ENTRY))["virtual"]
          and len((await ws("rf/get", entry_id=second))["virtual"]) == 1)
    said = await fails(hass.services.async_call(DOMAIN, "save_virtual_device",
                       {**fields, "name": "Mixed switch", "off": "button.desk_on"}, blocking=True))
    check("buttons from different transceivers cannot be mixed", bool(said), said)
    await hass.config_entries.async_remove(second)
    check("and removed again", list(hass.data[DOMAIN]) == [ENTRY], list(hass.data[DOMAIN]))
    try:
        await virtual_devices(hass, esp, ws)
    finally:
        await ws.session.close()


async def virtual_devices(hass, esp, ws):
    print("virtual devices")
    # Separate buttons for each action, so a press cannot change another estimate.
    commands = "Toggle Low Medium High Spare On Off Up Down Open Close Stop Lamp Brighter Dimmer Warmer Colder Cycle".split()
    codes = {name: 0xC10000 + i * 0x101 for i, name in enumerate(commands)}
    buttons = {f"Studio - {name}": {"type": "code", "code": code, "bits": 24, "protocol": 1, "pulse_length": 260}
               for name, code in codes.items()}
    await ws("rf/import", content=json.dumps({"version": 2, "buttons": buttons}))
    entities = er.async_get(hass)
    clock = asyncio.get_running_loop().time
    sent = lambda: [c.get("code") for c in esp.sent]
    ids = {}

    def entity_id(kind):
        return entities.async_get_entity_id(kind, DOMAIN, f"esp32_cc1101_virtual_{ENTRY}_{ids[kind]}")

    def state(kind):
        return hass.states.get(entity_id(kind))

    async def create(kind, **config):
        result = await ws("rf/virtual/save", config={"type": kind, "name": f"Studio {kind}", **config})
        ids[kind] = result["id"]
        await hass.async_block_till_done()
        eid = entity_id(kind)
        check(f"the {kind} has the expected unique id and assumed state",
              ids[kind] == f"studio_{kind}" and eid and eid.startswith(kind + ".") and state(kind)
              and state(kind).attributes.get("assumed_state") is True, (result, eid))

    async def call(kind, service, **data):
        await hass.services.async_call(kind, service, {"entity_id": entity_id(kind), **data}, blocking=True)

    async def overview():
        return {v["id"]: v for v in (await ws("rf/get"))["virtual"]}

    async def receive(command):
        # A missing frame must not look like a suppressed echo.
        last = (await ws("rf/get"))["signals"][0]["id"]
        esp.hear(codes[command], bits=24)
        for _ in range(50):
            await asyncio.sleep(0.02)
            signal = (await ws("rf/get"))["signals"][0]
            if signal["id"] != last:
                break
        check(f"{command} reached the receiver", signal["id"] != last and signal["direction"] == "rx"
              and signal["key"] == f"Studio - {command}", signal)

    await hass.async_block_till_done()
    await virtual_services(hass, esp, ws)

    # The second command also takes us beyond the first toggle's echo window.
    fan = {"power": {"toggle": "Studio - Toggle"}, "delay_ms": 1700,
           "level": {"mode": "direct", "buttons": ["Studio - Low", "Studio - Medium", "Studio - High"]}}
    await create("fan", **fan)
    esp.sent.clear()
    await call("fan", "set_percentage", percentage=66)
    check("the fan sends power then the middle speed", sent() == [codes["Toggle"], codes["Medium"]], esp.sent)
    check("the two presses are spaced by the configured delay",
          len(esp.sent) == 2 and 1.65 <= esp.sent[1]["at"] - esp.sent[0]["at"] <= 2.4, esp.sent)
    check("the fan is on at 66 percent", state("fan").state == "on" and state("fan").attributes.get("percentage") == 66, state("fan"))
    await receive("Toggle")
    check("the physical toggle turns the fan off", state("fan").state == "off", state("fan"))
    esp.sent.clear()
    await ws("rf/send", key="Studio - Toggle")
    check("sending the saved toggle turns it on", sent() == [codes["Toggle"]] and state("fan").state == "on", esp.sent)
    await receive("Toggle")
    check("an echo within one second does not toggle again",
          esp.sent and clock() - esp.sent[0]["at"] < 1 and state("fan").state == "on", state("fan"))
    await asyncio.sleep(1.6)
    await receive("Toggle")
    check("the same press after the echo window counts", state("fan").state == "off", state("fan"))

    await create("switch", power={"on": "Studio - On", "off": "Studio - Off"})
    esp.sent.clear()
    await call("switch", "turn_on")
    await call("switch", "turn_on")
    check("turning on twice sends On once", sent() == [codes["On"]] and state("switch").state == "on", esp.sent)

    await create("number", min=0, max=100, delay_ms=50, level={"mode": "steps", "steps": 5, "up": "Studio - Up", "down": "Studio - Down"})
    esp.sent.clear()
    await ws("rf/virtual/set_state", virtual_id=ids["number"], state={"level": 1})
    await call("number", "set_value", value=100)
    check("four Up presses take the slider from 0 to 100", sent() == [codes["Up"]] * 4 and float(state("number").state) == 100, esp.sent)
    esp.sent.clear()
    await ws("rf/virtual/set_state", virtual_id=ids["number"], state={"level": 3})
    check("sync sets the slider to 50 without sending", not esp.sent and float(state("number").state) == 50, (esp.sent, state("number")))

    await create("cover", open="Studio - Open", close="Studio - Close", stop="Studio - Stop", travel_s=2)
    await ws("rf/virtual/set_state", virtual_id=ids["cover"], state={"position": 0})
    esp.sent.clear()
    await call("cover", "set_cover_position", position=50)
    check("the cover opens and stops after half its travel time", sent() == [codes["Open"], codes["Stop"]]
          and 0.95 <= esp.sent[1]["at"] - esp.sent[0]["at"] <= 1.4, esp.sent)
    check("the cover stopped near halfway", state("cover").state == "open"
          and 48 <= state("cover").attributes.get("current_position", -1) <= 70, state("cover"))

    await ws("rf/button/edit", key="Studio - High", name="Fast")
    esp.sent.clear()
    await call("fan", "set_percentage", percentage=100)
    check("the fan still uses the renamed speed", sent() == [codes["Toggle"], codes["High"]]
          and state("fan").attributes.get("percentage") == 100, esp.sent)
    await ws("rf/button/delete", key="Studio - Fast")
    broken = (await overview())[ids["fan"]]
    check("a missing speed marks the fan broken and unavailable", broken["broken"] and state("fan").state == "unavailable", broken)

    # Repair the mapping so all estimates can be checked across the reload.
    fan["level"]["buttons"][2] = "Studio - Spare"
    await ws("rf/virtual/save", config={"name": "Studio fan", "type": "fan", **fan}, replacing_id=ids["fan"])
    await hass.async_block_till_done()
    await ws("rf/virtual/set_state", virtual_id=ids["fan"], state={"on": True, "level": 3})
    print("virtual light temperature")
    studio = next(d for d in (await ws("rf/get"))["devices"] if d["name"] == "Studio")
    buttons = {b["name"]: b["entity_id"] for b in studio["buttons"]}
    lamp = await hass.services.async_call(DOMAIN, "save_virtual_device", {
        "name": "Studio light", "type": "light", "toggle": buttons["Lamp"], "delay": 50,
        "up": buttons["Brighter"], "down": buttons["Dimmer"], "steps": 10,
        "warmer": buttons["Warmer"], "colder": buttons["Colder"], "cycle": buttons["Cycle"], "temperature_steps": 10,
    }, blocking=True, return_response=True)
    ids["light"] = lamp["id"]
    await hass.async_block_till_done()

    async def sync_light(on, kelvin):
        await hass.services.async_call(DOMAIN, "sync_virtual_device", {
            "entity_id": lamp["entity_id"], "on": on, "level": 4, "color_temp_kelvin": kelvin,
        }, blocking=True)

    esp.sent.clear()
    await sync_light(False, 2700)
    await receive("Colder")
    check("Colder has no effect while off", state("light").state == "off"
          and (await overview())[ids["light"]]["state"]["color_temp"] == 1, state("light"))
    await sync_light(True, 6500)
    attrs = state("light").attributes
    check("the light reports the synced temperature and range", attrs.get("color_mode") == "color_temp"
          and attrs.get("color_temp_kelvin") == attrs.get("max_color_temp_kelvin") == 6500
          and attrs.get("min_color_temp_kelvin") == 2700, attrs)
    # Receive before transmitting Cycle so this physical press is outside the echo window.
    await receive("Cycle")
    check("the remote cycles from cold to neutral", (await overview())[ids["light"]]["state"]["color_temp"] == 6, state("light"))
    await sync_light(True, 6500)
    check("sync and physical presses send nothing", not esp.sent, esp.sent)
    await call("light", "turn_on", color_temp_kelvin=2700)
    check("two cycle presses reach warm from cold", sent() == [codes["Cycle"]] * 2
          and state("light").attributes.get("color_temp_kelvin") == 2700, (esp.sent, state("light")))
    esp.sent.clear()
    await call("light", "turn_on", brightness=128, color_temp_kelvin=6500)
    check("one command changes both brightness and temperature", sent() == [codes["Brighter"], codes["Cycle"]]
          and (await overview())[ids["light"]]["state"] == {"power": True, "brightness": 5, "color_temp": 10}, esp.sent)

    estimates = {kind: (entity_id(kind), state(kind).state, state(kind).attributes.get("rf_estimate")) for kind in ids}
    before = {s.entity_id for s in hass.states.async_all()}
    check("reload", await hass.config_entries.async_reload(ENTRY))
    await hass.async_block_till_done()
    after = {s.entity_id for s in hass.states.async_all()}
    check("with the same entities", after == before, after ^ before)
    restored = await overview()
    check("the panel was told", any(e["what"] == "closed" for e in ws.events), ws.events)
    for kind, (eid, value, estimate) in estimates.items():
        check(f"reload restores the {kind} and its estimate", entity_id(kind) == eid and state(kind).state == value
              and estimate and restored.get(ids[kind], {}).get("state") == estimate, (value, estimate, restored.get(ids[kind])))

    print("virtual device backup")
    export = (await ws("rf/export"))["content"]
    for ident in ids.values():
        await ws("rf/virtual/delete", virtual_id=ident)
    await hass.async_block_till_done()
    check("deleting virtual devices removes their registry entries", not await overview() and all(entity_id(k) is None for k in ids))
    await ws("rf/import", content=export)
    await hass.async_block_till_done()
    imported = await overview()
    check("import restores all virtual mappings", {k: v["config"] for k, v in imported.items()}
          == {k: v["config"] for k, v in restored.items()}, imported)
    await partial_exports(hass, esp, ws, overview)
    for kind in ids:
        check(f"import adds the {kind} entity again", entity_id(kind) and state(kind) and state(kind).state != "unavailable", entity_id(kind))
    await feature_devices(hass, esp, ws, codes)


async def partial_exports(hass, esp, ws, overview):
    """Only the buttons, only the virtual devices: replacing one leaves the other alone."""
    print("exports of one kind")

    async def export(what):
        answer = await hass.services.async_call(DOMAIN, "export", {"what": what}, blocking=True, return_response=True)
        check(f"the action and the panel export the same {what}", {**json.loads(answer["content"]), "exported_at": 0}
              == {**json.loads((await ws("rf/export", what=what))["content"]), "exported_at": 0})
        return json.loads(answer["content"])

    hub = hass.data[DOMAIN][ENTRY]
    everything, buttons, virtual = [await export(what) for what in ("complete", "buttons", "virtual")]
    check("each has its kind", (set(buttons) & set(virtual), everything["buttons"], everything["virtual"])
          == ({"version", "exported_at"}, buttons["buttons"], virtual["virtual"]), (list(buttons), list(virtual)))
    before = await overview()
    configs = lambda found: {k: v["config"] for k, v in found.items()}

    fewer = {**buttons, "buttons": {k: v for k, v in buttons["buttons"].items() if k != "Door - Bell"},
             "devices": [*buttons["devices"], "Attic"]}
    fewer["buttons"]["Attic - New"] = buttons["buttons"]["Door - Bell"] | {"device": "Attic", "command": "New"}
    preview = await ws("rf/import/preview", content=json.dumps(fewer), replace=True)
    check("the preview tells what is new and deleted", list(preview) == ["buttons"] and preview["buttons"]["new"] == ["Attic - New"]
          and preview["buttons"]["deleted"] == ["Door - Bell"] and len(preview["buttons"]["replaced"]) == len(fewer["buttons"]) - 1, preview)
    check("and changes nothing", json.loads(hub.export())["buttons"] == everything["buttons"])
    done = await ws("rf/import", content=json.dumps(fewer), replace=True)
    await hass.async_block_till_done()
    now = json.loads(hub.export())
    check("the import does that", done == {"buttons": len(fewer["buttons"]), "virtual": 0}
          and "Attic - New" in now["buttons"] and "Door - Bell" not in now["buttons"], (done, list(now["buttons"])))
    check("replacing buttons keeps the virtual devices", configs(await overview()) == configs(before))
    await ws("rf/import", content=json.dumps(buttons), replace=True)
    await hass.async_block_till_done()
    check("and back", json.loads(hub.export())["buttons"] == everything["buttons"] and not hass.states.get("button.attic_new"))

    one = next(iter(virtual["virtual"]))
    changed = json.loads(json.dumps({**virtual, "virtual": {one: virtual["virtual"][one]}}).replace("Studio - ", "STUDIO - "))
    preview = await ws("rf/import/preview", content=json.dumps(changed), replace=True)
    check("virtual devices find their buttons here", list(preview) == ["virtual"] and preview["virtual"]["missing"] == []
          and len(preview["virtual"]["deleted"]) == len(before) - 1, preview)
    await ws("rf/import", content=json.dumps(changed), replace=True)
    await hass.async_block_till_done()
    check("replacing virtual devices keeps the buttons", configs(await overview()) == {one: before[one]["config"]}
          and json.loads(hub.export())["buttons"] == everything["buttons"], await overview())
    lost = json.loads(json.dumps(changed).replace("STUDIO - ", "Elsewhere - "))
    preview = await ws("rf/import/preview", content=json.dumps(lost))
    check("a button that is not here is told", preview["virtual"]["missing"] == [before[one]["config"]["name"]], preview)
    await ws("rf/import", content=json.dumps(lost))
    await hass.async_block_till_done()
    check("and the device waits for it", (await overview())[one]["broken"], await overview())
    await ws("rf/import", content=json.dumps(virtual), replace=True)
    await hass.async_block_till_done()
    check("importing again repairs it", configs(await overview()) == configs(before), await overview())

    for code in (0x222222, 0x333333):
        esp.hear(code, bits=24)
        await asyncio.sleep(0.2)
    found = await hass.services.async_call(DOMAIN, "get_signals", {"limit": 2}, blocking=True, return_response=True)
    check("the signals can be asked for", [s["code"] for s in found["signals"]] == ["0x333333", "0x222222"] and found["signals"] == (await ws("rf/get"))["signals"][:2], found)


async def feature_devices(hass, esp, ws, codes):
    """Start from the two 4.2 mappings, then edit the migrated entities in place."""
    old = {
        "legacy_fan": {"name": "Legacy fan", "type": "fan", "power": {"off": "Studio - Off"},
                       "level": {"mode": "direct", "buttons": [f"Studio - {k}" for k in
                                 ("Low", "Medium", "Spare", "Open", "Close", "Stop")]}},
        "legacy_light": {"name": "Legacy light", "type": "light", "power": {"toggle": "Studio - Lamp"},
                         "level": {"mode": "steps", "steps": 10, "up": "Studio - Brighter", "down": "Studio - Dimmer"},
                         "temperature": {"steps": 10, "colder": "Studio - Colder", "warmer": "Studio - Warmer",
                                         "cycle": "Studio - Cycle", "min_kelvin": 3000, "max_kelvin": 6000}},
    }
    hub = hass.data[DOMAIN][ENTRY]
    hub.saved["__virtual__"].update(old)
    await hub._save()
    check("reload with old virtual devices", await hass.config_entries.async_reload(ENTRY))
    await hass.async_block_till_done()
    hub = hass.data[DOMAIN][ENTRY]
    fan = hub.virtual["legacy_fan"].entity.entity_id
    light = hub.virtual["legacy_light"].entity.entity_id
    migrated = {key: hub.saved["__virtual__"][key] for key in old}
    check("both legacy mappings migrated on load", all("features" in c and "level" not in c for c in migrated.values()))
    backup = json.loads((await ws("rf/export"))["content"])
    backup["virtual"] = old
    await ws("rf/import", content=json.dumps(backup))
    await hass.async_block_till_done()
    check("old backup migrates identically", all(hub.virtual[k].config == c for k, c in migrated.items()))

    async def call(entity, action, **data):
        await hass.services.async_call(entity.split(".")[0], action, {"entity_id": entity, **data}, blocking=True)

    async def sync(entity, **state):
        await hass.services.async_call(DOMAIN, "sync_virtual_device", {"entity_id": entity, "state": state}, blocking=True)

    def sent():
        return [c.get("code") for c in esp.sent]

    esp.sent.clear()
    await call(fan, "set_percentage", percentage=100)
    await call(fan, "turn_off")
    check("six speeds plus off survive migration", sent() == [codes["Stop"], codes["Off"]], esp.sent)
    await sync(light, power=True, color_temp=10, brightness=5)
    esp.sent.clear()
    await call(light, "turn_on", color_temp_kelvin=3000)
    attrs = hass.states.get(light).attributes
    check("migrated light keeps its range and default cycle", sent() == [codes["Cycle"]] * 2
          and attrs.get("color_temp_kelvin") == 3000 and attrs.get("max_color_temp_kelvin") == 6000, attrs)

    config = migrated["legacy_light"]
    temp = next(f for f in config["features"] if f["role"] == "color_temp")
    cycle = next(c for c in temp["control"] if c["type"] == "cycle")
    cycle["values"] = [10, 4, 1]
    await ws("rf/virtual/save", config=config, replacing_id="legacy_light")
    await hass.async_block_till_done()
    await sync(light, power=True, color_temp=10)
    esp.sent.clear()
    await call(light, "turn_on", color_temp_kelvin=4000)
    check("the edited middle preset takes one press", sent() == [codes["Cycle"]]
          and hass.states.get(light).attributes.get("color_temp_kelvin") == 4000, esp.sent)

    studio = next(d for d in (await ws("rf/get"))["devices"] if d["name"] == "Studio")
    b = {item["name"]: item["entity_id"] for item in studio["buttons"]}
    features = [
        {"role": "power", "control": [{"type": "set", "off": b["Off"]}]},
        {"role": "direction", "control": [{"type": "toggle", "button": b["Toggle"]}]},
        {"role": "oscillation", "control": [{"type": "toggle", "button": b["Open"]}]},
        {"role": "preset", "options": ["Quiet", "Normal", "Breeze"], "control": [{"type": "cycle", "button": b["Cycle"]}]},
        {"role": "speed", "levels": 6, "control": [{"type": "direct", "buttons": {"5": b["Spare"]}},
                                                    {"type": "steps", "up": b["Up"], "down": b["Down"]}]},
    ]
    await hass.services.async_call(DOMAIN, "save_virtual_device", {
        "type": "fan", "name": "Legacy fan", "virtual_device": fan, "features": features, "delay": 50,
    }, blocking=True)
    await hass.async_block_till_done()
    await sync(fan, power=True, speed=1, direction="forward", preset="Breeze", oscillation=False)
    esp.sent.clear()
    for _ in range(2):
        await call(fan, "set_direction", direction="reverse")
    check("direction toggles exactly once", sent() == [codes["Toggle"]] and hass.states.get(fan).attributes.get("direction") == "reverse", esp.sent)
    esp.sent.clear()
    await call(fan, "oscillate", oscillating=True)
    await call(fan, "set_preset_mode", preset_mode="Quiet")
    check("oscillation and wrapping preset each take one press", sent() == [codes["Open"], codes["Cycle"]]
          and hass.states.get(fan).attributes.get("preset_mode") == "Quiet", esp.sent)
    esp.sent.clear()
    await call(fan, "set_percentage", percentage=100)
    check("a partial direct mapping and a step beat five steps", sent() == [codes["Spare"], codes["Up"]], esp.sent)


async def power_switch(hass, esp, save, eid):
    print("power switch of a virtual device")
    relay = "input_boolean.relay"
    speed = lambda: hass.states.get(eid).attributes.get("percentage")

    async def switch(value, wait=0.0):
        hass.states.async_set(relay, value)
        await hass.async_block_till_done()
        await asyncio.sleep(wait)
        return hass.states.get(eid).state

    hass.states.async_set(relay, "on")
    await save(virtual_device=eid, delay=20, power_entity=relay, power_on_state="off", restore_state=True, restore_delay=300)
    await hass.services.async_call(DOMAIN, "sync_virtual_device", {"entity_id": eid, "on": True, "level": 2}, blocking=True)
    esp.sent.clear()
    check("a switch that is unavailable for a moment changes nothing", await switch("unavailable") == "on" and await switch("on", 0.5) == "on" and not esp.sent, esp.sent)
    check("without power it is off, and nothing is sent", await switch("off") == "off" and not esp.sent, esp.sent)
    await hass.services.async_call("fan", "set_percentage", {"entity_id": eid, "percentage": 100}, blocking=True)
    check("a command without power is not sent", hass.states.get(eid).state == "off" and not esp.sent, esp.sent)
    check("the power returns: it starts off", await switch("on") == "off" and not esp.sent, esp.sent)
    check("cut again while it starts", await switch("off") == "off" and await switch("on") == "off" and not esp.sent, esp.sent)
    await asyncio.sleep(1.5)
    check("then it is put back as it was", hass.states.get(eid).state == "on" and speed() == 66 and len(esp.sent) == 1, (hass.states.get(eid), esp.sent))
    esp.sent.clear()
    await switch("off")
    check("reload without power", await hass.config_entries.async_reload(ENTRY))
    await hass.async_block_till_done()
    check("it is still off", hass.states.get(eid).state == "off", hass.states.get(eid))
    await switch("on", 1.5)
    check("a reload does not forget what to put back", hass.states.get(eid).state == "on" and len(esp.sent) == 1, (hass.states.get(eid), esp.sent))
    esp.sent.clear()
    await switch("off")
    await switch("on")
    await hass.services.async_call(DOMAIN, "sync_virtual_device", {"entity_id": eid, "on": False}, blocking=True)
    await asyncio.sleep(0.8)
    check("a new command replaces what was to be put back", hass.states.get(eid).state == "off" and not esp.sent, esp.sent)
    # The device stays as it was in a short cut, here off. Assuming that it started would press a button by mistake.
    await save(virtual_device=eid, delay=20, power_entity=relay, power_on_state="on", restore_state=True, restore_delay=100, ignore_cuts_below=600)
    await switch("off")
    check("a short cut changes nothing", await switch("on", 0.5) == "off" and not esp.sent, esp.sent)
    await switch("off", 0.8)
    check("a longer one restarts it", await switch("on") == "on" and not esp.sent, esp.sent)
    await asyncio.sleep(0.8)
    check("and it is put back", hass.states.get(eid).state == "off" and len(esp.sent) == 1, esp.sent)
    esp.sent.clear()
    await save(virtual_device=eid, delay=20, power_entity=relay, power_on_state="on")
    await switch("off")
    check("without putting it back it only starts on", await switch("on", 0.5) == "on" and not esp.sent, esp.sent)


async def virtual_services(hass, esp, ws):
    print("virtual device actions")
    registry = er.async_get(hass)
    studio = next(d for d in (await ws("rf/get"))["devices"] if d["name"] == "Studio")
    buttons = {b["name"]: b["entity_id"] for b in studio["buttons"]}
    remote = registry.async_get(buttons["Off"]).device_id
    levels = [buttons[name] for name in ("Low", "Medium", "High")]
    data = {"name": "Reading fan", "type": "fan", "remote": remote, "levels": levels, "off": buttons["Off"]}

    async def save(**changes):
        result = await hass.services.async_call(DOMAIN, "save_virtual_device", {**data, **changes}, blocking=True, return_response=True)
        await hass.async_block_till_done()
        return result

    esp.sent.clear()
    response = await save()
    eid = response["entity_id"]
    fan = registry.async_get(eid)
    check("save returns the new fan and attaches it to the remote", response["id"] == "reading_fan" and fan
          and fan.domain == "fan" and fan.device_id == remote and hass.states.get(eid), response)
    edited = await save(virtual_device=eid, name="Reading room fan", levels=levels[::-1], delay=250)
    config = next(v["config"] for v in (await ws("rf/get"))["virtual"] if v["id"] == response["id"])
    check("editing keeps the entity and changes its ordered buttons", edited == response and config["name"] == "Reading room fan"
          and config["features"][1]["control"][0]["buttons"] == {"1": "Studio - High", "2": "Studio - Medium", "3": "Studio - Low"}
          and config["features"][0]["control"][0] == {"type": "set", "off": "Studio - Off"} and config["delay_ms"] == 250, (edited, config))
    await hass.services.async_call(DOMAIN, "sync_virtual_device", {"entity_id": eid, "on": True, "level": 3}, blocking=True)
    state = hass.states.get(eid)
    check("sync sets the fan to full speed without transmitting", state.state == "on"
          and state.attributes.get("percentage") == 100 and not esp.sent, (state, esp.sent))
    said = await fails(save(off="button.no_such_button"))
    check("an unknown button is refused", bool(said), said)
    await power_switch(hass, esp, save, eid)
    await hass.services.async_call(DOMAIN, "delete_virtual_device", {"entity_id": eid}, blocking=True)
    await hass.async_block_till_done()
    check("delete removes the virtual entity and keeps its buttons", registry.async_get(eid) is None
          and all(registry.async_get(key) for key in levels) and not (await ws("rf/get"))["virtual"])


async def main(scenario):
    logging.basicConfig(level=logging.WARNING)
    logging.getLogger().addHandler(Log())
    esp = Esp32()
    task = asyncio.create_task(esp.run())
    with tempfile.TemporaryDirectory() as config:
        write_config(pathlib.Path(config), esp.ports[0])
        hass = await bootstrap.async_setup_hass(RuntimeConfig(config_dir=config))
        assert hass, "Home Assistant did not start"
        print("Home Assistant", __version__)
        await hass.async_start()
        await hass.async_block_till_done()
        try:
            await scenario(hass, esp)
        except Exception:
            check("the whole test could run", False, traceback.format_exc())
        await hass.async_stop(force=True)
        task.cancel()
    # Home Assistant tells here when the integration uses something that is going to be removed.
    complaints = {r.getMessage() for r in log if DOMAIN in r.getMessage() and "has not been tested" not in r.getMessage()}
    complaints |= {f"{r.name}: {r.getMessage()}" for r in log if r.name.startswith("custom_components.") and r.levelno >= logging.ERROR}
    check("Home Assistant has no complaints about it", not complaints, "\n".join(sorted(complaints)))
    print(f"\n{len(failures)} failed: {failures}" if failures else "\nAll OK")
    sys.exit(bool(failures))


if __name__ == "__main__":
    asyncio.run(main(scenario))
