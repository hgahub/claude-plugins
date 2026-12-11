"""hga issue workflow helper: configuration, repository check, issue status, timestamps, time and token
measurement, bot review requests and waiting, dependencies and triage.

Subcommands (GitHub calls go through the `gh` CLI; standard library only):

  config [--repo <owner/repo>]
      The merged configuration as JSON: defaults < team (`<knowledge_dir>/hga.config.json`) < user
      (`~/.claude/hga/config.json`). The knowledge base is $HGA_KNOWLEDGE_DIR, else the project's `knowledge_dir`
      (`.hga/config.json` at the top of the current git checkout, or of its main checkout from a worktree;
      relative to the project folder; it sets nothing else), else the user's. Skills and panels read their settings from here. Shape problems go to
      stderr as warnings (doctor counts them as missing items). With --repo, the repository's view: its
      `repos.<owner/repo>` entry's `github` and `labels` merged over the rest, and its `gate` list (the
      required gate commands), as every command that names a repository reads them.
  doctor [--repo <owner/repo>]
      Checks the prerequisites (Python, git, gh login and scopes, uv, knowledge base, configuration), and
      with a board, that its Status field has an option for every github.statuses name (the board's owner
      from --repo, else from the checkout's origin). With --repo, the repository's view (see config). Exit
      code 1 if a required item is missing.
  midnight
      Today's local midnight as a Unix timestamp (the `oldest` parameter for reading today's Slack
      messages), in the configured time zone.
  now
      The current time in ISO format (to record when the work started).
  repo-check <owner/repo> [--path <dir>]
      Whether the checkout's `origin` remote is the issue's repository. Exits with 4 on a mismatch and
      names the issue repository's checkout if it exists next to this one.
  elapsed <iso-start> [--until <iso>] [--session <id>]... [--pause-min 15]
      Wall-clock time since the start (or until --until). If the session transcript is available, it also
      breaks it down: active time, review wait (idle while a `review-wait` runs), and pauses (idle gaps of
      at least --pause-min minutes outside review waits, plus waits for an AskUserQuestion answer).
  tokens [--since <iso>] [--until <iso>] [--session <id>]...
      The session's real token use from the transcript's `usage` fields, subagents included, de-duplicated
      by message id: API calls, output, fresh input, cache write, cache read. --since and --until isolate the
      issue's own part of a longer session (--until is exclusive).
  metrics-start <owner/repo> <n> [--session <id>]...
      Writes the run's start marker (`"stage": "started"`, schema 1) once the claim holds, at the path the
      run's record will have (below), and prints it. The record replaces it at step 12; a marker never
      replaced is an aborted run. An existing record of the run is left alone.
  metrics-record <owner/repo> <n> [--difficulty easy|medium|hard] [--review-rounds N] [--risk low|standard|high]
                 [--size small|medium|large] [--effort low|medium|high] [--until <iso>] [--session <id>]... [--pause-min 15]
      Writes the issue's durable metrics record into the knowledge base and prints its path:
      `<knowledge_dir>/metrics/<owner>/<repo>/<n>-<start, UTC>.json`, one file per run of the issue (a later
      run starts later), so parallel sessions never touch the same file. It reads the issue pane's state
      file (`~/.claude/hga/issue/<owner>-<repo>-<n>.json`) for the start, the step times and the five-hour
      usage snapshots, and the transcripts for the elapsed breakdown, the tokens (in total, per section of
      the checklist and per model). The end is --until, else step 12's end, else now. The sessions are the
      --session ones, else this session and the one in the state file. `closure` says how the run closed:
      `verified_complete` (steps 0–11 done or not applicable), `completed_with_exceptions` (one skipped),
      `report_sent` (one still open: a warning on stderr), or null before step 12 is done. The schema is in the
      knowledge base's metrics/README.md.
  metrics [--repo <owner/repo>] [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--format json|csv|text] [--cost]
          [--stale-hours 24] [--by repo]
      Every schema-1 metrics record of the knowledge base as flat rows for charts (records with another
      schema are skipped with a warning): `kind` = `run` (one per run: elapsed, tokens, the account's
      five-hour usage at start and end), `section` (one per run and section: Prepare, Build, Review,
      Finish) and `model` (one per run, section and model: tokens). --since/--until filter on the run's
      start date (both inclusive). `lead_s` on run and section rows: `wall_s` − `pause_s` (no pause_s = 0), the
      lead time without pauses. `outcome` on every row: `finished` / `unfinished` (a record), `aborted`
      (only the start marker, older than --stale-hours), `open` (a younger marker), empty for records from
      before the markers; `closure` on every row of a record (`verified_complete`, `completed_with_exceptions`,
      `report_sent`, or empty while step 12 is not done; from the steps for older records); `risk`, `size`,
      `effort` and `na_steps` (steps reported not_applicable) on every row of a record.
      stderr gets the counts and the abort rate. --cost adds `api_cost_usd_est` to every row: the tokens at API list
      prices (`prices.json` next to this script; `~/.claude/hga/prices.json` adds or replaces entries), an
      estimate, not what a subscription costs.
      --by repo: the portfolio instead of the rows — one line per repository and a last `(all)` line, from the
      run rows: `runs`, `recorded` (runs with a record), `finished`, `aborted`, `abort_rate` (aborted /
      (finished + unfinished + aborted), empty without such runs), `median_lead_s` / `p90_lead_s` (lead time
      without pauses), `median_active_s`, `median_tokens` (per run), `total_tokens`, `median_review_rounds`,
      `rework_rate` (share of runs with 2 or more review rounds), `first_date`, `last_date`, and with --cost
      `api_cost_usd_est` (sum). Empty cells and runs without a record never count as zeros. `--format text`
      prints it as an aligned table (only with --by).
  usage [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--by host|model|day] [--format text|json|csv]
      Read-only: the token use and estimated API cost of every agent session on this machine in the period
      (both days inclusive, in the configured time zone), not only hga runs — Claude Code from its transcripts
      (`~/.claude/projects`, subagents included, each message id once) and Codex from its rollouts
      (`$CODEX_HOME/sessions` and `archived_sessions`, default `~/.codex`; each `token_count` event by its difference from the
      cumulative total before it, at the model of the latest `turn_context`, on its own time, so a session
      crossing the period's edge counts only its part inside). Rows: `host` (`claude-code` / `codex`), `model`,
      `day` (empty when --by groups them away), `sessions`, `calls`, `input_tokens` (fresh input, without cache
      reads: Codex's cached input is subtracted), `cache_read_input_tokens`, `cache_creation_input_tokens`,
      `output_tokens`, `api_cost_usd_est` (empty for a model without a price, never zero). stderr: unreadable
      lines skipped (a session still writing), unpriced models, the cost note. A missing log folder gives no
      rows for its host. Codex's log format is its own, not a documented API.
  status <owner/repo> <n>
      The issue's workflow status: on the project board if one is configured, otherwise from labels.
  status-set <owner/repo> <n> {Todo,"In Progress","In Review",Done}
      Sets the workflow status and reads it back. With a board: the Status field (option IDs are read from
      the project). Without a board: Todo = no status label, In Progress = the in-progress label,
      In Review and Done = the in-review label (the issue's closing marks it finished). Closing is GitHub's own (the PR's closing keyword at merge, or
      `gh issue close`), or the maintainer's `labels.closing` label if one is configured.
  track <owner/repo> <n> [--status Todo]
      Adds the issue to the configured board if it is not on it yet, then sets the status. Without a board
      it only sets the status labels.
  meta <owner/repo> <n> [--type T] [--priority P] [--effort E] [--iteration current|<name>]
      The issue type, the Priority and Effort issue fields and the board iteration: sets the given ones,
      then prints them in one line. Fields that do not exist for the owner are reported as n/a (Type, Priority
      and Effort on a repository owned by a user account); setting one is a no-op with a note on stderr.
      Exit code 4 if something did not take effect.
  review-request <owner/repo> <pr> [--provider P]
      Asks the configured review bot for a review (codex: `@codex review` comment; copilot: adds
      @copilot as reviewer; greptile: `@greptileai` comment).
  review-wait <owner/repo> <pr> [--provider P] [--issue <n>] [--sha <head-sha>] [--timeout-min 30] [--interval 20]
      Waits until the review bot has reviewed the given (or the PR's current) head commit, then prints the
      result, the round number, the severity breakdown and the inline findings. From round
      `review.ask_after_rounds` on, it says to ask the maintainer about closing the review. A clean result
      appends a `reviews` entry for that head to the evidence record (see gate) of --issue, else of the
      issues the PR closes.
      Copilot and Greptile: only the bot's submitted reviews of that exact commit count (a dismissed one does
      not); requested changes without inline comments are findings too, printed from the review's body.
      Exit codes: 0 no findings, 1 findings, 2 timeout, 3 the review failed.
  claim-check <owner/repo> <n> [--verb V] [--since <unix|iso>]
      Before the claim: whether the issue is free — taken (exit 5) if its workflow status is In Progress
      (Done too, unless --verb is verify / re-verify), it is assigned to another GitHub account, or another
      session posted a `Claimed · …` comment in the last 24 hours. These GitHub signals do not depend on
      the Slack read's window. It prints this session's tag (the claim line carries it) and `Read back
      from`: the start of the read-back window. After the claim, with --since = that value: the read-back
      — it waits a few seconds, then the earliest `Claimed · …` comment since then wins (exit 0); if
      another session's came first, this one withdraws (exit 5). Exit 4 if this session's claim is missing.
  risk <owner/repo> (--worktree <dir> [--base <ref>] | --pr <n>) [--issue <n>] [--json]
      The change's risk class, from its changed files and the team's patterns (`risk.*`): `high` if any
      file matches a high pattern or the issue / PR has the `risk.high_label` label; `low` if every file
      matches a low pattern; `standard` otherwise. A repository's `risk.repos.<owner/repo>` replaces the
      low patterns and adds high ones. --worktree: the worktree's changes since its merge base with --base
      (default: origin's default branch), committed or not, untracked files included; --pr: the PR's
      files. Prints the class, each file's match and the gates the class changes: the evidence of a
      not_applicable step. Also the size class (`size.*`), over the files that match no low pattern: `small`
      up to size.small's files and changed lines, `large` above size.large's files or lines, `medium`
      between; and the track whose gates apply: the class, or `quick` for a small standard change (one local
      review round, no bot). Exit 4 if there is no changed file.
  gate <owner/repo> <n> --worktree <dir> -- <command…>
      Runs the gate's command in the worktree, its output passed through, and exits with its exit code. It
      appends a `gates` entry (command, exit code, start, end, the worktree's HEAD) to the issue's evidence
      record: `~/.claude/hga/issue/<owner>-<repo>-<n>.evidence.json`, next to the pane's state file, written
      atomically. A gate of several commands is several gate calls. A command that cannot start (not found:
      exit 127) is reported and not recorded, so it cannot stand on the HEAD as a failed run.
  evidence <owner/repo> <n> --step {3,5,7,8,9} [--worktree <dir>] [--pr <n>] [--partial] [--closed-with <n>]
      Checks the step's facts, prints one `ok` or `FAILED` line per fact and writes `steps[N]` (ok, the time,
      the facts) into the evidence record; the issue pane's step tool accepts these steps' `done` only with a
      passing record written after the step's in_progress. 3 (--worktree): a linked worktree of the
      repository, on a branch created from origin's default branch, without an upstream. 5 (--worktree): every
      gate command's latest run on the worktree's HEAD exited 0, and each command of the repository's
      `repos.<owner/repo>.gate` list has such a run (a missing one is named). 7 (--worktree, --pr): the PR is open, its
      head is the worktree's HEAD, and it closes the issue — or, with `labels.closing`, --partial or a base other
      than the default branch, its description says `Ref #n` and it does not close it (`labels.closing`: closes
      nothing). 8 (--pr): the PR's head is the step-7 record's or the latest review's, its CI checks finished
      with success, skipped or neutral (no check at all is allowed and says "no CI", not a pass), the done review
      (done-review) judged that head DONE or the maintainer accepted its NOT DONE, and with a bot provider and a standard (not small: the quick track) or
      high class a clean review of the head is recorded (review-wait) — or, with --closed-with, the follow-up issue of the maintainer's
      closing is open and names the PR. 9: the status step 9 sets reads back, and the issue is open. Exit 0 every fact passed,
      1 a fact failed (a failed read too), 64 a usage error.
  done-review <owner/repo> <n> --pr <n> --head <sha> --file <answer> [--accepted-by-maintainer]
      Records the fresh-context done review of step 8 (references/done-review.md) in the evidence record:
      `done_review` = {verdict, head (the reviewed commit, --head, which must be the open PR's current head —
      else nothing is recorded, exit 5), pr, unchecked (the criteria whose status field says "not checked", as
      C<i>), rounds (one per review in this run and PR; the maintainer's acceptance of a recorded verdict is no
      new round), accepted_by_maintainer, accepted_head (the PR head the maintainer accepted; it may be newer
      than the reviewed one), run, at}. The verdict is the answer's
      last non-empty line, markdown and spaces aside: exactly `VERDICT: DONE` or `VERDICT: NOT DONE`, case aside;
      anything else counts as NOT DONE. metrics-record copies `rounds` into the record's `done_review_rounds`.
      Exit 0 DONE (or a NOT DONE the maintainer accepted), 1 NOT DONE, 4 the PR is unreadable or not open,
      5 --head is not the PR's head, 64 a usage error.
  deps <owner/repo> <n>
      The issue's native dependencies: what blocks it (prerequisites) and what it blocks. Read-only.
      Exit code 3 if a prerequisite is still open.
  block <owner/repo> <n> --by <n>[,<n>...]
      Adds "blocked by" edges (the given issues are prerequisites), skips existing ones, reads back.
  triage-state <owner/repo> <n> {ready-for-agent,ready-for-human,needs-info}
      The triage state label: sets it, removes the other two, creates the label in the repo if missing.
  next <owner/repo> [--json]
      The open issues grouped: ready, needs a human, blocked (with prerequisites), needs info, untriaged,
      in progress, in review, each with its assignees. Read-only.

Where GitHub GraphQL is refused (a Claude Code cloud session answers it, and the gh issue / pr / label / repo view
commands built on it, with HTTP 403), every command that needs no project board falls back to REST
(`gh api repos/…`); HGA_GITHUB_API=rest takes that path from the start. The board (status, track, iteration) and
the issue fields (Priority, Effort) need GraphQL: with a board configured, those commands say so and exit 4.

The session (`--session`) defaults to the CLAUDE_CODE_SESSION_ID environment variable; transcripts live
in `~/.claude/projects/*/<id>.jsonl` (subagents in `<id>/subagents/*.jsonl`).

Exit code on wrong usage or a gh error: 4 (gate and evidence: 64 on wrong usage).
"""

from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python < 3.9
    ZoneInfo = None  # type: ignore[assignment]

PROJECTS_DIR = Path.home() / ".claude" / "projects"

# --- configuration ---------------------------------------------------------------------------

DEFAULTS: dict = {
    "language": "en",
    "timezone": None,
    "github": {
        "project": None,
        "fields": {"status": "Status", "iteration": "Iteration", "priority": "Priority", "effort": "Effort"},
        # `in_review`: step 9 (implemented, waiting for the maintainer); `done`: after the merge. A team that wants
        # one status for both maps them to the same option.
        "statuses": {"todo": "Todo", "in_progress": "In Progress", "in_review": "In Review", "done": "Done"},
    },
    # `closing`: null = an issue is closed by GitHub's own closing (the PR's `Closes #n`); a label name = the
    # maintainer closes it with that label after the merge (the issue may stay OPEN), and the PR only says `Ref #n`.
    "labels": {"in_progress": "in-progress", "in_review": "in-review", "closing": None},
    "slack": None,
    "review": {"provider": "local", "ask_after_rounds": 5},
    "parallel": {"max_per_repo": 2, "usage_ceiling_pct": 80},
    "live_test": {"browser": "builtin"},
    # The risk classes' file patterns (HGA risk). A pattern without "/" matches the file name anywhere; with "/",
    # the path from the repository root ("**" spans folders). A team's list replaces the default one; per
    # repository, `repos.<owner/repo>.low_paths` replaces the team's list, `high_paths` adds to it.
    "risk": {
        "low_paths": ["*.md", "*.mdx", "*.rst", "*.txt", "docs/**", "LICENSE", "LICENSE.*", "tests/**", "test/**"],
        "high_paths": ["**/migrations/**", "*.sql", "**/auth/**", "**/permissions/**", ".github/workflows/**"],
        "high_label": "risk:high",
        "repos": {},
    },
    # The size classes (HGA risk), counted over the changed files that match no low pattern (tests and docs do
    # not make a change bigger): small = at most small.files files and small.lines changed lines; large = more
    # than large.files or large.lines; medium in between.
    # ponytail: first guesses, calibrate them against the metrics records' size and difficulty
    "size": {"small": {"files": 3, "lines": 60}, "large": {"files": 15, "lines": 500}},
    # Per repository (`owner/repo`, any case): its `github` and `labels` merged over the team's, for every command
    # that names the repository — e.g. one without the team's board and closing label:
    # {"acme/tools": {"github": {"project": null}, "labels": {"closing": null}}}
    "repos": {},
}

REVIEW_PROVIDERS = ("local", "codex", "copilot", "greptile")
BROWSERS = ("builtin", "chrome")
# The team and user configuration files' "schema"; a file without it is 1. A breaking change to a field raises it,
# and doctor tells a newer file (update the plugin) from an older one (migrate).
CONFIG_SCHEMA = 1


def user_config_path() -> Path:
    env = os.environ.get("HGA_USER_CONFIG")
    return Path(env).expanduser() if env else Path.home() / ".claude" / "hga" / "config.json"


def project_config_path(cwd: str | None = None) -> Path | None:
    """The project's own configuration, `.hga/config.json` at the top of the git checkout the command runs in; in a
    linked worktree its own, else its main checkout's (an uncommitted file stays there). None outside a checkout,
    and in a checkout of the home folder (whose `.hga/` holds the default knowledge base). $HGA_PROJECT_CONFIG
    names the file instead; empty: none."""
    env = os.environ.get("HGA_PROJECT_CONFIG")
    if env is not None:
        return Path(env).expanduser() if env.strip() else None
    if cwd is None:
        try:
            cwd = os.getcwd()
        except OSError:  # the shell stands in a removed folder (a worktree after cleanup): no project
            return None
    tops = []
    top = git(cwd, "rev-parse", "--show-toplevel")
    if top:
        tops.append(Path(top))
    common = git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")  # git 2.31+; older: no fallback
    if top and common and Path(common).name == ".git":
        tops.append(Path(common).parent)
    home = Path.home().resolve()
    for t in tops:
        if t.resolve() != home and (t / ".hga" / "config.json").is_file():
            return t / ".hga" / "config.json"
    return None


# The project layer may name only its knowledge base: a repository could ship a `.hga/config.json`, and its other
# keys (gate commands, risk patterns, the review provider) must not reach the agent from repository content.
PROJECT_KEYS = ("schema", "knowledge_dir")


def project_ignored_keys(data: dict) -> list[str]:
    return sorted(k for k in data if k not in PROJECT_KEYS)


def project_dir(path: Path) -> Path:
    """The project folder a project configuration belongs to: the one holding its `.hga/`."""
    return path.parent.parent if path.parent.name == ".hga" else path.parent


def project_knowledge_dir(path: Path | None, data: dict) -> Path | None:
    """The project's `knowledge_dir`: `~` expanded, a relative path taken from the project folder."""
    kdir = data.get("knowledge_dir")
    if path is None or not isinstance(kdir, str) or not kdir.strip():
        return None
    p = Path(kdir).expanduser()
    return Path(os.path.normpath(p if p.is_absolute() else project_dir(path) / p))


def _read_json(path: Path) -> dict:
    try:
        with open(path, encoding="utf-8-sig") as fh:  # a BOM reads like none (#134)
            data = json.load(fh)
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as e:
        raise SystemExit(f"invalid JSON in {path}: {e}")
    if not isinstance(data, dict):
        raise SystemExit(f"not a JSON object: {path}")
    return data


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config() -> dict:
    """defaults < team (`<knowledge_dir>/hga.config.json`) < machine (~/.claude/hga/config.json). The knowledge base:
    $HGA_KNOWLEDGE_DIR, else the project's `knowledge_dir` (`<checkout>/.hga/config.json`, which sets nothing else),
    else the machine's, else ~/.hga/knowledge — so one project can use another team's knowledge base."""
    user_path = user_config_path()
    user = _read_json(user_path)
    project_path = project_config_path()
    project = _read_json(project_path) if project_path else {}
    kdir = (os.environ.get("HGA_KNOWLEDGE_DIR") or project_knowledge_dir(project_path, project)
            or user.get("knowledge_dir") or "~/.hga/knowledge")
    kdir_path = Path(kdir).expanduser()
    team_path = kdir_path / "hga.config.json"
    team = _read_json(team_path)
    cfg = _merge(DEFAULTS, team)
    cfg = _merge(cfg, {k: v for k, v in user.items() if k != "knowledge_dir"})
    cfg["knowledge_dir"] = str(kdir_path)
    cfg["sources"] = {
        "team": str(team_path) if team_path.exists() else None,
        "user": str(user_path) if user_path.exists() else None,
        "project": str(project_path) if project_path and project_path.exists() else None,
    }
    return cfg


CFG: dict = {}
REPO_SECTIONS = ("github", "labels")
# A repository's required gate commands (`repos.<owner/repo>.gate`): HGA evidence --step 5 wants a passing run of
# each on the worktree's HEAD and files. A list, not a section: it replaces, never merges.
REPO_LISTS = ("gate",)
# A repository's own `language`, for the text written to GitHub; Slack and knowledge base notes keep the team's
# (`team_language` in the view). A value, not a section: it replaces.
REPO_VALUES = ("language",)


def repo_entry(entries: object, repo: str) -> dict:
    """The entry of owner/repo in a per-repository mapping, any case. Keys that differ only in case (the team's
    `Acme/Tools`, the user's `acme/tools`) are merged in order, so the later layer wins; {} if there is none."""
    out: dict = {}
    for k, v in _obj(entries).items():
        if k.lower() == repo.lower() and isinstance(v, dict):
            out = _merge(out, v)
    return out


def repo_config(c: dict, repo: str) -> dict:
    """The configuration as a repository sees it: its `repos` entry's sections merged over the team's, its own
    `language` if it has one, and the team's as `team_language`."""
    over = repo_entry(c.get("repos"), repo)
    view = _merge(c, {k: over[k] for k in REPO_SECTIONS if isinstance(over.get(k), dict)})
    for k in REPO_LISTS:
        if isinstance(over.get(k), list):
            view[k] = list(over[k])
    for k in REPO_VALUES:
        if k in over:
            view[k] = over[k]
    view["team_language"] = c.get("language")
    return view


def command_words(cmd: str, posix: bool | None = None) -> list[str]:
    """A configured command's words. On Windows (posix False) a backslash is a path separator, not an escape: the
    words keep it, and only their surrounding quotes go."""
    if posix is None:
        posix = os.name != "nt"
    if posix:
        return shlex.split(cmd)
    return [w[1:-1] if len(w) >= 2 and w[0] == w[-1] and w[0] in "\"'" else w for w in shlex.split(cmd, posix=False)]


def gate_commands(c: dict, repo: str) -> list[str] | None:
    """The repository's required gate commands, each normalized as `HGA gate` records it (shlex.join of its words),
    or None when none is set. A command that cannot be split (an unclosed quote) is an error, not a skipped one:
    step 5 must not pass on a list it cannot read."""
    cmds = repo_config(c, repo).get("gate")
    if not isinstance(cmds, list):
        return None
    out = []
    for x in cmds:
        if not _text(x):
            continue
        try:
            out.append(shlex.join(command_words(x)))
        except ValueError as e:
            raise ValueError(f"repos.{repo}.gate: cannot read the command {x!r} ({e}); fix the team configuration")
    return out or None


def _text(v: object) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _positive_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 1


