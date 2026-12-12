"""The /hga:app-review report engine: validate a report, compute its levels, compare two reports, render HTML.

    python3 app_review.py validate <report.json>
    python3 app_review.py levels   <report.json> [--json]
    python3 app_review.py compare  <previous.json> <current.json> [--json]
    python3 app_review.py render   <report.json> [--previous <previous.json>] [-o <report.html>]

The report's structure is `../assets/report.schema.json` (experimental; versioned by its `schema` field). Every
subcommand validates its input reports first; `validate` also checks the rules the schema cannot express:
  schema               the record does not match the schema (or holds an impossible date, or an evidence
                       range whose `end_line` is before its `line`)
  evidence-required    an `ok` or `failed` record without evidence
  reason-required      a `not_assessed` record without a reason
  fix-required         a `failed` record without a fix
  unknown-dimension    a dimension outside the eleven
  duplicate-check-id   a `check_id` used twice
  credential           a string that looks like a credential (mask it: keep only a few characters)

Levels, per dimension, from its records (deterministic; there is no overall score):
  critical         a `failed` record of `critical` severity
  needs_attention  any other `failed` record
  partial          at least one pass with applicable checks still unassessed and no failures
  ok               at least one pass, no failed or pending checks
  not_applicable   all records explicitly excluded with applicable=false and a reason
  not_assessed     no `ok` or `failed` record (only `not_assessed` / `informational`, or none)

`compare` matches the records by `check_id`: new findings (now `failed`, before not), fixed ones (`failed` before,
`ok` now), unchanged ones (`failed` on both sides), other status changes, checks present on one side only, and each
dimension's level change. The two reports must name the same repository.

`render` writes one self-contained HTML file (inline CSS and JS, nothing loaded from anywhere, every value
HTML-escaped): the eleven dimensions with their levels, filters for dimension, status and evidence type,
findings that open to show their evidence and fix, and a copy button for each failed finding's fix prompt. With
`--previous` it also shows the comparison. `-o` creates the file's folder if needed; without `-o` the HTML goes to
standard output. The interface text is
English or Hungarian, after the report's `language` (other languages fall back to English); the findings' own
text is the report's.

Output: `--json` prints machine-readable JSON (keys in a fixed order). Python standard library only, no network.
Exit code: 0 valid (and done), 1 a report is invalid (each error names the record and the rule), 2 wrong usage,
an unreadable file or an unwritable output.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "assets"
SCHEMA_PATH = ASSETS / "report.schema.json"

DIMENSIONS = (
    "architecture", "security", "functionality", "hidden_functions", "competitors", "performance",
    "reliability", "privacy", "support", "hidden_costs", "exit",
)
STATUSES = ("failed", "not_assessed", "not_applicable", "informational", "ok")  # display order: findings first
SEVERITIES = ("critical", "high", "medium", "low", "info")  # highest first
EVIDENCE_TYPES = ("code", "hosting_metadata", "run", "web")
LEVELS = ("critical", "needs_attention", "partial", "ok", "not_assessed", "not_applicable")

# The same kind of check as the knowledge base validator (skills/knowledge/scripts/validate_kb.py); a test keeps
# the two lists in step. One difference: a report talks about secrets ("token: rotated", "secret: committed"), so
# here a `password = value` match needs a digit in the value to count.
SECRET_PATTERNS = (
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b")),
    ("Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("API secret key", re.compile(r"\bsk-(?:ant-|proj-|live_|test_)?[A-Za-z0-9_-]{24,}")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("bearer token", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{20,}")),
    ("password", re.compile(r"(?i)\b(?:password|passwd|pwd|secret|api[_-]?key|token)\b\s*[:=]\s*['\"]?(?!<|\$\{|\$|\*{3}|x{3}|\.\.\.|…|changeme|example|placeholder|redacted)(?=[^\s'\"`<>]*\d)[^\s'\"`<>]{6,}")),
)


class UsageError(Exception):
    """A file that cannot be read or parsed: exit 2."""


# --- loading and validation -------------------------------------------------------------------------------

def load_json(path: str) -> Any:
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError as e:
        raise UsageError(f"cannot read {path}: {e.strerror or e}") from None
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise UsageError(f"{path}: not JSON: {e.msg} (line {e.lineno}, column {e.colno})") from None


def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


SUPPORTED_KEYWORDS = {
    "$schema", "$defs", "$ref", "title", "description", "type", "enum", "const", "required", "properties",
    "additionalProperties", "items", "minItems", "minLength", "pattern", "minimum", "oneOf",
}
JSON_TYPES = {
    "object": dict, "array": list, "string": str, "boolean": bool, "null": type(None),
}


def _same(a: Any, b: Any) -> bool:
    """JSON equality: unlike Python's, `true` is not `1`."""
    return a == b and isinstance(a, bool) == isinstance(b, bool)


