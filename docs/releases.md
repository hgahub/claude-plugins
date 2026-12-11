# Releases

The `hga` plugin uses stable `X.Y.Z` versions and matching `vX.Y.Z` Git tags.
Its version must agree in `plugins/hga/.claude-plugin/plugin.json`, `plugins/hga/.codex-plugin/plugin.json` (Codex
installs the version it reads there) and the `hga` entry of `.claude-plugin/marketplace.json`. The root npm package is private build tooling, not a published package.

## Prepare a version PR

1. Start a branch or worktree from the current `origin/main`.
2. Choose a higher version: patch for fixes, minor for compatible features, major for breaking changes.
   From 1.0 on, a change to anything the [stability promise](../plugins/hga/README.md#versioning-and-stability)
   covers needs a major version and a migration note in the PR (what changes, what users run, what
   `/hga:init check` detects); the experimental panes do not. While below 1.0, use a minor increment for breaking
   changes and call them out in the PR.
3. Run `python3 scripts/version.py --set X.Y.Z` with the chosen version. This updates every manifest that
   carries the version; it does not commit, tag or push. Review the changes and describe the release's user-visible changes
   and any migration steps in the PR.
4. Re-check the [compatibility table](../plugins/hga/README.md#compatibility) with the current Claude Code:
   update the cells you measured, its "Checked on" line, and the Claude Code version in both mod-API notes
   (`README.md`, `plugins/hga/README.md`). A cell nobody measured stays "not tested".
   Measure the Codex column again too, with the current Codex CLI in a clean profile (`CODEX_HOME` set to an empty
   folder): add the marketplace from the PR's branch (`codex plugin marketplace add hgahub/hga-plugins --ref
   <branch>`), `codex plugin add hga@hga-plugins` without a hooks error, the five planning skills listed, each one
   running a bundled script, and a `/hga:issue` request answered as Claude Code only. Update the cells, the date and
   the Codex version. On Windows, start the TUI with `codex --no-daemon` when `CODEX_HOME` is a long path: the
   background server's control socket path then exceeds `SUN_LEN`, and the TUI does not start (codex-cli 0.175.0).
   Start it with `-a on-request -s workspace-write` too, and in a new thread after the Windows sandbox setup: a
   thread started before that setup refused every command without asking ("`sandbox_approval` is false").
5. Run the live smoke test from the version branch's checkout: `python3 smoke-test/run.py --host both` (on
   Windows `py -3 smoke-test/run.py --host claude`, and the Codex host on macOS or Linux; see below). It runs a few small real tasks through this checkout's skills headless — a knowledge note, an
   app review of a fixture repository and an intent draft — each in a temporary copy, with a temporary
   knowledge base and configuration and no GitHub token, and checks each without a model. Every task passes;
   a host that is not installed is reported as skipped. Each run appends a line to `smoke-test/results.jsonl`
   (not committed): keep the lines for the PR's description in step 6. Rough cost on Claude Code: about USD 1.3–2 and 3–4 minutes for the
   three tasks (2026-12-11, the default model: USD 0.27–0.60 for the note, 0.44–0.55 for the app review,
   0.57–0.80 for the intent). On Codex it uses the hga plugin installed in the Codex profile
   (`codex plugin add hga@hga-plugins`), not this checkout's — its row checks the version branch only
   after the marketplace is added from it (as in step 4) — and a ChatGPT plan's usage instead of a bill. On
   Windows the Codex column cannot be checked yet: with codex-cli 0.175.0 the files its sandbox writes are not
   readable to the check (`Permission denied`), and its temporary folders cannot be removed afterwards (the runner
   names them; remove them by hand from an elevated shell). Run the Codex host on macOS or Linux.
6. Commit, push and open a PR. Wait for CI, then merge. Do not tag the feature branch: squash and rebase
   merges can change its commit SHA.

Use `python3 scripts/version.py` to check consistency without modifying files. CI runs this check alongside
the existing Python tests. Stable versions only are supported; prerelease and build suffixes are rejected.

## Publish the merged version

From a clean checkout, replace `X.Y.Z` with the merged version and run:

```sh
git fetch origin main --tags
git switch --detach origin/main
python3 scripts/version.py --tag vX.Y.Z
git tag -a vX.Y.Z -m 'Release vX.Y.Z'
git push origin refs/tags/vX.Y.Z
```

The tag push is the publication decision. `.github/workflows/release.yml` then:

1. Requires the tagged commit to be in `origin/main` and the tag to match every manifest.
2. Calls the full existing CI workflow at the tagged revision: Python tests on Linux and Windows
   (no macOS: GitHub's hosted macOS runners often go unassigned),
   plugin validation, pane tests and the TypeScript check. The documentation path exclusions do not apply
   to this reusable-workflow call.
3. Creates a GitHub Release with generated notes from merged PRs and GitHub's source archives, after all
   checks pass. Write access is limited to this final job; the built-in `GITHUB_TOKEN` is sufficient.
4. Moves the `stable` branch to the tagged commit, creating it on the first release. It only fast-forwards:
   a tag older than `stable` leaves it unchanged.

Check the **Release** run in Actions, the resulting release on GitHub, and that `stable` points at the tag
(`git ls-remote origin stable`). No npm credentials or npm publish step are needed. No tag, release or `stable`
move is created merely by merging the workflow or the version PR.

## What an update installs

Users add the marketplace at the `stable` branch (`claude plugin marketplace add hgahub/hga-plugins#stable`),
so `claude plugin update hga@hga-plugins` installs the latest release, never an unreleased commit. `main` is the
development line. An update brings a new copy only when the plugin's `version` changes, which each release does.

An installation added without `#stable` follows `main`. Adding the marketplace again does not change its source,
so move it once; removing the marketplace uninstalls the plugin, but hga keeps its configuration and knowledge
base outside the plugin (`~/.claude/hga/`, the knowledge base folder), and both stay:

```sh
claude plugin marketplace remove hga-plugins
claude plugin marketplace add hgahub/hga-plugins#stable
claude plugin install hga@hga-plugins
```

A marketplace declared for a project (`--scope project`, in a committed `.claude/settings.json`) is moved with
`--scope project` on all three commands, once, by one person, who commits the changed settings file.

A marketplace declared in a settings file's `extraKnownMarketplaces` (user, project or managed settings) cannot
be moved with these commands: the settings declare the old source again, and an `add` from another source fails
with "its source doesn't match its extraKnownMarketplaces entry". Change the entry first, then add it again.
That `add` matches the entry and replaces the marketplace's clone. The plugin stays installed and needs no
reinstall:

```json
"extraKnownMarketplaces": {
  "hga-plugins": {
    "source": { "source": "github", "repo": "hgahub/hga-plugins", "ref": "stable" }
  }
}
```

```sh
claude plugin marketplace add hgahub/hga-plugins#stable
```

Between the two steps the marketplace disappears from the CLI (`claude plugin marketplace update hga-plugins`
answers "Marketplace 'hga-plugins' not found"), because its recorded source no longer matches the entry. The
`add` brings it back. Tried with Claude Code 2.1.336 on Windows 11 on 2026-12-11, moving a user-settings entry
from `hgahub/claude-plugins` to `hgahub/hga-plugins`. A managed-settings entry is changed by whoever manages
it.

## Repository rename

On 2026-12-09 the repository was renamed in place from `https://github.com/hgahub/claude-plugins` to
`https://github.com/hgahub/hga-plugins`, so that its name matches the marketplace ID. The history, issues, pull
requests and releases moved with it; the marketplace ID (`hga-plugins`), the plugin ID (`hga`), the skill names
and the configuration's location did not change.

An existing installation needs nothing: GitHub redirects the old slug, for HTTPS and SSH alike. Tried with Claude
Code 2.1.336 on Windows 11: with the marketplace still recorded as `hgahub/claude-plugins#stable` and its clone's
remote on the old URL, `claude plugin update hga@hga-plugins` refreshed the marketplace and ran without an error.
New installations use `claude plugin marketplace add hgahub/hga-plugins#stable`. Moving an old installation to
the new slug is optional; the commands are the ones above, or, for a marketplace declared in
`extraKnownMarketplaces`, the settings change and `add` described there.

The redirect lasts only while nothing else takes the old name. To recover:

- Never create a repository named `hgahub/claude-plugins`: a repository under the old name ends the redirect, and
  every installation added under it stops updating.
- If the rename has to be undone, rename it back (`gh repo rename claude-plugins --repo hgahub/hga-plugins`) while
  the old name is still free; GitHub then redirects the new name instead.

## Retry and corrections

For a transient runner or publication failure, rerun the failed jobs in the same Actions run. An existing
release is left unchanged, and a tag moved or removed while CI ran prevents publication. Never force-move
a published version tag. For a code, manifest or workflow defect, fix it in a PR, choose a higher version,
merge and push a new tag. If the `stable` step failed after the release was created, rerunning the job moves it.
If it fails because the token may not update workflow files, fast-forward it yourself, never with `--force`:
`git push origin refs/tags/vX.Y.Z^{commit}:refs/heads/stable`. Do not push anything else to `stable`.
