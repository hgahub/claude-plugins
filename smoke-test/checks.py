#!/usr/bin/env python3
"""The smoke test's model-free checks (#142), run by run.py in a task's working folder. Exit 0 = passed.

    python3 checks.py knowledge-note --contains <word> [--fixture <kb fixture>] [--fixtures <root>]
                                                         a new note under the knowledge base's notes/ (one the
                                                         fixture lacks; the fixture under <root>, run.py's
                                                         --fixtures) names the word; validate_kb.py: 0 errors
    python3 checks.py app-review                         .hga/app-review/ holds a report (JSON + HTML) that the
                                                         engine's `validate` accepts
    python3 checks.py intent <file>                      intent_check.py says PASS

The knowledge base is $HGA_KNOWLEDGE_DIR, as run.py sets it.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "hga"
SKILLS = PLUGIN / "skills"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def script(rel: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SKILLS / rel), *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def show(p: subprocess.CompletedProcess) -> None:
    sys.stdout.write(p.stdout)
    sys.stderr.write(p.stderr)


def knowledge_note(word: str, fixture: str | None = None, root: Path | None = None) -> int:
    """`root` is the runner's fixtures root (run.py's --fixtures); FIXTURES when not given."""
    kb = os.environ.get("HGA_KNOWLEDGE_DIR")
    if not kb or not Path(kb).is_dir():
        print("knowledge-note: HGA_KNOWLEDGE_DIR is not a folder")
        return 1
    before = set()
    if fixture:
        start = (root or FIXTURES) / fixture
        if not start.is_dir():  # an empty "before" would count the fixture's own notes as new
            print(f"knowledge-note: the fixture {fixture!r} is not a folder under {root or FIXTURES}")
            return 1
        before = {p.name for p in (start / "notes").glob("*.md")}
    notes = [p for p in (Path(kb) / "notes").glob("*.md") if p.name.lower() != "readme.md" and p.name not in before]
    hits = [p for p in notes if word.lower() in p.read_text(encoding="utf-8-sig", errors="replace").lower()]
    if not hits:
        print(f"knowledge-note: no new note under {kb}/notes names {word!r} ({len(notes)} new note(s))")
        return 1
    v = script("knowledge/scripts/validate_kb.py", kb)
    show(v)
    if v.returncode != 0:
        print(f"knowledge-note: validate_kb.py exited {v.returncode}")
        return 1
    print(f"knowledge-note: {hits[0].name} names {word!r}; validate_kb.py: 0 errors")
    return 0


def app_review() -> int:
    folder = Path(".hga") / "app-review"
    reports = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime)
    if not reports:
        print(f"app-review: no report in {folder.resolve()}")
        return 1
    report = reports[-1]
    if not report.with_suffix(".html").is_file():
        print(f"app-review: {report.name} has no HTML beside it")
        return 1
    v = script("app-review/scripts/app_review.py", "validate", str(report))
    show(v)
    if v.returncode != 0:
        print(f"app-review: the engine's validate exited {v.returncode} on {report.name}")
        return 1
    print(f"app-review: {report.name} validates")
    return 0


def intent(file: str) -> int:
    if not Path(file).is_file():
        print(f"intent: {file} was not written")
        return 1
    v = script("intent/scripts/intent_check.py", file)
    show(v)
    if v.returncode != 0:
        print(f"intent: intent_check.py exited {v.returncode} (0 = PASS, 1 = WARN, 2 = BLOCK)")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("knowledge-note")
    k.add_argument("--contains", required=True)
    k.add_argument("--fixture", help="the knowledge base fixture the run started from: only notes it lacks count")
    k.add_argument("--fixtures", help="the fixtures root the runner used (run.py --fixtures; default smoke-test/fixtures)")
    sub.add_parser("app-review")
    i = sub.add_parser("intent")
    i.add_argument("file")
    a = ap.parse_args(argv)
    if a.cmd == "knowledge-note":
        return knowledge_note(a.contains, a.fixture, Path(a.fixtures) if a.fixtures else None)
    if a.cmd == "app-review":
        return app_review()
    return intent(a.file)


def guarded(argv: list[str] | None = None) -> int:
    """A file the host wrote but the check may not read (Codex's Windows sandbox) fails the check with that reason."""
    for stream in (sys.stdout, sys.stderr):  # the scripts' UTF-8 output, not the console's code page
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        return main(argv)
    except PermissionError as e:
        print(f"check: cannot read what the host wrote: {e} (a host sandbox's file permissions?)")
        return 1


if __name__ == "__main__":
    sys.exit(guarded())
