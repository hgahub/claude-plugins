"""/hga:app-review's analyzer integrations measured against the real tools (issue #136).

Each case runs `review.py scan` on a fixture repository with a known fake secret and a known vulnerable lockfile entry,
using the analyzer found on PATH. Where the analyzer is not installed the case is skipped, unless
HGA_REAL_ANALYZERS=1 (the `analyzers` CI job), where a missing tool fails the case: that job installs pinned versions,
so a flag or output-format change in a tool fails a test instead of turning a check silently `not_assessed` or `ok`.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import load

rv = load("review", "app-review/scripts/review.py")

REQUIRED = os.environ.get("HGA_REAL_ANALYZERS") == "1"
# Built at run time, so that no credential-shaped literal is committed (the repository's own scan would flag it).
FAKE_TOKEN = "ghp_" + "9fQ2xLk7Wm3ZbT8vN1cR4yH6uJ0aE5sD2gKp"
# lodash 4.17.20 is affected by GHSA-35jh-r3h4-6jhm (CVE-2021-23337, command injection in `template`), fixed in 4.17.21.
VULNERABLE = ("lodash", "4.17.20", "GHSA-35jh-r3h4-6jhm")
VERSION = re.compile(r"^\d+\.\d+\.\d+$")

FIXTURE = {
    "README.md": "# Fixture\n\nA repository with one fake secret and one vulnerable dependency.\n",
    "package.json": json.dumps({"name": "fixture", "version": "1.0.0", "license": "MIT",
                                "dependencies": {VULNERABLE[0]: VULNERABLE[1]}}, indent=2) + "\n",
    "package-lock.json": json.dumps({
        "name": "fixture", "version": "1.0.0", "lockfileVersion": 3, "requires": True,
        "packages": {
            "": {"name": "fixture", "version": "1.0.0", "license": "MIT", "dependencies": {VULNERABLE[0]: VULNERABLE[1]}},
            f"node_modules/{VULNERABLE[0]}": {
                "version": VULNERABLE[1],
                "resolved": f"https://registry.npmjs.org/lodash/-/lodash-{VULNERABLE[1]}.tgz",
                "integrity": "sha512-PlhdFcillOINfeV7Ni6oF1TAEayyZBoZ8bcshTHqOYJYlrqzRK5hagpagky5o4HfCzzd1TRkXPMFq6cKk9rGmA==",
            },
        },
    }, indent=2) + "\n",
    # The secret is on line 3.
    "src/config.js": f'// fixture settings\nconst port = 8080;\nconst token = "{FAKE_TOKEN}";\nmodule.exports = {{ port, token }};\n',
}


@pytest.fixture
def fixture_repo(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    for k, v in (("GIT_AUTHOR_NAME", "Dev One"), ("GIT_AUTHOR_EMAIL", "one@dev.test"),
                 ("GIT_COMMITTER_NAME", "Dev One"), ("GIT_COMMITTER_EMAIL", "one@dev.test")):
        monkeypatch.setenv(k, v)
    root = tmp_path / "fixture"
    for rel, text in FIXTURE.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "fixture"]):
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)
    return root


def only(monkeypatch, tool: str) -> str:
    """Makes `tool` the only analyzer review.py finds, so each one is measured on its own."""
    path = shutil.which(tool)
    if not path:
        if REQUIRED:
            pytest.fail(f"{tool} is not on PATH, but HGA_REAL_ANALYZERS=1 requires it")
        pytest.skip(f"{tool} is not installed")
    real_which = shutil.which
    monkeypatch.setattr(rv.shutil, "which", lambda name, *a, **k: path if name == tool else
                        (real_which(name, *a, **k) if name not in rv.load_catalog()["analyzers"] else None))
    return path


def scanned(repo: Path, check_id: str) -> tuple[dict, dict]:
    data = rv.scan(repo, "en", use_tools=True)
    rec = next(c for c in data["checks"] if c["check_id"] == check_id)
    return data, rec


@pytest.mark.parametrize("tool", ["gitleaks", "betterleaks"])
def test_real_secret_scanner_finds_the_fake_secret(fixture_repo, monkeypatch, tool):
    only(monkeypatch, tool)
    data, rec = scanned(fixture_repo, "security.secrets_in_code")
    assert rec["status"] == "failed", rec
    assert rec["tool"] == tool and VERSION.match(rec["tool_version"]), rec
    assert [(e["path"], e["line"]) for e in rec["evidence"]] == [("src/config.js", 3)], rec
    assert "value masked" in rec["evidence"][0]["excerpt"]
    assert data["tools"][tool]["version"] == rec["tool_version"]
    assert FAKE_TOKEN not in json.dumps(data) and FAKE_TOKEN[4:] not in json.dumps(data)


@pytest.mark.parametrize("tool", ["gitleaks", "betterleaks"])
def test_real_secret_scanner_passes_a_clean_repository(fixture_repo, monkeypatch, tool):
    only(monkeypatch, tool)
    (fixture_repo / "src" / "config.js").write_text("const port = 8080;\nmodule.exports = { port };\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(fixture_repo), "commit", "-qam", "no secret"], check=True, capture_output=True)
    _data, rec = scanned(fixture_repo, "security.secrets_in_code")
    assert (rec["status"], rec["tool"]) == ("ok", tool), rec


def test_real_osv_scanner_finds_the_known_advisory(fixture_repo, monkeypatch):
    only(monkeypatch, "osv-scanner")
    _data, rec = scanned(fixture_repo, "security.dependency_vulnerabilities")
    if rec["status"] == "not_assessed" and "request failed" in rec.get("reason", "") and not REQUIRED:
        pytest.skip("OSV-Scanner could not reach api.osv.dev")
    assert rec["status"] == "failed", rec
    assert rec["tool"] == "osv-scanner" and VERSION.match(rec["tool_version"]), rec
    assert [e["path"] for e in rec["evidence"]] == ["package-lock.json"], rec
    excerpt = rec["evidence"][0]["excerpt"]
    assert f"{VULNERABLE[0]}@{VULNERABLE[1]}" in excerpt and VULNERABLE[2] in excerpt, rec


def test_real_syft_inventories_the_components(fixture_repo, monkeypatch):
    only(monkeypatch, "syft")
    _data, rec = scanned(fixture_repo, "architecture.components_inventory")
    assert rec["status"] == "ok", rec
    assert rec["tool"] == "syft" and VERSION.match(rec["tool_version"]), rec
    count = int(re.search(r"(\d+) component", rec["summary"]).group(1))
    assert count >= 1 and rec["evidence"][0]["output"] == f"{count} components", rec
