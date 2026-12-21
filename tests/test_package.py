"""Exercise the release archive exactly as a user would install it."""

import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from tools import package


class Package(unittest.TestCase):
    def test_install_and_run(self):
        with tempfile.TemporaryDirectory() as sandbox:
            root = Path(sandbox)
            first, digest = package.build(root / "first")
            second, _ = package.build(root / "second")
            self.assertEqual(first.read_bytes(), second.read_bytes())
            self.assertEqual(hashlib.sha256(first.read_bytes()).hexdigest(), digest)
            self.assertEqual(first.with_suffix(".zip.sha256").read_bytes(),
                             f"{digest}  {first.name}\n".encode())
            with ZipFile(first) as archive:
                self.assertIsNone(archive.testzip())
                self.assertCountEqual(archive.namelist(), [
                    "hephaestus/SKILL.md", "hephaestus/LICENSE", "hephaestus/agents/openai.yaml",
                    "hephaestus/references/analysis.md", "hephaestus/references/artifacts.md",
                    "hephaestus/references/optimization.md", "hephaestus/references/task-artifacts.md",
                    "hephaestus/scripts/artifacts.py", "hephaestus/scripts/hotspots.py",
                ])
                archive.extractall(root / ".agents" / "skills")
            skill = root / ".agents" / "skills" / "hephaestus"
            self.assertEqual((skill / "LICENSE").read_bytes(), (package.ROOT / "LICENSE").read_bytes())
            project = root / "empty project"
            project.mkdir()
            for script in ("artifacts.py", "hotspots.py"):
                subprocess.run([sys.executable, "-B", str(skill / "scripts" / script), "--help"],
                               check=True, cwd=project, capture_output=True)
            self.assertFalse(list(project.iterdir()))

    def test_missing_reference_fails_validation(self):
        data = package.sources()
        data["SKILL.md"] += b"\n[removed](references/removed.md)\n"
        with self.assertRaisesRegex(ValueError, "removed.md"):
            package.validate(data)

    def test_inconsistent_identity_fails_validation(self):
        data = package.sources()
        data["SKILL.md"] = data["SKILL.md"].replace(b"name: hephaestus", b"name: test")
        with self.assertRaises(ValueError):
            package.validate(data)

    def test_release_version_is_documented(self):
        version = package.validate(package.sources())
        changes = (package.ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"## v{version}", changes)


if __name__ == "__main__":
    unittest.main()