def _shown(text: str) -> str:
    """Text for an error message, with any part that looks like a credential masked."""
    for _label, rx in SECRET_PATTERNS:
        text = rx.sub("(masked: looks like a credential)", text)
    return text


WHEN_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})(?:T([0-9]{2}):([0-9]{2})(?::([0-9]{2}))?)?")


def _impossible_date(text: str) -> bool:
    """True for a well-formed but impossible date or time, e.g. 2026-13-45 or 25:00."""
    m = WHEN_RE.match(text)
    if not m:
        return False  # the schema's pattern reports it
    try:
        datetime(*(int(g) if g else 0 for g in m.groups()))
    except ValueError:
        return True
    return False


def _type_ok(value: Any, name: str) -> bool:
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, JSON_TYPES[name])


def _resolve(root: dict, node: dict) -> dict:
    while "$ref" in node:
        ref = node["$ref"]
        if not ref.startswith("#/"):
            raise ValueError(f"unsupported $ref {ref}")
        node = root
        for part in ref[2:].split("/"):
            node = node[part]
    return node


def schema_errors(value: Any, node: dict, root: dict, path: str) -> list[tuple[str, str]]:
    """A JSON Schema subset (the keywords in SUPPORTED_KEYWORDS): a list of (path, message)."""
    node = _resolve(root, node)
    out: list[tuple[str, str]] = []
    if "oneOf" in node:
        branches = [_resolve(root, b) for b in node["oneOf"]]
        kinds = [b.get("properties", {}).get("kind", {}).get("const") for b in branches]
        if isinstance(value, dict) and all(kinds) and value.get("kind") in kinds:
            # A discriminated union: report the errors of the branch the `kind` names.
            out += schema_errors(value, branches[kinds.index(value["kind"])], root, path)
        elif all(kinds):
            out.append((path, f"must be an object whose `kind` is one of {', '.join(kinds)}"))
        else:
            matches = sum(1 for b in branches if not schema_errors(value, b, root, path))
            if matches != 1:
                out.append((path, f"must match exactly one of {len(branches)} alternatives (matches {matches})"))
        return out
    if "const" in node and not _same(value, node["const"]):
        out.append((path, f"must be {json.dumps(node['const'])}"))
    if "enum" in node and not any(_same(value, e) for e in node["enum"]):
        # The wrong value is not quoted: it may hold a secret that only its raw form would show (Codex, PR #122).
        out.append((path, f"must be one of {', '.join(map(str, node['enum']))}"))
    if "type" in node and not _type_ok(value, node["type"]):
        out.append((path, f"must be of type {node['type']}"))
        return out
    if isinstance(value, str):
        if len(value) < node.get("minLength", 0):
            out.append((path, "must not be empty" if node["minLength"] == 1 else f"too short (min {node['minLength']})"))
        if "pattern" in node and not re.search(node["pattern"], value):
            out.append((path, f"does not match {node['pattern']}"))
    if isinstance(value, (int, float)) and not isinstance(value, bool) and "minimum" in node and value < node["minimum"]:
        out.append((path, f"must be at least {node['minimum']}"))
    if isinstance(value, dict):
        props = node.get("properties", {})
        for key in node.get("required", ()):
            if key not in value:
                out.append((path, f"missing required key `{key}`"))
        for key, sub in value.items():
            if key in props:
                out += schema_errors(sub, props[key], root, f"{path}.{key}" if path else key)
            elif node.get("additionalProperties", True) is False:
                out.append((path, f"unknown key `{_shown(key)}`"))
    if isinstance(value, list):
        if len(value) < node.get("minItems", 0):
            out.append((path, f"needs at least {node['minItems']} item(s)"))
        if "items" in node:
            for i, item in enumerate(value):
                out += schema_errors(item, node["items"], root, f"{path}[{i}]")
    return out


def _strings(value: Any, path: str):
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, f"{path}.{k}" if path else k)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _strings(v, f"{path}[{i}]")


