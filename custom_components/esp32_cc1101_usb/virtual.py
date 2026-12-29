"""Pure RF feature mappings, migration, estimation and shortest button sequences.

Range state is a one-based level. Covers use percent so a timed move can be stopped between ticks.
"""

import re
from bisect import bisect_left, bisect_right
from collections import deque
from copy import deepcopy
from math import isfinite

KEY = "__virtual__"
POWER = ("switch", "fan", "light")
TEMP_ROLES = ("warmer", "colder", "cycle")
BUTTON_ROLES = ("on", "off", "toggle", "up", "down", "open", "close", "stop", *TEMP_ROLES)
MIN_KELVIN, MAX_KELVIN = 2700, 6500
ROLES = {
    "switch": ("power",),
    "light": ("power", "brightness", "color_temp", "effect"),
    "fan": ("power", "speed", "direction", "oscillation", "preset"),
    "number": ("value",),
    "cover": ("position",),
}
PRIMARY = {"fan": "speed", "light": "brightness", "number": "value"}
BINARY = {"power": ("off", "on"), "direction": ("forward", "reverse"), "oscillation": ("off", "on")}
MODES = ("preset", "effect")
MAINS = {"entity", "boots", "restore", "delay_ms", "ignore_ms"}
MAINS_FIELDS = {"power_entity": "entity", "power_on_state": "boots", "restore_state": "restore", "restore_delay": "delay_ms",
                "ignore_cuts_below": "ignore_ms"}
BUTTON_FIELDS = {"toggle": ("button",), "cycle": ("button",), "steps": ("up", "down"),
                 "timed": ("open", "close", "stop"), "set": ("on", "off", "forward", "reverse")}


def feature(config, role):
    return next((f for f in config["features"] if f["role"] == role), None)


def control(f, kind):
    return next((c for c in f["control"] if c["type"] == kind), {}) if f else {}


def kind_for(role):
    return "binary" if role in BINARY else "mode" if role in MODES else "range"


def count(config):
    return (feature(config, PRIMARY.get(config["type"])) or {}).get("levels", 0)


def presets(n):
    return [n, round((n + 1) / 2), 1] if n > 2 else [2, 1]


def _legacy_features(config):
    """Translate 4.1/4.2 controls, preserving missing references and direct wake-up behavior."""
    features = []
    power = config.get("power", {})
    if power:
        controls = []
        if "toggle" in power:
            controls.append({"type": "toggle", "button": power["toggle"]})
        if "on" in power or "off" in power:
            controls.append({"type": "set", **{k: power[k] for k in ("on", "off") if k in power}})
        features.append({"role": "power", "control": controls})
    if level := config.get("level"):
        role = PRIMARY[config["type"]]
        mode = level["mode"]
        if mode == "direct":
            n = len(level["buttons"])
            c = {"type": "direct", "buttons": level["buttons"]}
        elif mode == "steps":
            n = level["steps"]
            c = {"type": "steps", **{k: level[k] for k in ("up", "down", "wrap") if k in level}}
        else:
            raise ValueError
        f = {"role": role, "levels": n, "control": [c]}
        if role == "value":
            f.update(min=config["min"], max=config["max"], unit=config.get("unit", ""))
        if role == "brightness":
            f["ignore_when_off"] = mode == "steps" and bool(power.get("on") or power.get("toggle"))
        features.append(f)
    if temp := config.get("temperature"):
        controls = []
        n = temp["steps"]
        steps = {k: temp[v] for k, v in (("up", "colder"), ("down", "warmer")) if v in temp}
        if steps:
            controls.append({"type": "steps", **steps})
        if "cycle" in temp:
            controls.append({"type": "cycle", "button": temp["cycle"], "values": temp.get("presets", presets(n))})
        elif "presets" in temp:
            raise ValueError
        features.append({"role": "color_temp", "levels": n, "min": temp.get("min_kelvin", MIN_KELVIN),
                         "max": temp.get("max_kelvin", MAX_KELVIN), "unit": "K", "control": controls})
    if config["type"] == "cover":
        timed = {k: config[k] for k in ("open", "close", "stop", "travel_s") if k in config}
        features.append({"role": "position", "control": [{"type": "timed", **timed}]})
    return features


