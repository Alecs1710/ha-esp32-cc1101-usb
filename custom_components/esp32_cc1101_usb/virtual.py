"""Button mappings and estimated state. Levels are 1..N, even for numbers."""

from copy import deepcopy
from math import isfinite

KEY = "__virtual__"
POWER = ("switch", "fan", "light")
TEMP_ROLES = ("warmer", "colder", "cycle")
BUTTON_ROLES = ("on", "off", "toggle", "up", "down", "open", "close", "stop", *TEMP_ROLES)
MIN_KELVIN, MAX_KELVIN = 2700, 6500


def service_config(data, button, remote=None):
    """Turn flat action fields into the same mapping the panel saves."""
    config = {k: data[k] for k in ("name", "type", "min", "max", "unit") if k in data}
    config["delay_ms"] = data.get("delay", 600)
    if remote is not None:
        config["device"] = remote
    if "travel_time" in data:
        config["travel_s"] = data["travel_time"]
    roles = {k: button(data[k]) for k in BUTTON_ROLES if k in data}
    power = {k: roles[k] for k in ("on", "off", "toggle") if k in roles}
    if power:
        config["power"] = power
    config.update({k: roles[k] for k in ("open", "close", "stop") if k in roles})
    relative = "steps" in data or "up" in roles or "down" in roles or data.get("wrap")
    if "levels" in data:
        if relative:
            raise ValueError
        config["level"] = {"mode": "direct", "buttons": [button(e) for e in data["levels"]]}
    elif relative:
        level = {"mode": "steps", "steps": data.get("steps"), "wrap": data.get("wrap", False)}
        level.update({k: roles[k] for k in ("up", "down") if k in roles})
        config["level"] = level
    temperature = {k: roles[k] for k in TEMP_ROLES if k in roles}
    if temperature or data.keys() & {"temperature_steps", "cycle_presets", "min_kelvin", "max_kelvin"}:
        temperature.update(steps=data.get("temperature_steps", 10), min_kelvin=data.get("min_kelvin", MIN_KELVIN),
                           max_kelvin=data.get("max_kelvin", MAX_KELVIN))
        if "cycle_presets" in data:
            temperature["presets"] = data["cycle_presets"]
        config["temperature"] = temperature
    return config


def count(config):
    level = config.get("level", {})
    return level.get("steps", len(level.get("buttons", [])))


def numeric(value):
    return type(value) in (float, int) and abs(value) <= 1e308 and isfinite(value)


def references(config):
    """Yield the container and index so deletion can leave a repairable hole."""
    for obj, fields in ((config, ("open", "close", "stop")), (config.get("power", {}), ("on", "off", "toggle")),
                        (config.get("level", {}), ("up", "down")), (config.get("temperature", {}), TEMP_ROLES)):
        for field in fields:
            if field in obj:
                yield obj, field
    buttons = config.get("level", {}).get("buttons", [])
    for i in range(len(buttons)):
        yield buttons, i


def remap(config, changes):
    result = deepcopy(config)
    for obj, field in references(result):
        if obj[field] in changes:
            obj[field] = changes[obj[field]]
    return result


def broken(config):
    return any(obj[field] is None for obj, field in references(config))


def presets(temp):
    n = temp["steps"]
    return temp.get("presets", [n, round((n + 1) / 2), 1] if n > 2 else [2, 1])


def kelvin_bounds(temp):
    return temp.get("min_kelvin", MIN_KELVIN), temp.get("max_kelvin", MAX_KELVIN)


def kelvin(temp, level):
    return round(scaled(level, temp["steps"], *kelvin_bounds(temp)))


def temperature_level(temp, value):
    """Match the panel's rounding toward the colder level at an exact midpoint."""
    low, high = kelvin_bounds(temp)
    fraction = (min(high, max(low, value)) - low) / (high - low)
    return 1 + int(fraction * (temp["steps"] - 1) + 0.5)


def valid_temperature(temp):
    if not isinstance(temp, dict) or temp.keys() - {*TEMP_ROLES, "steps", "presets", "min_kelvin", "max_kelvin"}:
        return False
    n = temp.get("steps")
    low, high = kelvin_bounds(temp)
    if type(n) is not int or not 2 <= n <= 10000 or type(low) is not int or type(high) is not int or not 0 < low < high:
        return False
    if "cycle" not in temp:
        return "presets" not in temp and {"warmer", "colder"} <= temp.keys()
    values = presets(temp)
    return (isinstance(values, list) and bool(values) and all(type(i) is int and 1 <= i <= n for i in values)
            and len(values) == len(set(values)))


