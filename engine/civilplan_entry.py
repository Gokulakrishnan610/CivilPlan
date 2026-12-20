"""Entry point for the frozen engine inside the desktop app (PyInstaller)."""

from civilplan_engine.api.server import main

if __name__ == "__main__":
    main()