def migrate(config):
    """Canonicalize once at the storage, import and save boundaries. Never mutate the source."""
    if not isinstance(config, dict):
        raise ValueError
    common = {"name", "type", "device", "delay_ms", "mains"}
    if "features" in config:
        if config.keys() - common - {"features"}:
            raise ValueError
        result = deepcopy(config)
    else:
        result = {k: config[k] for k in common if k in config}
        result["features"] = deepcopy(_legacy_features(config))
    if isinstance(result.get("mains"), dict):
        result["mains"] = {"boots": "off", "restore": False, "delay_ms": 2000, "ignore_ms": 0, **result["mains"]}
    for f in result["features"]:
        role = f["role"]
        f.setdefault("id", role)
        f.setdefault("kind", kind_for(role))
        f.setdefault("ignore_when_off", role in ("brightness", "color_temp", "effect"))
        if role == "position":
            f.update(levels=101, min=0, max=100, unit="%")
        if f["kind"] == "range":
            f.setdefault("min", MIN_KELVIN if role == "color_temp" else 1)
            f.setdefault("max", MAX_KELVIN if role == "color_temp" else f["levels"])
            f.setdefault("unit", "K" if role == "color_temp" else "")
        for c in f["control"]:
            if c["type"] == "direct" and isinstance(c.get("buttons"), list):
                labels = f["options"] if role in MODES else range(1, f["levels"] + 1)
                if len(c["buttons"]) > len(labels):
                    raise ValueError
                c["buttons"] = {str(k): b for k, b in zip(labels, c["buttons"]) if b != ""}
            if c["type"] == "cycle" and role in MODES:
                c.setdefault("values", list(f["options"]))
    return result


def service_config(data, button, remote=None):
    """Actions use registry entity IDs wherever the panel uses saved button keys."""
    config = {"name": data["name"], "type": data["type"], "delay_ms": data.get("delay", 600)}
    if remote is not None:
        config["device"] = remote
    if "features" in data:
        if data.keys() - {"type", "name", "features", "delay", "remote", "virtual_device", *MAINS_FIELDS}:
            raise ValueError
        config = migrate({**config, **_mains(data), "features": data["features"]})
        for obj, key in references(config):
            if not isinstance(obj[key], str):
                raise ValueError
            obj[key] = button(obj[key])
        return config

    # Legacy action fields are mapped by the same migration as old backups.
    config.update(_mains(data))
    config.update({k: data[k] for k in ("min", "max", "unit") if k in data})
    if "travel_time" in data:
        config["travel_s"] = data["travel_time"]
    roles = {k: button(data[k]) for k in BUTTON_ROLES if k in data}
    config["power"] = {k: roles[k] for k in ("on", "off", "toggle") if k in roles}
    config.update({k: roles[k] for k in ("open", "close", "stop") if k in roles})
    relative = "steps" in data or "up" in roles or "down" in roles or data.get("wrap")
    if "levels" in data:
        if relative:
            raise ValueError
        config["level"] = {"mode": "direct", "buttons": [button(e) for e in data["levels"]]}
    elif relative:
        config["level"] = {"mode": "steps", "steps": data.get("steps"), "wrap": data.get("wrap", False),
                           **{k: roles[k] for k in ("up", "down") if k in roles}}
    temp = {k: roles[k] for k in TEMP_ROLES if k in roles}
    if temp or data.keys() & {"temperature_steps", "cycle_presets", "min_kelvin", "max_kelvin"}:
        temp.update(steps=data.get("temperature_steps", 10), min_kelvin=data.get("min_kelvin", MIN_KELVIN),
                    max_kelvin=data.get("max_kelvin", MAX_KELVIN))
        if "cycle_presets" in data:
            temp["presets"] = data["cycle_presets"]
        config["temperature"] = temp
    return migrate(config)


def _mains(data):
    """The switch that powers the device. Without it the other power fields mean nothing."""
    if "power_entity" not in data:
        if data.keys() & MAINS_FIELDS.keys():
            raise ValueError
        return {}
    return {"mains": {v: data[k] for k, v in MAINS_FIELDS.items() if k in data}}