def _record_of(path: str, report: Any) -> str:
    """`checks[3]` (and its check_id, if it has one) for a path inside a record; `header` otherwise."""
    m = re.match(r"checks\[(\d+)\]", path)
    if not m:
        return "header"
    i = int(m.group(1))
    rec = report["checks"][i] if isinstance(report, dict) and isinstance(report.get("checks"), list) else None
    cid = rec.get("check_id") if isinstance(rec, dict) else None
    return f"checks[{i}] {_shown(cid)}" if isinstance(cid, str) else f"checks[{i}]"


def validate(report: Any, schema: Optional[dict] = None) -> list[dict]:
    """Every error as {"record", "rule", "path", "message"}; an empty list means valid."""
    schema = schema or load_schema()
    errors: list[dict] = []

    def add(path: str, rule: str, message: str) -> None:
        # Nothing that looks like a credential is echoed: not a check_id, not a key in the path (Codex, PR #122).
        errors.append({"record": _record_of(path, report), "rule": rule, "path": _shown(path), "message": message})

    for path, message in schema_errors(report, schema, schema, ""):
        rule = "unknown-dimension" if re.fullmatch(r"checks\[\d+\]\.dimension", path) else "schema"
        add(path, rule, message)
    checks = report.get("checks") if isinstance(report, dict) else None
    if isinstance(checks, list):
        seen: dict[str, int] = {}
        for i, rec in enumerate(checks):
            if not isinstance(rec, dict):
                continue
            p, status = f"checks[{i}]", rec.get("status")
            if status in ("ok", "failed") and not rec.get("evidence"):
                add(p, "evidence-required", f"a `{status}` record needs at least one evidence item")
            if status == "not_assessed" and not (isinstance(rec.get("reason"), str) and rec["reason"].strip()):
                add(p, "reason-required", "a `not_assessed` record needs a `reason`")
            if "applicable" in rec and status != "not_assessed":
                add(p, "invalid-exclusion", "only not_assessed checks may be excluded")
            if status == "failed" and not (isinstance(rec.get("fix"), str) and rec["fix"].strip()):
                add(p, "fix-required", "a `failed` record needs a `fix`")
            cid = rec.get("check_id")
            if isinstance(cid, str):
                if cid in seen:
                    add(p, "duplicate-check-id", f"`{_shown(cid)}` is already used by checks[{seen[cid]}]")
                else:
                    seen[cid] = i
            for j, ev in enumerate(rec.get("evidence") if isinstance(rec.get("evidence"), list) else []):
                if not isinstance(ev, dict):
                    continue
                line, end = ev.get("line"), ev.get("end_line")
                if _type_ok(line, "integer") and _type_ok(end, "integer") and end < line:
                    add(f"{p}.evidence[{j}]", "schema", f"`end_line` {end} is before `line` {line}")
                if isinstance(ev.get("retrieved"), str) and _impossible_date(ev["retrieved"]):
                    add(f"{p}.evidence[{j}].retrieved", "schema", "not a real date")
    if isinstance(report, dict) and isinstance(report.get("date"), str) and _impossible_date(report["date"]):
        add("date", "schema", "not a real date or time")
    for path, text in _strings(report, ""):
        for label, rx in SECRET_PATTERNS:
            if rx.search(text):
                add(path or "header", "credential", f"looks like a credential ({label}) — mask the value")
                break
    return errors


def load_report(path: str) -> dict:
    """A valid report, or a UsageError / InvalidReport."""
    report = load_json(path)
    errs = validate(report)
    if errs:
        raise InvalidReport(path, errs)
    return report


class InvalidReport(Exception):
    def __init__(self, path: str, errors: list[dict]):
        super().__init__(path)
        self.path, self.errors = path, errors


def format_error(path: str, e: dict) -> str:
    where = e["record"] + (f" ({e['path']})" if e["path"] and e["path"] != e["record"].split(" ")[0] else "")
    return f"{path}: {where}: {e['rule']}: {e['message']}"


# --- levels and comparison --------------------------------------------------------------------------------

def display_status(rec: dict) -> str:
    # Preserve the schema-1 status for consumers that only understand not_assessed.
    return "not_applicable" if rec.get("applicable") is False else rec["status"]


def coverage(report: dict) -> dict:
    """Count scored checks in this report. Informational observations carry no verdict."""
    result = {d: {"assessed": 0, "applicable": 0} for d in DIMENSIONS}
    for r in report["checks"]:
        if r["severity"] == "info" or display_status(r) in ("informational", "not_applicable"):
            continue
        row = result[r["dimension"]]
        row["applicable"] += 1
        if r["status"] in ("ok", "failed"):
            row["assessed"] += 1
    return result


