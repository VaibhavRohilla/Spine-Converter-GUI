"""Repair only the empty framework directory PyInstaller creates on macOS."""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: normalize_macos_bundle.py APP_BUNDLE")
    app = Path(sys.argv[1])
    framework = app / "Contents/Frameworks/PySide6/Qt/lib/QtWebEngineCore.framework"
    versions = framework / "Versions"
    expected_links = {
        framework / "QtWebEngineCore": "Versions/Current/QtWebEngineCore",
        framework / "Resources": "Versions/Current/Resources",
        framework / "Helpers": "Versions/Current/Helpers",
        versions / "Current": "A",
    }
    for link, target in expected_links.items():
        if not link.is_symlink() or link.readlink().as_posix() != target:
            raise SystemExit(f"Unexpected QtWebEngineCore framework link: {link}")

    # PyInstaller 6.16's Qt collector can leave this empty sibling while walking
    # the framework's Resources symlink. It is not part of the source framework
    # and invalidates strict validation of its enclosing signed code component.
    stray = versions / "Resources"
    if stray.exists():
        if not stray.is_dir() or any(stray.iterdir()):
            raise SystemExit(f"Unexpected non-empty framework path: {stray}")
        stray.rmdir()
    # QtWebEngine on macOS may try to create Versions/Resources at runtime.
    # A framework's Versions directory is sealed code, so keep it immutable and
    # prevent that empty, invalid sibling from appearing after signing.
    versions.chmod(0o555)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