def _valid_mains(config):
    m = config.get("mains")
    if m is None:
        return True
    entity = m.get("entity") if isinstance(m, dict) else None
    return (config["type"] in POWER and m.keys() == MAINS and isinstance(entity, str)
            and re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+", entity) is not None and m["boots"] in ("on", "off")
            and type(m["restore"]) is bool and all(type(m[k]) is int and 0 <= m[k] <= 600000 for k in ("delay_ms", "ignore_ms")))


def powered(config, state, on):
    """The estimate after the power switch changes: nothing while cut, the device's own start-up state after."""
    if not on:
        return {**state, "power": False}
    return {**state, "power": config["mains"]["boots"] == "on"}


def reapply(config, before):
    """The target that puts the device back as it was before the cut, or None if that is not known."""
    if before.get("power") is None or not config["mains"]["restore"]:
        return None
    return dict(before) if before["power"] else {"power": False}


def references(config):
    """A missing direct assignment is omitted. A deleted button leaves a null repair marker."""
    for f in config["features"]:
        for c in f["control"]:
            if c["type"] == "direct":
                for key in c["buttons"]:
                    yield c["buttons"], key
            else:
                for key in BUTTON_FIELDS[c["type"]]:
                    if key in c:
                        yield c, key


def remap(config, changes):
    result = deepcopy(config)
    for obj, field in references(result):
        if obj[field] in changes:
            obj[field] = changes[obj[field]]
    return result


def broken(config):
    return any(obj[field] is None for obj, field in references(config))


def numeric(value):
    return type(value) in (float, int) and abs(value) <= 1e308 and isfinite(value)


def _valid_control(f, c):
    role, kind = f["role"], c["type"]
    if role in BINARY:
        if kind == "toggle":
            return c.keys() == {"type", "button"}
        return kind == "set" and len(c) > 1 and not c.keys() - {"type", *BINARY[role]}
    if role == "position":
        return (kind == "timed" and {"open", "close"} <= c.keys()
                and not c.keys() - {"type", "open", "close", "stop", "travel_s"}
                and ("travel_s" not in c or numeric(c["travel_s"]) and c["travel_s"] > 0))
    mode = role in MODES
    if kind == "steps":
        return (not mode and not c.keys() - {"type", "up", "down", "wrap"} and type(c.get("wrap", False)) is bool
                and ("up" in c and ("down" in c or c.get("wrap")) or
                     control(f, "cycle") and ("up" in c or "down" in c)))
    options = f["options"] if mode else range(1, f["levels"] + 1)
    if kind == "direct":
        buttons = c.get("buttons")
        return (c.keys() == {"type", "buttons"} and isinstance(buttons, dict) and bool(buttons)
                and buttons.keys() <= {str(v) for v in options})
    if kind == "cycle":
        values = c.get("values")
        return (c.keys() == {"type", "button", "values"} and isinstance(values, list) and bool(values)
                and all(type(v) is (str if mode else int) and v in options for v in values)
                and len(set(values)) == len(values))
    return False


def _valid_feature(f):
    role = f["role"]
    if not isinstance(f["id"], str) or not f["id"].strip() or f["kind"] != kind_for(role) or type(f["ignore_when_off"]) is not bool:
        return False
    if f["kind"] == "range":
        n = f["levels"]
        if type(n) is not int or not (1 if role in ("speed", "brightness") else 2) <= n <= 10000:
            return False
        if not (numeric(f["min"]) and numeric(f["max"]) and isinstance(f["unit"], str)):
            return False
        if n > 1 and (f["max"] <= f["min"] or not numeric(f["max"] - f["min"])):
            return False
        if role == "color_temp" and not (type(f["min"]) is type(f["max"]) is int and f["min"] > 0):
            return False
    if role in MODES:
        names = f["options"]
        if not isinstance(names, list) or not names or not all(isinstance(s, str) and s.strip() for s in names) or len(set(names)) != len(names):
            return False
    controls = f["control"]
    return (isinstance(controls, list) and bool(controls) and len({c["type"] for c in controls}) == len(controls)
            and all(_valid_control(f, c) for c in controls))


