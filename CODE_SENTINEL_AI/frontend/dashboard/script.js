"use strict";
// CODE SENTINEL AI dashboard. All text is inserted with textContent (never innerHTML) to prevent XSS.

const SEVERITIES = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"];
const SEV_COLOR = { CRITICAL: "var(--critical)", HIGH: "var(--high)", MEDIUM: "var(--medium)", LOW: "var(--low)", INFO: "var(--info)" };
const main = document.getElementById("main");
let lastResult = null;   // result of the most recent upload/paste

function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v === true) e.setAttribute(k, "");
    else if (v !== false && v != null) e.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) e.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return e;
}
const sevBadge = (s) => el("span", { class: "sev " + s }, s);

async function api(path, opts) {
  let res;
  try { res = await fetch(path, opts); } catch (e) { throw new Error("Cannot reach the server. Is it still running?"); }
  if (!res.ok) {
    let msg = "Request failed (" + res.status + ")";
    try { const j = await res.json(); if (j.detail) msg = typeof j.detail === "string" ? j.detail : "Invalid request."; } catch (_) {}
    throw new Error(msg);
  }
  return res.json();
}
const notice = (kind, ...kids) => el("div", { class: "notice " + (kind || "") }, ...kids);
const pageHead = (title, sub) => el("div", { class: "page-head" }, el("h1", {}, title), sub ? el("p", {}, sub) : null);
const when = (s) => (s || "").replace("T", " ").replace("Z", " UTC");

function sortable(rows, key, dir) {
  return [...rows].sort((a, b) => {
    const x = a[key], y = b[key];
    if (x == null && y == null) return 0;
    if (x == null) return 1; if (y == null) return -1;
    const c = typeof x === "number" ? x - y : String(x).localeCompare(String(y));
    return dir === "asc" ? c : -c;
  });
}

function table(columns, rows, { onRow, empty, sort } = {}) {
  const state = { key: sort ? sort.key : null, dir: sort ? sort.dir : "asc" };
  const body = el("tbody");
  const head = el("tr");
  function draw() {
    body.replaceChildren();
    const data = state.key ? sortable(rows, state.key, state.dir) : rows;
    if (!data.length) body.append(el("tr", {}, el("td", { class: "empty", colspan: columns.length }, empty || "Nothing to show yet.")));
    for (const r of data) {
      const tr = el("tr", onRow ? { class: "clickable", tabindex: "0", onclick: () => onRow(r),
        onkeydown: (e) => { if (e.key === "Enter") onRow(r); } } : {});
      for (const c of columns) tr.append(el("td", {}, c.render ? c.render(r) : r[c.key]));
      body.append(tr);
    }
  }
  for (const c of columns) {
    const th = el("th", c.key && c.sort !== false ? { class: "sortable", onclick: () => {
      state.dir = state.key === c.key && state.dir === "asc" ? "desc" : "asc"; state.key = c.key; draw(); } } : {}, c.label);
    head.append(th);
  }
  draw();
  return el("div", { class: "table-wrap" }, el("table", {}, el("thead", {}, head), body));
}

