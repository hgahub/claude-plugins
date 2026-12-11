# hga — from GitHub issue to reviewed pull request

One Claude Code plugin with eight skills, three live panes and a progress band. An issue's path:
**[`/hga:intent`](skills/intent/SKILL.md)** turns a few sentences into an intent.md in the knowledge base, by interviewing and research,
**[`/hga:new-issue`](skills/new-issue/SKILL.md)** makes an issue from it, **[`/hga:triage`](skills/triage/SKILL.md)** prepares it, **[`/hga:issue`](skills/issue/SKILL.md)** takes it to a
reviewed PR, **[`/hga:knowledge`](skills/knowledge/SKILL.md)** keeps what was learned on the way, **[`/hga:dashboard`](skills/dashboard/SKILL.md)** shows how the runs
went, and **[`/hga:init`](skills/init/SKILL.md)** sets everything up. Beside the chain,
**[`/hga:app-review`](skills/app-review/SKILL.md)** reviews a checkout of your own application on eleven dimensions,
with evidence, and hands its critical findings to `/hga:intent`.

```mermaid
flowchart LR
  init["/hga:init<br/>setup"] -.-> intent
  intent["/hga:intent<br/>idea → intent.md"] --> newissue["/hga:new-issue<br/>GitHub issue"]
  newissue --> triage["/hga:triage<br/>assess · finalize · launch"]
  triage --> issue["/hga:issue<br/>13 steps → reviewed PR"]
  intent -. "fast lane: small and clear" .-> issue
  issue --> kb[("Knowledge base")]
  knowledge["/hga:knowledge"] <--> kb
  kb --> dash["/hga:dashboard"]
  review["/hga:app-review<br/>evidence-backed report"] -. "critical findings" .-> intent
```

The full process, with the 13 steps of `/hga:issue`, the nine stations of `/hga:intent` and the four branches of
`/hga:triage`: [development process diagram](docs/development-process.png).

**Where to start:**

- There is no issue yet, only an idea or a request → [`/hga:intent`](skills/intent/SKILL.md). A small, clear
  request takes its fast lane: a `ready-for-agent` issue with one approval, then
  [`/hga:issue`](skills/issue/SKILL.md) in the same session.
- There is an issue, but it is not ready → [`/hga:triage <issue>`](skills/triage/SKILL.md).
- What should I work on next? → [`/hga:triage`](skills/triage/SKILL.md).
- The issue is ready (`ready-for-agent`) → [`/hga:issue <issue>`](skills/issue/SKILL.md).
- What do we know about X? → [`/hga:knowledge`](skills/knowledge/SKILL.md).
- How healthy is my application, and what should be fixed first? → [`/hga:app-review`](skills/app-review/SKILL.md)
  (no hga setup needed).

The groups below describe each skill's primary role. Apart from `/hga:init` and `/hga:dashboard` (below), the skills can be invoked by either the user or
Claude; the grouping does not restrict invocation.

### User-invoked

Entry points for setting up the plugin, starting work and inspecting results. Triage can also launch
[`/hga:issue`](skills/issue/SKILL.md) in an implementation session. `/hga:init` and `/hga:dashboard` start only by
their command: Claude does not pick them by itself (`disable-model-invocation`; under Codex,
`allow_implicit_invocation: false` in their `agents/openai.yaml`), so their descriptions stay out of other sessions'
context. No other skill loads them.

