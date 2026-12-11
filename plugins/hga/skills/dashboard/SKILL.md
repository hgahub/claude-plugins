---
name: dashboard
description: Use when someone wants to see how the hga issue runs went — a portfolio across repositories, lead times, elapsed time per section, tokens, an API-price cost estimate, review rounds, risk classes, aborted runs, plan usage — across repositories and over a period, plus this machine's whole Claude Code and Codex token use. Aggregates the knowledge base's metrics records (written by /hga:issue step 12) with `hga_issue.py metrics` and the local agent logs with `hga_issue.py usage`, then creates a claude.ai Data artifact (the type formerly called Dashboard) on first use or refreshes the existing one with the new rows.
user-invocable: true
disable-model-invocation: true
argument-hint: "[refresh]"
---

**Run this skill only when the user started it themself** (`/hga:dashboard` in Claude Code, or asking for
`hga:dashboard` by name). If you reached this file on your own — by a search, a file read or another skill's
Hosts fallback — do not follow it: tell the user to run `/hga:dashboard` in Claude Code, and stop.

# Metrics dashboard

**Claude Code only.** On another host (Codex, for example) start nothing: answer in one line that this skill
runs only under Claude Code, with the command to run there (`/hga:dashboard`).

A colorful, interactive dashboard on claude.ai over the `/hga:issue` runs, filterable by repository and period,
built on the claude.ai **Data** artifact type (called **Dashboard** until late 2026; a dashboard made then is
the same kind of artifact and is refreshed as it is).
The knowledge base is local (or a git repository), so the dashboard holds a **snapshot**: the rows are an
attached file, refreshed by running this skill again. One dashboard per user: its link is in the machine
configuration.

- `HGA` = `python3 "${CLAUDE_PLUGIN_ROOT}/skills/issue/scripts/hga_issue.py"` (`python` on Windows). Spell it
  out in every Bash call — a shell variable does not split in zsh.
