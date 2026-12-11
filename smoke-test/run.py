#!/usr/bin/env python3
"""Live smoke test of the hga skills before a release (#142).

    python3 smoke-test/run.py [--host claude|codex|both] [--only id,...] [--runs N] [--model M] [--timeout S]

Runs each task of `smoke-test/tasks.json` through a host CLI headless, each in a fresh temporary copy of its
fixture, then the task's model-free check in that copy, and appends one JSON line per run to
`smoke-test/results.jsonl` (`--results` names another file). Exit 1 if any run failed, or if none ran; a host whose
CLI is not installed is reported as skipped, not failed.

  claude  `claude -p --plugin-dir <repo>/plugins/hga --output-format json <prompt>` — the plugin of this checkout,
          with the installed `hga@hga-plugins` turned off for the run.
  codex   `codex exec --json <prompt>` — the hga plugin as installed in the Codex profile
          (`codex plugin add hga@hga-plugins`).

Isolation: the host and the check run in the temporary copy (under `--scratch`; on Windows `~/.hga-smoke`, since
Codex's Windows sandbox refused to write under %TEMP% with codex-cli 0.175.0), with `HGA_KNOWLEDGE_DIR` pointing to a temporary
knowledge base (the task's `kb` fixture, or an empty folder), `HGA_USER_CONFIG` to a temporary configuration,
no project configuration, no GitHub token, an empty `gh` configuration folder, and TMP/TEMP/TMPDIR inside the run's
folder (nothing stays in the system's temp): the real knowledge base, `~/.claude/hga/config.json` and GitHub are
never touched. The home folder stays, so the host keeps its sign-in. With a Windows .cmd/.bat shim (npm's), an
argument cmd.exe would re-parse (a line break, a quote, & | < > ^ %) fails the run before the host starts.

A task (`tasks.json`, a list of objects):
  id        unique name
  skill     the skill it exercises (for the report)
  prompt    what the host is asked
  fixture   a folder under smoke-test/fixtures/, copied to the run's working folder
  check     the command run in that folder afterwards, as a list of words; exit 0 = passed. `{python}`, `{plugin}`
            (plugins/hga), `{checks}` (smoke-test/checks.py), `{kb}` (the run's knowledge base) and `{fixtures}`
            (the runner's --fixtures root, absolute) are filled in
  hosts     optional: the hosts it runs on (default both)
  timeout   optional: seconds for the host (default --timeout, 900)
  kb        optional: a folder under smoke-test/fixtures/ to start the knowledge base from
  git       optional: true — the working folder becomes a Git repository with one commit (app-review reads
            the tracked files)
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PLUGIN = ROOT / "plugins" / "hga"
HOSTS = ("claude", "codex")
TAIL = 2000  # characters of output kept from a failed run
TOKEN_VARS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
CLAUDE_TOOLS = ["Bash", "Read", "Write", "Edit", "Glob", "Grep", "Skill"]
CLAUDE_SETTINGS = {"enabledPlugins": {"hga@hga-plugins": False}}  # the installed plugin off: this checkout's runs
CLAUDE_SETTINGS_FILE = "claude-settings.json"


def load_tasks(path: Path, fixtures: Path) -> list[dict]:
    """The tasks, checked: every field the runner needs, a fixture that exists, no duplicate id."""
    try:
        tasks = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise ValueError(f"{path}: cannot read the tasks: {e}")
    if not isinstance(tasks, list) or not tasks:
        raise ValueError(f"{path}: expected a non-empty list of tasks")
    seen = set()
    for i, t in enumerate(tasks):
        where = f"{path.name}[{i}]"
        if not isinstance(t, dict):
            raise ValueError(f"{where}: a task is an object")
        for k in ("id", "skill", "prompt", "fixture"):
            if not isinstance(t.get(k), str) or not t[k].strip():
                raise ValueError(f"{where}: `{k}` is required (text)")
        where = f"task {t['id']}"
        if t["id"] in seen:
            raise ValueError(f"{where}: duplicate id")
        seen.add(t["id"])
        check = t.get("check")
        if not isinstance(check, list) or not check or not all(isinstance(w, str) and w for w in check):
            raise ValueError(f"{where}: `check` is a non-empty list of words")
        hosts = t.get("hosts", list(HOSTS))
        if not isinstance(hosts, list) or not hosts or any(h not in HOSTS for h in hosts):
            raise ValueError(f"{where}: `hosts` is a list of {', '.join(HOSTS)}")
        timeout = t.get("timeout")
        if timeout is not None and (not isinstance(timeout, int) or isinstance(timeout, bool) or timeout < 1):
            raise ValueError(f"{where}: `timeout` is a positive number of seconds")
        if "kb" in t and (not isinstance(t["kb"], str) or not t["kb"].strip()):
            raise ValueError(f"{where}: `kb` is a folder name (text)")
        if "git" in t and not isinstance(t["git"], bool):
            raise ValueError(f"{where}: `git` is true or false")
        for k in ("fixture", "kb"):
            if k in t and not (fixtures / t[k]).is_dir():
                raise ValueError(f"{where}: `{k}` {t[k]!r} is not a folder under {fixtures}")
    return tasks


def host_command(host: str, exe: list[str], prompt: str, model: str | None, work: Path, kb: Path,
                 tmp: Path | None = None) -> list[str]:
    """The host's command line. `tmp` is the run's folder, as isolated_env prepared it: its temporary folder
    (TMP/TEMP/TMPDIR) is writable like `kb`, and Claude Code's settings come from its file, so no argument of the
    runner's own carries a quote a .cmd shim would re-parse (shim_unsafe)."""
    # the knowledge base and the temporary folder lie beside the working folder: a host writes there only when
    # they are added (Codex's sandbox; Claude Code's file tools)
    add = [w for d in (kb, run_temp(tmp) if tmp else None) if d is not None for w in ("--add-dir", str(d))]
    if host == "claude":
        settings = str(tmp / CLAUDE_SETTINGS_FILE) if tmp else json.dumps(CLAUDE_SETTINGS)
        # no user-level settings (their plugins, hooks and permissions), no MCP servers
        cmd = [*exe, "-p", "--plugin-dir", str(PLUGIN), "--output-format", "json", "--no-session-persistence",
               "--setting-sources", "project,local", "--strict-mcp-config", "--settings", settings, "--permission-mode", "acceptEdits",
               *add, "--allowedTools", *CLAUDE_TOOLS]
        if model:
            cmd += ["--model", model]
        # the prompt after `--`: --allowedTools takes the words that follow it
        return [*cmd, "--", prompt]
    cmd = [*exe, "exec", "--json", "--skip-git-repo-check", "-s", "workspace-write", "-C", str(work), *add]
    if model:
        cmd += ["-m", model]
    return [*cmd, prompt]


