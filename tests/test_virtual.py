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
            state = {"power": True, "brightness": 3}
            if start:
                state["color_temp"] = start
            self.assertEqual(v.pressed(v.migrate(LAMP), state, "cycle"), {**state, "color_temp": end})
        custom = {**LAMP, "temperature": {**TEMP, "presets": [9, 2, 5]}}
        for start, end in [(9, 2), (5, 9), (7, 5), (1, 9)]:
            self.assertEqual(v.pressed(v.migrate(custom), {"color_temp": start}, "cycle")["color_temp"], end)

    def test_light_off(self):
        state = {"power": False, "brightness": 2, "color_temp": 7}
        for key in ("cold", "warm", "cycle", "+", "-"):
            self.assertIs(v.pressed(v.migrate(LAMP), state, key), state)
        direct = {**LAMP, "level": FAN["level"]}
        self.assertEqual(v.pressed(v.migrate(direct), state, "high"), {"power": True, "brightness": 3, "color_temp": 7})
        self.assertTrue(v.pressed(v.migrate({**FAN, "level": LIGHT["level"]}), {"power": False}, "+")["power"])

    def test_clamping(self):
        for start, key, end in [(1, "warm", 1), (10, "cold", 10), (4, "cold", 5), (4, "warm", 3)]:
            state = {"power": True, "brightness": 2, "color_temp": start}
            self.assertEqual(v.pressed(v.migrate(LAMP), state, key), {**state, "color_temp": end})

    def test_combined_plan(self):
        state = {"power": False, "brightness": 1, "color_temp": 10}
        keys = v.plan(v.migrate(LAMP), state, {"power": True, "brightness": 3, "color_temp": 1})
        self.assertEqual(keys, ["flip", "+", "+", "cycle", "cycle"])
        for key in keys:
            state = v.pressed(v.migrate(LAMP), state, key)
        self.assertEqual(state, {"power": True, "brightness": 3, "color_temp": 1})
        self.assertEqual(v.plan(v.migrate(LAMP), state, {"color_temp": 9}), ["cycle", "warm"])
        self.assertEqual(v.plan(v.migrate(LAMP), {"power": True, "color_temp": 7}, {"color_temp": 6}), ["warm"])
        self.assertEqual(v.plan(v.migrate(LAMP), state, {"color_temp": 1}), [])

    def test_shortest_plan_for_every_pair(self):
        for start in range(1, 11):
            for target in range(1, 11):
                state = {"power": True, "color_temp": start}
                keys = v.plan(v.migrate(LAMP), state, {"color_temp": target})
                # Enumerate the alternatives by actually pressing the cycle button.
                probe, lengths = state, [abs(start - target)]
                for i in range(1, 4):
                    probe = v.pressed(v.migrate(LAMP), probe, "cycle")
                    lengths.append(i + abs(probe["color_temp"] - target))
                self.assertEqual(len(keys), min(lengths), (start, target))
                for key in keys:
                    state = v.pressed(v.migrate(LAMP), state, key)
                self.assertEqual(state["color_temp"], target)

    def test_unknown_temperature(self):
        self.assertEqual(v.plan(v.migrate(LAMP), {"power": True}, {"color_temp": 5}), ["cycle", "cycle", "warm"])
        lamp = {**LAMP, "temperature": {"steps": 10, "colder": "cold", "warmer": "warm"}}
        keys = v.plan(v.migrate(lamp), {"power": True}, {"color_temp": 3})
        self.assertEqual(keys, ["warm"] * 9 + ["cold"] * 2)
        for start in range(11):
            state = {"power": True, "color_temp": start} if start else {"power": True}
            for key in keys:
                state = v.pressed(v.migrate(lamp), state, key)
            self.assertEqual(state["color_temp"], 3)

    def test_cycle_only(self):
        lamp = {**LAMP, "temperature": {"steps": 10, "cycle": "cycle"}}
        self.assertEqual(v.plan(v.migrate(lamp), {"power": True, "color_temp": 10}, {"color_temp": 5}), ["cycle"])
        self.assertEqual(v.presets(2), [2, 1])

    def test_settings_and_references(self):
        keys = ["flip", "+", "-", "cold", "warm", "cycle"]
        self.assertTrue(v.valid(v.migrate(LAMP), keys, []))
        self.assertTrue(v.valid(v.migrate({**LAMP, "temperature": {"cycle": "cycle", "steps": 2}}), keys, []))
        for bad in [{"steps": 1}, {"presets": []}, {"presets": [2, 2]}, {"presets": [11]}, {"presets": [1.5]},
                    {"min_kelvin": 7000}, {"max_kelvin": 0}, {"cycle": "flip"}, {"warmer": "missing"}]:
            self.assertFalse(v.valid(v.migrate({**LAMP, "temperature": {**TEMP, **bad}}), keys, []))
        self.assertFalse(v.valid(v.migrate({**FAN, "temperature": TEMP}), keys + FAN["level"]["buttons"], []))
        self.assertFalse(v.valid(v.migrate({**LAMP, "temperature": {"steps": 10, "warmer": "warm"}}), keys, []))
        changed = v.remap(v.migrate(LAMP), {"cold": "cool", "cycle": None})
        self.assertEqual(v.control(v.feature(changed, "color_temp"), "steps")["up"], "cool")
        self.assertTrue(v.broken(changed))
        self.assertTrue(v.valid(changed, keys + ["cool"], [], allow_missing=True))
        self.assertEqual(v.checked(v.migrate(LAMP), {"color_temp": 7}), {"color_temp": 7})
        for config, value in [(LIGHT, 1), (FAN, 1), (LAMP, 0), (LAMP, 11), (LAMP, True)]:
            with self.assertRaises(ValueError):
                v.checked(v.migrate(config), {"color_temp": value})

    def test_kelvin_and_service(self):
        data = {"type": "light", "name": "Lamp", "toggle": "flip", "cycle": "cycle", "warmer": "warm",
                "colder": "cold", "temperature_steps": 10, "cycle_presets": [10, 5, 1]}
        config = v.service_config(data, str)
        temp = v.feature(config, "color_temp")
        self.assertEqual(v.control(temp, "cycle")["values"], [10, 5, 1])
        self.assertEqual([v.kelvin(temp, i) for i in (1, 10)], [2700, 6500])
        self.assertEqual(v.temperature_level(temp, 4600), 6)
        for i in range(1, 11):
            self.assertEqual(v.temperature_level(temp, v.kelvin(temp, i)), i)
        self.assertEqual(v.temperature_level({**temp, "min": 3000, "max": 5700}, 3850), 4)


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
        self.assertEqual(config, v.migrate({"name": "Fan", "type": "fan", "device": "Room", "delay_ms": 600,
                                  "level": {"mode": "direct", "buttons": ["Low", "High"]}, "power": {"off": "Off"}}))
        with self.assertRaises(ValueError):
            v.service_config({**data, "steps": 3}, keys.__getitem__)
        with self.assertRaises(KeyError):
            v.service_config({**data, "toggle": "button.unknown"}, keys.__getitem__)

    def test_service_steps_and_cover(self):
        fields = {"name": "Speed", "type": "number", "min": -1, "max": 8, "unit": "rpm", "steps": 4,
                  "up": "next", "wrap": True, "delay": 0}
        config = v.service_config(fields, str.upper)
        self.assertEqual(v.control(v.feature(config, "value"), "steps"), {"type": "steps", "up": "NEXT", "wrap": True})
        self.assertEqual(config["delay_ms"], 0)
        self.assertTrue(v.valid(v.migrate(config), ["NEXT"], []))
        cover = v.service_config({"name": "Blind", "type": "cover", "open": "raise", "close": "lower", "stop": "halt",
                                  "travel_time": 20}, str)
        self.assertEqual(cover, v.migrate({**COVER, "delay_ms": 600}))

    def test_power(self):
        state = v.pressed(v.migrate(SWITCH), {}, "flip")
        self.assertTrue(state["power"])
        self.assertFalse(v.pressed(v.migrate(SWITCH), state, "flip")["power"])
        self.assertTrue(v.pressed(v.migrate(SWITCH), state, "start")["power"])
        self.assertFalse(v.pressed(v.migrate(SWITCH), state, "end")["power"])
        self.assertEqual(v.plan(v.migrate(SWITCH), {}, {"power": True}), ["start"])
        self.assertEqual(v.plan(v.migrate(SWITCH), state, {"power": False}), ["end"])
        self.assertEqual(v.plan(v.migrate(LIGHT), state, {"power": True}), [])

    def test_fan(self):
        state = v.pressed(v.migrate(FAN), {}, "medium")
        self.assertEqual(state, {"power": True, "speed": 2})
        self.assertEqual(v.plan(v.migrate(FAN), state, {"speed": 3}), ["high"])
        self.assertEqual(v.plan(v.migrate(FAN), {"power": False, "speed": 2}, {"power": True}), ["medium"])
        with self.assertRaises(ValueError):
            v.plan(v.migrate(FAN), state, {"power": False})

    def test_steps(self):
        state = {"power": False}
        keys = v.plan(v.migrate(LIGHT), state, {"brightness": 3})
        self.assertEqual(keys, ["flip", "+", "+", "+"])
        for key in keys:
            state = v.pressed(v.migrate(LIGHT), state, key)
        self.assertEqual(state, {"power": True, "brightness": 3})
        self.assertEqual(v.plan(v.migrate(LIGHT), state, {"brightness": 1}), ["-", "-"])
        self.assertEqual(v.pressed(v.migrate(LIGHT), {"brightness": 4}, "+")["brightness"], 4)
        self.assertEqual(v.pressed(v.migrate(LIGHT), {"brightness": 1}, "-")["brightness"], 1)

    def test_wrap(self):
        fan = {**FAN, "level": {"mode": "steps", "steps": 4, "up": "next", "wrap": True}}
        state = {"speed": 3, "power": True}
        self.assertEqual(v.plan(v.migrate(fan), state, {"speed": 1}), ["next", "next"])
        self.assertEqual(v.pressed(v.migrate(fan), {"speed": 4}, "next")["speed"], 1)

    def test_number(self):
        self.assertEqual(v.scaled(3, 4, -10, 20), 10)
        self.assertEqual(v.index_for(-6, 4, -10, 20), 1)
        self.assertEqual(v.plan(v.migrate(NUMBER), {"value": 4}, {"value": 2}), ["-", "-"])
        self.assertEqual(v.pressed(v.migrate(NUMBER), {"value": 2}, "+"), {"value": 3})

    def test_cover(self):
        self.assertEqual(v.plan(v.migrate(COVER), {"position": 20}, {"position": 70}), ["raise", "halt"])
        with self.assertRaises(ValueError):
            v.plan(v.migrate(COVER), {}, {"position": 30})
        state = v.pressed(v.migrate(COVER), {}, "raise", 12)
        self.assertEqual(v.estimate(v.migrate(COVER), state, 17)["position"], 25)
        self.assertEqual(v.pressed(v.migrate(COVER), state, "halt", 18), {"position": 30})
        closing = v.pressed(v.migrate(COVER), state, "lower", 18)
        self.assertEqual(v.estimate(v.migrate(COVER), closing, 20)["position"], 20)
        self.assertEqual(v.estimate(v.migrate(COVER), closing, 30), {"position": 0})
        self.assertEqual(v.pressed(v.migrate({**COVER, "travel_s": None}), {}, "raise"), {"position": 100})

    def test_plans_reach_every_level(self):
        wrap = {**FAN, "level": {"mode": "steps", "up": "next", "wrap": True, "steps": 4}}
        for config in (FAN, LIGHT, NUMBER, wrap, {**FAN, "level": LIGHT["level"]}):
            role = v.PRIMARY[config["type"]]
            levels = range(1, v.count(v.migrate(config)) + 1)
            for start in levels:
                for target in levels:
                    for on in (True, False):
                        state = {role: start}
                        if config["type"] != "number":
                            state["power"] = on
                        for key in v.plan(v.migrate(config), state, {role: target}):
                            state = v.pressed(v.migrate(config), state, key)
                        self.assertEqual(state[role], target)
                        self.assertTrue(state.get("power", True))

    def test_echo(self):
        sent = {"flip": 10}
        self.assertTrue(v.echo(sent, "flip", 11.4))
        self.assertFalse(v.echo(sent, "flip", 11.6))
        self.assertFalse(v.echo(sent, "other", 10))

    def test_remap(self):
        changed = v.remap(v.migrate(FAN), {"medium": None, "high": "max"})
        self.assertEqual(v.control(v.feature(changed, "speed"), "direct")["buttons"], {"1": "low", "2": None, "3": "max"})
        self.assertTrue(v.broken(changed))
        self.assertFalse(v.broken(v.migrate(FAN)))
        self.assertTrue(v.valid(changed, ["low", "max"], [], allow_missing=True))
        self.assertFalse(v.valid(changed, ["low", "max"], []))
        self.assertEqual(v.cover(v.remap(v.migrate(COVER), {"raise": "up"}))["open"], "up")
        self.assertEqual(v.control(v.feature(v.remap(v.migrate(LIGHT), {"flip": "toggle"}), "power"), "toggle")["button"], "toggle")
        self.assertTrue(v.broken(v.remap(v.migrate(LIGHT), {"+": None})))

    def test_validation(self):
        keys = "start end flip low medium high + - raise lower halt".split()
        for config in [SWITCH, LIGHT, FAN, COVER, NUMBER]:
            self.assertTrue(v.valid(v.migrate(config), keys, []))
        for config in [{**LIGHT, "level": {**LIGHT["level"], "steps": 0}}, {**NUMBER, "max": -11},
                       {**FAN, "device": "missing"}, {**COVER, "close": "missing"}, {"name": "Empty", "type": "fan"}]:
            self.assertFalse(v.valid(v.migrate(config), keys, []))
        for state in [{"level": 0}, {"level": 5}, {"power": "false"}, {"moving": 1}]:
            with self.assertRaises(ValueError):
                v.checked(v.migrate(LIGHT), state)