def valid(config, buttons, devices, allow_missing=False):
    """Check all mappings before changing storage, including untrusted backup and service data."""
    try:
        if not isinstance(config["name"], str) or not config["name"].strip():
            return False
        kind = config["type"]
        delay = config.get("delay_ms", 600)
        if type(delay) is not int or delay < 0 or ("device" in config and config["device"] not in devices):
            return False
        if not _valid_mains(config):
            return False
        features = config["features"]
        roles = {f["role"] for f in features}
        if not isinstance(features, list) or not roles or not roles <= set(ROLES[kind]):
            return False
        if len(roles) != len(features) or len({f["id"] for f in features}) != len(features) or not all(map(_valid_feature, features)):
            return False
        if kind in POWER and "power" not in roles and not any(f["kind"] == "range" and not f["ignore_when_off"] for f in features):
            return False
        keys = [obj[field] for obj, field in references(config) if not allow_missing or obj[field] is not None]
        return all(isinstance(k, str) and k in buttons for k in keys) and len(keys) == len(set(keys))
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def echo(sent, key, now):
    return key in sent and 0 <= now - sent[key] < 1.5


def cover(config):
    return control(feature(config, "position"), "timed")


def timed(config):
    c = cover(config)
    return bool(c.get("travel_s") and c.get("stop"))


def estimate(config, state, now):
    if not state.get("moving"):
        return state
    position = state["position"] + state["moving"] * (now - state["at"]) * 100 / cover(config)["travel_s"]
    if 0 < position < 100:
        return {**state, "position": position, "at": now}
    return {"position": min(100, max(0, position))}


def _move(config, state, key, now):
    c = cover(config)
    current = estimate(config, state, now)
    if key == c.get("stop"):
        return {"position": current["position"]} if timed(config) and "position" in current else {}
    target = 100 if key == c["open"] else 0
    start = current.get("position", 100 - target)
    if not timed(config) or start == target:
        return {"position": target}
    return {"position": start, "moving": 1 if target else -1, "at": now}


def _cycle(values):
    """Exact hits follow list order. Between levels follow the direction of the first pair."""
    successors = dict(zip(values, values[1:] + values[:1]))
    ordered = sorted(values)

    def advance(current):
        if current in successors:
            return successors[current]
        if current is None or isinstance(current, str) or len(values) == 1:
            return values[0]
        if values[0] > values[1]:
            return ordered[bisect_left(ordered, current) - 1]
        return ordered[bisect_right(ordered, current) % len(values)]

    return advance


def _step(f, current, delta):
    n = f["levels"]
    value = (current or 0) + delta
    return (value - 1) % n + 1 if control(f, "steps").get("wrap") else min(n, max(1, value))


def _binary(role):
    return BINARY[role] if role == "direction" else (False, True)


def _transitions(f, current, advance=None, direct=True):
    """The estimator and planner use exactly the same transitions."""
    role = f["role"]
    if role in BINARY:
        states = _binary(role)
        explicit = control(f, "set")
        for label, value in zip(BINARY[role], states):
            if label in explicit:
                yield explicit[label], value
        if toggle := control(f, "toggle"):
            yield toggle["button"], states[0] if current == states[1] else states[1]
        return
    if direct:
        for name, button in control(f, "direct").get("buttons", {}).items():
            yield button, name if role in MODES else int(name)
    steps = control(f, "steps")
    for field, delta in (("up", 1), ("down", -1)):
        if field in steps:
            yield steps[field], _step(f, current, delta)
    if cycle := control(f, "cycle"):
        yield cycle["button"], (advance or _cycle(cycle["values"]))(current)


def pressed(config, state, key, now=0):
    for f in config["features"]:
        role = f["role"]
        if role == "position":
            if any(key == cover(config).get(k) for k in ("open", "close", "stop")):
                return _move(config, state, key, now)
            continue
        if role != "power" and f["ignore_when_off"] and state.get("power") is False:
            continue
        for button, value in _transitions(f, state.get(role)):
            if key == button:
                result = {**state, role: value}
                if config["type"] in POWER and role not in BINARY and not f["ignore_when_off"]:
                    result["power"] = True
                return result
    return state


