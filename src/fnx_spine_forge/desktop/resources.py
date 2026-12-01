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
            bundled_resources = Path(frozen_root) / "fnx_spine_forge" / "viewer" / "web"
            if sys.platform == "darwin":
                app_resources = (
                    Path(sys.executable).resolve().parents[1]
                    / "Resources"
                    / "fnx_spine_forge"
                    / "viewer"
                    / "web"
                )
                candidates = (app_resources, bundled_resources)
            else:
                candidates = (bundled_resources,)
            candidate = next((path for path in candidates if path.is_dir()), candidates[0])
        else:
            candidate = Path(str(files("fnx_spine_forge.viewer").joinpath("web")))
        if not candidate.is_dir():
            raise FileNotFoundError("Packaged Spine Viewer resources are missing")
        return candidate
