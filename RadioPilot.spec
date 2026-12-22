from pathlib import Path
import importlib.util
import os

dll = Path(os.environ.get("SIMCONNECT_DLL") or "SimConnect.dll")
if not dll.is_file():
    package = Path(importlib.util.find_spec("SimConnect").origin).parent
    dll = next(package.rglob("SimConnect.dll"))
a = Analysis(["radio_pilot.py"], pathex=[],
    binaries=[(str(dll.resolve()), ".")], datas=[("web", "web")],
    hiddenimports=["pystray._win32","aiohttp.web"], hookspath=[], excludes=[])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="RadioPilot", console=False,
          debug=False, upx=False, icon="web/icon512.png")
