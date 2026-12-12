"""The /hga:app-review report engine: schema, validator, levels, comparison and HTML renderer."""
import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import SCRIPTS, load

ar = load("app_review", "app-review/scripts/app_review.py")
kb = load("validate_kb", "knowledge/scripts/validate_kb.py")

SCRIPT = SCRIPTS / "app-review" / "scripts" / "app_review.py"
EXAMPLE = SCRIPTS / "app-review" / "assets" / "example-report.json"


def example() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def rec(dimension="security", check_id="security.sample", status="ok", severity="medium", **extra) -> dict:
    r = {
        "dimension": dimension, "check_id": check_id, "title": f"{check_id} title", "severity": severity,
        "status": status, "evidence_type": "code",
        "evidence": [{"kind": "file", "path": "src/app.py", "line": 3}], "confidence": "high",
    }
    if status == "failed":
        r["fix"] = "Do the fix."
    if status == "not_assessed":
        r["reason"] = "No tool."
        r["evidence"] = []
    r.update(extra)
    return r


def report(*checks, **header) -> dict:
    r = {"schema": 1, "skill_version": "1.3.0", "commit": "abcdef1234567", "date": "2026-12-09",
         "repository": "acme/app", "language": "en", "checks": list(checks)}
    r.update(header)
    return r


def rules(r) -> list:
    return [(e["record"], e["rule"]) for e in ar.validate(r)]


# --- schema and validator ---------------------------------------------------------------------------------

def test_example_report_is_valid():
    assert ar.validate(example()) == []


