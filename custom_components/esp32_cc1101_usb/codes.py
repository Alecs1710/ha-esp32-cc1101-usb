"""Which code a saved button sends, and which button a received code belongs to.

Two rules keep a button from ever sending another button's code:

1. A button only sends codes that were heard from that button while learning it. Codes are never calculated.
   (Remotes that change their code on every press are learned by pressing the button several times: the codes
   heard are kept in "codes", and sent in turn.)
2. Receiving never changes which codes a button can send. Only learning or editing does.

No Home Assistant imports here, so the tests run on their own (tests/test_codes.py).

A saved button is a dict:
  type          "code", "rolling_code" (several codes, sent in turn) or "raw"
  code          the code as learned
  codes         rolling_code only: every code heard from this button, in order
  last          rolling_code only: the one sent or heard last
  bits, protocol, pulse_length, inverted, repeats, raw, send_mode ("code"/"raw"), device, command
  guess         made by a version before 4.0, which guessed that the remote changes its code: the button is still
                recognised when only its last byte differs, but only its own code is sent
  unsure        its code could not be checked against its recording after such a version; learn it again
"""

from __future__ import annotations

from collections import Counter
import statistics
from typing import Any

FORMAT_KEY = "__format__"
DEVICES_KEY = "__devices__"
FORMAT = 4
DEFAULT_DEVICE = "Learned Remotes"

# The firmware splits signals at pauses longer than this (µs), so a captured frame holds one longer pause at most:
# the one before it, stored first.
SEPARATION_US = 1800
# Protocols where the two halves of a bit do not simply swap length between 0 and 1.
_UNREADABLE_PROTOCOLS = (8, 9, 10)
PRESS_GAP_S = 0.4
MIN_FRAMES = 3
MIN_CHANGING = 3  # different codes needed before a button counts as one that changes its code
MIN_CERTAIN = 4  # the same, when another saved button suggests that the last byte is the button


def slug(name: str) -> str:
    """The part of a button's or device's unique id made from its name."""
    return name.lower().replace(" ", "_")


def to_int(code: Any) -> int | None:
    """A code as a number; accepts numbers, "123" and "0x7B"."""
    if isinstance(code, bool) or code is None:
        return None
    if isinstance(code, int):
        return code
    try:
        return int(str(code).strip(), 0)
    except ValueError:
        try:
            return int(str(code).strip())
        except ValueError:
            return None


def hex_code(code: int | None, bits: int | None = None) -> str:
    """0x5A3C4F43: as many digits as the code has bits."""
    return "" if code is None else f"0x{code:0{max(1, ((bits or 1) + 3) // 4)}X}"


