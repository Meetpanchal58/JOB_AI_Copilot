#!/usr/bin/env python3
"""Turn collector output into the static files the self-hosted feed page reads.

Usage
  python3 collector/collector.py --days 30 > /tmp/run.jsonl
  python3 tools/build_feed_json.py /tmp/run.jsonl            # writes web/data/jobs.json + meta.json

Roles already in web/data/jobs.json keep their firstSeen date and any fields you
added by hand (areas, shortlist, why, gaps, experience, workMode, status).
Roles missing from this run are kept; mark them closed with
`python3 collector/collector.py check` + your own edit, or set "status": "closed".
"""
import datetime as dt, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "web", "data")


def key(j):
    return f"{j.get('company','')}|{j.get('reqId') or j.get('applyLink','')}".lower()


def main(path, out=OUT):
    with open(path, encoding="utf-8") as source:
        raw = source.read().strip()
    # Unicode line separators can appear inside a JSON string. JSONL records end at LF.
    run = json.loads(raw) if raw.startswith("[") else [json.loads(line) for line in raw.split("\n") if line.strip()]
    os.makedirs(out, exist_ok=True)
    jobs_path = os.path.join(out, "jobs.json")
    old = {j["id"]: j for j in json.load(open(jobs_path))} if os.path.exists(jobs_path) else {}
    today = dt.date.today().isoformat()
    new = 0
    for j in run:
        jid = key(j).replace(" ", "-").replace("|", "_")[:120]
        if jid in old:
            old[jid].update({k: v for k, v in j.items() if v not in (None, "")})
            if not j.get("detailPending"):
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
