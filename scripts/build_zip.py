"""Build build/lego1-rgb-restore.zip for Decky's "Install plugin from ZIP" (developer mode).
Standard library only: python3 scripts/build_zip.py"""
import json, zipfile
from pathlib import Path

root = Path(__file__).resolve().parent.parent
files = ["plugin.json", "package.json", "main.py", "dist/index.js", "LICENSE", "README.md"]
missing = [f for f in files if not (root / f).is_file()]
if missing:
    raise SystemExit("missing: " + ", ".join(missing))
for f in ("plugin.json", "package.json"):
    json.loads((root / f).read_text(encoding="utf-8"))
if "__AUTHOR__" in (root / "plugin.json").read_text(encoding="utf-8"):
    raise SystemExit("set the author in plugin.json and package.json first")
version = json.loads((root / "package.json").read_text(encoding="utf-8"))["version"]
out = root / "build" / "lego1-rgb-restore.zip"
out.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for f in files:
        data = (root / f).read_bytes().replace(b"\r\n", b"\n")
        z.writestr("lego1-rgb-restore/" + f, data)
print(f"{out} (v{version})")