def test_schema_uses_only_supported_keywords():
    """The validator implements a JSON Schema subset; a keyword outside it would silently go unchecked."""
    def walk(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                if path.endswith(("properties", "$defs")):
                    walk(v, f"{path}.{k}")  # a property or definition name, not a keyword
                    continue
                assert k in ar.SUPPORTED_KEYWORDS, f"{path}: unsupported keyword {k}"
                walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")
    walk(ar.load_schema(), "")


def test_schema_lists_the_eleven_dimensions():
    enum = ar.load_schema()["$defs"]["check"]["properties"]["dimension"]["enum"]
    assert tuple(enum) == ar.DIMENSIONS and len(enum) == 11


def test_rule_schema_mismatch():
    r = report(rec(status="maybe"))
    assert ("checks[0] security.sample", "schema") in rules(r)
    r = report(rec(evidence=[{"kind": "file", "path": "a.py"}]))  # no line
    errs = ar.validate(r)
    assert [e["rule"] for e in errs] == ["schema"] and "line" in errs[0]["message"]
    r = report(rec(), commit="not-a-sha")
    assert ("header", "schema") in rules(r)
    r = report(rec(unexpected=1))
    assert ("checks[0] security.sample", "schema") in rules(r)


def test_rule_schema_semantics():
    """JSON equality (`true` is not `1`), real dates, and evidence ranges that run forward."""
    assert ("header", "schema") in rules(report(rec(), schema=True))
    assert ("header", "schema") in rules(report(rec(), date="2026-13-45"))
    assert ("header", "schema") in rules(report(rec(), date="2026-12-09T25:00:00Z"))
    assert ar.validate(report(rec(), date="2026-12-09T23:59:59.5+01:00")) == []
    r = report(rec(evidence=[{"kind": "file", "path": "a.py", "line": 40, "end_line": 3}]))
    assert rules(r) == [("checks[0] security.sample", "schema")]
    r = report(rec(evidence_type="web", evidence=[{"kind": "url", "url": "https://example.org", "retrieved": "2026-02-30"}]))
    assert rules(r) == [("checks[0] security.sample", "schema")]


def test_errors_do_not_echo_credentials():
    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    r = report(rec(confidence=token))
    errs = ar.validate(r)
    assert {e["rule"] for e in errs} == {"schema", "credential"}
    assert all(token not in e["message"] for e in errs)
    r = report(dict(rec(), **{token: 1}))
    assert all(token not in e["message"] for e in ar.validate(r))
    # A token as the check_id, twice (Codex review on PR #122): not in the record, the path, the message or the CLI.
    low = "ghp_" + "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8"  # lowercase: it even matches the check_id pattern
    r = report(rec(check_id=low), rec(check_id=low, status="failed"), rec(extra={low: "x"}))
    errs = ar.validate(r)
    assert {e["rule"] for e in errs} >= {"credential", "duplicate-check-id"}
    assert all(low not in json.dumps(e) for e in errs)
    assert all(low not in ar.format_error("r.json", e) for e in errs)
    # A quoted password as an enum value (Codex round 2): JSON-escaping hid it from the mask.
    for value in ['password="hunter22"', ["x", 'password="hunter22"']]:
        errs = ar.validate(report(rec(confidence=value)))
        assert "credential" in {e["rule"] for e in errs}
        assert all("hunter22" not in json.dumps(e) for e in errs)


def test_rule_ok_or_failed_without_evidence():
    for status in ("ok", "failed"):
        assert rules(report(rec(status=status, evidence=[]))) == [("checks[0] security.sample", "evidence-required")]


def test_rule_not_assessed_without_reason():
    r = report(rec(status="not_assessed"))
    del r["checks"][0]["reason"]
    assert rules(r) == [("checks[0] security.sample", "reason-required")]
    r["checks"][0]["reason"] = "   "
    assert rules(r) == [("checks[0] security.sample", "reason-required")]


def test_rule_failed_without_fix():
    r = report(rec(status="failed"))
    del r["checks"][0]["fix"]
    assert rules(r) == [("checks[0] security.sample", "fix-required")]


def test_rule_unknown_dimension():
    assert rules(report(rec(dimension="vibes"))) == [("checks[0] security.sample", "unknown-dimension")]


def test_rule_duplicate_check_id():
    errs = ar.validate(report(rec(), rec(status="failed")))
    assert [(e["record"], e["rule"]) for e in errs] == [("checks[1] security.sample", "duplicate-check-id")]
    assert "checks[0]" in errs[0]["message"]


@pytest.mark.parametrize("text", [
    "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8",
    "AKIA" + "ABCDEFGHIJKLMNOP",
    "Authorization: Bearer " + "abcdefghijklmnopqrstuvwxyz0123456789",
    "password = " + "hunter22",
    "-----BEGIN RSA " + "PRIVATE KEY-----",
])
def test_rule_credential(text):
    r = report(rec(summary=f"found {text} here"))
    assert rules(r) == [("checks[0] security.sample", "credential")]
    assert ar.validate(r)[0]["path"] == "checks[0].summary"


def test_credential_check_spares_prose_and_masked_values():
    r = report(rec(summary="token: rotated; secret: committed; password: missing; key AKIA************MPLE"))
    assert ar.validate(r) == []


def test_secret_patterns_track_the_knowledge_base_validator():
    ours = dict(ar.SECRET_PATTERNS)
    for label, rx in kb.SECRET_PATTERNS:
        assert label in ours, label
        if label != "password":  # deliberately stricter here: the value needs a digit
            assert ours[label].pattern == rx.pattern, label


def test_validate_cli_names_the_record_and_rule(tmp_path):
    bad = report(rec(status="failed", evidence=[]))
    del bad["checks"][0]["fix"]
    f = tmp_path / "bad.json"
    f.write_text(json.dumps(bad), encoding="utf-8")
    out = run("validate", str(f))
    assert out.returncode == 1
    assert "checks[0] security.sample: evidence-required" in out.stdout
    assert "checks[0] security.sample: fix-required" in out.stdout
    good = tmp_path / "good.json"
    good.write_text(json.dumps(example()), encoding="utf-8")
    assert run("validate", str(good)).returncode == 0
    js = json.loads(run("validate", str(f), "--json").stdout)
    assert js["valid"] is False and {e["rule"] for e in js["errors"]} == {"evidence-required", "fix-required"}


def test_cli_usage_errors(tmp_path):
    assert run("validate", str(tmp_path / "missing.json")).returncode == 2
    f = tmp_path / "x.json"
    f.write_text("{not json", encoding="utf-8")
    assert run("levels", str(f)).returncode == 2
    assert run().returncode == 2


# --- levels -----------------------------------------------------------------------------------------------

def test_levels_every_level():
    r = report(
        rec("security", "security.a", "failed", "critical"),
        rec("security", "security.b", "ok"),
        rec("privacy", "privacy.a", "failed", "high"),
        rec("privacy", "privacy.b", "ok"),
        rec("architecture", "architecture.a", "ok"),
        rec("architecture", "architecture.b", "not_assessed"),
        rec("competitors", "competitors.a", "informational", "info"),
        rec("exit", "exit.a", "not_assessed"),
    )
    lv = ar.levels(r)
    assert list(lv) == list(ar.DIMENSIONS)
    assert lv["security"] == "critical"
    assert lv["privacy"] == "needs_attention"
    assert lv["architecture"] == "partial"
    assert lv["competitors"] == "not_assessed"  # only informational records
    assert lv["exit"] == "not_assessed"
    assert lv["support"] == "not_assessed"  # no records at all


def test_levels_mixed_severities():
    r = report(
        rec("reliability", "reliability.a", "failed", "low"),
        rec("reliability", "reliability.b", "failed", "high"),
        rec("reliability", "reliability.c", "ok", "critical"),  # an ok critical check does not make it critical
        rec("security", "security.a", "failed", "medium"),
        rec("security", "security.b", "failed", "critical"),
        rec("security", "security.c", "ok"),
    )
    lv = ar.levels(r)
    assert lv["reliability"] == "needs_attention"
    assert lv["security"] == "critical"


def test_levels_are_deterministic(tmp_path):
    f = tmp_path / "r.json"
    f.write_text(json.dumps(example()), encoding="utf-8")
    first, second = run("levels", str(f), "--json"), run("levels", str(f), "--json")
    assert first.returncode == 0 and first.stdout == second.stdout
    assert json.loads(first.stdout)["levels"] == {
        "architecture": "ok", "security": "critical", "functionality": "ok", "hidden_functions": "needs_attention",
        "competitors": "not_assessed", "performance": "not_assessed", "reliability": "needs_attention",
        "privacy": "not_assessed", "support": "ok", "hidden_costs": "not_assessed", "exit": "not_assessed",
    }
    assert "score" not in first.stdout and "grade" not in first.stdout


def test_levels_refuse_an_invalid_report(tmp_path):
    f = tmp_path / "r.json"
    f.write_text(json.dumps(report(rec(dimension="vibes"))), encoding="utf-8")
    out = run("levels", str(f))
    assert out.returncode == 1 and "unknown-dimension" in out.stderr


# --- comparison -------------------------------------------------------------------------------------------

def test_compare():
    before = report(
        rec("security", "security.fixed", "failed", "critical"),
        rec("security", "security.same", "failed", "high"),
        rec("privacy", "privacy.new", "ok"),
        rec("exit", "exit.gone", "ok"),
        rec("support", "support.unassessed", "failed", "low"),
        rec("architecture", "architecture.stable", "ok"),
        commit="1111111", date="2026-11-01",
    )
    after = report(
        rec("security", "security.fixed", "ok", "critical"),
        rec("security", "security.same", "failed", "high"),
        rec("privacy", "privacy.new", "failed", "high"),
        rec("support", "support.unassessed", "not_assessed", "low"),
        rec("architecture", "architecture.stable", "ok"),
        rec("performance", "performance.added", "ok"),
        commit="2222222", date="2026-12-09",
    )
    c = ar.compare(before, after)
    ids = {k: [x["check_id"] for x in c[k]] for k in
           ("new", "fixed", "unchanged", "other_changes", "only_in_previous", "only_in_current")}
    assert ids == {
        "new": ["privacy.new"], "fixed": ["security.fixed"], "unchanged": ["security.same"],
        "other_changes": ["support.unassessed"], "only_in_previous": ["exit.gone"],
        "only_in_current": ["performance.added"],
    }
    assert c["new"][0]["before"] == "ok" and c["new"][0]["after"] == "failed"
    assert c["levels"]["security"] == {"before": "critical", "after": "needs_attention", "changed": True}
    assert c["levels"]["privacy"] == {"before": "ok", "after": "needs_attention", "changed": True}
    assert c["levels"]["exit"] == {"before": "ok", "after": "not_assessed", "changed": True}
    assert c["levels"]["architecture"]["changed"] is False
    assert c["previous"] == {"commit": "1111111", "date": "2026-11-01"}


def test_compare_refuses_another_repository(tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(report(rec())), encoding="utf-8")
    b.write_text(json.dumps(report(rec(), repository="acme/other")), encoding="utf-8")
    with pytest.raises(ValueError):
        ar.compare(report(rec()), report(rec(), repository="acme/other"))
    out = run("compare", str(a), str(b))
    assert out.returncode == 2 and "different repositories" in out.stderr


def test_compare_cli(tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(report(rec(status="failed"))), encoding="utf-8")
    b.write_text(json.dumps(report(rec(status="ok"))), encoding="utf-8")
    out = run("compare", str(a), str(b), "--json")
    assert out.returncode == 0
    assert [x["check_id"] for x in json.loads(out.stdout)["fixed"]] == ["security.sample"]
    text = run("compare", str(a), str(b)).stdout
    assert "fixed: 1" in text and "level security: needs_attention -> ok" in text


# --- renderer ---------------------------------------------------------------------------------------------

EXTERNAL = [
    ("src/href to a URL", re.compile(r"""\b(?:src|href|action|srcset|poster|data)\s*=\s*["']?\s*(?:[a-z][a-z0-9+.-]*:|//)""", re.I)),
    ("@import", re.compile(r"@import", re.I)),
    ("url() with a scheme", re.compile(r"""url\(\s*["']?\s*(?:[a-z][a-z0-9+.-]*:|//)""", re.I)),
    ("fetch(", re.compile(r"\bfetch\s*\(")),
    ("XMLHttpRequest / WebSocket / EventSource", re.compile(r"XMLHttpRequest|WebSocket|EventSource|sendBeacon")),
    ("link element", re.compile(r"<link\b", re.I)),
]


def external_refs(page: str) -> list:
    return [label for label, rx in EXTERNAL if rx.search(page)]


def test_render_overview_filters_and_findings():
    page = ar.render(example())
    t = ar.TEXT["en"]
    for dim in ar.DIMENSIONS:
        assert f'data-dimension="{dim}"' in page and t["dimensions"][dim] in page
    for sel in ("f-dimension", "f-status", "f-evidence"):
        assert f'<select id="{sel}"' in page
    assert page.count('<details class="finding"') == len(example()["checks"])
    assert page.count('<button type="button" class="copy"') == 3  # one per failed finding
    assert 'lang="en"' in page and t["no_score"] in page


def test_render_loads_nothing_external():
    page = ar.render(example())
    assert external_refs(page) == []
    # The example's web evidence appears as text, never as a link.
    assert "https://example.org/notes-alternative-one" in page and "<a " not in page
    no_urls = example()
    no_urls["checks"] = [c for c in no_urls["checks"] if c["evidence_type"] != "web"]
    page = ar.render(no_urls)
    assert "http://" not in page and "https://" not in page


def test_render_scan_catches_external_references():
    for bad in ('<script src="https://cdn.example/x.js">', "<img src='//cdn.example/x.png'>",
                "@import 'x.css';", "background: url(https://x/y.png)", "fetch('/api')",
                '<link rel="stylesheet" href="x.css">'):
        assert external_refs(bad), bad


def test_render_escapes_values():
    evil = "<script>alert(1)</script>"
    r = report(
        rec(status="failed", title=evil, summary=f'"><img src=x onerror=alert(1)> {evil}', fix=evil,
            evidence=[{"kind": "file", "path": "<b>.py", "line": 1, "excerpt": evil}]),
        repository='acme/<app>"', language="en",
    )
    page = ar.render(r)
    assert page.count("<script") == 1  # only the page's own script
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "<img" not in page and "&lt;img src=x onerror=alert(1)&gt;" in page
    assert "acme/&lt;app&gt;&quot;" in page
    assert external_refs(page) == []


def test_render_language():
    r = example()
    r["language"] = "hu"
    page = ar.render(r)
    assert 'lang="hu"' in page and "Bújtatott funkciók" in page and "Bizonyítéktípus" in page
    assert "Látszik: {n} / {m}" in page
    r["language"] = "de"
    page = ar.render(r)
    assert 'lang="de"' in page and "Hidden functions" in page  # interface falls back to English


def test_render_fix_prompt():
    r = example()
    page = ar.render(r)
    assert "Fix this finding from an app review of acme/notes-app at commit 4467c5fe5219." in page
    r["checks"][1]["fix_prompt"] = "Rotate the key now."
    assert "Rotate the key now." in ar.render(r)


def test_render_comparison_and_determinism(tmp_path):
    prev = copy.deepcopy(example())
    prev["commit"], prev["date"] = "1111111", "2026-11-01"
    prev["checks"][1]["status"] = "ok"  # security.secrets_in_code was ok before: now it is new
    del prev["checks"][1]["fix"]
    page = ar.render(example(), prev)
    assert "Changes since the previous report" in page and 'class="cmp-new">New findings (1)' in page
    assert "was Partially assessed" in page  # the security card shows its earlier level
    cur, old, out = tmp_path / "cur.json", tmp_path / "old.json", tmp_path / "report.html"
    cur.write_text(json.dumps(example()), encoding="utf-8")
    old.write_text(json.dumps(prev), encoding="utf-8")
    assert run("render", str(cur), "--previous", str(old), "-o", str(out)).returncode == 0
    first = out.read_bytes()
    assert run("render", str(cur), "--previous", str(old), "-o", str(out)).returncode == 0
    assert out.read_bytes() == first
    assert first.decode("utf-8") == page


def test_render_output_folder(tmp_path):
    src = tmp_path / "r.json"
    src.write_text(json.dumps(example()), encoding="utf-8")
    out = tmp_path / ".hga" / "app-review" / "report.html"  # the folder does not exist yet
    assert run("render", str(src), "-o", str(out)).returncode == 0
    page = out.read_bytes()
    assert page.startswith(b"<!DOCTYPE html>\n") and b"\r\n" not in page
    res = run("render", str(src), "-o", str(tmp_path))  # a folder, not a file
    assert res.returncode == 2 and "cannot write" in res.stderr and "Traceback" not in res.stderr


def test_cli_help_documents_the_subcommands():
    out = run("--help")
    assert out.returncode == 0
    for word in ("validate", "levels", "compare", "render", "--previous", "Exit code"):
        assert word in out.stdout


def run(*args) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, encoding="utf-8")


