#!/usr/bin/env python3
"""Validate the immutable community catalog without third-party dependencies."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

REPOSITORY = "Luy0327/xiaole-sq"
SELF_COMMIT_PLACEHOLDER = "{SELF_COMMIT}"
KIND_DIRECTORIES = {
    "system_prompt": "prompts",
    "skill": "skills",
    "mcp": "mcp",
    "character": "characters",
    "plugin": "plugins",
    "module": "modules",
}
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
SEMVER_PATTERN = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z.-]+))?(?:\+([0-9A-Za-z.-]+))?$"
)
SHA256_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")
COMMIT_PATTERN = re.compile(r"^[0-9a-fA-F]{40}$")
PACKAGE_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+$")
MODULE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
ROOT_MANAGERS = {"magisk", "kernelsu", "apatch"}
HIGH_RISK_PERMISSIONS = {
    "android.permission.ACCESS_BACKGROUND_LOCATION",
    "android.permission.ACCESS_FINE_LOCATION",
    "android.permission.MANAGE_EXTERNAL_STORAGE",
    "android.permission.READ_CALL_LOG",
    "android.permission.READ_CONTACTS",
    "android.permission.READ_PHONE_STATE",
    "android.permission.READ_SMS",
    "android.permission.RECORD_AUDIO",
    "android.permission.REQUEST_INSTALL_PACKAGES",
    "android.permission.SEND_SMS",
    "android.permission.SYSTEM_ALERT_WINDOW",
    "android.permission.WRITE_CONTACTS",
}


def semver_key(value: str) -> tuple[int, int, int, int, str]:
    match = SEMVER_PATTERN.fullmatch(value)
    if not match:
        raise ValueError(f"invalid SemVer: {value}")
    major, minor, patch, prerelease, _build = match.groups()
    return int(major), int(minor), int(patch), 0 if prerelease else 1, prerelease or ""


def safe_repo_path(root: Path, item_dir: Path, raw: str) -> Path:
    relative = PurePosixPath(raw)
    if relative.is_absolute() or not relative.parts or any(part in {".", ".."} for part in relative.parts):
        raise ValueError("path must be a safe relative path")
    resolved = (item_dir / Path(*relative.parts)).resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError("path escapes repository root")
    return resolved


def validate_manifest(root: Path, item_dir: Path, manifest: object) -> list[str]:
    issues: list[str] = []
    if not isinstance(manifest, dict):
        return ["manifest must be a JSON object"]

    kind = manifest.get("kind")
    item_id = manifest.get("id")
    label = f"{kind}/{item_id}"
    if manifest.get("schema") != "xiaole.community.item.v1":
        issues.append(f"{label}: schema must be xiaole.community.item.v1")
    if kind not in KIND_DIRECTORIES:
        issues.append(f"{label}: unsupported kind")
    if not isinstance(item_id, str) or not ID_PATTERN.fullmatch(item_id):
        issues.append(f"{label}: id must use lowercase letters, digits, hyphens, or underscores")
    if kind in KIND_DIRECTORIES and item_dir.parent.name != KIND_DIRECTORIES[kind]:
        issues.append(f"{label}: directory does not match kind")
    if isinstance(item_id, str) and item_dir.name != item_id:
        issues.append(f"{label}: directory name must equal id")

    title = manifest.get("title")
    summary = manifest.get("summary")
    if not isinstance(title, str) or not title.strip() or len(title) > 80:
        issues.append(f"{label}: title must contain 1 to 80 characters")
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 240:
        issues.append(f"{label}: summary must contain 1 to 240 characters")
    if not isinstance(manifest.get("version"), str) or not SEMVER_PATTERN.fullmatch(manifest["version"]):
        issues.append(f"{label}: version must use SemVer")

    author = manifest.get("author")
    if not isinstance(author, dict) or not isinstance(author.get("name"), str) or not author["name"].strip():
        issues.append(f"{label}: author.name is required")
    elif author.get("url") is not None:
        author_url = urlparse(str(author["url"]))
        if author_url.scheme != "https" or not author_url.hostname or author_url.username:
            issues.append(f"{label}: author.url must be HTTPS")

    licenses = read_json(root / "catalog/licenses.json", {})
    license_id = manifest.get("license")
    license_file = licenses.get(license_id) if isinstance(licenses, dict) else None
    if not isinstance(license_file, str):
        issues.append(f"{label}: license is not registered in catalog/licenses.json")
    else:
        try:
            if not safe_repo_path(root, root, license_file).is_file():
                issues.append(f"{label}: registered license file is missing")
        except ValueError as error:
            issues.append(f"{label}: invalid license path: {error}")

    compatibility = manifest.get("compatibility", {})
    if not isinstance(compatibility, dict):
        issues.append(f"{label}: compatibility must be an object")
    elif compatibility.get("android_min_sdk") is not None and compatibility["android_min_sdk"] < 33:
        issues.append(f"{label}: android_min_sdk must be at least 33")

    source = manifest.get("source")
    if not isinstance(source, dict) or not isinstance(source.get("repository"), str) or "/" not in source["repository"]:
        issues.append(f"{label}: source.repository must be owner/repository")
    elif not isinstance(source.get("commit"), str) or (
        source["commit"] != SELF_COMMIT_PLACEHOLDER and not COMMIT_PATTERN.fullmatch(source["commit"])
    ):
        issues.append(f"{label}: source.commit must be a full 40-character commit SHA")

    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        issues.append(f"{label}: at least one artifact is required")
        artifacts = []
    for index, artifact in enumerate(artifacts):
        prefix = f"{label}: artifacts[{index}]"
        if not isinstance(artifact, dict):
            issues.append(f"{prefix} must be an object")
            continue
        parsed_url = urlparse(str(artifact.get("url", "")))
        if parsed_url.scheme != "https" or not parsed_url.hostname or parsed_url.username:
            issues.append(f"{prefix}.url must be a credential-free HTTPS URL")
        if re.search(r"/(?:latest|main|master)(?:/|$)", parsed_url.path, re.IGNORECASE):
            issues.append(f"{prefix}.url must point to a fixed release, not a moving ref")
        # 本仓库内容可引用自仓库固定提交的 raw 直链；不再要求必须是 Release 资产
        if parsed_url.hostname == "raw.githubusercontent.com":
            parts = [part for part in parsed_url.path.split("/") if part]
            if len(parts) < 4 or parts[0] != REPOSITORY.split("/")[0] or parts[1] != REPOSITORY.split("/")[1]:
                issues.append(f"{prefix}.url must point to {REPOSITORY}")
            elif parts[2] != SELF_COMMIT_PLACEHOLDER and not COMMIT_PATTERN.fullmatch(parts[2]):
                issues.append(f"{prefix}.url must pin a full commit on {REPOSITORY}")
        if not isinstance(artifact.get("size"), int) or artifact["size"] <= 0:
            issues.append(f"{prefix}.size must be a positive integer")
        if not isinstance(artifact.get("sha256"), str) or not SHA256_PATTERN.fullmatch(artifact["sha256"]):
            issues.append(f"{prefix}.sha256 must contain 64 hexadecimal characters")
        if not isinstance(artifact.get("media_type"), str) or not artifact["media_type"].strip():
            issues.append(f"{prefix}.media_type is required")
        if artifact.get("path") is not None:
            if not isinstance(artifact["path"], str):
                issues.append(f"{prefix}.path must be a relative path")
            else:
                try:
                    local_file = safe_repo_path(root, item_dir, artifact["path"])
                    if not local_file.is_file():
                        issues.append(f"{prefix}.path does not exist")
                    elif local_file.stat().st_size != artifact.get("size"):
                        issues.append(f"{prefix}.path size does not match")
                    elif hashlib.sha256(local_file.read_bytes()).hexdigest() != str(artifact.get("sha256", "")).lower():
                        issues.append(f"{prefix}.path SHA-256 does not match")
                except (OSError, ValueError) as error:
                    issues.append(f"{prefix}.path is unsafe: {error}")

    content = manifest.get("content")
    if not isinstance(content, dict):
        issues.append(f"{label}: content must be an object")
        content = {}
    if kind == "mcp":
        transport = content.get("transport")
        tool_scope = content.get("tool_scope")
        if transport in {"http", "sse"}:
            endpoint = urlparse(str(content.get("url", "")))
            if endpoint.scheme != "https" or not endpoint.hostname or endpoint.username:
                issues.append(f"{label}: remote MCP url must be credential-free HTTPS")
        elif transport == "stdio":
            if not isinstance(content.get("command"), str) or not content["command"].strip():
                issues.append(f"{label}: stdio command is required")
        else:
            issues.append(f"{label}: MCP transport must be http, sse, or stdio")
        if not isinstance(tool_scope, list) or not tool_scope or any(
            not isinstance(name, str) or not name.strip() or name == "*" for name in tool_scope
        ):
            issues.append(f"{label}: tool_scope must list specific tools and cannot contain '*'")
        if "env" in content:
            issues.append(f"{label}: MCP manifests cannot contain environment secrets")

    if kind == "module":
        module_id = content.get("module_id")
        if not isinstance(module_id, str) or not MODULE_ID_PATTERN.fullmatch(module_id):
            issues.append(f"{label}: content.module_id must be a valid module.prop id")
        root_manager = content.get("root_manager")
        if root_manager is not None and root_manager not in ROOT_MANAGERS:
            issues.append(f"{label}: content.root_manager must be magisk, kernelsu, or apatch")
        for index, artifact in enumerate(manifest.get("artifacts", [])):
            if isinstance(artifact, dict) and artifact.get("media_type") != "application/zip":
                issues.append(f"{label}: artifacts[{index}].media_type must be application/zip")

    if kind == "plugin":
        for index, artifact in enumerate(manifest.get("artifacts", [])):
            if isinstance(artifact, dict) and artifact.get("media_type") != "application/zip":
                issues.append(f"{label}: artifacts[{index}].media_type must be application/zip")

    return issues


def read_json(path: Path, fallback: object = None) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return fallback


def compare_base_versions(root: Path, base_ref: str) -> list[str]:
    issues: list[str] = []
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "ls-tree", "-r", "--name-only", base_ref],
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return [f"unable to inspect base ref {base_ref!r}"]
    old_paths = [path for path in result.stdout.splitlines() if path.endswith("/manifest.json")]
    for raw_path in old_paths:
        old_data = subprocess.run(
            ["git", "-C", str(root), "show", f"{base_ref}:{raw_path}"],
            check=False,
            capture_output=True,
        )
        if old_data.returncode:
            continue
        current_path = root / raw_path
        if not current_path.is_file():
            continue
        old_manifest = read_json_bytes(old_data.stdout)
        new_manifest = read_json(current_path)
        if not isinstance(old_manifest, dict) or not isinstance(new_manifest, dict):
            continue
        if (old_manifest.get("kind"), old_manifest.get("id")) != (new_manifest.get("kind"), new_manifest.get("id")):
            continue
        try:
            old_version = semver_key(str(old_manifest.get("version", "")))
            new_version = semver_key(str(new_manifest.get("version", "")))
        except ValueError:
            continue
        if new_version < old_version:
            issues.append(f"{raw_path}: version cannot move backward")
        if new_version == old_version and old_data.stdout != current_path.read_bytes():
            issues.append(f"{raw_path}: published version cannot be overwritten; increment version")
    return issues


def read_json_bytes(raw: bytes) -> object:
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def validate_catalog(root: Path, base_ref: str | None = None) -> list[str]:
    issues: list[str] = []
    seen_ids: set[tuple[str, str]] = set()
    for kind, directory_name in KIND_DIRECTORIES.items():
        directory = root / directory_name
        if not directory.exists():
            continue
        if not directory.is_dir():
            issues.append(f"{directory_name}: expected a directory")
            continue
        for item_dir in sorted(directory.iterdir()):
            if not item_dir.is_dir() or item_dir.name.startswith("."):
                continue
            manifest_path = item_dir / "manifest.json"
            manifest = read_json(manifest_path)
            if manifest is None:
                issues.append(f"{manifest_path.relative_to(root)}: missing or invalid JSON")
                continue
            issues.extend(validate_manifest(root, item_dir, manifest))
            if isinstance(manifest, dict):
                key = (kind, str(manifest.get("id", "")))
                if key in seen_ids:
                    issues.append(f"duplicate item id: {kind}/{key[1]}")
                seen_ids.add(key)
    if base_ref:
        issues.extend(compare_base_versions(root, base_ref))
    return issues


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--base-ref")
    args = parser.parse_args()
    issues = validate_catalog(args.root.resolve(), args.base_ref)
    if issues:
        print("Catalog validation failed:")
        for issue in issues:
            print(f"- {issue}")
        return 1
    print("Catalog validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