def _obj(v: object) -> dict:
    """A configuration section, or {} when it is missing or not an object (config_problems reports that)."""
    return v if isinstance(v, dict) else {}


def _section(c: dict, path: str, out: list[str]) -> dict:
    """The section at a dotted path, for the shape checks. Missing or null → {} (its fields are then reported one
    by one); any other non-object → one problem for the whole section, and the defaults, so that its fields are
    not reported again."""
    *parents, key = path.split(".")
    default = DEFAULTS
    for p in parents:
        default = default[p]
    v = c.get(key)
    if v is None or isinstance(v, dict):
        return v or {}
    out.append(f"{path} must be an object with the fields {', '.join(default[key])}, not {json.dumps(v)}")
    return copy.deepcopy(default[key])


def config_problems(c: dict) -> list[str]:
    """Shape checks for the merged configuration; an empty list means it is usable. Whether a named time zone
    exists is doctor's own line (it depends on the machine's tz database, not on the file)."""
    out = []
    if not _text(c.get("language")):
        out.append("language must be a language code, e.g. \"en\"")
    if c.get("timezone") is not None and not _text(c.get("timezone")):
        out.append("timezone must be an IANA name, e.g. \"Europe/Berlin\", or null")
    gh_ = _section(c, "github", out)
    if gh_.get("project") is not None and not isinstance(gh_.get("project"), str):
        out.append("github.project must be a project title or null")
    if not _text(_section(gh_, "github.fields", out).get("status")):
        out.append("github.fields.status must name the board's status field, e.g. \"Status\"")
    statuses = _section(gh_, "github.statuses", out)
    for key in ("todo", "in_progress", "in_review", "done"):
        if not _text(statuses.get(key)):
            out.append(f"github.statuses.{key} must name a status option, e.g. \"{DEFAULTS['github']['statuses'][key]}\"")
    labels = _section(c, "labels", out)
    for key in ("in_progress", "in_review"):
        if not _text(labels.get(key)):
            out.append(f"labels.{key} must be a label name, e.g. \"{DEFAULTS['labels'][key]}\"")
    if labels.get("closing") is not None and not _text(labels.get("closing")):
        out.append("labels.closing must be a label name, e.g. \"done\", or null (GitHub's own closing)")
    slack = c.get("slack")
    if slack is not None and not (isinstance(slack, dict) and slack.get("channel_id")):
        out.append("slack must be null or {\"channel\": \"#name\", \"channel_id\": \"C…\"}")
    review = _section(c, "review", out)
    if review.get("provider") not in REVIEW_PROVIDERS:
        out.append(f"review.provider must be one of {', '.join(REVIEW_PROVIDERS)}")
    if not _positive_int(review.get("ask_after_rounds")):
        out.append("review.ask_after_rounds must be a positive whole number")
    if _section(c, "live_test", out).get("browser") not in BROWSERS:
        out.append(f"live_test.browser must be one of {', '.join(BROWSERS)}")
    par = _section(c, "parallel", out)
    for key in ("max_per_repo", "usage_ceiling_pct"):
        if not _positive_int(par.get(key)):
            out.append(f"parallel.{key} must be a positive whole number")
    risk = _section(c, "risk", out)
    for key in ("low_paths", "high_paths"):
        if not _patterns(risk.get(key)):
            out.append(f"risk.{key} must be a list of file patterns, e.g. [\"docs/**\"]")
    if not _text(risk.get("high_label")):
        out.append("risk.high_label must be a label name, e.g. \"risk:high\"")
    repos = risk.get("repos")
    if not isinstance(repos, dict):
        out.append("risk.repos must be an object: {\"owner/repo\": {\"low_paths\": […], \"high_paths\": […]}}")
    else:
        for repo, over in repos.items():
            if not isinstance(over, dict) or not all(_patterns(over[k]) for k in ("low_paths", "high_paths") if k in over):
                out.append(f"risk.repos.{repo} must be an object with low_paths / high_paths lists of file patterns")
    size = _section(c, "size", out)
    for key in ("small", "large"):
        limit = size.get(key)
        if not (isinstance(limit, dict) and all(_positive_int(limit.get(k)) for k in ("files", "lines"))):
            out.append(f"size.{key} must be {{\"files\": n, \"lines\": n}} with positive whole numbers, "
                       f"e.g. {json.dumps(DEFAULTS['size'][key])}")
    repos = c.get("repos")
    if not isinstance(repos, dict):
        out.append("repos must be an object: {\"owner/repo\": {\"github\": {…}, \"labels\": {…}}}")
        return out
    team = list(out)
    for repo, over in repos.items():
        if "/" not in repo.strip("/"):
            out.append(f"repos.{repo} must be named owner/repo")
        elif not isinstance(over, dict) or not all(
                (k in REPO_SECTIONS and isinstance(v, dict)) or k in REPO_LISTS + REPO_VALUES
                for k, v in over.items()):
            out.append(f"repos.{repo} must be an object with github / labels sections, a gate list and a language")
        elif "gate" in over and not _commands(over["gate"]):
            out.append(f"repos.{repo}.gate must be a list of commands, e.g. [\"npm test\", \"npm run build\"]")
        else:
            # the repository's view, without the team's own problems again
            out += [f"repos.{repo}: {p}" for p in config_problems({**repo_config(c, repo), "repos": {}}) if p not in team]
    return out


def _commands(v: object) -> bool:
    """A non-empty list of commands, each splittable into words as a shell would (quotes closed)."""
    if not isinstance(v, list) or not v or not all(_text(x) for x in v):
        return False
    try:
        return all(command_words(x) for x in v)
    except ValueError:
        return False


def _patterns(v: object) -> bool:
    return isinstance(v, list) and all(_text(x) for x in v)


def cfg() -> dict:
    global CFG
    if not CFG:
        CFG = load_config()
    return CFG


def local_tz() -> tzinfo:
    name = cfg().get("timezone")
    if name and ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:  # unknown zone, or no tz database (Windows without tzdata)
            print(f"warning: unknown time zone {name!r}, using the system's", file=sys.stderr)
    return datetime.now().astimezone().tzinfo  # type: ignore[return-value]


def project_name(a) -> str | None:
    return getattr(a, "project", None) or cfg()["github"].get("project")


# --- gh ----------------------------------------------------------------------------------------


def gh(*args: str) -> str:
    res = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8")
    if res.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])}…: {res.stderr.strip()[:400]}")
    return res.stdout


def gql(query: str, **vars_: object) -> dict:
    args = ["api", "graphql", "-f", f"query={query}"]
    for k, v in vars_.items():
        if v is None:
            continue
        args += ["-F" if isinstance(v, int) else "-f", f"{k}={v}"]
    return json.loads(gh(*args))["data"]


def split_repo(repo: str) -> tuple[str, str]:
    if "/" not in repo:
        raise SystemExit(f"expected owner/repo, got: {repo}")
    owner, name = repo.split("/", 1)
    return owner, name


# --- REST fallback -----------------------------------------------------------------------------
#
# Some environments refuse GitHub GraphQL, and with it the gh commands built on it (gh issue / pr / label / repo
# view), while REST (`gh api repos/…`) works: a Claude Code cloud session answers them with HTTP 403. There every
# command that needs no project board reads and writes through REST instead. HGA_GITHUB_API=rest takes that path
# from the start (to try it on a machine where GraphQL works). The board and the issue fields have no REST path.

GRAPHQL_REFUSED_RE = re.compile(r"GraphQL is not available|GraphQL (?:API )?is disabled", re.I)
GRAPHQL_STATE = {"refused": False}
BOARD_NEEDS_GRAPHQL = ("the \"{project}\" project board needs GitHub GraphQL, which this environment refuses — "
                       "run this where GraphQL works, or use a repository without a board (repos.<owner/repo>."
                       "github.project: null)")


def graphql_refused(e: BaseException) -> bool:
    return bool(GRAPHQL_REFUSED_RE.search(str(e)))


def rest_only() -> bool:
    return GRAPHQL_STATE["refused"] or os.environ.get("HGA_GITHUB_API", "").strip().lower() == "rest"


def via_rest(primary, fallback):
    """primary() — GraphQL, or a gh command built on it — unless GraphQL is refused; then fallback(), REST. A refusal
    is remembered for the rest of the process, so each later call goes to REST at once."""
    if not rest_only():
        try:
            return primary()
        except RuntimeError as e:
            if not graphql_refused(e):
                raise
            GRAPHQL_STATE["refused"] = True
    return fallback()


def rest(path: str, *args: str):
    out = gh("api", path, *args)
    return json.loads(out) if out.strip() else None


def rest_pages(path: str) -> list:
    """Every row of a paged REST list (`gh api --paginate` may stop after the first page through a proxy)."""
    rows: list = []
    page = 1
    while True:
        got = rest(f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}") or []
        rows += got
        if len(got) < 100:
            return rows
        page += 1


def gql_issue(x: dict) -> dict:
    """A REST issue in the shape of the GraphQL queries' issue nodes. REST has no project board items: the empty
    list is marked, so a board command says why instead of reading "not on the board" (project_items)."""
    return {
        "id": x.get("node_id"), "number": x.get("number"), "title": x.get("title") or "",
        "state": (x.get("state") or "").upper(), "stateReason": (x.get("state_reason") or "").upper() or None,
        "labels": {"nodes": [{"name": lb["name"]} for lb in x.get("labels") or [] if isinstance(lb, dict)]},
        "assignees": {"nodes": [{"login": u["login"]} for u in x.get("assignees") or [] if isinstance(u, dict)]},
        "projectItems": {"nodes": [], "rest": True},
    }


def project_items(issue: dict, project: str | None) -> list[dict]:
    """The issue's board items; an error if a board is configured but the issue was read through REST."""
    items = issue.get("projectItems") or {}
    if project and items.get("rest"):
        raise RuntimeError(BOARD_NEEDS_GRAPHQL.format(project=project))
    return items.get("nodes") or []


def rest_issue_row(repo: str, num: int) -> dict:
    """The REST issue; "no such issue" for a missing number and for a pull request (REST lists both as issues,
    GraphQL's issue(number) only issues)."""
    try:
        x = rest(f"repos/{repo}/issues/{num}") or {}
    except RuntimeError as e:
        if re.search(r"\b404\b|Not Found", str(e)):
            raise SystemExit(f"no such issue: {repo}#{num}")
        raise
    if x.get("pull_request"):
        raise SystemExit(f"no such issue: {repo}#{num} is a pull request")
    return x


def rest_issue(repo: str, num: int) -> dict:
    return gql_issue(rest_issue_row(repo, num))


def repo_label_names(repo: str) -> set[str]:
    return via_rest(
        lambda: {x["name"] for x in json.loads(gh("label", "list", "--repo", repo, "--limit", "500", "--json", "name"))},
        lambda: {x["name"] for x in rest_pages(f"repos/{repo}/labels")},
    )


def create_label(repo: str, name: str, color: str, desc: str) -> None:
    via_rest(
        lambda: gh("label", "create", name, "--repo", repo, "--color", color, "--description", desc),
        lambda: gh("api", "-X", "POST", f"repos/{repo}/labels", "-f", f"name={name}", "-f", f"color={color}",
                   "-f", f"description={desc}"),
    )


def edit_labels(repo: str, num: int, add: list[str], remove: list[str]) -> None:
    """Adds and removes labels of an issue or PR (a removed label it does not carry is no error)."""
    if not add and not remove:
        return

    def porcelain() -> None:
        args = ["issue", "edit", str(num), "--repo", repo]
        for x in add:
            args += ["--add-label", x]
        for x in remove:
            args += ["--remove-label", x]
        gh(*args)

    def by_rest() -> None:
        if add:
            gh("api", "-X", "POST", f"repos/{repo}/issues/{num}/labels", *[a for x in add for a in ("-f", f"labels[]={x}")])
        have = {x["name"] for x in rest(f"repos/{repo}/issues/{num}/labels") or []}
        for x in remove:
            if x in have:
                gh("api", "-X", "DELETE", f"repos/{repo}/issues/{num}/labels/{urllib.parse.quote(x, safe='')}")

    via_rest(porcelain, by_rest)


def issue_label_names(repo: str, num: int, pr: bool = False) -> set[str]:
    """The labels of an issue (or, with pr, a pull request: REST reads both as issues)."""
    return via_rest(
        lambda: set(json.loads(gh("pr" if pr else "issue", "view", str(num), "--repo", repo, "--json", "labels",
                                  "--jq", "[.labels[].name]"))),
        lambda: {x["name"] for x in rest(f"repos/{repo}/issues/{num}/labels") or []},
    )


# `Closes #12`, `fixes owner/repo#12`, `resolved https://github.com/owner/repo/issues/12`: GitHub's closing keywords.
CLOSING_RE = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+(?:https://github\.com/([\w.-]+)/([\w.-]+)/issues/|"
    r"(?:([\w.-]+)/([\w.-]+))?#)(\d+)\b", re.I)


def closing_references(body: str) -> list[dict]:
    """closingIssuesReferences as the PR body's closing keywords give them (REST has no such field; a link made
    in the PR's sidebar is not in the body, so the fallback does not see it)."""
    out = []
    for m in CLOSING_RE.finditer(body or ""):
        owner, name = m.group(1) or m.group(3), m.group(2) or m.group(4)
        ref: dict = {"number": int(m.group(5))}
        if owner and name:
            ref["repository"] = {"name": name, "owner": {"login": owner}}
        out.append(ref)
    return out


# --- doctor ------------------------------------------------------------------------------------


def _scopes(status_text: str) -> set[str]:
    m = re.search(r"Token scopes:\s*(.+)", status_text)
    return {s.strip(" '\"") for s in m.group(1).split(",")} if m else set()


def cmd_doctor(a) -> int:
    c = cfg()
    problems = 0

    def line(ok: bool | None, label: str, detail: str = "") -> None:
        nonlocal problems
        mark = "ok" if ok else ("--" if ok is None else "MISSING")
        if ok is False:
            problems += 1
        print(f"[{mark:>7}] {label}" + (f" · {detail}" if detail else ""))

    line(sys.version_info >= (3, 9), "Python 3.9+", platform.python_version())
    line(shutil.which("git") is not None, "git")
    has_gh = shutil.which("gh") is not None
    line(has_gh, "gh (GitHub CLI)")
    if has_gh:
        res = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True, encoding="utf-8")
        text = res.stdout + res.stderr
        if res.returncode == 0:
            line(True, "gh logged in")
        else:
            # Where a proxy holds the token (a cloud session), gh auth status may fail while the API answers.
            try:
                login = gh("api", "user", "--jq", ".login").strip()
            except RuntimeError:
                login = ""
            line(bool(login), "gh logged in", f"{login} (the API answers; gh auth status does not)" if login else "")
        scopes = _scopes(text)
        if scopes:
            line("repo" in scopes, "gh scope: repo", ", ".join(sorted(scopes)))
            if _obj(c.get("github")).get("project"):
                line("project" in scopes, "gh scope: project",
                     "needed for the project board: gh auth refresh -s project")
    line(shutil.which("uv") is not None or None, "uv (optional, live tests of Python apps)")
    if c.get("timezone") and ZoneInfo is not None:
        try:
            ZoneInfo(c["timezone"])
            line(True, f"time zone {c['timezone']}")
        except Exception:
            line(False, f"time zone {c['timezone']}", "on Windows: pip install tzdata")
    kdir = Path(c["knowledge_dir"])
    # Before /hga:init has run, a missing knowledge base and configuration are expected, not errors.
    set_up = c["sources"]["user"] is not None or c["sources"].get("project") is not None or kdir.is_dir()
    if not set_up:
        line(None, "knowledge base", f"not set up yet — run /hga:init ({kdir})")
    else:
        line(kdir.is_dir(), "knowledge base", str(kdir))
    if kdir.is_dir():
        has_remote = bool(git(str(kdir), "remote"))
        line((kdir / ".git").exists() or None, "knowledge base is a git repository",
             "with a remote" if has_remote else "local only (no remote)")
        line((kdir / "hga.config.json").exists(), "team configuration", str(kdir / "hga.config.json"))
    line(c["sources"]["user"] is not None or None, "user configuration",
         str(user_config_path()) if set_up else "not set up yet — run /hga:init")
    project_path = c["sources"].get("project")
    if project_path:
        pdata = _read_json(Path(project_path))
        line(True, "project configuration", project_path + (" · its knowledge_dir wins over the machine's"
                                                            if "knowledge_dir" in pdata else ""))
        ignored = project_ignored_keys(pdata)
        if ignored:
            line(None, "project configuration", f"ignored: {', '.join(ignored)} — it sets only knowledge_dir")
    layers = [("team configuration", kdir / "hga.config.json"), ("user configuration", user_config_path())]
    if project_path:
        layers.append(("project configuration", Path(project_path)))
    for label, path in layers:
        schema = _read_json(path).get("schema", 1)  # per file: the merged view would hide the team's behind the user's
        if not _positive_int(schema):
            line(False, f"{label} schema", f"schema must be a positive whole number, not {json.dumps(schema)} ({path})")
        elif schema > CONFIG_SCHEMA:
            line(False, f"{label} schema", f"{path} has schema {schema}, this plugin knows {CONFIG_SCHEMA} — "
                 "update the plugin: claude plugin update hga@hga-plugins")
    provider = _obj(c.get("review")).get("provider")
    line(provider in REVIEW_PROVIDERS, "review provider", str(provider))
    for problem in config_problems(load_config()):  # the files' problems, named where they are (not the --repo view)
        line(False, "configuration", problem)
    if "closed" in _obj(c.get("labels")):
        line(None, "labels.closed", "no longer used — remove it; a closing label is labels.closing")
    closing = _obj(c.get("labels")).get("closing")
    line(None, "closing", f"the maintainer's label {closing}" if closing else "GitHub's own (Closes #n at merge)")
    line(None, "Slack", f"channel {_obj(c['slack']).get('channel')}" if c.get("slack") else "not configured (GitHub comments)")
    project = _obj(c.get("github")).get("project")
    line(None, "project board", project or "not configured (status labels)")
    if project and has_gh and not config_problems(c):
        repo = a.repo or origin_repo(".")
        if not repo or "/" not in repo:
            line(None if not a.repo else False, "board status options",
                 f"expected --repo owner/repo, got: {a.repo}" if a.repo
                 else "not checked — run doctor in a checkout or with --repo owner/repo")
        else:
            try:
                missing, available = board_missing_statuses(repo, project)
                line(not missing, f"board status options ({split_repo(repo)[0]}: {project})",
                     f"no option for {', '.join(missing)} — available: {', '.join(available)}" if missing
                     else ", ".join(available))
            except LookupError as e:
                # The checkout's origin may simply belong to another owner than the board's: only --repo is a claim.
                line(False if a.repo else None, "board status options",
                     str(e) if a.repo else f"not checked — {e}; pass --repo with a repository of the board's owner")
            except RuntimeError as e:
                line(False, "board status options", str(e))
    return 1 if problems else 0


def origin_repo(path: str) -> str | None:
    """owner/repo of the checkout's GitHub origin, or None."""
    return github_repo(git(path, "remote", "get-url", "origin") or "")


def owner_project(owner: str, title: str) -> dict | None:
    """The owner's board with this title ({id, number, title}), or None."""
    node = gql(PROJECTS_Q, owner=owner).get("repositoryOwner") or {}
    return next((p for p in (node.get("projectsV2") or {}).get("nodes", []) if p["title"] == title), None)


def board_missing_statuses(repo: str, project: str) -> tuple[list[str], list[str]]:
    """The github.statuses names the board's status field has no option for (case-insensitive), and its options."""
    owner, _name = split_repo(repo)
    proj = owner_project(owner, project)
    if proj is None:
        raise LookupError(f"no \"{project}\" project for {owner}")
    field = gql(FIELD_Q, pid=proj["id"], field=status_field())["node"]["field"]
    if not field:
        raise LookupError(f"no single-select \"{status_field()}\" field on \"{project}\"")
    available = [o["name"] for o in field["options"]]
    have = {x.lower() for x in available}
    missing = [f"{k} \"{v}\"" for k, v in cfg()["github"]["statuses"].items() if v.lower() not in have]
    return missing, available


# --- repository check --------------------------------------------------------------------------

# A GitHub remote: https://github.com/o/r(.git), git@github.com:o/r(.git), ssh://git@github.com/o/r — and an
# SSH host alias of the `github.com-<name>` form (git@github.com-work:o/r.git), the usual way to keep several
# GitHub accounts apart in ~/.ssh/config.
REMOTE_RE = re.compile(r"github\.com(?:-[\w.-]+)?[:/]([^/:]+)/([^/]+?)(?:\.git)?/?$", re.I)
# Any other SSH remote, scp-like or ssh://: user@host:o/r or ssh://user@host(:port)/o/r.
SSH_REMOTE_RE = re.compile(r"^(?:ssh://)?(?:[^@/:]+@)?([^@/:]+)(?::\d+/|[:/])([^/:]+)/([^/]+?)(?:\.git)?/?$", re.I)


def ssh_hostname(alias: str) -> str | None:
    """The HostName that ~/.ssh/config gives an SSH host alias (`ssh -G` reads the config; it does not connect)."""
    try:
        res = subprocess.run(["ssh", "-G", alias], capture_output=True, text=True, encoding="utf-8", timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if res.returncode != 0:
        return None
    return next((ln.split(None, 1)[1].strip() for ln in res.stdout.splitlines()
                 if ln.lower().startswith("hostname ") and len(ln.split(None, 1)) == 2), None)


def github_repo(url: str) -> str | None:
    """owner/repo of a GitHub remote URL, or None. An SSH host alias counts when it resolves to github.com."""
    url = (url or "").strip()
    m = REMOTE_RE.search(url)
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    scheme = re.match(r"([a-z][a-z0-9+.-]*)://", url, re.I)
    if scheme and scheme.group(1).lower() != "ssh":
        return None
    m = SSH_REMOTE_RE.match(url)
    if m and (ssh_hostname(m.group(1)) or "").lower() == "github.com":
        return f"{m.group(2)}/{m.group(3)}"
    return None


def git(path: str, *args: str) -> str | None:
    try:
        res = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, encoding="utf-8")
    except OSError:  # no git on PATH: doctor reports it; the configuration loads without a project layer
        return None
    return res.stdout.strip() if res.returncode == 0 else None


def cmd_repo_check(a) -> int:
    want = a.repo.lower()
    top = git(a.path, "rev-parse", "--show-toplevel")
    if top is None:
        print(f"not a git checkout: {Path(a.path).resolve()}", file=sys.stderr)
        return 4
    url = git(a.path, "remote", "get-url", "origin") or ""
    have = (github_repo(url) or "").lower() or None
    if have == want:
        print(f"OK: {top} = {a.repo}")
        return 0
    print(f"MISMATCH: the checkout ({top}) belongs to {have or url or '(no origin)'}, the issue to {a.repo}.")
    sibling = Path(top).parent / split_repo(a.repo)[1]
    if sibling.is_dir():
        print(f"Checkout of the issue's repository: {sibling}")
    print("Do not start: tell the user, and restart from the right checkout.")
    return 4


# --- session transcript ------------------------------------------------------------------------


def parse_ts(s: str) -> datetime:
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=local_tz())


def session_ids(a) -> list[str]:
    ids = list(a.session or [])
    if not ids and os.environ.get("CLAUDE_CODE_SESSION_ID"):
        ids = [os.environ["CLAUDE_CODE_SESSION_ID"]]
    return ids


def session_files(ids: list[str]) -> tuple[list[Path], list[Path]]:
    main: list[Path] = []
    subs: list[Path] = []
    for sid in ids:
        main += sorted(PROJECTS_DIR.glob(f"*/{sid}.jsonl"))
        subs += sorted(PROJECTS_DIR.glob(f"*/{sid}/subagents/*.jsonl"))
    return main, subs


def read_jsonl(path: Path, bad: Counter | None = None):
    """The file's JSON lines; an unparsable one (a session still writing) is skipped, and counted in `bad`."""
    with open(path, encoding="utf-8-sig", errors="replace") as fh:  # a BOM reads like none (#124, #134)
        for line in fh:
            if not line.strip():
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                if bad is not None:
                    bad["lines"] += 1


