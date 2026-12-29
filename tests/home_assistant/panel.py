"""Uses the sidebar panel in Chrome, in a real Home Assistant with a simulated transceiver (run.py), on a computer and a
phone, light and dark, in English and Spanish. Linux, with homeassistant, playwright and Chrome installed:
python tests/home_assistant/panel.py <folder for the screenshots>
"""

import asyncio
import json
import pathlib
import sys
import time
import traceback

from homeassistant.const import MAJOR_VERSION
from playwright.async_api import async_playwright

from esp32 import changing
from run import DOMAIN, ENTRY, URL, Browser, check, fails, main

SHOTS = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "screenshots")
ELEMENTS = ["hass-tabs-subpage", "ha-form", "ha-card", "ha-button", "ha-icon-button", "ha-alert", "ha-svg-icon"]
DESKTOP, PHONE = {"width": 1100, "height": 800}, {"width": 390, "height": 844}
LOOKS = [("desktop-light-en", DESKTOP, "light", "en-US"), ("phone-dark-es", PHONE, "dark", "es-ES"),
         ("desktop-dark-es", DESKTOP, "dark", "es-ES"), ("phone-light-en", PHONE, "light", "en-US")]


class Walk:
    """One walk through the whole panel. The buttons are found by their place, as their texts depend on the language."""

    def __init__(self, hass, esp, page, n, look):
        self.hass, self.hub, self.esp, self.page, self.n, self.look, self.shots = hass, hass.data[DOMAIN][ENTRY], esp, page, n, look, 0

    async def shot(self, name):
        await asyncio.sleep(0.6)  # opening and closing is animated
        self.shots += 1
        await self.page.screenshot(path=SHOTS / f"{self.look}-{self.shots:02}-{name}.png")

    async def until(self, what, ok):
        for _ in range(50):
            if ok():
                break
            await asyncio.sleep(0.1)
        check(what, ok())

    async def filled(self, what, form, values):
        """The form has these fields, and they can be seen. A value of None is an empty field."""
        await asyncio.sleep(0.5)
        fields = await form.locator("ha-selector").evaluate_all("""(all) => all.map((e) => {
          const text = (n) => [n.shadowRoot, ...n.childNodes].filter(Boolean).map((k) => k.nodeType === 3 ? k.data : k.localName === "style" ? "" : k.localName === "input" ? k.value : text(k)).join(" ");
          return { height: e.getBoundingClientRect().height, text: text(e).replace(/\\s+/g, " ").trim() }; })""")
        ok = len(fields) == len(values) and all(f["height"] >= 30 and f["text"] and (v is None or str(v) in f["text"]) for f, v in zip(fields, values))
        check(f"{what}: the form shows its fields", ok, fields)

    async def in_view(self, what, locator):
        box = await locator.bounding_box()
        check(what, box and -1 <= box["y"] < self.page.viewport_size["height"], box)

    async def choose(self, form, text):
        """Types another value in a list that allows it."""
        await form.locator("ha-selector-select").first.click()
        await asyncio.sleep(0.6)
        await self.page.keyboard.type(text)
        await self.shot("choose")
        await self.page.keyboard.press("Enter")
        await asyncio.sleep(0.6)

    async def remotes(self):
        page = self.page
        await page.goto(URL + "/rf-remotes")
        await page.locator(".item").first.wait_for()
        missing = await page.evaluate("(all) => all.filter((x) => !customElements.get(x))", ELEMENTS)
        check("Home Assistant's elements are there", not missing, missing)
        tabs = page.locator("hass-tabs-subpage #tabbar ha-tab, hass-tabs-subpage #tabbar ha-tab-group-tab")
        check("four tabs", await tabs.count() == 4 and all([await tabs.nth(i).is_visible() for i in range(4)]), await tabs.count())
        check("the open one is marked", await tabs.first.evaluate("(e) => !!e.active"))
        await self.shot("remotes")
        self.esp.hear(0xA5170F3A3, bits=36, protocol=13, pulse=300)
        await page.locator(".item.heard", has_text="On").wait_for()
        await page.screenshot(path=SHOTS / f"{self.look}-heard.png")
        self.esp.sent.clear()
        await page.locator(".item", has_text="0x5A3C4F43").locator("ha-button").click()
        await self.until("Send sends", lambda: [c.get("code") for c in self.esp.sent] == [0x5A3C4F43])
        await self.shot("sent")

    async def learn(self):
        page, modal = self.page, self.page.locator(".modal")
        self.device, self.name = f"Lamp {self.n}", "Bright"
        await page.locator(".fab, ha-fab").click()
        await self.filled("learning", modal.locator("ha-form"), [None, None])
        await self.shot("learn-names")
        # In older versions the list's field keeps every Escape for itself, even once the list is closed.
        if self.page.viewport_size == DESKTOP and MAJOR_VERSION >= 2026:
            await modal.locator("ha-selector-select").click()
            await asyncio.sleep(0.6)
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.6)
            check("Escape closes an open list, not the dialog", await modal.is_visible())
            await page.keyboard.press("Escape")
            check("Escape closes the dialog", not await modal.is_visible())
            await page.locator(".fab, ha-fab").click()
            await page.keyboard.press("Escape")
            check("also when nothing in it was touched", not await modal.is_visible())
            await page.locator(".fab, ha-fab").click()
        await self.choose(modal, self.device)
        await modal.locator("ha-selector-text input").fill(self.name)
        await self.filled("learning", modal.locator("ha-form"), [self.device, self.name])
        await self.shot("learn-names-filled")
        await modal.locator(".buttons ha-button").last.click()
        await modal.locator(".presses").wait_for()
        await self.shot("learn-listening")
        for press in range(5):
            for _ in range(4):
                self.esp.hear(changing(press, 0x6B1D70 + 0x11 * self.n, 5))
                await asyncio.sleep(0.1)
            await asyncio.sleep(0.6)
        check("the presses are shown", await modal.locator(".presses i.on").count() == 5)
        await self.shot("learn-heard")
        await modal.locator(".buttons ha-button").last.click()
        await modal.locator(".presses").wait_for(state="detached")
        await self.until("it is saved", lambda: f"{self.device} - {self.name}" in self.hub.saved)
        await self.shot("learn-saved")
        await modal.locator(".buttons ha-button").last.click()
        await modal.wait_for(state="detached")

    async def button(self):
        page = self.page
        await page.locator("ha-card", has=page.get_by_role("heading", name=self.device)).locator(".item").click()
        await self.filled("a button's page", page.locator("ha-form"), [self.name, self.device, None, None])
        await self.in_view("it starts at the top", page.locator("ha-form"))
        await self.shot("button")
        await page.locator("ha-selector-text input").fill("Dim")
        await page.locator("ha-selector-number input").last.fill("4")
        await page.locator(".fab, ha-fab").click()
        await self.until("its changes are saved", lambda: self.hub.saved.get(f"{self.device} - Dim", {}).get("repeats") == 4)
        await page.wait_for_url("**/remotes/button/*Dim")
        await page.locator("hass-tabs-subpage ha-icon-button-arrow-prev").click()
        await page.locator(".item", has_text="Dim").first.wait_for()
        item = page.locator(".item", has_text="0x5A3C4F43")
        await item.scroll_into_view_if_needed()
        await asyncio.sleep(0.6)
        await item.click()
        await page.locator("ha-form").wait_for()
        await self.shot("button-one-code")
        await page.locator("hass-tabs-subpage ha-icon-button-arrow-prev").click()
        await asyncio.sleep(0.6)
        await self.in_view("going back returns to its place in the list", item)

    async def tab(self, n):
        await self.page.locator("hass-tabs-subpage #tabbar a").nth(n).click()

    async def virtual(self):
        page = self.page
        name, ident = f"Desk lamp {self.n}", f"desk_lamp_{self.n}"
        await self.tab(1)
        await page.wait_for_url("**/rf-remotes/virtual")
        await self.tab(2)
        await page.wait_for_url("**/rf-remotes/signals")
        for move, tab in ((page.go_back, "virtual"), (page.go_back, "remotes"),
                          (page.go_forward, "virtual"), (page.go_forward, "signals")):
            await move()
            await page.wait_for_url(f"**/rf-remotes/{tab}")
            check(f"{move.__name__} visits {tab}", page.url.endswith(f"/{tab}"), page.url)
        await page.go_back()
        await page.wait_for_url("**/rf-remotes/virtual")
        await page.locator(".fab, ha-fab").click()
        await page.wait_for_url("**/virtual/new")
        editor = page.locator(".virtual-form").first
        field = editor.locator("ha-selector-text input")
        await field.fill(name)
        await page.locator('[data-add="power"]').click()
        power = page.locator(".virtual-form").nth(1)
        choices = power.locator(".feature-choices ha-button")
        await choices.first.click()  # Remove Toggle and choose separate buttons.
        await choices.nth(1).click()
        pickers = power.locator("ha-selector-select")
        for index, command in enumerate(("On", "Off")):
            await pickers.nth(index).click()
            await page.get_by_text(f"Desk › {command}", exact=True).filter(visible=True).last.click()
        await self.filled("virtual switch", power, ["Desk › On", "Desk › Off"])
        await self.shot("virtual-editor")
        await page.locator(".fab, ha-fab").click()
        await self.until("the switch is saved with both buttons", lambda: ident in self.hub.virtual
                         and self.hub.virtual[ident].config["features"][0]["control"] ==
                         [{"type": "set", "on": "Desk - On", "off": "Desk - Off"}])
        item = page.locator(".item-head", has_text=name)
        await item.wait_for()
        await item.scroll_into_view_if_needed()
        await self.in_view("the new switch is listed", item)
        await self.shot("virtual-list")
        card = page.locator("ha-card", has=item)
        switch = card.locator("[data-role=power] ha-switch")
        for on, code in ((True, 0xA5170F3A3), (False, 0xA5170B6EE)):
            self.esp.sent.clear()
            await switch.click()
            await self.until(f"quick control sends the {'On' if on else 'Off'} button", lambda: self.hub.virtual[ident].state.get("power") is on
                             and [cmd.get("code") for cmd in self.esp.sent] == [code])
        await item.click()
        await page.wait_for_url(f"**/virtual/device/{ident}")
        check("the saved switch opens", await field.input_value() == name)
        await page.go_back()
        await item.wait_for()
        check("Back returns to the virtual device list", page.url.endswith("/virtual") and not await editor.is_visible(), page.url)
        await page.go_forward()
        await field.wait_for()
        check("Forward reopens the saved switch", page.url.endswith(f"/virtual/device/{ident}") and await field.input_value() == name, page.url)
        await self.filled("the saved buttons", power, ["Desk › On", "Desk › Off"])
        await page.go_back()
        await item.wait_for()
        await self.virtual_light()
        await self.virtual_fan()

    async def virtual_fan(self):
        """A fan made before directions existed: its unused button is offered, and one click adds it to the entity."""
        page, name = self.page, f"Ceiling fan {self.n}"
        key = await self.hub.async_edit_button(f"{self.device} - Dim", {"command": "Cambio de Dirección"})
        ident = await self.hub.async_save_virtual({"name": name, "type": "fan", "device": self.device, "power": {"toggle": "Fan - Light"}})
        entity = lambda: next((s for s in self.hass.states.async_all("fan") if name in s.name), None)
        await self.until("the fan has no direction yet", lambda: entity() and not entity().attributes["supported_features"] & 4)
        card = page.locator("ha-card", has=page.locator(".item-head", has_text=name))
        offer = card.locator("ha-alert ha-button")
        await offer.wait_for()
        await card.scroll_into_view_if_needed()
        await self.shot("virtual-fan-offer")
        await offer.click()
        await self.until("the direction button is added", lambda: any(
            f["role"] == "direction" and f["control"] == [{"type": "toggle", "button": key}] for f in self.hub.virtual[ident].config["features"]))
        await self.until("Home Assistant's fan has a direction", lambda: entity() and entity().attributes["supported_features"] & 4)
        row = card.locator("[data-role=direction]")
        await row.wait_for()
        check("it is no longer offered", await offer.count() == 0)
        await self.shot("virtual-fan-direction")
        await row.locator("ha-switch").click()
        await self.until("Reverse is sent and shown", lambda: entity().attributes.get("direction") == "reverse")

    async def virtual_light(self):
        page = self.page
        name = f"Studio light {self.n}"
        ident = await self.hub.async_save_virtual({
            "name": name, "type": "light", "power": {"toggle": "Fan - Light"},
            "level": {"mode": "steps", "steps": 10, "up": "Desk - On", "down": "Desk - Off"},
            "temperature": {"steps": 10, "warmer": "Fan - Power", "colder": "Gate - On",
                            "cycle": "Blind - Up", "min_kelvin": 3000, "max_kelvin": 6000},
            "mains": {"entity": "input_boolean.relay", "boots": "on", "restore": True},
        })
        await self.hub.virtual[ident].sync({"power": True, "brightness": 4, "color_temp": 6})
        await asyncio.sleep(0.8)  # the list is drawn again
        item = page.locator(".item-head", has_text=name)
        card = page.locator("ha-card", has=item)
        await card.scroll_into_view_if_needed()
        await self.shot("virtual-light-list")
        # A theme's handle of 44px, at both ends and centred on the slider, must not reach any text or other control.
        covered = await card.evaluate("""card => {
          const box = el => el.getBoundingClientRect();
          const others = [...card.querySelectorAll('.feature-row > span, .feature-range > span, .item, .virtual-footer')].map(box);
          return [...card.querySelectorAll('ha-slider')].flatMap(el => {
            const r = box(el), middle = (r.top + r.bottom) / 2;
            return others.filter(o => o.top < middle + 22 && o.bottom > middle - 22).map(o => [middle, o.top, o.bottom]);
          });
        }""")
        check("a tall slider handle covers nothing", await card.locator("ha-slider").count() == 2 and not covered, covered)
        await card.locator(".virtual-footer ha-button").click()
        dialog = page.locator(".modal")
        await dialog.locator(".feature-row").first.wait_for()
        await self.shot("virtual-sync")
        # The controls themselves: the older switch has an invisible input larger than what is seen.
        boxes = await dialog.locator(".feature-row > span, .feature-actions > *, .feature-range > *, .buttons ha-button").evaluate_all("""
          els => els.map(el => el.getBoundingClientRect()).filter(r => r.width && r.height)
            .map(r => [r.left, r.top, r.right, r.bottom])""")
        overlaps = [(a, b) for i, a in enumerate(boxes) for b in boxes[:i]
                    if max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])]
        check("sync fields and buttons do not overlap", len(boxes) >= 5 and not overlaps, boxes)
        await dialog.locator(".buttons ha-button").first.click()
        await dialog.wait_for(state="detached")
        await item.click()
        await page.locator(".ordered-values").scroll_into_view_if_needed()
        fields = await page.locator(".level-row ha-form").evaluate_all("els => els.map(el => Math.round(el.getBoundingClientRect().width))")
        check("the fields of the presets have the same width", len(fields) == 3 and len(set(fields)) == 1, fields)
        await self.shot("virtual-light-cycle")
        await page.locator(".virtual-form").last.scroll_into_view_if_needed()
        await self.shot("virtual-power-switch")
        await page.go_back()
        await item.wait_for()

    async def signals(self):
        page, modal = self.page, self.page.locator(".modal")
        await self.tab(2)
        await page.locator(".item").first.wait_for()
        code = 0xABC00 + self.n
        self.esp.hear(code, bits=24)
        await page.locator(".item", has_text=f"0x{code:06X}").click(trial=True)
        await self.shot("signals")
        await page.context.grant_permissions(["clipboard-read", "clipboard-write"])
        await page.locator("ha-card .card-header ha-button").click()
        await asyncio.sleep(0.3)
        log = await page.evaluate("navigator.clipboard.readText()")
        check("the signals are copied as text", f"0x{code:06X}\t24 bits" in log.splitlines()[1], log[:300])
        await page.locator(".item", has_text=f"0x{code:06X}").click()
        await self.filled("a signal", modal.locator("ha-form"), [None, None])
        await self.shot("signal")
        await self.choose(modal, "Door")
        await modal.locator("ha-selector-text input").fill(f"Bell {self.n}")
        await modal.locator(".buttons ha-button").last.click()
        await self.until("it is saved as a button", lambda: self.hub.saved.get(f"Door - Bell {self.n}", {}).get("code") == code)
        await modal.wait_for(state="detached")

    async def radio(self):
        page, modal, options = self.page, self.page.locator(".modal"), self.hub.entry.options
        await self.tab(3)
        form = page.locator("ha-form")
        await form.wait_for()
        await self.filled("radio", form, [self.esp.ports[0], "433.92", "ASK", 10, options.get("repeats", 6), -75, 1, 650, None])
        await self.shot("radio")
        cards = page.locator("ha-card")
        await cards.last.scroll_into_view_if_needed()
        await self.in_view("the tabs stay in view", page.locator("hass-tabs-subpage #tabbar"))
        await self.shot("radio-bottom")
        if self.page.viewport_size == PHONE:  # one with a notch
            for side, size in (("top", 47), ("bottom", 34)):
                await page.evaluate("([side, size]) => document.documentElement.style.setProperty(`--app-safe-area-inset-${side}`, `${size}px`)", [side, size])
            await self.shot("notch")
            box = await page.locator("hass-tabs-subpage").bounding_box()
            check("it fills the screen of a phone with a notch", (box["y"], box["height"]) == (0, PHONE["height"]), box)
        await form.locator("ha-selector").nth(4).locator("input").fill(str(11 + self.n))
        await cards.nth(1).locator(".actions ha-button").click()
        await self.until("the settings are saved", lambda: self.hub.entry.options.get("repeats") == 11 + self.n)
        await cards.last.locator("ha-button").first.click()
        await modal.locator("ha-form").wait_for()
        await self.shot("export")
        about = await modal.locator(".hint").inner_text()
        await modal.locator("ha-form ha-radio, ha-form ha-radio-option").nth(1).click()
        check("the choice is explained", await modal.locator(".hint").inner_text() != about, about)
        async with page.expect_download() as download:
            await modal.locator(".buttons ha-button").last.click()
        file = await download.value
        saved = json.loads(pathlib.Path(await file.path()).read_text(encoding="utf-8"))
        check("the buttons are saved as a file", file.suggested_filename == "rf-buttons.json" and "virtual" not in saved and saved["buttons"], (file.suggested_filename, list(saved)))
        await modal.wait_for(state="detached")
        await cards.last.locator("ha-button").last.click()
        await self.filled("importing", modal.locator("ha-form"), [None, None])
        await self.shot("import")
        export = {"name": "rf-remotes.json", "mimeType": "application/json", "buffer": self.hub.export().encode()}
        await modal.locator("input[type=file]").set_input_files(export)
        await modal.get_by_text("rf-remotes.json", exact=True).wait_for()
        await modal.locator(".buttons ha-button").last.click()
        await modal.locator(".kv").wait_for()
        await self.shot("import-preview")
        await modal.locator(".buttons ha-button").last.click()
        await modal.wait_for(state="detached")
        await self.shot("imported")