def fraction(counts: dict) -> str:
    return f"{counts['assessed']}/{counts['applicable']}"


def levels(report: dict) -> dict[str, str]:
    counts = coverage(report)
    out = {}
    for dim in DIMENSIONS:
        recs = [r for r in report["checks"] if r["dimension"] == dim]
        failed = [r for r in recs if r["status"] == "failed"]
        c = counts[dim]
        if any(r["severity"] == SEVERITIES[0] for r in failed):
            out[dim] = "critical"
        elif failed:
            out[dim] = "needs_attention"
        elif c["assessed"]:
            out[dim] = "ok" if c["assessed"] == c["applicable"] else "partial"
        elif recs and all(display_status(r) == "not_applicable" for r in recs):
            out[dim] = "not_applicable"
        else:
            out[dim] = "not_assessed"
    return out


def _brief(rec: dict) -> dict:
    return {"check_id": rec["check_id"], "dimension": rec["dimension"], "title": rec["title"],
            "severity": rec["severity"], "status": display_status(rec)}


def compare(previous: dict, current: dict) -> dict:
    """The comparison of two valid reports of the same repository (raises ValueError otherwise)."""
    if previous["repository"] != current["repository"]:
        raise ValueError(f"different repositories: {previous['repository']!r} and {current['repository']!r}")
    old = {r["check_id"]: r for r in previous["checks"]}
    new = {r["check_id"]: r for r in current["checks"]}
    result: dict[str, Any] = {
        "schema": 1,
        "repository": current["repository"],
        "previous": {"commit": previous["commit"], "date": previous["date"]},
        "current": {"commit": current["commit"], "date": current["date"]},
        "new": [], "fixed": [], "unchanged": [], "other_changes": [],
        "only_in_previous": [], "only_in_current": [],
    }
    for cid in sorted(set(old) | set(new)):
        a, b = old.get(cid), new.get(cid)
        if a is None:
            result["only_in_current"].append(_brief(b))
            continue
        if b is None:
            result["only_in_previous"].append(_brief(a))
            continue
        entry = dict(_brief(b), before=display_status(a), after=display_status(b))
        del entry["status"]
        if a["status"] == "failed" and b["status"] == "failed":
            result["unchanged"].append(entry)
        elif b["status"] == "failed":
            result["new"].append(entry)
        elif a["status"] == "failed" and b["status"] == "ok":
            result["fixed"].append(entry)
        elif display_status(a) != display_status(b):
            result["other_changes"].append(entry)
    result["coverage"] = {"before": coverage(previous), "after": coverage(current)}
    la, lb = levels(previous), levels(current)
    result["levels"] = {d: {"before": la[d], "after": lb[d], "changed": la[d] != lb[d]} for d in DIMENSIONS}
    return result


# --- rendering --------------------------------------------------------------------------------------------