def valid(config, buttons, devices, allow_missing=False):
    """Check editor input and imported mappings before changing storage."""
    if not isinstance(config, dict) or not isinstance(config.get("name"), str) or not config["name"].strip():
        return False
    kind = config.get("type")
    delay = config.get("delay_ms", 600)
    if type(delay) is not int or delay < 0 or ("device" in config and config["device"] not in devices):
        return False
    fields = {"name", "type", "device", "delay_ms"}
    if kind in POWER:
        fields.add("power")
        power = config.get("power", {})
        if not isinstance(power, dict) or power.keys() - {"on", "off", "toggle"} or not (power or config.get("level")):
            return False
    elif kind == "cover":
        fields.update(("open", "close", "stop", "travel_s"))
        if not {"open", "close"} <= config.keys():
            return False
        if "travel_s" in config and (not numeric(config["travel_s"]) or config["travel_s"] <= 0):
            return False
    elif kind == "number":
        fields.update(("min", "max", "unit"))
        if not all(numeric(config.get(k)) for k in ("min", "max")) or config["max"] <= config["min"]:
            return False
        if not numeric(config["max"] - config["min"]) or not isinstance(config.get("unit", ""), str):
            return False
    else:
        return False
    if kind == "number" or (kind in ("fan", "light") and "level" in config):
        fields.add("level")
        level = config.get("level")
        if not isinstance(level, dict):
            return False
        if level.get("mode") == "direct":
            if level.keys() != {"mode", "buttons"} or not isinstance(level["buttons"], list):
                return False
        elif level.get("mode") == "steps":
            if level.keys() - {"mode", "up", "down", "wrap", "steps"} or type(level.get("steps")) is not int:
                return False
            if type(level.get("wrap", False)) is not bool or "up" not in level or not (level.get("wrap") or "down" in level):
                return False
        else:
            return False
        if not (2 if kind == "number" else 1) <= count(config) <= 10000:
            return False
    if kind == "light" and "temperature" in config:
        fields.add("temperature")
        if not valid_temperature(config["temperature"]):
            return False
    if config.keys() - fields:
        return False
    keys = [obj[field] for obj, field in references(config) if not allow_missing or obj[field] is not None]
    return all(isinstance(k, str) and k in buttons for k in keys) and len(keys) == len(set(keys))


def echo(sent, key, now):
    return key in sent and 0 <= now - sent[key] < 1.5


def timed(config):
    return bool(config.get("travel_s") and config.get("stop"))


def estimate(config, state, now):
    """Advance a moving cover from its last timestamp, stopping at an endpoint."""
    if not state.get("moving"):
        return state
    position = state["position"] + state["moving"] * (now - state["at"]) * 100 / config["travel_s"]
    if 0 < position < 100:
        return {**state, "position": position, "at": now}
    return {"position": min(100, max(0, position))}


def cycle_order(temp, current):
    """Follow explicit cycle order. Between presets, enter at the nearest warmer one."""
    values = presets(temp)
    if current is None:
        return values
    if current in values:
        start = (values.index(current) + 1) % len(values)
    else:
        warmer = max((i for i in values if i < current), default=max(values))
        start = values.index(warmer)
    return values[start:] + values[:start]


def temperature_plan(temp, current, target):
    """Compare step counts before allocating a potentially long sequence of presses."""
    if current == target:
        return []
    if current is None and not temp.get("cycle"):
        return [temp["warmer"]] * (temp["steps"] - 1) + [temp["colder"]] * (target - 1)
    choices = []
    if current is not None:
        choices.append((0, current))
    if temp.get("cycle"):
        order = cycle_order(temp, current)
        if not temp.get("warmer") and not temp.get("colder"):
            target = min(order, key=lambda i: abs(i - target))
            if current == target:
                return []
        choices.extend(enumerate(order, 1))
    # Fewer cycles win ties, so a direct step is preferred to an equally short cycle.
    paths = []
    for cycles, start in choices:
        diff = target - start
        button = temp.get("colder" if diff > 0 else "warmer")
        if not diff or button:
            paths.append((cycles + abs(diff), cycles, button))
    if not paths:
        raise ValueError
    total, cycles, button = min(paths)
    result = [temp["cycle"]] * cycles if cycles else []
    return result + [button] * (total - cycles)


