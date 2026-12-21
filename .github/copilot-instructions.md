# Working on Hephaestus

Hephaestus is a Codex skill. The installable tree is `skills/hephaestus/`.
Treat its instructions as the product under review. Use Simplified Chinese for
user-facing instructions and docs, English for Python identifiers and CLI diagnostics.

## Review priorities

- Preserve the difference between read-only advice and authorized changes. A report
  or preview must never create the task store or remove files.
- Only unchanged, explicitly registered temporary files under the current task
  are candidates for removal. Keep review, archive, unknown, pinned, modified and
  tracked paths. Check the owner and the exact preview before applying a plan.
- Check both Windows and POSIX path behavior, links, stale plans and Git state.
  Reproduce suspected problems in disposable directories, never in a live project.
- Git hotspot counts are a sample of tracked paths. Treat them as evidence for
  investigation, not permission to refactor or delete.
- Keep runtime helpers standard-library only. Update internal links, packaging
  and tests together when the installable files change. Do not vendor analysis tools.

## Verification

From the repository root with Git and Python 3.12–3.14 installed, run:

```sh
python -m pip install -r requirements-dev.txt
python -B -m unittest discover -s tests -v
python -B tools/package.py
```

Report the failing scenario and its observable consequence. State which checks
actually ran and identify skipped cases. Leave generated files under `dist/`.