TEXT = {
    "en": {
        "title": "App review", "repository": "Repository", "commit": "Commit", "date": "Date",
        "skill_version": "hga version", "schema": "Report format", "overview": "Dimensions",
        "findings": "Checks", "filter_dimension": "Dimension", "filter_status": "Status",
        "filter_evidence": "Evidence type", "all": "All", "shown": "{n} of {m} shown", "none": "No checks match.",
        "summary": "Finding", "evidence": "Evidence", "reason": "Why not assessed", "fix": "Suggested fix",
        "fix_prompt": "Fix prompt", "copy": "Copy fix prompt", "copied": "Copied", "copy_failed": "Select and copy",
        "tool": "Tool", "confidence": "Confidence", "severity": "Severity", "line": "line", "exit_code": "exit code",
        "retrieved": "retrieved", "no_evidence": "No evidence recorded.",
        "comparison": "Changes since the previous report", "since": "Previous report: {commit} · {date}",
        "new": "New findings", "fixed": "Fixed", "unchanged": "Unchanged findings", "other_changes": "Other status changes",
        "only_in_previous": "Only in the previous report", "only_in_current": "New checks", "level_change": "was {before}",
        "no_score": "Each dimension has a level from its checks; there is no overall score.",
        "prompt_intro": "Fix this finding from an app review of {repo} at commit {commit}.",
        "dimensions": {
            "architecture": "Architecture", "security": "Security", "functionality": "Functionality",
            "hidden_functions": "Hidden functions", "competitors": "Competitors", "performance": "Performance",
            "reliability": "Reliability", "privacy": "Privacy", "support": "Support", "hidden_costs": "Hidden costs",
            "exit": "Exit",
        },
        "coverage": "Assessed / applicable",
        "levels": {"partial": "Partially assessed", "not_applicable": "Not applicable",
                   "critical": "Critical", "needs_attention": "Needs attention", "ok": "OK", "not_assessed": "Not assessed"},
        "statuses": {"not_applicable": "Not applicable", "failed": "Failed", "not_assessed": "Not assessed", "informational": "Informational", "ok": "OK"},
        "evidence_types": {"code": "Code", "hosting_metadata": "Hosting metadata", "run": "Run", "web": "Web"},
        "severities": {"critical": "critical", "high": "high", "medium": "medium", "low": "low", "info": "info"},
        "confidences": {"high": "high", "medium": "medium", "low": "low"},
    },
    "hu": {
        "title": "Alkalmazás-review", "repository": "Repó", "commit": "Commit", "date": "Dátum",
        "skill_version": "hga-verzió", "schema": "Riportformátum", "overview": "Dimenziók",
        "findings": "Ellenőrzések", "filter_dimension": "Dimenzió", "filter_status": "Állapot",
        "filter_evidence": "Bizonyítéktípus", "all": "Mind", "shown": "Látszik: {n} / {m}",
        "none": "Nincs a szűrőnek megfelelő ellenőrzés.",
        "summary": "Megállapítás", "evidence": "Bizonyíték", "reason": "Miért nem felmért", "fix": "Javítási javaslat",
        "fix_prompt": "Javítási prompt", "copy": "Javítási prompt másolása", "copied": "Másolva",
        "copy_failed": "Jelöld ki és másold", "tool": "Eszköz", "confidence": "Megbízhatóság", "severity": "Súlyosság",
        "line": "sor", "exit_code": "kilépési kód", "retrieved": "lekérve", "no_evidence": "Nincs rögzített bizonyíték.",
        "comparison": "Változások az előző riport óta", "since": "Előző riport: {commit} · {date}",
        "new": "Új megállapítások", "fixed": "Javítva", "unchanged": "Változatlan megállapítások",
        "other_changes": "Egyéb állapotváltozás", "only_in_previous": "Csak az előző riportban",
        "only_in_current": "Új ellenőrzések", "level_change": "korábban: {before}",
        "no_score": "Minden dimenzió szintje az ellenőrzéseiből adódik; összpontszám nincs.",
        "prompt_intro": "Javítsd ki ezt a megállapítást a(z) {repo} alkalmazás-review-jából ({commit} commit).",
        "dimensions": {
            "architecture": "Architektúra", "security": "Biztonság", "functionality": "Funkcionalitás",
            "hidden_functions": "Bújtatott funkciók", "competitors": "Versenytársak", "performance": "Sebesség",
            "reliability": "Megbízhatóság", "privacy": "Adatvédelem", "support": "Support és élőség",
            "hidden_costs": "Rejtett költségek", "exit": "Kilépés",
        },
        "coverage": "Felmért / alkalmazható",
        "levels": {"partial": "Részben felmért", "not_applicable": "Nem alkalmazható",
                   "critical": "Kritikus", "needs_attention": "Figyelmet kér", "ok": "Rendben", "not_assessed": "Nem felmért"},
        "statuses": {"not_applicable": "Nem alkalmazható", "failed": "Hibás", "not_assessed": "Nem felmért", "informational": "Tájékoztató", "ok": "Rendben"},
        "evidence_types": {"code": "Kód", "hosting_metadata": "Tárhely-metaadat", "run": "Futtatás", "web": "Web"},
        "severities": {"critical": "kritikus", "high": "magas", "medium": "közepes", "low": "alacsony", "info": "info"},
        "confidences": {"high": "magas", "medium": "közepes", "low": "alacsony"},
    },
}


def ui_text(language: str) -> dict:
    return TEXT.get(language.split("-")[0].lower(), TEXT["en"])


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def fix_prompt(report: dict, rec: dict, t: dict) -> str:
    if rec.get("fix_prompt"):
        return rec["fix_prompt"]
    lines = [t["prompt_intro"].format(repo=report["repository"], commit=report["commit"][:12]), "",
             f"{rec['check_id']}: {rec['title']}"]
    if rec.get("summary"):
        lines.append(rec["summary"])
    lines += ["", f"{t['fix']}: {rec['fix']}"]
    if rec.get("evidence"):
        lines += ["", f"{t['evidence']}:"] + [f"- {evidence_text(e, t)}" for e in rec["evidence"]]
    return "\n".join(lines)