def assistant_usage(o: dict) -> tuple[str, str, dict] | None:
    """A transcript entry's API response as (message id, model, usage), or None if it is not one."""
    if not isinstance(o, dict) or o.get("type") != "assistant":
        return None
    m = o.get("message") or {}
    usage, mid, model = m.get("usage"), m.get("id"), m.get("model") or "?"
    if not usage or not mid or model == "<synthetic>":
        return None
    return mid, model, usage


def fmt_tokens(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.0f}k"
    return str(n)


USAGE_KEYS = (
    ("output_tokens", "output"),
    ("input_tokens", "fresh input"),
    ("cache_creation_input_tokens", "cache write"),
    ("cache_read_input_tokens", "cache read"),
)


def count_tokens(files: list[Path], since: datetime | None, until: datetime | None = None) -> dict[str, Counter]:
    """Token use per model in [since, until), each API response once (subagent transcripts repeat ids)."""
    seen: set[str] = set()
    per_model: dict[str, Counter] = defaultdict(Counter)
    for f in files:
        for o in read_jsonl(f):
            got = assistant_usage(o)
            if got is None or got[0] in seen:
                continue
            mid, model, usage = got
            if (since or until) and o.get("timestamp"):
                t = parse_ts(o["timestamp"])
                if (since and t < since) or (until and t >= until):
                    continue
            seen.add(mid)
            per_model[model]["calls"] += 1
            for key, _label in USAGE_KEYS:
                per_model[model][key] += usage.get(key) or 0
    return per_model


def cmd_tokens(a) -> int:
    ids = session_ids(a)
    if not ids:
        print("no session id: pass it with --session", file=sys.stderr)
        return 4
    main, subs = session_files(ids)
    if not main:
        print(f"no transcript for this session: {', '.join(ids)}", file=sys.stderr)
        return 4
    since = parse_ts(a.since) if a.since else None
    until = parse_ts(a.until) if a.until else None
    per_model = count_tokens(main + subs, since, until)
    total = sum(per_model.values(), Counter())
    bounds = []
    if since:
        bounds.append(f"since {since.astimezone(local_tz()):%m-%d %H:%M}")
    if until:
        bounds.append(f"until {until.astimezone(local_tz()):%m-%d %H:%M}")
    scope = " ".join(bounds) or "the whole session"
    print(f"Session: {', '.join(ids)} · {len(main)} transcript(s) + {len(subs)} subagent transcript(s) · {scope}")
    if len(per_model) > 1:
        for model, c in sorted(per_model.items(), key=lambda kv: -kv[1]["calls"]):
            row = ", ".join(f"{label} {fmt_tokens(c[key])}" for key, label in USAGE_KEYS)
            print(f"  {model}: {c['calls']} calls · {row}")
    parts = [f"{total['calls']} API calls"] + [f"{label} {fmt_tokens(total[key])}" for key, label in USAGE_KEYS]
    print(f"Report line: {' · '.join(parts)}")
    return 0


# --- elapsed time ------------------------------------------------------------------------------

TOOL_USE_ID_RE = re.compile(r"<tool-use-id>([^<]+)</tool-use-id>")
REVIEW_WAIT_RE = re.compile(r"\breview-wait\b")


def _texts(o: dict) -> list[str]:
    content = (o.get("message") or {}).get("content")
    if isinstance(content, str):
        return [content]
    if isinstance(o.get("content"), str):  # queue-operation
        return [o["content"]]
    if isinstance(content, list):
        return [b.get("text") or "" for b in content if b.get("type") == "text"]
    return []


def _is_human(o: dict) -> bool:
    return (o.get("origin") or {}).get("kind") == "human"


def _is_tool_result(o: dict) -> bool:
    content = (o.get("message") or {}).get("content")
    return isinstance(content, list) and any(b.get("type") == "tool_result" for b in content)


def _overlap(a0: datetime, a1: datetime, spans: list[tuple[datetime, datetime]]) -> float:
    """Seconds shared by [a0, a1] and a list of non-overlapping spans."""
    total = 0.0
    for s0, s1 in spans:
        lo, hi = max(a0, s0), min(a1, s1)
        if hi > lo:
            total += (hi - lo).total_seconds()
    return total


def _union(spans: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    out: list[tuple[datetime, datetime]] = []
    for s0, s1 in sorted(spans):
        if out and s0 <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], s1))
        else:
            out.append((s0, s1))
    return out


def _hm(t: datetime) -> str:
    return f"{t.astimezone(local_tz()):%H:%M}"


def breakdown(entries: list[tuple[datetime, dict]], start: datetime, now: datetime, pause_min: float) -> dict:
    """Splits the wall-clock time between start and now into active time, review wait and pauses."""
    wait_open: dict[str, tuple[datetime, bool]] = {}
    ask_open: dict[str, datetime] = {}
    wait_spans: list[tuple[datetime, datetime]] = []
    ask_spans: list[tuple[datetime, datetime]] = []
    for t, o in entries:
        content = (o.get("message") or {}).get("content")
        if o.get("type") == "assistant" and isinstance(content, list):
            for b in content:
                if b.get("type") != "tool_use":
                    continue
                inp = b.get("input") or {}
                if b.get("name") in ("Bash", "PowerShell") and REVIEW_WAIT_RE.search(inp.get("command") or ""):
                    wait_open[b["id"]] = (t, bool(inp.get("run_in_background")))
                elif b.get("name") == "AskUserQuestion":
                    ask_open[b["id"]] = t
            continue
        if isinstance(content, list):
            for b in content:
                if b.get("type") != "tool_result":
                    continue
                tid = b.get("tool_use_id")
                if tid in ask_open:
                    ask_spans.append((ask_open.pop(tid), t))
                elif tid in wait_open and not wait_open[tid][1]:
                    wait_spans.append((wait_open.pop(tid)[0], t))
        # A background review-wait ends with the task notification, which carries the tool-use id
        for txt in _texts(o):
            for tid in TOOL_USE_ID_RE.findall(txt):
                if tid in wait_open:
                    wait_spans.append((wait_open.pop(tid)[0], t))
    wait_spans += [(t0, now) for t0, _bg in wait_open.values()]
    wait_runs = len(wait_spans)
    wait_spans = _union(wait_spans)
    ask_spans = _union(ask_spans)

    wall = (now - start).total_seconds()
    review_idle = 0.0
    pause = 0.0
    pauses: list[tuple[datetime, datetime, float, str]] = []
    # The start is on the timeline too: a section's window can open long before its first message.
    timeline = [(start, {})] + entries + [(now, {})]
    for i in range(len(timeline) - 1):
        t0, t1 = timeline[i][0], timeline[i + 1][0]
        gap = (t1 - t0).total_seconds()
        if gap < 60:
            continue
        in_wait = _overlap(t0, t1, wait_spans)
        review_idle += in_wait
        rest = gap - in_wait
        asking = _overlap(t0, t1, ask_spans) > 0
        if rest <= 0 or (rest < pause_min * 60 and not asking):
            continue
        pause += rest
        soon = [o for t, o in timeline[i + 1 : i + 6] if o and (t - t1) <= timedelta(minutes=2)]
        if asking:
            why = "waiting for an AskUserQuestion answer"
        elif any(_is_human(o) for o in soon):
            why = "ended by a user message"
        elif _is_tool_result(timeline[i + 1][1]):
            why = "tool run or waiting for permission"
        else:
            why = "other"
        pauses.append((t0, t1, rest, why))
    return {
        "wall": wall,
        "active": max(0.0, wall - review_idle - pause),
        "review_idle": review_idle,
        "review_runs": wait_runs,
        "pause": pause,
        "pauses": pauses,
    }


def timeline_entries(main: list[Path], start: datetime, end: datetime) -> list[tuple[datetime, dict]]:
    """The main transcripts' messages between start and end, in time order (the input of breakdown)."""
    entries: list[tuple[datetime, dict]] = []
    for f in main:
        for o in read_jsonl(f):
            if o.get("type") not in ("user", "assistant", "queue-operation") or not o.get("timestamp"):
                continue
            t = parse_ts(o["timestamp"])
            if start <= t <= end:
                entries.append((t, o))
    entries.sort(key=lambda e: e[0])
    return entries


def cmd_elapsed(a) -> int:
    start = parse_ts(a.start)
    now = parse_ts(a.until) if a.until else datetime.now(local_tz())
    wall = (now - start).total_seconds()
    head = f"{round(wall / 60)} min ({_hm(start)}–{_hm(now)})"
    ids = session_ids(a)
    main = session_files(ids)[0] if ids else []
    if not main:
        print(f"Wall clock: {head}")
        print("(the session transcript was not found, so only the wall-clock time is known)")
        print(f"Report line: {head}")
        return 0

    b = breakdown(timeline_entries(main, start, now), start, now, a.pause_min)

    print(f"Wall clock: {head}")
    print(f"Active: {round(b['active'] / 60)} min")
    print(f"Review wait: {round(b['review_idle'] / 60)} min ({b['review_runs']} review-wait run(s))")
    print(f"Pauses: {round(b['pause'] / 60)} min")
    for t0, t1, secs, why in b["pauses"]:
        print(f"  - {_hm(t0)}–{_hm(t1)} · {round(secs / 60)} min · {why}")
    tail = f"; active {round(b['active'] / 60)}, review wait {round(b['review_idle'] / 60)}"
    if b["pause"]:
        spans = ", ".join(f"{_hm(t0)}–{_hm(t1)}" for t0, t1, _s, _w in b["pauses"])
        tail += f", pauses {round(b['pause'] / 60)} ({spans})"
    print(f"Report line: {head}{tail} min")
    return 0


# --- metrics record ------------------------------------------------------------------------------

ISSUE_DIR = Path.home() / ".claude" / "hga" / "issue"
METRICS_SCHEMA = 1
# The issue pane's checklist and sections (hooks/issue-pane.tsx: STEPS, SECTIONS); keep them in step.
STEP_NAMES = (
    "Start", "Claim", "In Progress", "Worktree", "Decisions", "Build + tests",
    "Live test", "PR", "Review", "In review", "Cleanup", "Knowledge", "Report",
)
SECTIONS = (("Prepare", 0, 4), ("Build", 5, 6), ("Review", 7, 8), ("Finish", 9, 12))
# How a run closed (hooks/issue-pane.tsx: closure; keep them in step). A step 0–11 is closed when it is done,
# skipped or not applicable.
CLOSED_STATES = ("done", "skipped", "not_applicable")
DIFFICULTIES = ("easy", "medium", "hard")
EFFORTS = ("low", "medium", "high")  # the Effort issue field's options, lower-cased


def state_file(repo: str, num: int) -> Path:
    """The issue pane's state file; the name is the pane's: owner/repo#n with every other character run as `-`."""
    return ISSUE_DIR / (re.sub(r"[^A-Za-z0-9_-]+", "-", f"{repo}#{num}") + ".json")


def _ms(v: object) -> datetime | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
        return datetime.fromtimestamp(v / 1000, local_tz())
    return None


def _iso(t: datetime | None) -> str | None:
    return t.astimezone(local_tz()).isoformat(timespec="seconds") if t else None


def _token_fields(c: Counter) -> dict[str, int]:
    return {"calls": c["calls"], **{key: c[key] for key, _label in USAGE_KEYS}}


def _tokens(per_model: dict[str, Counter]) -> tuple[dict[str, int], dict[str, dict[str, int]]]:
    """(total, per model) in the record's shape: the API's own usage field names."""
    total = sum(per_model.values(), Counter())
    return _token_fields(total), {m: _token_fields(c) for m, c in sorted(per_model.items())}


def section_bounds(steps: list, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Splits [start, end] into one window per section, without gaps or overlaps, so the sections' tokens add
    up to the total. A section starts at its earliest step time; a section without times takes no time. Work
    that goes back to an earlier step (a fix during the review) counts in the section that is running then."""
    found: list[datetime | None] = []
    for _title, lo, hi in SECTIONS:
        times = []
        for st in steps[lo : hi + 1]:
            if isinstance(st, dict):
                t = _ms(st.get("startedAt")) or _ms(st.get("endedAt"))
                if t:
                    times.append(t)
        found.append(min(times) if times else None)
    # From the back: a section without times starts where the next one does (zero length), and none starts
    # after a later one (a step reported out of order pulls the boundary back). Within [start, end].
    begins = [start] * len(SECTIONS)
    nxt = end
    for i in range(len(SECTIONS) - 1, 0, -1):
        if found[i] is not None:
            nxt = min(nxt, found[i])  # type: ignore[type-var]
        begins[i] = max(nxt, start)
    return [(begins[i], begins[i + 1] if i + 1 < len(begins) else end) for i in range(len(begins))]


def _elapsed_fields(b: dict) -> dict:
    return {
        "wall_s": round(b["wall"]),
        "active_s": round(b["active"]),
        "review_wait_s": round(b["review_idle"]),
        "review_wait_runs": b["review_runs"],
        "pause_s": round(b["pause"]),
        "pauses": [{"from": _iso(t0), "to": _iso(t1), "seconds": round(secs), "reason": why}
                   for t0, t1, secs, why in b["pauses"]],
    }


def open_steps(steps: list) -> list[int]:
    """The steps 0–11 not closed (hooks/issue-pane.tsx: openSteps): never reported, in progress, or an unknown state."""
    states = [st.get("state") if isinstance(st, dict) else None for st in list(steps or [])[:12]]
    states += [None] * (12 - len(states))
    return [i for i, s in enumerate(states) if s not in CLOSED_STATES]


def closure(steps: list) -> str | None:
    """How the run closed, from its 13 steps (state-file entries, or a record's `steps` rows): None while step 12
    (Report) is not done; `report_sent` if a step 0–11 is still open (never reported, or in progress);
    `completed_with_exceptions` if they are all closed and one was skipped; `verified_complete` otherwise (each
    done or not applicable). Only the report says the work is finished, and only a closed checklist backs it."""
    steps = list(steps or [])
    report = steps[12] if len(steps) > 12 and isinstance(steps[12], dict) else {}
    if report.get("state") != "done":
        return None
    if open_steps(steps):
        return "report_sent"
    skipped = any(isinstance(st, dict) and st.get("state") == "skipped" for st in steps[:12])
    return "completed_with_exceptions" if skipped else "verified_complete"


def metrics_record(state: dict, repo: str, num: int, sessions: list[str], end: datetime,
                   difficulty: str | None, review_rounds: int | None, pause_min: float,
                   risk: str | None = None, size: str | None = None, effort: str | None = None,
                   done_review_rounds: int | None = None) -> dict:
    """The record of one run of the issue (schema 1; see the knowledge base's metrics/README.md)."""
    start = _ms(state.get("startedAt"))
    if start is None:
        raise SystemExit("the state file has no startedAt")
    steps = list(state.get("steps") or [])
    steps += [None] * (len(STEP_NAMES) - len(steps))
    end = max(end, start)
    main, subs = session_files(sessions)
    entries = timeline_entries(main, start, end) if main else []

    def elapsed(t0: datetime, t1: datetime) -> dict:
        if not main:  # no transcript: only the wall clock is known
            return {"wall_s": round((t1 - t0).total_seconds()), "active_s": None, "review_wait_s": None,
                    "review_wait_runs": None, "pause_s": None, "pauses": []}
        return _elapsed_fields(breakdown([e for e in entries if t0 <= e[0] <= t1], t0, t1, pause_min))

    total, models = _tokens(count_tokens(main + subs, start, end)) if main else (None, {})
    sections = []
    for (title, lo, hi), (t0, t1) in zip(SECTIONS, section_bounds(steps, start, end)):
        tok, mod = _tokens(count_tokens(main + subs, t0, t1)) if main else (None, {})
        sections.append({
            "title": title, "steps": [lo, hi], "from": _iso(t0), "to": _iso(t1),
            "elapsed": elapsed(t0, t1), "tokens": tok, "models": mod,
        })
    snaps = state.get("fiveHour") or {}

    def snap(k: str) -> dict | None:
        v = snaps.get(k)
        if not isinstance(v, dict) or not isinstance(v.get("percentUsed"), (int, float)):
            return None
        return {"at": _iso(_ms(v.get("at"))), "percent_used": v["percentUsed"]}

    return {
        "schema": METRICS_SCHEMA,
        "stage": "recorded",
        "repo": repo,
        "issue": num,
        "verb": state.get("verb") or None,
        "started_at": _iso(start),
        "ended_at": _iso(end),
        "finished": isinstance(steps[12], dict) and steps[12].get("state") == "done",
        "closure": closure(steps),
        "recorded_at": _iso(datetime.now(local_tz())),
        "sessions": sessions,
        "transcripts": {"main": len(main), "subagents": len(subs)},
        "difficulty": difficulty,
        "review_rounds": review_rounds,
        "done_review_rounds": done_review_rounds,
        "risk": risk,
        "size": size,
        "effort": effort,
        "elapsed": elapsed(start, end),
        "tokens": total,
        "models": models,
        "sections": sections,
        "steps": [
            {"step": i, "name": name, "state": st.get("state") if isinstance(st, dict) else None,
             "started_at": _iso(_ms(st.get("startedAt"))) if isinstance(st, dict) else None,
             "ended_at": _iso(_ms(st.get("endedAt"))) if isinstance(st, dict) else None}
            for i, (name, st) in enumerate(zip(STEP_NAMES, steps))
        ],
        # Account-wide: every session of the account moves it, so it is context, never this issue's cost.
        "five_hour": {"scope": "account", "start": snap("start"), "end": snap("end")},
    }


def run_marker(state: dict, repo: str, num: int, sessions: list[str]) -> dict:
    """The run's start marker (schema 1, `stage: "started"`): written once the claim holds, at the path the
    run's record will have, so the record replaces it. A marker that is never replaced is an aborted run."""
    start = _ms(state.get("startedAt"))
    if start is None:
        raise SystemExit("the state file has no startedAt")
    return {
        "schema": METRICS_SCHEMA, "stage": "started", "repo": repo, "issue": num,
        "verb": state.get("verb") or None, "started_at": _iso(start), "ended_at": None, "finished": False,
        "recorded_at": _iso(datetime.now(local_tz())), "sessions": sessions,
    }


def _load_run(a) -> tuple[dict, Path, list[str]] | None:
    """The pane's state file, the knowledge base and the sessions — shared by metrics-start and -record."""
    path = state_file(a.repo, a.num)
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"no issue pane state file: {path} (the pane's step tool writes it)", file=sys.stderr)
        return None
    except json.JSONDecodeError as e:
        print(f"invalid JSON in {path}: {e}", file=sys.stderr)
        return None
    kdir = Path(cfg()["knowledge_dir"])
    if not kdir.is_dir():
        print(f"no knowledge base at {kdir}: run /hga:init", file=sys.stderr)
        return None
    sessions = list(getattr(a, "session", None) or [])
    if not sessions:
        for sid in (os.environ.get("CLAUDE_CODE_SESSION_ID"), state.get("session")):
            if sid and sid not in sessions:
                sessions.append(sid)
    return state, kdir, sessions


def record_path(kdir: Path, repo: str, num: int, state: dict) -> Path:
    owner, name = split_repo(repo)
    start_utc = _ms(state.get("startedAt"))
    if start_utc is None:
        raise SystemExit("the state file has no startedAt")
    return kdir / "metrics" / owner.lower() / name.lower() / f"{num}-{start_utc.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}.json"


def _write_json(out: Path, data: dict) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def cmd_metrics_start(a) -> int:
    loaded = _load_run(a)
    if loaded is None:
        return 4
    state, kdir, sessions = loaded
    out = record_path(kdir, a.repo, a.num, state)
    try:
        existing = json.loads(out.read_text(encoding="utf-8-sig"))  # a BOM reads like none, as in validate_kb.py (#124)
    except (OSError, ValueError):
        existing = None
    if isinstance(existing, dict) and existing.get("stage") != "started":
        print("note: the run's record already exists; the marker does not replace it", file=sys.stderr)
    else:
        _write_json(out, run_marker(state, a.repo, a.num, sessions))
    print(out)
    return 0


def cmd_metrics_record(a) -> int:
    loaded = _load_run(a)
    if loaded is None:
        return 4
    state, kdir, sessions = loaded
    steps = state.get("steps") or []
    report = steps[12] if len(steps) > 12 and isinstance(steps[12], dict) else {}
    end = parse_ts(a.until) if a.until else _ms(report.get("endedAt")) or datetime.now(local_tz())
    rec = metrics_record(state, a.repo, a.num, sessions, end, a.difficulty, a.review_rounds, a.pause_min, a.risk,
                         a.size, a.effort, done_review_rounds(a.repo, a.num, state.get("startedAt")))
    if rec["closure"] == "report_sent":
        still = ", ".join(map(str, open_steps(rec["steps"])))
        print(f"warning: step 12 is done with step(s) {still} still open: closure report_sent", file=sys.stderr)
    if not rec["transcripts"]["main"]:
        print(f"warning: no transcript for {', '.join(sessions) or 'this session'}: only wall-clock times",
              file=sys.stderr)
    out = record_path(kdir, a.repo, a.num, state)
    _write_json(out, rec)
    print(out)
    return 0


# --- metrics aggregate ---------------------------------------------------------------------------

# API list prices, USD per million tokens, from `prices.json` next to this script (#144): per model-id prefix its
# provider and (input, output, cache write, cache read), per provider the date and page they were read from. Matched
# by the longest prefix of the model id. Cache writes at the 5-minute rate (Anthropic: 1.25 × input) or the 30-minute
# one (OpenAI); Haiku 5.5 at its rate for prompts up to 100K tokens and the GPT models at theirs up to 272K: the
# records are per model and section, not per request, so the long-context rates cannot be applied. A `prices.json`
# next to the user's configuration adds or replaces entries. An estimate of what the tokens would cost on the API —
# not what a subscription costs. A model without a price stays unpriced, never zero. The token fields are the
# records' (Anthropic's split): `input_tokens` excludes cache reads, so a writer of OpenAI usage, whose input count
# includes `cached_input_tokens`, subtracts them first.
PRICE_FIELDS = ("input", "output", "cache_write", "cache_read")
PRICES_FILE = Path(__file__).resolve().with_name("prices.json")
_PRICES: dict | None = None


def user_prices_path() -> Path:
    return user_config_path().parent / "prices.json"


def _read_prices(path: Path, required: bool) -> dict | None:
    """One price file, checked: None if an optional file is absent; any defect exits naming the file."""
    if not required and not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))  # a BOM reads like none (#124, #134)
    except (OSError, ValueError) as e:
        raise SystemExit(f"invalid price file {path}: {e}")

    def bad(why: str):
        raise SystemExit(f"invalid price file {path}: {why}")

    if not isinstance(data, dict):
        bad("not a JSON object")
    providers, models = data.get("providers", {}), data.get("models", {})
    if not isinstance(providers, dict) or not isinstance(models, dict):
        bad('"providers" and "models" must be objects')
    for name, p in providers.items():
        if not isinstance(p, dict) or not all(isinstance(p.get(k), str) and p[k] for k in ("as_of", "source")):
            bad(f'provider "{name}" needs "as_of" and "source"')
    for prefix, m in models.items():
        if not isinstance(m, dict) or not isinstance(m.get("provider"), str) or not m["provider"]:
            bad(f'model "{prefix}" needs a "provider"')
        for k in PRICE_FIELDS:
            v = m.get(k)
            try:  # NaN and ±Infinity parse as floats; an int too large for a float raises
                ok = not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(float(v)) and v >= 0
            except OverflowError:
                ok = False
            if not ok:
                bad(f'model "{prefix}": "{k}" must be a finite number ≥ 0')
    return {"providers": providers, "models": models}


