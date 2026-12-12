import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { project, encode, decode, checks, questions } from "./public/disclosure.mjs";
const report = {
  schema: 1,
  skill_version: "1.5.0",
  date: "2026-12-10",
  repository: "private/repo",
  commit: "a1ce7da",
  checks: [
    {
      check_id: "functionality.tests_pass",
      status: "ok",
      evidence: [{ kind: "command", exit_code: 0, output: "private output" }],
    },
    {
      check_id: "reliability.error_handling",
      status: "failed",
      summary: "private findings",
      evidence: [{ kind: "file", path: "private/path" }],
    },
    { check_id: "future.check", status: "ok", fix: "private instructions" },
  ],
};
test("real HGA example uses supported check IDs", () => {
  const base = new URL("../plugins/hga/skills/app-review/assets/", import.meta.url);
  const read = (path) => JSON.parse(readFileSync(new URL(path, base), "utf8"));
  const ids = read("checks.json").checks.map((c) => c.check_id);
  assert.ok(checks.every(([id]) => ids.includes(id)));
  const data = project(read("example-report.json"), "Example", "1.0");
  assert.deepEqual(decode(encode(data)), data);
});
test("only allowlisted data leaves the file, with unknowns preserved", () => {
  const data = project(report, "Árvíz", "2.0", [1, 2, 3, 4, 0]);
  assert.deepEqual(data, [1, "Árvíz", "2.0", "2026-12-10", "1.5.0", "???????+-???", [1, 2, 3, 4, 0]]);
  assert.deepEqual(decode(encode(data)), data);
  assert.doesNotMatch(encode(data), /private|a1ce7da/);
  assert.equal(questions.length, 5);
});
test("reject unsupported, duplicate, malformed and empty inputs", () => {
  for (const changes of [
    { schema: 2 },
    { date: "2026-02-31" },
    { checks: [] },
    { checks: [null] },
    { checks: report.checks.concat(report.checks) },
    { checks: [{ check_id: "exit.data_export", status: "maybe" }] },
  ])
    assert.throws(() => project({ ...report, ...changes }, "Demo", "1"));
});
test("malformed public links fail closed", () => {
  const d = project(report, "Demo", "1");
  for (const hash of ["#r/%", "#r/[]", "#r/" + "a".repeat(2401), "#other"]) assert.throws(() => decode(hash));
  for (const [k, v] of [
    [0, 2],
    [1, "<script>"],
    [2, "private/path"],
    [3, "invalid"],
    [4, []],
    [5, "+"],
    [6, [9, 0, 0, 0, 0]],
    [7, "extra"],
  ]) {
    const data = d.slice();
    data[k] = v;
    assert.throws(() => decode("#r/" + encodeURIComponent(JSON.stringify(data))));
  }
});
test("a file reference alone cannot substantiate a successful test run", () => {
  const row = { ...report.checks[0], evidence: [{ kind: "file", path: "missing", line: 99999 }] };
  const data = project({ ...report, checks: [row] }, "Demo", "1");
  assert.equal(data[5], "?".repeat(checks.length));
  row.evidence = [{ kind: "command", exit_code: 1 }];
  assert.equal(project({ ...report, checks: [row] }, "Demo", "1")[5], data[5]);
});
