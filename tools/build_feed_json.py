#!/usr/bin/env python3
"""Turn collector output into the static files the self-hosted feed page reads.

Usage
  python3 collector/collector.py --days 30 > /tmp/run.jsonl
  python3 tools/build_feed_json.py /tmp/run.jsonl            # writes web/data/jobs.json + meta.json

Roles already in web/data/jobs.json keep their firstSeen date and any fields you
added by hand (areas, shortlist, why, gaps, experience, workMode, status).
Roles missing from this run are kept unless their source was retired. The cloud refresh can supply explicit
closure signals from a successful source.
"""
import datetime as dt, json, os, sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collector.apify_workday import workday_path
from collector.locations import location_ok
from collector.collector import closed_posting_message
from collector.portal_probe import retired_names

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "web", "data")
REGISTRY = Path(HERE).parent / "collector" / "ats_config.json"


def retired_source_names():
    return retired_names(json.loads(REGISTRY.read_text(encoding="utf-8")))


def key(j):
    return f"{j.get('company','')}|{j.get('reqId') or j.get('applyLink','')}".lower()


def job_id(job):
    return key(job).replace(" ", "-").replace("|", "_")[:120]


def main(path, out=OUT, closures=None, audits=None):
    with open(path, encoding="utf-8") as source:
        raw = source.read().strip()
    # Unicode line separators can appear inside a JSON string. JSONL records end at LF.
    run = json.loads(raw) if raw.startswith("[") else [json.loads(line) for line in raw.split("\n") if line.strip()]
    retired = retired_source_names()
    run = [job for job in run if job.get("company", "").casefold() not in retired]
    os.makedirs(out, exist_ok=True)
    jobs_path = os.path.join(out, "jobs.json")
    old = {j["id"]: j for j in json.load(open(jobs_path))} if os.path.exists(jobs_path) else {}
    old = {jid: {**job, "city": "Mumbai"} for jid, job in old.items()
           if location_ok(job.get("location")) and job.get("company", "").casefold() not in retired}
    today = dt.date.today().isoformat()
    new = 0

    def workday_identity(job):
        path = workday_path(job.get("applyLink"))
        if path and job.get("source") == "workday":
            return job.get("company", "").casefold(), path
        return None

    old_by_path = {workday_identity(job): jid for jid, job in old.items()
                   if workday_identity(job)}
    # Reconcile the official posting path when the native connector chooses a different requisition ID.
    # Keep the published ID stable for the tracker.
    def published_id(job):
        jid = job_id(job)
        previous = old_by_path.get(workday_identity(job))
        if jid not in old and previous and (
            job.get("listingProvenance") == "apify" or old[previous].get("listingProvenance") == "apify" or job_id(old[previous]) == jid
        ):
            return previous
        return jid

    active = {published_id(job) for job in run if location_ok(job.get("location")) and not job.get("detailPending")}
    for closure in closures or ():
        jid = job_id(closure)
        job = old.get(jid)
        url_matches = job and job.get("applyLink") == closure["applyLink"]
        if job is None:
            # Closure signals carry the native requisition and application URL.
            # The tracker may still use the ID first published by the index.
            jid = published_id({**closure, "source": "workday"})
            job = old.get(jid)
            url_matches = (job and job.get("source") == "workday"
                           and workday_path(job["applyLink"]) == workday_path(closure["applyLink"]))
        if url_matches and jid not in active and job.get("status") != "closed":
            job["status"] = "closed"
            job["collectorClosure"] = closure["reason"]
    for j in run:
        jid = published_id(j)
        if not location_ok(j.get("location")):
            # A newer posting can move outside the feed's location scope.
            if j.get("location"):
                old.pop(jid, None)
            continue
        j = {**j, "city": "Mumbai"}
        if jid in old:
            previous = old[jid]
            verified_detail = previous.get("detailCheckedAt") and not previous.get("liveStatusUnverified")
            if j.get("listingProvenance") == "apify" and (
                previous.get("listingProvenance") != "apify" or (j.get("liveStatusUnverified") and verified_detail)
            ):
                continue
            old[jid].update({k: v for k, v in j.items() if v not in (None, "")})
            if old[jid].get("postedDate"):
                old[jid].pop("postingDateUnknown", None)
            if not j.get("detailPending"):
                if j.get("listingProvenance") != "apify":
                    old[jid].pop("listingProvenance", None)
                    old[jid].pop("liveStatusUnverified", None)
                if old[jid].pop("collectorClosure", None):
                    old[jid]["status"] = "open"
                    if not j.get("closingDate") and (old[jid].get("closingDate") or today) < today:
                        old[jid].pop("closingDate", None)
                old[jid].pop("detailPending", None)  # the official detail record has now been read
        else:
            new += 1
            old[jid] = {**j, "id": jid, "firstSeen": today, "status": "open"}
    for audit in audits or ():
        job = old.get(audit["id"])
        if not job or job.get("applyLink") != audit["applyLink"] or job.get("status") == "closed":
            continue
        checked = audit["detailAuditAt"]
        if max(job.get("detailCheckedAt") or "", job.get("detailAuditAt") or "") > checked:
            continue
        job["detailAuditAt"] = checked
        if audit.get("reason"):
            job.update(status="closed", collectorClosure=audit["reason"])
        elif audit.get("detail"):
            job.update(audit["detail"], detailCheckedAt=checked)
            if job.get("postedDate"):
                job.pop("postingDateUnknown", None)
            job.pop("detailPending", None)
            if audit.get("verifiedLocation"):
                job.pop("liveStatusUnverified", None)

    # Older feed snapshots can contain an employer's closed-page notice in the description field.
    for job in old.values():
        description = job.get("descriptionText") or ""
        if job.get("status") != "closed" and len(description) <= 360:
            if reason := closed_posting_message(description):
                job.update(status="closed", collectorClosure=reason)

    json.dump(sorted(old.values(), key=lambda j: j.get("postedDate") or j.get("firstSeen") or "", reverse=True),
              open(jobs_path, "w"), indent=1, ensure_ascii=False)
    now = dt.datetime.now()
    json.dump({"ranAt": now.isoformat(timespec="seconds"), "ranAtLocal": now.strftime("%d %b %Y, %I:%M %p"),
               "newCount": new}, open(os.path.join(out, "meta.json"), "w"), indent=1)
    print(f"{len(old)} roles in feed, {new} new", file=sys.stderr)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