// ---------- views ----------
async function viewOverview() {
  const [stats, findings, reviews] = await Promise.all([api("/api/stats"), api("/api/findings"), api("/api/reviews?limit=8")]);
  const cards = [
    ["files_reviewed", "Files reviewed", ""], ["total_bugs", "Bugs detected", ""], ["critical", "Critical vulnerabilities", "critical"],
    ["high", "High-severity issues", "high"], ["fixed", "Fixed issues", "fixed"], ["unresolved", "Unresolved issues", "unresolved"]];
  const counts = Object.fromEntries(SEVERITIES.map((s) => [s, findings.filter((f) => f.severity === s).length]));
  const max = Math.max(1, ...Object.values(counts));
  return [
    pageHead("Overview", "Everything below is read from your stored reviews."),
    el("div", { class: "stats" }, cards.map(([k, label, cls]) => el("div", { class: "stat " + cls }, el("div", { class: "n" }, stats[k]), el("div", { class: "l" }, label)))),
    el("div", { class: "two" },
      el("div", { class: "card" }, el("h2", {}, "Issues by severity"),
        stats.total_bugs === 0 ? el("p", { class: "muted" }, "No issues yet. Upload code to start a review.") :
        el("div", { class: "bars" }, SEVERITIES.map((s) => el("div", { class: "bar-row" }, el("span", {}, s.charAt(0) + s.slice(1).toLowerCase()),
          el("div", { class: "bar" }, el("i", { style: "width:" + (counts[s] / max * 100) + "%;background:" + SEV_COLOR[s] })), el("span", {}, counts[s]))))),
      el("div", { class: "card" }, el("h2", {}, "Recent reviews"),
        table([{ label: "File", key: "file_name" }, { label: "Issues", key: "finding_count" }, { label: "When", key: "created_at", render: (r) => when(r.created_at) }],
          reviews, { onRow: (r) => (location.hash = "#review/" + r.id), empty: "No reviews yet." })))];
}

function viewUpload() {
  const msg = el("div");
  const fileInput = el("input", { type: "file", id: "file", accept: ".py,.c,.h,.cpp,.cc,.cxx,.hpp,.java,.js,.jsx,.mjs" });
  const code = el("textarea", { id: "code", placeholder: "Paste code here...", "aria-label": "Code to review" });
  const fname = el("input", { type: "text", id: "fname", placeholder: "example.py (the extension sets the language)" });
  const useAi = el("input", { type: "checkbox", id: "useai", checked: true });
  const btn = el("button", { class: "btn", type: "button" }, "Run review");
  const drop = el("div", { class: "drop" }, "Drop a .py, .js, .java, .c or .cpp file here, or ", fileInput);
  ["dragover", "dragenter"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => { if (e.dataTransfer.files.length) fileInput.files = e.dataTransfer.files; });

  btn.addEventListener("click", async () => {
    msg.replaceChildren();
    btn.disabled = true; btn.textContent = "Reviewing...";
    try {
      let result;
      if (fileInput.files.length) {
        const fd = new FormData(); fd.append("file", fileInput.files[0]); fd.append("use_ai", useAi.checked ? "true" : "false");
        result = await api("/api/upload", { method: "POST", body: fd });
      } else if (code.value.trim()) {
        result = await api("/api/review/paste", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code: code.value, filename: fname.value.trim() || null, use_ai: useAi.checked }) });
      } else { throw new Error("Choose a file or paste some code first."); }
      lastResult = result;
      location.hash = "#review/" + result.review_id;
    } catch (e) { msg.append(notice("error", e.message)); }
    finally { btn.disabled = false; btn.textContent = "Run review"; }
  });
  return [pageHead("Upload Code", "Upload a file or paste code. Static tools always run; AI explanations need an LLM key in Settings."),
    el("div", { class: "card" }, msg, drop,
      el("div", { class: "field" }, el("label", { for: "code" }, "Or paste code"), code),
      el("div", { class: "field" }, el("label", { for: "fname" }, "File name for pasted code"), fname),
      el("div", { class: "field" }, el("label", {}, useAi, " Use AI analysis (sends your code to the configured LLM provider)")),
      btn)];
}

