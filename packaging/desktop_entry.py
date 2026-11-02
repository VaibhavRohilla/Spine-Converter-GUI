"""PyInstaller entry point that preserves the application package context."""

import os

if os.environ.get("FNX_RELEASE_ACCEPTANCE") == "1":
    from fnx_spine_forge.desktop.acceptance import main
else:
    from fnx_spine_forge.desktop.app import main

raise SystemExit(main())
