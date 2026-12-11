"""The release smoke test's runner (#142), with a fake host executable: no model is called."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SMOKE = REPO / "smoke-test"

FAKE = r'''
import json, os, pathlib, sys, time
out = os.environ.get("FAKE_OUT")
if out:
    keys = ["HGA_KNOWLEDGE_DIR", "HGA_USER_CONFIG", "HGA_PROJECT_CONFIG", "GH_CONFIG_DIR", "GH_TOKEN", "GITHUB_TOKEN"]
    pathlib.Path(out).write_text(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(),
                                             "files": sorted(os.listdir(".")),
                                             "env": {k: os.environ.get(k) for k in keys}}), encoding="utf-8")
mode = os.environ.get("FAKE_MODE", "ok")
if mode == "mkdtemp":  # what app-review does when its host has no scratchpad
    import tempfile
    pathlib.Path(os.environ["FAKE_TMP_OUT"]).write_text(tempfile.mkdtemp(prefix="hga-app-review-"), encoding="utf-8")
if mode == "sleep":
    time.sleep(30)
if mode == "grandchild":  # a child that keeps the output open, like an npm shim's node
    import subprocess
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    time.sleep(60)
if mode == "crash":
    print("the host broke", file=sys.stderr)
    sys.exit(3)
pathlib.Path("ok.txt").write_text("done", encoding="utf-8")
if mode == "codex":
    print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 2}}))
    print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 5, "output_tokens": 1}}))
else:
    print(json.dumps({"result": "done", "usage": {"input_tokens": 5, "output_tokens": 7,
                      "cache_read_input_tokens": 100}, "total_cost_usd": 0.0123}))
'''

CHECK_OK = ["{python}", "-c", "import pathlib, sys; print('checked'); sys.exit(0 if pathlib.Path('ok.txt').exists() else 1)"]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, SMOKE / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def smoke():
    return load("smoke_run", "run.py")


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """A fake host, one fixture and a tasks file of one task; returns (args, tasks writer, results path)."""
    fake = tmp_path / "fake_host.py"
    fake.write_text(FAKE, encoding="utf-8")
    fixtures = tmp_path / "fixtures"
    (fixtures / "app").mkdir(parents=True)
    (fixtures / "app" / "main.py").write_text("print('hi')\n", encoding="utf-8")
    results = tmp_path / "results.jsonl"
    tasks_file = tmp_path / "tasks.json"
    monkeypatch.setenv("GH_TOKEN", "test-not-a-token")
    monkeypatch.delenv("FAKE_MODE", raising=False)

    def tasks(*items):
        tasks_file.write_text(json.dumps(list(items)), encoding="utf-8")

    tasks({"id": "t1", "skill": "knowledge", "prompt": "do it", "fixture": "app", "check": CHECK_OK})
    args = ["--tasks", str(tasks_file), "--fixtures", str(fixtures), "--results", str(results),
            "--scratch", str(tmp_path / "scratch")]
    return args, tasks, results, {"claude": [sys.executable, str(fake)], "codex": [sys.executable, str(fake)]}


def lines(results):
    return [json.loads(x) for x in results.read_text(encoding="utf-8").splitlines()]


FIELDS = {"task", "skill", "host", "model", "run", "status", "passed", "seconds", "tokens", "cost_usd",
          "error_tail", "at"}


def test_the_three_release_tasks_load_with_fixtures_and_model_free_checks(smoke):
    tasks = smoke.load_tasks(SMOKE / "tasks.json", SMOKE / "fixtures")
    assert [t["skill"] for t in tasks] == ["knowledge", "app-review", "intent"]
    for t in tasks:
        assert t["check"][:2] == ["{python}", "{checks}"]
        assert "no github" in t["prompt"].lower()
    assert next(t for t in tasks if t["skill"] == "app-review")["git"] is True


@pytest.mark.parametrize("bad, msg", [
    ([], "non-empty list"),
    ([{"id": "a", "skill": "s", "prompt": "p", "fixture": "app"}], "`check`"),
    ([{"id": "a", "skill": "s", "prompt": "p", "fixture": "nope", "check": ["x"]}], "not a folder"),
    ([{"id": "a", "skill": "s", "prompt": "", "fixture": "app", "check": ["x"]}], "`prompt` is required"),
    ([{"id": "a", "skill": "s", "prompt": "p", "fixture": "app", "check": ["x"], "hosts": ["gemini"]}], "`hosts`"),
    ([{"id": "a", "skill": "s", "prompt": "p", "fixture": "app", "check": ["x"], "timeout": 0}], "`timeout`"),
    ([{"id": "a", "skill": "s", "prompt": "p", "fixture": "app", "check": ["x"]}] * 2, "duplicate id"),
    ([{"id": "a", "skill": "s", "prompt": "p", "fixture": "app", "check": ["x"], "kb": None}], "`kb`"),
    ([{"id": "a", "skill": "s", "prompt": "p", "fixture": "app", "check": ["x"], "git": "yes"}], "`git`"),
])
def test_a_broken_task_file_is_refused_with_its_reason(smoke, setup, tmp_path, capsys, bad, msg):
    args, tasks, results, bins = setup
    tasks(*bad)
    assert smoke.main(args, bins=bins) == 2
    assert msg in capsys.readouterr().err
    assert not results.exists()


def test_a_passing_run_writes_one_line_with_the_hosts_usage(smoke, setup):
    args, tasks, results, bins = setup
    assert smoke.main([*args, "--runs", "2", "--model", "sonnet"], bins=bins) == 0
    recs = lines(results)
    assert len(recs) == 2 and all(set(r) == FIELDS for r in recs)
    r = recs[0]
    assert (r["task"], r["host"], r["model"], r["run"], r["status"], r["passed"]) == ("t1", "claude", "sonnet", 1, "passed", True)
    assert r["tokens"] == {"input_tokens": 5, "output_tokens": 7, "cache_read_input_tokens": 100}
    assert r["cost_usd"] == 0.0123 and r["error_tail"] is None and r["seconds"] >= 0
    assert recs[1]["run"] == 2


def test_a_failed_check_carries_its_output_tail_and_exits_1(smoke, setup):
    args, tasks, results, bins = setup
    tasks({"id": "t1", "skill": "s", "prompt": "p", "fixture": "app",
           "check": ["{python}", "-c", "print('the note is missing'); raise SystemExit(4)"]})
    assert smoke.main(args, bins=bins) == 1
    r = lines(results)[0]
    assert (r["status"], r["passed"]) == ("failed", False)
    assert "check exited 4" in r["error_tail"] and "the note is missing" in r["error_tail"]
    assert '"usage"' not in r["error_tail"]  # the host's answer does not push the check's output out


def test_a_long_host_answer_keeps_the_checks_output_in_the_tail(smoke):
    out = __import__("json").dumps({"result": "fine", "usage": {}, "noise": "x" * 5000})
    t = smoke.failure_tail("check exited 1", "INTENT: WARN 65", "", smoke.host_text("claude", out))
    assert t.startswith("check exited 1") and "INTENT: WARN 65" in t and len(t) <= smoke.TAIL
    t = smoke.failure_tail("claude exited 2", "", "boom", smoke.host_text("claude", out))
    assert "boom" in t and "fine" in t and "noise" not in t


def test_a_host_that_fails_or_times_out_fails_the_run(smoke, setup, monkeypatch):
    args, tasks, results, bins = setup
    monkeypatch.setenv("FAKE_MODE", "crash")
    assert smoke.main(args, bins=bins) == 1
    r = lines(results)[-1]
    assert "claude exited 3" in r["error_tail"] and "the host broke" in r["error_tail"]
    monkeypatch.setenv("FAKE_MODE", "sleep")
    tasks({"id": "t1", "skill": "s", "prompt": "p", "fixture": "app", "check": CHECK_OK, "timeout": 1})
    assert smoke.main(args, bins=bins) == 1
    assert "timed out after 1 s" in lines(results)[-1]["error_tail"]


def test_a_missing_host_is_skipped_not_failed(smoke, setup, monkeypatch, capsys):
    args, tasks, results, bins = setup
    monkeypatch.setattr(smoke.shutil, "which", lambda name: None)
    assert smoke.main([*args, "--host", "both"]) == 1  # nothing ran: no green release step
    assert "no task ran" in capsys.readouterr().err
    recs = lines(results)
    assert [(r["host"], r["status"], r["passed"]) for r in recs] == [("claude", "skipped", None), ("codex", "skipped", None)]
    assert "not installed" in recs[0]["error_tail"] and all(set(r) == FIELDS for r in recs)


def test_each_run_is_isolated_from_the_real_knowledge_base_config_and_github(smoke, setup, tmp_path, monkeypatch):
    args, tasks, results, bins = setup
    seen = tmp_path / "seen.json"
    monkeypatch.setenv("FAKE_OUT", str(seen))
    monkeypatch.setenv("HGA_KNOWLEDGE_DIR", str(tmp_path / "real-kb"))
    assert smoke.main(args, bins=bins) == 0
    s = json.loads(seen.read_text(encoding="utf-8"))
    env = s["env"]
    assert env["GH_TOKEN"] is None and env["GITHUB_TOKEN"] is None
    assert env["HGA_PROJECT_CONFIG"] == ""
    tmp_root = Path(s["cwd"]).parent
    for k in ("HGA_KNOWLEDGE_DIR", "HGA_USER_CONFIG", "GH_CONFIG_DIR"):
        assert Path(env[k]).parent == tmp_root, k
    assert s["files"] == ["main.py"] and not tmp_root.exists()  # a fresh copy, removed afterwards
    assert sorted(p.name for p in (tmp_path / "fixtures" / "app").iterdir()) == ["main.py"]  # fixture untouched
    # the claude command: this checkout's plugin, the installed one off, the prompt last after --
    argv = s["argv"]
    assert argv[argv.index("--plugin-dir") + 1] == str(REPO / "plugins" / "hga")
    settings = Path(argv[argv.index("--settings") + 1])  # a file in the run's folder, removed with it
    assert settings.name == "claude-settings.json" and settings.parent == tmp_root
    assert smoke.CLAUDE_SETTINGS == {"enabledPlugins": {"hga@hga-plugins": False}}
    assert argv[-2:] == ["--", "do it"] and "-p" in argv
    assert argv[argv.index("--setting-sources") + 1] == "project,local" and "--strict-mcp-config" in argv


def test_the_task_kb_fixture_and_git_setup(smoke, setup, tmp_path, monkeypatch):
    args, tasks, results, bins = setup
    (tmp_path / "fixtures" / "kb" / "notes").mkdir(parents=True)
    (tmp_path / "fixtures" / "kb" / "notes" / "a.md").write_text("x", encoding="utf-8")
    check = ["{python}", "-c", "import os, pathlib, subprocess, sys; "
             "kb = pathlib.Path(os.environ['HGA_KNOWLEDGE_DIR']); assert (kb / 'notes' / 'a.md').exists(); "
             "assert pathlib.Path(sys.argv[1]) == kb; "
             "assert subprocess.run(['git', 'log', '--oneline'], capture_output=True).returncode == 0", "{kb}"]
    tasks({"id": "t1", "skill": "s", "prompt": "p", "fixture": "app", "kb": "kb", "git": True, "check": check})
    assert smoke.main(args, bins=bins) == 0, lines(results)[-1]["error_tail"]


def test_codex_runs_exec_and_sums_its_turns_usage(smoke, setup, tmp_path, monkeypatch):
    args, tasks, results, bins = setup
    seen = tmp_path / "seen.json"
    monkeypatch.setenv("FAKE_OUT", str(seen))
    monkeypatch.setenv("FAKE_MODE", "codex")
    assert smoke.main([*args, "--host", "codex"], bins=bins) == 0
    r = lines(results)[0]
    assert r["tokens"] == {"input_tokens": 15, "output_tokens": 3} and r["cost_usd"] is None
    argv = json.loads(seen.read_text(encoding="utf-8"))["argv"]
    assert argv[:2] == ["exec", "--json"] and argv[-1] == "do it"
    assert Path(argv[argv.index("--add-dir") + 1]).name == "kb"  # the sandbox may write the knowledge base


def test_a_folder_the_runner_cannot_remove_is_reported_not_a_crash(smoke, setup, monkeypatch, capsys):
    args, tasks, results, bins = setup
    real, kept = smoke.remove, []
    monkeypatch.setattr(smoke, "remove", lambda path: kept.append(path))
    try:
        assert smoke.main([*args, "--runs", "2"], bins=bins) == 0
        assert len(lines(results)) == 2 and "could not remove" in capsys.readouterr().err
    finally:
        for path in kept:
            real(path)


def test_only_and_hosts_select_the_runs(smoke, setup, capsys):
    args, tasks, results, bins = setup
    tasks({"id": "a", "skill": "s", "prompt": "p", "fixture": "app", "check": CHECK_OK, "hosts": ["codex"]},
          {"id": "b", "skill": "s", "prompt": "p", "fixture": "app", "check": CHECK_OK})
    assert smoke.main([*args, "--host", "both", "--only", "a"], bins=bins) == 0
    assert [(r["task"], r["host"]) for r in lines(results)] == [("a", "codex")]
    assert smoke.main([*args, "--only", "zzz"], bins=bins) == 2
    assert "unknown task(s): zzz" in capsys.readouterr().err


@pytest.fixture
def checks():
    return load("smoke_checks", "checks.py")


def test_check_knowledge_note(checks, tmp_path, monkeypatch, capsys):
    import shutil
    kb = tmp_path / "kb"
    shutil.copytree(SMOKE / "fixtures" / "kb-minimal", kb)
    monkeypatch.setenv("HGA_KNOWLEDGE_DIR", str(kb))
    assert checks.main(["knowledge-note", "--contains", "todo.json"]) == 1
    (kb / "notes" / "tiny-app-store.md").write_text(
        '---\ntitle: "tiny-app store"\nverified_at: "2026-12-11"\nstatus: verified\n---\n\nItems in `todo.json`.\n',
        encoding="utf-8")
    assert checks.main(["knowledge-note", "--contains", "todo.json"]) == 0
    (kb / "notes" / "broken.md").write_text("no frontmatter\n", encoding="utf-8")
    assert checks.main(["knowledge-note", "--contains", "todo.json"]) == 1


def test_check_intent_and_app_review_fail_without_their_output(checks, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert checks.main(["intent", "intent.md"]) == 1
    assert checks.main(["app-review"]) == 1


def test_the_release_steps_name_the_smoke_test():
    text = (REPO / "docs" / "releases.md").read_text(encoding="utf-8")
    assert "smoke-test/run.py --host both" in text and "every task passes" in text.lower()
    assert "smoke-test/run.py --host claude" in text  # Windows: the Codex column runs on macOS or Linux


def test_the_scratch_folder_holds_the_runs_and_is_left_empty(smoke, setup, tmp_path, monkeypatch):
    args, tasks, results, bins = setup
    seen = tmp_path / "seen.json"
    monkeypatch.setenv("FAKE_OUT", str(seen))
    assert smoke.main(args, bins=bins) == 0
    assert Path(json.loads(seen.read_text(encoding="utf-8"))["cwd"]).parents[1] == tmp_path / "scratch"
    assert list((tmp_path / "scratch").iterdir()) == []
    assert smoke.default_scratch().name == (".hga-smoke" if smoke.os.name == "nt" else Path(smoke.tempfile.gettempdir()).name)


def test_a_file_the_check_may_not_read_fails_with_its_reason(checks, monkeypatch, capsys):
    def denied(argv=None):
        raise PermissionError(13, "Permission denied", "intent.md")
    monkeypatch.setattr(checks, "main", denied)
    assert checks.guarded(["intent", "intent.md"]) == 1
    assert "cannot read what the host wrote" in capsys.readouterr().out


def test_a_timeout_kills_the_hosts_whole_tree(smoke, setup, monkeypatch):
    import time
    args, tasks, results, bins = setup
    monkeypatch.setenv("FAKE_MODE", "grandchild")
    tasks({"id": "t1", "skill": "s", "prompt": "p", "fixture": "app", "check": CHECK_OK, "timeout": 2})
    started = time.monotonic()
    assert smoke.main(args, bins=bins) == 1
    assert time.monotonic() - started < 40
    assert "timed out after 2 s" in lines(results)[-1]["error_tail"]


def test_the_intent_task_has_a_commit_to_cite_and_no_angle_placeholder(smoke):
    task = next(t for t in smoke.load_tasks(SMOKE / "tasks.json", SMOKE / "fixtures") if t["skill"] == "intent")
    assert task["git"] is True and "<" not in task["prompt"]


def test_the_scratch_removal_takes_read_only_files_too(smoke, tmp_path):
    import os, stat
    d = tmp_path / "run" / ".git" / "objects"
    d.mkdir(parents=True)
    f = d / "ab"
    f.write_text("x", encoding="utf-8")
    os.chmod(f, stat.S_IREAD)
    smoke.remove(tmp_path / "run")
    assert not (tmp_path / "run").exists()


def test_a_check_with_braces_keeps_them_and_fills_only_the_known_names(smoke, setup):
    args, tasks, results, bins = setup
    tasks({"id": "t1", "skill": "s", "prompt": "p", "fixture": "app",
           "check": ["{python}", "-c", "import json, sys; print(json.dumps({})); sys.exit(0 if sys.argv[1].endswith('kb') else 1)", "{kb}"]})
    assert smoke.main(args, bins=bins) == 0, lines(results)[-1]["error_tail"]


def test_a_setup_that_fails_is_a_failed_run_not_a_crash(smoke, setup, monkeypatch):
    args, tasks, results, bins = setup
    tasks({"id": "a", "skill": "s", "prompt": "p", "fixture": "app", "check": CHECK_OK, "git": True},
          {"id": "b", "skill": "s", "prompt": "p", "fixture": "app", "check": CHECK_OK})
    real = smoke.subprocess.run

    def no_git(cmd, *a, **k):
        if cmd[0] == "git":
            raise FileNotFoundError(2, "No such file", "git")
        return real(cmd, *a, **k)
    monkeypatch.setattr(smoke.subprocess, "run", no_git)
    assert smoke.main(args, bins=bins) == 1
    recs = lines(results)
    assert [(r["task"], r["status"]) for r in recs] == [("a", "failed"), ("b", "passed")]
    assert recs[0]["error_tail"].startswith("git setup failed")


def test_a_relative_scratch_folder_is_made_absolute(smoke, setup, tmp_path, monkeypatch):
    args, tasks, results, bins = setup
    monkeypatch.chdir(tmp_path)
    seen = tmp_path / "seen.json"
    monkeypatch.setenv("FAKE_OUT", str(seen))
    args = [*args[:-1], "rel-scratch"]
    assert smoke.main(args, bins=bins) == 0
    env = json.loads(seen.read_text(encoding="utf-8"))["env"]
    assert Path(env["HGA_KNOWLEDGE_DIR"]).is_absolute() and Path(env["HGA_USER_CONFIG"]).is_absolute()


def test_the_claude_host_may_write_the_knowledge_base_beside_its_folder(smoke, tmp_path):
    cmd = smoke.host_command("claude", ["claude"], "p", None, tmp_path / "work", tmp_path / "kb")
    assert cmd[cmd.index("--add-dir") + 1] == str(tmp_path / "kb")


def test_checks_write_utf8_whatever_the_console(checks, tmp_path, monkeypatch):
    import io
    out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(checks.sys, "stdout", out)
    monkeypatch.setattr(checks, "main", lambda argv=None: print("ő → ű") or 0)
    assert checks.guarded([]) == 0
    out.flush()
    assert out.buffer.getvalue().decode("utf-8") .strip() == "ő → ű"


def test_ctrl_c_stops_the_host_too(smoke, tmp_path, monkeypatch):
    killed = []

    class Proc:
        pid = 1
        def wait(self, timeout=None):
            raise KeyboardInterrupt
    monkeypatch.setattr(smoke.subprocess, "Popen", lambda *a, **k: Proc())
    monkeypatch.setattr(smoke, "kill_tree", lambda p: killed.append(p))
    with pytest.raises(KeyboardInterrupt):
        smoke.run_host(["x"], tmp_path, {}, 5, tmp_path)
    assert len(killed) == 1


def test_a_scratch_folder_that_cannot_be_made_is_a_failed_run(smoke, setup, monkeypatch):
    args, tasks, results, bins = setup
    def no_room(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(smoke.tempfile, "mkdtemp", no_room)
    assert smoke.main(args, bins=bins) == 1
    r = lines(results)[0]
    assert r["status"] == "failed" and "setup failed" in r["error_tail"] and set(r) == FIELDS


def test_a_cmd_shim_refuses_a_prompt_cmd_would_rewrite(smoke, setup):
    args, tasks, results, bins = setup
    tasks({"id": "t1", "skill": "s", "prompt": "a & b", "fixture": "app", "check": CHECK_OK})
    assert smoke.main(args, bins={"claude": ["C:/npm/claude.cmd"]}) == 1
    assert "cmd.exe" in lines(results)[0]["error_tail"]
    assert not smoke.shim_unsafe(["/usr/bin/claude"], ["a & b"]) and not smoke.shim_unsafe(["claude.cmd"], ["plain"])


def test_the_fixture_commit_ignores_the_users_git_configuration(smoke, setup, tmp_path, monkeypatch):
    args, tasks, results, bins = setup
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    (hooks / "pre-commit").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    glob = tmp_path / "global.gitconfig"
    glob.write_text(f"[core]\n\thooksPath = {hooks.as_posix()}\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(glob))
    tasks({"id": "t1", "skill": "s", "prompt": "p", "fixture": "app", "git": True, "check": CHECK_OK})
    assert smoke.main(args, bins=bins) == 0, lines(results)[-1]["error_tail"]


def test_check_knowledge_note_counts_only_notes_the_fixture_lacks(checks, tmp_path, monkeypatch):
    import shutil
    kb = tmp_path / "kb"
    shutil.copytree(SMOKE / "fixtures" / "kb-minimal", kb)
    monkeypatch.setenv("HGA_KNOWLEDGE_DIR", str(kb))
    fixture = tmp_path / "fx"
    (fixture / "notes").mkdir(parents=True)
    monkeypatch.setattr(checks, "FIXTURES", tmp_path)
    note = '---\ntitle: "x"\nverified_at: "2026-12-11"\nstatus: verified\n---\n\n`todo.json`\n'
    (kb / "notes" / "old.md").write_text(note, encoding="utf-8")
    (fixture / "notes" / "old.md").write_text(note, encoding="utf-8")
    assert checks.main(["knowledge-note", "--contains", "todo.json", "--fixture", "fx"]) == 1
    (kb / "notes" / "new.md").write_text(note, encoding="utf-8")
    assert checks.main(["knowledge-note", "--contains", "todo.json", "--fixture", "fx"]) == 0


# --- #155: five small gaps of the runner -------------------------------------------------------------------------

def test_a_host_that_makes_a_temp_folder_leaves_nothing_in_the_systems_temp(smoke, setup, tmp_path, monkeypatch):
    """App-review without a scratchpad uses tempfile.mkdtemp: it lands under the run's folder, removed with it."""
    args, tasks, results, bins = setup
    system_temp = tmp_path / "system-temp"
    system_temp.mkdir()
    for k in ("TMP", "TEMP", "TMPDIR"):
        monkeypatch.setenv(k, str(system_temp))
    made = tmp_path / "made.txt"
    monkeypatch.setenv("FAKE_MODE", "mkdtemp")
    monkeypatch.setenv("FAKE_TMP_OUT", str(made))
    assert smoke.main(args, bins=bins) == 0, lines(results)[-1]["error_tail"]
    assert list(system_temp.glob("hga-app-review-*")) == []
    folder = Path(made.read_text(encoding="utf-8"))
    assert folder.name.startswith("hga-app-review-") and folder.parent.name == "tmp"
    assert folder.parents[2] == tmp_path / "scratch" and not folder.exists()


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_both_hosts_may_write_the_runs_temp_folder(smoke, tmp_path, host):
    env = smoke.isolated_env(tmp_path, tmp_path / "kb")
    assert env["TMP"] == env["TEMP"] == env["TMPDIR"] == str(tmp_path / "tmp") and (tmp_path / "tmp").is_dir()
    cmd = smoke.host_command(host, [host], "p", None, tmp_path / "work", tmp_path / "kb", tmp_path)
    dirs = [cmd[i + 1] for i, w in enumerate(cmd) if w == "--add-dir"]
    assert dirs == [str(tmp_path / "kb"), str(tmp_path / "tmp")]


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_a_plain_run_passes_a_cmd_shim(smoke, tmp_path, host):
    """The runner's own arguments carry nothing cmd.exe re-parses: only a task's or the user's words can."""
    smoke.isolated_env(tmp_path, tmp_path / "kb")
    cmd = smoke.host_command(host, ["C:/npm/x.cmd"], "do it", "sonnet", tmp_path / "work", tmp_path / "kb", tmp_path)
    assert smoke.shim_unsafe(["C:/npm/x.cmd"], cmd[1:]) is None
    if host == "claude":
        settings = Path(cmd[cmd.index("--settings") + 1])
        assert json.loads(settings.read_text(encoding="utf-8")) == smoke.CLAUDE_SETTINGS


