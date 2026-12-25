#!/usr/bin/env python3
"""Validate local package archives and plugin APK metadata."""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

from inspect_apk import inspect
from validate_catalog import KIND_DIRECTORIES, read_json, safe_repo_path

MAX_FILES = 2_000
MAX_PACKAGE_BYTES = 64 * 1024 * 1024


def validate_archive(path: Path) -> list[str]:
    issues: list[str] = []
    if not path.is_file() or path.stat().st_size > MAX_PACKAGE_BYTES:
        return [f"{path}: package is missing or exceeds {MAX_PACKAGE_BYTES} bytes"]
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_FILES:
                issues.append(f"{path}: package contains too many files")
            for entry in entries:
                name = Path(entry.filename)
                if name.is_absolute() or ".." in name.parts or "\\" in entry.filename:
                    issues.append(f"{path}: unsafe archive path {entry.filename!r}")
                    break
                unix_mode = entry.external_attr >> 16
                if unix_mode & 0o170000 == 0o120000:
                    issues.append(f"{path}: symbolic links are not accepted")
                    break
            if sum(entry.file_size for entry in entries) > MAX_PACKAGE_BYTES:
                issues.append(f"{path}: uncompressed package exceeds size limit")
    except (OSError, zipfile.BadZipFile) as error:
        issues.append(f"{path}: invalid ZIP package: {error}")
    return issues


def validate_module_zip(path: Path, manifest: dict[str, object]) -> list[str]:
    """Root 模块 ZIP 必须在包根带 module.prop，且 id 与清单一致。"""
    issues = validate_archive(path)
    if issues:
        return issues
    content = manifest.get("content")
    expected = content.get("module_id") if isinstance(content, dict) else None
    try:
        with zipfile.ZipFile(path) as archive:
            if "module.prop" not in archive.namelist():
                return [f"{path}: module.prop must be at the archive root"]
            raw = archive.read("module.prop").decode("utf-8", errors="replace")
    except (OSError, zipfile.BadZipFile) as error:
        return [f"{path}: invalid module package: {error}"]
    actual = None
    for line in raw.splitlines():
        line = line.strip()
        if line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() == "id":
            actual = value.strip()
            break
    if not actual or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", actual):
        return [f"{path}: module.prop id is missing or invalid"]
    if isinstance(expected, str) and actual != expected:
        return [f"{path}: module.prop id {actual!r} does not match manifest module_id {expected!r}"]
    return []


def validate_packages(root: Path, apkanalyzer: str = "apkanalyzer") -> list[str]:
    issues: list[str] = []
    for kind, directory_name in KIND_DIRECTORIES.items():
        directory = root / directory_name
        if not directory.is_dir():
            continue
        for item_dir in sorted(directory.iterdir()):
            manifest = read_json(item_dir / "manifest.json") if item_dir.is_dir() else None
            if not isinstance(manifest, dict):
                continue
            for artifact in manifest.get("artifacts", []):
                if not isinstance(artifact, dict) or not artifact.get("path"):
                    continue
                try:
                    path = safe_repo_path(root, item_dir, artifact["path"])
                except (TypeError, ValueError) as error:
                    issues.append(f"{kind}/{item_dir.name}: unsafe package path: {error}")
                    continue
                if kind == "module" and path.suffix.lower() == ".zip":
                    issues.extend(validate_module_zip(path, manifest))
                elif path.suffix.lower() == ".apk":
                    if kind != "plugin":
                        issues.append(f"{kind}/{item_dir.name}: APK artifacts are only allowed for plugins")
                        continue
                    try:
                        metadata = inspect(path, apkanalyzer)
                    except (OSError, ValueError, Exception) as error:
                        issues.append(f"plugin/{item_dir.name}: APK inspection failed: {error}")
                        continue
                    expected = {
                        "package_name": manifest.get("package_name"),
                        "version_code": manifest.get("apk_version_code"),
                        "version_name": manifest.get("apk_version_name"),
                    }
                    for field, value in expected.items():
                        if metadata[field] != value:
                            issues.append(f"plugin/{item_dir.name}: APK {field} does not match manifest")
                    declared = set(manifest.get("android_permissions", []))
                    actual = set(metadata["permissions"])
                    if declared != actual:
                        issues.append(f"plugin/{item_dir.name}: APK Android permissions do not match manifest")
                elif str(artifact.get("media_type", "")).startswith("text/"):
                    if not path.is_file() or path.stat().st_size == 0:
                        issues.append(f"{kind}/{item_dir.name}: text artifact is missing or empty")
                elif str(artifact.get("media_type", "")) == "application/json":
                    if not path.is_file() or path.stat().st_size == 0:
                        issues.append(f"{kind}/{item_dir.name}: json artifact is missing or empty")
                    else:
                        try:
                            json.loads(path.read_text(encoding="utf-8"))
                        except (OSError, json.JSONDecodeError):
                            issues.append(f"{kind}/{item_dir.name}: json artifact is invalid")
                else:
                    issues.extend(validate_archive(path))
    return issues


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--apkanalyzer", default="apkanalyzer")
    args = parser.parse_args()
    issues = validate_packages(args.root.resolve(), args.apkanalyzer)
    if issues:
        print("Package validation failed:")
        for issue in issues:
            print(f"- {issue}")
        return 1
    print("Package validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
