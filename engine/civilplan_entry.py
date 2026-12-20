# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Entry point for the frozen engine inside the desktop app (PyInstaller)."""

from civilplan_engine.api.server import main

if __name__ == "__main__":
    main()
