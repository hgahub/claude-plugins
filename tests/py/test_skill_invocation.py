"""Which skills the model may start by itself (#152).

`init` and `dashboard` start only by their command: Claude Code's `disable-model-invocation: true` takes their
description out of the context and blocks the model's Skill tool call, and Codex's `agents/openai.yaml` with
`policy.allow_implicit_invocation: false` keeps them out of implicit selection. Either flag on a skill that another
hga skill loads would break the chain, so the guard below finds those skills from the skill texts themselves.
"""

from pathlib import Path
import re

import pytest

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "plugins" / "hga" / "skills"
MANUAL_ONLY = {"init", "dashboard"}
# The chain as it stands: intent loads new-issue, triage and issue; issue loads knowledge; app-review starts intent.
# The guard must keep finding at least these, or its pattern no longer matches the skills' wording.
KNOWN_LOADED = {"intent", "new-issue", "triage", "issue", "knowledge"}
# "load the `hga:issue` skill", "Load `hga:new-issue` with …", "start\n `hga:intent` with …", with or without the
# slash. A command given to the user ("run `/hga:init quick`") is not a load: the user starts it.
LOAD = re.compile(r"\b(?:[Ll]oad|[Ss]tart|[Ii]nvoke)(?:s|ing)?\s+(?:the\s+)?`/?hga:([a-z-]+)`")


def skills():
    return sorted(p.parent.name for p in SKILLS.glob("*/SKILL.md"))


def frontmatter(skill):
    """The top-level `key: value` lines of the skill's frontmatter (enough for flags; no YAML dependency)."""
    text = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8-sig")
    assert text.startswith("---\n"), skill
    head = text[4:text.index("\n---\n", 4)]
    pairs = (re.match(r"([a-z-]+):\s*(.*)$", line) for line in head.splitlines())
    return {m.group(1): m.group(2).strip().strip('"') for m in pairs if m}


def openai_policy(skill):
    """The `policy:` block of the skill's `agents/openai.yaml` as `{key: value}`, empty without the file."""
    path = SKILLS / skill / "agents" / "openai.yaml"
    if not path.exists():
        return {}
    policy, inside = {}, False
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[0].isspace():
            inside = line.split("#", 1)[0].strip() == "policy:"
            continue
        m = re.match(r"\s+([a-z_]+):\s*([^#]*)", line)
        if inside and m:
            policy[m.group(1)] = m.group(2).strip()
    return policy


def model_invocation_disabled(skill):
    return frontmatter(skill).get("disable-model-invocation") == "true"


def implicit_invocation_disabled(skill):
    return openai_policy(skill).get("allow_implicit_invocation") == "false"


def manual_only(skill):
    return model_invocation_disabled(skill) or implicit_invocation_disabled(skill)


def loaded_skills():
    """Every skill another skill's text loads or starts (SKILL.md, references, templates)."""
    loaded = set()
    for path in SKILLS.rglob("*.md"):
        owner = path.relative_to(SKILLS).parts[0]
        loaded |= {name for name in LOAD.findall(path.read_text(encoding="utf-8-sig")) if name != owner}
    return loaded


def guard_violations(manual):
    """The loaded skills that `manual` (a set of skill names) would make manual-only."""
    return sorted(loaded_skills() & set(manual))


def test_exactly_init_and_dashboard_are_manual_only_on_claude_code():
    assert {s for s in skills() if model_invocation_disabled(s)} == MANUAL_ONLY


def test_exactly_init_and_dashboard_are_manual_only_on_codex():
    assert {s for s in skills() if implicit_invocation_disabled(s)} == MANUAL_ONLY


@pytest.mark.parametrize("skill", sorted(MANUAL_ONLY))
def test_manual_only_skills_keep_their_command(skill):
    # `/hga:init` must still run: only the model's own call is switched off.
    assert frontmatter(skill).get("user-invocable") == "true"


def body_after_frontmatter(skill):
    text = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8-sig")
    return text[text.index("\n---\n", 4) + len("\n---\n"):]


@pytest.mark.parametrize("skill", sorted(MANUAL_ONLY))
def test_manual_only_skills_open_with_a_gate(skill):
    # #156: the flags keep the skill out of selection, but its SKILL.md can still be found and read (Codex found
    # init/SKILL.md with `rg --files` and followed it). Its first paragraph must stop a model that got there on its
    # own, before any heading or step.
    body = body_after_frontmatter(skill)
    paragraphs = [p for p in re.split(r"\n\s*\n", body) if p.strip()]
    first = " ".join(paragraphs[0].split())
    assert not first.startswith("#"), f"{skill}: the body starts with a heading, not the gate"
    assert first.startswith("**Run this skill only when the user started it themself**"), skill
    assert f"`/hga:{skill}`" in first, f"{skill}: the gate does not name the skill's own command"
    assert "If you reached this file on your own" in first and "do not follow it" in first, skill
    assert "and stop." in first, skill
    heading = re.search(r"^#", body, re.M)
    assert heading and body.index(paragraphs[0]) < heading.start(), skill


@pytest.mark.parametrize("skill", sorted(MANUAL_ONLY))
def test_manual_only_descriptions_carry_no_trigger_phrases(skill):
    # Nothing selects them from natural language any more; the description is for the command menu.
    assert "Triggers include" not in frontmatter(skill)["description"]


def test_the_guard_finds_the_chain():
    assert KNOWN_LOADED <= loaded_skills()
    assert not (MANUAL_ONLY & loaded_skills()), "a manual-only skill is loaded by another skill"


@pytest.mark.parametrize("skill", sorted(KNOWN_LOADED))
def test_the_guard_fails_when_a_loaded_skill_is_made_manual_only(skill):
    assert guard_violations(MANUAL_ONLY | {skill}) == [skill]


def test_no_loaded_skill_is_manual_only():
    assert guard_violations({s for s in skills() if manual_only(s)}) == []


@pytest.mark.parametrize("skill", [s for s in skills() if "## Hosts" in (SKILLS / s / "SKILL.md").read_text("utf-8-sig")])
def test_hosts_sections_forbid_working_around_the_flag(skill):
    # The Hosts fallback ("otherwise read <root>/skills/<name>/SKILL.md and follow it") must not become the way
    # around a refused Skill call.
    body = " ".join((SKILLS / skill / "SKILL.md").read_text(encoding="utf-8-sig").split())
    assert "`hga:init` and `hga:dashboard` start only by the user's own command" in body, skill


@pytest.mark.parametrize("doc", ["README.md", "plugins/hga/README.md", "plugins/hga/skills/init/templates/guide.md"])
def test_docs_say_init_and_dashboard_start_only_by_their_command(doc):
    body = " ".join((ROOT / doc).read_text(encoding="utf-8").split())
    assert "start only by their command" in body, doc
