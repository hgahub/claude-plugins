# hga-plugins

Claude Code plugins by [hgahub](https://github.com/hgahub), in one plugin marketplace (`hga-plugins`). The planning
skills and the app review also run under Codex ([Codex](#codex)).

> The panes are experimental: they use Claude Code's mod API, which is in early access and may change between
> releases, and the plugin's [versioning](plugins/hga/README.md#versioning-and-stability) does not cover them. Checked
> with Claude Code 2.1.325 and 2.1.309 (desktop app) and 2.1.314 (CLI): see the [compatibility table](plugins/hga/README.md#compatibility).

## Install

```
claude plugin marketplace add hgahub/hga-plugins#stable
claude plugin install hga@hga-plugins
```

Then run [`/hga:init quick`](plugins/hga/skills/init/SKILL.md) in Claude Code: a local knowledge base with the
defaults (status labels, GitHub comments, local review), after at most two questions. `/hga:init` changes any of
it later and offers the choices `quick` skipped. Update with `claude plugin update hga@hga-plugins`, then
`/reload-plugins` (or a new session): `#stable` follows the releases, so an update installs the latest release.
Added the marketplace without `#stable`? [Move it once](docs/releases.md#what-an-update-installs).
Installed it under the old name, `hgahub/claude-plugins`? It keeps updating: GitHub redirects the old slug
([repository rename](docs/releases.md#repository-rename)).

### Codex

The planning chain (`hga:init`, `hga:knowledge`, `hga:intent`, `hga:new-issue`, `hga:triage` A–C) and
`hga:app-review` install into the Codex CLI from the same repository and branch:

```
codex plugin marketplace add hgahub/hga-plugins --ref stable
codex plugin add hga@hga-plugins
```

Then ask Codex for the quick setup: "Use hga:init quick." Codex has no slash commands for skills: call one by name
in plain text ("Use hga:init quick.") or pick it from the `$` skill list (`$hga:init`); `/hga:init` answers
"Unrecognized command". `hga:init` and `hga:dashboard` start only by their command: name them (`$hga:init`, or
"Use hga:init quick."); a request such as "set up hga" alone does not pick them. Claude Code only: `/hga:issue`, `/hga:dashboard`, the panes and the progress band, and
triage's parallel launch (branch D); under Codex they answer in one line with the command to run in Claude Code.
Details: [Install on Codex](plugins/hga/README.md#install-on-codex) and the [compatibility
table](plugins/hga/README.md#compatibility).

**[Watch the 1-minute demo](https://youtu.be/PjG8Qn52Rk0)** to see hga take a GitHub issue from triage through
implementation, testing, and review.

**[Follow the Quickstart](https://github.com/hgahub/hga-plugins/blob/stable/docs/quickstart.md)** to install hga
and run it on a small issue in your own repository.

## Plugins

### hga

Takes GitHub issues from intent and triage to a reviewed pull request, with a shared, evidence-based knowledge base.

The groups below describe each skill's primary role. `/hga:init` and `/hga:dashboard` start only by their command:
Claude does not pick them by itself, and their descriptions stay out of other sessions' context. The other six can
be invoked by either the user or Claude, and the chain's skills load one another.

#### User-invoked

Entry points for setting up the plugin, starting work and inspecting results.

- [`/hga:init`](plugins/hga/skills/init/SKILL.md) — checks prerequisites and sets up the knowledge base,
  team and machine configuration;
- [`/hga:intent`](plugins/hga/skills/intent/SKILL.md) — turns a few sentences into an intent.md through
  interviewing and research, with a readiness gate;
- [`/hga:triage`](plugins/hga/skills/triage/SKILL.md) — vets and prepares issues, picks the next one and
  launches a parallel implementation session;
- [`/hga:issue`](plugins/hga/skills/issue/SKILL.md) — takes an issue through implementation, tests, PR,
  review, cleanup and a measured report; also launched by triage;
- [`/hga:dashboard`](plugins/hga/skills/dashboard/SKILL.md) — creates or refreshes a dashboard of issue
  run metrics, including lead time, tokens, estimated API cost and review rounds;
- [`/hga:app-review`](plugins/hga/skills/app-review/SKILL.md) — reviews a checkout of your own application on
  eleven dimensions, with evidence, into an interactive report in its `.hga/app-review/` folder, and hands the
  critical findings to `/hga:intent`; no hga setup needed.

#### Model-invoked

Helpers Claude can use within a workflow. You can also invoke either command directly.

- [`/hga:new-issue`](plugins/hga/skills/new-issue/SKILL.md) — turns an approved intent into a GitHub issue
  and puts it on the board, as part of the intent workflow or on its own;
- [`/hga:knowledge`](plugins/hga/skills/knowledge/SKILL.md) — reads and writes the shared knowledge base,
  with dates and sources, whenever context or verified findings need to be kept.

#### Panes

Commands that toggle live views of the workflows.

- [`/intent-pane`](plugins/hga/README.md#intent-pane-and-progress-band) — the intent's stations and coverage;
- [`/issue-pane`](plugins/hga/README.md#issue-pane) — the running issue's steps;
- [`/triage-pane`](plugins/hga/README.md#triage-panel) — the repository's triage dashboard.

The progress band above the prompt appears automatically while an intent is running.

GitHub is required; Slack, a GitHub project board and a review bot are optional. Details:
[plugins/hga/README.md](plugins/hga/README.md).

## Contributing

Open an issue rather than a pull request. Development, checks and releases: [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
