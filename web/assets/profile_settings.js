/* Applicant profile and answer-memory settings. Values you leave empty stay unknown, and the form filler
   asks you instead of guessing. */
(function () {
  "use strict";
  const tri = (v) => (v === true ? "yes" : v === false ? "no" : "");
  const untri = (v) => (v === "yes" ? true : v === "no" ? false : null);
  const num = (v) => (v === "" || v == null ? null : Number(v));
  const list = (v) => v.split(",").map((s) => s.trim()).filter(Boolean);

  window.AAProfile = {
    async renderProfile(box) {
      const AA = window.AutoApply, el = AA.el; box.textContent = "";
      box.appendChild(el("h2", null, "Applicant profile"));
      let p;
      try { p = await AA.api("/api/profile"); } catch (e) { box.appendChild(el("p", "status err", e.message)); return; }
      box.appendChild(el("p", "hint", "Used to fill application forms. Stored only in private/applicant_profile.json on this computer. Verified experience: " + (p.computed.total_experience_years ?? "unknown") + " years (from your employment dates)."));
      const resumeBox = el("div", "pf");
      const resumeLabel = el("label", null, "Base resume JSON");
      const resumeFile = el("input"); resumeFile.type = "file"; resumeFile.accept = ".json,application/json";
      resumeLabel.appendChild(resumeFile);
      const resumeMessage = el("p", "status");
      const template = el("a", "ghost", "Download resume template"); template.href = "/config/base_resume.example.json";
      template.download = "base_resume.example.json";
      const saveResume = AA.btn("primary", "Save base resume", async () => {
        const file = resumeFile.files[0];
        if (!file || file.size > 512 * 1024) { resumeMessage.textContent = "Choose a resume JSON file up to 512 KB."; return; }
        saveResume.disabled = true;
        try {
          const data = JSON.parse(await file.text());
          await AA.api("/api/profile/base-resume", { method: "PUT", body: JSON.stringify(data) });
          window.location.reload();
        } catch (e) {
          resumeMessage.textContent = e.message; resumeMessage.className = "status err"; saveResume.disabled = false;
        }
      });
      resumeBox.append(resumeLabel, template, saveResume, resumeMessage); box.appendChild(resumeBox);
      const form = el("div", "pf"); const F = {};
      const field = (key, label, value, type = "text", parent = form) => { const l = el("label", null, label); const i = el("input"); i.type = type; i.value = value ?? ""; F[key] = i; l.appendChild(i); parent.appendChild(l); return l; };
      const select = (key, label, value, opts, parent = form) => { const l = el("label", null, label); const s = el("select"); opts.forEach(([v, t]) => { const o = el("option", null, t); o.value = v; o.selected = v === value; s.appendChild(o); }); F[key] = s; l.appendChild(s); parent.appendChild(l); };
      const two = () => { const d = el("div", "two"); form.appendChild(d); return d; };
      let r = two(); field("first_name", "First name", p.first_name, "text", r); field("last_name", "Last name", p.last_name, "text", r);
      r = two(); field("email", "Email", p.email, "email", r); field("phone", "Phone", p.phone, "tel", r);
      r = two(); field("phone_country_code", "Country code", p.phone_country_code, "text", r); field("city", "City", p.city, "text", r);
      r = two(); field("state", "State", p.state, "text", r); field("postal_code", "PIN code", p.postal_code, "text", r);
      field("address_line1", "Address line 1", p.address_line1);
      r = two(); field("linkedin", "LinkedIn", p.linkedin, "url", r); field("github", "GitHub", p.github, "url", r);
      form.appendChild(el("h3", null, "Compensation and notice (always shown for review before use)"));
      r = two(); field("cur", "Current CTC, ₹ per year", p.compensation.current_ctc_annual, "number", r); field("exp", "Expected CTC, ₹ per year", p.compensation.expected_ctc_annual, "number", r);
      r = two(); field("notice", "Notice period (days)", p.preferences.notice_period_days, "number", r); field("start", "Earliest start date (YYYY-MM-DD)", p.preferences.earliest_start_date, "text", r);
      form.appendChild(el("h3", null, "Preferences and work authorization"));
      field("locs", "Preferred locations (comma separated)", (p.preferences.preferred_locations || []).join(", "));
      r = two(); select("reloc", "Open to relocation", tri(p.preferences.open_to_relocation), [["", "Ask me"], ["yes", "Yes"], ["no", "No"]], r);
      select("mode", "Work mode", p.preferences.work_mode || "", [["", "Ask me"], ["hybrid", "Hybrid"], ["onsite", "On-site"], ["remote", "Remote"]], r);
      r = two(); select("auth", "Authorized to work in India", tri(p.work_authorization.authorized), [["", "Ask me"], ["yes", "Yes"], ["no", "No"]], r);
      select("spons", "Needs visa sponsorship (India)", tri(p.work_authorization.requires_sponsorship), [["", "Ask me"], ["yes", "Yes"], ["no", "No"]], r);
      field("hear", "How did you hear about jobs (default answer)", p.preferences.how_did_you_hear);
      form.appendChild(el("h3", null, "Reusable application answers"));
      for (const [key, label] of [["reason_for_change", "Reason for changing jobs"], ["hiring_team_message", "General message to a hiring team"]]) {
        const l = el("label", null, label); const input = el("textarea");
        input.rows = 3; input.maxLength = 2000; input.value = p.preferences[key] || "";
        F[key] = input; l.appendChild(input); form.appendChild(l);
      }
      form.appendChild(el("h3", null, "Resume tailoring"));
      field("skills", "Skills you approve adding even if the resume text doesn't show them (comma separated)", (p.approved_extra_skills || []).join(", "));
      const llm = el("label", "chk"); const lc = el("input"); lc.type = "checkbox"; lc.checked = p.allow_llm_processing; llm.appendChild(lc);
      llm.appendChild(el("span", "hint", "Allow sending non-contact facts (titles, dates, skills, job text) to your configured LLM provider. Name, email, phone, address and salary are never sent.")); form.appendChild(llm);
      const adv = el("details"); adv.appendChild(el("summary", "hint", "Advanced: edit everything as JSON (employment, education, sensitive answers)"));
      const ta = el("textarea"); ta.rows = 14; ta.value = JSON.stringify(Object.fromEntries(Object.entries(p).filter(([k]) => k !== "computed")), null, 2); adv.appendChild(ta); form.appendChild(adv);
      const st = el("p", "status"); const save = AA.btn("primary", "Save profile", async () => {
        let base; try { base = JSON.parse(ta.value); } catch (e) { st.textContent = "The JSON box has an error: " + e.message; st.className = "status err"; return; }
        const v = (k) => F[k].value.trim();
        Object.assign(base, { first_name: v("first_name") || null, last_name: v("last_name") || null, email: v("email") || null, phone: v("phone") || null,
          phone_country_code: v("phone_country_code") || null, city: v("city") || null, state: v("state") || null, postal_code: v("postal_code") || null,
          address_line1: v("address_line1") || null, linkedin: v("linkedin") || null, github: v("github") || null,
          approved_extra_skills: list(v("skills")), allow_llm_processing: lc.checked });
        base.compensation = Object.assign({}, base.compensation, { current_ctc_annual: num(v("cur")), expected_ctc_annual: num(v("exp")), last_confirmed: new Date().toISOString().slice(0, 10) });
        base.preferences = Object.assign({}, base.preferences, { notice_period_days: num(v("notice")), earliest_start_date: v("start") || null, preferred_locations: list(v("locs")),
          open_to_relocation: untri(F.reloc.value), work_mode: F.mode.value || null, how_did_you_hear: v("hear") || null,
          reason_for_change: v("reason_for_change") || null, hiring_team_message: v("hiring_team_message") || null,
          notice_last_confirmed: new Date().toISOString().slice(0, 10) });
        base.work_authorization = Object.assign({}, base.work_authorization, { authorized: untri(F.auth.value), requires_sponsorship: untri(F.spons.value) });
        try { await AA.api("/api/profile", { method: "PUT", body: JSON.stringify(base) }); await AA.refreshFeed(); st.textContent = "Saved."; st.className = "status ok"; }
        catch (e) { st.textContent = e.message; st.className = "status err"; }
      });
      form.appendChild(save); form.appendChild(st); box.appendChild(form);
    },

    async renderMemory(box) {
      const AA = window.AutoApply, el = AA.el; box.textContent = "";
      box.appendChild(el("h2", null, "Remembered answers"));
      box.appendChild(el("p", "hint", "Answers you approved once. They are reused only for the same kind of question; salary and notice answers expire after 30 days and are always shown for review. Declarations and passwords are never stored."));
      let items = [];
      try { items = await AA.api("/api/answer-memory"); } catch (e) { box.appendChild(el("p", "status err", e.message)); return; }
      const form = el("form", "pf");
      const inputs = {};
      for (const [key, label, maxLength] of [["question", "Question", 500], ["answer", "Answer", 2000], ["company", "Only for this company (optional)", 200]]) {
        const l = el("label", null, label); const input = el(key === "answer" ? "textarea" : "input");
        input.maxLength = maxLength; input.required = key !== "company";
        inputs[key] = input; l.appendChild(input); form.appendChild(l);
      }
      const add = el("button", "primary", "Save a new answer");
      const status = el("p", "status");
      form.append(add, status);
      form.onsubmit = async (event) => {
        event.preventDefault();
        add.disabled = true;
        const body = Object.fromEntries(Object.entries(inputs).map(([key, input]) => [key, input.value.trim()]));
        try {
          await AA.api("/api/answer-memory", { method: "POST", body: JSON.stringify(body) });
          await this.renderMemory(box);
        } catch (e) { status.textContent = e.message; status.className = "status err"; add.disabled = false; }
      };
      box.appendChild(form);
      if (!items.length) { box.appendChild(el("p", "hint", "Nothing remembered yet.")); return; }
      const wrap = el("div", "mem");
      items.forEach((m) => {
        const it = el("div", "it"); it.appendChild(el("b", null, m.question));
        const i = el("input"); i.type = "text"; i.value = m.answer; i.style.cssText = "width:100%;padding:6px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--ink)"; it.appendChild(i);
        it.appendChild(el("span", "meta2", [m.sensitivity, m.company ? "only for " + m.company : "any company", m.expires_at ? "expires " + m.expires_at.slice(0, 10) : null, "used " + m.times_used + "×"].filter(Boolean).join(" · ")));
        const row = el("div", "btnrow");
        const rl = el("label", "chk"); const rc = el("input"); rc.type = "checkbox"; rc.checked = m.reuse_allowed; rl.appendChild(rc); rl.appendChild(el("span", "hint", "Reuse")); row.appendChild(rl);
        const st = el("span", "status");
        row.appendChild(AA.btn("ghost", "Save", async () => { try { await AA.api("/api/answer-memory/" + m.id, { method: "PUT", body: JSON.stringify({ answer: i.value, reuse_allowed: rc.checked }) }); st.textContent = "Saved."; } catch (e) { st.textContent = e.message; } }));
        row.appendChild(AA.btn("danger", "Delete", async () => { try { await AA.api("/api/answer-memory/" + m.id, { method: "DELETE" }); it.remove(); } catch (e) { st.textContent = e.message; } }));
        row.appendChild(st); it.appendChild(row); wrap.appendChild(it);
      });
      box.appendChild(wrap);
    },
  };
})();