async function viewReview(id) {
  if (!id) {
    const list = await api("/api/reviews?limit=1");
    if (!list.length) return [pageHead("AI Code Review", "No review selected."), notice("", "Nothing reviewed yet. ", el("a", { href: "#upload" }, "Upload code"), " to get started.")];
    id = list[0].id;
  }
  const rev = await api("/api/reviews/" + id);
  const diags = lastResult && lastResult.review_id === rev.id ? lastResult.diagnostics : [];
  const wanted = Number(new URLSearchParams(location.hash.split("?")[1] || "").get("finding")) || null;
  const detail = el("div", { class: "card detail" });
  const list = el("div", { class: "finding-list" });
  const buttons = new Map();

  function show(f) {
    buttons.forEach((b, fid) => b.classList.toggle("selected", fid === f.id));
    const fixNote = f.fix_validated === 1 ? el("span", { class: "badge good" }, "syntax checked") :
      f.fix_validated === 0 ? el("span", { class: "badge bad" }, "syntax check failed") : el("span", { class: "badge" }, "not verified");
    const markBtn = el("button", { class: "btn ghost small", type: "button", onclick: async () => {
      try { await api("/api/findings/" + f.id + "/fixed", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ fixed: !f.fixed }) });
        f.fixed = f.fixed ? 0 : 1; buttons.get(f.id).classList.toggle("done", !!f.fixed); show(f); } catch (e) { detail.prepend(notice("error", e.message)); } } },
      f.fixed ? "Mark as unresolved" : "I fixed this");
    detail.replaceChildren(
      el("div", {}, sevBadge(f.severity), " ", el("span", { class: "muted" }, rev.file_name + (f.line ? ":" + f.line : ""))),
      el("h2", {}, f.issue),
      el("dl", {},
        el("dt", {}, "Why this is a problem"), el("dd", {}, f.explanation || "No AI explanation for this finding (turn on AI analysis to get one)."),
        el("dt", {}, "Suggested fix"),
        el("dd", {}, f.suggested_fix ? [el("pre", { class: "code" }, f.suggested_fix), el("p", { class: "muted" }, fixNote, " Review and test before using it. It is never applied automatically.")] : "No fix suggested."),
        el("dt", {}, "Detected by"), el("dd", {}, [f.source || "unknown", f.rule_id ? " (" + f.rule_id + ")" : "", f.confidence != null ? " | confidence " + Math.round(f.confidence * 100) + "%" : ""]),
      ), el("p", {}, markBtn));
  }

  if (!rev.findings.length) list.append(notice("success", "No issues were reported for this file."));
  for (const f of rev.findings) {
    const b = el("button", { type: "button", class: "finding " + f.severity + (f.fixed ? " done" : ""), onclick: () => show(f) },
      sevBadge(f.severity), el("span", { class: "t" }, f.issue), el("span", { class: "m" }, f.line ? "Line " + f.line : "No specific line"));
    buttons.set(f.id, b); list.append(b);
  }
  const first = rev.findings.find((f) => f.id === wanted) || rev.findings[0];
  if (first) show(first); else detail.append(el("p", { class: "muted" }, "Select a finding to see its explanation."));

  return [pageHead("AI Code Review", rev.file_name + " | " + (rev.language || "unknown language") + " | " + when(rev.created_at)),
    rev.summary ? el("p", {}, rev.summary) : null,
    diags.length ? notice("", el("strong", {}, "Some checks did not run:"), el("ul", {}, diags.map((d) => el("li", {}, d)))) : null,
    el("p", {}, el("a", { class: "btn ghost small", href: "/api/reviews/" + rev.id + "/report?format=pdf" }, "Download PDF"), " ",
      el("a", { class: "btn ghost small", href: "/api/reviews/" + rev.id + "/report?format=json" }, "Download JSON")),
    el("div", { class: "review-grid" }, list, detail)];
}