def usage_of(host: str, out: str) -> tuple[dict | None, float | None]:
    """(tokens, cost in USD) as the host reports them; None where it reports none."""
    if host == "claude":
        try:
            data = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
        except ValueError:
            return None, None
        u = data.get("usage") if isinstance(data, dict) else None
        cost = data.get("total_cost_usd") if isinstance(data, dict) else None
        tokens = {k: u[k] for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens",
                                     "cache_read_input_tokens") if isinstance(u, dict) and isinstance(u.get(k), int)}
        return tokens or None, cost if isinstance(cost, (int, float)) else None
    tokens: dict = {}
    for line in out.splitlines():  # codex: the turns' usage, summed
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        u = ev.get("usage") if isinstance(ev, dict) else None
        if isinstance(u, dict):
            for k, v in u.items():
                if isinstance(v, int) and not isinstance(v, bool):
                    tokens[k] = tokens.get(k, 0) + v
    return tokens or None, None


def isolated_env(tmp: Path, kb: Path) -> dict:
    """The run's environment. Its temporary files go to `tmp / "tmp"`, removed with the run: what a skill makes
    with tempfile.mkdtemp (app-review's work folder without a scratchpad) never stays in the system's temp."""
    env = {k: v for k, v in os.environ.items() if k not in TOKEN_VARS}
    cfg = tmp / "hga-config.json"
    cfg.write_text(json.dumps({"knowledge_dir": str(kb), "language": "en"}), encoding="utf-8")
    (tmp / "gh").mkdir(exist_ok=True)
    (tmp / CLAUDE_SETTINGS_FILE).write_text(json.dumps(CLAUDE_SETTINGS), encoding="utf-8")
    temp = run_temp(tmp)
    temp.mkdir(exist_ok=True)
    env.update(HGA_KNOWLEDGE_DIR=str(kb), HGA_USER_CONFIG=str(cfg), HGA_PROJECT_CONFIG="",
               GH_CONFIG_DIR=str(tmp / "gh"), GH_PROMPT_DISABLED="1", TMP=str(temp), TEMP=str(temp), TMPDIR=str(temp))
    return env


