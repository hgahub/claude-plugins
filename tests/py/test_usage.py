"""`hga_issue.py usage` (#151): token use and estimated API cost of every Claude Code and Codex session on this
machine in a period, per host, model and day, from the local logs."""

import json
import os
import subprocess
import sys

import pytest

from conftest import SCRIPTS

HGA = SCRIPTS / "issue" / "scripts" / "hga_issue.py"
DAY1, DAY2 = "2026-12-10", "2026-12-11"


def ts(day: str, hour: int = 12, minute: int = 0) -> str:
    return f"{day}T{hour:02d}:{minute:02d}:00.000Z"


def jsonl(path, rows, tail: str = "", bom: bool = False):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r) + "\n" for r in rows) + tail
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))
    return path


def claude_msg(mid, model, t, out=0, inp=0, write=0, read=0, req=None):
    return {"type": "assistant", "timestamp": t, "requestId": req or f"r-{mid}",
            "message": {"id": mid, "model": model, "usage": {"input_tokens": inp, "output_tokens": out,
                                                             "cache_creation_input_tokens": write,
                                                             "cache_read_input_tokens": read}}}


def codex_turn(model, t):
    return {"timestamp": t, "type": "turn_context", "payload": {"model": model}}


def codex_count(t, inp, cached, out, write=0):
    total = {"input_tokens": inp, "cached_input_tokens": cached, "cache_write_input_tokens": write,
             "output_tokens": out, "reasoning_output_tokens": 0, "total_tokens": inp + out}
    return {"timestamp": t, "type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": total}}}


@pytest.fixture
def homes(hga, tmp_path, monkeypatch):
    """A Claude Code projects folder and a Codex home, both empty; the configured time zone is UTC."""
    projects, codex = tmp_path / "projects", tmp_path / "codex"
    projects.mkdir()
    monkeypatch.setattr(hga, "PROJECTS_DIR", projects)
    monkeypatch.setenv("CODEX_HOME", str(codex))
    hga.CFG = {"timezone": "UTC"}
    return projects, codex


def rows_by(rows, *keys):
    return {tuple(r[k] for k in keys): r for r in rows}


def test_totals_equal_the_fixtures_sums(hga, homes):
    projects, codex = homes
    jsonl(projects / "p" / "s1.jsonl", [
        claude_msg("m1", "claude-opus-5-5", ts(DAY2), out=100, inp=10, write=1000, read=5000),
        claude_msg("m2", "claude-opus-5-5", ts(DAY2, 13), out=50, inp=5, read=6000),
        {"type": "user", "timestamp": ts(DAY2), "message": {"content": "hi"}},
    ])
    jsonl(projects / "p" / "s1" / "subagents" / "a.jsonl", [
        claude_msg("m3", "claude-haiku-5-5", ts(DAY2), out=20, inp=2),
    ])
    jsonl(codex / "sessions" / "2026" / "12" / "11" / "rollout-x.jsonl", [
        codex_turn("gpt-6.2-sol", ts(DAY2)),
        codex_count(ts(DAY2, 12, 1), 1000, 600, 100),
        codex_count(ts(DAY2, 12, 2), 2500, 1800, 160),
    ])
    rows, _notes = hga.usage_rows(None, None, "model")
    got = rows_by(rows, "host", "model")
    opus = got[("claude-code", "claude-opus-5-5")]
    assert (opus["sessions"], opus["calls"], opus["output_tokens"], opus["input_tokens"],
            opus["cache_creation_input_tokens"], opus["cache_read_input_tokens"]) == (1, 2, 150, 15, 1000, 11000)
    assert got[("claude-code", "claude-haiku-5-5")]["output_tokens"] == 20
    gpt = got[("codex", "gpt-6.2-sol")]
    # cumulative totals: the last event is the session's use; cached input is not fresh input
    assert (gpt["sessions"], gpt["calls"], gpt["input_tokens"], gpt["cache_read_input_tokens"], gpt["output_tokens"]) \
        == (1, 2, 700, 1800, 160)
    by_host = rows_by(hga.usage_rows(None, None, "host")[0], "host")
    assert by_host[("claude-code",)]["output_tokens"] == 170 and by_host[("codex",)]["output_tokens"] == 160
    assert by_host[("claude-code",)]["model"] == "" and by_host[("claude-code",)]["day"] == ""


