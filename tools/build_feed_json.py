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

from collector.locations import location_ok

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "web", "data")
REGISTRY = Path(HERE).parent / "collector" / "ats_config.json"


def key(j):
    return f"{j.get('company','')}|{j.get('reqId') or j.get('applyLink','')}".lower()


def job_id(job):
    return key(job).replace(" ", "-").replace("|", "_")[:120]


def main(path, out=OUT, closures=None):
    with open(path, encoding="utf-8") as source:
        raw = source.read().strip()
    # Unicode line separators can appear inside a JSON string. JSONL records end at LF.
    run = json.loads(raw) if raw.startswith("[") else [json.loads(line) for line in raw.split("\n") if line.strip()]
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    retired = {company["name"].casefold() for company in registry["companies"] if company.get("retired")}
    run = [job for job in run if job.get("company", "").casefold() not in retired]
    os.makedirs(out, exist_ok=True)
    jobs_path = os.path.join(out, "jobs.json")
    old = {j["id"]: j for j in json.load(open(jobs_path))} if os.path.exists(jobs_path) else {}
    old = {jid: {**job, "city": "Mumbai"} for jid, job in old.items()
           if location_ok(job.get("location")) and job.get("company", "").casefold() not in retired}
    today = dt.date.today().isoformat()
    new = 0
    active = {job_id(job) for job in run if location_ok(job.get("location")) and not job.get("detailPending")}
    for closure in closures or ():
        jid = job_id(closure)
        job = old.get(jid)
        if job and job.get("applyLink") == closure["applyLink"] and jid not in active and job.get("status") != "closed":
            job["status"] = "closed"
            job["collectorClosure"] = closure["reason"]
    for j in run:
        jid = job_id(j)
        if not location_ok(j.get("location")):
            # A newer posting can move outside the feed's location scope.
            if j.get("location"):
                old.pop(jid, None)
            continue
        j = {**j, "city": "Mumbai"}
        if jid in old:
            old[jid].update({k: v for k, v in j.items() if v not in (None, "")})
            if old[jid].get("postedDate"):
                old[jid].pop("postingDateUnknown", None)
            if not j.get("detailPending"):
                if old[jid].pop("collectorClosure", None):
                    old[jid]["status"] = "open"
                    if not j.get("closingDate") and (old[jid].get("closingDate") or today) < today:
                        old[jid].pop("closingDate", None)
                old[jid].pop("detailPending", None)  # the official detail record has now been read
        else:
            new += 1
            old[jid] = {**j, "id": jid, "firstSeen": today, "status": "open"}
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