def run_temp(tmp: Path) -> Path:
    return tmp / "tmp"


def tail(*texts: str) -> str:
    return "\n".join(t for t in texts if t)[-TAIL:]


def run_task(task: dict, host: str, exe: list[str], run: int, model: str | None, timeout: int,
             fixtures: Path, base: Path | None = None) -> dict:
    """One run of one task on one host: fixture copy, host, check. The result line."""
    started = time.monotonic()
    rec = {"task": task["id"], "skill": task["skill"], "host": host, "model": model, "run": run}
    with scratch(f"hga-smoke-{task['id']}-", base) as tmp:
        work, kb = tmp / "work", tmp / "kb"
        error, env = None, {}
        try:  # a setup that fails is this run's failure, never a crash that loses the other runs
            shutil.copytree(fixtures / task["fixture"], work)
            if task.get("kb"):
                shutil.copytree(fixtures / task["kb"], kb)
            else:
                kb.mkdir()
            env = isolated_env(tmp, kb)
            if task.get("git"):
                error = git_init(work, env)
        except OSError as e:
            error = f"setup failed: {e}"
        out = err = ""
        cmd = host_command(host, exe, task["prompt"], model, work, kb, tmp)
        if error is None:
            error = shim_unsafe(exe, cmd[len(exe):])
        if error is None:
            limit = task.get("timeout") or timeout
            try:
                code, out, err = run_host(cmd, work, env, limit, tmp)
                if code is None:
                    error = f"{host} timed out after {limit} s"
                elif code != 0:
                    error = f"{host} exited {code}"
            except OSError as e:
                error = f"{host} did not start: {e}"
        tokens, cost = usage_of(host, out)
        check_out = ""
        if error is None:
            words = fill(task["check"], kb, fixtures)
            try:
                c = subprocess.run(words, cwd=work, env={**env, "PYTHONIOENCODING": "utf-8"}, capture_output=True,
                                   text=True, encoding="utf-8",
                                   errors="replace", timeout=300, stdin=subprocess.DEVNULL)
                check_out = tail(c.stdout, c.stderr)
                if c.returncode != 0:
                    error = f"check exited {c.returncode}"
            except (OSError, subprocess.TimeoutExpired) as e:
                error = f"check did not finish: {e}"
    rec.update(status="failed" if error else "passed", passed=error is None,
               seconds=round(time.monotonic() - started, 1), tokens=tokens, cost_usd=cost,
               error_tail=failure_tail(error, check_out, err, host_text(host, out)) if error else None,
               at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    return rec


def failure_tail(error: str, check_out: str, err: str, out: str) -> str:
    """What a failed run keeps: the reason first, then the check's output (a failed check) or the host's (a host
    that failed, or a check that did not finish and so said nothing), each cut to its end so a long host answer
    never pushes the check's output out."""
    detail = check_out if error.startswith("check") and check_out else tail(err, out)
    return (error + ("\n" + detail[-(TAIL - len(error) - 1):] if detail else ""))[:TAIL]


def host_text(host: str, out: str) -> str:
    """The host's answer without its metadata: Claude Code's `result`, the raw output otherwise."""
    if host == "claude":
        try:
            data = json.loads(out.strip().splitlines()[-1]) if out.strip() else None
        except ValueError:
            return out
        if isinstance(data, dict) and isinstance(data.get("result"), str):
            return data["result"]
    return out


def remove(path: Path) -> None:
    """Removes a folder, read-only files too (Git's objects on Windows); what still resists stays."""
    def again(func, p, *_):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=again)
    else:
        shutil.rmtree(path, onerror=again)