def test_codex_cached_input_is_priced_at_the_cache_read_rate(hga, homes):
    _projects, codex = homes
    jsonl(codex / "sessions" / "r" / "rollout-a.jsonl", [
        codex_turn("gpt-6.2-sol", ts(DAY2)), codex_count(ts(DAY2, 12, 1), 1_000_000, 600_000, 100_000)])
    (row,) = hga.usage_rows(None, None, "model")[0]
    assert (row["input_tokens"], row["cache_read_input_tokens"]) == (400_000, 600_000)
    # gpt-6.2-sol: input 2.0, output 10.0, cache read 0.1 per million
    assert row["api_cost_usd_est"] == pytest.approx(0.4 * 2.0 + 0.1 * 10.0 + 0.6 * 0.1)


def test_nothing_is_counted_twice(hga, homes):
    projects, codex = homes
    msg = claude_msg("m1", "claude-opus-5-5", ts(DAY2), out=100)
    jsonl(projects / "p" / "s1.jsonl", [msg, msg])  # one message is written as several lines
    jsonl(projects / "p" / "s1" / "subagents" / "a.jsonl", [msg])  # and repeated in a subagent transcript
    jsonl(codex / "sessions" / "rollout-a.jsonl", [
        codex_turn("gpt-6.2-sol", ts(DAY2)),
        codex_count(ts(DAY2, 12, 1), 100, 0, 10),
        codex_count(ts(DAY2, 12, 1), 100, 0, 10),  # the same cumulative total again
        codex_count(ts(DAY2, 12, 2), 300, 0, 30),
    ])
    got = rows_by(hga.usage_rows(None, None, "model")[0], "host")
    assert (got[("claude-code",)]["calls"], got[("claude-code",)]["output_tokens"]) == (1, 100)
    assert (got[("codex",)]["calls"], got[("codex",)]["output_tokens"], got[("codex",)]["input_tokens"]) == (2, 30, 300)


def test_a_session_crossing_the_period_start_counts_its_in_period_part(hga, homes):
    projects, codex = homes
    jsonl(codex / "sessions" / "rollout-a.jsonl", [
        codex_turn("gpt-6.2-sol", ts(DAY1, 23)),
        codex_count(ts(DAY1, 23, 30), 1000, 0, 100),
        codex_count(ts(DAY2, 0, 30), 1500, 0, 140),
    ])
    jsonl(projects / "p" / "s.jsonl", [claude_msg("m1", "claude-opus-5-5", ts(DAY1), out=9),
                                       claude_msg("m2", "claude-opus-5-5", ts(DAY2), out=7)])
    rows, _ = hga.usage_rows(*hga.usage_period(DAY2, None), "day")
    got = rows_by(rows, "host", "day")
    assert (got[("codex", DAY2)]["input_tokens"], got[("codex", DAY2)]["output_tokens"]) == (500, 40)
    assert got[("claude-code", DAY2)]["output_tokens"] == 7
    assert {r["day"] for r in rows} == {DAY2}
    # --until is inclusive: day 1 alone
    rows, _ = hga.usage_rows(*hga.usage_period(None, DAY1), "day")
    assert rows_by(rows, "host")[("codex",)]["output_tokens"] == 100


def test_restarted_totals_count_whole(hga, homes):
    _projects, codex = homes
    restart = codex_count(ts(DAY2, 12, 5), 5000, 200, 300)
    restart["payload"]["info"]["last_token_usage"] = dict(restart["payload"]["info"]["total_token_usage"])
    jsonl(codex / "sessions" / "rollout-a.jsonl", [
        codex_turn("gpt-6.2-sol", ts(DAY2)), codex_count(ts(DAY2, 12, 1), 1000, 0, 100),
        restart,  # no field fell, but the total is its own turn's use: the totals started again
    ])
    (row,) = hga.usage_rows(None, None, "model")[0]
    assert (row["output_tokens"], row["cache_read_input_tokens"], row["input_tokens"]) == (400, 200, 1000 + 4800)


def test_a_forked_rollout_does_not_count_the_replayed_history_again(hga, homes):
    _projects, codex = homes
    history = [codex_turn("gpt-6.2-sol", ts(DAY2)), codex_count(ts(DAY2, 12, 1), 1000, 0, 100)]
    jsonl(codex / "sessions" / "rollout-a.jsonl", history)
    jsonl(codex / "sessions" / "rollout-b.jsonl", history + [codex_count(ts(DAY2, 13), 1500, 0, 150)])
    (row,) = hga.usage_rows(None, None, "model")[0]
    assert (row["output_tokens"], row["calls"], row["sessions"]) == (150, 2, 2)