def test_the_knowledge_note_check_reads_the_runners_own_fixtures(smoke, setup, tmp_path):
    """A note the run's --fixtures root already had is not new, wherever that root is."""
    args, tasks, results, bins = setup
    notes = tmp_path / "fixtures" / "kb" / "notes"
    notes.mkdir(parents=True)
    (notes / "old.md").write_text('---\ntitle: "x"\nverified_at: "2026-12-11"\nstatus: verified\n---\n\n`todo.json`\n',
                                  encoding="utf-8")
    tasks({"id": "t1", "skill": "knowledge", "prompt": "p", "fixture": "app", "kb": "kb",
           "check": ["{python}", "{checks}", "knowledge-note", "--contains", "todo.json", "--fixture", "kb",
                     "--fixtures", "{fixtures}"]})
    assert smoke.main(args, bins=bins) == 1
    assert "no new note" in lines(results)[-1]["error_tail"]


def test_the_release_knowledge_task_passes_the_runners_fixtures(smoke):
    task = next(t for t in smoke.load_tasks(SMOKE / "tasks.json", SMOKE / "fixtures") if t["id"] == "knowledge-note")
    words = task["check"]
    assert words[words.index("--fixtures") + 1] == "{fixtures}"
    filled = smoke.fill(words, Path("kb"), Path("fx"))
    assert filled[words.index("--fixtures") + 1] == smoke.os.path.abspath("fx")