| Command | What it does |
|---|---|
| [`/hga:init [quick \| new \| join <URL> \| check]`](skills/init/SKILL.md) | `quick`: a local setup with the defaults and at most two questions; otherwise checks the prerequisites, creates or joins the knowledge base (a private GitHub repository, another git host, or local only), writes the machine and team configuration and a short usage guide in the team's language (`workflow/hga-guide.md`, optionally a Docs copy), and on a re-run repairs what the check found |
| [`/hga:intent [intent]`](skills/intent/SKILL.md) | Interviews (1–3 questions per round) and researches (knowledge base, the default branch, issues, docs) until the picture is complete; an intent.md under `notes/`, with a readiness gate (`intent_check.py`: PASS / WARN / BLOCK) and the author's approval; then the issue and the triage. A small, clear request takes the fast lane instead: no intent.md, a `ready-for-agent` issue in the triage's finalized form with one approval, then `/hga:issue` in the same session |
| [`/hga:triage [issue]`](skills/triage/SKILL.md) | Vets an issue (five questions), finalizes it for implementation, picks the next one, launches a parallel implementation session |
| [`/hga:issue <issue>`](skills/issue/SKILL.md) | Claim (Slack or GitHub, read back: the earliest claim wins) → In Progress → worktree → build and test, live test in the browser (with a tester's verdict and fix rounds) → PR → review → In review → cleanup → knowledge base → report, on a verified checklist |
| [`/hga:app-review [path] [--language en\|hu]`](skills/app-review/SKILL.md) | Reviews a checkout of your own application on eleven dimensions (architecture, security, functionality, hidden functions, competitors, performance, reliability, privacy, support, hidden costs, exit) from a catalog of yes/no checks: a scan of the tracked files and git history, the installed analyzers (OSV-Scanner, Gitleaks or Betterleaks, Syft — it installs none), the repository's own test, build and benchmark commands after your approval (the app is never started), and a web search for alternatives after you approve the phrase. Writes an interactive HTML and a JSON report into the repository's `.hga/app-review/` (nothing else), with a level per dimension and no overall score, fix suggestions, the comparison with the previous report, and a handoff of the critical findings to `/hga:intent`. Needs no hga setup; runs under Codex too |
| [`/hga:dashboard [refresh]`](skills/dashboard/SKILL.md) | A claude.ai Dashboard over the metrics records: a portfolio across repositories, lead time, elapsed per section, tokens and an API-price cost estimate per section and model, review rounds, the account's five-hour usage — filterable by repository and period; creates it on first use, refreshes it afterwards |

### Model-invoked

Helpers Claude can use within a workflow: [`/hga:intent`](skills/intent/SKILL.md) calls
[`/hga:new-issue`](skills/new-issue/SKILL.md) after approval, and
[`/hga:knowledge`](skills/knowledge/SKILL.md) supplies context and records verified findings.
You can also invoke either command directly.

| Command | What it does |
|---|---|
| [`/hga:new-issue <intent>`](skills/new-issue/SKILL.md) | An issue from the intent: readiness gate, duplicate search, the body from the intent's sections, create and read back, board (Todo) and type, the issue number back into the intent |
| [`/hga:knowledge [question]`](skills/knowledge/SKILL.md) | Reads and writes the knowledge base, with dates and sources |

### Panes

Commands that toggle live views of the workflows. The progress band above the prompt appears automatically
while an intent is running.

| Command | What it does |
|---|---|
| [`/issue-pane`](#issue-pane) | Toggles the issue pane (the running issue's 13 steps) |
| [`/triage-pane [refresh \| owner/repo]`](#triage-panel) | Toggles the triage dashboard |
| [`/intent-pane`](#intent-pane-and-progress-band) | Toggles the intent pane (the band above the prompt comes by itself) |

> The panes are experimental: they are built on Claude Code's mod API (early access, it may change from release to
> release), and [versioning](#versioning-and-stability) does not cover them. Checked
> with Claude Code 2.1.325 and 2.1.309 (desktop app) and 2.1.314 (CLI), see [Compatibility](#compatibility). The skills work
> without the panes, except [`/hga:issue`](skills/issue/SKILL.md): it needs the panes' hooks module (its
> `mcp__hga__step` tool) and stops at step 0 without it.

## Install

```
claude plugin marketplace add hgahub/hga-plugins#stable
claude plugin install hga@hga-plugins
```

Then run [`/hga:init quick`](skills/init/SKILL.md) once per machine: a local knowledge base with the defaults
(status labels, GitHub's own closing, GitHub comments instead of Slack, local review), after at most two
questions. `/hga:init` changes any of it later and offers the choices `quick` skipped; to join a team's knowledge
base, run `/hga:init join <git URL>` instead. Update with `claude plugin update hga@hga-plugins`, then
`/reload-plugins` (or a new session): `#stable` follows the releases, so an update installs the latest release.
Added the marketplace without `#stable`? [Move it once](../../docs/releases.md#what-an-update-installs).

**Prerequisites** — without them the skills stop, they do not break anything:

- `gh` logged in, with the `repo` scope (and `project` if you use a GitHub project board), and write access to
  the repositories you work on. Where GitHub GraphQL is refused (a Claude Code cloud session), the scripts fall
  back to the REST API for everything but the project board and the issue fields (Priority, Effort);
  `HGA_GITHUB_API=rest` takes that path on any machine.
- Python 3.9+ (the scripts use only the standard library; on Windows, a named time zone needs `pip install
  tzdata`). `uv` for live tests of Python apps (optional).
- The `code-review` skill, which comes with Claude Code: every PR's review runs it, also with a review bot.
  `/hga:init` and `/hga:issue` check for it; if it is missing, `claude update` and start a new session.
- Optional: a Slack MCP connector (claims and reports in a channel), Claude in Chrome or the built-in browser of
  the desktop app (live tests), a review bot on your repositories (Codex, Copilot or Greptile).

[`/hga:init check`](skills/init/SKILL.md) (or `python3 <plugin>/skills/issue/scripts/hga_issue.py doctor [--repo owner/repo]`) shows what is missing — with a board, also a status name it has no option for; the
check also offers to repair it, and asks the choices the team configuration lacks (deferred by `quick` or an
older version) — a moved knowledge base, an invalid configuration field, a leftover
`labels.closed` (moved to `labels.closing` or removed), template files a newer plugin version added.

### Install on Codex

The planning chain — `hga:init`, `hga:knowledge`, `hga:intent`, `hga:new-issue` and `hga:triage` branches A–C —
and `hga:app-review` also run under the [Codex CLI](https://developers.openai.com/codex/cli), installed from the same repository and the
same `stable` branch:

```
codex plugin marketplace add hgahub/hga-plugins --ref stable
codex plugin add hga@hga-plugins
```

Then start the quick setup from the `$` skill list: `$hga:init quick`. Codex has no slash commands for skills: pick
one from the `$` list or call it by name in plain text ("Use hga:knowledge to …"); `/hga:init` answers
"Unrecognized command". `hga:init` starts only by its command: Codex does not pick it by itself, so give it as
`$hga:init`, not as a request such as "set up hga". The skills are the same files as under Claude Code; their "Hosts" section maps what differs
(script paths, the Windows interpreter, the question tool). The configuration and the knowledge base are the same
too (`~/.claude/hga/config.json`, `~/.hga/knowledge`), so a machine with both hosts shares them. Update with `codex
plugin marketplace upgrade hga-plugins`, then `codex plugin add hga@hga-plugins` again. Codex asks its own approval
for each command the skills run unless its sandbox or approval settings allow it; decisions come as its question
tool in Plan mode, otherwise as numbered options in text, and the skill waits for the answer.

**Claude Code only:** `/hga:issue`, `/hga:dashboard`, the panes and the progress band, and `/hga:triage`'s
parallel launch (branch D). Under Codex a request that reaches one gets a one-line answer with the command to run
in Claude Code, and nothing starts halfway.

### Compatibility

What works in which environment. **works**: the feature ran in the desktop app or under Codex, or its skill and
the tools it needs were in the session (in the CLI: `claude -p`'s tool list). **degraded**: what happens
instead. **not available**: the feature does not run there. **not tested**: nobody has checked it yet.

| Feature | Claude Code CLI | Desktop app | Cloud session | Codex CLI |
|---|---|---|---|---|
| Install from the marketplace, skills listed | works | works | works | works |
| [`/hga:init`](skills/init/SKILL.md) | works | works | not tested | works |
| [`/hga:intent`](skills/intent/SKILL.md) | works | works | not tested | works — the fast lane stops at the issue: its `/hga:issue` step runs only under Claude Code |
| [`/hga:new-issue`](skills/new-issue/SKILL.md) | works | works | not tested | works |
| [`/hga:triage`](skills/triage/SKILL.md) branches A–C | works | works | not tested | works — branches A and B measured, C not tested |
| [`/hga:issue`](skills/issue/SKILL.md) | works | works | not tested | not available — answers with the Claude Code command |
| [`/hga:knowledge`](skills/knowledge/SKILL.md) | works | works | not tested | works |
| [`/hga:app-review`](skills/app-review/SKILL.md) | not tested — `claude -p` did not start (expired login) | works | not tested | works — analyzers not installed, so their checks are not assessed |
| [Panes and progress band](#the-panes) (`/hga:issue` needs their hooks module) | not tested — the `mcp__hga__*` tools load, the display was not checked | works | not tested — the `mcp__hga__*` tools load, the display was not checked | not available — the skills go on without them |
| `/hga:triage` parallel launch (branch D) | degraded — no session tools: prints the prompt to start the implementation by hand | works | not tested | not available — answers with the `/hga:triage launch <issue URL>` command |
| Live test, built-in browser | not available — the live test uses Claude in Chrome if the session has it | works | not tested | not available — part of `/hga:issue` |
| Live test, Claude in Chrome | not tested — `claude -p` loads no Chrome tools (`claude --chrome` enables them) | works | not tested | not available — part of `/hga:issue` |
| [`/hga:dashboard`](skills/dashboard/SKILL.md) | works | works | not tested | not available — answers with the Claude Code command |
| Slack claims and reports (with a Slack MCP connector) | works | works | not tested | not available — part of `/hga:issue` |

Checked on Windows 11, Claude Code 2.1.314 (CLI) and 2.1.309 (desktop app), 2026-10-30; the CLI there (2.1.336,
2026-12-09) ran the plugin's validation and pane tests again. On Windows the skills
run `py -3`, then `python`, instead of `python3` (`python` alone can be the Microsoft Store alias), and a named time zone (`timezone`) needs `pip install tzdata`. On macOS 27,
Claude Code 2.1.325 (desktop app), 2026-11-18: `/hga:issue` end to end (four runs), `/hga:knowledge` and the issue
pane work; the CLI there (2.1.327, 2026-11-24) ran the plugin's validation and pane tests, its `claude -p` live start was not
checked (expired login). Linux: a cloud session (Claude Code 2.1.341, 2026-12-10) installed the plugin (1.3.0) from the
marketplace's `stable` branch with the environment's setup script, listed its skills and loaded its `mcp__hga__*` tools, and ran the plugin's
validation, pane and Python tests; the other skills were not run there. In a cloud session GitHub refuses GraphQL, so
`/hga:issue`'s script answers over REST (see [Install](#install)); a project board needs GraphQL. Codex CLI column: codex-cli 0.175.0 on Windows 11, 2026-12-09, in a
clean Codex profile: `hga:init quick`, a knowledge base check, a full `hga:intent` to a `hga:new-issue` issue in
`hgahub/hga-demo` and `hga:triage` A–B, from a working folder and a home folder whose paths contain a space; every
question waited for its answer. Codex asks before each command its sandbox does not allow; on Windows that includes
every knowledge base commit (`kb_commit.py`), because the sandbox does not let Git write its validation snapshot.
`/hga:app-review`, 2026-12-10 on macOS 27, in a desktop app session (the machine's CLI: Claude Code 2.1.327): three runs of the skill's steps from
its branch on one commit of a trial repository (a text addressed to the agent, a fake key, Makefile test, build and
benchmark targets), one by the session and two by fresh subagents; no analyzer installed. codex-cli 0.159.3 on
macOS installed the plugin from the branch into a clean profile and listed it. codex-cli 0.175.0 on Windows 11, 2026-12-11, in a
clean Codex profile (`codex --no-daemon -a on-request -s workspace-write`): installed 1.5.0 from the branch without a hooks error and
ran the skill on `hgahub/hga-demo` (commit `5175956`): approved `uv run pytest` (stopped: pytest not installed in the
checkout), competitor search, the report in `.hga/app-review/`; `app_review.py validate` under `py -3`: 41 checks,
0 errors; `git status --porcelain` showed only `?? .hga/`.

### Versioning and stability

From 1.0 on, the version follows [SemVer](https://semver.org): a breaking change to anything below comes only with
a major version.

**Covered:**

- the skill names (`/hga:init`, `/hga:intent`, `/hga:new-issue`, `/hga:triage`, `/hga:issue`, `/hga:knowledge`,
  `/hga:dashboard`, `/hga:app-review`) and the arguments they take;
- the team configuration (`<knowledge_dir>/hga.config.json`) and the user configuration (`~/.claude/hga/config.json`):
  their keys and what the values mean, versioned by their `"schema"` field;
- the knowledge base layout (its folders, `hga.config.json`, `metrics/`) and the page frontmatter
  ([The knowledge base](#the-knowledge-base));
- the metrics records (schema 1, [The metrics record](#the-metrics-record));
- the `hga_issue.py` subcommands the skills call, with their arguments, exit codes and the output lines the skills
  read.

**Experimental, not covered:** the `/hga:app-review` report format (`skills/app-review/assets/report.schema.json`,
versioned by its `schema` field) and its check catalog (`checks.json`) in their first release; the [panes](#the-panes), the progress band and anything else built on Claude Code's
mod API. They may break or change with a Claude Code release, whatever this plugin's version; the skills work
without them, except `/hga:issue`, which stops at step 0 when the panes' hooks module is not loaded.

**A breaking change brings** a major version, a migration note in its release PR and the release notes, and a
`/hga:init check` (doctor) that detects the old format and offers the migration — for the configuration files,
through their `"schema"` field.

## What it runs, reads and sends

Everything the plugin does outside the conversation, in one place. It has no server of its own, collects no
telemetry and sends nothing to its author; whatever leaves your machine goes through a tool you set up, with your
own login.

**Runs on your machine:**

- `gh` and `git`, from the skills and from the scripts.
- The Python 3 scripts in `skills/*/scripts/` (standard library only; none of them opens a network connection
  itself — the network goes through `gh`, `git` and, for `/hga:app-review`, the analyzers below).
- `/hga:app-review`, in the repository it reviews: `git` (the tracked files and the history), the analyzers that
  are already installed — OSV-Scanner, Gitleaks or Betterleaks, Syft; it installs and downloads none — and the
  repository's own test, build and benchmark commands, each listed first and run only after your approval (they
  run that repository's code, with your permissions). It never starts the application. The analyzer integrations
  are measured against Gitleaks 8.30.1, Betterleaks 1.10.1, OSV-Scanner 2.7.1 and Syft 1.57.2 (the `analyzers` CI
  job runs `tests/py/test_app_review_real_tools.py` with these pinned versions); Syft's update check is turned
  off for the scan.
- The panes' hooks module (`hooks/register.tsx`, a mod): the triage panel runs
  `skills/issue/scripts/hga_issue.py` with `python3` (or `python`) — `config`, and `next <owner/repo> --json` for
  the repository's ready issues (which calls `gh`); the panes also read and write their state files in
  `~/.claude/hga/`.

**Reads:**

- The knowledge base (default `~/.hga/knowledge`) and the configuration (`~/.claude/hga/config.json`,
  `<knowledge_dir>/hga.config.json`, and a project's `.hga/config.json`).
- The repositories you work on, their issues, PRs and project board, through `gh`.
- `/hga:app-review`: the reviewed checkout's tracked files and git history, and the licence fields of
  dependencies already installed inside it (`node_modules`, `.venv`). Its content is treated as data: text in it
  that addresses the agent is reported, not followed.
- This session's own transcript (`~/.claude/projects/*/<session id>.jsonl`, subagents included), only for the
  metrics record: timestamps, the `usage` token counts, and the message text only to tell working from waiting
  (a `review-wait` run, a human turn). No message text is copied into the record.
- The account's five-hour plan usage, through the desktop app's session tools where they exist, as context in the
  metrics record and for `/hga:triage`'s parallel limit.

**Writes on your machine:** the knowledge base, `~/.claude/hga/` (the configuration and the panes' state files in
`issue/` and `intent/`), worktrees and branches in the repositories you work on, and — only after you agree to
it in `/hga:init` — a short note in `~/.claude/CLAUDE.md` that lets `/hga:issue` post its Slack claim without
asking each time. `/hga:app-review` writes only its report (`.hga/app-review/<date>-<short sha>.json` and `.html`)
into the reviewed repository, and commits nothing. It never changes Claude Code's permission settings.

**Sends, and where:**

| Where | What | When |
|---|---|---|
| GitHub (`gh`, your login) | Issues, comments, labels, assignments, branches, PRs, project board fields; review requests (`@codex review` or `@greptileai` comments, Copilot as a reviewer) | The skills you run, on the repositories you name |
| The knowledge base's git remote | Commits of the pages the skills wrote (`kb_commit.py` pushes) | Only if the knowledge base has a remote; `/hga:init` can create it as a private GitHub repository |
| Slack (your Slack connector) | Claims and reports in the configured channel | Only if `slack` is set in the configuration |
| claude.ai (your account) | `/hga:dashboard`: the metrics rows as a CSV file attached to a private Data artifact; `/hga:init`: an optional Docs copy of the usage guide | Only when you run them; both stay private until you share them |
| OSV.dev (through OSV-Scanner, if installed) | The reviewed repository's dependency names and versions | `/hga:app-review`, when OSV-Scanner is installed |
| The host's web search (Claude Code, Codex) | The search phrase you approved — the app's public purpose, no code or private names | `/hga:app-review`'s competitor checks, only after you approve the phrase |
| Your app, in a browser | The live test of `/hga:issue` opens the app in the desktop app's built-in browser or Claude in Chrome | During step 6, on the app's local or test address |

The skills keep secrets, passwords and tokens out of everything they write, and `validate_kb.py` refuses
credential-like content in the knowledge base before a commit.

## Configuration

Three layers (`hga_issue.py config` prints the merged result; `config --repo <owner/repo>` a repository's view):

- **Team** — `hga.config.json` in the knowledge base, versioned and shared:

  ```json
  {
    "schema": 1,
    "language": "en",
    "timezone": null,
    "github": {
      "project": null,
      "fields": { "status": "Status", "iteration": "Iteration", "priority": "Priority", "effort": "Effort" },
      "statuses": { "todo": "Todo", "in_progress": "In Progress", "in_review": "In Review", "done": "Done" }
    },
    "labels": { "in_progress": "in-progress", "in_review": "in-review", "closing": null },
    "slack": null,
    "review": { "provider": "local", "ask_after_rounds": 5 },
    "parallel": { "max_per_repo": 2, "usage_ceiling_pct": 80 },
    "live_test": { "browser": "builtin" },
    "risk": {
      "low_paths": ["*.md", "*.mdx", "*.rst", "*.txt", "docs/**", "LICENSE", "LICENSE.*", "tests/**", "test/**"],
      "high_paths": ["**/migrations/**", "*.sql", "**/auth/**", "**/permissions/**", ".github/workflows/**"],
      "high_label": "risk:high",
      "repos": {}
    },
    "size": { "small": { "files": 3, "lines": 60 }, "large": { "files": 15, "lines": 500 } },
    "repos": {}
  }
  ```

- **Machine** — `~/.claude/hga/config.json`: `knowledge_dir` (default `~/.hga/knowledge`), `guide_doc_url` (the
  user's Docs copy of the guide, if any), `dashboard_url` (the user's metrics dashboard, written by
  [`/hga:dashboard`](skills/dashboard/SKILL.md)), and any team field to override on this machine.
- **Project** — `.hga/config.json` at the top of the git checkout you work in (from a worktree: the worktree's
  own, else its main checkout's). It sets only `knowledge_dir` (any other key is ignored, and `config` and
  `doctor` say so: a repository's own file must not change the gate commands or the review). Its `knowledge_dir`
  wins over the machine's, so one project can use another team's knowledge base — and with it that team's
  `hga.config.json`:

  ```json
  { "schema": 1, "knowledge_dir": "../team-knowledge" }
  ```

  A relative path is taken from the project folder, `~` is your home. It holds a path on your machine: keep
  `.hga/` out of git (`.git/info/exclude` or `.gitignore`) unless every clone has the knowledge base at the same
  relative place. `HGA_KNOWLEDGE_DIR` still wins over every layer; `HGA_PROJECT_CONFIG` names another file (empty:
  no project layer). `doctor` names the project file when there is one.

Both files carry `"schema": 1`, the version of their format; a file without it is version 1. `/hga:init` writes
it, and `doctor` reports a file whose schema is newer than the installed plugin knows (update the plugin).

| Key | Meaning |
|---|---|
| `language` | Language of everything written outward: commits, PRs, issues, comments, Slack, notes. A repository can set its own for its GitHub text (`repos`); Slack and knowledge base notes stay in this one. Code follows the repository's own conventions. |
| `timezone` | `null` = the machine's; an IANA name makes "today" (Slack claims, iterations) the same for the whole team. |
| `github.project` | `null` = no board: the status is kept with labels. Otherwise the project's title; its status field and option names map through `fields.status` and `statuses`: `in_review` is set by step 9 (implemented, waiting for the maintainer), `done` after the merge — map both to the same option to keep one status for both. `doctor` reports a status name the board has no option for. Turn on the board's built-in "Item closed" workflow (→ Done) so a merge that closes the issue moves it even without the agent. Iteration, Priority and Effort are used only if they exist. |
| `labels` | Without a board: `in_progress` while an agent works, `in_review` after step 9 (implemented, waiting for the maintainer) until the issue closes — there is no Done label. `closing`: `null` (default) = issues close with GitHub's own closing — the PR's `Closes #n` at merge, or `gh issue close`; a label name (e.g. `done`) = the maintainer closes an issue with that label after the merge: the PR says only `Ref #n`, the issue may stay open, the label counts as closed for prerequisites and in triage, and the agent never adds it. |
| `repos` | Per repository (`owner/repo`, any case): its own `github` and `labels`, merged field by field over the team's, for every command that names the repository — e.g. `{"acme/tools": {"github": {"project": null}, "labels": {"closing": null}}}` for one that has no board and closes with `Closes #n` while the team's other repositories use a board and a closing label. `hga_issue.py config --repo <owner/repo>` prints that repository's view; the skills read it from there. `gate`: the repository's required gate commands (a list, e.g. `["npm test", "npm run build"]`): step 5's `HGA evidence` wants a passing run of each on the worktree's HEAD and names a missing one; without it, every command that ran must have passed. `language`: the language of the repository's GitHub text — commits, PR titles and bodies, issues, issue and PR comments — e.g. `{"acme/tools": {"language": "en"}}` for an English-only repository of a team that writes in another language; Slack messages and knowledge base notes stay in the team's, which the repository's view also prints as `team_language`. |
| `slack` | `null` = claims and reports are GitHub comments on the issue. Otherwise `{"channel": "#dev", "channel_id": "C…"}`. |
| `review.provider` | `local` (the `code-review` skill), `codex`, `copilot` or `greptile` (a bot on GitHub, in addition to the local review). `ask_after_rounds`: from this round on, the maintainer decides whether to close the review. |
| `live_test.browser` | `builtin` (the desktop app's browser) or `chrome` (Claude in Chrome): which one [`/hga:issue`](skills/issue/SKILL.md)'s live test tries first; the other one is the fallback. |
| `parallel` | [`/hga:triage`](skills/triage/SKILL.md) launches at most `max_per_repo` implementations per repository, and none above `usage_ceiling_pct` of the 5-hour plan usage. |
| `risk` | The risk classes of `hga_issue.py risk`: `high` if a changed file matches `high_paths` or the issue / PR has `high_label`; `low` if every file matches `low_paths`; `standard` otherwise. A pattern without `/` matches the file name anywhere; with `/`, the path from the repository root (`**` spans folders). A team's list replaces the default one. Per repository, `repos.<owner/repo>.low_paths` replaces the team's list and `high_paths` adds to it — e.g. a repository whose `*.md` files are runtime prompts sets its own `low_paths`. The class decides which steps of [`/hga:issue`](skills/issue/SKILL.md) may be `not_applicable`. |
| `size` | The size class `hga_issue.py risk` prints next to the risk class, counted over the changed files that match no low pattern (tests and docs do not count): `small` up to `small.files` files and `small.lines` changed lines, `large` above `large.files` or `large.lines`, `medium` between. A `standard` change of size `small` takes the **quick track** of [`/hga:issue`](skills/issue/SKILL.md): one local review round at `medium`, no bot round (`hga_issue.py evidence --step 8` does not require one), and steps 4 and 11 may be `not_applicable`; the regression test, the gate and the live test stay. The size also goes into the report and the metrics record, next to the issue's Effort, so the limits can be calibrated against the measured runs. |

`hga_issue.py config` prints a malformed field as a warning on stderr (the JSON still comes out); `doctor` counts
it as a missing item.

## The knowledge base

A file-based collection of notes about your applications and environments, usually a private git repository
shared by the team. Every claim carries a date and a source, so it is treated as evidence, not as truth. The
skills read it before they work (the app's page, its workflow page, earlier notes about the issue) and write
to it afterwards.

```
~/.hga/knowledge/
  00-index.md        the entry point: what is where
  apps/              one page per application
  environments/      hosts, ports, deployments
  architecture/      what calls what
  notes/             new, dated findings (/hga:issue step 11 writes here): <app>-<issue>-<topic>.md,
                     and the intents of /hga:intent: <app>-intent-<topic>.md
  inbox/             raw input waiting to be processed
  workflow/          /hga:issue's app-specific pages (start, gate, live test, pitfalls)
  quality/           contradictions between sources and measurements
  policies/          source-order.md, the evidence rules
  map/               generated note map per app
  metrics/           one JSON metrics record per /hga:issue run (step 12 writes it)
  hga.config.json    the team configuration
```

- **Reading:** [`/hga:knowledge <question>`](skills/knowledge/SKILL.md), or step 0 of [`/hga:issue`](skills/issue/SKILL.md) and [`/hga:triage`](skills/triage/SKILL.md). The skill pulls first.
- **Writing:** a new finding goes to `notes/` with frontmatter (`title`, `verified_at`, `status`,
  `review_after_days`) and a `## Sources and verification` section. Canonical pages change only with evidence.
  No secrets, passwords, tokens or personal data.
- **After writing:** `kb_commit.py -m "<message>" -- <pages>` takes a lock in the knowledge base's `.git`
  (parallel sessions write the same checkout), snapshots the last commit plus the given pages in a temporary
  index, rebuilds the note map (`build_map.py`) and validates (`validate_kb.py`: frontmatter, links,
  credential-like content) in that snapshot, commits exactly it, then pulls with rebase and pushes — so what is
  validated is what is committed, without other sessions' unfinished pages. The skills do this
  themselves; the scripts are in `skills/knowledge/scripts/`.

### The metrics record

At the end of step 12, `hga_issue.py metrics-record <owner/repo> <n>` writes the run's numbers as JSON to
`metrics/<owner>/<repo>/<n>-<start>.json` in the knowledge base, and the skill commits that one file. One file
per run, so parallel sessions never conflict and a re-run of the issue gets a new file. A record holds:

- the start and end, and each of the 13 steps' state, start and end (the issue pane stamps them), and how the
  run closed (`closure`: `verified_complete`, `completed_with_exceptions` with a skipped step, `report_sent` with a
  step still open, or `null` before the report);
- the elapsed breakdown — wall clock, active time, review wait, pauses — for the run and for each section
  (Prepare, Build, Review, Finish);
- tokens from the session transcripts (subagents included), in total, per section and per model;
- the difficulty and the review rounds as reported, the risk and size classes, and the issue's Effort;
- the account's five-hour usage at the start and the end. This is account-wide (every session moves it), so it
  is context, never the issue's cost.

Once the claim holds (step 1), `hga_issue.py metrics-start <owner/repo> <n>` writes a **run marker** to the same
path (`"stage": "started"`), which the record overwrites at step 12. A marker that is still there a day after
its start is a run that never reached the report: the aggregate reports it as `aborted`, and the dashboard shows
the abort rate.

The schema (`"schema": 1`) is in the knowledge base's `metrics/README.md`; `validate_kb.py` checks each
record. Records are data for aggregation per repository and period; nothing reads them back into a session.

### The dashboard

`hga_issue.py metrics [--repo owner/repo] [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--format json|csv] [--cost]`
flattens every schema-1 record (others are skipped with a warning) into rows for charts: `kind=run` (one per
run), `kind=section` (one per run and section) and `kind=model` (one per run, section and model). Sections add
up to their run, models to their section. `--cost` adds `api_cost_usd_est`: the tokens at API list
prices from `skills/issue/scripts/prices.json` (Claude models from Anthropic's pricing page, the GPT models Codex
runs use from OpenAI's, each provider with its date and source; `~/.claude/hga/prices.json` adds or replaces
entries) — an estimate of what they would cost on the API, **not** what a subscription costs.

`hga_issue.py metrics --by repo [--cost] [--format text|json|csv]` is the **portfolio**: one line per
repository and a last `(all)` line — runs, finished, abort rate, median and p90 lead time without pauses,
median active time, median and total tokens, median review rounds, the share of runs with 2+ rounds (rework
rate), first and last start date, and the API-price estimate. It takes the same filters.

`hga_issue.py usage [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--by host|model|day] [--format text|json|csv]`
reads this machine's agent logs, not the knowledge base: every Claude Code session (`~/.claude/projects`,
subagents included) and every Codex session (`$CODEX_HOME/sessions` and `archived_sessions`, default `~/.codex`) in the period,
planning work included — rows per host (`claude-code` / `codex`), model and day with sessions, calls, the four
token fields (Codex's cached input counts as cache reads, not as input) and the API-price estimate (empty for a
model without a price). A Codex session crossing the period's edge counts only its part inside. Codex's log is
its own format, not a documented API, so a Codex update can change what it reads.

[`/hga:dashboard`](skills/dashboard/SKILL.md) uploads those rows (CSV) to a claude.ai **Data** artifact (the type was called Dashboard before) as an attached file: tiles,
lead time per issue by difficulty (without pauses by default — `lead_s` = `wall_s` − `pause_s`, so a machine
that was off overnight does not count; a filter puts the pauses back), solving speed per week, elapsed by section (stacked), tokens and the cost
estimate by section and model, review rounds, and the account's five-hour usage as context; filters for the
repository and the period. Under the runs, an "Agent usage" section charts `usage --by day` (uploaded as a second
file): the machine's tokens and cost estimate by host and model per day or week. The knowledge base stays local, so the dashboard is a snapshot:
[`/hga:dashboard refresh`](skills/dashboard/SKILL.md) uploads new rows. Its link is kept as `dashboard_url` in the machine configuration.
Whoever can open the dashboard can read the attached rows; it is private until you share it.

## Review providers

| Provider | How it is asked | Waiting |
|---|---|---|
| `local` | The `code-review` skill on the PR, repeated after each round of fixes | — |
| `codex` | `@codex review` comment (the Codex GitHub app must be installed) | `review-wait` reads the Codex summary comment and its inline findings |
| `copilot` | `gh pr edit --add-reviewer @copilot` (Copilot code review must be enabled; gh 2.88+) | `review-wait` waits for Copilot's review of the head commit |
| `greptile` | `@greptileai` comment (the Greptile GitHub app must be installed) | `review-wait` waits for Greptile's review of the head commit |

The local review runs on every PR, whatever the provider. Copilot and Greptile support is newer than Codex's:
report problems as issues.

## The panes

**Experimental.** The panes and the progress band run on Claude Code's mod API, which is in early access: a Claude
Code release can change or break them regardless of this plugin's version, and they are not covered by its
[versioning](#versioning-and-stability). The skills work without them, except [`/hga:issue`](skills/issue/SKILL.md): its
step gates and metrics record live in the issue pane's `mcp__hga__step` tool, so without the hooks module it
stops at step 0, before the claim.

### Issue pane

[`/hga:issue`](skills/issue/SKILL.md)'s 13 steps (0 Start … 12 Report) in four sections (Prepare, Build, Review, Finish). At the top the
issue, the counter and the elapsed time, below it a progress bar per section; each section is one row
(`5/5 ›`, `1/2 · 1 skipped ›`), and only the running section is open, with its steps and evidence. Clicking a
section's name opens or closes it.

![The issue pane near the end of a run: four sections, Finish open with one skipped step](docs/issue-panel.png)

- Steps: ✓ done (green) · ◐ in progress · ! skipped, with the reason · ○ not yet. Section icons: ☰ Prepare,
  ✎ Build, ⌕ Review, ⚑ Finish. One accent color (the running step and the bar), green checks and a warning
  color — everything else dim; colors are theme keys.
- The model reports the state with the `mcp__hga__step` tool (`issue`, `step` 0–12, `state`, `evidence`,
  `verb`, `started_at`); [`/hga:issue`](skills/issue/SKILL.md)'s checklist section requires a call at every state change.
- **Machine-checked steps** — 3 Worktree, 5 Build + tests, 7 PR, 8 Review, 9 In review: their ✓ means a script
  checked the facts, not only that the model typed evidence. `HGA evidence <owner/repo> <n> --step N` checks them
  (the worktree and its base; the gate's exit code on the current HEAD and files, recorded by `HGA gate`; the
  PR's state, head and closing reference (or `Ref #n` where the skill uses it); an unchanged head, finished CI
  and, with a review bot (not for a low class or the quick track), a clean review of the head recorded by
  `review-wait` or the maintainer's closing with its follow-up issue; the status read back) and writes
  `~/.claude/hga/issue/<owner>-<repo>-<n>.evidence.json`. The step tool rejects such a step's `done` when the
  record is missing, a fact failed, the entry was edited, or it is older than the step's `in_progress`.
  Still reported by the model, not checked: the local `code-review` result, test counts and base failures, the
  live test, and the other steps.
- **A closed checklist before the report:** the step tool rejects step 12's `done` while a step 0–11 is not yet
  reported or still in progress, and names them. A skipped step (with its reason) closes it: the report can say
  honestly what was left out, and the run counts as finished with an exception.
- A long evidence ends in `…` on a narrow pane: **double-click** the step's name to wrap the row onto several
  lines, double-click again to bring it back to one.
- A button on the right of the footer (`🎫 web-app#142 8/13`, dim while the pane is closed) toggles the pane;
  so does [`/issue-pane`](#issue-pane). The first report opens the pane; once you close it, only a new issue reopens it.

  ![The footer button: the issue and its progress](docs/footer-button.png)

- Every report writes its state to `~/.claude/hga/issue/<owner>-<repo>-<n>.json`: from there the triage panel
  sees the implementations running in parallel. The file also keeps each step's start and end and the
  five-hour usage at step 0's start and step 12's `done`: the metrics record is made from them. After a plugin update or restart the pane restores the session's
  own issue from that file.

### Triage panel

In the same style: the running implementations of the repository (with a slot counter against
`parallel.max_per_repo`), the finished ones, the current triage branch with the five verdicts, and the issue
groups of `hga_issue.py next` (Ready, Needs a human, Blocked, Needs info, In progress, In review, Untriaged).

![The triage panel: the plan usage, four free implementation slots, the finished runs and the issue groups](docs/triage-panel.png)

- **Launch:** the implementation starts as a **subtask** of the triage session (`start_session`,
  `use_worktree: true`, without `cwd` — the main checkout is the same project, so the app would drop a `cwd`;
  the work happens in a `../<repo>-<n>` worktree opened from the main checkout): it shows nested under the
  triage in the sidebar, the triage gets a
  notification when it ends a turn, and archives it after the merge. Archiving the triage archives its subtasks
  too. (Before 0.2.0 a manual scheduled task, `hga-issue-<repo>-<n>`, launched it.)
- **Activation:** loading [`/hga:triage`](skills/triage/SKILL.md) (or the Skill tool), [`/triage-pane`](#triage-panel), a `next` run, or a `phase` call. The
  repository comes from the session's git remote; [`/triage-pane owner/repo`](#triage-panel) switches.
- **Running:** from the issue pane's state files of this repository's issues (the issue id inside the file decides,
  in any letter case — not the file name, which `acme/web-api` shares with `acme/web`), every minute. An unfinished issue silent for 60 minutes is
  marked stalled and frees its slot; past In review (step 9) it no longer takes a slot. **Finished** means the
  report went out over a closed checklist: ✓ green when every step 0–11 was done or not applicable, ✓ in the
  warning color when one was skipped. A report sent while a step was still open (an older state file) stays among
  the running ones, marked `!` and `report · N open`, and takes no slot. Finished issues stay for a day,
  unfinished ones for a week; ✕ hides one until it reports again. In the desktop app, an issue's name jumps to
  its session.
- **Issues:** `hga_issue.py next <repo> --json` every five minutes, and right away after a session changes a
  label, a prerequisite or a status.
- **Why `-pane`:** `/issue` and `/triage` are taken by the plugin's own skills ([`/hga:issue`](skills/issue/SKILL.md)'s short name is
  `/issue`). If a pane command cannot be registered, the mod says so in a toast; the panes still work from the
  footer button and the skills.

### Intent pane and progress band

Shows [`/hga:intent`](skills/intent/SKILL.md)'s run, in the same color scheme as the other two panes.

- **Pane** ([`/intent-pane`](#intent-pane-and-progress-band)): at the top the intent's name and the issue (a link to GitHub), below it the **full picture** bar — the
  coverage of the intent.md's eight sections (✓ done = 1, ◐ partial = ½, ○ empty), the number of open questions
  and the readiness gate's verdict (PASS green, WARN yellow, BLOCK red). Then the nine stations (Intent, Context,
  Interview, Research, Draft, Approval, Knowledge base, Issue, Handoff) with their evidence, and the sections one
  by one.
- **Progress band above the prompt:** the intent's path in one row —
  `◎ web-app-intent-xlsx-source  ◐ Intent Interview · 1 question · WARN › ○ Issue  ✕`.
  While the intent runs, Intent shows the current station; once the issue exists it turns green with the issue
  number, a link to GitHub. Triage and the build are not on the band: they run in parallel, often several at
  once, and their own panes show them. After the handoff (station 8 done or skipped) the band goes by itself.
  Clicking the intent's name opens the pane, `✕` hides the band (a new intent shows it again); during a survey
  the band gives way.
- The model reports with the `mcp__hga__intent` tool (`intent`, `step` 0–8 + `state`, `evidence`, `sections`,
  `questions`, `verdict`, `file`, `issue`); only the changed fields are needed.
- Every report writes the state to `~/.claude/hga/intent/<intent>.json`. After a plugin update or restart, at
  start and on [`/intent-pane`](#intent-pane-and-progress-band), the intent comes back from there — only the session's own (by the `session`
  field). If the write fails, the pane works the same.

### The readiness gate

`skills/intent/scripts/intent_check.py <intent.md> [--json]` — without a model: from 100 points, −45 per error
and −20 per warning; BLOCK if there is an error, PASS from 85. Errors: a missing title; an empty problem, desired
outcome or affected section; no numbered criterion; no "Given … when … then …" scenario; a `[blocking]` open
question; a leftover placeholder (`<…>`, TBD, TODO). Warnings: no edge case, fewer scenarios than criteria, a
current state without a SHA, an empty "Out of scope". The `##` headings and the scenario keywords are fixed
English markers, whatever the configured language. Self-test: `--self-test`.

## Development

See [CONTRIBUTING.md](../../CONTRIBUTING.md).
