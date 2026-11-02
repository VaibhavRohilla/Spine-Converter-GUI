# PyInstaller onedir macOS application. Qt's own hook collects WebEngine helpers,
# Qt frameworks and resources; package data adds B4 viewer and backend policy files.
from PyInstaller.utils.hooks import collect_all

qt_datas = []
qt_binaries = []
qt_hiddenimports = []
for qt_module in (
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtWebChannel",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
):
    module_datas, module_binaries, module_hiddenimports = collect_all(qt_module)
    qt_datas += module_datas
    qt_binaries += module_binaries
    qt_hiddenimports += module_hiddenimports

a = Analysis(
    ["packaging/desktop_entry.py"],
    pathex=["src"],
    binaries=qt_binaries,
    datas=qt_datas + [
        ("src/fnx_spine_forge/viewer/web", "fnx_spine_forge/viewer/web"),
        ("src/fnx_spine_forge/viewer/runtime_manifest.json", "fnx_spine_forge/viewer"),
        ("src/fnx_spine_forge/viewer/trusted_binary.json", "fnx_spine_forge/viewer"),
        ("src/fnx_spine_forge/conversion/qualification_evidence.json", "fnx_spine_forge/conversion"),
    ],
    hiddenimports=qt_hiddenimports + ["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets"],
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
        "CFBundleShortVersionString": "0.2.0",
        "CFBundleVersion": "0.2.0",
        "NSHighResolutionCapable": True,
        "NSAppTransportSecurity": {"NSAllowsArbitraryLoads": False},
    },
)
