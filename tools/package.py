"""Validate and build the standalone Hephaestus skill from an explicit file list."""

import argparse
import hashlib
import io
from pathlib import Path
import posixpath
import re
from zipfile import ZipFile, ZipInfo

import yaml


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "hephaestus"
FILES = (
    "SKILL.md",
    "agents/openai.yaml",
    "references/analysis.md",
    "references/artifacts.md",
    "references/optimization.md",
    "references/task-artifacts.md",
    "scripts/artifacts.py",
    "scripts/hotspots.py",
)


def sources():
    data = {}
    for name in (*FILES, "LICENSE"):
        path = ROOT / name if name == "LICENSE" else SKILL / name
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError(f"Expected a regular source file: {name}")
        data[name] = path.read_text(encoding="utf-8").encode("utf-8")
    return data


def validate(data):
    entry = data["SKILL.md"].decode()
    front = re.match(r"\A---\n(.+?)\n---\n", entry, re.DOTALL)
    if not front or not entry[front.end():].strip():
        raise ValueError("Missing front matter or instructions")
    meta = yaml.safe_load(front[1])
    if meta["name"] != SKILL.name or meta["license"] != "MIT":
        raise ValueError("Check the package name and license")
    version = meta["metadata"]["version"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Expected a stable version in SKILL.md")
    if not 1 <= len(meta["description"].strip()) <= 1024:
        raise ValueError("Check the skill description")
    interface = yaml.safe_load(data["agents/openai.yaml"])["interface"]
    if (not interface["display_name"].strip() or not interface["short_description"].strip()
            or "$hephaestus" not in interface["default_prompt"]):
        raise ValueError("Check the Codex interface metadata")

    for name in FILES:
        if name.endswith(".py"):
            compile(data[name], name, "exec")
        if name.endswith(".md"):
            for link in re.findall(r"\]\(([^)]+)\)", data[name].decode()):
                if link.startswith(("https://", "#")):
                    continue
                target = posixpath.normpath(posixpath.join(posixpath.dirname(name), link.split("#")[0]))
                if target not in data:
                    raise ValueError(f"Missing local reference in {name}: {link}")
    return version


def build(output):
    data = sources()
    version = validate(data)
    # Stable order, timestamp, permissions and uncompressed bytes on all supported OSes.
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name in sorted(data):
            entry = ZipInfo(f"{SKILL.name}/{name}")
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data[name])
    binary = buffer.getvalue()
    digest = hashlib.sha256(binary).hexdigest()
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"{SKILL.name}-v{version}.zip"
    path.write_bytes(binary)
    path.with_suffix(".zip.sha256").write_bytes(f"{digest}  {path.name}\n".encode("ascii"))
    return path, digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    path, digest = build(parser.parse_args().output)
    print(f"{digest}  {path}")