class TestPowerSwitch(unittest.TestCase):
    MAINS = {"entity": "switch.relay", "boots": "on", "restore": True, "delay_ms": 2000, "ignore_ms": 1500}

    def test_settings(self):
        buttons = {"flip", "+", "-"}
        config = v.migrate({**LIGHT, "mains": {"entity": "switch.relay"}})
        self.assertEqual(config["mains"], {"entity": "switch.relay", "boots": "off", "restore": False, "delay_ms": 2000, "ignore_ms": 0})
        self.assertTrue(v.valid(config, buttons, set()))
        for wrong in ({"entity": "relay"}, {"boots": "on"}, {**self.MAINS, "boots": "last"}, {**self.MAINS, "restore": 1},
                      {**self.MAINS, "delay_ms": -1}, {**self.MAINS, "ignore_ms": "1"}, {**self.MAINS, "more": 1}, "switch.relay", []):
            self.assertFalse(v.valid(v.migrate({**LIGHT, "mains": wrong}), buttons, set()), wrong)
        self.assertFalse(v.valid(v.migrate({**NUMBER, "mains": self.MAINS}), buttons, set()))

    def test_service(self):
        data = {"name": "Lamp", "type": "switch", "toggle": "button.flip"}
        power = {"power_entity": "switch.relay", "power_on_state": "on", "restore_state": True, "restore_delay": 2000, "ignore_cuts_below": 1500}
        old = v.service_config({**data, **power}, str)
        self.assertEqual(old["mains"], self.MAINS)
        new = v.service_config({"name": "Lamp", "type": "switch", "features": old["features"], **power}, str)
        self.assertEqual(new, old)
        with self.assertRaises(ValueError):
            v.service_config({**data, "restore_state": True}, str)

    def test_cut_and_return(self):
        config = v.migrate({**LIGHT, "mains": self.MAINS})
        lit, dark = {"power": True, "brightness": 3}, {"power": False, "brightness": 3}
        self.assertEqual(v.powered(config, lit, False), dark)
        self.assertEqual(v.powered(config, dark, True), lit)
        self.assertEqual(v.plan(config, lit, v.reapply(config, dark)), ["flip"])
        self.assertEqual(v.plan(config, lit, v.reapply(config, lit)), [])
        self.assertIsNone(v.reapply(config, {"brightness": 3}))
        self.assertIsNone(v.reapply(v.migrate({**LIGHT, "mains": {"entity": "switch.relay"}}), lit))
        fan = v.migrate({**FAN, "mains": {**self.MAINS, "boots": "off"}})
        before = {"power": True, "speed": 2}
        self.assertEqual(v.plan(fan, v.powered(fan, {"power": False, "speed": 2}, True), v.reapply(fan, before)), ["medium"])