@pytest.mark.parametrize("language,partial,na", [
    ("en", "Partially assessed", "Not applicable"),
    ("hu", "Részben felmért", "Nem alkalmazható"),
])
def test_partial_review_coverage(tmp_path, language, partial, na):
    r = report(rec("functionality", "functionality.tests_exist"),
               *(rec("functionality", "functionality." + name, "not_assessed")
                 for name in ("tests_pass", "build_succeeds", "usage_documented")), language=language)
    before, after = tmp_path / "before.json", tmp_path / "after.json"
    before.write_text(json.dumps(r), encoding="utf-8")
    assert ar.levels(r)["functionality"] == "partial"
    assert "1/4" in run("levels", str(before)).stdout
    r["checks"][2].update(applicable=False, reason="No build step in this CLI.")
    after.write_text(json.dumps(r), encoding="utf-8")
    assert ar.validate(r) == []
    page = ar.render(r, json.loads(before.read_text(encoding="utf-8")))
    assert all(s in page for s in (partial, na, "1/3", "1/4"))
    assert json.loads(run("levels", str(after), "--json").stdout)["coverage"]["functionality"] == {
        "assessed": 1, "applicable": 3}
    delta = run("compare", str(before), str(after)).stdout
    assert "1/4 -> 1/3" in delta and "not_applicable" in delta
    for i in (1, 3):
        r["checks"][i] = rec("functionality", r["checks"][i]["check_id"])
    assert ar.levels(r)["functionality"] == "ok"
    r["checks"][1] = rec("functionality", "functionality.tests_pass", "failed", "critical")
    assert ar.levels(r)["functionality"] == "critical"


def test_exclusion_requires_a_reason_and_cannot_hide_a_failure():
    only = rec(status="not_assessed", applicable=False)
    assert ar.levels(report(only))["security"] == "not_applicable"
    assert ar.validate(report(dict(only, reason=" ")))
    assert ar.validate(report(rec(status="failed", applicable=False)))
    assert ar.validate(report(rec(status="not_assessed", applicable=0)))