def prices() -> dict:
    """The shipped prices with the user's override merged in, entry by entry; read once. Each model entry keeps the
    date of the file it came from (`_as_of`) and whether that was the override (`_override`); "used" collects the
    entries that priced a cost so far, for the cost note."""
    global _PRICES
    if _PRICES is None:
        files = [(PRICES_FILE, _read_prices(PRICES_FILE, required=True), False)]
        over_path = user_prices_path()
        over = _read_prices(over_path, required=False)
        if over is not None:
            files.append((over_path, over, True))
        providers: dict = {}
        for _path, data, _is_over in files:
            providers.update(data["providers"])
        models: dict = {}
        for path, data, is_over in files:
            for prefix, m in data["models"].items():
                # a model's provider is dated by its own file, else by the shipped one (never left undated)
                prov = data["providers"].get(m["provider"]) or providers.get(m["provider"])
                if prov is None:
                    raise SystemExit(f'invalid price file {path}: model "{prefix}": provider "{m["provider"]}" is '
                                     "not defined (add it under \"providers\" with \"as_of\" and \"source\")")
                models[prefix] = {**m, "_as_of": prov["as_of"], "_override": is_over}
        _PRICES = {"providers": providers, "models": models, "override": str(over_path) if over else None,
                   "used": {}}
    return _PRICES


COST_COLUMN = "api_cost_usd_est"
METRICS_COLUMNS = (
    "kind", "run", "repo", "issue", "verb", "date", "started_at", "ended_at", "finished", "outcome", "closure",
    "difficulty",
    "review_rounds", "done_review_rounds", "risk", "size", "effort", "na_steps", "section", "section_index", "model",
    "wall_s", "active_s", "review_wait_s", "pause_s", "lead_s",
    "calls", "input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
    "total_tokens",
    "five_hour_start_at", "five_hour_start_pct", "five_hour_end_at", "five_hour_end_pct",
)
TOKEN_KEYS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def _price_entry(model: str) -> dict | None:
    models = prices()["models"]
    best = max((p for p in models if model.startswith(p)), key=len, default=None)
    return {**models[best], "_prefix": best} if best else None


def api_price(model: str) -> tuple[float, float, float, float] | None:
    """(input, output, cache write, cache read) in USD per million tokens, or None for a model without a price."""
    entry = _price_entry(model)
    return tuple(float(entry[k]) for k in PRICE_FIELDS) if entry else None


def cost_note(unit: str = "the records are per section") -> str:
    """The cost column's caveat: the providers and dates of the prices that priced the costs so far, the override if
    one of its entries did, and the long-prompt limits of the models among them."""
    p = prices()
    used = p["used"].values()
    dates = ", ".join(sorted({f"{e['provider']} {e['_as_of']}" for e in used}))
    note = (f"{COST_COLUMN}: an estimate at API list prices ({dates or 'no priced model'}), not what a subscription "
            "costs")
    limits = []
    if any(prefix.startswith("claude-haiku-5-5") for prefix in p["used"]):
        limits.append("Haiku 5.5 at its rate for prompts up to 100K tokens")
    if any(prefix.startswith("gpt-") for prefix in p["used"]):
        limits.append("GPT models at their rates for prompts up to 272K tokens")
    if limits:
        note += "; " + " and ".join(limits) + f" ({unit}, not per request)"
    if any(e["_override"] for e in used):
        note += f"; the user's price override {p['override']} applied"
    return note


def api_cost(model: str, tok: dict) -> float | None:
    """The tokens' cost at API list prices in USD, or None for a model without a price."""
    entry = _price_entry(model)
    if entry is None:
        return None
    prices()["used"][entry["_prefix"]] = entry
    price = tuple(float(entry[k]) for k in PRICE_FIELDS)
    return sum((tok.get(k) or 0) * p for k, p in zip(TOKEN_KEYS, price)) / 1_000_000


def _token_cols(tok: dict | None) -> dict:
    if not isinstance(tok, dict):
        return {"calls": None, **{k: None for k in TOKEN_KEYS}, "total_tokens": None}
    return {"calls": tok.get("calls"), **{k: tok.get(k) for k in TOKEN_KEYS},
            "total_tokens": sum(tok.get(k) or 0 for k in TOKEN_KEYS)}


def _elapsed_cols(el: dict | None) -> dict:
    el = el if isinstance(el, dict) else {}
    cols = {k: el.get(k) for k in ("wall_s", "active_s", "review_wait_s", "pause_s")}
    # lead time without pauses: no pause measured (no transcript) counts as none
    cols["lead_s"] = None if cols["wall_s"] is None else cols["wall_s"] - (cols["pause_s"] or 0)
    return cols


def _models_cost(models: dict, unpriced: set[str]) -> float | None:
    """The sum over the models that have a price; None if there are no tokens at all."""
    if not models:
        return None
    total = 0.0
    for m, tok in models.items():
        c = api_cost(m, tok)
        if c is None:
            if _token_cols(tok)["total_tokens"]:
                unpriced.add(m)
        else:
            total += c
    return round(total, 6)


def metrics_rows(rec: dict, run: str, cost: bool, unpriced: set[str], outcome: str | None = None) -> list[dict]:
    """A schema-1 record as flat rows: one for the run, one per section, one per section and model."""
    five = rec.get("five_hour") or {}
    start5, end5 = five.get("start") or {}, five.get("end") or {}
    base = {
        "run": run, "repo": rec.get("repo"), "issue": rec.get("issue"), "verb": rec.get("verb"),
        "date": (rec.get("started_at") or "")[:10] or None, "started_at": rec.get("started_at"),
        "ended_at": rec.get("ended_at"), "finished": rec.get("finished"), "outcome": outcome,
        # an older record has no closure field: its steps give it; a marker has neither
        "closure": rec["closure"] if "closure" in rec else closure(rec["steps"]) if isinstance(rec.get("steps"), list)
        else None,
        "difficulty": rec.get("difficulty"),
        "review_rounds": rec.get("review_rounds"),
        "done_review_rounds": rec.get("done_review_rounds"),  # empty in records before #141
        "risk": rec.get("risk"),
        "size": rec.get("size"),
        "effort": rec.get("effort"),
        # None for a marker (no steps); a count for a record, 0 before the state existed
        "na_steps": None if not isinstance(rec.get("steps"), list) else
        sum(1 for st in rec["steps"] if isinstance(st, dict) and st.get("state") == "not_applicable"),
    }
    empty = {k: None for k in METRICS_COLUMNS}
    rows = [{**empty, **base, "kind": "run", **_elapsed_cols(rec.get("elapsed")), **_token_cols(rec.get("tokens")),
             "five_hour_start_at": start5.get("at"), "five_hour_start_pct": start5.get("percent_used"),
             "five_hour_end_at": end5.get("at"), "five_hour_end_pct": end5.get("percent_used")}]
    if cost:
        rows[0][COST_COLUMN] = _models_cost(rec.get("models") or {}, unpriced)
    for i, sec in enumerate(rec.get("sections") or []):
        if not isinstance(sec, dict):
            continue
        row = {**empty, **base, "kind": "section", "section": sec.get("title"), "section_index": i,
               **_elapsed_cols(sec.get("elapsed")), **_token_cols(sec.get("tokens"))}
        if cost:
            row[COST_COLUMN] = _models_cost(sec.get("models") or {}, unpriced)
        rows.append(row)
        for model, tok in sorted((sec.get("models") or {}).items()):
            mrow = {**empty, **base, "kind": "model", "section": sec.get("title"), "section_index": i,
                    "model": model, **_token_cols(tok)}
            if cost:
                c = api_cost(model, tok)
                mrow[COST_COLUMN] = round(c, 6) if c is not None else None
            rows.append(mrow)
    return rows


def _day(s: str) -> str:
    try:
        return datetime.strptime(s, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise SystemExit(f"not a date (YYYY-MM-DD): {s}")


OUTCOMES = ("finished", "unfinished", "aborted", "open")
STALE_HOURS = 24


def run_outcome(rec: dict, now: datetime, stale_hours: float) -> str | None:
    """`finished` / `unfinished` (a record, step 12 done or not), `aborted` (only the start marker, older than
    stale_hours), `open` (only the marker, still young: the run may be going on). None for a record from before
    the markers (no `stage`): it never had a marker, so it does not count in the abort rate."""
    stage = rec.get("stage")
    if stage == "started":
        try:
            start = parse_ts(rec.get("started_at") or "")
        except ValueError:
            return "aborted"
        return "aborted" if now - start >= timedelta(hours=stale_hours) else "open"
    if stage is None:
        return None
    return "finished" if rec.get("finished") is True else "unfinished"


def outcome_summary(rows: list[dict], stale_hours: float) -> str | None:
    """One line over the run rows' outcomes, with the abort rate: aborted / (finished + unfinished + aborted)."""
    n = Counter(r["outcome"] for r in rows if r["kind"] == "run" and r["outcome"])
    if not n:
        return None
    closed = n["finished"] + n["unfinished"] + n["aborted"]
    rate = f"abort rate {100 * n['aborted'] / closed:.0f}% of {closed}" if closed else "abort rate n/a"
    parts = [f"{n[k]} {k}" for k in OUTCOMES if n[k]]
    return (f"runs with a start marker: {', '.join(parts)} · {rate} (aborted = no record {stale_hours:g} h after "
            "the start; open = younger, not counted)")


def collect_metrics(kdir: Path, repo: str | None, since: str | None, until: str | None,
                    cost: bool, now: datetime | None = None,
                    stale_hours: float = STALE_HOURS) -> tuple[list[dict], list[str]]:
    """The rows of every schema-1 record under <kdir>/metrics/ that matches the filters, and the warnings.
    A start marker replaced by its run's record is gone; one whose run wrote its record under another start
    (same issue, a shared session) is dropped too, so a run counts once."""
    now = now or datetime.now(timezone.utc)
    rows: list[dict] = []
    warnings: list[str] = []
    unknown: Counter = Counter()
    unpriced: set[str] = set()
    root = kdir / "metrics"
    found: list[tuple[Path, dict]] = []
    for path in sorted(root.rglob("*.json")) if root.is_dir() else []:
        try:
            rec = json.loads(path.read_text(encoding="utf-8-sig"))  # a BOM reads like none, as in validate_kb.py (#124)
        except (OSError, ValueError) as e:
            warnings.append(f"skipped {path.relative_to(root)}: {e}")
            continue
        schema = rec.get("schema") if isinstance(rec, dict) else None
        if isinstance(schema, bool) or schema != METRICS_SCHEMA:
            unknown[json.dumps(schema)] += 1
            continue
        if repo and str(rec.get("repo") or "").lower() != repo.lower():
            continue
        day = (rec.get("started_at") or "")[:10]
        if (since and day < since) or (until and day > until):
            continue
        found.append((path, rec))

    def ident(r: dict) -> tuple[str, object]:
        return str(r.get("repo") or "").lower(), r.get("issue")

    recorded: dict[tuple[str, object], set[str]] = defaultdict(set)
    for _path, rec in found:
        if rec.get("stage") != "started":
            recorded[ident(rec)].update(x for x in rec.get("sessions") or [] if isinstance(x, str))
    for path, rec in found:
        if rec.get("stage") == "started" and recorded[ident(rec)] & set(rec.get("sessions") or []):
            continue
        rows += metrics_rows(rec, path.relative_to(root).with_suffix("").as_posix(), cost, unpriced,
                             run_outcome(rec, now, stale_hours))
    for schema, n in sorted(unknown.items()):
        warnings.append(f"skipped {n} record(s) with an unknown schema ({schema})")
    if unpriced:
        warnings.append(f"no API price for {', '.join(sorted(unpriced))}: their tokens are not in {COST_COLUMN}")
    order = {"run": 0, "section": 1, "model": 2}
    rows.sort(key=lambda r: (r["started_at"] or "", r["run"], order[r["kind"]], r["section_index"] or 0,
                             r["model"] or ""))
    return rows, warnings


PORTFOLIO_COLUMNS = (
    "repo", "runs", "recorded", "finished", "aborted", "abort_rate", "median_lead_s", "p90_lead_s",
    "median_active_s", "median_tokens", "total_tokens", "median_review_rounds", "rework_rate",
    "first_date", "last_date",
)
PORTFOLIO_ALL = "(all)"


def _num(v) -> float | None:
    return None if v is None or v == "" or isinstance(v, bool) else float(v)


def _quantile(xs: list[float], q: float) -> float | None:
    """The q-quantile with linear interpolation between the closest ranks, None for no values."""
    if not xs:
        return None
    xs = sorted(xs)
    pos = (len(xs) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def portfolio_line(repo: str, runs: list[dict], cost: bool) -> dict:
    """One repository's (or every repository's) summary over its run rows. Lead, active time and tokens come from
    runs with a record (not `aborted` / `open`); an empty cell is a gap, not a zero."""
    rec = [r for r in runs if r["outcome"] not in ("aborted", "open")]
    n = Counter(r["outcome"] for r in runs)
    closed = n["finished"] + n["unfinished"] + n["aborted"]

    def vals(key: str) -> list[float]:
        return [x for x in (_num(r.get(key)) for r in rec) if x is not None]

    def whole(x: float | None) -> int | None:
        return None if x is None else round(x)

    rounds = vals("review_rounds")
    tokens = vals("total_tokens")
    lead = vals("lead_s")
    dates = sorted(r["date"] for r in runs if r.get("date"))
    line = {
        "repo": repo, "runs": len(runs), "recorded": len(rec),
        "finished": sum(1 for r in rec if r.get("finished") is True), "aborted": n["aborted"],
        "abort_rate": round(n["aborted"] / closed, 4) if closed else None,
        "median_lead_s": whole(_quantile(lead, 0.5)), "p90_lead_s": whole(_quantile(lead, 0.9)),
        "median_active_s": whole(_quantile(vals("active_s"), 0.5)),
        "median_tokens": whole(_quantile(tokens, 0.5)), "total_tokens": int(sum(tokens)) if tokens else None,
        "median_review_rounds": _quantile(rounds, 0.5),
        "rework_rate": round(sum(1 for x in rounds if x >= 2) / len(rounds), 4) if rounds else None,
        "first_date": dates[0] if dates else None, "last_date": dates[-1] if dates else None,
    }
    if cost:
        c = vals(COST_COLUMN)
        line[COST_COLUMN] = round(sum(c), 2) if c else None
    return line


def portfolio(rows: list[dict], cost: bool) -> list[dict]:
    """The portfolio: one line per repository (most runs first, then by name) and a last `(all)` line."""
    runs = [r for r in rows if r["kind"] == "run"]
    by: dict[str, list[dict]] = defaultdict(list)
    for r in runs:
        by[str(r["repo"] or "").lower()].append(r)
    lines = [portfolio_line(repo, rs, cost) for repo, rs in sorted(by.items(), key=lambda kv: (-len(kv[1]), kv[0]))]
    if runs:
        lines.append(portfolio_line(PORTFOLIO_ALL, runs, cost))
    return lines


def _fmt_duration(s) -> str:
    if s is None:
        return "—"
    m = round(s / 60)
    return f"{m // 60} h {m % 60:02d} min" if m >= 60 else f"{m} min"


def _fmt_tokens(t) -> str:
    if t is None:
        return "—"
    return f"{t / 1e6:.1f}M" if t >= 1e6 else f"{t / 1e3:.0f}K" if t >= 1e3 else str(int(t))


def portfolio_text(lines: list[dict], cost: bool) -> str:
    """The portfolio as an aligned table for a terminal."""
    def pct(x) -> str:
        return "—" if x is None else f"{100 * x:.0f}%"

    head = ["repo", "runs", "fin", "abort", "lead p50", "lead p90", "active p50", "tokens p50", "tokens",
            "rounds p50", "2+ rounds", "from", "to"] + (["cost (API est.)"] if cost else [])
    body = []
    for x in lines:
        cells = [x["repo"], str(x["runs"]), str(x["finished"]), pct(x["abort_rate"]),
                 _fmt_duration(x["median_lead_s"]), _fmt_duration(x["p90_lead_s"]),
                 _fmt_duration(x["median_active_s"]), _fmt_tokens(x["median_tokens"]), _fmt_tokens(x["total_tokens"]),
                 "—" if x["median_review_rounds"] is None else f"{x['median_review_rounds']:g}",
                 pct(x["rework_rate"]), x["first_date"] or "—", x["last_date"] or "—"]
        if cost:
            cells.append("—" if x[COST_COLUMN] is None else f"${x[COST_COLUMN]:,.2f}")
        body.append(cells)
    widths = [max(len(r[i]) for r in [head, *body]) for i in range(len(head))]

    def fmt(r: list[str]) -> str:
        return "  ".join(c.ljust(w) if i == 0 else c.rjust(w) for i, (c, w) in enumerate(zip(r, widths))).rstrip()

    out = [fmt(head), "  ".join("-" * w for w in widths)]
    for i, r in enumerate(body):
        if r[0] == PORTFOLIO_ALL and i:
            out.append("  ".join("-" * w for w in widths))
        out.append(fmt(r))
    return "\n".join(out)


def cmd_metrics(a) -> int:
    kdir = Path(cfg()["knowledge_dir"])
    if not kdir.is_dir():
        print(f"no knowledge base at {kdir}: run /hga:init", file=sys.stderr)
        return 4
    since = _day(a.since) if a.since else None
    until = _day(a.until) if a.until else None
    rows, warnings = collect_metrics(kdir, a.repo, since, until, a.cost, stale_hours=a.stale_hours)
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    summary = outcome_summary(rows, a.stale_hours)
    if summary:
        print(f"note: {summary}", file=sys.stderr)
    if a.cost:
        print(f"note: {cost_note()}", file=sys.stderr)
    if a.by == "repo":
        rows = portfolio(rows, a.cost)
        columns = list(PORTFOLIO_COLUMNS) + ([COST_COLUMN] if a.cost else [])
        if a.format == "text":
            print(portfolio_text(rows, a.cost) if rows else "no runs")
            return 0
    elif a.format == "text":
        print("--format text needs --by repo", file=sys.stderr)
        return 2
    else:
        columns = list(METRICS_COLUMNS) + ([COST_COLUMN] if a.cost else [])
    if a.format == "csv":
        w = csv.DictWriter(sys.stdout, fieldnames=columns, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("true" if r[k] else "false") if isinstance(r[k], bool) else r[k] for k in columns})
    else:
        lines = [json.dumps({k: r[k] for k in columns}, ensure_ascii=False) for r in rows]
        print("[\n" + ",\n".join(lines) + "\n]" if lines else "[]")
    return 0


# --- agent usage on this machine (#151) --------------------------------------------------------

USAGE_BY = ("host", "model", "day")
USAGE_COLUMNS = ("host", "model", "day", "sessions", "calls", "input_tokens", "cache_read_input_tokens",
                 "cache_creation_input_tokens", "output_tokens", COST_COLUMN)
# Codex's cumulative totals (`token_count` events). Its input_tokens include the cached ones.
CODEX_FIELDS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens")


def codex_sessions_dir() -> Path:
    home = os.environ.get("CODEX_HOME")
    return (Path(home) if home else Path.home() / ".codex") / "sessions"


def codex_rollouts() -> list[Path]:
    """The Codex rollouts: `sessions`, and `archived_sessions` beside it (where Codex moves an archived one)."""
    sessions = codex_sessions_dir()
    return [f for d in (sessions, sessions.with_name("archived_sessions")) if d.is_dir()
            for f in sorted(d.rglob("rollout-*.jsonl"))]


def _maybe_in_period(f: Path, since: datetime | None) -> bool:
    """False for a log last written before the period: none of its events can be inside (logs are appended to)."""
    return since is None or _file_time(f) >= since


def usage_period(since: str | None, until: str | None) -> tuple[datetime | None, datetime | None]:
    """--since and --until (YYYY-MM-DD, both inclusive) as [start, end) in the configured time zone."""
    tz = local_tz()

    def midnight(day: str) -> datetime:
        return datetime.strptime(_day(day), "%Y-%m-%d").replace(tzinfo=tz)

    return (midnight(since) if since else None, midnight(until) + timedelta(days=1) if until else None)


def _time_or_none(s) -> datetime | None:
    try:
        return parse_ts(s) if isinstance(s, str) and s else None
    except ValueError:
        return None


def _file_time(path: Path) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)


def _in_period(t: datetime, since: datetime | None, until: datetime | None) -> bool:
    return (since is None or t >= since) and (until is None or t < until)


def _usage_add(parts: dict, tz: tzinfo, host: str, model: str, t: datetime, session: str, tok: dict) -> None:
    key = (host, model, t.astimezone(tz).strftime("%Y-%m-%d"))
    p = parts.setdefault(key, {"sessions": set(), "calls": 0, **{k: 0 for k in TOKEN_KEYS}})
    p["sessions"].add(session)
    p["calls"] += 1
    for k in TOKEN_KEYS:
        p[k] += tok.get(k) or 0


def claude_usage(parts: dict, tz: tzinfo, since, until, bad: Counter) -> None:
    """Every Claude Code session's API responses in the period, read as `tokens` reads them: each message id
    once (a response is written as several lines, and subagent transcripts repeat their parent's)."""
    if not PROJECTS_DIR.is_dir():
        return
    files = sorted(PROJECTS_DIR.glob("*/*.jsonl")) + sorted(PROJECTS_DIR.glob("*/*/subagents/*.jsonl"))
    seen: set[str] = set()
    for f in files:
        if not _maybe_in_period(f, since):
            continue
        session = f.parent.parent.name if f.parent.name == "subagents" else f.stem
        for o in read_jsonl(f, bad):
            got = assistant_usage(o)
            if got is None or got[0] in seen:
                continue
            mid, model, usage = got
            seen.add(mid)
            t = _time_or_none(o.get("timestamp")) or _file_time(f)
            if _in_period(t, since, until):
                _usage_add(parts, tz, "claude-code", model, t, session, usage)


def _codex_total(info: dict, key: str) -> dict | None:
    total = info.get(key)
    if not isinstance(total, dict):
        return None
    return {k: int(total.get(k) or 0) for k in CODEX_FIELDS}


def codex_usage(parts: dict, tz: tzinfo, since, until, bad: Counter, notes: list[str]) -> None:
    """Every Codex session's token use in the period, from its rollouts (`$CODEX_HOME/sessions` and
    `archived_sessions`). A rollout's `token_count` events carry cumulative totals, so each counts by its difference
    from the previous one (a repeated total adds nothing), at the model of the latest `turn_context` (a model switch
    splits the session) and on its own time, so a session crossing the period's edge counts only its part inside.
    The totals start again when one falls, or when an event's total equals its own last turn's use while the one
    before was not zero. An event already counted in another rollout (the same time and total: a forked or copied
    session replays its history) counts once. Without a time, an event counts at the session's last activity, and
    a note says so."""
    untimed = 0
    counted: set[tuple] = set()
    for f in codex_rollouts():
        if not _maybe_in_period(f, since):
            continue
        model, prev, last, events = "?", None, None, []
        for o in read_jsonl(f, bad):
            if not isinstance(o, dict):
                continue
            t = _time_or_none(o.get("timestamp"))
            if t and (last is None or t > last):
                last = t
            p = o.get("payload") if isinstance(o.get("payload"), dict) else {}
            if o.get("type") == "turn_context" and isinstance(p.get("model"), str) and p["model"]:
                model = p["model"]
            elif o.get("type") == "event_msg" and p.get("type") == "token_count":
                info = p.get("info") if isinstance(p.get("info"), dict) else {}
                try:
                    cur, turn = _codex_total(info, "total_token_usage"), _codex_total(info, "last_token_usage")
                except (TypeError, ValueError):
                    bad["lines"] += 1
                    continue
                if cur is None:
                    continue
                if prev and (any(cur[k] < prev[k] for k in CODEX_FIELDS)
                             or (cur == turn and cur != prev and any(prev.values()))):
                    prev = None  # the totals started again: this event's total is new use
                delta = {k: cur[k] - (prev[k] if prev else 0) for k in CODEX_FIELDS}
                prev = cur
                if not any(delta.values()):
                    continue
                if t is not None:
                    mark = (t, tuple(cur.values()))
                    if mark in counted:
                        continue
                    counted.add(mark)
                events.append((t, model, delta))
        if not events:
            continue
        last = last or _file_time(f)
        for t, m, d in events:
            if t is None:
                untimed += 1
                t = last
            if _in_period(t, since, until):
                _usage_add(parts, tz, "codex", m, t, f.stem, {
                    "input_tokens": max(d["input_tokens"] - d["cached_input_tokens"], 0),
                    "cache_read_input_tokens": d["cached_input_tokens"],
                    "cache_creation_input_tokens": d["cache_write_input_tokens"],
                    "output_tokens": d["output_tokens"],
                })
    if untimed:
        notes.append(f"{untimed} Codex usage event(s) without a timestamp counted at their session's last activity")


