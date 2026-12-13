"""Which code a button sends and which button a code belongs to (codes.py), with signals captured from real remotes (their codes are made up)."""

import copy
import importlib.util
import pathlib
import unittest

SOURCE = pathlib.Path(__file__).parents[1] / "custom_components" / "esp32_cc1101_usb" / "codes.py"
spec = importlib.util.spec_from_file_location("rf_codes", SOURCE)
codes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(codes)

# Controller 1: the light button of a ceiling fan remote. It sends the next of these on every press.
LIGHT = [0x5A3C4F07, 0x5A3C4F16, 0x5A3C4F25, 0x5A3C4F34, 0x5A3C4F43, 0x5A3C4F52, 0x5A3C4F61, 0x5A3C4F70]
FAN = 0x5A3C45D0  # another button of it
# Controller 2: always the same 36-bit code. Pulses as the receiver captured them.
FIXED = 0xA5170F3A3
FIXED_RAW = "6168,897,311,286,900,914,297,294,908,312,893,907,296,293,888,884,319,316,890,311,892,296,911,909,295,296,907,909,296,882,297,904,299,309,915,296,882,299,905,306,896,901,300,907,293,882,313,905,299,305,898,299,905,897,305,905,299,898,304,301,902,900,303,301,902,302,899,291,904,898,304,899,303,302"
OTHER_RAW = "9246,910,296,296,911,894,308,311,896,299,886,871,330,306,897,899,307,306,898,277,907,324,899,899,304,303,875,875,327,890,324,900,304,286,905,303,903,298,913,279,903,891,323,308,896,889,293,901,305,322,890,898,307,889,293,305,900,897,312,902,287,898,312,296,908,892,313,894,311,895,287,319,888,296"


def record(code, bits, unit=300, pause=9300):
    """What the receiver stores for a code: the pause before it, then its pulses."""
    out = [pause]
    for i in reversed(range(bits)):
        out += [unit * 3, unit] if code >> i & 1 else [unit, unit * 3]
    return ",".join(map(str, out))


def saved(**buttons):
    out = {codes.DEVICES_KEY: ["Fan"]}
    for command, data in buttons.items():
        out[f"Fan - {command}"] = {"type": "code", "bits": 32, "protocol": 1, "pulse_length": 300, "device": "Fan", "command": command, **data}
    return out


def frames(*presses, bits=32, repeat=2):
    """Frames received for some presses, one press every second."""
    return [{"code": c, "bits": bits, "protocol": 1, "pulse_length": 300, "raw": record(c, bits), "time": t + i * 0.15} for t, c in enumerate(presses) for i in range(repeat)]


class Sending(unittest.TestCase):
    def test_a_button_always_sends_the_code_it_was_learned_with(self):
        # 3.8.7 sent A5170F3B2, A5170F3C1, A5170F3D0… here: codes this remote never sends, for other functions.
        button = {"type": "code", "code": FIXED, "bits": 36}
        for _ in range(8):
            self.assertEqual(codes.next_code(button), FIXED)

    def test_a_changing_button_sends_the_codes_heard_from_it_in_turn(self):
        button = {"type": "rolling_code", "code": LIGHT[0], "codes": LIGHT[:3], "last": LIGHT[1]}
        sent = []
        for _ in range(4):
            button["last"] = codes.next_code(button)
            sent.append(button["last"])
        self.assertEqual(sent, [LIGHT[2], LIGHT[0], LIGHT[1], LIGHT[2]])

    def test_a_recording_is_played_the_right_way_up(self):
        pulses, gap = codes.playable(FIXED_RAW)
        self.assertEqual(gap, 6168)
        self.assertEqual(pulses[:4], [897, 311, 286, 900])
        self.assertEqual(len(pulses) % 2, 1)  # ends with the carrier on, so the last bit has an end
        even, _ = codes.playable(record(FIXED, 36))
        self.assertEqual(even[-1], 300)

    def test_hand_written_pulses_are_left_alone(self):
        for text in ("350,1050,350,1050,1050,350,1050,350,350,1050", "9415,4500,600,600,1200,600,600,1200,600,600,600"):
            self.assertEqual(codes.playable(text, 8000), (codes.pulses(text), 8000))