def buttons(saved: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The saved buttons, without the bookkeeping keys."""
    return {k: v for k, v in saved.items() if not k.startswith("__") and isinstance(v, dict)}


# ---------------------------------------------------------------- codes that belong together


def same_button(a: int, b: int) -> bool:
    """Whether two codes can be two presses of one button on a remote that changes its code.

    Those codes differ only in the last byte: a counter, and a check digit that makes up for it. This alone does
    not prove it: on other remotes the last byte is the button itself. It is only used next to other evidence.
    """
    if a <= 0xFFFFFF or b <= 0xFFFFFF or a >> 8 != b >> 8:
        return False
    a1, a2, b1, b2 = (a >> 4) & 15, a & 15, (b >> 4) & 15, b & 15
    return a1 ^ a2 == b1 ^ b2 or a1 + a2 == b1 + b2


def own_codes(button: dict[str, Any]) -> list[int]:
    """Every code this button may send."""
    codes = [c for c in map(to_int, button.get("codes") or []) if c is not None]
    code = to_int(button.get("code"))
    return codes or ([code] if code is not None else [])


def match_code(saved: dict[str, Any], code: int, bits: int | None = None) -> str | None:
    """The button a received code belongs to, or None. Never changes anything."""
    everyone = buttons(saved)
    exact = [k for k, v in everyone.items() if code in own_codes(v)]
    if exact:
        return next((k for k in exact if bits and everyone[k].get("bits") == bits), exact[0])
    # A press with a code not heard before. If two buttons share everything but the last byte, that byte says
    # which button it is, so it cannot be a counter and only exact codes count.
    family = [
        k for k, v in everyone.items()
        if any(c > 0xFFFFFF and c >> 8 == code >> 8 for c in own_codes(v)) and (not bits or v.get("bits") in (None, bits))
    ]
    if len(family) != 1:
        return None
    v = everyone[family[0]]
    if (v.get("guess") or len(own_codes(v)) > 1) and any(same_button(c, code) for c in own_codes(v)):
        return family[0]
    return None


def same_code_as(saved: dict[str, Any], key: str) -> list[str]:
    """Other buttons that send one of this button's codes."""
    mine = set(own_codes(saved[key]))
    return [k for k, v in buttons(saved).items() if k != key and mine & set(own_codes(v))]


def similar(saved: dict[str, Any], code: int, bits: int | None = None) -> str | None:
    """The only button an unknown code could be another press of, to suggest it. Never acted on by itself."""
    found = [k for k, v in buttons(saved).items() if v.get("bits") in (None, bits) and any(same_button(c, code) for c in own_codes(v))]
    return found[0] if len(found) == 1 else None


def next_code(button: dict[str, Any]) -> int | None:
    """The code to send now: the learned one, or the next of the codes heard from this button."""
    codes = own_codes(button)
    if len(codes) < 2:
        return codes[0] if codes else None
    last = to_int(button.get("last"))
    return codes[(codes.index(last) + 1) % len(codes)] if last in codes else codes[0]


# ---------------------------------------------------------------- recordings


def pulses(raw: Any) -> list[int]:
    """Pulse lengths (µs) from "350,1050,…" or a list."""
    parts = raw.split(",") if isinstance(raw, str) else raw or []
    out = []
    for p in parts:
        try:
            out.append(abs(int(str(p).strip())))
        except ValueError:
            continue
    return out


def playable(raw: Any, gap: int = 8250) -> tuple[list[int], int]:
    """A recording as the radio must play it: starting with the carrier on, and the pause between repeats.

    The receiver stores the pause before a frame first. Played as it is, that pause would be sent as a long
    carrier and everything after it would be upside down.
    """
    p = pulses(raw)
    if len(p) > 8 and p[0] > SEPARATION_US and max(p[1:]) <= SEPARATION_US:
        gap, p = p[0], p[1:]
        if len(p) % 2 == 0:  # ends with a pause: a short pulse must mark where the last bit ends
            p.append(round(statistics.median(x for x in p if x <= statistics.mean(p))))
    return p, gap


def decode(raw: Any, bits: int, protocol: int = 1) -> int | None:
    """The code in a recording, or None unless every one of its bits is clear."""
    p = pulses(raw)
    if protocol in _UNREADABLE_PROTOCOLS or not bits or len(p) < bits * 2:
        return None
    for start in (1, 2):  # with the carrier on first, or off first (after the sync pulse)
        data = p[start:start + bits * 2]
        if len(data) == bits * 2 - 1:  # the last pause runs into the one after the frame, so it is not stored
            unit = statistics.median(data[i] + data[i + 1] for i in range(0, len(data) - 1, 2))
            data.append(max(1, round(unit - data[-1])))
        if len(data) != bits * 2 or len(p) - start > bits * 2 + 1:
            continue
        pairs = list(zip(data[::2], data[1::2]))
        unit = statistics.median(a + b for a, b in pairs)
        code = 0
        for a, b in pairs:
            if abs(a + b - unit) > 0.35 * unit or max(a, b) < 1.5 * min(a, b):
                break
            code = code << 1 | (a > b)
        else:
            return code
    return None


def similarity(raw1: Any, raw2: Any) -> float:
    """How alike two recordings are, 0 to 1. Only for signals no protocol could read."""
    a, b = pulses(raw1), pulses(raw2)
    if a and b and a[0] > SEPARATION_US and b[0] > SEPARATION_US:
        a, b = a[1:], b[1:]
    n = min(len(a), len(b))
    if n < 10:
        return 0.0
    return sum(abs(x - y) <= max(200, 0.35 * max(x, y)) for x, y in zip(a, b)) / n


def match_raw(saved: dict[str, Any], raw: str) -> str | None:
    """The button an unreadable signal belongs to. Buttons with a code are never matched by their pulses: the
    buttons of one remote have almost the same ones."""
    best, best_score = None, 0.85
    for k, v in buttons(saved).items():
        if to_int(v.get("code")) is None and v.get("raw"):
            score = similarity(raw, v["raw"])
            if score >= best_score:
                best, best_score = k, score
    return best


# ---------------------------------------------------------------- learning


def count_presses(frames: list[dict[str, Any]]) -> int:
    """Presses in a list of received frames: a held button sends the same code again and again."""
    n, code, at = 0, None, None
    for f in frames:
        if at is None or f.get("code") != code or f.get("time", 0) - at > PRESS_GAP_S:
            n += 1
        code, at = f.get("code"), f.get("time", 0)
    return n


def _counts(codes: list[int]) -> bool:
    """Whether codes, in the order heard, count up or down by one per press in one half of the last byte."""
    heard = [c for i, c in enumerate(codes) if not i or c != codes[i - 1]]
    for shift in (4, 0):
        steps = [((b >> shift & 15) - (a >> shift & 15)) % 8 for a, b in zip(heard, heard[1:])]
        if steps and max(steps.count(1), steps.count(7)) >= 0.6 * len(steps):
            return True
    return False


def _fragment(short: tuple[int, int], whole: tuple[int, int]) -> bool:
    """Whether a (code, bits) is the start or the end of a longer one."""
    (c, b), (wc, wb) = short, whole
    return b < wb and (c == wc >> (wb - b) or c == wc & ((1 << b) - 1))


def analyse(frames: list[dict[str, Any]], saved: dict[str, Any] | None = None, replacing: str | None = None) -> dict[str, Any]:
    """What the signals received while learning say about the button.

    Returns {"ok", "frames", "presses", "codes", "reason", "other", "button"}: the button to save when ok, else why
    not: "nothing", "few" (hold or press again), "changing" (the code changes: press a few more times), "mixed" (two
    different buttons), "known" (another saved button differs only in the last byte, so these are different buttons)
    or "unclear".
    """
    out: dict[str, Any] = {"ok": False, "frames": len(frames), "presses": count_presses(frames), "codes": [], "reason": "nothing", "other": None, "button": None}
    if not frames:
        return out
    decoded = [f for f in frames if f.get("code") is not None and f.get("bits")]
    if decoded:
        seen = Counter((f["code"], f["bits"]) for f in decoded)

        def family(whole: tuple[int, int]) -> list[tuple[int, int]]:
            return [x for x in seen if x == whole or (x[1] == whole[1] and same_button(x[0], whole[0]))]

        main = max(seen, key=lambda x: (sum(seen[y] for y in family(x)), x[1], seen[x]))
        longer = [x for x in seen if _fragment(main, x) and seen[x] >= 2]
        if longer:
            main = max(longer, key=lambda x: x[1])
        mine = family(main)
        strange = sum(n for x, n in seen.items() if x not in mine and not any(_fragment(x, m) for m in mine))
        heard = sum(seen[x] for x in mine)
        codes = sorted(c for c, _ in mine)
        out["codes"] = [hex_code(c, main[1]) for c in codes]
        if strange >= max(2, heard / 3):
            return {**out, "reason": "mixed"}
        mains = [f for f in decoded if (f["code"], f["bits"]) in mine]
        counts = _counts([f["code"] for f in mains])
        if len(codes) > 1 and saved and not (counts and len(codes) >= MIN_CERTAIN):
            for k, v in buttons(saved).items():
                if k != replacing and not v.get("guess") and any(c > 0xFFFFFF and c >> 8 == main[0] >> 8 for c in own_codes(v)):
                    return {**out, "reason": "known", "other": k}
        if len(codes) >= MIN_CHANGING and not counts:
            return {**out, "reason": "mixed"}
        if 1 < len(codes) < MIN_CHANGING:
            return {**out, "reason": "changing"}
        if heard >= MIN_FRAMES:
            first = next(f for f in mains if f["code"] == main[0])
            clean = next((f for f in mains if f["code"] == main[0] and decode(f.get("raw"), main[1], f.get("protocol") or 1) == main[0]), first)
            lengths = [f["pulse_length"] for f in mains if f.get("pulse_length")]
            button = {
                "type": "rolling_code" if len(codes) > 1 else "code",
                "code": main[0],
                "bits": main[1],
                "protocol": first.get("protocol") or 1,
                "pulse_length": round(statistics.median(lengths)) if lengths else 350,
                "raw": clean.get("raw") or "",
            }
            if len(codes) > 1:
                button |= {"codes": codes, "last": mains[-1]["code"]}
            if first.get("inverted"):
                button["inverted"] = True
            return {**out, "ok": True, "reason": None, "button": button}
        out["reason"] = "few"

    recordings = [p for p in (pulses(f.get("raw")) for f in frames if f.get("code") is None) if len(p) >= 16]
    if not recordings:
        return out
    length, n = Counter(map(len, recordings)).most_common(1)[0]
    if n < MIN_FRAMES:
        return {**out, "reason": "few"}
    clean = [round(statistics.median(column)) for column in zip(*(p for p in recordings if len(p) == length))]
    raw = ",".join(map(str, clean))
    if min(similarity(raw, p) for p in recordings if len(p) == length) < 0.85:
        return {**out, "reason": "unclear"}
    return {**out, "ok": True, "reason": None, "button": {"type": "raw", "raw": raw}}


def claim(saved: dict[str, Any], key: str) -> list[str]:
    """A code just learned for one button cannot be a press of another: takes it out of the other's list.

    Returns the buttons that still send the same code because it is the only one they have.
    """
    mine = set(own_codes(saved[key]))
    for k, v in buttons(saved).items():
        if k == key or len(v.get("codes") or []) < 2:
            continue
        rest = [c for c in own_codes(v) if c not in mine]
        if rest and len(rest) < len(v["codes"]):
            set_codes(v, rest)
    return same_code_as(saved, key)


def set_codes(button: dict[str, Any], codes: list[int]) -> None:
    """Gives a button the codes it may send."""
    codes = sorted(set(codes))
    if to_int(button.get("code")) not in codes:
        button["code"] = codes[0]
    if len(codes) > 1:
        button["type"], button["codes"] = "rolling_code", codes
    else:
        button["type"] = "code"
        button.pop("codes", None)
        button.pop("last", None)
    button.pop("guess", None)
    button.pop("unsure", None)


# ---------------------------------------------------------------- buttons saved by earlier versions


def upgrade(saved: dict[str, Any]) -> list[dict[str, Any]]:
    """Brings saved buttons into the current form, in place, and repairs those saved before 4.0.

    Returns the repaired ones: [{"key", "old", "new"}].

    Up to 3.8 a button's code could be replaced by a calculated one (on every press in Home Assistant) or by another
    button's (when that one was received). Both kept everything but the last byte, and neither touched the button's
    recording, so the code it was learned with is read back from there.
    """
    changed = []
    repair = saved.get(FORMAT_KEY) != FORMAT
    for key, v in list(saved.items()):
        if key.startswith("__"):
            continue
        if isinstance(v, str):
            v = saved[key] = {"type": "raw", "raw": v}
        if not isinstance(v, dict):
            del saved[key]
            continue
        device, _, command = key.partition(" - ")
        v["device"] = (v.get("device") or (device if command else "")).strip() or DEFAULT_DEVICE
        v["command"] = (v.get("command") or command or key).strip()
        if not repair:
            continue
        guessed = v.get("type") == "rolling_code" or "cycle" in v
        for k in ("cycle", "base_id", "delta"):
            v.pop(k, None)
        code = to_int(v.get("code"))
        if code is None:
            v.pop("code", None)
            v["type"] = "raw"
            continue
        v["code"], v["type"] = code, "code"
        learned = decode(v.get("raw"), v.get("bits") or 24, v.get("protocol") or 1)
        if learned is not None and learned != code and learned >> 8 == code >> 8:
            v["code"] = learned
            changed.append({"key": key, "old": code, "new": learned})
        if guessed:
            v["guess"] = True
            if learned is None or learned >> 8 != code >> 8:
                v["unsure"] = True
    devices = [d for d in saved.get(DEVICES_KEY) or [] if isinstance(d, str) and d.strip()]
    for v in buttons(saved).values():
        if slug(v["device"]) not in map(slug, devices):
            devices.append(v["device"])
    saved[DEVICES_KEY] = devices
    saved[FORMAT_KEY] = FORMAT
    return changed


# ---------------------------------------------------------------- finding a button by name


def find(saved: dict[str, Any], query: str, device: str | None = None) -> list[str]:
    """Buttons a name can mean: "Fan - Light", or "Light" alone. More than one when several devices have it."""
    everyone = buttons(saved)
    query = query.strip()
    if device:
        everyone = {k: v for k, v in everyone.items() if slug(v.get("device", "")) == slug(device.strip())}
    if query in everyone:
        return [query]
    want = slug(query)
    for names in (lambda k, v: slug(k), lambda k, v: slug(f"{v.get('device', '')} - {v.get('command', '')}"), lambda k, v: slug(v.get("command", ""))):
        found = [k for k, v in everyone.items() if names(k, v) == want]
        if found:
            return found
    return []