async function viewGithub() {
  const info = await api("/api/github/repos");
  const msg = el("div");
  const input = el("input", { type: "text", id: "repo", placeholder: "owner/repository" });
  async function add() {
    msg.replaceChildren();
    try { const r = await api("/api/github/repos", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ full_name: input.value }) });
      msg.append(notice("success", r.verified ? "Connected and verified access to " + r.full_name + "." : "Added " + r.full_name + ". Set GITHUB_TOKEN to verify access and post comments."));
      setTimeout(render, 900); } catch (e) { msg.append(notice("error", e.message)); }
  }
  const url = location.origin + info.webhook_path;
  return [pageHead("GitHub Integration", "Review pull requests automatically and post inline comments."),
    el("div", { class: "card" }, el("h2", {}, "Status"), el("div", { class: "kv" },
      el("div", {}, "GitHub token"), el("div", {}, info.token_configured ? "Configured" : "Not set (GITHUB_TOKEN in .env)"),
      el("div", {}, "Webhook secret"), el("div", {}, info.webhook_secret_configured ? "Configured" : "Not set (GITHUB_WEBHOOK_SECRET in .env)"),
      el("div", {}, "Webhook URL"), el("div", {}, el("code", {}, url)))),
    el("div", { class: "card" }, el("h2", {}, "Connected repositories"), msg,
      el("div", { class: "toolbar" }, input, el("button", { class: "btn", type: "button", onclick: add }, "Connect repository")),
      el("p", { class: "muted" }, "With no repositories listed, pull requests from any repository that signs requests with your secret are reviewed."),
      table([{ label: "Repository", key: "full_name" }, { label: "Added", key: "created_at", render: (r) => when(r.created_at) },
        { label: "", sort: false, render: (r) => el("button", { class: "btn danger small", type: "button", onclick: async () => {
          if (!confirm("Disconnect " + r.full_name + "?")) return; await api("/api/github/repos/" + r.full_name, { method: "DELETE" }); render(); } }, "Disconnect") }],
        info.repos, { empty: "No repositories connected." })),
    el("div", { class: "card" }, el("h2", {}, "Set up the webhook"), el("ol", { class: "steps" },
      el("li", {}, "In your repository open Settings, then Webhooks, then Add webhook."),
      el("li", {}, ["Payload URL: your public server address plus ", el("code", {}, info.webhook_path), " (use a tunnel such as ngrok while developing)."]),
      el("li", {}, "Content type: application/json. Secret: the same value as GITHUB_WEBHOOK_SECRET."),
      el("li", {}, "Events: choose Pull requests only, then save. GitHub sends a ping to confirm.")))];
}

async function viewBugs() {
  const wrap = el("div"), search = el("input", { type: "search", placeholder: "Search issue, file or rule", "aria-label": "Search" });
  const sev = el("select", { "aria-label": "Severity" }, el("option", { value: "" }, "All severities"), SEVERITIES.map((s) => el("option", { value: s }, s)));
  const st = el("select", { "aria-label": "Status" }, el("option", { value: "" }, "All statuses"), el("option", { value: "false" }, "Unresolved"), el("option", { value: "true" }, "Fixed"));
  let timer;
  async function load() {
    const p = new URLSearchParams(); if (sev.value) p.set("severity", sev.value); if (st.value) p.set("fixed", st.value); if (search.value.trim()) p.set("q", search.value.trim());
    try {
      const rows = (await api("/api/findings?" + p)).map((r) => ({ ...r, loc: r.file_name + (r.line ? ":" + r.line : "") }));
      wrap.replaceChildren(table([
        { label: "Severity", key: "severity", render: (r) => sevBadge(r.severity) }, { label: "Issue", key: "issue" }, { label: "Location", key: "loc" },
        { label: "Found by", key: "source", render: (r) => r.source || "" }, { label: "Status", key: "fixed", render: (r) => (r.fixed ? "Fixed" : "Unresolved") }],
        rows, { onRow: (r) => (location.hash = "#review/" + r.review_id + "?finding=" + r.id), empty: "No matching issues." }));
    } catch (e) { wrap.replaceChildren(notice("error", e.message)); }
  }
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(load, 250); });
  sev.addEventListener("change", load); st.addEventListener("change", load);
  await load();
  return [pageHead("Bug Reports", "Every issue found across all reviews. Select a row for the explanation and fix."), el("div", { class: "toolbar" }, search, sev, st), el("div", { class: "card" }, wrap)];
}

