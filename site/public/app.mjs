import { topics, questions, checks, project, encode, decode } from "./disclosure.mjs";

const $ = (id) => document.getElementById(id);
function add(parent, tag, text, cls = "") {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  parent.append(node);
  return node;
}
const selects = questions.map(([question, ...choices]) => {
  const select = add(add($("questions"), "label", question), "select", "");
  for (const answer of ["Unknown", ...choices]) add(select, "option", answer);
  return select;
});
let draft;
function display(data, kind) {
  const [, name, version, date, hga, results, statements] = data;
  $("kind").textContent = kind;
  $("appName").textContent = name;
  $("meta").textContent = "Version " + version + " · Reviewed " + date + " · HGA " + hga;
  $("statements").replaceChildren();
  questions.forEach(([q, ...answers], i) => {
    add(add($("statements"), "div", q, "row"), "em", answers[statements[i] - 1] ?? "Unknown");
  });
  $("scope").textContent =
    results.replaceAll("?", "").length +
    " of " +
    checks.length +
    " selected checks have results. Expand a topic to see its limits.";
  $("topics").replaceChildren();
  let i = 0;
  for (const [label, rows, limit] of topics) {
    const details = add($("topics"), "details", "");
    details.open = true;
    add(details, "summary", label);
    for (const [id, title, pass, fail] of rows) {
      const row = add(details, "div", "", "row");
      add(add(row, "span", title), "small", id);
      const value = results[i++];
      if (value === "+") add(row, "em", pass, "pass");
      else if (value === "-") add(row, "em", fail, "fail");
      else add(row, "em", "Unknown");
    }
    add(details, "p", limit);
  }
  $("approval").hidden = kind !== "Private preview";
  $("agree").checked = false;
  $("copy").disabled = true;
  $("feedback").textContent = $("url").value = "";
  $("url").hidden = true;
}
function route() {
  const hash = location.hash;
  let page = "invalid";
  try {
    if (!hash || hash === "#home") page = "home";
    else if (hash === "#share" || hash === "#method") page = hash.slice(1);
    else {
      if (hash === "#example")
        display(
          [1, "Tiny App", "demo", "2026-12-12", "1.5.0", "+?++++++--++", [0, 0, 1, 1, 2]],
          "Example · local task list",
        );
      else if (hash === "#preview" && draft) display(draft, "Private preview");
      else display(decode(hash), "Shared review");
      page = "reader";
    }
  } catch {
    page = "invalid";
  }
  for (const section of document.querySelectorAll("main > section")) section.hidden = section.id !== page;
  $("main").focus({ preventScroll: true });
  window.scrollTo(0, 0);
}
$("builder").oninput = () => {
  draft = undefined;
};
$("builder").onsubmit = async (event) => {
  event.preventDefault();
  $("error").textContent = "";
  const file = $("file").files[0];
  if (!file || file.size > 5000000) {
    $("error").textContent = "Select an HGA JSON file up to 5 MB.";
    return;
  }
  try {
    const report = JSON.parse(await file.text());
    if (file !== $("file").files[0] || location.hash !== "#share") return;
    draft = project(
      report,
      $("name").value.trim(),
      $("version").value.trim(),
      selects.map((s) => s.selectedIndex),
    );
    location.hash = "preview";
  } catch {
    $("error").textContent =
      "Check the schema 1 HGA JSON, public app name and version. Use letters, numbers, dots or dashes for the version.";
  }
};
$("agree").onchange = () => {
  $("copy").disabled = !$("agree").checked;
  $("url").hidden = true;
  $("feedback").textContent = "";
};
$("copy").onclick = async () => {
  if (!$("agree").checked || location.hash !== "#preview" || !draft) return;
  const url = location.origin + "/" + encode(draft);
  $("url").value = url;
  $("url").hidden = false;
  try {
    await navigator.clipboard.writeText(url);
    $("feedback").textContent = "Copied. Anyone with this link can read the disclosure.";
  } catch {
    $("url").select();
    $("feedback").textContent = "Copy the selected link to share your disclosure.";
  }
};
window.addEventListener("hashchange", route);
route();
