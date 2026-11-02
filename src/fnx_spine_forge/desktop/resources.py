"""Resolve application resources from the installed package or frozen bundle."""

from __future__ import annotations

import sys
from importlib.resources import files
from pathlib import Path
from typing import cast


class ApplicationResources:
    """Central typed paths for files shipped with the desktop application."""

    @staticmethod
    def viewer_web() -> Path:
        """Return the packaged B4 viewer directory for disk-backed WebEngine serving."""
        frozen_root = cast(str | None, getattr(sys, "_MEIPASS", None))
        if isinstance(frozen_root, str):
            macos_resources = (
                Path(sys.executable).resolve().parents[1]
                / "Resources"
                / "fnx_spine_forge"
                / "viewer"
                / "web"
            )
            framework_resources = (
                Path(frozen_root) / "fnx_spine_forge" / "viewer" / "web"
            )
            candidate = next(
                (path for path in (macos_resources, framework_resources) if path.is_dir()),
                macos_resources,
            )
        else:
            candidate = Path(str(files("fnx_spine_forge.viewer").joinpath("web")))
        if not candidate.is_dir():
            raise FileNotFoundError("Packaged Spine Viewer resources are missing")
        return candidate
