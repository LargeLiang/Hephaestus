"""Manage explicitly registered, task-local Agent outputs in a trusted workspace."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile


BUCKETS = ("tmp", "review", "archive")
MANIFEST = "task.json"
LOCK = ".writing"
TASK = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
RESERVED = re.compile(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", re.I)


def now():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


def check(path, *, directory=False):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Link or reparse point: {path}")
    if directory:
        if not stat.S_ISDIR(info.st_mode) or path.is_mount():
            raise ValueError(f"Not a local directory: {path}")
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"Not a single regular file: {path}")
    return info


def location(project, task, create=False):
    if not TASK.fullmatch(task) or RESERVED.fullmatch(task):
        raise ValueError("Use a lowercase task slug (1-64 letters, digits, - or _)")
    path = project
    for part in (".agent", "artifacts", task):
        path /= part
        if create:
            path.mkdir(exist_ok=part != task)
        check(path, directory=True)
        if os.path.lexists(path / ".git"):
            raise ValueError(f"Nested Git repository: {path}")
    return path


def validate_name(name):
    parts = name.split("/")
    if len(parts) < 2 or parts[0] not in BUCKETS:
        raise ValueError(f"Expected tmp/, review/ or archive/ followed by a file: {name}")
    for part in parts:
        lower = part.lower()
        if (not part or part.endswith((" ", ".")) or "\\" in part or ":" in part
                or RESERVED.fullmatch(part.split(".")[0]) or lower == ".git"
                or lower.startswith(".env") or lower.endswith((".key", ".pem", ".pfx"))
                or lower in {"id_rsa", "id_ed25519", "credentials", "credentials.json"}):
            raise ValueError(f"Unsafe or protected path: {name}")


def inventory(root, locked=False):
    """Walk actual directory entries. Never construct deletion targets from JSON."""
    files = {}
    dirs = []

    def visit(folder):
        check(folder, directory=True)
        for path in sorted(folder.iterdir()):
            if folder == root and (path.name == MANIFEST or (locked and path.name == LOCK)):
                continue
            if folder == root:
                if path.name not in BUCKETS:
                    raise ValueError(f"Unexpected task entry: {path}")
                check(path, directory=True)
            name = path.relative_to(root).as_posix()
            if folder != root:
                validate_name(name)
            if stat.S_ISDIR(path.lstat().st_mode):
                visit(path)
                dirs.append(path)
            else:
                check(path)
                files[name] = path

    visit(root)
    return files, dirs


def fingerprint(path):
    before = check(path)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    after = check(path)
    if (not os.path.samestat(before, after) or before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns):
        raise ValueError(f"Changed while reading: {path}")
    return [after.st_size, after.st_mtime_ns, after.st_ino, digest.hexdigest()]


def check_git(root):
    if not any(os.path.lexists(p / ".git") for p in root.parents):
        return
    cmd = ["git", "--no-optional-locks", "--literal-pathspecs", "-C", str(root)]
    result = subprocess.check_output(cmd + ["ls-files", "-z", "--", "."])
    if result:
        raise ValueError("Task contains indexed paths. Keep them and inspect Git status.")
    if subprocess.check_output(cmd + ["rev-parse", "--revs-only", "HEAD"]).strip():
        if subprocess.check_output(cmd + ["ls-tree", "-rz", "--name-only", "HEAD", "--", "."]):
            raise ValueError("Task contains paths from HEAD. Inspect staged changes.")


def save(root, data):
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as stream:
        stream.write(encode(data) + b"\n")
    os.replace(stream.name, root / MANIFEST)


@contextmanager
def writing(root):
    lock = root / LOCK
    lock.touch(exist_ok=False)
    try:
        yield
    finally:
        lock.unlink()


def read(root, project, owner=None):
    manifest = root / MANIFEST
    check(manifest)
    data = json.loads(manifest.read_bytes())
    if (data["version"] != 1 or not re.fullmatch("[0-9a-f]{32}", data["id"])
            or data["project"] != str(project)
            or data["task"] != root.name or (owner is not None and data["owner"] != owner)
            or not isinstance(data["files"], dict)):
        raise ValueError("Project, task, owner or manifest format mismatch")
    for name, item in data["files"].items():
        validate_name(name)
        if not isinstance(item["keep"], bool) or not isinstance(item["fingerprint"], list):
            raise ValueError(f"Invalid file record: {name}")
    return data


def status(project):
    store = project / ".agent" / "artifacts"
    for directory in (store.parent, store):
        if not os.path.lexists(directory):
            return {"tasks": []}
        check(directory, directory=True)
    tasks = []
    for entry in sorted(store.iterdir()):
        item = {"task": entry.name}
        try:
            root = location(project, entry.name)
            if os.path.lexists(root / LOCK):
                item["state"] = "busy"
            else:
                data = read(root, project)
                item.update(state="closed" if "finished" in data else "open",
                            purpose=data["purpose"], created=data["created"],
                            registered=len(data["files"]))
        except (OSError, ValueError, KeyError, TypeError):
            item["state"] = "unmanaged or invalid"
        tasks.append(item)
    return {"tasks": tasks}


def plan(root, data, locked):
    files, dirs = inventory(root, locked)
    remove, keep = [], []
    for path in dirs:
        if path.parent != root and not any(path.iterdir()):
            keep.append({"path": path.relative_to(root).as_posix(), "reason": "empty directory"})
    for name in sorted(set(files) | set(data["files"])):
        record = data["files"].get(name)
        if name not in files:
            reason = "missing"
        elif not record:
            reason = "unregistered"
        elif not name.startswith("tmp/"):
            reason = name.split("/")[0]
        elif record["keep"]:
            reason = "pinned"
        elif fingerprint(files[name]) != record["fingerprint"]:
            reason = "changed"
        else:
            remove.append({"path": name, "bytes": record["fingerprint"][0],
                           "reason": record["reason"]})
            continue
        keep.append({"path": name, "reason": reason})
    result = {"task": data["task"], "purpose": data["purpose"], "remove": remove,
              "bytes": sum(item["bytes"] for item in remove), "keep": keep}
    if "finished" in data:
        result["closed"] = data["finished"]
        return result, files, dirs
    tree = [p.relative_to(root).as_posix() for p in dirs]
    result["plan"] = hashlib.sha256(encode([data, result, tree])).hexdigest()
    return result, files, dirs


def run(args):
    project = args.project.resolve(strict=True)
    if not project.is_dir() or project == project.parent:
        raise ValueError("Expected an existing project directory, not a drive root")
    if args.command == "status":
        return status(project)
    root = location(project, args.task, create=args.command == "begin")
    if args.command == "begin":
        for bucket in BUCKETS:
            (root / bucket).mkdir()
        data = {"version": 1, "id": secrets.token_hex(16), "project": str(project),
                "task": args.task, "owner": args.owner, "purpose": args.reason,
                "created": now(), "files": {}}
        save(root, data)
        return {"task": args.task, "directory": str(root), "buckets": list(BUCKETS)}

    check_git(root)
    if args.command == "finish" and args.apply is None:
        return plan(root, read(root, project, args.owner), False)[0]

    with writing(root):
        data = read(root, project, args.owner)
        if "finished" in data:
            raise ValueError("Closed task. Use a new task for further work.")
        if args.command == "record":
            files, _ = inventory(root, locked=True)
            for name in args.paths:
                validate_name(name)
                if name not in files or name in data["files"]:
                    raise ValueError(f"Expected a new, existing task file: {name}")
                data["files"][name] = {"reason": args.reason, "created": now(),
                                       "keep": False, "fingerprint": fingerprint(files[name])}
            save(root, data)
            return {"recorded": args.paths}
        if args.command == "pin":
            for name in args.paths:
                data["files"][name]["keep"] = True
                data["files"][name]["pin_reason"] = args.reason
            save(root, data)
            return {"pinned": args.paths}

        result, files, dirs = plan(root, data, True)
        if result["plan"] != args.apply:
            raise ValueError("Stale or incorrect plan. Preview again.")
        check_git(root)
        removed = []
        for item in result["remove"]:
            name = item["path"]
            path = files[name]
            if path.resolve(strict=True) != path or fingerprint(path) != data["files"][name]["fingerprint"]:
                raise ValueError(f"File changed before removal: {path}")
            path.unlink()
            removed.append(name)
            del data["files"][name]
        if result["keep"]:
            data["finished"] = now()
            for record in data["files"].values():
                record["keep"] = True
            save(root, data)
        else:
            for path in dirs:
                path.rmdir()
            (root / MANIFEST).unlink()
    if not result["keep"]:
        root.rmdir()
    return {"removed": removed, "removed_bytes": result["bytes"], "kept": result["keep"],
            "directory": str(root) if result["keep"] else None}


def nonempty(text):
    if not text.strip():
        raise argparse.ArgumentTypeError("A non-empty value is required")
    return text.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="list tasks without reading payloads").add_argument(
        "--project", type=Path, required=True)
    for action in ("begin", "record", "pin", "finish"):
        command = commands.add_parser(action)
        command.add_argument("--project", type=Path, required=True)
        command.add_argument("--task", required=True)
        command.add_argument("--owner", type=nonempty, required=True)
        if action == "finish":
            command.add_argument("--apply", metavar="PLAN", help="apply the exact preview digest")
        else:
            command.add_argument("--reason", type=nonempty, required=True)
        if action in ("record", "pin"):
            command.add_argument("paths", nargs="+", help="exact task-relative paths using /")
    try:
        result = run(parser.parse_args())
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