@contextlib.contextmanager
def scratch(prefix: str, base: Path | None = None):
    """A temporary folder, removed afterwards. A host's sandbox can leave a folder the runner may not remove
    (Codex on Windows): that is reported, never a crash that loses the other runs."""
    if base is not None:
        base.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=prefix, dir=str(base) if base else None))
    try:
        yield tmp
    finally:
        remove(tmp)
        if tmp.exists():
            print(f"smoke-test: could not remove {tmp} (a host sandbox's permissions?); remove it by hand",
                  file=sys.stderr)


def run_host(cmd: list[str], cwd: Path, env: dict, timeout: int, tmp: Path) -> tuple[int | None, str, str]:
    """(exit code, or None on a timeout; stdout; stderr). The output goes to files, not pipes, and a timeout kills
    the host's whole process tree, so does Ctrl+C, and on POSIX so does a normal exit: a grandchild that keeps a
    pipe open (an npm shim's node, a running tool) can neither hang the runner nor bill on after it. On Windows a
    grandchild that outlives a normal exit is not stopped; its folder is then reported as not removed."""
    outf, errf = tmp / "host.out", tmp / "host.err"
    group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
             else {"start_new_session": True})
    with open(outf, "wb") as o, open(errf, "wb") as e:
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=o, stderr=e, stdin=subprocess.DEVNULL, **group)
        try:
            code = proc.wait(timeout=timeout)
            if os.name != "nt":  # what the host left running in the background goes too (its group outlives it)
                kill_tree(proc)
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            code = None
        except BaseException:  # Ctrl+C: the host is in its own group, so the terminal's interrupt missed it
            kill_tree(proc)
            raise
    read = lambda f: f.read_text(encoding="utf-8", errors="replace")  # noqa: E731
    return code, read(outf), read(errf)


def kill_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        import signal
        # After a normal exit (#155, a documented risk by the maintainer's decision): the host led its own group
        # (start_new_session), and POSIX does not hand out a PID again while a process group of that id still
        # exists, so while anything the host left is alive, this signal reaches only that group. Once the group is
        # empty the call fails with ESRCH, swallowed below. What remains is a reused id in the very short window
        # between the group's last member exiting and this call; a killpg(pgid, 0) probe first would not close
        # that window, so there is none.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()


PLACEHOLDERS = ("python", "plugin", "checks", "kb", "fixtures")


def fill(words: list[str], kb: Path, fixtures: Path) -> list[str]:
    """The check's words with the known `{name}`s filled in; any other brace stays as written. `{fixtures}` is the
    runner's fixtures root, absolute: the check runs in the working folder."""
    values = {"python": sys.executable, "plugin": str(PLUGIN), "checks": str(HERE / "checks.py"), "kb": str(kb),
              "fixtures": os.path.abspath(fixtures)}
    out = []
    for w in words:
        for k in PLACEHOLDERS:
            w = w.replace("{" + k + "}", values[k])
        out.append(w)
    return out


def git_init(work: Path, env: dict) -> str | None:
    g = ["git", "-c", "user.name=hga smoke test", "-c", "user.email=smoke@example.invalid",
         "-c", "commit.gpgsign=false"]
    # the fixture's commit is the same on every machine: no global or system configuration (hooks, autocrlf)
    empty = work.parent / "gitconfig"
    empty.write_text("", encoding="utf-8")
    env = {**env, "GIT_CONFIG_GLOBAL": str(empty), "GIT_CONFIG_NOSYSTEM": "1"}
    for cmd in (["git", "init", "-q"], ["git", "add", "-A"], [*g, "commit", "-q", "-m", "fixture"]):
        try:
            p = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True)
        except OSError as e:
            return f"git setup failed: {e}"
        if p.returncode != 0:
            return f"git setup failed: {' '.join(cmd[:3])}: {p.stderr.strip()}"
    return None


