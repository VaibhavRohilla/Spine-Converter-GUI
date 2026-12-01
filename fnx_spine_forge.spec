# PyInstaller's maintained PySide6 hooks collect imported Qt modules and the
# WebEngine helper/process resources. Add only application-owned data here.
import tomllib
from pathlib import Path

with (Path(__file__).parent / "pyproject.toml").open("rb") as project_file:
    application_version = tomllib.load(project_file)["project"]["version"]

a = Analysis(
    ["packaging/desktop_entry.py"],
    pathex=["src"],
    binaries=[],
    datas=[
        ("src/fnx_spine_forge/viewer/web", "fnx_spine_forge/viewer/web"),
        ("src/fnx_spine_forge/viewer/runtime_manifest.json", "fnx_spine_forge/viewer"),
        ("src/fnx_spine_forge/viewer/trusted_binary.json", "fnx_spine_forge/viewer"),
        ("src/fnx_spine_forge/conversion/qualification_evidence.json", "fnx_spine_forge/conversion"),
    ],
    hiddenimports=["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="FNX Spine Forge",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch="arm64",
    codesign_identity=None,
    entitlements_file="packaging/macos.entitlements",
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="FNX Spine Forge",
)
app = BUNDLE(
    coll,
    name="FNX Spine Forge.app",
    icon=None,
    bundle_identifier="com.fnx.spineforge",
    info_plist={
        "CFBundleName": "FNX Spine Forge",
        "CFBundleDisplayName": "FNX Spine Forge",
        "CFBundleShortVersionString": application_version,
        "CFBundleVersion": application_version,
        "NSHighResolutionCapable": True,
        "NSAppTransportSecurity": {"NSAllowsArbitraryLoads": False},
    },
)
