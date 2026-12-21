"""Exercise the artifact CLI only in disposable projects."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / "skills" / "hephaestus" / "scripts" / "artifacts.py"


class Artifacts(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.base = Path(sandbox.name)
        self.project = self.base / "测试 project"
        self.project.mkdir()
        self.store = self.project / ".agent/artifacts"
        self.root = self.store / "unit"
        self.outside = self.project / "debug.py"
        self.outside.write_bytes(b"user content")

    def invoke(self, command, *args, task="unit", owner="session", fail=False):
        cmd = [sys.executable, "-B", str(TOOL), command, "--project", str(self.project)]
        if command != "status":
            cmd.extend(["--task", task, "--owner", owner])
        if command in ("begin", "record", "pin"):
            cmd.extend(["--reason", "test output"])
        result = subprocess.run(cmd + list(args), capture_output=True, cwd=self.base)
        self.assertEqual(result.returncode, 1 if fail else 0, result.stderr)
        self.assertEqual(self.outside.read_bytes(), b"user content")
        if fail:
            self.assertIn("error", json.loads(result.stderr))
        else:
            return json.loads(result.stdout)

    def begin(self, *names):
        self.invoke("begin")
        for name in names:
            target = self.root / name
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(b"content")
        if names:
            self.invoke("record", *names)

    def test_read_only_and_all_temporary(self):
        self.assertEqual(self.invoke("status"), {"tasks": []})
        self.invoke("finish", fail=True)
        self.assertFalse(self.store.exists())
        self.begin("tmp/目录/probe.py", "tmp/目录/a b.csv")
        manifest = (self.root / "task.json").read_bytes()
        result = self.invoke("finish")
        self.assertEqual(result["bytes"], 14)
        self.assertEqual((self.root / "task.json").read_bytes(), manifest)
        self.assertTrue((self.root / "tmp/目录/a b.csv").exists())
        self.assertEqual(self.invoke("finish", "--apply", result["plan"])["removed_bytes"], 14)
        self.assertFalse(self.root.exists())

    def test_shared_workspace(self):
        self.begin("tmp/a", "tmp/b", "tmp/c", "tmp/d", "review/e", "archive/f")
        self.invoke("begin", task="second")
        other = self.store / "second/tmp/a"
        other.write_bytes(b"other")
        self.invoke("pin", "tmp/b")
        (self.root / "tmp/c").write_bytes(b"changed")
        (self.root / "tmp/d").unlink()
        (self.root / "tmp/foreign").write_bytes(b"foreign")
        preview = self.invoke("finish")
        self.assertEqual([x["path"] for x in preview["remove"]], ["tmp/a"])
        self.assertEqual({x["reason"] for x in preview["keep"]},
                         {"pinned", "changed", "missing", "review", "archive", "unregistered"})
        self.invoke("finish", "--apply", preview["plan"])
        self.assertFalse((self.root / "tmp/a").exists())
        for path in ("tmp/b", "tmp/c", "tmp/foreign", "review/e", "archive/f"):
            self.assertTrue((self.root / path).exists())
        self.assertEqual(other.read_bytes(), b"other")
        self.assertNotIn("plan", self.invoke("finish"))
        self.invoke("record", "tmp/foreign", fail=True)
        self.assertEqual({x["state"] for x in self.invoke("status")["tasks"]}, {"open", "closed"})

    def test_expired_plan_does_not_remove_unchanged_siblings(self):
        self.begin("tmp/a", "tmp/b")
        before = self.invoke("finish")["plan"]
        path = self.root / "tmp/b"
        stamp = path.stat().st_mtime_ns
        path.write_bytes(b"CHANGED")
        os.utime(path, ns=(stamp, stamp))
        self.invoke("finish", "--apply", before, fail=True)
        self.assertTrue((self.root / "tmp/a").exists())
        self.assertEqual(self.invoke("finish")["keep"][0]["reason"], "changed")
        self.invoke("record", "tmp/b", fail=True)

    def test_owner_plan_and_lock(self):
        self.begin("tmp/a")
        self.invoke("begin", fail=True)
        preview = self.invoke("finish")["plan"]
        self.invoke("finish", "--apply", preview, owner="elsewhere", fail=True)
        self.invoke("finish", "--apply", "wrong", fail=True)
        self.assertFalse((self.root / ".writing").exists())
        (self.root / ".writing").touch()
        self.invoke("finish", "--apply", preview, fail=True)
        self.assertTrue((self.root / ".writing").exists())
        self.assertEqual((self.root / "tmp/a").read_bytes(), b"content")

    def test_untrusted_paths_and_manifest(self):
        self.invoke("begin", task="../bad", fail=True)
        self.begin("tmp/a")
        self.invoke("record", "tmp/../../../../debug.py", fail=True)
        self.invoke("record", str(self.outside), fail=True)
        m = self.root / "task.json"
        data = json.loads(m.read_bytes())
        data["files"]["tmp/../../../../debug.py"] = data["files"]["tmp/a"]
        m.write_text(json.dumps(data), encoding="utf-8")
        self.invoke("finish", fail=True)
        self.assertTrue((self.root / "tmp/a").exists())

    def test_protected_entries(self):
        self.begin("tmp/a")
        before = self.invoke("finish")["plan"]
        for name in (".git", ".env.local", "id_rsa"):
            path = self.root / "tmp" / name
            path.touch()
            self.invoke("finish", "--apply", before, fail=True)
            path.unlink()
        os.link(self.outside, self.root / "tmp/b")
        self.invoke("finish", "--apply", before, fail=True)
        self.assertTrue((self.root / "tmp/a").exists())

    def test_redirected_directory(self):
        self.begin("tmp/a")
        before = self.invoke("finish")["plan"]
        link = self.root / "tmp/nested"
        destination = self.base / "elsewhere"
        destination.mkdir()
        if os.name == "nt":
            subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                            "New-Item -ItemType Junction -Path $env:TEST_LINK -Target $env:TEST_TARGET"],
                           env=dict(os.environ, TEST_LINK=str(link), TEST_TARGET=str(destination)),
                           check=True, capture_output=True)
        else:
            link.symlink_to(destination, target_is_directory=True)
        self.invoke("finish", "--apply", before, fail=True)
        self.assertTrue((self.root / "tmp/a").exists())

    @unittest.skipUnless(shutil.which("git"), "Git unavailable")
    def test_git_index_and_head(self):
        def git(*args):
            subprocess.run(["git", "-c", "user.name=Unit", "-c", "user.email=unit@example.invalid",
                            "-c", "commit.gpgSign=false", *args], cwd=self.project,
                           check=True, capture_output=True)
        git("init", "-q")
        self.begin("tmp/a")
        path = self.root / "tmp/a"
        before = self.invoke("finish")["plan"]
        git("add", "--force", "--", str(path))
        self.invoke("finish", "--apply", before, fail=True)
        git("commit", "-qm", "fixture")
        git("rm", "--cached", "--", str(path))
        self.invoke("finish", "--apply", before, fail=True)
        self.assertEqual(path.read_bytes(), b"content")


if __name__ == "__main__":
    unittest.main()
