"""The copy of ha-panel-kit is unchanged, and the panel uses that version. Change the kit in its own repository and copy
it again with its tools/sync.py."""

import hashlib
import json
import pathlib
import re
import unittest

PACKAGE = pathlib.Path(__file__).parents[1] / "custom_components" / "esp32_cc1101_usb"
KIT = PACKAGE / "frontend" / "kit"


class TestKit(unittest.TestCase):
    def test_copy(self):
        manifest = json.loads((KIT / "MANIFEST.json").read_text(encoding="utf-8"))
        for name, expected in manifest["files"].items():
            path = PACKAGE / name[3:] if name.startswith("py/") else KIT / name
            # Line endings are ignored: git may change them.
            found = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            self.assertEqual(found, expected, name)
        panel = (PACKAGE / "frontend" / "rf-remotes-panel.js").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"kit/js/index\.js\?v=([0-9.]+)", panel), [manifest["version"]])