def evidence_text(e: dict, t: dict) -> str:
    if e["kind"] == "file":
        span = f"{e['line']}" + (f"-{e['end_line']}" if e.get("end_line") else "")
        return f"{e['path']}:{span}"
    if e["kind"] == "command":
        return f"{e['command']} ({t['exit_code']} {e['exit_code']}, {e['duration_s']:g} s)"
    return f"{e['url']} ({t['retrieved']} {e['retrieved']})"


def render_evidence(e: dict, t: dict) -> str:
    # URLs are shown as text, never as links: the page loads and links nothing.
    head = f"<code>{esc(evidence_text(e, t))}</code>"
    extra = e.get("excerpt") or e.get("output") or e.get("note")
    return f"<li>{head}" + (f"<pre>{esc(extra)}</pre>" if extra else "") + "</li>"


def _sort_key(rec: dict) -> tuple:
    return (DIMENSIONS.index(rec["dimension"]), STATUSES.index(display_status(rec)),
            SEVERITIES.index(rec["severity"]), rec["check_id"])


def render_finding(report: dict, rec: dict, n: int, t: dict) -> str:
    dim, status, ev = rec["dimension"], display_status(rec), rec["evidence_type"]
    parts = [
        f'<details class="finding" data-dimension="{esc(dim)}" data-status="{esc(status)}" data-evidence="{esc(ev)}">',
        f'<summary><span class="badge st-{esc(status)}">{esc(t["statuses"][status])}</span> '
        f'<span class="title">{esc(rec["title"])}</span> '
        f'<span class="meta">{esc(t["dimensions"][dim])} · {esc(t["evidence_types"][ev])} · '
        f'{esc(t["severity"])}: {esc(t["severities"][rec["severity"]])}</span></summary>',
        '<div class="body">',
        f'<p class="cid"><code>{esc(rec["check_id"])}</code> · {esc(t["confidence"])}: '
        f'{esc(t["confidences"][rec["confidence"]])}'
        + (f' · {esc(t["tool"])}: {esc(rec["tool"])}' + (f' {esc(rec["tool_version"])}' if rec.get("tool_version") else "")
           if rec.get("tool") else "") + "</p>",
    ]
    if rec.get("summary"):
        parts.append(f'<h4>{esc(t["summary"])}</h4><p>{esc(rec["summary"])}</p>')
    if rec.get("reason"):
        parts.append(f'<h4>{esc(t["reason"])}</h4><p>{esc(rec["reason"])}</p>')
    parts.append(f'<h4>{esc(t["evidence"])}</h4>')
    parts.append("<ul class=\"evidence\">" + "".join(render_evidence(e, t) for e in rec["evidence"]) + "</ul>"
                 if rec["evidence"] else f'<p class="muted">{esc(t["no_evidence"])}</p>')
    if rec.get("fix"):
        parts.append(f'<h4>{esc(t["fix"])}</h4><p>{esc(rec["fix"])}</p>')
    if status == "failed":
        parts.append(
            f'<h4>{esc(t["fix_prompt"])}</h4><pre class="prompt" id="prompt-{n}">{esc(fix_prompt(report, rec, t))}</pre>'
            f'<button type="button" class="copy" data-target="prompt-{n}">{esc(t["copy"])}</button>'
        )
    parts.append("</div></details>")
    return "".join(parts)


def _select(sel_id: str, label: str, values: tuple, names: dict, t: dict) -> str:
    opts = f'<option value="">{esc(t["all"])}</option>' + "".join(
        f'<option value="{esc(v)}">{esc(names[v])}</option>' for v in values)
    return f'<label>{esc(label)} <select id="{sel_id}" data-filter="{sel_id[2:]}">{opts}</select></label>'


def render_comparison(cmp: dict, t: dict) -> str:
    parts = [f'<section class="comparison"><h2>{esc(t["comparison"])}</h2>',
             f'<p class="muted">{esc(t["since"].format(commit=cmp["previous"]["commit"][:12], date=cmp["previous"]["date"]))}</p>']
    for key in ("new", "fixed", "unchanged", "other_changes", "only_in_current", "only_in_previous"):
        items = cmp[key]
        parts.append(f'<h3 class="cmp-{key}">{esc(t[key])} ({len(items)})</h3>')
        if items:
            rows = []
            for it in items:
                change = (f' · {esc(t["statuses"][it["before"]])} → {esc(t["statuses"][it["after"]])}'
                          if "before" in it else f' · {esc(t["statuses"][it["status"]])}')
                rows.append(f'<li><code>{esc(it["check_id"])}</code> {esc(it["title"])} '
                            f'<span class="muted">({esc(t["dimensions"][it["dimension"]])}{change})</span></li>')
            parts.append("<ul>" + "".join(rows) + "</ul>")
    parts.append("</section>")
    return "".join(parts)


