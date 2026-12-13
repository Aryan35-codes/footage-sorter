# PyInstaller build recipe for the one-click app.  Run:  pyinstaller --noconfirm --clean packaging/footage_sorter.spec
# (after: python packaging/fetch_tools.py)
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH).parent
PKG = ROOT / "packaging"
RES = PKG / "build_resources"
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT / "footage_sorter" / "__init__.py").read_text()).group(1)
MAC = sys.platform == "darwin"
WIN = sys.platform == "win32"

datas = [(str(ROOT / "models" / "face_detection_yunet.onnx"), "models")]
binaries = []
for p in sorted((RES / "models").glob("*.onnx")):
    datas.append((str(p), "models"))
tools = RES / "tools"
if tools.is_dir():
    for p in sorted(tools.rglob("*")):
        if not p.is_file():
            continue
        dest = str(Path("tools") / p.relative_to(tools).parent)
        if p.name in ("ffmpeg", "ffprobe", "ffmpeg.exe", "ffprobe.exe"):
            binaries.append((str(p), dest))
        else:
            datas.append((str(p), dest))

binaries += collect_dynamic_libs("onnxruntime")
datas += collect_data_files("onnxruntime")
hiddenimports = ["PIL._tkinter_finder", "pillow_heif", "xxhash"]

a = Analysis(
    [str(PKG / "app_main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["matplotlib", "scipy", "pandas", "pytest", "IPython", "notebook"],
    noarchive=False,
)
pyz = PYZ(a.pure)

icon = PKG / ("icon.ico" if WIN else "icon.icns")
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Footage Sorter" if MAC else "FootageSorter",
    console=False,
    icon=str(icon) if icon.exists() else None,
    codesign_identity=None,
    version=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="FootageSorter")

if MAC:
    app = BUNDLE(
        coll,
        name="Footage Sorter.app",
        icon=str(icon) if icon.exists() else None,
        bundle_identifier="com.vistaar.footagesorter",
        version=VERSION,
        info_plist={
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
            "NSRemovableVolumesUsageDescription": "Footage Sorter reads your footage from memory cards and external drives. Original files are never changed.",
            "NSDesktopFolderUsageDescription": "Footage Sorter reads footage you choose. Original files are never changed.",
            "NSDocumentsFolderUsageDescription": "Footage Sorter reads footage you choose. Original files are never changed.",
            "NSDownloadsFolderUsageDescription": "Footage Sorter reads footage you choose. Original files are never changed.",
            "NSNetworkVolumesUsageDescription": "Footage Sorter reads footage from network drives you choose.",
        },
    )
