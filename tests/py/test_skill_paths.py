"""The planning skills must reach their bundled scripts on every host from the one installed copy."""

import json
from pathlib import Path
import re

import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugins" / "hga"
PLANNING = ("init", "knowledge", "intent", "new-issue", "triage")
VAR = "${CLAUDE_PLUGIN_ROOT}"
PATH = r"[A-Za-z0-9_./-]+"


def text(skill):
    return (PLUGIN / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")


def named_paths(skill):
    """Every plugin-relative path the skill text gives: `${CLAUDE_PLUGIN_ROOT}/<path>` directly, and `$ALIAS/<path>`
    through an alias it defines as `ALIAS` = `${CLAUDE_PLUGIN_ROOT}/<dir>`."""
    body = text(skill)
    paths = re.findall(re.escape(VAR) + "/(" + PATH + ")", body)
    aliases = dict(re.findall(r"`([A-Z]+)` = `" + re.escape(VAR) + "/(" + PATH + ")`", body))
    for alias, rest in re.findall(r"\$([A-Z]+)/(" + PATH + ")", body):
        if alias in aliases:
            paths.append(f"{aliases[alias]}/{rest}")
    return sorted({p.rstrip(".") for p in paths})


@pytest.mark.parametrize("skill", PLANNING)
def test_every_named_script_path_exists(skill):
    paths = named_paths(skill)
    assert paths, f"{skill} names no bundled path"
    missing = [p for p in paths if not (PLUGIN / p).exists()]
    assert not missing, f"{skill}/SKILL.md names paths that are not in plugins/hga: {missing}"


@pytest.mark.parametrize("skill", PLANNING)
def test_every_named_script_file_is_bundled(skill):
    bundled = {p.name for p in (PLUGIN / "skills").glob("*/scripts/*.py")}
    named = set(re.findall(r"\b([a-z_]+\.py)\b", text(skill)))
    assert named - bundled == set(), f"{skill}/SKILL.md names scripts that are not bundled"


def test_skills_reach_sibling_scripts():
    # The chain calls scripts across skill folders: all five use the issue skill's helper, and intent the
    # knowledge skill's commit script. These must resolve from the plugin root, not from the calling skill.
    for skill in PLANNING:
        assert "skills/issue/scripts/hga_issue.py" in named_paths(skill), skill
    assert "skills/knowledge/scripts/kb_commit.py" in named_paths("intent")
    assert "skills/intent/scripts/intent_check.py" in named_paths("new-issue")


@pytest.mark.parametrize("skill", PLANNING)
def test_skill_text_is_host_neutral(skill):
    body = text(skill)
    # Codex does not expand the variable: the text says where the root is, and the layout agrees with it ...
    assert "## Hosts" in body and "`<root>/skills/<skill>/SKILL.md`, so the root is two folders up" in body
    assert (PLUGIN / "skills" / skill / "SKILL.md").parent.parent.parent == PLUGIN
    # ... and which interpreter to try on Windows, where `python` alone can be the Store alias.
    assert "`py -3`, then `python`" in body
    assert "(`python` on Windows" not in body and "`python` on\n" not in body
    # Decisions and the Claude-only parts are worded for any host.
    assert "request_user_input" in body and "ask in text" in body
    # Codex has no slash commands for skills: a `/hga:<name>` command given to the user has its Codex form.
    assert "`$hga:<name> …`" in body
    assert "runs only under Claude Code" in " ".join(body.split())


@pytest.mark.parametrize("skill", ("issue", "dashboard"))
def test_claude_only_skills_say_so(skill):
    assert "**Claude Code only.**" in text(skill).split("\n## ", 1)[0]


def test_codex_manifest_switches_off_the_claude_hooks():
    # Codex reads hooks/hooks.json from the plugin root unless its manifest defines hooks. That file is Claude Code's
    # mod module list ({"modules": [...]}), which Codex 0.175.0 reports as "failed to parse plugin hooks config:
    # unknown field `modules`". Exactly an empty object stops the discovery; an empty list does not (measured).
    codex = json.loads((PLUGIN / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert codex["hooks"] == {}
    assert "modules" in json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