def render(report: dict, previous: Optional[dict] = None) -> str:
    t = ui_text(report["language"])
    lv = levels(report)
    cmp = compare(previous, report) if previous is not None else None
    css = (ASSETS / "report.css").read_text(encoding="utf-8")
    js = (ASSETS / "report.js").read_text(encoding="utf-8")
    labels = {"shown": t["shown"], "none": t["none"], "copied": t["copied"], "copy": t["copy"],
              "copy_failed": t["copy_failed"]}
    current = coverage(report)
    cards = []
    for dim in DIMENSIONS:
        recs = [r for r in report["checks"] if r["dimension"] == dim]
        counts = " · ".join(f'{esc(t["statuses"][s])}: {sum(1 for r in recs if display_status(r) == s)}'
                            for s in STATUSES if any(display_status(r) == s for r in recs))
        was = ""
        if cmp and cmp["levels"][dim]["changed"]:
            was = f'<span class="was">{esc(t["level_change"].format(before=t["levels"][cmp["levels"][dim]["before"]]))}</span>'
        if cmp and cmp["coverage"]["before"][dim] != current[dim]:
            was += f' · {esc(t["level_change"].format(before=fraction(cmp["coverage"]["before"][dim])))}'
        cards.append(
            f'<button type="button" class="dim lv-{lv[dim]}" data-dimension="{dim}">'
            f'<span class="dname">{esc(t["dimensions"][dim])}</span>'
            f'<span class="level">{esc(t["levels"][lv[dim]])}</span>{was}'
            f'<span class="counts">{esc(t["coverage"])}: {fraction(current[dim])}</span>'
            f'<span class="counts">{counts}</span></button>'
        )
    findings = [render_finding(report, rec, n, t) for n, rec in enumerate(sorted(report["checks"], key=_sort_key))]
    head = (
        f'<dl class="header"><dt>{esc(t["repository"])}</dt><dd>{esc(report["repository"])}</dd>'
        f'<dt>{esc(t["commit"])}</dt><dd><code>{esc(report["commit"])}</code></dd>'
        f'<dt>{esc(t["date"])}</dt><dd>{esc(report["date"])}</dd>'
        f'<dt>{esc(t["skill_version"])}</dt><dd>{esc(report["skill_version"])}</dd>'
        f'<dt>{esc(t["schema"])}</dt><dd>{esc(report["schema"])}</dd></dl>'
    )
    filters = (
        '<div class="filters">'
        + _select("f-dimension", t["filter_dimension"], DIMENSIONS, t["dimensions"], t)
        + _select("f-status", t["filter_status"], STATUSES, t["statuses"], t)
        + _select("f-evidence", t["filter_evidence"], EVIDENCE_TYPES, t["evidence_types"], t)
        + '<span id="shown" class="muted" aria-live="polite"></span></div>'
    )
    # The labels go into a data attribute, escaped like every other value; the script reads them with JSON.parse.
    return "\n".join([
        "<!DOCTYPE html>",
        f'<html lang="{esc(report["language"])}">',
        "<head>",
        '<meta charset="utf-8">',
        # Defense in depth: even if something slipped through, the page may load nothing from anywhere.
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; "
        "script-src 'unsafe-inline'; img-src 'none'; connect-src 'none'; form-action 'none'; base-uri 'none'\">",
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f'<title>{esc(t["title"])} · {esc(report["repository"])} · {esc(report["commit"][:12])}</title>',
        f"<style>\n{css}</style>",
        "</head>",
        f'<body data-labels="{esc(json.dumps(labels, ensure_ascii=False, sort_keys=True))}">',
        f'<header><h1>{esc(t["title"])} · {esc(report["repository"])}</h1>{head}</header>',
        "<main>",
        '<p class="muted">' + ("A bizonyítékok eredete offline nem igazolt." if report["language"] == "hu"
                               else "Offline report. Evidence provenance is unverified.") + "</p>",
        f'<section><h2>{esc(t["overview"])}</h2><p class="muted">{esc(t["no_score"])}</p>'
        f'<div class="dims">{"".join(cards)}</div></section>',
        render_comparison(cmp, t) if cmp else "",
        f'<section><h2>{esc(t["findings"])}</h2>{filters}<div id="findings">{"".join(findings)}</div>'
        f'<p id="empty" class="muted" hidden>{esc(t["none"])}</p></section>',
        "</main>",
        f"<script>\n{js}</script>",
        "</body>",
        "</html>",
        "",
    ])


