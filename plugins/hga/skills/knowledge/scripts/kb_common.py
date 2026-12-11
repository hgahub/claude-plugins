"""Shared helpers for the knowledge base scripts: walking the pages, frontmatter, code-free text, links."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

SKIP_DIRS = {".git", ".maintenance", "node_modules", ".obsidian", ".trash"}
STATUSES = ("verified", "partially_verified", "needs_verification", "stale")
REQUIRED = ("title", "verified_at", "status")

FENCE_RE = re.compile(r"^\s*(```|~~~)")
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
MD_LINK_RE = re.compile(r"(?<!!)\[[^\]\n]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
WIKILINK_RE = re.compile(r"\[\[([^\]|#\n]+)(?:#[^\]|\n]*)?(?:\|[^\]\n]*)?\]\]")
ISSUE_RE = re.compile(r"(?<![\w/&])#(\d{1,6})\b")


def _git(cwd: str, *args: str) -> str | None:
    try:
        res = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, encoding="utf-8")
    except OSError:
        return None
    return res.stdout.strip() if res.returncode == 0 else None


def project_config_path(cwd: str | None = None) -> Path | None:
    """The project's own configuration, found like `hga_issue.py config`: $HGA_PROJECT_CONFIG (empty: none), else
    `.hga/config.json` at the top of the current git checkout, or of its main checkout from a linked worktree —
    never in a checkout of the home folder."""
    env = os.environ.get("HGA_PROJECT_CONFIG")
    if env is not None:
        return Path(env).expanduser() if env.strip() else None
    if cwd is None:
        try:
            cwd = os.getcwd()
        except OSError:  # a removed folder: no project
            return None
    tops = []
    top = _git(cwd, "rev-parse", "--show-toplevel")
    if top:
        tops.append(Path(top))
    common = _git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if top and common and Path(common).name == ".git":
        tops.append(Path(common).parent)
    home = Path.home().resolve()
    for t in tops:
        if t.resolve() != home and (t / ".hga" / "config.json").is_file():
            return t / ".hga" / "config.json"
    return None


def _knowledge_dir(path: Path, relative_to: Path | None = None, strict: bool = False) -> str | None:
    """The file's `knowledge_dir`. strict (the project file): an unreadable or malformed file stops the script, as
    `hga_issue.py config` does, instead of falling back to another knowledge base."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))  # a BOM reads like none (#134)
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        if strict:
            raise SystemExit(f"invalid JSON in {path}: {e}")
        return None
    kdir = data.get("knowledge_dir")
    if not isinstance(kdir, str) or not kdir.strip():
        return None
    if relative_to is None:
        return kdir
    p = Path(kdir).expanduser()
    return os.path.normpath(p if p.is_absolute() else relative_to / p)


def default_root() -> str:
    """The knowledge base folder, resolved like `hga_issue.py config`: $HGA_KNOWLEDGE_DIR, then the project
    configuration's `knowledge_dir` (relative to the project folder), then the machine configuration's
    ($HGA_USER_CONFIG or ~/.claude/hga/config.json), then ~/.hga/knowledge."""
    if os.environ.get("HGA_KNOWLEDGE_DIR"):
        return os.environ["HGA_KNOWLEDGE_DIR"]
    project = project_config_path()
    if project is not None:
        kdir = _knowledge_dir(project, project.parent.parent if project.parent.name == ".hga" else project.parent,
                              strict=True)
        if kdir:
            return kdir
    user = Path(os.environ.get("HGA_USER_CONFIG") or Path.home() / ".claude" / "hga" / "config.json").expanduser()
    return _knowledge_dir(user) or "~/.hga/knowledge"


def pages(root: Path) -> list[Path]:
    out = []
    for p in sorted(root.rglob("*.md")):
        rel = p.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts[:-1]):
            continue
        out.append(p)
    return out


def metrics_records(root: Path) -> list[Path]:
    """The issue metrics records (metrics/<owner>/<repo>/*.json, written by hga_issue.py metrics-record)."""
    base = root / "metrics"
    return sorted(base.rglob("*.json")) if base.is_dir() else []


def split_frontmatter(text: str) -> tuple[dict[str, str] | None, str, int]:
    """Returns (fields, body, body's first line number). Fields is None if there is no frontmatter block."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, text, 1
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            fields: dict[str, str] = {}
            for ln in lines[1:i]:
                if not ln.strip() or ln.lstrip().startswith("#") or ln.startswith((" ", "\t", "-")):
                    continue
                key, sep, val = ln.partition(":")
                if not sep:
                    continue
                val = val.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                    val = val[1:-1]
                fields[key.strip()] = val
            return fields, "\n".join(lines[i + 1 :]), i + 2
    return None, text, 1


def code_free_lines(body: str, first_line: int = 1):
    """Yields (line number, text) outside fenced code blocks, with inline code removed."""
    in_fence = False
    for k, ln in enumerate(body.splitlines()):
        if FENCE_RE.match(ln):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        yield first_line + k, INLINE_CODE_RE.sub("", ln)


def wikilinks(body: str) -> list[str]:
    return [m.group(1).strip() for _n, ln in code_free_lines(body) for m in WIKILINK_RE.finditer(ln)]


def issue_refs(text: str) -> set[int]:
    return {int(m.group(1)) for _n, ln in code_free_lines(text) for m in ISSUE_RE.finditer(ln)}
