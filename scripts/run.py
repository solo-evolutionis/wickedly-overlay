#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Wickedly Overlay.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="open the window of the app")
    args = parser.parse_args()

    from app.wicked_app.server import main

    main(port=args.port, open_window=args.open)