class Receiving(unittest.TestCase):
    def test_another_button_never_changes_a_saved_one(self):
        # 3.8.7 replaced Light's code with the received one: from then on Light switched the fan.
        data = saved(Light={"code": LIGHT[4]})
        before = copy.deepcopy(data)
        self.assertIsNone(codes.match_code(data, 0x5A3C4F81, 32))
        self.assertEqual(data, before)

    def test_exact_codes_win(self):
        data = saved(Light={"code": LIGHT[4], "guess": True}, On={"code": LIGHT[1]})
        self.assertEqual(codes.match_code(data, LIGHT[1], 32), "Fan - On")
        self.assertEqual(codes.match_code(data, LIGHT[4], 32), "Fan - Light")

    def test_when_the_last_byte_tells_buttons_apart_only_exact_codes_count(self):
        data = saved(Light={"code": LIGHT[4], "guess": True}, On={"code": LIGHT[1]})
        self.assertIsNone(codes.match_code(data, LIGHT[2], 32))

    def test_a_changing_remote_is_recognised_on_every_press(self):
        for light in ({"code": LIGHT[4], "guess": True}, {"code": LIGHT[0], "codes": LIGHT[:3]}):
            data = saved(Light=light, Fan={"code": FAN, "guess": True})
            for code in LIGHT:
                self.assertEqual(codes.match_code(data, code, 32), "Fan - Light")
            self.assertEqual(codes.match_code(data, FAN, 32), "Fan - Fan")

    def test_a_button_learned_once_only_matches_its_code_but_suggests_itself(self):
        data = saved(Light={"code": LIGHT[4]})
        self.assertIsNone(codes.match_code(data, LIGHT[5], 32))
        self.assertEqual(codes.similar(data, LIGHT[5], 32), "Fan - Light")

    def test_unreadable_signals_only_match_recordings(self):
        data = saved(Light={"code": FIXED, "bits": 36, "raw": FIXED_RAW})
        self.assertIsNone(codes.match_raw(data, FIXED_RAW))
        data["Fan - Odd"] = {"type": "raw", "raw": "5000,400,900,400,900,400,900,400,900,400,900,400,900,400", "device": "Fan", "command": "Odd"}
        self.assertEqual(codes.match_raw(data, "5100,420,880,410,900,380,930,400,900,390,900,400,910,400"), "Fan - Odd")


class Learning(unittest.TestCase):
    def test_holding_a_button(self):
        r = codes.analyse(frames(FIXED, bits=36, repeat=8))
        self.assertTrue(r["ok"])
        self.assertEqual((r["presses"], r["button"]["type"], r["button"]["code"], r["codes"]), (1, "code", FIXED, ["0xA5170F3A3"]))
        self.assertNotIn("codes", r["button"])

    def test_pressing_a_changing_button(self):
        r = codes.analyse(frames(LIGHT[5], LIGHT[6], LIGHT[7], LIGHT[0], LIGHT[1]))
        self.assertTrue(r["ok"])
        self.assertEqual(r["button"]["codes"], sorted([LIGHT[5], LIGHT[6], LIGHT[7], LIGHT[0], LIGHT[1]]))
        self.assertEqual(codes.next_code(r["button"]), LIGHT[5])  # after the last one heard: LIGHT[1]

    def test_two_codes_are_not_enough_to_tell(self):
        self.assertEqual(codes.analyse(frames(LIGHT[1], LIGHT[2], repeat=4))["reason"], "changing")

    def test_different_buttons_are_not_one_changing_button(self):
        self.assertEqual(codes.analyse(frames(LIGHT[4], LIGHT[1], LIGHT[4], LIGHT[7], LIGHT[1]))["reason"], "mixed")
        self.assertEqual(codes.analyse(frames(LIGHT[4], FAN, LIGHT[4], FAN, repeat=3))["reason"], "mixed")

    def test_a_remote_whose_last_byte_is_the_button(self):
        data = saved(On={"code": LIGHT[7]})
        r = codes.analyse(frames(*LIGHT[:3]), data)
        self.assertEqual((r["ok"], r["reason"], r["other"]), (False, "known", "Fan - On"))
        self.assertTrue(codes.analyse(frames(*LIGHT[:3]), data, replacing="Fan - On")["ok"])
        # Four codes that count up with every press are one button after all; nobody presses four buttons in that order.
        self.assertTrue(codes.analyse(frames(*LIGHT[:4]), data)["ok"])

    def test_the_reported_remote(self):
        """Light and Speed 1 differ only in the last byte; 3.8.7 sent Speed 1's code for Light."""
        data = {"Fan - Light": {"code": 0x5A3C4F43, "bits": 32}, "Fan - Speed 1": {"code": 0x5A3C4F16, "bits": 32}}
        for _ in range(10):
            self.assertEqual(codes.next_code(data["Fan - Light"]), 0x5A3C4F43)
            self.assertEqual(codes.next_code(data["Fan - Speed 1"]), 0x5A3C4F16)
        for code, key in ((0x5A3C4F43, "Fan - Light"), (0x5A3C4F16, "Fan - Speed 1"), (0x5A3C4F25, None), (0x5A3C4F52, None)):
            self.assertEqual(codes.match_code(data, code, 32), key)
        # Learning a third button of it, and Light again, when each always sends its own code.
        self.assertEqual(codes.analyse(frames(*[0x5A3C4F25] * 5), data)["button"]["code"], 0x5A3C4F25)
        self.assertEqual(codes.analyse(frames(*[0x5A3C4F43] * 5), data, replacing="Fan - Light")["button"]["type"], "code")

    def test_cut_off_frames_are_ignored(self):
        whole = frames(FIXED, bits=36, repeat=4)
        cut = [{**f, "code": FIXED >> 4, "bits": 32} for f in whole] + [{**f, "code": FIXED & 0xFFFFFFFF, "bits": 32} for f in whole]
        r = codes.analyse(cut + whole)
        self.assertTrue(r["ok"])
        self.assertEqual((r["button"]["code"], r["button"]["bits"]), (FIXED, 36))

    def test_a_longer_code_of_another_remote_is_not_preferred(self):
        mine = frames(0xABCDE1, bits=24, repeat=9)
        r = codes.analyse(mine + frames(FIXED, bits=36, repeat=2))
        self.assertTrue(r["ok"])
        self.assertEqual(r["button"]["code"], 0xABCDE1)

    def test_too_little_heard(self):
        self.assertEqual(codes.analyse([])["reason"], "nothing")
        self.assertEqual(codes.analyse(frames(FIXED, bits=36, repeat=2))["reason"], "few")

    def test_a_signal_no_protocol_reads(self):
        raw = [5000, 400, 900, 700, 900, 400, 1300, 400, 900, 400, 900, 400, 900, 400, 1500, 400, 900, 400]
        noisy = [{"code": None, "raw": ",".join(str(p + d) for p in raw), "time": i} for i, d in enumerate((-20, 0, 25))]
        r = codes.analyse(noisy)
        self.assertEqual(r["button"], {"type": "raw", "raw": ",".join(map(str, raw))})

    def test_learning_one_of_anothers_codes_takes_it_away_there(self):
        data = saved(Light={"code": LIGHT[4], "type": "rolling_code", "codes": LIGHT[1:5]}, On={"code": LIGHT[1]})
        self.assertEqual(codes.claim(data, "Fan - On"), [])
        self.assertEqual(data["Fan - Light"]["codes"], LIGHT[2:5])
        data = saved(Light={"code": LIGHT[1]}, On={"code": LIGHT[1]})
        self.assertEqual(codes.claim(data, "Fan - On"), ["Fan - Light"])


