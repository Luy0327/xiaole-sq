from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from build_index import build_index
from validate_catalog import KIND_DIRECTORIES, validate_catalog, validate_manifest

KINDS = tuple(KIND_DIRECTORIES)
COMMIT = "a" * 40


class CatalogValidationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        (self.root / "catalog").mkdir()
        (self.root / "licenses").mkdir()
        (self.root / "catalog/licenses.json").write_text(
            json.dumps({"MIT": "licenses/MIT.txt"}), encoding="utf-8"
        )
        (self.root / "licenses/MIT.txt").write_text("MIT License\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_valid_manifest_for_every_community_kind(self) -> None:
        for kind in KINDS:
            with self.subTest(kind=kind):
                item_dir = self.root / KIND_DIRECTORIES[kind] / f"sample-{kind}"
                item_dir.mkdir(parents=True)
                manifest = valid_manifest(kind, f"sample-{kind}")
                issues = validate_manifest(self.root, item_dir, manifest)
                self.assertEqual([], issues)

    def test_all_kind_invalid_samples_are_rejected(self) -> None:
        cases = {
            "system_prompt": lambda item: item["artifacts"][0].update({"sha256": "bad"}),
            "skill": lambda item: item.update({"version": "latest"}),
            "mcp": lambda item: item["content"].update({"url": "http://example.com/mcp"}),
            "character": lambda item: item.update({"license": "UNLICENSED"}),
            "plugin": lambda item: item["artifacts"][0].update({"media_type": "application/octet-stream"}),
        }
        for kind, mutate in cases.items():
            with self.subTest(kind=kind):
                item_dir = self.root / KIND_DIRECTORIES[kind] / f"invalid-{kind}"
                item_dir.mkdir(parents=True)
                manifest = valid_manifest(kind, f"invalid-{kind}")
                mutate(manifest)
                self.assertTrue(validate_manifest(self.root, item_dir, manifest))

    def test_duplicate_ids_are_rejected_within_a_kind(self) -> None:
        for folder in ("first", "second"):
            item_dir = self.root / "prompts" / folder
            item_dir.mkdir(parents=True)
            (item_dir / "manifest.json").write_text(
                json.dumps(valid_manifest("system_prompt", "same-id")), encoding="utf-8"
            )

        issues = validate_catalog(self.root)

        self.assertTrue(any("duplicate item id: system_prompt/same-id" in issue for issue in issues))

    def test_artifact_path_traversal_is_rejected(self) -> None:
        item_dir = self.root / "skills" / "path-test"
        item_dir.mkdir(parents=True)
        manifest = valid_manifest("skill", "path-test")
        manifest["artifacts"][0]["path"] = "../../outside.zip"

        issues = validate_manifest(self.root, item_dir, manifest)

        self.assertTrue(any("path is unsafe" in issue for issue in issues))

    def test_index_pins_repository_commit_and_contains_all_items(self) -> None:
        for kind in KINDS:
            item_dir = self.root / KIND_DIRECTORIES[kind] / f"item-{kind}"
            item_dir.mkdir(parents=True)
            (item_dir / "manifest.json").write_text(
                json.dumps(valid_manifest(kind, f"item-{kind}")), encoding="utf-8"
            )

        index = build_index(self.root, COMMIT)

        self.assertEqual("xiaole.community.index.v1", index["schema"])
        self.assertEqual("Luy0327/xiaole-sq", index["repository"])
        self.assertEqual(COMMIT, index["commit"])
        self.assertEqual(set(KINDS), {item["kind"] for item in index["items"]})

    def test_same_version_manifest_cannot_be_overwritten(self) -> None:
        item_dir = self.root / "prompts" / "sample-prompt"
        item_dir.mkdir(parents=True)
        manifest = valid_manifest("system_prompt", "sample-prompt")
        manifest_path = item_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "config", "user.name", "Catalog Test"], check=True)
        subprocess.run(["git", "-C", str(self.root), "config", "user.email", "catalog-test@example.invalid"], check=True)
        subprocess.run(["git", "-C", str(self.root), "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-qm", "initial"], check=True)
        base_ref = subprocess.run(
            ["git", "-C", str(self.root), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
        ).stdout.strip()
        manifest["summary"] = "Changed without a version bump"
        manifest_path.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")

        issues = validate_catalog(self.root, base_ref)

        self.assertTrue(any("published version cannot be overwritten" in issue for issue in issues))


def valid_manifest(kind: str, item_id: str) -> dict[str, object]:
    manifest: dict[str, object] = {
        "schema": "xiaole.community.item.v1",
        "id": item_id,
        "kind": kind,
        "title": f"Sample {kind}",
        "summary": "A test community item",
        "version": "1.0.0",
        "author": {"name": "Test author"},
        "license": "MIT",
        "tags": ["test"],
        "min_app_version": "3.1.1",
        "compatibility": {"android_min_sdk": 33, "agent_api": "v1"},
        "permissions": [],
        "content": {},
        "artifacts": [
            {
                "url": f"https://github.com/Luy0327/xiaole-sq/releases/download/v1.0.0/{item_id}.zip",
                "size": 1,
                "sha256": "a" * 64,
                "media_type": "application/zip",
            }
        ],
        "source": {"repository": "Luy0327/xiaole-sq", "commit": COMMIT},
    }
    if kind == "mcp":
        manifest["content"] = {
            "transport": "http",
            "url": "https://example.com/mcp",
            "tool_scope": ["lookup"],
        }
    if kind == "module":
        manifest["content"] = {"module_id": "sample_module", "root_manager": "magisk"}
    if kind == "plugin":
        manifest["content"] = {"skill_id": "sample-plugin"}
    return manifest


if __name__ == "__main__":
    unittest.main()
