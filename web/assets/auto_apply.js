/* Auto Apply for the feed page. Active only when the page is served by the local backend
   (uvicorn backend.main:app); on claude.ai or a static host it stays out of the way.
   Every progress line shown here is an event the backend actually recorded. Nothing is submitted
   until you press "Approve and submit", and the backend re-checks that approval before clicking. */
(function () {
  "use strict";
  const AA = (window.AutoApply = { ready: false, jobsMeta: {}, appId: null, app: null, job: null, choice: "tailored" });
  let token = null, es = null, poll = null, lastEventId = 0, busy = false;

  /* ---------- helpers ---------- */
  const $ = (id) => document.getElementById(id);
  function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function btn(cls, text, onclick) { const b = el("button", cls, text); b.type = "button"; b.onclick = onclick; return b; }
  async function api(path, opts = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    if (opts.method && opts.method !== "GET") headers["X-MRF-Token"] = token || "";
    const r = await fetch(path, Object.assign({}, opts, { headers, cache: "no-store" }));
    let body = null; try { body = await r.json(); } catch (e) {}
    if (!r.ok) { const d = body && body.detail; const msg = typeof d === "string" ? d : (d && d.message) || ("HTTP " + r.status); const err = new Error(msg); err.status = r.status; err.body = d; throw err; }
    return body;
  }
  AA.api = api; AA.el = el; AA.btn = btn;
  const post = (p, b) => api(p, { method: "POST", body: JSON.stringify(b || {}) });
  const BADGE = {
    SUBMITTED: ["Applied", "ok"], SUBMISSION_UNVERIFIED: ["Check portal", "warn"], FAILED: ["Failed", "bad"],
    CANCELLED: ["Cancelled", "muted"], ALREADY_APPLIED: ["Already applied", "ok"], JOB_CLOSED: ["Closed", "muted"],
    READY_FOR_REVIEW: ["Review ready", "warn"], WAITING_FOR_USER: ["Needs you", "warn"], WAITING_FOR_LOGIN: ["Sign in", "warn"],
    APPROVED: ["Approved", ""], SUBMITTING: ["Submitting", ""],
  };
  function badge(status) { const b = BADGE[status] || ["In progress", ""]; return el("span", "aa-badge " + b[1], b[0]); }
  AA.badge = badge;
  const SUPPORT_TEXT = {
    full: "Supported portal: forms are filled automatically (tested on practice copies of this portal, not yet on the live site).",
    partial: "Partly supported portal: built from its public page structure but untested; known steps are filled, others go to you.",
    assisted: "Assisted mode: the official page opens and known fields are filled; you finish unfamiliar steps.",
  };
  const ACTIVE = (s) => s && !["SUBMITTED", "SUBMISSION_UNVERIFIED", "FAILED", "CANCELLED", "ALREADY_APPLIED", "JOB_CLOSED"].includes(s);

  /* ---------- boot ---------- */
  async function init() {
    try { const h = await fetch("/api/health", { cache: "no-store" }); if (!h.ok) return; const d = await h.json(); if (!d || !d.ok) return; AA.health = d; }
    catch (e) { return; }
    try { token = (await api("/api/session")).token; } catch (e) { return; }
    AA.ready = true;
    buildTabs();
    setupLocalTailor();
    await refreshJobs();
    if (typeof window.render === "function") window.render();
    const active = Object.values(AA.jobsMeta).map((m) => m.application).find((a) => a && ACTIVE(a.status));
    if (active) attach(active.id);
  }
  async function refreshJobs() {
    try { const list = await api("/api/jobs"); AA.jobsMeta = Object.fromEntries(list.map((j) => [j.id, j])); } catch (e) {}
  }
  AA.refreshFeed = async () => { await refreshJobs(); if (window.render) window.render(); };

  /* ---------- Tailor tab, served by the local app ----------
     The page's original tailoring button needs Claude (claude.ai). Here the backend tailors instead:
     only the Technical Skills section changes, and the PDF is built locally. */
  function kwReport(kc) {
    const k = el("div"); k.appendChild(el("h3", null, "Technical Skills changes"));
    [["added_keywords", "add", "Added"], ["removed_keywords", "rem", "Removed"], ["unsupported_keywords", "rem", "Left out (not shown in your experience)"]].forEach(([key, cls, label]) => {
      const items = (kc && kc[key]) || []; if (!items.length) return; k.appendChild(el("p", "hint", label));
      const row = el("div", "kwrow"); items.forEach((x) => { const sp = el("span", "kwb " + cls, x); if (key === "unsupported_keywords") sp.style.textDecoration = "none"; row.appendChild(sp); }); k.appendChild(row);
    });
    if (!((kc && kc.added_keywords) || []).length && !((kc && kc.removed_keywords) || []).length) k.appendChild(el("p", "hint", "No changes were needed."));
    return k;
  }
  AA.kwReport = kwReport;
  function setupLocalTailor() {
    const go = $("go"); if (!go) return;
    ["go", "go-status", "result"].forEach((id) => { const n = $(id); if (n) n.style.display = "none"; });
    $("other").hidden = true;
    $("resume-status").after(btn("ghost", "Manage base resume", () => showTab("profile")));
    const box = el("div"); box.id = "lt"; box.style.cssText = "display:flex;flex-direction:column;gap:10px";
    const b = el("button", "primary", "Tailor resume to this job"); b.type = "button"; b.disabled = true;
    const st = el("p", "status"); const out = el("div"); out.style.cssText = "display:flex;flex-direction:column;gap:10px";
    box.append(b, st, out); go.parentNode.insertBefore(box, go);
    const current = () => { try { return typeof job === "function" ? job() : null; } catch (e) { return null; } };
    const sync = () => {
      const j = current(); b.disabled = !j;
      if (!j) { st.textContent = "Pick “Tailor resume” on a role. Only your Technical Skills section will change."; out.textContent = ""; }
      else if (out.dataset.job !== j.id) { st.textContent = ""; out.textContent = ""; }
    };
    const orig = window.renderPanel;
    if (typeof orig === "function") window.renderPanel = function () { const r = orig.apply(this, arguments); ["go", "go-status", "result"].forEach((id) => { const n = $(id); if (n) n.style.display = "none"; }); sync(); return r; };
    b.onclick = async () => {
      const j = current(); if (!j) return;
      b.disabled = true; st.className = "status"; st.textContent = "Tailoring…"; out.textContent = "";
      try {
        const v = await post("/api/resumes/tailor", { job_id: j.id });
        out.dataset.job = j.id; st.textContent = "";
        const r = el("div", "row2"); r.appendChild(el("span", null, v.file_name));
        const a = el("a", "ghost", "Download PDF"); a.href = "/api/resumes/" + v.id + "/file"; a.download = v.file_name; r.appendChild(a);
        out.appendChild(r);
        out.appendChild(kwReport(v.report || {}));
        const cv = el("canvas"); cv.style.cssText = "width:100%;border:1px solid var(--line);border-radius:6px;background:#fff"; out.appendChild(cv);
        previewPdf(cv, "/api/resumes/" + v.id + "/file");
      } catch (e) { st.className = "status err"; st.textContent = e.message; }
      b.disabled = false;
    };
    sync();
  }

  /* ---------- panel tabs ---------- */
  const TABS = [["tailor", "Tailor"], ["apply", "Auto Apply"], ["tracker", "Tracker"], ["profile", "Profile"], ["memory", "Answers"]];
  function buildTabs() {
    const panel = $("panel"); if (!panel || $("ptabs")) return;
    const bar = el("div", "ptabs"); bar.id = "ptabs"; bar.setAttribute("role", "tablist");
    const tailor = el("div", "tabpane"); tailor.id = "pane-tailor";
    while (panel.firstChild) tailor.appendChild(panel.firstChild);
    panel.appendChild(bar); panel.appendChild(tailor);
    TABS.forEach(([k, label]) => {
      const t = btn("ptab", label, () => showTab(k)); t.id = "tab-" + k; t.setAttribute("role", "tab"); bar.appendChild(t);
      if (k !== "tailor") { const p = el("div", "tabpane"); p.id = "pane-" + k; p.hidden = true; panel.appendChild(p); }
    });
    buildApplyPane();
    showTab("tailor");
  }
  function showTab(k) {
    TABS.forEach(([t]) => { $("tab-" + t).setAttribute("aria-selected", t === k ? "true" : "false"); $("pane-" + t).hidden = t !== k; });
    if (k === "tracker" && window.AATracker) window.AATracker.render($("pane-tracker"));
    if (k === "profile" && window.AAProfile) window.AAProfile.renderProfile($("pane-profile"));
    if (k === "memory" && window.AAProfile) window.AAProfile.renderMemory($("pane-memory"));
  }
  AA.showTab = showTab;
  function attention(on) { const t = $("tab-apply"); if (!t) return; t.querySelector(".dot")?.remove(); if (on) t.appendChild(el("span", "dot")); }

  /* ---------- feed row hook (called from index.html row()) ---------- */
  AA.decorateRow = function (j, act) {
    if (!AA.ready) return;
    const meta = AA.jobsMeta[j.id]; if (!meta) return;
    const st = (typeof j.status === "string" && j.status) || "open";
    const a = meta.application;
    if (a) act.appendChild(badge(a.status));
    const okLink = typeof j.applyLink === "string" && (/^https:\/\//.test(j.applyLink) || (AA.health.test_portals && /^http:\/\/127\.0\.0\.1:/.test(j.applyLink)));
    if (st === "closed" || !okLink) return;
    const label = a && ACTIVE(a.status) ? "Open Auto Apply" : a && ["SUBMITTED", "SUBMISSION_UNVERIFIED", "ALREADY_APPLIED"].includes(a.status) ? null : "Auto Apply";
    if (!label) return;
    const b = btn("aa-btn", label, () => pick(j)); b.title = SUPPORT_TEXT[meta.support] || ""; act.appendChild(b);
  };

  function pick(j) {
    AA.job = j; AA.choice = "tailored"; showTab("apply");
    const meta = AA.jobsMeta[j.id];
    if (meta && meta.application && ACTIVE(meta.application.status)) attach(meta.application.id);
    else { detach(); AA.appId = null; AA.app = null; renderApply(); }
    if (window.matchMedia("(max-width:1040px)").matches) $("panel").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  /* ---------- Auto Apply pane ---------- */
  function buildApplyPane() {
    const p = $("pane-apply");
    p.appendChild(el("h2", null, "Auto Apply"));
    const job = el("div", "picked"); job.id = "aa-job"; p.appendChild(job);
    const choose = el("div", "card"); choose.id = "aa-start";
    choose.appendChild(el("h3", null, "Resume to upload"));
    [["tailored", "Tailored (only Technical Skills change)"], ["original", "Original resume, unchanged"]].forEach(([v, t]) => {
      const l = el("label", "chk"); const r = el("input"); r.type = "radio"; r.name = "aa-choice"; r.value = v; r.checked = v === AA.choice;
      r.onchange = () => { AA.choice = v; }; l.appendChild(r); l.appendChild(el("span", null, t)); choose.appendChild(l);
    });
    const go = btn("go", "Start Auto Apply", start); go.id = "aa-go"; choose.appendChild(go);
    choose.appendChild(el("p", "hint", "A browser window opens on the company's official portal and fills the form. It always stops for your review; nothing is submitted until you approve."));
    p.appendChild(choose);
    const st = el("p", "status"); st.id = "aa-status"; st.setAttribute("aria-live", "polite"); p.appendChild(st);
    const progWrap = el("div"); progWrap.appendChild(el("h3", null, "Progress"));
    const prog = el("ul", "prog"); prog.id = "aa-prog"; progWrap.appendChild(prog); progWrap.id = "aa-progwrap"; progWrap.hidden = true; p.appendChild(progWrap);
    const needs = el("div"); needs.id = "aa-needs"; p.appendChild(needs);
    const foot = el("div", "btnrow"); foot.id = "aa-foot"; p.appendChild(foot);
    renderApply();
  }
  function setStatus(t, cls) { const s = $("aa-status"); s.textContent = t || ""; s.className = "status " + (cls || ""); }

  function renderApply() {
    const j = AA.job || (AA.app && { title: AA.app.title, company: AA.app.company, id: AA.app.job_id });
    const box = $("aa-job"); box.textContent = "";
    if (j) {
      box.appendChild(el("b", null, j.title || "")); box.appendChild(el("span", "hint", j.company || ""));
      const meta = AA.jobsMeta[j.id];
      if (meta) box.appendChild(el("p", "aa-support", SUPPORT_TEXT[meta.support] + " (" + meta.ats.replace("_", " ") + ")"));
    } else box.appendChild(el("span", "hint", "Pick “Auto Apply” on any role."));
    const active = AA.app && ACTIVE(AA.app.status);
    $("aa-start").hidden = !j || !!active || (AA.app && ["SUBMITTED", "SUBMISSION_UNVERIFIED", "ALREADY_APPLIED"].includes(AA.app.status));
    $("aa-go").disabled = !j || busy;
    document.querySelectorAll('input[name="aa-choice"]').forEach(input => { input.checked = input.value === AA.choice; });
    $("aa-progwrap").hidden = !AA.appId;
    const foot = $("aa-foot"); foot.textContent = "";
    if (active) foot.appendChild(btn("danger", "Cancel application", cancel));
    renderNeeds();
  }

  async function start() {
    if (!AA.job || busy) return; busy = true; $("aa-go").disabled = true; setStatus("Starting…");
    try {
      const app = await post("/api/applications/start", { job_id: AA.job.id, resume_choice: AA.choice });
      setStatus(""); await refreshJobs(); attach(app.id); if (window.render) window.render();
    } catch (e) {
      setStatus(e.message, "err");
      if (e.status === 409 && e.body && e.body.existing_id) { const b = btn("ghost", "Open that application", () => attach(e.body.existing_id)); $("aa-foot").appendChild(b); }
    } finally { busy = false; renderApply(); }
  }

  function detach() { if (es) { es.close(); es = null; } if (poll) { clearInterval(poll); poll = null; } }
  function attach(id) {
    detach(); AA.appId = id; lastEventId = 0; $("aa-prog").textContent = ""; $("aa-progwrap").hidden = false;
    showTab("apply");
    try {
      es = new EventSource("/api/applications/" + id + "/events");
      es.addEventListener("progress", (m) => { try { const ev = JSON.parse(m.data); addEvent(ev); if (ev.kind === "status" || /^waiting|submitted|failed|cancelled|tracker/.test(ev.step || "")) refreshApp(); } catch (e) {} });
      es.onerror = () => {};
    } catch (e) {}
    poll = setInterval(refreshApp, 4000);
    refreshApp();
  }
  AA.attach = attach;

  const ICON = { done: "✓", running: "●", waiting: "●", failed: "✗", skipped: "–", warning: "!" };
  function addEvent(ev) {
    if (ev.id <= lastEventId) return; lastEventId = ev.id;
    if (ev.kind === "status") return;  // statuses drive the badge; steps are the checklist
    const ul = $("aa-prog");
    ul.querySelectorAll("li.waiting, li.running").forEach((li) => { if (ev.state !== "waiting") { li.className = "done"; li.querySelector(".ic").textContent = "✓"; } });
    const li = el("li", ev.state || "done"); li.appendChild(el("span", "ic", ICON[ev.state] || "✓")); li.appendChild(el("span", null, ev.message));
    ul.appendChild(li);
  }

  async function refreshApp() {
    if (!AA.appId) return;
    try {
      const a = await api("/api/applications/" + AA.appId);
      const changed = !AA.app || AA.app.status !== a.status || JSON.stringify(AA.app.needs) !== JSON.stringify(a.needs);
      AA.app = a;
      if (!AA.job || AA.job.id !== a.job_id) AA.job = (window.jobs || []).find?.((j) => j.id === a.job_id) || { id: a.job_id, title: a.title, company: a.company };
      if (!es) { const evs = await api("/api/applications/" + AA.appId + "/events/list?after=" + lastEventId); evs.forEach(addEvent); }
      if (!ACTIVE(a.status)) { detach(); refreshJobs().then(() => window.render && window.render()); }
      attention(a.waiting);
      if (changed) { const st = $("aa-status"); if (st && !st.classList.contains("err")) setStatus(""); renderApply(); }
    } catch (e) {}
  }

  async function cancel() {
    if (!AA.appId) return;
    try { await post("/api/applications/" + AA.appId + "/cancel"); setStatus("Cancelling…"); } catch (e) { setStatus(e.message, "err"); }
  }

  /* ---------- what the workflow needs from you ---------- */
  function renderNeeds() {
    const box = $("aa-needs"); box.textContent = "";
    const a = AA.app; if (!a) return;
    if (!ACTIVE(a.status)) return renderOutcome(box, a);
    const n = a.needs; if (!a.waiting || !n) return;
    if (n.type === "approval") return renderReview(box, n);
    const card = el("div", "card attn");
    const title = { login: "Sign in needed", captcha: "CAPTCHA", blocked: "Paused", assist: "Your turn in the browser", errors: "The page still has problems", missing_info: "A few answers needed" }[n.type] || "Waiting for you";
    card.appendChild(el("h4", null, title));
    card.appendChild(el("p", "hint", n.message || ""));
    if (n.errors && n.errors.length) { const ul = el("ul", "warnlist"); n.errors.forEach((e) => ul.appendChild(el("li", null, e))); card.appendChild(ul); }
    const inputs = {}, remember = {}, decl = {};
    (n.fields || []).forEach((f) => {
      const q = el("div", "q"); const id = "aa-f-" + f.ref; const lab = el("label", null, f.label); lab.htmlFor = id; q.appendChild(lab);
      let input;
      if (f.options && f.options.length) {
        input = el("select"); input.appendChild(el("option", null, "")); f.options.filter((o) => !/^(select|please select|choose)/i.test(o)).forEach((o) => { const op = el("option", null, o); op.value = o; input.appendChild(op); });
      } else if (f.type === "textarea") { input = el("textarea"); input.rows = 3; }
      else { input = el("input"); input.type = "text"; }
      input.id = id; inputs[f.ref] = input; q.appendChild(input);
      if (f.reason) q.appendChild(el("span", "why", f.sensitive ? "Sensitive: only you decide, and it is not reused unless you tick Remember." : f.reason));
      const rl = el("label", "chk"); const rc = el("input"); rc.type = "checkbox"; rc.checked = !f.sensitive && !/salary|ctc|notice/i.test(f.category || ""); remember[f.ref] = rc;
      rl.appendChild(rc); rl.appendChild(el("span", "hint", f.company_specific ? "Remember for this employer" : "Remember this answer for future applications")); q.appendChild(rl);
      card.appendChild(q);
    });
    (n.declarations || []).forEach((d) => {
      const l = el("label", "chk"); const c = el("input"); c.type = "checkbox"; decl[d.key] = c;
      l.appendChild(c); l.appendChild(el("span", null, "I confirm: “" + d.label + "”")); card.appendChild(l);
    });
    const go = btn("go", "Continue", async () => {
      const answers = {}; let missing = 0;
      Object.entries(inputs).forEach(([k, i]) => { const v = i.value.trim(); if (v) answers[k] = v; else missing++; });
      const declOk = Object.values(decl).every((c) => c.checked);
      if (missing || !declOk) { setStatus("Fill every answer and confirm each declaration, or cancel.", "err"); return; }
      go.disabled = true;
      try {
        await post("/api/applications/" + AA.appId + "/answer", { answers, remember: Object.keys(remember).filter((k) => remember[k].checked && answers[k]), declarations_confirmed: Object.keys(decl) });
        setStatus("Continuing…");
      } catch (e) { setStatus(e.message, "err"); go.disabled = false; }
    });
    card.appendChild(go);
    if (n.type === "assist") card.appendChild(btn("ghost", "I submitted in the portal. Check confirmation", async () => {
      try {
        await post("/api/applications/" + AA.appId + "/answer", { verify_manual_submission: true });
        setStatus("Checking the portal…");
      } catch (e) { setStatus(e.message, "err"); }
    }));
    box.appendChild(card);
  }

  function renderReview(box, n) {
    const card = el("div", "card attn");
    card.appendChild(el("h4", null, "Review before submitting"));
    const where = el("p", "hint"); where.append((n.company || "") + " · " + (n.title || "") + (n.requisition_id ? " · " + n.requisition_id : "") + " · ");
    const link = el("a", null, n.destination || "official portal"); if (/^https:\/\//.test(n.url || "")) { link.href = n.url; link.target = "_blank"; link.rel = "noopener noreferrer"; } where.appendChild(link);
    card.appendChild(where);
    // resume
    if (n.resume) {
      const r = el("div", "row2"); r.appendChild(el("span", null, (n.resume.kind === "tailored" ? "Tailored resume: " : "Original resume: ") + n.resume.file_name));
      const open = el("a", "ghost", "Open PDF"); open.href = "/api/resumes/" + n.resume.id + "/file"; open.target = "_blank"; open.rel = "noopener"; r.appendChild(open);
      card.appendChild(r);
      const cv = el("canvas"); cv.style.cssText = "width:100%;border:1px solid var(--line);border-radius:6px;background:#fff"; card.appendChild(cv); previewPdf(cv, "/api/resumes/" + n.resume.id + "/file");
      const sw = btn("ghost", n.resume.kind === "tailored" ? "Use my original resume instead" : "Use the tailored resume instead", async () => {
        try { await post("/api/applications/" + AA.appId + "/resume", { choice: n.resume.kind === "tailored" ? "original" : "tailored" }); setStatus("Switching resume…"); } catch (e) { setStatus(e.message, "err"); }
      }); card.appendChild(sw);
    }
    if (n.keyword_changes) card.appendChild(kwReport(n.keyword_changes));
    // answers
    const t = el("table", "ans"); const hr = el("tr"); ["Question", "Answer", "From"].forEach((h) => hr.appendChild(el("th", null, h))); t.appendChild(hr);
    const edits = {};
    (n.answers || []).forEach((a) => {
      const tr = el("tr", a.review_required || a.sensitive ? "flag" : ""); tr.appendChild(el("td", null, a.label));
      const td = el("td", null, a.value); const page = parseInt(String(a.key).split(":")[0], 10);
      if (page === n.current_page && a.value !== "(resume file)") {
        td.title = "Click to edit"; td.style.cursor = "text";
        td.onclick = () => { if (td.querySelector("input")) return; const i = el("input"); i.type = "text"; i.value = a.value; i.style.width = "100%"; td.textContent = ""; td.appendChild(i); i.focus(); edits[String(a.key).split(":")[1]] = i; saveBtn.hidden = false; };
      }
      const source = el("td", "src", a.source + (a.review_required ? " · check" : ""));
      if (a.evidence) source.title = a.evidence;
      tr.appendChild(td); tr.appendChild(source); t.appendChild(tr);
    });
    card.appendChild(t);
    const saveBtn = btn("ghost", "Save edited answers", async () => {
      const answers = {}; Object.entries(edits).forEach(([ref, i]) => { if (i.value.trim()) answers[ref] = i.value.trim(); });
      try { await post("/api/applications/" + AA.appId + "/answer", { answers }); setStatus("Updating the form…"); } catch (e) { setStatus(e.message, "err"); }
    }); saveBtn.hidden = true; card.appendChild(saveBtn);
    if ((n.missing || []).length) { card.appendChild(el("p", "status err", "Still missing: " + n.missing.join(", "))); }
    if ((n.warnings || []).length) { const ul = el("ul", "warnlist"); n.warnings.forEach((w) => ul.appendChild(el("li", null, w))); card.appendChild(ul); }
    if ((n.confirmed_declarations || []).length) card.appendChild(el("p", "hint", "You already confirmed: " + n.confirmed_declarations.join("; ")));
    const decl = {};
    (n.declarations || []).forEach((d) => {
      const l = el("label", "chk"); const c = el("input"); c.type = "checkbox"; decl[d.key] = c; c.onchange = refresh;
      l.appendChild(c); l.appendChild(el("span", null, "I confirm: “" + d.label + "”" + (d.required ? "" : " (optional)"))); card.appendChild(l);
    });
    const go = btn("go", "Approve and submit", async () => {
      go.disabled = true; setStatus("Approving…");
      try {
        const ap = await post("/api/applications/" + AA.appId + "/approve", { snapshot_hash: n.snapshot_hash, declarations_confirmed: Object.keys(decl).filter((k) => decl[k].checked) });
        await post("/api/applications/" + AA.appId + "/submit", { token: ap.token });
        setStatus("Submitting after your approval…");
      } catch (e) { setStatus(e.message, "err"); go.disabled = false; refreshApp(); }
    });
    function refresh() { go.disabled = (n.missing || []).length > 0 || (n.declarations || []).some((d) => d.required && !decl[d.key].checked); }
    refresh();
    const row = el("div", "btnrow"); row.appendChild(go);
    row.appendChild(btn("ghost", "Re-check the page", async () => { try { await post("/api/applications/" + AA.appId + "/recheck"); setStatus("Re-checking…"); } catch (e) { setStatus(e.message, "err"); } }));
    card.appendChild(row);
    card.appendChild(el("p", "hint", "Change answers here rather than in the browser: anything that changes after you approve cancels the approval."));
    box.appendChild(card);
  }

  async function previewPdf(canvas, url) {
    try {
      if (!window.pdfjsLib) return;
      pdfjsLib.GlobalWorkerOptions.workerSrc = "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js";
      const bytes = new Uint8Array(await (await fetch(url, { cache: "no-store" })).arrayBuffer());
      const doc = await pdfjsLib.getDocument({ data: bytes, isEvalSupported: false }).promise; const pg = await doc.getPage(1);
      const w = Math.max(300, canvas.clientWidth || 360), vp0 = pg.getViewport({ scale: 1 }), vp = pg.getViewport({ scale: (w * 2) / vp0.width });
      canvas.width = vp.width; canvas.height = vp.height; await pg.render({ canvasContext: canvas.getContext("2d"), viewport: vp }).promise;
    } catch (e) { canvas.remove(); }
  }

  function renderOutcome(box, a) {
    const card = el("div", "card"); const map = {
      SUBMITTED: ["Submitted", "The portal confirmed your application" + (a.confirmation_ref ? " (reference " + a.confirmation_ref + ")." : ".")],
      SUBMISSION_UNVERIFIED: ["Check the portal", "Submission could not be verified. Check the portal or your email for confirmation."],
      FAILED: ["Stopped safely", (a.status_detail || "Something went wrong.") ],
      CANCELLED: ["Cancelled", "Nothing was submitted."], ALREADY_APPLIED: ["Already applied", "The portal says you already applied."],
      JOB_CLOSED: ["Job closed", "The portal says this job is closed."],
    }[a.status] || [a.status, a.status_detail || ""];
    card.appendChild(el("h4", null, map[0])); card.appendChild(el("p", "hint", map[1]));
    if (["FAILED", "SUBMISSION_UNVERIFIED"].includes(a.status) && /^https:\/\//.test(a.apply_url || "")) {
      const l = el("a", "apply", "Open the official application page"); l.href = a.apply_url; l.target = "_blank"; l.rel = "noopener noreferrer"; card.appendChild(l);
      if (a.status === "FAILED") card.appendChild(el("p", "hint", "You can apply there yourself with the resume from the Tailor tab, or try Auto Apply again later."));
    }
    box.appendChild(card);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