def test_a_knowledge_fixture_that_does_not_exist_fails_the_check_with_its_reason(checks, tmp_path, monkeypatch, capsys):
    kb = tmp_path / "kb"
    (kb / "notes").mkdir(parents=True)
    monkeypatch.setenv("HGA_KNOWLEDGE_DIR", str(kb))
    assert checks.main(["knowledge-note", "--contains", "x", "--fixture", "nope", "--fixtures", str(tmp_path)]) == 1
    assert "nope" in capsys.readouterr().out


@pytest.mark.parametrize("prompt, model, char", [
    ("line one\nline two", None, r"'\n'"),
    ("a\rb", None, r"'\r'"),
    ('say "hi"', None, "'\"'"),
    ("plain", "sonnet&x", "'&'"),
    ("plain", 'son"net', "'\"'"),
])
def test_a_cmd_shim_refuses_any_argument_cmd_would_rewrite(smoke, setup, prompt, model, char):
    args, tasks, results, bins = setup
    tasks({"id": "t1", "skill": "s", "prompt": prompt, "fixture": "app", "check": CHECK_OK})
    extra = ["--model", model] if model else []
    assert smoke.main([*args, *extra], bins={"claude": ["C:/npm/claude.cmd"]}) == 1
    r = lines(results)[0]
    assert r["status"] == "failed" and "cmd.exe" in r["error_tail"] and char in r["error_tail"]
    assert ("prompt" in r["error_tail"]) == (model is None)


