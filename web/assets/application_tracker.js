/* Application tracker: every Auto Apply attempt with its workflow status and your recruitment outcome. */
(function () {
  "use strict";
  const OUTCOMES = ["", "APPLIED", "UNDER_REVIEW", "INTERVIEW", "OFFER", "REJECTED", "WITHDRAWN"];
  window.AATracker = {
    async render(box) {
      const AA = window.AutoApply, el = AA.el; box.textContent = "";
      box.appendChild(el("h2", null, "Application tracker"));
      let list = [];
      try { list = await AA.api("/api/applications"); } catch (e) { box.appendChild(el("p", "status err", e.message)); return; }
      if (!list.length) { box.appendChild(el("p", "hint", "No applications yet. Use Auto Apply on a role to start one.")); return; }
      const filterLabel = el("label", "hint", "Workflow status ");
      const filter = el("select");
      const all = el("option", null, "All attempts"); all.value = ""; filter.appendChild(all);
      [...new Set(list.map(a => a.status))].sort().forEach(status => {
        const option = el("option", null, status.replaceAll("_", " ").toLowerCase());
        option.value = status; filter.appendChild(option);
      });
      filterLabel.appendChild(filter); box.appendChild(filterLabel);
      const wrap = el("div", "trk");
      list.forEach((a) => {
        const it = el("div", "it");
        it.dataset.status = a.status;
        const top = el("div", "row2"); top.appendChild(el("b", null, a.title)); top.appendChild(AA.badge(a.status)); it.appendChild(top);
        it.appendChild(el("span", "hint", a.company + " · started " + a.created_at.slice(0, 10) + (a.confirmation_ref ? " · ref " + a.confirmation_ref : "") + (a.ats_type ? " · " + a.ats_type.replace("_", " ") : "")));
        if (a.status_detail) it.appendChild(el("span", "hint", a.status_detail));
        const row = el("div", "row2");
        const lab = el("label", "hint", "Outcome "); const sel = el("select");
        OUTCOMES.forEach((o) => { const op = el("option", null, o ? o.replace("_", " ").toLowerCase() : "—"); op.value = o; op.selected = (a.outcome || "") === o; sel.appendChild(op); });
        sel.onchange = async () => { try { await AA.api("/api/applications/" + a.id + "/outcome", { method: "PUT", body: JSON.stringify({ outcome: sel.value || null }) }); } catch (e) { alertless(it, e.message); } };
        lab.appendChild(sel); row.appendChild(lab);
        row.appendChild(AA.btn("ghost", "Open", () => AA.attach(a.id)));
        it.appendChild(row); wrap.appendChild(it);
      });
      filter.onchange = () => { for (const row of wrap.children) row.hidden = !!filter.value && row.dataset.status !== filter.value; };
      box.appendChild(wrap);
      function alertless(node, msg) { node.appendChild(el("span", "status err", msg)); }
    },
  };
})();