def test_archived_codex_sessions_count(hga, homes):
    _projects, codex = homes
    jsonl(codex / "archived_sessions" / "rollout-old.jsonl", [
        codex_turn("gpt-6.2-sol", ts(DAY2)), codex_count(ts(DAY2, 12, 1), 100, 0, 10)])
    (row,) = hga.usage_rows(None, None, "model")[0]
    assert row["output_tokens"] == 10


def test_a_host_with_an_unpriced_model_has_no_partial_cost(hga, homes):
    _projects, codex = homes
    jsonl(codex / "sessions" / "rollout-a.jsonl", [
        codex_turn("gpt-6.2-sol", ts(DAY2)), codex_count(ts(DAY2, 12, 1), 100, 0, 10),
        codex_turn("codex-mystery-1", ts(DAY2, 12, 2)), codex_count(ts(DAY2, 12, 3), 200, 0, 20)])
    rows, notes = hga.usage_rows(None, None, "host")
    assert rows[0]["api_cost_usd_est"] is None and any("--by model" in n for n in notes)
    by_model = rows_by(hga.usage_rows(None, None, "model")[0], "model")
    assert by_model[("gpt-6.2-sol",)]["api_cost_usd_est"] > 0


def test_an_unknown_time_zone_warns_once(hga, homes, capsys):
    projects, _codex = homes
    jsonl(projects / "p" / "s.jsonl", [claude_msg(f"m{i}", "claude-opus-5-5", ts(DAY2), out=1) for i in range(5)])
    hga.CFG = {"timezone": "Nowhere/Nothing"}
    hga.usage_rows(None, None, "day")
    assert capsys.readouterr().err.count("unknown time zone") == 1


def test_logs_last_written_before_the_period_are_not_read(hga, homes):
    projects, _codex = homes
    old = jsonl(projects / "p" / "s.jsonl", [claude_msg("m1", "claude-opus-5-5", ts(DAY1), out=1)])
    os.utime(old, (0, 0))
    assert not hga._maybe_in_period(old, hga.parse_ts(ts(DAY1)))
    assert hga.usage_rows(*hga.usage_period(DAY1, None), "day")[0] == []


def test_a_session_over_two_days_is_one_session_by_model_and_one_per_day_by_day(hga, homes):
    _projects, codex = homes
    jsonl(codex / "sessions" / "rollout-a.jsonl", [
        codex_turn("gpt-6.2-sol", ts(DAY1, 23)), codex_count(ts(DAY1, 23, 30), 100, 0, 10),
        codex_count(ts(DAY2, 0, 30), 200, 0, 20)])
    assert hga.usage_rows(None, None, "model")[0][0]["sessions"] == 1
    assert [r["sessions"] for r in hga.usage_rows(None, None, "day")[0]] == [1, 1]


def test_a_model_switch_splits_the_session(hga, homes):
    _projects, codex = homes
    jsonl(codex / "sessions" / "rollout-a.jsonl", [
        codex_turn("gpt-6.2-sol", ts(DAY2)), codex_count(ts(DAY2, 12, 1), 100, 0, 10),
        codex_turn("gpt-6.2-astra", ts(DAY2, 12, 2)), codex_count(ts(DAY2, 12, 3), 250, 0, 25),
    ])
    got = rows_by(hga.usage_rows(None, None, "model")[0], "model")
    assert got[("gpt-6.2-sol",)]["output_tokens"] == 10 and got[("gpt-6.2-astra",)]["output_tokens"] == 15
    assert got[("gpt-6.2-sol",)]["sessions"] == got[("gpt-6.2-astra",)]["sessions"] == 1


def test_no_codex_folder_gives_no_codex_rows(hga, homes, monkeypatch, tmp_path):
    projects, _codex = homes
    jsonl(projects / "p" / "s.jsonl", [claude_msg("m1", "claude-opus-5-5", ts(DAY2), out=1)])
    rows, notes = hga.usage_rows(None, None, "host")
    assert [r["host"] for r in rows] == ["claude-code"]
    # without CODEX_HOME the default is ~/.codex
    monkeypatch.delenv("CODEX_HOME")
    monkeypatch.setattr(hga.Path, "home", classmethod(lambda cls: tmp_path / "nohome"))
    assert hga.codex_sessions_dir() == tmp_path / "nohome" / ".codex" / "sessions"


