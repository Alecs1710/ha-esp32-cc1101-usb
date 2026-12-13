"""State estimation without Home Assistant or a radio."""

import importlib.util
import json
import pathlib
import unittest

SOURCE = pathlib.Path(__file__).parents[1] / "custom_components" / "esp32_cc1101_usb" / "virtual.py"
spec = importlib.util.spec_from_file_location("virtual", SOURCE)
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)

SWITCH = {"name": "Lamp", "type": "switch", "power": {"on": "start", "off": "end", "toggle": "flip"}}
FAN = {"name": "Fan", "type": "fan", "level": {"mode": "direct", "buttons": ["low", "medium", "high"]}}
LIGHT = {"name": "Light", "type": "light", "power": {"toggle": "flip"},
         "level": {"mode": "steps", "up": "+", "down": "-", "steps": 4}}
NUMBER = {"name": "Slider", "type": "number", "min": -10, "max": 20, "level": LIGHT["level"]}
COVER = {"name": "Blind", "type": "cover", "open": "raise", "close": "lower", "stop": "halt", "travel_s": 20}


class TestVirtual(unittest.TestCase):
    def test_service_translations(self):
        def read(name):
            return json.loads((SOURCE.parent / name).read_text(encoding="utf-8"))

        source = read("strings.json")
        english, spanish = read("translations/en.json"), read("translations/es.json")
        for group in ("services", "selector", "exceptions"):
            self.assertEqual(source[group], english[group])
            self.assertEqual(source[group].keys(), spanish[group].keys())
        for action in ("save_virtual_device", "sync_virtual_device", "delete_virtual_device"):
            en, es = (lang["services"][action] for lang in (english, spanish))
            self.assertEqual(en["fields"].keys(), es["fields"].keys())
            for item in (en, es, *en["fields"].values(), *es["fields"].values()):
                self.assertTrue(item["name"] and item["description"])

    def test_service_direct(self):
        data = {"name": "Fan", "type": "fan", "levels": ["button.b", "button.a"], "off": "button.stop"}
        keys = {"button.a": "High", "button.b": "Low", "button.stop": "Off"}
        config = v.service_config(data, keys.__getitem__, "Room")
        self.assertEqual(config, {"name": "Fan", "type": "fan", "device": "Room", "delay_ms": 600,
                                  "level": {"mode": "direct", "buttons": ["Low", "High"]}, "power": {"off": "Off"}})
        with self.assertRaises(ValueError):
            v.service_config({**data, "steps": 3}, keys.__getitem__)
        with self.assertRaises(KeyError):
            v.service_config({**data, "toggle": "button.unknown"}, keys.__getitem__)

    def test_service_steps_and_cover(self):
        fields = {"name": "Speed", "type": "number", "min": -1, "max": 8, "unit": "rpm", "steps": 4,
                  "up": "next", "wrap": True, "delay": 0}
        config = v.service_config(fields, str.upper)
        self.assertEqual(config["level"], {"mode": "steps", "up": "NEXT", "steps": 4, "wrap": True})
        self.assertEqual(config["delay_ms"], 0)
        self.assertTrue(v.valid(config, ["NEXT"], []))
        cover = v.service_config({"name": "Blind", "type": "cover", "open": "raise", "close": "lower", "stop": "halt",
                                  "travel_time": 20}, str)
        self.assertEqual(cover, {**COVER, "delay_ms": 600})

    def test_power(self):
        state = v.pressed(SWITCH, {}, "flip")
        self.assertTrue(state["on"])
        self.assertFalse(v.pressed(SWITCH, state, "flip")["on"])
        self.assertTrue(v.pressed(SWITCH, state, "start")["on"])
        self.assertFalse(v.pressed(SWITCH, state, "end")["on"])
        self.assertEqual(v.plan(SWITCH, {}, {"on": True}), ["start"])
        self.assertEqual(v.plan(SWITCH, state, {"on": False}), ["end"])
        self.assertEqual(v.plan(LIGHT, state, {"on": True}), [])

    def test_fan(self):
        state = v.pressed(FAN, {}, "medium")
        self.assertEqual(state, {"on": True, "level": 2})
        self.assertEqual(v.plan(FAN, state, {"level": 3}), ["high"])
        self.assertEqual(v.plan(FAN, {"on": False, "level": 2}, {"on": True}), ["medium"])
        with self.assertRaises(ValueError):
            v.plan(FAN, state, {"on": False})

    def test_steps(self):
        state = {"on": False}
        keys = v.plan(LIGHT, state, {"level": 3})
        self.assertEqual(keys, ["flip", "+", "+", "+"])
        for key in keys:
            state = v.pressed(LIGHT, state, key)
        self.assertEqual(state, {"on": True, "level": 3})
        self.assertEqual(v.plan(LIGHT, state, {"level": 1}), ["-", "-"])
        self.assertEqual(v.pressed(LIGHT, {"level": 4}, "+")["level"], 4)
        self.assertEqual(v.pressed(LIGHT, {"level": 1}, "-")["level"], 1)

    def test_wrap(self):
        fan = {**FAN, "level": {"mode": "steps", "steps": 4, "up": "next", "wrap": True}}
        state = {"level": 3, "on": True}
        self.assertEqual(v.plan(fan, state, {"level": 1}), ["next", "next"])
        self.assertEqual(v.pressed(fan, {"level": 4}, "next")["level"], 1)

    def test_number(self):
        self.assertEqual(v.scaled(3, 4, -10, 20), 10)
        self.assertEqual(v.index_for(-6, 4, -10, 20), 1)
        self.assertEqual(v.plan(NUMBER, {"level": 4}, {"level": 2}), ["-", "-"])
        self.assertEqual(v.pressed(NUMBER, {"level": 2}, "+"), {"level": 3})

    def test_cover(self):
        self.assertEqual(v.plan(COVER, {"position": 20}, {"position": 70}), ["raise", "halt"])
        with self.assertRaises(ValueError):
            v.plan(COVER, {}, {"position": 30})
        state = v.pressed(COVER, {}, "raise", 12)
        self.assertEqual(v.estimate(COVER, state, 17)["position"], 25)
        self.assertEqual(v.pressed(COVER, state, "halt", 18), {"position": 30})
        closing = v.pressed(COVER, state, "lower", 18)
        self.assertEqual(v.estimate(COVER, closing, 20)["position"], 20)
        self.assertEqual(v.estimate(COVER, closing, 30), {"position": 0})
        self.assertEqual(v.pressed({**COVER, "travel_s": None}, {}, "raise"), {"position": 100})

    def test_plans_reach_every_level(self):
        wrap = {**FAN, "level": {"mode": "steps", "up": "next", "wrap": True, "steps": 4}}
        for config in (FAN, LIGHT, NUMBER, wrap, {**FAN, "level": LIGHT["level"]}):
            levels = range(1, v.count(config) + 1)
            for start in levels:
                for target in levels:
                    for on in (True, False):
                        state = {"level": start}
                        if config["type"] != "number":
                            state["on"] = on
                        for key in v.plan(config, state, {"level": target}):
                            state = v.pressed(config, state, key)
                        self.assertEqual(state["level"], target)
                        self.assertTrue(state.get("on", True))

    def test_echo(self):
        sent = {"flip": 10}
        self.assertTrue(v.echo(sent, "flip", 11.4))
        self.assertFalse(v.echo(sent, "flip", 11.6))
        self.assertFalse(v.echo(sent, "other", 10))

    def test_remap(self):
        changed = v.remap(FAN, {"medium": None, "high": "max"})
        self.assertEqual(changed["level"]["buttons"], ["low", None, "max"])
        self.assertTrue(v.broken(changed))
        self.assertFalse(v.broken(FAN))
        self.assertTrue(v.valid(changed, ["low", "max"], [], allow_missing=True))
        self.assertFalse(v.valid(changed, ["low", "max"], []))
        self.assertEqual(v.remap(COVER, {"raise": "up"})["open"], "up")
        self.assertEqual(v.remap(LIGHT, {"flip": "toggle"})["power"]["toggle"], "toggle")
        self.assertTrue(v.broken(v.remap(LIGHT, {"+": None})))

    def test_validation(self):
        keys = "start end flip low medium high + - raise lower halt".split()
        for config in [SWITCH, LIGHT, FAN, COVER, NUMBER]:
            self.assertTrue(v.valid(config, keys, []))
        for config in [{**LIGHT, "level": {**LIGHT["level"], "steps": 0}}, {**NUMBER, "max": -11},
                       {**FAN, "device": "missing"}, {**COVER, "close": "missing"}, {"name": "Empty", "type": "fan"}]:
            self.assertFalse(v.valid(config, keys, []))
        for state in [{"level": 0}, {"level": 5}, {"on": "false"}, {"moving": 1}]:
            with self.assertRaises(ValueError):
                v.checked(LIGHT, state)