class Upgrading(unittest.TestCase):
    def broken(self, **extra):
        return {"type": "rolling_code", "base_id": FIXED >> 8, "delta": 15, "cycle": [1, 2], "code": 0xA5170F3D0, "bits": 36, "protocol": 1, "raw": FIXED_RAW, "device": "Fan", "command": "Light", **extra}

    def test_real_recordings_are_read(self):
        self.assertEqual(codes.decode(FIXED_RAW, 36), FIXED)
        self.assertEqual(codes.decode(OTHER_RAW, 36), 0xA5170B6EE)
        self.assertEqual(codes.decode(record(LIGHT[4], 32), 32), LIGHT[4])
        self.assertIsNone(codes.decode(record(LIGHT[4], 32), 36))
        self.assertIsNone(codes.decode(FIXED_RAW.replace("897,311", "600,600"), 36))

    def test_a_replaced_code_is_read_back_from_the_recording(self):
        data = {"Fan - Light": self.broken()}
        self.assertEqual(codes.upgrade(data), [{"key": "Fan - Light", "old": 0xA5170F3D0, "new": FIXED}])
        self.assertEqual(data["Fan - Light"], {"type": "code", "code": FIXED, "bits": 36, "protocol": 1, "raw": FIXED_RAW, "device": "Fan", "command": "Light", "guess": True})
        self.assertEqual(codes.next_code(data["Fan - Light"]), FIXED)
        self.assertEqual(data[codes.DEVICES_KEY], ["Fan"])

    def test_a_code_that_cannot_be_checked_is_marked(self):
        data = {"Fan - Light": self.broken(raw="400,-400")}
        self.assertEqual(codes.upgrade(data), [])
        self.assertTrue(data["Fan - Light"]["unsure"])
        self.assertEqual(data["Fan - Light"]["code"], 0xA5170F3D0)

    def test_old_formats(self):
        data = {"Garage": "350,1050,350", "TV - Power": {"code": "5592405", "bits": 24}, codes.DEVICES_KEY: ["Empty"]}
        self.assertEqual(codes.upgrade(data), [])
        self.assertEqual(data["Garage"], {"type": "raw", "raw": "350,1050,350", "device": "Learned Remotes", "command": "Garage"})
        self.assertEqual((data["TV - Power"]["code"], data["TV - Power"]["device"], data["TV - Power"]["command"]), (5592405, "TV", "Power"))
        self.assertEqual(data[codes.DEVICES_KEY], ["Empty", "Learned Remotes", "TV"])


class Finding(unittest.TestCase):
    def test_by_name(self):
        data = {"Fan - On": {"device": "Fan", "command": "On"}, "Light - On": {"device": "Light", "command": "On"}, "Light - Dim up": {"device": "Light", "command": "Dim up"}}
        self.assertEqual(codes.find(data, "Light - On"), ["Light - On"])
        self.assertEqual(codes.find(data, "light - on"), ["Light - On"])
        self.assertEqual(codes.find(data, "dim_up"), ["Light - Dim up"])
        # 3.8.7 took the first one: "On" for the light switched the fan on.
        self.assertEqual(codes.find(data, "On"), ["Fan - On", "Light - On"])
        self.assertEqual(codes.find(data, "On", "Light"), ["Light - On"])
        self.assertEqual(codes.find(data, "Off"), [])


if __name__ == "__main__":
    unittest.main()