def test_truncated_lines_bom_and_unknown_models(hga, homes):
    projects, codex = homes
    jsonl(projects / "p" / "s.jsonl", [claude_msg("m1", "claude-opus-5-5", ts(DAY2), out=5)], bom=True)
    jsonl(codex / "sessions" / "rollout-a.jsonl", [
        codex_turn("codex-mystery-1", ts(DAY2)), codex_count(ts(DAY2, 12, 1), 10, 0, 3)],
        tail='{"timestamp": "2026-12-11T12:05:00Z", "type": "event_msg", "payl', bom=True)
    rows, notes = hga.usage_rows(None, None, "model")
    got = rows_by(rows, "model")
    assert got[("claude-opus-5-5",)]["output_tokens"] == 5  # the BOM line is read
    assert got[("codex-mystery-1",)]["output_tokens"] == 3
    assert got[("codex-mystery-1",)]["api_cost_usd_est"] is None  # unpriced, never zero
    assert any("1 unreadable line" in n for n in notes)
    assert any("codex-mystery-1" in n for n in notes)


def test_events_without_timestamps_count_by_the_sessions_last_activity(hga, homes):
    _projects, codex = homes
    count = codex_count(None, 100, 0, 10)
    del count["timestamp"]
    jsonl(codex / "sessions" / "rollout-a.jsonl", [codex_turn("gpt-6.2-sol", ts(DAY2)), count])
    rows, notes = hga.usage_rows(None, None, "day")
    assert rows_by(rows, "host", "day")[("codex", DAY2)]["output_tokens"] == 10
    assert any("without a timestamp" in n for n in notes)


def test_cli_formats(hga, homes, tmp_path):
    _projects, codex = homes
    home = tmp_path / "home"  # the CLI reads ~/.claude/projects: point the home folder at the fixture
    jsonl(home / ".claude" / "projects" / "p" / "s.jsonl", [claude_msg("m1", "claude-opus-5-5", ts(DAY2), out=1000)])
    jsonl(codex / "sessions" / "rollout-a.jsonl", [
        codex_turn("codex-mystery-1", ts(DAY2)), codex_count(ts(DAY2, 12, 1), 10, 0, 3)])
    env = {"HGA_USER_CONFIG": str(tmp_path / "user.json"), "HGA_KNOWLEDGE_DIR": str(tmp_path / "kb"),
           "HGA_PROJECT_CONFIG": "", "CODEX_HOME": str(codex), "HOME": str(home), "USERPROFILE": str(home)}
    full = {**os.environ, **env}

    def run(*args):
        return subprocess.run([sys.executable, str(HGA), "usage", *args], capture_output=True, text=True,
                              encoding="utf-8", env=full)

    p = run("--format", "csv", "--by", "model")
    assert p.returncode == 0, p.stderr
    lines = p.stdout.splitlines()
    assert lines[0] == ("host,model,day,sessions,calls,input_tokens,cache_read_input_tokens,"
                        "cache_creation_input_tokens,output_tokens,api_cost_usd_est")
    mystery = next(line for line in lines if "codex-mystery-1" in line)
    assert mystery.endswith(",")  # unpriced: empty, not 0
    assert "an estimate at API list prices" in p.stderr and "codex-mystery-1" in p.stderr
    assert "per section" not in p.stderr  # the usage rows are per day and model, not the records' sections
    p = run("--format", "json", "--since", DAY2, "--until", DAY2)
    assert p.returncode == 0 and {r["host"] for r in json.loads(p.stdout)} == {"claude-code", "codex"}
    p = run("--format", "text", "--by", "host")
    assert p.returncode == 0 and "claude-code" in p.stdout and "codex" in p.stdout
    assert run("--since", "yesterday").returncode != 0


def test_the_dashboard_charts_the_usage_rows_beside_the_runs(hga):
    skill = (SCRIPTS / "dashboard" / "SKILL.md").read_text(encoding="utf-8")
    assert 'HGA usage --by day --format csv > "$U"' in skill
    assert "**Agent usage**" in skill and "datasets/hga_usage" in skill and 'dash.data("hga_usage")' in skill
    # every column the page is told to read is one the command writes
    for col in ("sessions", "calls", "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
                "output_tokens", "api_cost_usd_est", "day"):
        assert col in hga.USAGE_COLUMNS and f"`{col}`" in skill, col
    # day rows count a session once per day it was active: the page sums them only as session-days
    assert "**session-days**" in skill and 'never labeled "sessions"' in skill
    # the run rows are unchanged: the metrics file and its dataset stay as they were
    assert 'HGA metrics --cost --format csv > "$F"' in skill and "datasets/hga_metrics" in skill
