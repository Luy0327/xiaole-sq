from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from validate_packages import validate_archive


class PackageValidationTest(unittest.TestCase):
    def test_valid_zip_package_is_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "sample.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("SKILL.md", "---\nname: Sample\n---\n")

            self.assertEqual([], validate_archive(archive_path))

    def test_zip_path_traversal_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "unsafe.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("../../outside.txt", "bad")

            issues = validate_archive(archive_path)

            self.assertTrue(any("unsafe archive path" in issue for issue in issues))


if __name__ == "__main__":
    unittest.main()