def skipped(task: dict, host: str, model: str | None, run: int, why: str) -> dict:
    return {"task": task["id"], "skill": task["skill"], "host": host, "model": model, "run": run,
            "status": "skipped", "passed": None, "seconds": 0, "tokens": None, "cost_usd": None,
            "error_tail": why, "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def default_scratch() -> Path:
    return Path.home() / ".hga-smoke" if os.name == "nt" else Path(tempfile.gettempdir())


SHIM_UNSAFE = '&|<>^%\n\r"'


def shim_unsafe(exe: list[str], args: list[str]) -> str | None:
    """Why the host's arguments cannot pass a Windows .cmd/.bat shim (npm's), or None: it runs through cmd.exe,
    which re-parses them — a line break ends the command, and a quote or & | < > ^ % changes what the host gets.
    The prompt is the last argument; every other one (the model's name, the paths) is checked too."""
    if not exe[-1].lower().endswith((".cmd", ".bat")):
        return None
    for i, arg in enumerate(args):
        bad = next((c for c in SHIM_UNSAFE if c in arg), None)
        if bad is not None:
            if i == len(args) - 1:
                where, fix = "the prompt", "rephrase the prompt"
            elif os.path.isabs(arg):
                where, fix = f"the path {arg!r}", "move the folder (a run's folders: --scratch)"
            else:
                where, fix = f"the argument {arg!r}", "change it (the model's name: --model)"
            return f"{exe[-1]} runs through cmd.exe, which would rewrite the {bad!r} character in {where}: {fix}"
    return None


def find_host(host: str) -> list[str] | None:
    exe = shutil.which(host)
    return [exe] if exe else None


def main(argv: list[str] | None = None, bins: dict | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--host", choices=[*HOSTS, "both"], default="claude")
    ap.add_argument("--only", help="comma-separated task ids")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--model")
    ap.add_argument("--timeout", type=int, default=900, help="seconds per host run (a task's own timeout wins)")
    ap.add_argument("--tasks", default=str(HERE / "tasks.json"))
    ap.add_argument("--fixtures", default=str(HERE / "fixtures"))
    ap.add_argument("--results", default=str(HERE / "results.jsonl"))
    ap.add_argument("--scratch", default=str(default_scratch()),
                    help="where the runs' temporary folders go (default: the system's temp folder; on Windows "
                         "~/.hga-smoke, because Codex's Windows sandbox may not write under %%TEMP%%)")
    a = ap.parse_args(argv)
    if a.runs < 1 or a.timeout < 1:
        ap.error("--runs and --timeout must be at least 1")
    fixtures = Path(a.fixtures)
    try:
        tasks = load_tasks(Path(a.tasks), fixtures)
    except ValueError as e:
        print(f"smoke-test: {e}", file=sys.stderr)
        return 2
    if a.only:
        want = [x.strip() for x in a.only.split(",") if x.strip()]
        unknown = sorted(set(want) - {t["id"] for t in tasks})
        if unknown:
            print(f"smoke-test: unknown task(s): {', '.join(unknown)}", file=sys.stderr)
            return 2
        tasks = [t for t in tasks if t["id"] in want]
    hosts = list(HOSTS) if a.host == "both" else [a.host]
    bins = bins if bins is not None else {h: find_host(h) for h in hosts}
    results = Path(a.results)
    results.parent.mkdir(parents=True, exist_ok=True)
    failed = ran = 0
    for host in hosts:
        for task in tasks:
            if host not in task.get("hosts", HOSTS):
                continue
            for run in range(1, a.runs + 1):
                exe = bins.get(host)
                if not exe:
                    rec = skipped(task, host, a.model, run, f"{host} is not installed (not on PATH)")
                else:
                    try:
                        rec = run_task(task, host, exe, run, a.model, a.timeout, fixtures, Path(os.path.abspath(a.scratch)))
                    except OSError as e:  # the scratch folder itself could not be made
                        rec = {**skipped(task, host, a.model, run, ""), "status": "failed", "passed": False,
                               "error_tail": f"setup failed: {e}"}
                failed += rec["status"] == "failed"
                ran += rec["status"] != "skipped"
                with open(results, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                extra = f" · ${rec['cost_usd']:.2f}" if rec.get("cost_usd") is not None else ""
                print(f"{rec['status']:<7} {host:<6} {task['id']} #{run} · {rec['seconds']} s{extra}"
                      + (f" · {rec['error_tail'].splitlines()[0]}" if rec["status"] != "passed" and rec["error_tail"] else ""))
    print(f"results: {results}")
    if not ran:  # all skipped, or nothing selected: no green release step from a run that ran nothing
        print("smoke-test: no task ran", file=sys.stderr)
        return 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