def test_a_check_that_does_not_finish_keeps_the_hosts_output(smoke, setup, monkeypatch):
    args, tasks, results, bins = setup
    real = smoke.subprocess.run

    def stuck(cmd, *a, **k):
        if cmd and cmd[0] == sys.executable:  # the check; git and taskkill go through
            raise smoke.subprocess.TimeoutExpired(cmd, 300)
        return real(cmd, *a, **k)
    monkeypatch.setattr(smoke.subprocess, "run", stuck)
    assert smoke.main(args, bins=bins) == 1
    t = lines(results)[-1]["error_tail"]
    assert t.startswith("check did not finish") and t.splitlines()[-1] == "done"
    assert smoke.failure_tail("check did not finish: timed out", "", "host err", "HOST OUTPUT").endswith(
        "host err\nHOST OUTPUT")


def test_a_cmd_shim_refusal_says_what_to_change(smoke, tmp_path):
    exe = ["C:/npm/claude.cmd"]
    assert smoke.shim_unsafe(exe, ["-m", "a&b", "p"]).endswith("change it (the model's name: --model)")
    assert "--scratch" in smoke.shim_unsafe(exe, [str(tmp_path / "R&D"), "p"])
    assert smoke.shim_unsafe(exe, ["x", "a|b"]).endswith("rephrase the prompt")