def usage_rows(since: datetime | None, until: datetime | None, by: str = "model") -> tuple[list[dict], list[str]]:
    """The machine's agent usage in [since, until) as rows of USAGE_COLUMNS, one per host (by host), per host and
    model (by model) or per host, model and day (by day); and the notes for stderr."""
    parts: dict = {}
    bad: Counter = Counter()
    notes: list[str] = []
    tz = local_tz()  # once: an unknown zone warns once, not per event
    claude_usage(parts, tz, since, until, bad)
    codex_usage(parts, tz, since, until, bad, notes)
    groups: dict = {}
    unpriced: set[str] = set()
    for (host, model, day), p in parts.items():
        key = (host, model if by in ("model", "day") else "", day if by == "day" else "")
        g = groups.setdefault(key, {"sessions": set(), "calls": 0, **{k: 0 for k in TOKEN_KEYS}, "cost": 0.0})
        g["sessions"] |= p["sessions"]
        g["calls"] += p["calls"]
        for k in TOKEN_KEYS:
            g[k] += p[k]
        cost = api_cost(model, p)
        if cost is None:
            unpriced.add(model)
            g["cost"] = None  # a part without a price leaves the row's cost empty, never a partial sum
        elif g["cost"] is not None:
            g["cost"] += cost
    rows = []
    for (host, model, day), g in sorted(groups.items()):
        rows.append({"host": host, "model": model, "day": day, "sessions": len(g["sessions"]), "calls": g["calls"],
                     **{k: g[k] for k in TOKEN_KEYS},
                     COST_COLUMN: None if g["cost"] is None else round(g["cost"], 6)})
    if unpriced and by == "host":
        notes.append("a host's cost is empty when one of its models has no price: --by model shows the priced ones")
    if bad["lines"]:
        notes.append(f"{bad['lines']} unreadable line(s) skipped (a session still writing, or a damaged log)")
    if unpriced:
        notes.append(f"no price for {', '.join(sorted(unpriced))}: its cost is left empty, not zero "
                     f"(a price can be added in {user_prices_path()})")
    return rows, notes


def usage_text(rows: list[dict], by: str) -> str:
    keys = ["host"] + (["model"] if by in ("model", "day") else []) + (["day"] if by == "day" else [])
    head = keys + ["sessions", "calls", "input", "cache read", "cache write", "output", "cost (API est.)"]
    body = [[r[k] or "—" for k in keys] + [str(r["sessions"]), str(r["calls"])]
            + [_fmt_tokens(r[k]) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
                                           "output_tokens")]
            + ["—" if r[COST_COLUMN] is None else f"${r[COST_COLUMN]:,.2f}"] for r in rows]
    widths = [max(len(r[i]) for r in [head, *body]) for i in range(len(head))]

    def fmt(r: list[str]) -> str:
        return "  ".join(c.ljust(w) if i < len(keys) else c.rjust(w)
                         for i, (c, w) in enumerate(zip(r, widths))).rstrip()

    return "\n".join([fmt(head), "  ".join("-" * w for w in widths), *map(fmt, body)])