class TestFeatures(unittest.TestCase):
    def test_release_migration(self):
        fan = {"name": "Ceiling", "type": "fan", "power": {"off": "stop"},
               "level": {"mode": "direct", "buttons": list("abcdef")}}
        light = {**LAMP, "level": {**LIGHT["level"], "steps": 10},
                 "temperature": {**TEMP, "min_kelvin": 3000, "max_kelvin": 6000}}
        for old in (fan, light):
            config = v.migrate(old)
            self.assertEqual(config, v.migrate(config))
            self.assertNotIn("features", old)
            self.assertTrue(v.valid(config, list("abcdef") + ["stop", "flip", "+", "-", "cold", "warm", "cycle"], []))
        self.assertEqual(v.plan(v.migrate(fan), {"power": False}, {"speed": 6}), ["f"])
        config = v.migrate(light)
        temp = v.feature(config, "color_temp")
        self.assertEqual(v.control(temp, "cycle")["values"], [10, 6, 1])
        self.assertEqual((temp["min"], temp["max"]), (3000, 6000))
        self.assertEqual(v.checked(config, {"on": True, "temp": 7, "level": 9}),
                         {"power": True, "color_temp": 7, "brightness": 9})

    def test_combined_controls(self):
        data = {"name": "Air", "type": "fan", "features": [
            {"role": "speed", "levels": 10, "control": [
                {"type": "steps", "up": "+", "down": "-"},
                {"type": "direct", "buttons": {"8": "fast"}},
                {"type": "cycle", "button": "jump", "values": [1, 4, 6]}]},
            {"role": "direction", "control": [{"type": "toggle", "button": "flip"}]},
            {"role": "oscillation", "control": [{"type": "set", "on": "yes", "off": "no"}]},
            {"role": "preset", "options": ["a", "b", "c"], "control": [
                {"type": "direct", "buttons": {"c": "last"}}, {"type": "cycle", "button": "next"}]}]}
        config = v.service_config(data, str.upper)
        keys = "+ - FAST JUMP FLIP YES NO LAST NEXT".split()
        self.assertTrue(v.valid(config, keys, []))
        state = {"power": True, "speed": 2, "preset": "a"}
        for wanted, expected in [({"direction": "reverse"}, ["FLIP"]), ({"direction": "reverse"}, []),
                                 ({"oscillation": True}, ["YES"]), ({"preset": "c"}, ["LAST"]),
                                 ({"preset": "a"}, ["NEXT"]), ({"speed": 4}, ["JUMP"]),
                                 ({"speed": 9}, ["FAST", "+"])]:
            self.assertEqual(v.plan(config, state, wanted), expected)
            for key in expected:
                state = v.pressed(config, state, key)
            self.assertEqual(state | wanted, state)
        self.assertTrue(v.broken(v.remap(config, {"LAST": None})))
        self.assertFalse(v.valid(v.remap(config, {"NEXT": "FAST"}), keys, []))
        config["features"].append(config["features"][0])
        self.assertFalse(v.valid(config, keys, []))

    def test_ignore_when_off(self):
        config = v.migrate(LIGHT)
        config["features"].append({"role": "effect", "options": ["night", "day"],
                                   "control": [{"type": "cycle", "button": "change"}]})
        config = v.migrate(config)
        state = {"power": False}
        self.assertIs(v.pressed(config, state, "change"), state)
        self.assertEqual(v.plan(config, state, {"effect": "day"}), ["flip", "change", "change"])
        v.feature(config, "effect")["ignore_when_off"] = False
        self.assertEqual(v.pressed(config, state, "change"), {"power": True, "effect": "night"})