async def scenario(hass, esp):
    SHOTS.mkdir(parents=True, exist_ok=True)
    ws = await Browser(hass).open()
    await fails(ws("http/config/promote"))  # otherwise Home Assistant asks, over every page, to confirm its port
    await ws.session.close()
    refresh, access = await ws.log_in()
    tokens = {"hassUrl": URL, "clientId": URL + "/", "access_token": access, "refresh_token": refresh, "token_type": "Bearer", "expires_in": 1800, "expires": (time.time() + 1800) * 1000}
    async with async_playwright() as playwright:
        chrome = await playwright.chromium.launch(channel="chrome")
        for n, (look, size, scheme, language) in enumerate(LOOKS):
            print(look)
            context = await chrome.new_context(viewport=size, color_scheme=scheme, locale=language, has_touch=size is PHONE, service_workers="block")
            context.set_default_timeout(10000)
            await context.add_init_script(f"localStorage.setItem('hassTokens', {json.dumps(json.dumps(tokens))}); addEventListener('unhandledrejection', (e) => console.error(JSON.stringify(e.reason)))")
            page, errors = await context.new_page(), []
            page.on("pageerror", lambda e, errors=errors: errors.append(e.stack or str(e)))
            page.on("console", lambda m, errors=errors: m.type in ("error", "warning") and errors.append(f"{m.type}: {m.text} {m.location.get('url')}"))
            walk = Walk(hass, esp, page, n, look)
            for part in (walk.remotes, walk.learn, walk.button, walk.virtual, walk.signals, walk.radio):
                try:
                    await part()
                except Exception:
                    check(f"{part.__name__} could be used", False, traceback.format_exc())
                    await page.screenshot(path=SHOTS / f"{look}-failed-{part.__name__}.png")
                    break
            for e in errors:
                print("  browser:", e)
            check("the panel has no errors", not any("rf-remotes-panel" in e or "RF:" in e for e in errors))
            await context.close()
        await chrome.close()


if __name__ == "__main__":
    asyncio.run(main(scenario))