# --- command line -----------------------------------------------------------------------------------------

def _print_levels_text(lv: dict, counts: dict, t: dict) -> None:
    width = max(map(len, DIMENSIONS))
    for dim in DIMENSIONS:
        print(f"{dim.ljust(width)}  {lv[dim]} · {t['levels'][lv[dim]]} · {t['coverage']}: {fraction(counts[dim])}")


def _print_compare_text(cmp: dict) -> None:
    print(f"{cmp['repository']}: {cmp['previous']['commit'][:12]} ({cmp['previous']['date']})"
          f" -> {cmp['current']['commit'][:12]} ({cmp['current']['date']})")
    for key in ("new", "fixed", "unchanged", "other_changes", "only_in_current", "only_in_previous"):
        print(f"{key}: {len(cmp[key])}")
        for it in cmp[key]:
            change = f"{it['before']} -> {it['after']}" if "before" in it else it["status"]
            print(f"  {it['check_id']} ({it['dimension']}, {change})")
    for dim, ch in cmp["levels"].items():
        a, b = (fraction(cmp["coverage"][side][dim]) for side in ("before", "after"))
        if a != b:
            print(f"coverage {dim}: {a} -> {b}")
        if ch["changed"]:
            print(f"level {dim}: {ch['before']} -> {ch['after']}")


def main(argv: Optional[list[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="app_review.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", metavar="{validate,levels,compare,render}")
    sub.required = True
    p = sub.add_parser("validate", help="check a report against the schema and the rules")
    p.add_argument("report")
    p.add_argument("--json", action="store_true", help="print the errors as JSON")
    p = sub.add_parser("levels", help="print each dimension's level")
    p.add_argument("report")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("compare", help="compare a report with an earlier one of the same repository")
    p.add_argument("previous")
    p.add_argument("current")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("render", help="write the self-contained HTML report")
    p.add_argument("report")
    p.add_argument("--previous", help="an earlier report of the same repository, to show the changes")
    p.add_argument("-o", "--output", help="the HTML file to write (default: standard output)")
    a = ap.parse_args(argv)

    try:
        if a.cmd == "validate":
            report = load_json(a.report)
            errs = validate(report)
            if a.json:
                print(json.dumps({"file": a.report, "valid": not errs, "provenance": "unverified", "errors": errs}, ensure_ascii=False, indent=2))
            else:
                for e in errs:
                    print(f"error: {format_error(a.report, e)}")
                n = len(report.get("checks", [])) if isinstance(report, dict) and isinstance(report.get("checks"), list) else 0
                print(f"{a.report}: {n} check(s) · {len(errs)} error(s) · provenance unverified")
            return 1 if errs else 0
        if a.cmd == "levels":
            report = load_report(a.report)
            lv = levels(report)
            if a.json:
                print(json.dumps({"schema": 1, "levels": lv, "coverage": coverage(report)}, indent=2))
            else:
                _print_levels_text(lv, coverage(report), ui_text(report["language"]))
            return 0
        if a.cmd == "compare":
            cmp = compare(load_report(a.previous), load_report(a.current))
            if a.json:
                print(json.dumps(cmp, ensure_ascii=False, indent=2))
            else:
                _print_compare_text(cmp)
            return 0
        if a.cmd == "render":
            prev = None
            if a.previous:
                prev = load_report(a.previous)
            page = render(load_report(a.report), prev)
            if a.output:
                out = Path(a.output)
                try:
                    out.parent.mkdir(parents=True, exist_ok=True)
                    # open(), not Path.write_text: its `newline` needs Python 3.10, the floor is 3.9.
                    with open(out, "w", encoding="utf-8", newline="\n") as fh:
                        fh.write(page)
                except OSError as e:
                    raise UsageError(f"cannot write {a.output}: {e.strerror or e}") from None
                print(f"wrote {a.output}")
            else:
                sys.stdout.write(page)
            return 0
    except InvalidReport as e:
        for err in e.errors:
            print(f"error: {format_error(e.path, err)}", file=sys.stderr)
        print(f"{e.path}: invalid report ({len(e.errors)} error(s)); run `validate` for details", file=sys.stderr)
        return 1
    except UsageError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except ValueError as e:  # compare: different repositories
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
