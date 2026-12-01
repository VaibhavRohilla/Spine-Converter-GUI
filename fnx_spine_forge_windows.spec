"""PyInstaller onedir package for Windows x64."""

from pathlib import Path
import tomllib

root = Path(SPECPATH)
with (root / "pyproject.toml").open("rb") as project_file:
    application_version = tomllib.load(project_file)["project"]["version"]

viewer_web = root / "src" / "fnx_spine_forge" / "viewer" / "web"
viewer_data = [
    (str(path), "fnx_spine_forge/viewer/web")
    for path in viewer_web.rglob("*")
    if path.is_file() and path.suffix != ".map"
]

a = Analysis(
    [str(root / "packaging" / "desktop_entry.py")],
    pathex=[str(root / "src")],
    binaries=[],
    datas=[
        *viewer_data,
        (
            str(root / "src" / "fnx_spine_forge" / "viewer" / "runtime_manifest.json"),
            "fnx_spine_forge/viewer",
        ),
        (
            str(root / "src" / "fnx_spine_forge" / "viewer" / "trusted_binary.json"),
            "fnx_spine_forge/viewer",
        ),
        (
            str(
                root
                / "src"
                / "fnx_spine_forge"
                / "conversion"
                / "qualification_evidence.json"
            ),
            "fnx_spine_forge/conversion",
        ),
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
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="FNX Spine Forge",
)
