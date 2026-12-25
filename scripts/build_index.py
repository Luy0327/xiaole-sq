#!/usr/bin/env python3
"""Build the immutable APP catalog index from validated manifests."""

from __future__ import annotations

import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from validate_catalog import KIND_DIRECTORIES, REPOSITORY, validate_catalog

SELF_COMMIT_PLACEHOLDER = "{SELF_COMMIT}"


def build_index(root: Path, commit: str) -> dict[str, object]:
    issues = validate_catalog(root)
    if issues:
        raise ValueError("catalog validation failed: " + "; ".join(issues))
    items: list[dict[str, object]] = []
    for kind, directory_name in KIND_DIRECTORIES.items():
        directory = root / directory_name
        if not directory.is_dir():
            continue
        for item_dir in sorted(directory.iterdir()):
            path = item_dir / "manifest.json"
            if item_dir.is_dir() and path.is_file():
                manifest = json.loads(path.read_text(encoding="utf-8"))
                items.append(pin_artifacts(manifest, commit))
    items.sort(key=lambda item: (str(item["kind"]), str(item["id"]), str(item["version"])))
    return {
        "schema": "xiaole.community.index.v1",
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "repository": REPOSITORY,
        "commit": commit,
        "items": items,
    }


def pin_artifacts(manifest: dict[str, object], commit: str) -> dict[str, object]:
    """Pin self-hosted artifact URLs and self-sourced commits to the index commit."""
    artifacts = manifest.get("artifacts")
    if isinstance(artifacts, list):
        for artifact in artifacts:
            if not isinstance(artifact, dict):
                continue
            url = artifact.get("url")
            if isinstance(url, str):
                artifact["url"] = url.replace(SELF_COMMIT_PLACEHOLDER, commit)
    source = manifest.get("source")
    if isinstance(source, dict) and source.get("commit") == SELF_COMMIT_PLACEHOLDER:
        source["commit"] = commit
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--commit", default=None)
    parser.add_argument("--output", type=Path, default=Path("catalog/index.json"))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    commit = args.commit
    if commit is None:
        commit = subprocess.run(
            ["git", "-C", str(args.root), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    if len(commit) != 40 or any(character not in "0123456789abcdefABCDEF" for character in commit):
        parser.error("--commit must be a full 40-character SHA")
    output = args.output if args.output.is_absolute() else args.root / args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = build_index(args.root.resolve(), commit.lower())
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {output} with {len(payload['items'])} items at {payload['commit']}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