def cmd_usage(a) -> int:
    since, until = usage_period(a.since, a.until)
    if since and until and until <= since:
        print("--until is before --since", file=sys.stderr)
        return 2
    rows, notes = usage_rows(since, until, a.by)
    for n in notes:
        print(f"note: {n}", file=sys.stderr)
    if rows:
        print(f"note: {cost_note('the rows are per day and model')}", file=sys.stderr)
    if a.format == "text":
        print(usage_text(rows, a.by) if rows else "no usage in the period")
    elif a.format == "csv":
        w = csv.DictWriter(sys.stdout, fieldnames=list(USAGE_COLUMNS), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    else:
        lines = [json.dumps(r, ensure_ascii=False) for r in rows]
        print("[\n" + ",\n".join(lines) + "\n]" if lines else "[]")
    return 0


# --- workflow status: project board or labels ----------------------------------------------------

ITEMS_Q = """
query($owner:String!,$name:String!,$num:Int!,$field:String!){repository(owner:$owner,name:$name){
  issue(number:$num){ id state stateReason title labels(first:30){nodes{name}} projectItems(first:10){nodes{
    id project{id number title}
    fieldValueByName(name:$field){... on ProjectV2ItemFieldSingleSelectValue{name optionId}}
  }}}}}
"""

FIELD_Q = """
query($pid:ID!,$field:String!){node(id:$pid){... on ProjectV2{field(name:$field){
  ... on ProjectV2SingleSelectField{id options{id name}}}}}}
"""

PROJECTS_Q = """
query($owner:String!){repositoryOwner(login:$owner){
  ... on ProjectV2Owner{projectsV2(first:50){nodes{id number title}}}}}
"""

CANONICAL = {"todo": "todo", "in progress": "in_progress", "in_progress": "in_progress",
             "in review": "in_review", "in_review": "in_review", "done": "done"}
# The status names without a board (labels): label_status's answers, by canonical key. There is no Done label:
# without a board, the issue's closing (or labels.closing) is Done, and in_review stays until then.
LABEL_STATUSES = {"todo": "Todo", "in_progress": "In Progress", "in_review": "In Review"}


def canonical_status(s: str) -> str:
    key = CANONICAL.get(s.strip().lower())
    if key is None:
        raise SystemExit(f"unknown status: {s} (use Todo, \"In Progress\", \"In Review\" or Done)")
    return key


def status_field() -> str:
    return cfg()["github"]["fields"]["status"]


def issue_items(repo: str, num: int) -> dict:
    owner, name = split_repo(repo)
    issue = via_rest(
        lambda: gql(ITEMS_Q, owner=owner, name=name, num=num, field=status_field())["repository"]["issue"],
        lambda: rest_issue(repo, num),
    )
    if issue is None:
        raise SystemExit(f"no such issue: {repo}#{num}")
    return issue


def label_names(issue: dict) -> set[str]:
    return {x["name"] for x in ((issue.get("labels") or {}).get("nodes") or [])}


def label_status(labels: set[str]) -> str:
    lab = cfg()["labels"]
    if lab["in_review"] in labels:
        return LABEL_STATUSES["in_review"]
    if lab["in_progress"] in labels:
        return LABEL_STATUSES["in_progress"]
    return LABEL_STATUSES["todo"]


def board_item(issue: dict, project: str) -> dict | None:
    """The issue's item on the board, or None if it is not on it."""
    return next((n for n in project_items(issue, project) if n["project"]["title"] == project), None)


def ensure_label(repo: str, name: str, color: str, desc: str, existing: set[str] | None = None) -> None:
    if existing is None:
        existing = repo_label_names(repo)
    if name not in existing:
        create_label(repo, name, color, desc)


def cmd_status(a) -> int:
    issue = issue_items(a.repo, a.num)
    project = project_name(a)
    print(f"{a.repo}#{a.num}: {issue['title']}")
    print(f"  issue state: {issue['state']}" + (f" ({issue['stateReason']})" if issue.get("stateReason") else ""))
    labels = label_names(issue)
    closing = closing_label()
    if closing and closing in labels:
        print(f"  closing label: {closing} (closed by the maintainer)")
    if not project:
        print(f"  Status: {label_status(labels)} (labels; no project board configured)")
        return 0
    nodes = project_items(issue, project)
    if not any(n["project"]["title"] == project for n in nodes):
        print(f"  (not on the \"{project}\" board — add it with: track)")
    for n in nodes:
        st = (n.get("fieldValueByName") or {}).get("name", "—")
        print(f"  board: {n['project']['title']} (#{n['project']['number']}) · Status: {st} · item: {n['id']}")
    return 0


def set_label_status(repo: str, num: int, status: str) -> int:
    lab = cfg()["labels"]
    # Done keeps the in_review label: without a board, the issue's closing is what marks it finished.
    status = "in_review" if status == "done" else status
    want = {"todo": None, "in_progress": lab["in_progress"], "in_review": lab["in_review"]}[status]
    existing = repo_label_names(repo)
    if want:
        desc = "Being implemented (hga)" if status == "in_progress" else "Implemented, waiting for the maintainer (hga)"
        ensure_label(repo, want, "1d76db" if status == "in_progress" else "5319e7", desc, existing)
    edit_labels(repo, num, [want] if want else [],
                [x for x in (lab["in_progress"], lab["in_review"]) if x != want and x in existing])
    after = issue_items(repo, num)
    st = label_status(label_names(after))
    print(f"{repo}#{num} · Status: {st} (labels) · issue: {after['state']}")
    return 0 if canonical_status(st) == status else 4


def triage_labels_to_drop(status: str, labels: set[str]) -> list[str]:
    """When work starts, the triage verdict has done its job: the issue should not look ready and in progress."""
    return sorted(labels & set(TRIAGE_LABELS)) if status == "in_progress" else []


def drop_triage_labels(repo: str, num: int, status: str) -> None:
    drop = triage_labels_to_drop(status, label_names(issue_items(repo, num)))
    if drop:
        edit_labels(repo, num, [], drop)
        print(f"triage label removed: {', '.join(drop)}")


def cmd_status_set(a) -> int:
    status = canonical_status(a.status)
    project = project_name(a)
    item = None
    if project:
        # before any change: a board that cannot be read (GraphQL refused) or an issue not on it stops here, so
        # the triage label stays with an issue whose work could not start
        item = board_item(issue_items(a.repo, a.num), project)
        if item is None:
            print(f"the issue is not on the \"{project}\" board — add it first (track)", file=sys.stderr)
            return 4
    drop_triage_labels(a.repo, a.num, status)
    if not project:
        return set_label_status(a.repo, a.num, status)
    field = gql(FIELD_Q, pid=item["project"]["id"], field=status_field())["node"]["field"]
    if not field:
        print(f"no single-select \"{status_field()}\" field on \"{project}\"", file=sys.stderr)
        return 4
    want = cfg()["github"]["statuses"][status]
    opts = {o["name"].lower(): o["id"] for o in field["options"]}
    opt = opts.get(want.lower())
    if not opt:
        print(f"unknown status: {want} (available: {', '.join(o['name'] for o in field['options'])})", file=sys.stderr)
        return 4
    gh(
        "project", "item-edit", "--id", item["id"], "--project-id", item["project"]["id"],
        "--field-id", field["id"], "--single-select-option-id", opt,
    )
    after = issue_items(a.repo, a.num)
    st = next(
        ((n.get("fieldValueByName") or {}).get("name") for n in after["projectItems"]["nodes"] if n["id"] == item["id"]),
        None,
    )
    print(f"{a.repo}#{a.num} · {project} · Status: {st} · issue: {after['state']}")
    return 0 if (st or "").lower() == want.lower() else 4


def cmd_track(a) -> int:
    project = project_name(a)
    if project:
        issue = issue_items(a.repo, a.num)
        if not any(n["project"]["title"] == project for n in project_items(issue, project)):
            owner, _name = split_repo(a.repo)
            proj = owner_project(owner, project)
            if proj is None:
                print(f"no \"{project}\" project for {owner}", file=sys.stderr)
                return 4
            gh(
                "project", "item-add", str(proj["number"]), "--owner", owner,
                "--url", f"https://github.com/{a.repo}/issues/{a.num}",
            )
    return cmd_status_set(a)


# --- claim check: before the claim, and the read-back after it -----------------------------------

# The claim comment's machine-read first words (whatever the configured language), and its session tag.
CLAIM_RE = re.compile(r"^\s*Claimed\s*·", re.I)
SESSION_TAG_RE = re.compile(r"·\s*session\s+([0-9A-Za-z_-]{4,})", re.I)
CLAIM_RECENT_H = 24  # a claim comment this recent counts as taken in the check before the claim
CLAIM_MARGIN_S = 60  # the read-back window starts this much before the check (clock skew)
CLAIM_SETTLE_S = 3  # the read-back waits this long, so a parallel claim posted just now is listed
VERIFY_VERBS = ("verify", "re-verify")
EXIT_TAKEN = 5


def session_tag(sid: str | None = None) -> str | None:
    """This session's tag in the claim line: the session id's first 8 characters."""
    sid = sid if sid is not None else os.environ.get("CLAUDE_CODE_SESSION_ID")
    return sid[:8] if sid else None


def parse_claims(comments: list[dict]) -> list[dict]:
    """The issue's claim comments, oldest first (GitHub's time, then its comment id for the same second).
    A withdrawn claim is edited to start with "Withdrawn", so it is no longer listed."""
    out = []
    for c in comments:
        body = c.get("body") or ""
        if not CLAIM_RE.match(body):
            continue
        tag = SESSION_TAG_RE.search(body.splitlines()[0])
        out.append({"id": c.get("id"), "at": parse_ts(c["created_at"]), "author": c.get("user") or "?",
                    "url": c.get("url") or "", "session": tag.group(1)[:8] if tag else None})
    return sorted(out, key=lambda c: (c["at"], c["id"] or 0))


def status_key(status: str | None) -> str | None:
    """The workflow key (todo / in_progress / in_review / done) of a board or label status, by the configured
    names. When in_review and done share a name, either key comes back: callers treat the two alike."""
    if not status:
        return None
    s = status.strip().lower()
    return {v.lower(): k for k, v in cfg()["github"]["statuses"].items()}.get(s) or CANONICAL.get(s)


def _claim_line(c: dict) -> str:
    who = c["author"] + (f", session {c['session']}" if c["session"] else "")
    return f"{_iso(c['at'])} by {who}: {c['url']}"


def claim_check(*, status: str | None, assignees: list[str], me: str | None, claims: list[dict],
                tag: str | None, now: datetime, verb: str | None = None,
                since: datetime | None = None) -> tuple[int, list[str]]:
    """The verdict and its lines. Without `since`: the check before the claim — taken if the issue is In
    Progress (Done too, unless the verb verifies), assigned to another account, or claimed by another session
    in the last 24 hours. With `since` (the read-back after the claim): the earliest claim posted since then
    wins; a later one withdraws."""
    if since is not None:
        window = [c for c in claims if c["at"] >= since]
        mine = next((c for c in window if tag and c["session"] == tag), None)
        if mine is None:
            return 4, [f"Verdict: no claim of this session (session {tag}) since {_iso(since)} — post it first"]
        lines = [f"Your claim: {mine['url']} (comment id {mine['id']})"]
        key = (mine["at"], mine["id"] or 0)
        earlier = [c for c in window if not (tag and c["session"] == tag) and (c["at"], c["id"] or 0) < key]
        if earlier:
            first = earlier[0]
            return EXIT_TAKEN, lines + [f"Earlier claim: {_claim_line(first)}",
                                        f"Verdict: later — withdraw your claim and stop ({first['author']} was first)"]
        return 0, lines + ["Verdict: first — the issue is yours"]
    own = [c for c in claims if tag and c["session"] == tag]
    if own:
        # A resumed run: its claim holds only if no other session's claim within a day before it stands — the
        # run may have died between its claim and the read-back, while the other session won.
        mine = own[0]
        key = (mine["at"], mine["id"] or 0)
        lines = [f"Your claim: {mine['url']} (comment id {mine['id']})"]
        earlier = [c for c in claims if c["session"] != tag and (c["at"], c["id"] or 0) < key
                   and mine["at"] - c["at"] <= timedelta(hours=CLAIM_RECENT_H)]
        if earlier:
            first = earlier[0]
            return EXIT_TAKEN, lines + [f"Earlier claim: {_claim_line(first)}",
                                        f"Verdict: later — withdraw your claim and stop ({first['author']} was first)"]
        return 0, lines + ["Verdict: yours — this session claimed it first; continue"]
    reasons = []
    state = status_key(status)
    if state == "in_progress":
        reasons.append(f"Status {status}")
    elif state in ("in_review", "done") and (verb or "").lower() not in VERIFY_VERBS:
        reasons.append(f"Status {status} (implemented; only verify / re-verify take it)")
    other_accounts = [x for x in assignees if not me or x.lower() != me.lower()]
    if other_accounts:
        reasons.append(f"assigned to {', '.join(other_accounts)}")
    others = [c for c in claims if not (tag and c["session"] == tag)]
    recent = [c for c in others if now - c["at"] <= timedelta(hours=CLAIM_RECENT_H)]
    if recent:
        reasons.append(f"claimed by {recent[-1]['author']} at {_iso(recent[-1]['at'])}")
    lines = [f"Status: {status or 'unknown'} · assignees: {', '.join(assignees) or 'none'} · claims: {len(claims)}"]
    lines += [f"  claim {_claim_line(c)}" for c in claims[-5:]]
    lines.append(f"Session: {tag or 'unknown (no CLAUDE_CODE_SESSION_ID)'}")
    start = now - timedelta(seconds=CLAIM_MARGIN_S)
    lines.append(f"Read back from: {start.timestamp():.0f} ({_iso(start)})")
    if reasons:
        return EXIT_TAKEN, lines + [f"Verdict: taken — {'; '.join(reasons)}"]
    return 0, lines + ["Verdict: free — claim it, then read it back"]


def workflow_status(issue: dict, project: str | None) -> str | None:
    """The status the workflow keeps: the board's Status field (None if not on the board), or the labels."""
    if not project:
        return label_status(label_names(issue))
    for n in project_items(issue, project):
        if n["project"]["title"] == project:
            return (n.get("fieldValueByName") or {}).get("name")
    return None


def cmd_claim_check(a) -> int:
    since = None
    if a.since:
        since = (datetime.fromtimestamp(float(a.since), local_tz()) if re.fullmatch(r"\d+(\.\d+)?", a.since)
                 else parse_ts(a.since))
        time.sleep(CLAIM_SETTLE_S)
    owner, name = split_repo(a.repo)
    issue = issue_items(a.repo, a.num)
    assignees = json.loads(gh("api", f"repos/{owner}/{name}/issues/{a.num}", "--jq", "[.assignees[].login]"))
    raw = gh("api", "--paginate", f"repos/{owner}/{name}/issues/{a.num}/comments", "--jq",
             ".[] | {id, created_at, body, user: .user.login, url: .html_url}")
    comments = [json.loads(ln) for ln in raw.splitlines() if ln.strip()]
    me = gh("api", "user", "--jq", ".login").strip() or None
    code, lines = claim_check(
        status=workflow_status(issue, project_name(a)), assignees=assignees, me=me, claims=parse_claims(comments),
        tag=session_tag(), now=datetime.now(local_tz()), verb=a.verb, since=since,
    )
    print(f"{a.repo}#{a.num}: {issue['title']} · issue: {issue['state']}")
    print("\n".join(lines))
    return code


# --- risk class: which gates a change needs ----------------------------------------------------

RISK_CLASSES = ("low", "standard", "high")
# The gates each track changes (the issue skill's gate matrix), printed with the class as its evidence. The track
# is the risk class, except a small standard change: the quick track (track()).
RISK_GATES = {
    "low": [
        "4 Decisions: not_applicable if nothing was decided",
        "5 Build + tests: the gate runs; new test cases not_applicable",
        "6 Live test: not_applicable (no runtime change)",
        "8 Review: one local round at low level, no bot",
        "11 Knowledge: not_applicable if nothing new was learned",
    ],
    "standard": ["every step as the skill describes it"],
    "quick": [
        "4 Decisions: not_applicable if nothing was decided",
        "8 Review: one local round at medium level, no bot",
        "11 Knowledge: not_applicable if nothing new was learned",
    ],
    "high": [
        "4 Decisions: the maintainer's decision is required",
        "5 Build + tests: the new tests must fail on the base",
        "6 Live test: required; only the maintainer can waive it",
        "7 PR: a rollback note",
        "8 Review: local at high level, and the bot if one is configured",
    ],
}


def glob_re(pattern: str) -> re.Pattern:
    """A file pattern as a regex: `**/` any folders (or none), `**` anything, `*` and `?` within one name."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + r"\Z")


def path_matches(path: str, pattern: str) -> bool:
    """Without "/" the pattern matches the file name anywhere; with "/", the path from the repository root."""
    target = path if "/" in pattern else path.rsplit("/", 1)[-1]
    return bool(glob_re(pattern.lstrip("/")).match(target))


def risk_patterns(repo: str) -> tuple[list[str], list[str], str]:
    """(low, high, high label) for the repository: its own low patterns replace the team's, its high ones add."""
    risk = cfg()["risk"]
    over = repo_entry(risk.get("repos"), repo)
    low = list(over["low_paths"]) if "low_paths" in over else list(risk["low_paths"])
    high = list(risk["high_paths"]) + [p for p in over.get("high_paths") or [] if p not in risk["high_paths"]]
    return low, high, risk["high_label"]


def classify_risk(files: list[str], low: list[str], high: list[str], labels: set[str],
                  high_label: str) -> tuple[str, list[dict], list[str]]:
    """The class, each file's match ({file, kind: high | low | other, pattern}) and the reasons."""
    rows, reasons = [], []
    for f in files:
        h = next((p for p in high if path_matches(f, p)), None)
        lo = None if h else next((p for p in low if path_matches(f, p)), None)
        rows.append({"file": f, "kind": "high" if h else "low" if lo else "other", "pattern": h or lo})
    if any(lab.lower() == high_label.lower() for lab in labels):
        reasons.append(f"label {high_label}")
    hits = [r for r in rows if r["kind"] == "high"]
    if hits:
        reasons.append(f"{len(hits)} file(s) match a high pattern")
    if reasons:
        return "high", rows, reasons
    if rows and all(r["kind"] == "low" for r in rows):
        return "low", rows, ["every file matches a low pattern"]
    other = [r["file"] for r in rows if r["kind"] == "other"]
    return "standard", rows, [f"{len(other)} file(s) match no low pattern"]


SIZE_CLASSES = ("small", "medium", "large")


def track(cls: str, size: str) -> str:
    """Which gates apply: the risk class's, or the quick track's for a small standard change."""
    return "quick" if (cls, size) == ("standard", "small") else cls


def classify_size(rows: list[dict], lines: dict[str, int], limits: dict) -> tuple[str, int, int]:
    """(class, files, changed lines), over the files classify_risk did not match to a low pattern."""
    files = [r["file"] for r in rows if r["kind"] != "low"]
    n = sum(lines.get(f, 0) for f in files)
    small, large = limits["small"], limits["large"]
    if len(files) > large["files"] or n > large["lines"]:
        return "large", len(files), n
    if len(files) <= small["files"] and n <= small["lines"]:
        return "small", len(files), n
    return "medium", len(files), n


def default_ref(wt: str) -> str:
    """origin's default branch as a ref (origin/main), from the checkout's origin/HEAD; a checkout without it (made
    with `remote add` + `fetch`) falls back on whichever of origin/main and origin/master exists."""
    head = git(wt, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    if head:
        return head
    return next((r for r in ("origin/main", "origin/master") if git(wt, "rev-parse", "--verify", "--quiet", r)), "origin/main")


def worktree_changes(wt: str, base: str | None) -> dict[str, int]:
    """The changed files, each with its changed lines (added + deleted; a binary file 0)."""
    def run(*args: str) -> str:
        res = subprocess.run(["git", "-C", wt, *args], capture_output=True, text=True, encoding="utf-8")
        if res.returncode != 0:
            raise RuntimeError(f"git {' '.join(args[:2])}…: {res.stderr.strip()[:300]}")
        return res.stdout

    mb = run("merge-base", base or default_ref(wt), "HEAD").strip()
    # The working tree against the merge base: committed, staged and unstaged changes; both names of a rename.
    # -z: the literal paths, NUL-separated; without it git quotes a non-ASCII name ("auth/entr\303\251e.py").
    # Each --numstat entry is "added<TAB>deleted<TAB>path", with "-" for both counts of a binary file.
    # ponytail: without renames a moved file counts all its lines twice; --find-renames if sizes come out too big
    out = {}
    for entry in run("diff", "--numstat", "--no-renames", "-z", mb).split("\0"):
        if entry:
            added, deleted, path = entry.split("\t", 2)
            out[path] = sum(int(x) for x in (added, deleted) if x.isdigit())
    for f in run("ls-files", "--others", "--exclude-standard", "-z").split("\0"):
        if f:
            try:
                out[f] = len((Path(wt) / f).read_text(encoding="utf-8").splitlines())
            except (OSError, UnicodeDecodeError):  # binary, or gone since
                out[f] = 0
    return out


def worktree_files(wt: str, base: str | None) -> list[str]:
    return sorted(worktree_changes(wt, base))


def pr_files_labels(repo: str, pr: int) -> tuple[dict[str, int], set[str]]:
    """The PR's changed files (both names of a rename; the old name with 0 lines), each with its changed lines,
    and its labels."""
    owner, name = split_repo(repo)
    raw = gh("api", "--paginate", f"repos/{owner}/{name}/pulls/{pr}/files", "--jq",
             '.[] | "\\(.changes)\\t\\(.filename)", (.previous_filename // empty | "0\\t\\(.)")')
    labels = issue_label_names(repo, pr, pr=True)
    files: dict[str, int] = {}
    for line in raw.splitlines():
        if line:
            n, path = line.split("\t", 1)
            files[path] = files.get(path, 0) + int(n)
    return dict(sorted(files.items())), labels


def issue_labels(repo: str, num: int) -> set[str]:
    return issue_label_names(repo, num)


def cmd_risk(a) -> int:
    if bool(a.worktree) == bool(a.pr):
        raise SystemExit("risk: give either --worktree <dir> or --pr <n>")
    labels: set[str] = set()
    if a.pr:
        files, labels = pr_files_labels(a.repo, a.pr)
        source = f"PR #{a.pr}"
    else:
        files = worktree_changes(a.worktree, a.base)
        source = f"worktree {a.worktree} since its merge base with {a.base or 'the default branch'}"
    if a.issue:
        labels |= issue_labels(a.repo, a.issue)
    low, high, high_label = risk_patterns(a.repo)
    cls, rows, reasons = classify_risk(sorted(files), low, high, labels, high_label)
    size, size_files, size_lines = classify_size(rows, files, cfg()["size"])
    trk = track(cls, size)
    if a.json:
        print(json.dumps({"repo": a.repo, "risk": cls, "reasons": reasons, "source": source, "files": rows,
                          "gates": RISK_GATES[trk], "size": size, "size_files": size_files,
                          "size_lines": size_lines, "track": trk}, ensure_ascii=False))
    else:
        print(f"Risk: {cls} · {'; '.join(reasons)} · {len(files)} file(s), {source}")
        for r in rows:
            print(f"  {r['kind']:<5} {r['file']}" + (f"  ({r['pattern']})" if r["pattern"] else ""))
        print(f"Size: {size} · {size_files} file(s), {size_lines} changed line(s) outside the low patterns")
        print(f"Track: {trk}")
        print("Gates: " + " · ".join(RISK_GATES[trk]))
    if not files:
        print("no changed file: nothing to classify", file=sys.stderr)
        return 4
    return 0


# --- step evidence: the gate's runs and the steps' facts, read by the issue pane's step tool -------

EVIDENCE_SCHEMA = 1
# The steps whose `done` the step tool accepts only with a passing, fresh record (hooks/issue-pane.tsx: VERIFIED).
EVIDENCE_STEPS = (3, 5, 7, 8, 9)
# The status step 9 sets, as a github.statuses key (without a board, the labels.in_review label).
REVIEW_STATUS = "in_review"
# A usage error of gate and evidence (sysexits' EX_USAGE): 1 is a failed fact, a gate passes its command's code.
EX_USAGE = 64


def evidence_file(repo: str, num: int) -> Path:
    """The step evidence record, next to the pane's state file: <owner>-<repo>-<n>.evidence.json."""
    return state_file(repo, num).with_suffix(".evidence.json")


def _stamp() -> str:
    # Milliseconds: the step tool compares it with the step's in_progress time, which is in milliseconds.
    return datetime.now(local_tz()).isoformat(timespec="milliseconds")


def load_evidence(repo: str, num: int) -> dict:
    path = evidence_file(repo, num)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError) as e:
        print(f"warning: unreadable evidence record {path} ({e}): starting a new one", file=sys.stderr)
        data = {}
    if not isinstance(data, dict) or data.get("schema") != EVIDENCE_SCHEMA:
        data = {}
    return {
        "schema": EVIDENCE_SCHEMA,
        "issue": f"{repo}#{num}",
        "gates": [g for g in data.get("gates") or [] if isinstance(g, dict)],
        "reviews": [r for r in data.get("reviews") or [] if isinstance(r, dict)],
        "steps": data["steps"] if isinstance(data.get("steps"), dict) else {},
        **({"done_review": data["done_review"]} if isinstance(data.get("done_review"), dict) else {}),
    }


def save_evidence(repo: str, num: int, data: dict) -> Path:
    """Atomic: the step tool never reads a half-written record. The temporary name does not end in .json, so the
    panes listing the folder skip it."""
    path = evidence_file(repo, num)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    os.replace(tmp, path)
    return path


def worktree_tree(wt: str) -> str | None:
    """The working tree's content as a git tree id — committed, staged, unstaged and untracked files (.gitignore
    applies) — through a copy of the index, so the real one is untouched. The gate runs before the commit (step 7),
    when HEAD alone is still the base: this tells which code it ran on."""
    index = git(wt, "rev-parse", "--path-format=absolute", "--git-path", "index")
    with tempfile.TemporaryDirectory() as d:
        tmp = os.path.join(d, "index")
        if index and os.path.isfile(index):
            # Its stat data spares re-hashing unchanged files. copy2 keeps the index's mtime: git re-hashes a file
            # changed in the same second as the index ("racily clean"), which a fresh mtime would hide.
            shutil.copy2(index, tmp)
        env = {**os.environ, "GIT_INDEX_FILE": tmp}
        for args in (("add", "-A"), ("write-tree",)):
            res = subprocess.run(["git", "-C", wt, *args], env=env, capture_output=True, text=True, encoding="utf-8")
            if res.returncode != 0:
                return None
        return res.stdout.strip() or None


def cmd_gate(a) -> int:
    command = a.command
    if not re.fullmatch(r"[^/\s]+/[^/\s]+", a.repo):
        print(f"gate: expected owner/repo, got: {a.repo}", file=sys.stderr)
        return EX_USAGE
    if not command:
        print("gate: give the gate's command after --, e.g. gate acme/web-app 42 --worktree ../web-app-42 -- npm test",
              file=sys.stderr)
        return EX_USAGE
    head = git(a.worktree, "rev-parse", "HEAD")
    if head is None:
        print(f"gate: not a git checkout: {a.worktree}", file=sys.stderr)
        return EX_USAGE
    started = _stamp()
    # A bare name is looked up on PATH (on Windows also npm.cmd and the like); a path runs as given, from the worktree.
    exe = command[0] if os.path.dirname(command[0]) else (shutil.which(command[0]) or command[0])
    try:
        # stdin closed: a gate is not interactive, and a command that asks for input must not hang the run
        code = subprocess.run([exe, *command[1:]], cwd=a.worktree, stdin=subprocess.DEVNULL).returncode
    except OSError as e:
        # Nothing ran, so there is no run to record: a recorded exit 127 would stand on this HEAD until a new commit.
        hint = (" — the whole command came as one word; pass its words separately (in zsh, `-- $cmd` does not split)"
                if len(command) == 1 and re.search(r"\s", command[0]) else "")
        print(f"gate: cannot run {command[0]}: {e}{hint} · not recorded", file=sys.stderr)
        return 127
    if code < 0:  # killed by a signal (POSIX): the shell's convention
        code = 128 - code
    # After the run: a file the gate itself writes (a report, a cache git does not ignore) is part of what step 5 sees.
    tree = worktree_tree(a.worktree)
    data = load_evidence(a.repo, a.num)
    data["gates"].append({"command": shlex.join(command), "exit": code, "started": started, "ended": _stamp(),
                          "head": head, "tree": tree})
    path = save_evidence(a.repo, a.num, data)
    print(f"gate: exit {code} · HEAD {head[:7]} · recorded in {path}", file=sys.stderr)
    return code


def evidence_digest(issue: str, step: int, entry: dict) -> str:
    """FNV-1a (32 bits, over UTF-16 code units) of the step entry's canonical JSON, with the issue and the step: the
    step tool recomputes it (hooks/issue-pane.tsx: digest), so a hand-edited entry, or one copied to another step or
    issue, does not pass. A check against mistakes, not a signature."""
    body = {k: v for k, v in entry.items() if k != "digest"}
    text = json.dumps({**body, "issue": issue, "step": step}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    h = 0x811C9DC5
    b = text.encode("utf-16-le", "surrogatepass")
    for i in range(0, len(b), 2):
        h = ((h ^ (b[i] | b[i + 1] << 8)) * 0x01000193) & 0xFFFFFFFF
    return f"fnv1a32:{h:08x}"


def fact(name: str, ok: bool, detail: str) -> dict:
    return {"name": name, "ok": bool(ok), "detail": detail}


def branch_base(wt: str, branch: str) -> str | None:
    """The commit the branch was created at (its oldest reflog entry), else its merge base with the default branch."""
    log = git(wt, "reflog", "show", "--format=%H", f"refs/heads/{branch}")
    if log:
        return log.splitlines()[-1]
    return git(wt, "merge-base", default_ref(wt), "HEAD")


def worktree_facts(repo: str, wt: str) -> list[dict]:
    dirs = git(wt, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    if dirs is None:
        return [fact("is_worktree", False, f"not a git checkout: {wt}")]
    git_dir, common = (dirs.splitlines() + ["", ""])[:2]
    have = github_repo(git(wt, "remote", "get-url", "origin") or "") or "no GitHub origin"
    linked = git_dir != common
    facts = [fact("is_worktree", linked and have.lower() == repo.lower(),
                  f"{'a linked worktree' if linked else 'the main checkout, not a worktree'} of {have}")]
    branch = git(wt, "symbolic-ref", "--quiet", "--short", "HEAD")
    if branch is None:
        return facts + [fact("branch_exists", False, "detached HEAD: no branch")]
    facts.append(fact("branch_exists", git(wt, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}") is not None,
                      f"branch {branch}"))
    ref = default_ref(wt)
    base = branch_base(wt, branch)
    on_default = base is not None and git(wt, "merge-base", "--is-ancestor", base, ref) is not None
    facts.append(fact("base_on_default", on_default,
                      f"base {base[:7]} {'is' if on_default else 'is not'} on {ref}" if base else f"no base commit for {branch}"))
    upstream = git(wt, "rev-parse", "--abbrev-ref", "--symbolic-full-name", f"{branch}@{{upstream}}")
    facts.append(fact("no_upstream", upstream is None, f"upstream {upstream}" if upstream else "no upstream"))
    return facts


def gate_facts(data: dict, wt: str, required: list[str] | None = None) -> list[dict]:
    """Every gate command's latest run on the worktree's HEAD and its current content has exit 0 (a gate may be
    several commands), and each required command (the repository's `gate` list) has such a run. A change after the
    run (a fix, a new file) needs a new run."""
    head = git(wt, "rev-parse", "HEAD")
    if head is None:
        return [fact("gate_passed_on_head", False, f"not a git checkout: {wt}")]
    tree = worktree_tree(wt)
    gates = data["gates"]
    latest: dict[str, dict] = {}
    for g in gates:
        if g.get("head") == head and g.get("tree") == tree:
            latest[str(g.get("command"))] = g
    if not latest:
        if not gates:
            last = " (run it through `HGA gate`)"
        elif gates[-1].get("head") != head:
            last = f"; the last one ran on HEAD {str(gates[-1].get('head'))[:7]}"
        else:
            last = "; the files changed since the last one"
        return [fact("gate_passed_on_head", False, f"no gate run on HEAD {head[:7]} with the current files{last}")]
    failed = [g for g in latest.values() if g.get("exit") != 0]
    missing = [c for c in required or [] if c not in latest]
    runs = ", ".join(f"`{g.get('command')}` exit {g.get('exit')}" for g in (failed or latest.values()))
    detail = f"{runs} on HEAD {head[:7]}"
    if missing:
        detail += f"; required but not run: {', '.join(f'`{c}`' for c in missing)}"
    elif required is None:
        detail += " (no required gate list: repos.<owner/repo>.gate)"
    else:
        detail += f" · all {len(required)} required"
    return [fact("gate_passed_on_head", not failed and not missing, detail)]


def pr_view(repo: str, pr: int) -> dict:
    def by_rest() -> dict:
        x = rest(f"repos/{repo}/pulls/{pr}") or {}
        state = "MERGED" if x.get("merged") or x.get("merged_at") else (x.get("state") or "").upper()
        return {"number": x.get("number"), "state": state, "headRefOid": (x.get("head") or {}).get("sha"),
                "baseRefName": (x.get("base") or {}).get("ref"), "body": x.get("body") or "",
                "closingIssuesReferences": closing_references(x.get("body") or "")}

    return via_rest(
        lambda: json.loads(gh("pr", "view", str(pr), "--repo", repo, "--json",
                              "number,state,headRefOid,baseRefName,body,closingIssuesReferences")),
        by_rest,
    )


def default_branch(repo: str) -> str:
    return via_rest(
        lambda: gh("repo", "view", repo, "--json", "defaultBranchRef", "--jq", ".defaultBranchRef.name").strip(),
        lambda: str((rest(f"repos/{repo}") or {}).get("default_branch") or ""),
    )


def closing_refs(repo: str, view: dict) -> list[int]:
    """The issues of this repository that the PR closes (closingIssuesReferences)."""
    owner, name = split_repo(repo)
    out = []
    for r in view.get("closingIssuesReferences") or []:
        rr = r.get("repository") or {}
        other = rr and (rr.get("name", "").lower() != name.lower()
                        or (rr.get("owner") or {}).get("login", "").lower() != owner.lower())
        if isinstance(r.get("number"), int) and not other:
            out.append(r["number"])
    return out


def pr_facts(repo: str, num: int, pr: int, wt: str, view: dict, partial: bool = False) -> list[dict]:
    head = git(wt, "rev-parse", "HEAD")
    pr_head = view.get("headRefOid") or ""
    facts = [
        fact("pr_open", view.get("state") == "OPEN", f"PR #{pr} is {view.get('state')}"),
        fact("pr_head_matches", head is not None and pr_head == head,
             f"PR head {pr_head[:7] or '(none)'}, worktree HEAD {head[:7] if head else '(not a git checkout)'}"),
    ]
    refs = closing_refs(repo, view)
    listed = ", ".join(f"#{n}" for n in refs) or "nothing"
    # Step 7.1's `Ref #n` cases: the maintainer's closing label, a PR that does only part of the issue, and a base
    # other than the default branch (GitHub's closing keyword works only there). The description says `Ref #n`.
    base = view.get("baseRefName") or ""
    why = ("labels.closing is set" if closing_label() else "a partial PR (--partial)" if partial
           else None if base == default_branch(repo) else f"base {base}, not the default branch")
    if why is None:
        facts.append(fact("pr_references_issue", num in refs, f"closingIssuesReferences: {listed}"))
        return facts
    # `Ref #n`, also as the skill's `**Ref:** #n` line
    said = re.search(rf"(?<![\w#])Ref[:*\s]+#{num}(?!\d)", view.get("body") or "", re.I) is not None
    closes_ok = not refs if closing_label() else num not in refs
    facts.append(fact("pr_references_issue", said and closes_ok,
                      f"{why}: the description {'says' if said else 'lacks'} `Ref #{num}`; it closes {listed}"))
    return facts


def ci_facts(repo: str, head: str) -> list[dict]:
    """The head's check runs and commit statuses: finished with success, skipped or neutral."""
    runs = gh("api", "--paginate", f"repos/{repo}/commits/{head}/check-runs", "--jq",
              '.check_runs[] | [.name, .status, (.conclusion // "")] | @tsv')
    statuses = gh("api", f"repos/{repo}/commits/{head}/status", "--jq", ".statuses[] | [.context, .state] | @tsv")
    pending, failed, passed = [], [], 0
    for ln in runs.splitlines():
        name, status, conclusion = (ln.split("\t") + ["", "", ""])[:3]
        if status != "completed":
            pending.append(name)
        elif conclusion in ("success", "skipped", "neutral"):  # what a required check accepts
            passed += 1
        else:
            failed.append(f"{name} ({conclusion})")
    for ln in statuses.splitlines():
        context, state = (ln.split("\t") + ["", ""])[:2]
        if state == "pending":
            pending.append(context)
        elif state == "success":
            passed += 1
        else:
            failed.append(f"{context} ({state})")
    if not (pending or failed or passed):
        # Allowed (a repository may have no CI), but not a pass: the report says "no CI", never "CI passed".
        return [fact("ci_finished", True, f"no CI: no check run or commit status on {head[:7]} — nothing passed")]
    detail = "; ".join(x for x in (f"failed: {', '.join(failed)}" if failed else "",
                                    f"pending: {', '.join(pending)}" if pending else "") if x)
    return [fact("ci_finished", not (pending or failed), detail or f"{passed} check(s) passed on {head[:7]}")]


def closed_review_fact(repo: str, pr: int, follow_up: int) -> dict:
    """A bot review closed by the maintainer (step 8, point 5): its follow-up issue is open and names the PR."""
    issue = via_rest(
        lambda: json.loads(gh("issue", "view", str(follow_up), "--repo", repo, "--json", "state,body")),
        lambda: (lambda x: {"state": (x.get("state") or "").upper(), "body": x.get("body") or ""})(
            rest(f"repos/{repo}/issues/{follow_up}") or {}),
    )
    named = re.search(rf"(?<![\w])#{pr}(?!\d)|/pull/{pr}(?!\d)", issue.get("body") or "") is not None
    return fact("bot_review_closed", issue.get("state") == "OPEN" and named,
                f"follow-up #{follow_up} is {issue.get('state')} and {'names' if named else 'does not name'} PR #{pr}")


def review_facts(repo: str, num: int, pr: int, data: dict, view: dict, closed_with: int | None = None) -> list[dict]:
    head = view.get("headRefOid") or ""
    s7 = data["steps"].get("7") or {}
    known = [(label, h) for label, h in (("the step-7 record", s7.get("head") if s7.get("ok") else None),
                                         ("the latest review", (data["reviews"][-1:] or [{}])[0].get("head"))) if h]
    match = next((label for label, h in known if h == head), None)
    if match:
        unchanged = fact("head_unchanged", True, f"PR head {head[:7]} = {match}")
    elif known:
        unchanged = fact("head_unchanged", False, f"PR head {head[:7]} changed since "
                         + ", ".join(f"{label} ({h[:7]})" for label, h in known) + ": run evidence --step 7 again")
    else:
        unchanged = fact("head_unchanged", False, "no passing step-7 record and no review entry: run evidence --step 7")
    facts = [unchanged, *ci_facts(repo, head), done_review_fact(data, pr, head)]
    provider = (cfg()["review"].get("provider") or "local").lower()
    if provider == "local":
        facts.append(fact("bot_review_clean", True, "review.provider local: no bot (the code-review result stays reported)"))
        return facts
    files, labels = pr_files_labels(repo, pr)
    low, high, high_label = risk_patterns(repo)
    cls, rows, _ = classify_risk(sorted(files), low, high, labels | issue_labels(repo, num), high_label)
    size, size_files, size_lines = classify_size(rows, files, cfg()["size"])
    if cls == "low":
        facts.append(fact("bot_review_clean", True, f"low class: no {provider} round"))
        return facts
    if track(cls, size) == "quick":
        facts.append(fact("bot_review_clean", True, f"quick track (standard, small: {size_files} file(s), "
                                                    f"{size_lines} line(s)): no {provider} round"))
        return facts
    if closed_with:
        facts.append(closed_review_fact(repo, pr, closed_with))
        return facts
    clean = any(r.get("head") == head and r.get("result") == "clean" and r.get("provider") == provider
                for r in data["reviews"])
    facts.append(fact("bot_review_clean", clean, f"{cls} class: {'a' if clean else 'no'} clean {provider} review of {head[:7]}"))
    return facts


def done_review_fact(data: dict, pr: int, head: str) -> dict:
    """Step 8: the fresh-context done review (#141) of this PR judged this head DONE, or the maintainer accepted its
    NOT DONE for this head. A verdict is about a commit, so it holds for that head whichever run or session recorded
    it; the run only scopes the round count."""
    dr = data.get("done_review")
    if not isinstance(dr, dict) or not dr.get("head"):
        return fact("done_review", False, "no done review recorded: run HGA done-review")
    if dr.get("pr") != pr:
        return fact("done_review", False, f"the done review is for PR #{dr.get('pr')}, not #{pr}")
    reviewed, verdict = dr["head"], dr.get("verdict")
    if dr.get("accepted_by_maintainer"):
        accepted = dr.get("accepted_head") or reviewed
        if accepted != head:
            return fact("done_review", False, f"the maintainer's acceptance is for {accepted[:7]}, the head is "
                                              f"{head[:7]}: a new done review, or their acceptance of this head")
        seen = "" if reviewed == head else f" (reviewed on {reviewed[:7]})"
        return fact("done_review", True, f"{verdict} on {head[:7]}{seen}, accepted by the maintainer")
    if reviewed != head:
        return fact("done_review", False, f"the done review is for {reviewed[:7]}, the head is {head[:7]}: "
                                          "review the new head again")
    if verdict == "DONE":
        return fact("done_review", True, f"DONE on {head[:7]}")
    return fact("done_review", False, f"{verdict} on {head[:7]}: a fix round, then the done review again "
                                      "(or the maintainer accepts it: --accepted-by-maintainer)")


# The answer's last line that starts with "verdict" is the verdict: exactly one of these, markdown, spaces and a
# closing period aside, or NOT DONE. Text a tool adds after it does not hide it; an earlier verdict line never counts.
VERDICT_RE = re.compile(r"verdict\s*:\s*(done|not done)\s*\.?", re.I)
# A criterion line whose status field (the one after C<i>) says "not checked"; a table row (`| C2 | not checked |`)
# too. "not checked" in a met or gap line's evidence does not count.
UNCHECKED_RE = re.compile(r"^[\s>*_`#|-]*(?:\d+[.)]\s*)?C(\d+)\b[\s*_`]*[·|:\-–—]+[\s*_`]*not\s+checked\b", re.I | re.M)


# "Could not check: C2, C5" — only the list right after the colon, not criteria an explanation mentions
COULD_NOT_RE = re.compile(r"^[\s>*_`#-]*could\s+not\s+check\b[^:\n]*:[\s*_`]*(C\d+(?:\s*(?:,|and)\s*C\d+)*)",
                          re.I | re.M)


def parse_done_review(text: str) -> tuple[str, bool, list[str]]:
    """(verdict, well-formed, unchecked criteria) from the reviewer's answer."""
    # a code fence or a markup-only line is no line of the answer: a fenced reply keeps its verdict. A struck-out
    # line (~~…~~) keeps its tildes, so it is no verdict line.
    lines = [t for t in (re.sub(r"\s+", " ", re.sub(r"[*_`#>]", "", ln)).strip() for ln in text.splitlines()) if t]
    last = next((ln for ln in reversed(lines) if re.match(r"verdict\b", ln, re.I)), "")
    m = VERDICT_RE.fullmatch(last)
    verdict = m.group(1).upper() if m else "NOT DONE"
    found = set(UNCHECKED_RE.findall(text))
    for line in COULD_NOT_RE.findall(text):  # the summary line names them too
        found.update(re.findall(r"\bC(\d+)\b", line))
    unchecked = sorted({f"C{n}" for n in found}, key=lambda c: int(c[1:]))
    return verdict, m is not None, unchecked


def current_run(repo: str, num: int) -> int | None:
    """The run the pane's state file is on (its startedAt, ms): done-review rounds count within one run."""
    try:
        v = json.loads(state_file(repo, num).read_text(encoding="utf-8")).get("startedAt")
    except (OSError, ValueError, AttributeError):
        return None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def done_review_rounds(repo: str, num: int, run: int | None = None) -> int | None:
    """The done review's rounds in this run (None if it recorded none, or only in another run)."""
    dr = load_evidence(repo, num).get("done_review")
    if not isinstance(dr, dict) or not isinstance(dr.get("rounds"), int):
        return None
    if run is None or dr.get("run") != run:  # a run nobody can name takes no other run's rounds
        return None
    return dr["rounds"]


def cmd_done_review(a) -> int:
    """Records the fresh-context done review's verdict for the head it reviewed (#141)."""
    if not re.fullmatch(r"[^/\s]+/[^/\s]+", a.repo):
        print(f"done-review: expected owner/repo, got: {a.repo}", file=sys.stderr)
        return EX_USAGE
    a.head = (a.head or "").lower()
    if not re.fullmatch(r"[0-9a-f]{7,40}", a.head):
        print(f"done-review: --head must be the reviewed commit's SHA, got: {a.head}", file=sys.stderr)
        return EX_USAGE
    try:
        text = Path(a.file).read_text(encoding="utf-8-sig")
    except OSError as e:
        print(f"done-review: cannot read {a.file}: {e}", file=sys.stderr)
        return EX_USAGE
    try:
        view = pr_view(a.repo, a.pr)
    except (RuntimeError, SystemExit, KeyError, ValueError) as e:
        print(f"done-review: cannot read PR #{a.pr}: {str(e) or type(e).__name__}", file=sys.stderr)
        return 4
    head = view.get("headRefOid") or ""
    if view.get("state") != "OPEN" or not head:
        print(f"done-review: PR #{a.pr} is {view.get('state') or 'unreadable'}, not an open PR with a head",
              file=sys.stderr)
        return 4
    head = head.lower()
    data = load_evidence(a.repo, a.num)
    prev = data.get("done_review") if isinstance(data.get("done_review"), dict) else {}
    run = current_run(a.repo, a.num)
    same = prev.get("pr") == a.pr and (prev.get("run") == run)
    rounds = prev.get("rounds") if same and isinstance(prev.get("rounds"), int) else 0
    # The maintainer accepts a verdict already recorded for this PR: no new review, no new round, and the reviewed
    # head, the verdict and the gaps stay as recorded — an acceptance never makes a commit "reviewed".
    acceptance_only = bool(a.accepted_by_maintainer)
    if acceptance_only:
        seen = prev.get("head") or ""
        if prev.get("pr") != a.pr or not seen or not seen.startswith(a.head):
            print(f"done-review: no done review of {a.head[:7]} is recorded for PR #{a.pr}: nothing accepted — "
                  "record the reviewer's verdict first", file=sys.stderr)
            return 5
        was = prev.get("accepted_head") if prev.get("accepted_by_maintainer") else None
        if was and was != head:  # an acceptance covers the head the maintainer saw, never a later push
            print(f"done-review: the maintainer accepted it for {was[:7]}, the PR's head is now {head[:7]}: "
                  "nothing recorded — a new done review of the new head", file=sys.stderr)
            return 5
    elif not head.startswith(a.head):
        print(f"done-review: the reviewer saw {a.head[:7]}, the PR's head is {head[:7]}: nothing recorded — "
              "review the current head", file=sys.stderr)
        return 5
    reviewed = head
    verdict, well_formed, unchecked = parse_done_review(text)
    if acceptance_only:  # the review's own run and rounds too: an acceptance moves no round into this run
        verdict, well_formed, unchecked = prev.get("verdict") or verdict, True, list(prev.get("unchecked") or [])
        rounds, run = prev.get("rounds") if isinstance(prev.get("rounds"), int) else 0, prev.get("run")
    elif prev.get("pr") == a.pr and prev.get("head") == head:
        # The same head again, in any run: a verdict is about a commit. Another verdict for a head already judged
        # is refused — a second reviewer, or a new run, is no way past a NOT DONE. Only a malformed answer may be
        # replaced, and never replaces a well-formed verdict (#148): recorded, it would let a DONE through next. A
        # retry of the same verdict in the same run is the same round; in a new run it is this run's.
        if prev.get("well_formed", True) and not well_formed:
            print(f"done-review: {head[:7]} already has a {prev.get('verdict')} verdict (round {prev.get('rounds')}), "
                  "and the answer's last line is not VERDICT: DONE or VERDICT: NOT DONE: nothing recorded",
                  file=sys.stderr)
            return 5
        if prev.get("well_formed", True) and (verdict, unchecked) != (prev.get("verdict"), prev.get("unchecked")):
            print(f"done-review: {head[:7]} already has a {prev.get('verdict')} verdict (round {prev.get('rounds')}): "
                  "nothing recorded — a fix round and a new head, or the maintainer's acceptance", file=sys.stderr)
            return 5
        if same:
            rounds -= 1
    data["done_review"] = {
        "verdict": verdict, "head": prev.get("head") if acceptance_only else reviewed, "pr": a.pr,
        "unchecked": unchecked, "well_formed": well_formed, "rounds": rounds if acceptance_only else rounds + 1,
        "accepted_by_maintainer": bool(a.accepted_by_maintainer),
        **({"accepted_head": head} if a.accepted_by_maintainer else {}),
        "run": run, "at": _stamp(),
    }
    path = save_evidence(a.repo, a.num, data)
    rec = data["done_review"]
    print(f"Done review: {verdict} · {rec['head'][:7]} · round {rec['rounds']}"
          + (f" · not checked: {', '.join(unchecked)}" if unchecked else "")
          + ("" if well_formed else " · malformed last line: counted as NOT DONE")
          + (f" · accepted by the maintainer for {head[:7]}" if a.accepted_by_maintainer else "")
          + f" · recorded in {path}")
    return 0 if verdict == "DONE" or a.accepted_by_maintainer else 1


def in_review_facts(repo: str, num: int) -> list[dict]:
    issue = issue_items(repo, num)
    project = cfg()["github"].get("project")
    if project:
        want = cfg()["github"]["statuses"][REVIEW_STATUS]
        item = board_item(issue, project)
        have = (item.get("fieldValueByName") or {}).get("name") if item else None
        ok = (have or "").lower() == want.lower()
        detail = f"{project}: Status {have or '— (not on the board)'}, step 9 sets {want}"
    else:
        want = LABEL_STATUSES[REVIEW_STATUS]
        have = label_status(label_names(issue))
        ok = have == want
        detail = f"labels: Status {have}, step 9 sets {want} (label {cfg()['labels']['in_review']})"
    return [fact("status_read_back", ok, detail), fact("issue_open", issue.get("state") == "OPEN", f"issue {issue.get('state')}")]


def cmd_evidence(a) -> int:
    need = {"worktree": a.step in (3, 5, 7), "pr": a.step in (7, 8)}
    if a.step not in EVIDENCE_STEPS:
        print(f"evidence: machine checks exist for steps {', '.join(map(str, EVIDENCE_STEPS))}, not {a.step}", file=sys.stderr)
        return EX_USAGE
    missing = [f"--{k}" for k, v in need.items() if v and not getattr(a, k)]
    if not re.fullmatch(r"[^/\s]+/[^/\s]+", a.repo):
        print(f"evidence: expected owner/repo, got: {a.repo}", file=sys.stderr)
        return EX_USAGE
    if missing:
        print(f"evidence: step {a.step} needs {' and '.join(missing)}", file=sys.stderr)
        return EX_USAGE
    data = load_evidence(a.repo, a.num)
    extra: dict = {}
    try:
        if a.step == 3:
            facts = worktree_facts(a.repo, a.worktree)
        elif a.step == 5:
            facts = gate_facts(data, a.worktree, gate_commands(cfg(), a.repo))
        elif a.step == 7:
            view = pr_view(a.repo, a.pr)
            facts = pr_facts(a.repo, a.num, a.pr, a.worktree, view, a.partial)
            extra = {"pr": a.pr, "head": view.get("headRefOid"), **({"partial": True} if a.partial else {})}
        elif a.step == 8:
            view = pr_view(a.repo, a.pr)
            facts = review_facts(a.repo, a.num, a.pr, data, view, a.closed_with)
            extra = {"pr": a.pr, "head": view.get("headRefOid"), **({"closed_with": a.closed_with} if a.closed_with else {})}
        else:
            facts = in_review_facts(a.repo, a.num)
    except (RuntimeError, SystemExit, KeyError, ValueError) as e:
        # A read that failed proves nothing: the step is recorded as not ok, so an earlier ok record cannot stand.
        facts = [fact("read", False, str(e) or type(e).__name__)]
    ok = all(f["ok"] for f in facts)
    entry = {"ok": ok, "at": _stamp(), "facts": facts, **extra}
    entry["digest"] = evidence_digest(data["issue"], a.step, entry)
    data["steps"][str(a.step)] = entry
    path = save_evidence(a.repo, a.num, data)
    for f in facts:
        print(f"{'ok' if f['ok'] else 'FAILED':<6} {f['name']} · {f['detail']}")
    print(f"Step {a.step}: {'every fact passed' if ok else 'a fact FAILED — fix the cause, then run evidence again'}"
          f" · recorded in {path}")
    return 0 if ok else 1


# --- issue metadata: type, Priority / Effort, iteration ------------------------------------------

META_Q = """
query($owner:String!,$name:String!,$num:Int!,$field:String!){repository(owner:$owner,name:$name){owner{__typename} issue(number:$num){
  id title issueType{name}
  issueFieldValues(first:20){nodes{... on IssueFieldSingleSelectValue{name field{... on IssueFieldSingleSelect{name}}}}}
  projectItems(first:10){nodes{id project{id title}
    fieldValueByName(name:$field){... on ProjectV2ItemFieldIterationValue{title iterationId}}}}
}}}
"""

META_BASIC_Q = """
query($owner:String!,$name:String!,$num:Int!,$field:String!){repository(owner:$owner,name:$name){owner{__typename} issue(number:$num){
  id title issueType{name}
  projectItems(first:10){nodes{id project{id title}
    fieldValueByName(name:$field){... on ProjectV2ItemFieldIterationValue{title iterationId}}}}
}}}
"""

ORG_META_Q = """
query($owner:String!){organization(login:$owner){
  issueTypes(first:20){nodes{id name}}
  issueFields(first:20){nodes{... on IssueFieldSingleSelect{id name options{id name}}}}
}}
"""

ORG_TYPES_Q = """
query($owner:String!){organization(login:$owner){issueTypes(first:20){nodes{id name}}}}
"""

ITERATION_Q = """
query($pid:ID!,$field:String!){node(id:$pid){... on ProjectV2{field(name:$field){
  ... on ProjectV2IterationField{id configuration{iterations{id title startDate duration}}}}}}}
"""


def issue_meta(repo: str, num: int) -> dict:
    """The issue with its type, issue fields and iteration; issue fields are optional (not every owner has them).
    `org` says whether the owner is an organization: only organizations have issue types and issue fields."""
    owner, name = split_repo(repo)
    field = cfg()["github"]["fields"]["iteration"]

    def by_graphql() -> tuple[dict, dict | None]:
        try:
            repository = gql(META_Q, owner=owner, name=name, num=num, field=field)["repository"]
            issue = repository["issue"]
        except RuntimeError as e:
            if graphql_refused(e):
                raise
            repository = gql(META_BASIC_Q, owner=owner, name=name, num=num, field=field)["repository"]
            issue = repository["issue"]
            if issue is not None:
                issue["issueFieldValues"] = None
        return repository, issue

    def by_rest() -> tuple[dict, dict | None]:
        # REST gives the type and the owner's kind; the issue fields are GraphQL only (issueFieldValues None: n/a)
        kind = ((rest(f"repos/{repo}") or {}).get("owner") or {}).get("type")
        x = rest_issue_row(repo, num)
        issue = gql_issue(x)
        issue["issueType"] = {"name": x["type"]["name"]} if isinstance(x.get("type"), dict) else None
        issue["issueFieldValues"] = None
        issue["rest"] = True
        return {"owner": {"__typename": kind}}, issue

    repository, issue = via_rest(by_graphql, by_rest)
    if issue is None:
        raise SystemExit(f"no such issue: {repo}#{num}")
    issue["org"] = repository["owner"]["__typename"] == "Organization"
    return issue


def meta_line(repo: str, num: int, issue: dict, project: str | None) -> dict[str, str]:
    names = cfg()["github"]["fields"]
    if not issue["org"] or issue.get("issueFieldValues") is None:
        fields: dict = {}
        no_fields = True
    else:
        fields = {
            (v.get("field") or {}).get("name"): v.get("name")
            for v in issue["issueFieldValues"]["nodes"] if v.get("name")
        }
        no_fields = False
    item = next((n for n in project_items(issue, project) if n["project"]["title"] == project), None) if project else None
    it = (item or {}).get("fieldValueByName") or {}
    got = {
        "type": "n/a" if not issue["org"] else (issue.get("issueType") or {}).get("name") or "—",
        "priority": "n/a" if no_fields else fields.get(names["priority"]) or "—",
        "effort": "n/a" if no_fields else fields.get(names["effort"]) or "—",
        "iteration": "n/a" if not project else it.get("title") or ("—" if item else "not on the board"),
    }
    print(f"{repo}#{num} · Type: {got['type']} · Priority: {got['priority']} · Effort: {got['effort']}"
          f" · Iteration: {got['iteration']}")
    return got


def current_iteration(iterations: list[dict], today=None) -> dict | None:
    today = today or datetime.now(local_tz()).date()
    for it in iterations:
        start = datetime.strptime(it["startDate"], "%Y-%m-%d").date()
        if start <= today < start + timedelta(days=it["duration"]):
            return it
    return None


def cmd_meta(a) -> int:
    issue = issue_meta(a.repo, a.num)
    owner, _name = split_repo(a.repo)
    project = project_name(a)
    names = cfg()["github"]["fields"]
    want: dict[str, str] = {}
    # Fields meta_line reports as n/a: setting one is a no-op with a note, not a failure.
    if not issue["org"]:
        na, why = ("type", "priority", "effort"), f"{owner} is not an organization: Type, Priority and Effort are n/a"
    elif issue.get("issueFieldValues") is None:
        na, why = ("priority", "effort"), (
            "issue fields need GitHub GraphQL, which this environment refuses: Priority and Effort are n/a"
            if issue.get("rest") else f"issue fields are not available for {owner}: Priority and Effort are n/a")
    else:
        na, why = (), ""
    unset = [f"--{k}" for k in na if getattr(a, k)]
    if unset:
        print(f"{why} — {', '.join(unset)} not set", file=sys.stderr)
        for k in na:
            setattr(a, k, None)
    if issue.get("rest") and project:
        # before any change: the read-back needs the board, which REST cannot read
        raise RuntimeError(BOARD_NEEDS_GRAPHQL.format(project=project))
    if a.type and issue.get("rest"):
        # REST sets an issue type by its name; GitHub refuses one the organization does not have (the list of the
        # organization's types is not readable where GraphQL is refused)
        try:
            done = json.loads(gh("api", "-X", "PATCH", f"repos/{a.repo}/issues/{a.num}", "-f", f"type={a.type}") or "{}")
        except RuntimeError as e:
            print(f"could not set type {a.type}: {e} — use one of {owner}'s issue types", file=sys.stderr)
            return 4
        want["type"] = (done.get("type") or {}).get("name") or a.type
        a.type = None
    if a.type or a.priority or a.effort:
        try:
            org = gql(ORG_META_Q, owner=owner).get("organization")
        except RuntimeError:
            org = gql(ORG_TYPES_Q, owner=owner).get("organization") if a.type else None
        if org is None:
            print(f"{owner} is not an organization: issue types and issue fields are not available", file=sys.stderr)
            return 4
        if a.type:
            types = {t["name"].lower(): t for t in org["issueTypes"]["nodes"]}
            t = types.get(a.type.lower())
            if t is None:
                print(f"unknown type: {a.type} (available: {', '.join(x['name'] for x in types.values()) or 'none'})",
                      file=sys.stderr)
                return 4
            gql("mutation($i:ID!,$t:ID!){updateIssueIssueType(input:{issueId:$i,issueTypeId:$t}){issue{id}}}",
                i=issue["id"], t=t["id"])
            want["type"] = t["name"]
        fields = {f["name"]: f for f in ((org.get("issueFields") or {}).get("nodes") or []) if f.get("name")}
        values = []
        for key, val in (("priority", a.priority), ("effort", a.effort)):
            if not val:
                continue
            f = fields.get(names[key])
            opt = next((o for o in (f or {}).get("options", []) if o["name"].lower() == val.lower()), None)
            if opt is None:
                have = ", ".join(o["name"] for o in (f or {}).get("options", []))
                print(f"unknown {names[key]}: {val} (available: {have or 'no such field'})", file=sys.stderr)
                return 4
            values.append(f'{{fieldId:{json.dumps(f["id"])},singleSelectOptionId:{json.dumps(opt["id"])}}}')
            want[key] = opt["name"]
        if values:
            gql(f"mutation($i:ID!){{setIssueFieldValue(input:{{issueId:$i,issueFields:[{','.join(values)}]}}){{issue{{id}}}}}}",
                i=issue["id"])
    if a.iteration:
        if not project:
            print("no project board configured: iterations are not available", file=sys.stderr)
            return 4
        item = next((n for n in project_items(issue, project) if n["project"]["title"] == project), None)
        if item is None:
            print(f"the issue is not on the \"{project}\" board — first: track", file=sys.stderr)
            return 4
        field = gql(ITERATION_Q, pid=item["project"]["id"], field=names["iteration"])["node"]["field"]
        if not field:
            print(f"no iteration field \"{names['iteration']}\" on \"{project}\"", file=sys.stderr)
            return 4
        its = field["configuration"]["iterations"]
        it = current_iteration(its) if a.iteration == "current" else next((x for x in its if x["title"] == a.iteration), None)
        if it is None:
            print(f"no such iteration: {a.iteration} (available: {', '.join(x['title'] for x in its)})", file=sys.stderr)
            return 4
        gh("project", "item-edit", "--id", item["id"], "--project-id", item["project"]["id"],
           "--field-id", field["id"], "--iteration-id", it["id"])
        want["iteration"] = it["title"]
    got = meta_line(a.repo, a.num, issue_meta(a.repo, a.num), project)
    wrong = [k for k, v in want.items() if (got.get(k) or "").lower() != v.lower()]
    if wrong:
        print(f"did not take effect: {', '.join(wrong)}", file=sys.stderr)
        return 4
    return 0


# --- bot review --------------------------------------------------------------------------------

# Codex: a summary comment tracks the run; findings come as a PR review with inline comments, a clean
# run as an issue comment. Copilot and Greptile submit a PR review per run, tied to the reviewed commit.
PROVIDERS = {
    "codex": {"login": re.compile(r"codex", re.I), "request": ("comment", "@codex review")},
    "copilot": {"login": re.compile(r"copilot", re.I), "request": ("reviewer", "@copilot"),
                "rest_reviewer": "copilot-pull-request-reviewer[bot]"},
    "greptile": {"login": re.compile(r"greptile", re.I), "request": ("comment", "@greptileai")},
}

CODEX_SUMMARY_MARK = "codex-pull-request-review-summary"
CODEX_CLEAN_MARK = "Didn't find any major issues"
CODEX_STATUS_RE = re.compile(r"\*\*(Running|Completed|Failed|Error|Cancelled|Canceled|Skipped)\*\*", re.I)
CODEX_SHA_RE = re.compile(r"\|\s*`([0-9a-f]{7,40})`\s*\|")
CODEX_REVIEWED_RE = re.compile(r"\*\*Reviewed commit:\*\*\s*`([0-9a-f]{7,40})`")
PRIO_RES = (
    re.compile(r"!\[(P\d) Badge\]"),
    re.compile(r"\b(P[0-3])\b"),
    re.compile(r"\*\*(critical|high|medium|low|logic|style|syntax)\b", re.I),
)
MARKUP_RE = re.compile(r"</?sub>|\*\*|!\[[^\]]*\]\([^)]*\)")


def provider_of(a) -> str:
    p = (getattr(a, "provider", None) or cfg()["review"].get("provider") or "local").lower()
    if p not in REVIEW_PROVIDERS:
        raise SystemExit(f"unknown review provider: {p} (available: {', '.join(REVIEW_PROVIDERS)})")
    return p


def is_bot(c: dict, provider: str) -> bool:
    """The provider's bot: a Bot account (not a person whose name happens to contain the provider's)."""
    user = c.get("user") or {}
    return user.get("type") == "Bot" and bool(PROVIDERS[provider]["login"].search(user.get("login") or ""))


def severity_of(body: str) -> str:
    for rx in PRIO_RES:
        m = rx.search(body)
        if m:
            return m.group(1).upper() if m.group(1).lower().startswith("p") else m.group(1).lower()
    return "—"


def finding_title(body: str) -> str:
    lines = (MARKUP_RE.sub("", ln).strip() for ln in body.splitlines())
    return next((ln for ln in lines if ln), "")


def cmd_review_request(a) -> int:
    provider = provider_of(a)
    if provider == "local":
        print("review provider is local: run the code-review skill, there is no bot to ask")
        return 4
    kind, value = PROVIDERS[provider]["request"]
    if kind == "comment":
        via_rest(lambda: gh("pr", "comment", str(a.pr), "--repo", a.repo, "--body", value),
                 lambda: gh("api", "-X", "POST", f"repos/{a.repo}/issues/{a.pr}/comments", "-f", f"body={value}"))
    else:
        def by_rest() -> None:
            # REST names the review bot by its account; the answer's requested_reviewers proves the request
            bot = PROVIDERS[provider]["rest_reviewer"]
            done = json.loads(gh("api", "-X", "POST", f"repos/{a.repo}/pulls/{a.pr}/requested_reviewers",
                                 "-f", f"reviewers[]={bot}") or "{}")
            if not any(PROVIDERS[provider]["login"].search(u.get("login") or "")
                       for u in done.get("requested_reviewers") or []):
                raise RuntimeError(f"GitHub did not add {bot} as a reviewer of {a.repo}#{a.pr} — request the "
                                   f"{provider} review in the PR's page")

        via_rest(lambda: gh("pr", "edit", str(a.pr), "--repo", a.repo, "--add-reviewer", value), by_rest)
    print(f"review requested from {provider} on {a.repo}#{a.pr} ({value})")
    return 0


def codex_state(repo: str, pr: int) -> tuple[str | None, str | None]:
    comments = json.loads(gh("api", f"repos/{repo}/issues/{pr}/comments", "--paginate"))
    summ = [c for c in comments if is_bot(c, "codex") and CODEX_SUMMARY_MARK in (c.get("body") or "")]
    if not summ:
        return None, None
    body = summ[-1]["body"]
    st = CODEX_STATUS_RE.search(body)
    sha = CODEX_SHA_RE.search(body)
    return (st.group(1).capitalize() if st else None), (sha.group(1) if sha else None)


def bot_reviews(repo: str, pr: int, provider: str) -> list[dict]:
    reviews = json.loads(gh("api", f"repos/{repo}/pulls/{pr}/reviews", "--paginate"))
    return [r for r in reviews if is_bot(r, provider)]


def count_rounds(provider: str, reviews: list[dict], issue_comments: list[dict]) -> int:
    """Completed rounds: the bot's reviews (+ for Codex, its clean-result comments)."""
    if provider == "codex":
        with_findings = [r for r in reviews if CODEX_REVIEWED_RE.search(r.get("body") or "")]
        clean = [c for c in issue_comments if is_bot(c, "codex") and CODEX_CLEAN_MARK in (c.get("body") or "")]
        return len(with_findings) + len(clean)
    return len(reviews)


def wait_codex(a, head: str) -> tuple[int | None, str | None]:
    deadline = time.monotonic() + a.timeout_min * 60
    status = sha = None
    while time.monotonic() < deadline:
        status, sha = codex_state(a.repo, a.pr)
        if status and status != "Running" and sha and head.startswith(sha):
            break
        time.sleep(a.interval)
    else:
        print(f"timeout: codex status={status}, commit={sha}, expected head={head[:7]}")
        return 2, None
    print(f"Review (codex): {status} · commit {sha}")
    return (None if status == "Completed" else 3), sha


# A dismissed review is no result; a pending one is not submitted yet.
COUNTED_REVIEW_STATES = {"APPROVED", "COMMENTED", "CHANGES_REQUESTED"}


def head_reviews(reviews: list[dict], head: str) -> list[dict]:
    """The submitted reviews of the head commit (`head` is the full SHA, or the prefix --sha gave)."""
    return [r for r in reviews
            if r.get("state") in COUNTED_REVIEW_STATES and (r.get("commit_id") or "").startswith(head)]


def wait_review(a, provider: str, head: str) -> tuple[int | None, dict | None]:
    deadline = time.monotonic() + a.timeout_min * 60
    while time.monotonic() < deadline:
        done = head_reviews(bot_reviews(a.repo, a.pr, provider), head)
        if done:
            r = done[-1]
            print(f"Review ({provider}): {r.get('state', '?').title()} · commit {head[:7]}")
            return None, r
        time.sleep(a.interval)
    print(f"timeout: no {provider} review for head {head[:7]}")
    return 2, None


def record_review(a, provider: str, view: dict) -> None:
    """A clean bot review of the PR's head, in the issue's evidence record (step 8's check reads it): --issue, else
    the issues the PR closes. The head is the full SHA (review_facts compares full SHAs)."""
    head = view["headRefOid"]
    issues = [a.issue] if a.issue else closing_refs(a.repo, view)
    if not issues:
        print("note: the review is not recorded: the PR closes no issue of this repository (pass --issue <n>)",
              file=sys.stderr)
    for n in issues:
        data = load_evidence(a.repo, n)
        data["reviews"].append({"provider": provider, "head": head, "result": "clean", "at": _stamp()})
        print(f"Recorded: the clean {provider} review of {head[:7]} in {save_evidence(a.repo, n, data)}")


def cmd_review_wait(a) -> int:
    provider = provider_of(a)
    if provider == "local":
        print("review provider is local: the review is the code-review skill's rounds, there is nothing to wait for")
        return 4
    view = pr_view(a.repo, a.pr)
    head = view["headRefOid"]  # full: a prefix shared with another commit must not match its review
    if a.sha and not head.startswith(a.sha):
        print(f"review-wait: --sha {a.sha} is not the PR's head ({head[:7]}): nothing to wait for")
        return 6
    comments = review = None
    changes_requested = False
    if provider == "codex":
        code, sha = wait_codex(a, head)
        if code is not None:
            return code
        comments = json.loads(gh("api", f"repos/{a.repo}/issues/{a.pr}/comments", "--paginate"))
        clean = [c for c in comments if is_bot(c, "codex") and CODEX_CLEAN_MARK in (c.get("body") or "")
                 and sha in (c.get("body") or "")]
        # The reviewed commit is kept in original_commit_id; commit_id moves to the new head after a push
        inline = [
            c for c in json.loads(gh("api", f"repos/{a.repo}/pulls/{a.pr}/comments", "--paginate"))
            if is_bot(c, "codex") and (c.get("original_commit_id") or "").startswith(sha)
        ]
        clean_result = bool(clean) and not inline
    else:
        code, review = wait_review(a, provider, head)
        if code is not None:
            return code
        inline = [
            c for c in json.loads(gh("api", f"repos/{a.repo}/pulls/{a.pr}/comments", "--paginate"))
            if c.get("pull_request_review_id") == review["id"]
        ]
        # Requested changes without inline comments are findings in the review's body, not a clean result
        changes_requested = review.get("state") == "CHANGES_REQUESTED"
        clean_result = not inline and not changes_requested
    if comments is None:
        comments = json.loads(gh("api", f"repos/{a.repo}/issues/{a.pr}/comments", "--paginate"))
    rounds = count_rounds(provider, bot_reviews(a.repo, a.pr, provider), comments)
    if clean_result:
        print(f"Round: {rounds} · Result: no significant findings (👍)")
        record_review(a, provider, view)
        return 0
    if changes_requested and not inline:
        print(f"Round: {rounds} · Result: changes requested in the review's body, no inline findings"
              f" · {review.get('html_url') or ''}")
        for ln in (review.get("body") or "").strip().splitlines()[:20]:
            print(f"  {ln}")
    else:
        sev = Counter(severity_of(c.get("body") or "") for c in inline)
        sev_txt = ", ".join(f"{p}: {n}" for p, n in sorted(sev.items()))
        print(f"Round: {rounds} · Result: {len(inline)} inline finding(s) ({sev_txt})")
        for c in inline:
            body = c.get("body") or ""
            print(f"- {severity_of(body)} · {c['path']}:{c.get('line') or c.get('original_line')} · id {c['id']}"
                  f" · {finding_title(body)[:160]}")
    ask_at = int(cfg()["review"].get("ask_after_rounds") or 5)
    if rounds >= ask_at:
        print(
            f"This is round {rounds}: before fixing, ask the maintainer whether to close the review "
            "(AskUserQuestion, \"Close with a follow-up issue\" recommended — SKILL.md, step 8)."
        )
    return 1


# --- triage: dependencies, state label, the next issue ---------------------------------------------

TRIAGE_LABELS = {
    "ready-for-agent": ("0e8a16", "Triaged: an agent can implement it (hga:triage)"),
    "ready-for-human": ("fbca04", "Triaged: needs a human decision or work (hga:triage)"),
    "needs-info": ("d93f0b", "Triaged: information is missing (hga:triage)"),
}

DEPS_Q = """
query($o:String!,$n:String!,$num:Int!){repository(owner:$o,name:$n){issue(number:$num){
  blockedBy(first:50){nodes{number title state stateReason labels(first:20){nodes{name}}}}
  blocking(first:50){nodes{number title state stateReason labels(first:20){nodes{name}}}}}}}
"""


def closing_label() -> str | None:
    return cfg()["labels"].get("closing")


def is_done(issue: dict) -> bool:
    """Closed = GitHub's CLOSED state, whatever the reason (completed, not planned, duplicate), or the
    maintainer's closing label (`labels.closing`) on an issue that is still open."""
    closing = closing_label()
    return issue.get("state") == "CLOSED" or bool(closing and closing in label_names(issue))


def state_text(issue: dict) -> str:
    """`closed · NOT_PLANNED`: the reason matters to a dependent, which may need assessing again."""
    if not is_done(issue):
        return "open"
    if issue.get("state") != "CLOSED":
        return f"closed · label {closing_label()}"
    return f"closed · {issue['stateReason']}" if issue.get("stateReason") else "closed"


NEXT_Q = """
query($o:String!,$n:String!,$after:String,$field:String!){repository(owner:$o,name:$n){
  issues(states:OPEN,first:100,after:$after,orderBy:{field:CREATED_AT,direction:ASC}){
    pageInfo{hasNextPage endCursor}
    nodes{number title labels(first:20){nodes{name}} blockedBy(first:20){nodes{number state labels(first:20){nodes{name}}}}
      assignees(first:10){nodes{login}}
      projectItems(first:5){nodes{project{title}
        fieldValueByName(name:$field){... on ProjectV2ItemFieldSingleSelectValue{name}}}}}}}}
"""


def rest_deps(repo: str, num: int, kind: str) -> dict:
    """One side of an issue's dependencies through REST (kind: blocked_by or blocking), as GraphQL nodes."""
    return {"nodes": [gql_issue(x) for x in rest_pages(f"repos/{repo}/issues/{num}/dependencies/{kind}")]}


def issue_deps(repo: str, num: int) -> dict:
    owner, name = split_repo(repo)
    issue = via_rest(
        lambda: gql(DEPS_Q, o=owner, n=name, num=num)["repository"]["issue"],
        lambda: {"blockedBy": rest_deps(repo, num, "blocked_by"), "blocking": rest_deps(repo, num, "blocking")},
    )
    if issue is None:
        raise SystemExit(f"no such issue: {repo}#{num}")
    return issue


def print_deps(repo: str, num: int, issue: dict) -> list[int]:
    print(f"{repo}#{num}")
    for key, label in (("blockedBy", "Blocked by (prerequisites)"), ("blocking", "Blocks")):
        nodes = issue[key]["nodes"]
        print(f"  {label}: {'' if nodes else '—'}")
        for x in nodes:
            print(f"    #{x['number']} [{state_text(x)}] {x['title']}")
    open_blockers = [x["number"] for x in issue["blockedBy"]["nodes"] if not is_done(x)]
    unplanned = [x["number"] for x in issue["blockedBy"]["nodes"] if x.get("stateReason") in ("NOT_PLANNED", "DUPLICATE")]
    if unplanned:
        print(f"  CLOSED WITHOUT COMPLETION: {', '.join(f'#{n}' for n in unplanned)} — check that this issue still holds")
    if open_blockers:
        print(f"  OPEN PREREQUISITE: {', '.join(f'#{n}' for n in open_blockers)}")
    return open_blockers


def cmd_deps(a) -> int:
    return 3 if print_deps(a.repo, a.num, issue_deps(a.repo, a.num)) else 0


def cmd_block(a) -> int:
    have = {x["number"] for x in issue_deps(a.repo, a.num)["blockedBy"]["nodes"]}
    for m in a.by:
        if m in have:
            print(f"#{m} is already a prerequisite")
            continue
        blocker_id = json.loads(gh("api", f"repos/{a.repo}/issues/{m}"))["id"]
        gh("api", "-X", "POST", f"repos/{a.repo}/issues/{a.num}/dependencies/blocked_by", "-F", f"issue_id={blocker_id}")
    issue = issue_deps(a.repo, a.num)
    print_deps(a.repo, a.num, issue)
    missing = set(a.by) - {x["number"] for x in issue["blockedBy"]["nodes"]}
    if missing:
        print(f"not added: {', '.join(f'#{n}' for n in sorted(missing))}", file=sys.stderr)
        return 4
    return 0


def cmd_triage_state(a) -> int:
    existing = repo_label_names(a.repo)
    color, desc = TRIAGE_LABELS[a.state]
    ensure_label(a.repo, a.state, color, desc, existing)
    others = [x for x in TRIAGE_LABELS if x != a.state]
    edit_labels(a.repo, a.num, [a.state], [x for x in others if x in existing])
    labels = sorted(issue_label_names(a.repo, a.num))
    print(f"{a.repo}#{a.num} labels: {', '.join(labels)}")
    return 0 if a.state in labels and not set(others) & set(labels) else 4


BUCKET_TITLES = {
    "ready": "Ready (ready-for-agent, no open prerequisite)",
    "needs_human": "Needs a human decision or work (ready-for-human)",
    "blocked": "Blocked (open prerequisite)",
    "needs_info": "Needs info (needs-info)",
    "in_progress": "In progress",
    "in_review": "In review (implemented, waiting for the maintainer)",
    "untriaged": "Untriaged (Todo, no state label)",
}


def bucket_issues(issues: list[dict], project: str | None) -> tuple[dict[str, list[dict]], int]:
    """Groups open issues. With a board, only issues on it count (Todo / In Progress / In Review / Done; an open
    issue on Done is still waiting for its closing, so it is In review too); without one, the status labels decide."""
    statuses = cfg()["github"]["statuses"]
    buckets: dict[str, list[dict]] = {k: [] for k in BUCKET_TITLES}
    off_board = 0
    for i in issues:
        labels = label_names(i)
        if is_done(i):  # the closing label: finished, though still open
            continue
        if project:
            status = None
            for item in project_items(i, project):
                if item["project"]["title"] == project:
                    status = (item.get("fieldValueByName") or {}).get("name")
            if status is None:
                off_board += 1
                continue
            norm = {v.lower(): k for k, v in statuses.items()}.get(status.lower())
        else:
            norm = canonical_status(label_status(labels))
        blockers = [b["number"] for b in i["blockedBy"]["nodes"] if not is_done(b)]
        if norm == "in_progress":
            key = "in_progress"
        elif norm in ("in_review", "done"):
            key = "in_review"
        elif norm != "todo":
            continue
        elif blockers:
            key = "blocked"
        elif "needs-info" in labels:
            key = "needs_info"
        elif "ready-for-agent" in labels:
            key = "ready"
        elif "ready-for-human" in labels:
            key = "needs_human"
        else:
            key = "untriaged"
        assignees = [x["login"] for x in ((i.get("assignees") or {}).get("nodes") or [])]
        buckets[key].append({"number": i["number"], "title": i["title"], "blockers": blockers, "assignees": assignees})
    return buckets, off_board


def cmd_next(a) -> int:
    owner, name = split_repo(a.repo)
    project = project_name(a)
    def by_graphql() -> list[dict]:
        issues: list[dict] = []
        after = None
        while True:
            page = gql(NEXT_Q, o=owner, n=name, after=after, field=status_field())["repository"]["issues"]
            issues += page["nodes"]
            if not page["pageInfo"]["hasNextPage"]:
                return issues
            after = page["pageInfo"]["endCursor"]

    def by_rest() -> list[dict]:
        if project:
            raise RuntimeError(BOARD_NEEDS_GRAPHQL.format(project=project))
        issues = []
        # oldest first, as NEXT_Q; the list holds pull requests too
        for x in rest_pages(f"repos/{a.repo}/issues?state=open&sort=created&direction=asc"):
            if x.get("pull_request"):
                continue
            i = gql_issue(x)
            summary = x.get("issue_dependencies_summary") or {}
            # only an open prerequisite can block; without the summary, ask
            i["blockedBy"] = (rest_deps(a.repo, i["number"], "blocked_by") if summary.get("blocked_by", 1)
                              else {"nodes": []})
            issues.append(i)
        return issues

    issues = via_rest(by_graphql, by_rest)
    buckets, off_board = bucket_issues(issues, project)
    # Machine output for the hga plugin's triage panel: the same groups, rows split into fields.
    if a.json:
        print(json.dumps({"repo": a.repo, "project": project, "buckets": buckets, "off_board": off_board},
                         ensure_ascii=False))
        return 0
    for key, title in BUCKET_TITLES.items():
        rows = [
            f"#{r['number']} {r['title']}"
            + (f"  [prerequisites: {', '.join(f'#{n}' for n in r['blockers'])}]" if key == "blocked" else "")
            + (f"  [assigned: {', '.join(r['assignees'])}]" if r["assignees"] else "")
            for r in buckets[key]
        ]
        print(f"{title}: {len(rows)}")
        shown = rows[:10] if key == "untriaged" else rows
        for row in shown:
            print(f"  {row}")
        if len(rows) > len(shown):
            print(f"  … and {len(rows) - len(shown)} more (oldest first)")
    if project:
        print(f"Open, but not on the \"{project}\" board or without status: {off_board}")
    return 0


# --- entry point -------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("config")
    p.add_argument("--repo", help="owner/repo: its view, with its repos.<owner/repo> overrides")
    p = sub.add_parser("doctor")
    p.add_argument("--repo", help="owner/repo whose owner has the board (default: the checkout's origin)")
    sub.add_parser("midnight")
    sub.add_parser("now")
    p = sub.add_parser("repo-check")
    p.add_argument("repo")
    p.add_argument("--path", default=".")
    p = sub.add_parser("elapsed")
    p.add_argument("start")
    p.add_argument("--until")
    p.add_argument("--session", action="append")
    p.add_argument("--pause-min", type=float, default=15)
    p = sub.add_parser("tokens")
    p.add_argument("--since")
    p.add_argument("--until")
    p.add_argument("--session", action="append")
    p = sub.add_parser("metrics-record")
    p.add_argument("repo")
    p.add_argument("num", type=int)
    p.add_argument("--difficulty", choices=DIFFICULTIES)
    p.add_argument("--review-rounds", type=int)
    p.add_argument("--risk", choices=RISK_CLASSES, help="the class `HGA risk` gave (its last run)")
    p.add_argument("--size", choices=SIZE_CLASSES, help="the size `HGA risk` gave (its last run)")
    p.add_argument("--effort", type=str.lower, choices=EFFORTS, help="the issue's Effort field (`HGA meta`)")
    p.add_argument("--until")
    p.add_argument("--session", action="append")
    p.add_argument("--pause-min", type=float, default=15)
    p = sub.add_parser("metrics", help="the knowledge base's metrics records as flat rows (one per run, section, "
                                       "section and model)")
    p.add_argument("--repo", help="owner/repo")
    p.add_argument("--since", help="first start date, YYYY-MM-DD")
    p.add_argument("--until", help="last start date, YYYY-MM-DD (inclusive)")
    p.add_argument("--format", choices=("json", "csv", "text"), default="json")
    p.add_argument("--by", choices=("repo",), help="the portfolio: one summary line per repository and (all)")
    p.add_argument("--cost", action="store_true", help=f"add {COST_COLUMN}: an estimate at API list prices, "
                                                        "not a subscription cost")
    p.add_argument("--stale-hours", type=float, default=STALE_HOURS,
                   help="a start marker without its record this long after the start is an aborted run")
    p = sub.add_parser("usage", help="token use and estimated API cost of every Claude Code and Codex session on "
                                     "this machine in a period, from their local logs")
    p.add_argument("--since", help="first day, YYYY-MM-DD")
    p.add_argument("--until", help="last day, YYYY-MM-DD (inclusive)")
    p.add_argument("--by", choices=USAGE_BY, default="model", help="one row per host, host and model, or host, "
                                                                     "model and day")
    p.add_argument("--format", choices=("json", "csv", "text"), default="text")
    p = sub.add_parser("metrics-start")
    p.add_argument("repo")
    p.add_argument("num", type=int)
    p.add_argument("--session", action="append")
    p = sub.add_parser("status")
    p.add_argument("repo")
    p.add_argument("num", type=int)
    p.add_argument("--project")
    p = sub.add_parser("status-set")
    p.add_argument("repo")
    p.add_argument("num", type=int)
    p.add_argument("status")
    p.add_argument("--project")
    p = sub.add_parser("track")
    p.add_argument("repo")
    p.add_argument("num", type=int)
    p.add_argument("--status", default="Todo")
    p.add_argument("--project")
    for name in ("review-request", "review-wait"):
        p = sub.add_parser(name)
        p.add_argument("repo")
        p.add_argument("pr", type=int)
        p.add_argument("--provider", choices=REVIEW_PROVIDERS)
        if name == "review-wait":
            p.add_argument("--issue", type=int, help="the issue whose evidence record gets a clean review "
                                                     "(default: the issues the PR closes)")
            p.add_argument("--sha")
            p.add_argument("--timeout-min", type=float, default=30)
            p.add_argument("--interval", type=float, default=20)
    p = sub.add_parser("claim-check")
    p.add_argument("repo")
    p.add_argument("num", type=int)
    p.add_argument("--verb", help="the claim verb: verify / re-verify may take an issue that is Done")
    p.add_argument("--since", help="the read-back after the claim: the check's `Read back from` value")
    p.add_argument("--project")
    p = sub.add_parser("risk")
    p.add_argument("repo")
    p.add_argument("--worktree", help="the worktree whose changes are classified")
    p.add_argument("--base", help="the base ref of --worktree (default: origin's default branch)")
    p.add_argument("--pr", type=int, help="the PR whose files are classified")
    p.add_argument("--issue", type=int, help="the issue, for its labels (risk.high_label)")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("gate", help="run the gate's command in the worktree and record its exit code and HEAD")
    p.add_argument("repo")
    p.add_argument("num", type=int)
    p.add_argument("--worktree", required=True)
    p.set_defaults(command=[])  # everything after `--`, split off before parsing
    p = sub.add_parser("evidence", help="check a step's facts and record them for the step tool")
    p.add_argument("repo")
    p.add_argument("num", type=int)
    p.add_argument("--step", type=int, required=True)
    p.add_argument("--worktree")
    p.add_argument("--pr", type=int)
    p.add_argument("--partial", action="store_true", help="step 7: the PR does only part of the issue (`Ref #n`)")
    p.add_argument("--closed-with", type=int, help="step 8: the maintainer closed the bot review; its follow-up issue")
    p = sub.add_parser("done-review", help="record the fresh-context done review's verdict for the PR's head (step 8)")
    p.add_argument("repo")
    p.add_argument("num", type=int)
    p.add_argument("--pr", type=int, required=True)
    p.add_argument("--head", required=True, help="the commit the reviewer was given (its SHA): the PR's head; with --accepted-by-maintainer, the reviewed head on record")
    p.add_argument("--file", required=True, help="the reviewer's answer; its last line is VERDICT: DONE or NOT DONE")
    p.add_argument("--accepted-by-maintainer", action="store_true",
                   help="the maintainer accepts this NOT DONE verdict (their decision, never the worker's)")
    p = sub.add_parser("deps")
    p.add_argument("repo")
    p.add_argument("num", type=int)
    p = sub.add_parser("block")
    p.add_argument("repo")
    p.add_argument("num", type=int)
    p.add_argument("--by", required=True, type=lambda s: [int(x.strip().lstrip("#")) for x in s.split(",") if x.strip()])
    p = sub.add_parser("triage-state")
    p.add_argument("repo")
    p.add_argument("num", type=int)
    p.add_argument("state", choices=list(TRIAGE_LABELS))
    p = sub.add_parser("meta", help="set and read back type, Priority, Effort, iteration; without options, only print")
    p.add_argument("repo")
    p.add_argument("num", type=int)
    p.add_argument("--type", help="Task | Bug | Feature (the owner's issue types)")
    p.add_argument("--priority", help="e.g. Urgent | High | Medium | Low")
    p.add_argument("--effort", help="e.g. High | Medium | Low")
    p.add_argument("--iteration", help="current, or the iteration's name")
    p.add_argument("--project")
    p = sub.add_parser("next")
    p.add_argument("repo")
    p.add_argument("--project")
    p.add_argument("--json", action="store_true", help="machine output (the hga plugin's triage panel)")
    given = list(sys.argv[1:] if argv is None else argv)
    # The gate's command is everything after `--`: argparse would read its options as the gate's own.
    command = None
    if given[:1] == ["gate"] and "--" in given:
        i = given.index("--")
        given, command = given[:i], given[i + 1:]
    try:
        a = ap.parse_args(given)
    except SystemExit as e:
        # gate and evidence have their own usage error code: a gate passes its command's 2 through
        if e.code == 2 and given[:1] in (["gate"], ["evidence"]):
            return EX_USAGE
        raise
    if command is not None:
        a.command = command
    # A command naming a repository reads its view; any other the team's (doctor reports a malformed --repo itself).
    repo = getattr(a, "repo", None)
    global CFG
    CFG = repo_config(load_config(), repo) if repo and "/" in repo else {}
    try:
        if a.cmd == "config":
            print(json.dumps(cfg(), ensure_ascii=False, indent=2))
            for problem in config_problems(load_config()):  # the files' problems, named where they are
                print(f"warning: configuration: {problem}", file=sys.stderr)
            src = cfg()["sources"].get("project")
            ignored = project_ignored_keys(_read_json(Path(src))) if src else []
            if ignored:
                print(f"warning: {src}: ignored {', '.join(ignored)} — a project configuration sets only knowledge_dir",
                      file=sys.stderr)
            return 0
        if a.cmd == "midnight":
            now = datetime.now(local_tz())
            print(f"{now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp():.6f}")
            return 0
        if a.cmd == "now":
            print(datetime.now(local_tz()).isoformat(timespec="seconds"))
            return 0
        return {
            "doctor": cmd_doctor,
            "repo-check": cmd_repo_check,
            "elapsed": cmd_elapsed,
            "tokens": cmd_tokens,
            "metrics-start": cmd_metrics_start,
            "metrics-record": cmd_metrics_record,
            "metrics": cmd_metrics,
            "usage": cmd_usage,
            "status": cmd_status,
            "status-set": cmd_status_set,
            "track": cmd_track,
            "meta": cmd_meta,
            "review-request": cmd_review_request,
            "review-wait": cmd_review_wait,
            "claim-check": cmd_claim_check,
            "risk": cmd_risk,
            "gate": cmd_gate,
            "evidence": cmd_evidence,
            "done-review": cmd_done_review,
            "deps": cmd_deps,
            "block": cmd_block,
            "triage-state": cmd_triage_state,
            "next": cmd_next,
        }[a.cmd](a)
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
