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


TEMP = {"steps": 10, "colder": "cold", "warmer": "warm", "cycle": "cycle"}
LAMP = {**LIGHT, "temperature": TEMP}


class TestTemperature(unittest.TestCase):
    def test_cycle(self):
        for start, end in [(None, 10), (10, 6), (9, 6), (6, 1), (3, 1), (1, 10)]:
            state = {"on": True, "level": 3}
            if start:
                state["temp"] = start
            self.assertEqual(v.pressed(LAMP, state, "cycle"), {**state, "temp": end})
        custom = {**LAMP, "temperature": {**TEMP, "presets": [9, 2, 5]}}
        for start, end in [(9, 2), (5, 9), (7, 5), (1, 9)]:
            self.assertEqual(v.pressed(custom, {"temp": start}, "cycle")["temp"], end)

    def test_light_off(self):
        state = {"on": False, "level": 2, "temp": 7}
        for key in ("cold", "warm", "cycle", "+", "-"):
            self.assertIs(v.pressed(LAMP, state, key), state)
        direct = {**LAMP, "level": FAN["level"]}
        self.assertEqual(v.pressed(direct, state, "high"), {"on": True, "level": 3, "temp": 7})
        self.assertTrue(v.pressed({**FAN, "level": LIGHT["level"]}, {"on": False}, "+")["on"])

    def test_clamping(self):
        for start, key, end in [(1, "warm", 1), (10, "cold", 10), (4, "cold", 5), (4, "warm", 3)]:
            state = {"on": True, "level": 2, "temp": start}
            self.assertEqual(v.pressed(LAMP, state, key), {**state, "temp": end})

    def test_combined_plan(self):
        state = {"on": False, "level": 1, "temp": 10}
        keys = v.plan(LAMP, state, {"on": True, "level": 3, "temp": 1})
        self.assertEqual(keys, ["flip", "+", "+", "cycle", "cycle"])
        for key in keys:
            state = v.pressed(LAMP, state, key)
        self.assertEqual(state, {"on": True, "level": 3, "temp": 1})
        self.assertEqual(v.plan(LAMP, state, {"temp": 9}), ["cycle", "warm"])
        self.assertEqual(v.plan(LAMP, {"on": True, "temp": 7}, {"temp": 6}), ["warm"])
        self.assertEqual(v.plan(LAMP, state, {"temp": 1}), [])

    def test_shortest_plan_for_every_pair(self):
        for start in range(1, 11):
            for target in range(1, 11):
                state = {"on": True, "temp": start}
                keys = v.plan(LAMP, state, {"temp": target})
                # Enumerate the alternatives by actually pressing the cycle button.
                probe, lengths = state, [abs(start - target)]
                for i in range(1, 4):
                    probe = v.pressed(LAMP, probe, "cycle")
                    lengths.append(i + abs(probe["temp"] - target))
                self.assertEqual(len(keys), min(lengths), (start, target))
                for key in keys:
                    state = v.pressed(LAMP, state, key)
                self.assertEqual(state["temp"], target)

    def test_unknown_temperature(self):
        self.assertEqual(v.plan(LAMP, {"on": True}, {"temp": 5}), ["cycle", "cycle", "warm"])
        lamp = {**LAMP, "temperature": {"steps": 10, "colder": "cold", "warmer": "warm"}}
        keys = v.plan(lamp, {"on": True}, {"temp": 3})
        self.assertEqual(keys, ["warm"] * 9 + ["cold"] * 2)
        for start in range(11):
            state = {"on": True, "temp": start} if start else {"on": True}
            for key in keys:
                state = v.pressed(lamp, state, key)
            self.assertEqual(state["temp"], 3)

    def test_cycle_only(self):
        lamp = {**LAMP, "temperature": {"steps": 10, "cycle": "cycle"}}
        self.assertEqual(v.plan(lamp, {"on": True, "temp": 10}, {"temp": 5}), ["cycle"])
        self.assertEqual(v.presets({"steps": 2}), [2, 1])

    def test_settings_and_references(self):
        keys = ["flip", "+", "-", "cold", "warm", "cycle"]
        self.assertTrue(v.valid(LAMP, keys, []))
        self.assertTrue(v.valid({**LAMP, "temperature": {"cycle": "cycle", "steps": 2}}, keys, []))
        for bad in [{"steps": 1}, {"presets": []}, {"presets": [2, 2]}, {"presets": [11]}, {"presets": [1.5]},
                    {"min_kelvin": 7000}, {"max_kelvin": 0}, {"cycle": "flip"}, {"warmer": "missing"}]:
            self.assertFalse(v.valid({**LAMP, "temperature": {**TEMP, **bad}}, keys, []))
        self.assertFalse(v.valid({**FAN, "temperature": TEMP}, keys + FAN["level"]["buttons"], []))
        self.assertFalse(v.valid({**LAMP, "temperature": {"steps": 10, "warmer": "warm"}}, keys, []))
        changed = v.remap(LAMP, {"cold": "cool", "cycle": None})
        self.assertEqual(changed["temperature"]["colder"], "cool")
        self.assertTrue(v.broken(changed))
        self.assertTrue(v.valid(changed, keys + ["cool"], [], allow_missing=True))
        self.assertEqual(v.checked(LAMP, {"temp": 7}), {"temp": 7})
        for config, value in [(LIGHT, 1), (FAN, 1), (LAMP, 0), (LAMP, 11), (LAMP, True)]:
            with self.assertRaises(ValueError):
                v.checked(config, {"temp": value})

    def test_kelvin_and_service(self):
        data = {"type": "light", "name": "Lamp", "toggle": "flip", "cycle": "cycle", "warmer": "warm",
                "colder": "cold", "temperature_steps": 10, "cycle_presets": [10, 5, 1]}
        config = v.service_config(data, str)
        self.assertEqual(config["temperature"], {**TEMP, "presets": [10, 5, 1], "min_kelvin": 2700, "max_kelvin": 6500})
        self.assertEqual([v.kelvin(TEMP, i) for i in (1, 10)], [2700, 6500])
        self.assertEqual(v.temperature_level(TEMP, 4600), 6)
        for i in range(1, 11):
            self.assertEqual(v.temperature_level(TEMP, v.kelvin(TEMP, i)), i)
        self.assertEqual(v.temperature_level({**TEMP, "min_kelvin": 3000, "max_kelvin": 5700}, 3850), 4)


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
