"""Find frequently edited paths and co-changes in a local Git directory."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import subprocess


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def history(root, limit):
    def git(*args):
        return subprocess.check_output(
            ["git", "--no-optional-locks", "-C", str(root), *args],
            env=dict(os.environ, GIT_NO_LAZY_FETCH="1"),
            stderr=subprocess.PIPE,
        )

    tracked = set(git("ls-files", "-z", "--", ".").split(b"\0"))
    tracked.discard(b"")
    untracked = git("ls-files", "-z", "--others", "--exclude-standard", "--", ".").count(b"\0")
    if not git("rev-parse", "--revs-only", "HEAD").strip():
        return [], len(tracked), untracked
    log = git(
        "log", "--no-merges", "--no-renames", "--no-show-signature",
        "--relative", "--name-only", "-z", "--format=%x00",
        f"--max-count={limit}", "--", ".",
    )
    # Each commit starts with the format's NUL, the -z terminator and one LF.
    # File names themselves can contain spaces, tabs and even newlines.
    commits = [
        tracked.intersection(block.split(b"\0"))
        for block in log.split(b"\0\0\n")[1:]
    ]
    return commits, len(tracked), untracked


def rank(commits, top):
    counts = Counter(path for paths in commits for path in paths)
    # A single bulk import gives every file the same spurious co-change signal.
    repeated = (path for path, count in counts.items() if count > 1)
    leaders = sorted(repeated, key=lambda path: (-counts[path], path))[:top]
    for path in leaders:
        peers = Counter()
        for paths in commits:
            if path in paths:
                peers.update(paths)
        del peers[path]
        row = {"path": os.fsdecode(path), "commits": counts[path]}
        if peers:
            best = min(peers, key=lambda p: (-peers[p], p))
            if peers[best] > 1:
                row.update(co_changed=os.fsdecode(best), together=peers[best])
        yield row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=Path.cwd())
    parser.add_argument("--commits", type=positive, default=100,
                        help="recent non-merge commits touching this directory (default 100)")
    parser.add_argument("--top", type=positive, default=8, help="paths to show (default 8)")
    args = parser.parse_args()
    try:
        commits, tracked, untracked = history(args.directory.resolve(strict=True), args.commits)
    except subprocess.CalledProcessError as exc:
        parser.exit(1, exc.stderr.decode("utf-8", errors="replace").strip() + "\n")
    except OSError as exc:
        parser.exit(1, f"{exc}\n")
    paths = list(rank(commits, args.top))
    notes = []
    if not paths:
        notes.append("No tracked path changed in multiple sampled commits. Inspect current entry points.")
    if untracked:
        notes.append("Untracked paths are excluded from the ranking. Check their consumers separately.")
    result = {
        "sampled_commits": len(commits),
        "tracked_paths": tracked,
        "untracked_paths": untracked,
        "paths": paths,
        "notes": notes,
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
