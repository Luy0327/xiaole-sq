#!/usr/bin/env python3
"""Inspect APK package metadata using Android's apkanalyzer CLI."""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path


def inspect(apk: Path, apkanalyzer: str = "apkanalyzer") -> dict[str, object]:
    if not apk.is_file():
        raise FileNotFoundError(apk)

    def run(*arguments: str) -> str:
        result = subprocess.run(
            [apkanalyzer, "manifest", *arguments, str(apk)],
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()

    raw_permissions = run("permissions")
    return {
        "package_name": run("application-id"),
        "version_code": int(run("version-code")),
        "version_name": run("version-name"),
        "permissions": sorted({line.strip() for line in raw_permissions.splitlines() if line.strip()}),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("apk", type=Path)
    parser.add_argument("--apkanalyzer", default="apkanalyzer")
    args = parser.parse_args()
    try:
        print(inspect(args.apk, args.apkanalyzer))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"APK inspection failed: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
