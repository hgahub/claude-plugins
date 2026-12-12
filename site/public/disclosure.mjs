// Positional wire contract v1. Changing the meaning or order requires a new version.
export const topics = [
  [
    "Data & marketing",
    [
      [
        "privacy.telemetry_opt_in",
        "Telemetry",
        "No telemetry or opt-in only",
        "Possible default or undocumented telemetry",
      ],
      [
        "hidden_functions.tracking_sdk",
        "Tracking libraries",
        "No matching SDK detected",
        "A tracking library was flagged",
      ],
      [
        "privacy.personal_data_in_logs",
        "Personal data in logs",
        "No matching log use reported",
        "Possible personal data in logs",
      ],
    ],
    "Source checks cannot establish what a running build sends. A library may be present but inactive.",
  ],
  [
    "Hidden behavior",
    [
      [
        "hidden_functions.outbound_endpoints",
        "Network destinations",
        "No unexplained hosts reported",
        "Unexplained destination flagged",
      ],
      [
        "hidden_functions.undocumented_switches",
        "Undocumented switches",
        "No hidden switch reported",
        "Undocumented switch flagged",
      ],
    ],
    "A source review cannot rule out remote changes or behavior in a different build.",
  ],
  [
    "Data exposure",
    [
      [
        "privacy.personal_data_files",
        "Personal data files",
        "No matching files reported",
        "Potential personal data found",
      ],
      [
        "security.sensitive_files_tracked",
        "Sensitive files",
        "No matching files reported",
        "Sensitive files flagged",
      ],
    ],
    "Actual data leaks are unknown. These checks cover files in the repository, not live traffic or server access.",
  ],
  [
    "Stability & reliability",
    [
      ["functionality.tests_pass", "Test run", "Reported passing", "Test run failed"],
      [
        "reliability.error_handling",
        "Error handling",
        "No unhandled error flagged",
        "Error handling gap reported",
      ],
      ["reliability.ci_configured", "Continuous integration", "Configuration found", "Configuration missing"],
    ],
    "Crash frequency, uptime and performance on your device are unknown.",
  ],
  [
    "Leaving the app",
    [
      ["exit.data_export", "Access to your data", "Export or open files reported", "No open export reported"],
      ["exit.vendor_lock_in", "Vendor dependence", "No tight coupling reported", "Vendor coupling flagged"],
    ],
    "Export does not guarantee deletion. Uninstalling an app may leave account data on a server.",
  ],
];
export const questions = [
  [
    "Marketing data",
    "None",
    "Device identifiers",
    "Usage events",
    "Contact details",
    "Multiple categories",
    "Other",
  ],
  [
    "Recipients of marketing data",
    "None",
    "Developer only",
    "Analytics providers",
    "Advertising partners",
    "Multiple parties",
  ],
  [
    "Retention",
    "Device only",
    "Up to 30 days",
    "Up to one year",
    "Until deletion",
    "Indefinite",
    "Varies by category",
  ],
  ["Account deletion", "No account", "In the app", "On the web", "Contact support", "Unavailable"],
  [
    "After uninstall",
    "Local data removed",
    "Files remain",
    "Cloud data remains",
    "Local and cloud data remain",
  ],
];
export const checks = topics.flatMap((t) => t[1]);
const invalid = () => {
  throw new Error("Invalid disclosure");
};
function validate(data) {
  if (!Array.isArray(data) || data.length !== 7 || data[0] !== 1) invalid();
  const [, name, version, date, hga, results, statements] = data;
  if (![name, version, date, hga, results].every((v) => typeof v === "string")) invalid();
  if (
    !/^[\p{L}\p{M}\p{N} ._+()&’-]{1,60}$/u.test(name) ||
    !name.trim() ||
    !/^[a-zA-Z0-9._+-]{1,24}$/.test(version) ||
    !/^\d{1,4}\.\d{1,4}\.\d{1,4}$/.test(hga) ||
    !/^\d{4}-\d{2}-\d{2}$/.test(date) ||
    !Number.isFinite(Date.parse(date)) ||
    new Date(date).toISOString().slice(0, 10) !== date ||
    date > new Date(Date.now() + 86400000).toISOString().slice(0, 10) ||
    results.length !== checks.length ||
    !/^[?+-]+$/.test(results) ||
    !Array.isArray(statements) ||
    statements.length !== questions.length ||
    statements.some((v, i) => !Number.isInteger(v) || v < 0 || v >= questions[i].length)
  )
    invalid();
  return data;
}
export function project(report, name, version, statements = questions.map(() => 0)) {
  if (
    report?.schema !== 1 ||
    typeof report.date !== "string" ||
    !Array.isArray(report.checks) ||
    report.checks.length > 500 ||
    !report.checks.length
  )
    invalid();
  const byID = new Map();
  for (const row of report.checks) {
    if (
      typeof row?.check_id !== "string" ||
      byID.has(row.check_id) ||
      !["ok", "failed", "not_assessed", "informational"].includes(row.status)
    )
      invalid();
    const evidence = Array.isArray(row.evidence) ? row.evidence : [];
    const supported =
      row.check_id === "functionality.tests_pass"
        ? evidence.some(
            (e) =>
              e?.kind === "command" &&
              Number.isInteger(e.exit_code) &&
              (row.status !== "ok" || e.exit_code === 0),
          )
        : evidence.some((e) => e?.kind === "file" || e?.kind === "command");
    byID.set(row.check_id, supported ? row.status : "not_assessed");
  }
  if (!checks.some(([id]) => byID.has(id))) invalid();
  const values = checks
    .map(([id]) => {
      const s = byID.get(id);
      return s === "ok" ? "+" : s === "failed" ? "-" : "?";
    })
    .join("");
  return validate([1, name, version, report.date.slice(0, 10), report.skill_version, values, statements]);
}
export function encode(data) {
  return "#r/" + encodeURIComponent(JSON.stringify(validate(data)));
}
export function decode(hash) {
  if (!hash.startsWith("#r/") || hash.length > 2400) invalid();
  return validate(JSON.parse(decodeURIComponent(hash.slice(3))));
}