def checked(config, state):
    """Normalize legacy estimates from RestoreEntity and old service calls."""
    if not isinstance(state, dict) or not state:
        raise ValueError
    aliases = {"on": "power", "level": PRIMARY.get(config["type"]), "temp": "color_temp"}
    result = {}
    for key, value in state.items():
        role = aliases.get(key, key)
        f = feature(config, role)
        if role in result or not f and not (role == "power" and config["type"] in POWER):
            raise ValueError
        if role == "position":
            ok = numeric(value) and 0 <= value <= 100 and (timed(config) or value in (0, 100))
        elif role in BINARY:
            ok = value in BINARY[role] if role == "direction" else type(value) is bool
        elif role in MODES:
            ok = value in f["options"]
        else:
            ok = type(value) is int and 1 <= value <= f["levels"]
        if not ok:
            raise ValueError
        result[role] = value
    return result


def _path(f, current, target, wake=False):
    """Breadth-first search. Direct buttons only need to be considered at the root."""
    cycle = control(f, "cycle")
    advance = _cycle(cycle["values"]) if cycle else None
    steps = control(f, "steps")
    direct = control(f, "direct")
    if cycle and not steps and not direct and f["kind"] == "range":
        target = min(cycle["values"], key=lambda v: abs(target - v))
    if current == target and not wake:
        return []
    if current is None and f["role"] == "color_temp" and not direct and not cycle:
        return [steps["down"]] * (f["levels"] - 1) + [steps["up"]] * (target - 1)

    queue = deque([current])
    parents = {}
    first = True
    while queue:
        value = queue.popleft()
        for key, dest in _transitions(f, value, advance, first):
            if dest in parents:
                continue
            # An unknown temperature must first land on a known preset or direct level.
            if value is None and f["role"] == "color_temp" and key in (steps.get("up"), steps.get("down")):
                continue
            parents[dest] = (None if first else value, key)
            if dest == target:
                path = []
                while dest is not None:
                    dest, key = parents[dest]
                    path.append(key)
                return path[::-1]
            queue.append(dest)
        first = False
    raise ValueError


def _cover_plan(config, state, wanted):
    c = cover(config)
    if wanted == {"stop": True} and c.get("stop"):
        return [c["stop"]]
    target = checked(config, wanted)["position"]
    if "position" not in state and target not in (0, 100):
        raise ValueError
    start = state.get("position", 100 - target)
    if start == target:
        return [c["stop"]] if state.get("moving") else []
    move = c["open" if start < target else "close"]
    return [move] if target in (0, 100) else [move, c["stop"]]


def plan(config, state, wanted):
    if config["type"] == "cover":
        return _cover_plan(config, state, wanted)
    targets = checked(config, wanted)
    power = feature(config, "power")
    turn_on = targets.pop("power", any(k not in BINARY for k in targets) and config["type"] in POWER or None)
    if turn_on is False:
        if state.get("power") is False:
            return []
        if not power:
            raise ValueError
        return _path(power, state.get("power"), False)
    result = []
    if turn_on and not state.get("power"):
        if control(power, "toggle") or control(power, "set").get("on"):
            result = _path(power, state.get("power"), True)
        else:
            wake = [f for f in config["features"] if f["kind"] == "range" and not f["ignore_when_off"]]
            if not wake:
                raise ValueError
            f = next((f for f in wake if f["role"] in targets), wake[0])
            role = f["role"]
            result = _path(f, state.get(role), targets.pop(role, state.get(role, 1)), wake=True)
    for role, value in targets.items():
        f = feature(config, role)
        if f["ignore_when_off"] and state.get("power") is False and not turn_on:
            raise ValueError
        result += _path(f, state.get(role), value)
    return result


def scaled(index, n, low, high):
    return low + (index - 1) / (n - 1) * (high - low)


def index_for(value, n, low, high):
    return min(n, max(1, 1 + round((value - low) / (high - low) * (n - 1))))


def kelvin(f, level):
    return round(scaled(level, f["levels"], f["min"], f["max"]))


def temperature_level(f, value):
    fraction = (min(f["max"], max(f["min"], value)) - f["min"]) / (f["max"] - f["min"])
    return 1 + int(fraction * (f["levels"] - 1) + 0.5)