async function viewHistory() {
  const rows = await api("/api/reviews?limit=500");
  return [pageHead("Review History", "Past reviews, including pull requests."),
    el("p", {}, el("a", { class: "btn ghost small", href: "/api/report?format=pdf" }, "Download all as PDF"), " ", el("a", { class: "btn ghost small", href: "/api/report?format=json" }, "Download all as JSON")),
    el("div", { class: "card" }, table([
      { label: "File", key: "file_name" }, { label: "Repository", key: "repository", render: (r) => (r.repository || "-") + (r.pr_number ? " #" + r.pr_number : "") },
      { label: "Language", key: "language" }, { label: "Issues", key: "finding_count" }, { label: "Status", key: "status" },
      { label: "Reviewed", key: "created_at", render: (r) => when(r.created_at) },
      { label: "", sort: false, render: (r) => el("span", {}, el("a", { href: "/api/reviews/" + r.id + "/report?format=pdf", onclick: (e) => e.stopPropagation() }, "PDF"), " ",
        el("a", { href: "/api/reviews/" + r.id + "/report?format=json", onclick: (e) => e.stopPropagation() }, "JSON"), " ",
        el("button", { class: "btn danger small", type: "button", onclick: async (e) => { e.stopPropagation(); if (!confirm("Delete this review and its findings?")) return;
          await api("/api/reviews/" + r.id, { method: "DELETE" }); render(); } }, "Delete")) }],
      rows, { onRow: (r) => (location.hash = "#review/" + r.id), empty: "No reviews yet.", sort: { key: "created_at", dir: "desc" } }))];
}

async function viewSettings() {
  const s = await api("/api/settings");
  const yes = (b, good, bad) => (b ? good : bad);
  return [pageHead("Settings", "Read-only status. Change values in your .env file and restart the server."),
    el("div", { class: "card" }, el("h2", {}, "AI engine"), el("div", { class: "kv" },
      el("div", {}, "Provider"), el("div", {}, s.llm_provider), el("div", {}, "Model"), el("div", {}, s.llm_model || "Not set"),
      el("div", {}, "Status"), el("div", {}, yes(s.llm_configured, "Ready", "Not configured. Set LLM_API_KEY and LLM_MODEL. Reviews still run static analysis.")))),
    el("div", { class: "card" }, el("h2", {}, "Static analysis tools"),
      table([{ label: "Tool", key: "tool" }, { label: "Status", key: "ok", render: (r) => (r.ok ? "Installed" : "Missing") }, { label: "Details", key: "message" }], s.tools)),
    el("div", { class: "card" }, el("h2", {}, "Limits and safety"), el("div", { class: "kv" },
      el("div", {}, "Max upload size"), el("div", {}, s.max_upload_mb + " MB"), el("div", {}, "Rate limit"), el("div", {}, s.rate_limit_per_minute + " requests per minute per client"),
      el("div", {}, "GitHub token"), el("div", {}, yes(s.github_token_configured, "Configured", "Not set")),
      el("div", {}, "Webhook secret"), el("div", {}, yes(s.webhook_secret_configured, "Configured", "Not set")),
      el("div", {}, "Docker sandbox"), el("div", {}, yes(s.docker_available, "Docker found", "Docker not found") + (s.sandbox_enabled ? ", enabled" : ", disabled"))))];
}

// ---------- router ----------
const views = { overview: viewOverview, upload: viewUpload, review: viewReview, github: viewGithub, bugs: viewBugs, history: viewHistory, settings: viewSettings };
async function render() {
  const [route, rest] = (location.hash.replace(/^#/, "") || "overview").split("/");
  const name = views[route] ? route : "overview";
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.view === name));
  main.replaceChildren(el("p", { class: "muted" }, "Loading..."));
  try {
    const nodes = await views[name](rest ? parseInt(rest, 10) || null : null);
    main.replaceChildren(...nodes.filter(Boolean));
  } catch (e) { main.replaceChildren(pageHead("Something went wrong"), notice("error", e.message)); }
  document.title = "CODE SENTINEL AI";
}
window.addEventListener("hashchange", render);
render();
