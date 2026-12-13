"""A simulated transceiver on a pseudo serial port (Linux), and what version 3.8.7 left saved. All codes are made up."""

import asyncio
import binascii
import json
import os


class Esp32:
    """Speaks the firmware's side of the serial line, on whichever of its three ports was used last."""

    def __init__(self, version="3.8.7"):
        self.version, self.sent, self.damage = version, [], 0
        self.config = {"freq": 433.92, "mod": 2, "bw": 650.0, "pa": 10, "min_rssi": -75, "min_repeats": 1, "rx_mode": 1}
        self.ports, self.buffers = [], {}
        for _ in range(3):
            master, slave = os.openpty()
            self.ports.append(os.ttyname(slave))
            os.close(slave)
            os.set_blocking(master, False)
            self.buffers[master] = b""
        self.master = master

    async def run(self):
        while True:
            for master in self.buffers:
                try:
                    self.buffers[master] += os.read(master, 65536)
                except OSError:  # nothing written, or the port is not open
                    continue
                *lines, self.buffers[master] = self.buffers[master].split(b"\n")
                for line in filter(None, lines):
                    self.master = master
                    self.line(line)
            await asyncio.sleep(0.005)

    def say(self, **event):
        os.write(self.master, json.dumps(event, separators=(",", ":")).encode() + b"\r\n")

    def line(self, line):
        body, _, crc = line.rpartition(b"*")
        assert int(crc, 16) == binascii.crc_hqx(body, 0xFFFF), line
        cmd = json.loads(body)
        status = {"version": self.version, "chip_detected": True, **self.config, "radio_state": 13}
        if cmd["cmd"] == "get_status":
            self.say(event="status", **status)
        elif cmd["cmd"] == "set_config":
            self.config.update({k: v for k, v in cmd.items() if k != "cmd"})
            self.say(event="config_updated", status="ok", **self.config)
        elif cmd["cmd"] in ("tx_code", "tx_raw"):
            if self.damage:
                self.damage -= 1
                self.say(event="error", message="bad_checksum")
            else:
                self.sent.append({**cmd, "at": asyncio.get_running_loop().time()})
                self.say(event="tx_complete", status="ok")

    def hear(self, code, bits=32, protocol=1, pulse=260, rssi=-40):
        """A remote is heard."""
        self.say(event="rx_code", code=code, bits=bits, protocol=protocol, pulse_length=pulse, rssi=rssi, freq=433.92, raw=recording(code, bits, pulse))


def recording(code, bits, pulse):
    out = [pulse * 31]
    for i in range(bits - 1, -1, -1):
        out += [pulse * 3, pulse] if code >> i & 1 else [pulse, pulse * 3]
    return ",".join(map(str, out))


def changing(n, base, total):
    """Press n of a button of a remote that changes its code on every press."""
    c = n % 8
    return base << 8 | c << 4 | (total ^ c)


def old_store():
    """What 3.8.7 saved, after its bug changed some codes."""
    def button(device, command, code, learned, bits, pulse, kind="rolling_code"):
        return {"type": kind, "code": code, "bits": bits, "protocol": 1, "pulse_length": pulse, "raw": recording(learned, bits, pulse), "device": device, "command": command, "repeats": 8}
    return {
        "Fan - Light": button("Fan", "Light", 0x5A3C4F16, 0x5A3C4F43, 32, 260),
        "Fan - Power": button("Fan", "Power", 0x5A3C45D0, 0x5A3C45D0, 32, 260),
        "Desk - On": button("Desk", "On", 0xA5170F3B2, 0xA5170F3A3, 36, 300),
        "Desk - Off": button("Desk", "Off", 0xA5170B6EE, 0xA5170B6EE, 36, 300),
        "Gate - On": button("Gate", "On", 1234567, 1234567, 24, 350, "code"),
        "Gate - Old": {"type": "rolling_code", "code": 0x6A3C4F43, "bits": 32, "protocol": 1, "pulse_length": 260, "raw": "", "device": "Gate", "command": "Old"},
        "Blind - Up": {"type": "raw", "raw": "9000," + ",".join(["500", "1500"] * 20), "device": "Blind", "command": "Up"},
        "__devices__": ["Fan", "Desk", "Gate", "Blind", "Empty"],
    }