- `K` = `knowledge_dir` from `HGA config` (default `~/.hga/knowledge`). From the same output: `language` (the
  dashboard's words: title, headings, labels, notes — column names and model ids stay as they are), and
  `dashboard_url` (the existing dashboard, if any; it lives in `~/.claude/hga/config.json`).
- `F` = `<scratchpad>/hga-metrics.csv` and `U` = `<scratchpad>/hga-usage.csv` (this session's scratchpad
  directory; never inside the knowledge base or a repository).

`/hga:dashboard` creates the dashboard if there is none, otherwise refreshes it. `/hga:dashboard refresh` only
refreshes the data, and stops with a note if there is no dashboard yet. A request to change the page ("add a
chart of …") is a refresh plus that change.

## 1. Preconditions

- The `Artifact` tool must offer the **Data** type: `Artifact` `action: "list"`, `scope: "types"` (no
  `type_query`), and take the type titled "Data" — or, should it be renamed again, the one whose description
  covers dashboards and metrics pages ("Dashboard" was its earlier title). Use that listing's `type_url`;
  never a remembered one. Without such a type (no claude.ai Artifacts in this session), say so and stop; the
  rows can still be had as a file: `HGA metrics --cost --format csv`.
- If `K` has a remote, pull first (`git -C "$K" pull --ff-only --quiet`): every team member's runs land there.
  If `K` does not exist, say so and suggest `/hga:init`.

## 2. Aggregate

```bash
HGA metrics --cost --format csv > "$F"
```

All repositories and all dates: the dashboard filters them itself. Show the stderr lines to the user (skipped
records, models without a price, the cost note, the outcome counts with the abort rate). Count the `kind=run`
rows: with none, there is nothing to show yet — say that `/hga:issue` writes a run marker once its claim holds
and the record at the end of step 12, and stop. The file is a few hundred
bytes per run; above 8 MB (the type's limit) say so and narrow it with `--since`.

Then the portfolio for the chat: `HGA metrics --by repo --cost --format text` — one line per repository and a
last `(all)` line (runs, finished, abort rate, median and p90 lead time without pauses, median active time,
median and total tokens, median review rounds, the share of runs with 2+ rounds, first and last start date, the
API-price estimate). Keep its table for the hand-over (section 7). The page computes the same figures itself
from the `kind=run` rows (item 2 of section 6), so it follows the period filter; the two must agree for the
same period.

The rows (one table, the `kind` column tells them apart; the schema of the records behind them is in
`$K/metrics/README.md`):

| `kind` | One row per | Filled columns |
|---|---|---|
| `run` | run of `/hga:issue` | `run`, `repo`, `issue`, `verb`, `date` (start date), `started_at`, `ended_at`, `finished`, `outcome`, `closure`, `difficulty`, `review_rounds`, `done_review_rounds` (the done review's rounds in this run, empty when it recorded none and in older records), `risk` (low / standard / high, empty in older records), `size` (small / medium / large) and `effort` (low / medium / high), both empty in older records, `na_steps` (steps reported not_applicable); `wall_s`, `active_s`, `review_wait_s`, `pause_s`, `lead_s`; `calls`, the four token fields, `total_tokens`; `five_hour_start_at/_pct`, `five_hour_end_at/_pct`; `api_cost_usd_est` |
| `section` | run and section (`section`: Prepare, Build, Review, Finish; `section_index` 0–3) | the run's identity columns, elapsed (`lead_s` included), tokens, `api_cost_usd_est` |
| `model` | run, section and model (`model`: the model id) | the run's identity columns, `section`, tokens, `api_cost_usd_est` |

- The sections partition a run: their `wall_s`, tokens and cost add up to the run's. Model rows add up to
  their section's tokens. Never add run rows to section rows.
- `lead_s` = `wall_s` − `pause_s` (an empty `pause_s` counts as 0; an empty `wall_s` leaves it empty): the lead
  time without pauses — a machine that was off overnight shows as a pause, not as work. Pauses are measured per
  section too, so the sections' `lead_s` need not add up to the run's.
- `api_cost_usd_est` is the tokens at **API list prices**: an estimate, **not** what a Claude or ChatGPT
  subscription costs. Wherever it shows (tile, axis, tooltip, legend), its label says so.
- **The prices** are data, not code: `skills/issue/scripts/prices.json` (in the plugin) holds, per model-id
  prefix, its provider and the input, output, cache-write and cache-read price in USD per million tokens — the
  Claude models from Anthropic's pricing page and the GPT models that Codex runs record from OpenAI's — and per
  provider the `as_of` date and `source` URL; the longest prefix of a model id wins. To add a model or correct a
  price without waiting for a release, put a `prices.json` of the same shape next to the user's hga configuration
  (`~/.claude/hga/prices.json`): its providers and models add to or replace the shipped ones, entry by entry (a
  model entry is replaced whole; a model names a provider one of the files defines). A malformed file stops
  `HGA metrics --cost` with an error naming it. A model in neither
  file stays unpriced — named in the "no API price for …" warning, its tokens left out of the estimate, never
  counted as zero. The token fields follow the records' split: `input_tokens` without cache reads. The cost note
  (`note: api_cost_usd_est: …`) names the providers and dates of the prices used, the override if one of its
  entries priced something, and — when such models were priced — that Haiku 5.5 and the GPT models are at their
  short-prompt rates (100K and 272K tokens): the records are per section, not per request. Put the note on the page next to the cost figures.
- `five_hour_*` is the **account's** five-hour plan usage at the run's start and end: every session of the
  account moves it, parallel ones included. Show it as context for the period, never summed or attributed to
  an issue.
- A run without a transcript has empty token and cost cells, and only `wall_s` (its `lead_s` equals it); a run
  without step times has all its time in Prepare. Empty cells are gaps, not zeros.
- `outcome` (on every row of the run): `finished` / `unfinished` — the run wrote its record (step 12 `done` or
  not); `aborted` — only its start marker exists, 24 hours after the start (`--stale-hours`): the run never
  reached the report; `open` — only the marker, younger than that: it may still be going on; **empty** — a
  record from before the markers existed, which never had one. An `aborted` or `open` run has a run row only:
  no times, tokens or sections.
- `closure` (on every row of a record): `verified_complete` / `completed_with_exceptions` (a step skipped) /
  `report_sent` (the report went out while a step 0–11 was still open) — or empty while step 12 is not done and
  on markers. Older records get it from their steps. A `finished` run with `report_sent` is a report, not a
  finished checklist.
- **Abort rate** = `aborted` / (`finished` + `unfinished` + `aborted`). `open` runs and runs with an empty
  `outcome` are left out of both sides: an older run could not have been counted as aborted.

**Agent usage** — beside the runs, the machine's whole agent use, planning work included:

```bash
HGA usage --by day --format csv > "$U"
```

One row per host (`claude-code` / `codex`), model and `day`: `sessions` (active that day: summed over days it
becomes session-days), `calls`, `input_tokens` (without
cache reads), `cache_read_input_tokens`, `cache_creation_input_tokens`, `output_tokens`, `api_cost_usd_est`
(empty for a model without a price). It reads this machine's local logs — every Claude Code and Codex
session, not only hga runs — so it has no repository and never adds to the run rows. Show its stderr lines too
(unreadable lines, unpriced models, the cost note). No rows (no logs on this machine) is not an error: the
page's section then says so.

## 3. Say who can read it

Before every upload, say: everyone who can open the dashboard can read the attached files — repository names,
issue numbers, times, token counts and the cost estimate, and this machine's agent use per day and model; the
dashboard is private until the user shares it.
On the **first** upload (creating), and on the first refresh that adds the usage file, ask with
`AskUserQuestion` — "Upload the files (Recommended)" / "Not now" — and stop on "Not now". On a refresh, the
sentence is enough.

## 4. Create (no `dashboard_url`, or the old one is gone)

If `dashboard_url` is set, `Artifact` `action: "read"` on it first; if it is gone or the read says the user is
not a writer, say so and ask whether to make a new one (the old link is then replaced).

1. `Artifact` publish with the Data type's `type_url`, `title` = "hga metrics" in the configured
   language, `auto_open: "after_first_write"`, no files. The result carries the dashboard's `url` and the
   type's own instructions: **follow them** for everything about the store (documents, datasets, marking,
   `dash.*`, the check). Read the references they name before writing: `artifact-type/reference/features.md`
   (filters), `artifact-type/reference/design-defaults.md` and `artifact-type/reference/one-writer.md`.
2. Right away, write the `url` into `~/.claude/hga/config.json` as `dashboard_url`: read the file first and
   change only that key (keep `knowledge_dir` and the rest). `HGA config` must then print it.
3. Upload `F` and `U` to the dashboard's asset store (`Artifact` publish, `url`, `file_path`, `asset: true`,
   one call each); keep the `url` each reply gives (`/_blob/<id>`) as it is.
4. Write the store in one `ArtifactData` `batch`:
   - `dash/meta` — `{title, lang}`, `lang` = the configured `language` code.
   - `datasets/hga_metrics` — `title` "hga runs, sections, models" (in the language), a `description` saying
     what one row is and that the cost column is an API-price estimate, `source: {kind: "file", url, name:
     "hga-metrics.csv", format: "csv"}` (without `format` the type does not read the file as rows),
     `updated: {at: <HGA now>, by: "hga /hga:dashboard"}`. No `schedule` and not `fixed`: this skill refreshes
     it.
   - `datasets/hga_usage` — the same for `U`: `title` "Agent usage on this machine" (in the language), a
     `description` saying that one row is a host, model and day of every local Claude Code and Codex session
     and that the cost is an API-price estimate, `source: {kind: "file", url, name: "hga-usage.csv", format:
     "csv"}`, `updated`.
   - `dash/params` — the two filters and the pause mode (section 6), as `features.md` describes them.
   - `files/index.html` — the page (section 6).
5. Run the type's check as its instructions say, fix what it confirms, then hand over (section 7).

## 5. Refresh (`dashboard_url` set)

1. `Artifact` `action: "read"` on `dashboard_url`, then `ArtifactData` `get` `datasets/hga_metrics`. If either
   fails, go to section 4.
2. Upload the new `F` (as in 4.3), then one `ArtifactData` `update` of `datasets/hga_metrics`: the source's new
   `url`, `name` and `format: "csv"` (a dashboard made before the type was renamed may lack it), and `updated`
   (`at` = `HGA now`). Get it back and check the `url` and the `format`. If `dash/meta` has no `lang`, add it
   in the same call.
   Then the same for `U` and `datasets/hga_usage`; a dashboard made before it has no such dataset — `create` it
   as in 4.4 (the page's section comes with item 4 below).
3. The previous files are assets this skill uploaded and nothing references any more: remove them
   (`Artifact` `action: "delete"`, `url` = the dashboard, `path` = the asset id from each old `/_blob/<id>`).
4. Leave the page alone, unless the user asked for a change or it lacks a chart or a behavior from section 6
   (such as the pause toggle or the portfolio; an older version of this skill wrote it): then `get` `files/index.html` (and
   `dash/params` if a filter is missing), change only that, and run the type's check. A page that still draws
   one bar per run in "Lead time per issue" or "Elapsed by section" lacks item 3's dot chart and item 5's
   weekly bars: rewrite those two charts and the Runs table's section columns (item 10), nothing else. A page
   without the portfolio (item 2) gets it, with its calc, under the tiles; nothing else changes. A page without
   the "Agent usage" section (item 11) gets it at the end; the run charts stay as they are.

## 6. The page

Follow the Data type's instructions for the page's structure, colors and layout; d3 v7 as the global `d3`,
everything drawn inside `dash.onData` from `dash.data("hga_metrics")`. The CSV's cells arrive as text:
`Number()` the numbers (an empty cell is `null`, not 0), `"true"` is finished. One color per section and per
model, the same in every chart; each chart gets an `id`, a heading and a tooltip. Durations as `1 h 25 min` /
`40 min`, tokens as `1.2M` / `350K`, cost as `$12.40`. Size every horizontal axis's right margin from its last
tick label (`getComputedTextLength()` after drawing, then redraw) — a cut label fails the type's check
(`labels_cut`).

**Filters** (in `dash/params`, applied to every chart and tile): **repository** — "All" or one `repo` from
the data; **period** — on `date` (the run's start): last 7 / 30 / 90 days, this month, all, or a from–to
range; **pauses** — `exclude` (the default) or `include`. A calc or chart that reads the rows filters them by
repository and period.

**Lead time** is `lead_s` (without pauses) when `pauses` is `exclude`, `wall_s` when it is `include` —
everywhere it shows below: one calc (`lead`) picks the column, and every chart, tile and table reads it from
there, never `wall_s` directly. Every lead-time tooltip shows the lead time without pauses, the pauses
(`pause_s`) and the full wall time (`wall_s`), whichever mode is on.

From top to bottom:

1. **Tiles** (each a `dash.calc` over the filtered `kind=run` rows): runs, finished runs (with "n with open
   steps" under it — `closure` = `report_sent` — when n > 0, and "n with a skipped step" for
   `completed_with_exceptions`), **abort rate** (as
   defined in section 2, with "n of m runs" under it, and "no runs with a marker" instead of 0 % when m is 0),
   median lead time (with "without pauses" or "with pauses" under it, after the mode), median active time,
   total tokens, `api_cost_usd_est` total — labeled "API-price estimate (not the subscription cost)" — and
   median review rounds. The lead-time, time and token
   figures come from runs with a record (`outcome` not `aborted` / `open`).
2. **Portfolio** — every repository side by side, so the factory's repositories can be compared. It
   follows the **period** filter but **not** the repository filter: it always shows every repository in the
   period, and the selected one is highlighted (the others muted) instead of hidden. Clicking a repository's
   row sets the repository filter. One `dash.calc` (`portfolio`) over the period's `kind=run` rows gives one
   line per repository (most runs first) and an `(all)` line, with the same figures and rules as
   `HGA metrics --by repo` (section 2): runs, finished, abort rate (as in section 2; "—" when the repository
   has no run with a marker), median and p90 lead time (`lead`, after the pause mode), median tokens per run,
   total tokens, the API-price estimate, median review rounds and the share of runs with 2 or more rounds
   (the rework rate), and the last start date. Lead, tokens and rounds come from runs with a record; empty
   cells are gaps, never zeros. Two parts, sharing one row order:
   - a **table** with those columns, sortable by every column (the order carries over to the strips), the
     `(all)` line pinned last; a repository with fewer than 3 runs is marked "few runs", and its p90 shows
     "—";
   - three **strips** beside or under it, one row per repository: **lead time**, **tokens per run** and
     **review rounds** — one dot per run (partly transparent, slightly jittered on the rounds strip), and a
     tick for the repository's median, with the `(all)` median as a dashed vertical rule across the rows.
     The dots are colored by repository with one color per repository, the same wherever a repository is
     colored (item 9 too). The tooltip on a dot: `repo#issue`, start date, the value, and the lead time
     without pauses, the pauses and the wall time on the lead-time strip. The tooltip on a median tick: the
     repository, the number of runs and the median. Height: a fixed row height per repository, so it grows
     with the number of repositories, never with the number of runs.
3. **Lead time per issue** — a dot chart on a time axis: one dot per run with a record (`outcome` not
   `aborted` / `open`), x = `started_at`, y = the lead time (`lead`), colored by `difficulty` (easy / medium /
   hard / not reported). Its height is fixed, never derived from the number of runs; the dots are partly
   transparent, so overlapping ones stay readable. The tooltip: `repo#issue`, verb, the lead time without
   pauses, the pauses (`pause_s`), the full wall time (`wall_s`), active time (`active_s`), review wait and
   review rounds.
4. **Solving speed** — per week of `date`: finished runs (bars; a `report_sent` run stacked on top in the
   warning color, so a report over open steps never reads as a closed run), aborted runs (a second, muted bar beside
   them), and the median lead time (line), so the trend shows whether issues get done faster and fewer runs
   die on the way.
5. **Elapsed by section** — one stacked bar per week (Monday-based, on `date`) over the filtered runs that
   have `kind=section` rows, Prepare → Build → Review → Finish. Each segment is the section's **average per
   run** that week, in its lead time (its own `lead_s` or `wall_s`, after the mode), so the stack's height is
   the week's average lead time (averages, not medians: medians would not add up). Every week from the first
   to the last in the filter has a slot on the axis; an empty week stays empty. A toggle shows each week's
   section shares (100 %) instead. The tooltip per week: the week, the number of runs, and each section's
   average and share. Fixed height, as in item 3.
6. **Tokens and estimated cost by section and model** — from the `kind=model` rows over the filtered period:
   one stacked bar per section, stacked by model, with a toggle between tokens (`total_tokens`, or split into
   input / output / cache write / cache read) and `api_cost_usd_est`. The cost view's axis title says "API-price
   estimate, USD".
7. **Review rounds** — how many runs needed 0, 1, 2, … rounds (a histogram over `review_rounds`), and next to
   it rounds against lead time (one dot per run).
8. **By risk class** — the filtered `kind=run` rows with a record, grouped by `risk` (low → standard → high, then
   "not classified" for an empty cell: older records, or a run where `HGA risk` never ran), one color per class,
   the same wherever the class shows. Per class: the number of runs, the median lead time and active
   time (`active_s`) as paired bars, the median and the spread of `review_rounds`, and the average `na_steps`
   (the gates the class made not applicable). The subtitle says that the class comes from the changed files
   (`HGA risk`), so it shows whether low-risk runs really are cheaper and high-risk ones get more review. A
   class with fewer than 3 runs is shown, but its bars are marked "few runs".
9. **Five-hour plan usage (account)** — on a time axis, one segment per run from
   `five_hour_start_at`/`_pct` to `five_hour_end_at`/`_pct`, colored by repository; the subtitle says it is the
   whole account's usage (all sessions, parallel ones included), context for the period, not the issue's cost.
   Runs without both snapshots are left out, and the chart says how many.
10. **Runs** — a table of the filtered `kind=run` rows (run, repo, issue, start, outcome, lead time, Prepare,
   Build, Review, Finish, pauses, active, difficulty, risk, n/a steps, rounds, tokens, cost estimate), newest
   first, keyed on `run`; aborted runs stand out. The four section columns are the run's section lead time
   (from its `kind=section` rows, after the mode), `—` when the run has no section row.
11. **Agent usage** — from `dash.data("hga_usage")`, its own section under the run charts, headed with the
   subtitle that it is every Claude Code and Codex session on this machine (planning work included, not only
   hga runs) and that it has no repository: it follows the **period** filter (on `day`) but not the repository
   filter or the pause mode. Tiles: total tokens and the API-price estimate (labeled as in item 1), each split
   by host. A stacked bar chart per day — per week (Monday-based) when the period spans more than 31 days —
   stacked by host and model (one color per model, as in item 6), with a toggle between tokens (the four token
   fields added up) and `api_cost_usd_est`; every day or week of the period has a slot. A table by host and
   model: **session-days**, calls, the four token fields, the cost estimate ("—" when unpriced, never $0).
   Tooltips: the day or week, host, model, the sessions (a day) or session-days (a week), the four token fields
   and the cost. A row's `sessions` counts the sessions active that day: a session that runs over two days is in
   both rows, so a sum over days is session-days, never labeled "sessions". Its cost note sits beside it.
   No rows in the period: "No agent usage in this period".

A filter that leaves no rows shows "No runs in this period" in each chart, not an empty axis.

## 7. Hand over

In the configured language, briefly: the link; what it shows (how many runs, repositories, period, the abort
rate and since when markers exist); the portfolio table from section 2 (in a code block), with one sentence on
what stands out — the slowest or most expensive repository by median, and the one with the most rework —
only where it has 3 or more runs; the agent usage's totals by host for the period; that the
cost is an estimate at API list prices, not the subscription's cost, and the five-hour usage is account-wide
context; that it is a snapshot as of now, refreshed by `/hga:dashboard refresh` (after new `/hga:issue` runs);
and that it is private until shared, and whoever can open it can read the attached rows. On a refresh: the
number of runs before and after.
