#!/usr/bin/env python3
"""Print Style Controller parser capability diagnostics.

Run from project root:

    cd backend && uv run python ../scripts/check_style_parser_capabilities.py
    cd backend && uv run python ../scripts/check_style_parser_capabilities.py --strict

This script does not parse or upload any user book. It only checks optional
tools/packages used by the Style Controller.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.services.style_controller import style_parser_capabilities  # noqa: E402


def main() -> int:
    data = style_parser_capabilities()
    print(json.dumps(data, ensure_ascii=False, indent=2))

    quality = data.get("mobi_quality")
    if quality == "high":
        print("\nOK: MOBI/AZW3/EQU high-quality parsing is available.")
        return 0

    print("\nWARN: MOBI/AZW3/EQU currently uses fallback parsing.")
    print("Install Calibre or kindleunpack, then run this script again.")
    return 1 if "--strict" in sys.argv else 0


if __name__ == "__main__":
    raise SystemExit(main())
