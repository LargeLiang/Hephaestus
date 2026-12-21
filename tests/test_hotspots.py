"""Black-box checks for the Git report. Every commit belongs to a temporary repo."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / "skills" / "hephaestus" / "scripts" / "hotspots.py"


@unittest.skipUnless(shutil.which("git"), "Git unavailable")
class Hotspots(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.base = Path(sandbox.name)
        self.repo = self.base / "示例 repo"
        self.repo.mkdir()
        self.git("init", "-q")

    def git(self, *args):
        return subprocess.check_output([
            "git", "-c", "user.name=Unit", "-c", "user.email=unit@example.invalid",
            "-c", "commit.gpgSign=false", "-c", "core.autocrlf=false",
            "-c", f"core.hooksPath={self.base / 'no-hooks'}", *args,
        ], cwd=self.repo)

    def commit(self, *names):
        for name in names:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("ab") as stream:
                stream.write(b"one line\n")
        self.git("add", "-A", "--", ".")
        self.git("commit", "-qm", "fixture")

    def report(self, *args, directory=None):
        return json.loads(subprocess.check_output(
            [sys.executable, "-B", str(TOOL), str(directory or self.repo), *args], cwd=self.base
        ))

    def test_empty_repo_then_bulk_import(self):
        self.assertEqual(self.report()["sampled_commits"], 0)
        self.commit("a", "b", "c")
        result = self.report()
        self.assertEqual(result["paths"], [])
        self.assertEqual(result["tracked_paths"], 3)
        self.assertEqual(result["sampled_commits"], 1)

    def test_scope_ignored_untracked_and_cochanges(self):
        (self.repo / ".gitignore").write_bytes(b"*.log\n")
        self.commit("src/中文.py", "src/a b.py", "other")
        self.commit("src/中文.py", "src/a b.py")
        self.commit("src/a b.py")
        self.commit("other")
        src = self.repo / "src"
        (src / "new.py").touch()
        (src / "ignored.log").touch()
        before = self.git("status", "--porcelain", "-z")
        result = self.report("--top", "1", directory=src)
        self.assertEqual(result["sampled_commits"], 3)
        self.assertEqual(result["tracked_paths"], 2)
        self.assertEqual(result["untracked_paths"], 1)
        self.assertEqual(result["paths"], [
            {"path": "a b.py", "commits": 3, "co_changed": "中文.py", "together": 2},
        ])
        self.assertEqual(self.report("--commits", "1", directory=src)["paths"], [])
        self.assertEqual(self.git("status", "--porcelain", "-z"), before)

    def test_deleted_paths_and_deterministic_ties(self):
        self.commit("b", "z", "a")
        self.commit("b", "z", "a")
        (self.repo / "z").unlink()
        self.commit("other")
        result = self.report()
        self.assertEqual([x["path"] for x in result["paths"]], ["a", "b"])
        self.assertEqual([x["co_changed"] for x in result["paths"]], ["b", "a"])

    def test_one_shared_edit_is_not_a_pair(self):
        self.commit("a", "b")
        self.commit("a")
        self.commit("b")
        self.assertEqual(self.report()["paths"], [
            {"path": "a", "commits": 2}, {"path": "b", "commits": 2},
        ])

    def test_invalid_input_has_a_nonzero_exit(self):
        for target, extra, status in [(self.base, [], 1), (self.repo, ["--top", "0"], 2),
                                      (self.repo, ["--commits", "-1"], 2)]:
            with self.subTest(extra=extra):
                result = subprocess.run([sys.executable, "-B", str(TOOL), str(target), *extra],
                                        capture_output=True, cwd=self.base)
                self.assertEqual(result.returncode, status)
                self.assertFalse(result.stdout)
                self.assertNotIn(b"Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
