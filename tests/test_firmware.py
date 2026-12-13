"""The firmware that ships with the integration is the one it says it is."""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).parent.parent
INTEGRATION = ROOT / "custom_components" / "esp32_cc1101_usb"


class Firmware(unittest.TestCase):
    def test_the_offered_version_is_the_one_in_the_file(self):
        version = re.search(r'^FIRMWARE_VERSION = "(.+)"', (INTEGRATION / "const.py").read_text(encoding="utf-8"), re.M)[1]
        self.assertIn(b"\0" + version.encode() + b"\0", (INTEGRATION / "firmware.bin").read_bytes().replace(b'"', b"\0"))


if __name__ == "__main__":
    unittest.main()
