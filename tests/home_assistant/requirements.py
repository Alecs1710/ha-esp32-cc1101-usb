"""Print the packages of the built-in parts that Home Assistant's own service checks import.

A real Home Assistant has them all. A bare pip install does not, and older versions then fail on a panel's
websocket call (first mutagen, then haffmpeg, ...).
"""
import json
import pathlib
import re

import homeassistant

root = pathlib.Path(homeassistant.__path__[0])
source = (root / "helpers" / "service.py").read_text(encoding="utf-8")
todo = set()
for block in re.findall(r"from homeassistant\.components import \(([^)]*)\)", source):
    todo |= {name.strip() for name in block.replace("#", "\n#").splitlines() if name.strip() and not name.strip().startswith("#")}
todo = {name.rstrip(",").split(" as ")[0].strip() for name in todo}
seen, requirements = set(), set()
while todo:
    name = todo.pop()
    manifest = root / "components" / name / "manifest.json"
    if name in seen or not manifest.exists():
        continue
    seen.add(name)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    requirements |= set(data.get("requirements", []))
    todo |= set(data.get("dependencies", []))
print("\n".join(sorted(requirements)))
