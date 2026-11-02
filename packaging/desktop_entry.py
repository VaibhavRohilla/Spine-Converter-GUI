"""PyInstaller entry point that preserves the application package context."""

import sys

if "--qa-e2e" in sys.argv[1:]:
    from fnx_spine_forge.desktop.acceptance import main
else:
    from fnx_spine_forge.desktop.app import main

raise SystemExit(main())