def pressed(config, state, key, now=0):
    power = config.get("power", {})
    level = config.get("level", {})
    if key == power.get("toggle"):
        return {**state, "on": not state.get("on")}
    for cmd in ("on", "off"):
        if key == power.get(cmd):
            return {**state, "on": cmd == "on"}
    temp = config.get("temperature")
    if temp and key in (temp.get("warmer"), temp.get("colder"), temp.get("cycle")):
        if state.get("on") is False:
            return state
        if key == temp.get("cycle"):
            value = cycle_order(temp, state.get("temp"))[0]
        elif key == temp.get("warmer"):
            value = max(1, state.get("temp", temp["steps"]) - 1)
        else:
            value = min(temp["steps"], state.get("temp", 1) + 1)
        return {**state, "temp": value}
    if key in level.get("buttons", []):
        value = level["buttons"].index(key) + 1
    elif key in (level.get("up"), level.get("down")):
        if config["type"] == "light" and state.get("on") is False:
            return state
        n = count(config)
        value = state.get("level", 0) + (1 if key == level["up"] else -1)
        value = (value - 1) % n + 1 if level.get("wrap") else min(n, max(1, value))
    elif key == config.get("stop"):
        current = estimate(config, state, now)
        return {"position": current["position"]} if timed(config) and "position" in current else {}
    elif key in (config.get("open"), config.get("close")):
        target = 100 if key == config["open"] else 0
        if not timed(config):
            return {"position": target}
        start = estimate(config, state, now).get("position", 100 - target)
        if start == target:
            return {"position": target}
        return {"position": start, "moving": 1 if target else -1, "at": now}
    else:
        return state
    return {"level": value} if config["type"] == "number" else {**state, "level": value, "on": True}


def checked(config, state):
    """Only public state fields may be supplied by Sync or restored."""
    if not isinstance(state, dict) or not state:
        raise ValueError
    if config["type"] == "cover":
        pos = state.get("position")
        if state.keys() != {"position"} or not numeric(pos) or not 0 <= pos <= 100 or (not timed(config) and pos not in (0, 100)):
            raise ValueError
    else:
        if state.keys() - {"on", "level", "temp"} or ("on" in state and (config["type"] not in POWER or type(state["on"]) is not bool)):
            raise ValueError
        if "level" in state and (type(state["level"]) is not int or not 1 <= state["level"] <= count(config)):
            raise ValueError
        if "temp" in state:
            n = config.get("temperature", {}).get("steps", 0)
            if config["type"] != "light" or type(state["temp"]) is not int or not 1 <= state["temp"] <= n:
                raise ValueError
    return state


def plan(config, state, wanted):
    """Map a target to presses. The caller delays the final cover stop."""
    if config["type"] == "cover" and wanted == {"stop": True} and config.get("stop"):
        return [config["stop"]]
    checked(config, wanted)
    if config["type"] == "cover":
        target = wanted["position"]
        if "position" not in state and target not in (0, 100):
            raise ValueError
        start = state.get("position", 100 - target)
        if start == target:
            return [config["stop"]] if state.get("moving") else []
        move = config["open" if start < target else "close"]
        return [move] if target in (0, 100) else [move, config["stop"]]

    result = _power_and_level(config, state, wanted)
    if "temp" in wanted and wanted.get("on", True):
        result += temperature_plan(config["temperature"], state.get("temp"), wanted["temp"])
    return result


def _power_and_level(config, state, wanted):
    power, level = config.get("power", {}), config.get("level", {})
    result = []
    target = wanted.get("level")
    if config["type"] in POWER:
        on = wanted.get("on", True)
        if state.get("on") != on:
            button = power.get("on" if on else "off") or power.get("toggle")
            if button:
                result.append(button)
            elif on and level and not (config["type"] == "light" and level["mode"] == "steps" and state.get("on") is False):
                target = target or state.get("level", 1)
            else:
                raise ValueError
        if not on or target is None:
            return result
    current = state.get("level", 0)
    if level["mode"] == "direct":
        if current != target or (config["type"] in POWER and not state.get("on") and not result):
            result.append(level["buttons"][target - 1])
        return result
    diff = target - current
    if diff < 0 and level.get("wrap"):
        diff += count(config)
    if not diff and config["type"] in POWER and not state.get("on") and not result:
        if level.get("wrap"):
            diff = count(config)
        elif current == 1:
            return [level["down"]]
        elif current == count(config):
            return [level["up"]]
        else:
            return [level["down"], level["up"]]
    return result + [level["up"] if diff >= 0 else level["down"]] * abs(diff)


def scaled(index, n, low, high):
    return low + (index - 1) / (n - 1) * (high - low)


def index_for(value, n, low, high):
    return min(n, max(1, 1 + round((value - low) / (high - low) * (n - 1))))
