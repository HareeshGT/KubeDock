#!/usr/bin/env python3
"""Fail closed when a resolved standalone-web dependency has no approved OSI license."""
from __future__ import annotations

import json
import sys
from pathlib import Path

# KubeDock's web runtime permits common permissive licenses plus Paramiko's
# LGPL-2.1 license. Proprietary, unknown, and unlicensed packages are rejected.
ALLOWED_MARKERS = (
    "mit",
    "bsd",
    "apache",
    "isc",
    "python software foundation",
    "psf",
    "gnu lesser general public license",
    "lgpl",
)


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: check_licenses.py <pip-licenses-json>", file=sys.stderr)
        return 2
    records = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    rejected = []
    for item in records:
        name = str(item.get("Name") or item.get("Package") or "unknown")
        license_name = str(item.get("License") or "").strip()
        normalized = license_name.casefold()
        if not license_name or not any(marker in normalized for marker in ALLOWED_MARKERS):
            rejected.append((name, license_name or "UNKNOWN"))
    if rejected:
        print("Unapproved or unknown dependency licenses:")
        for name, license_name in rejected:
            print(f"  - {name}: {license_name}")
        return 1
    print(f"License audit passed for {len(records)} installed packages.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
