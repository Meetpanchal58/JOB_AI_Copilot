"""Run only the LinkedIn source and merge its roles into the dashboard's Cloud Storage feed.

Runs as its own Cloud Run job every three hours (scripts/setup_linkedin_refresh.sh). It shares the refresh lease
with the career-site jobs, so two runs never publish at once, and it always exits 0 when LinkedIn itself is
blocked: the source is then recorded as ``partial`` or ``blocked`` in meta.json and the feed is left as it was.

Usage
  FEED_BUCKET=<bucket> python -m tools.refresh_linkedin_feed          # collect, merge, publish
  python -m tools.refresh_linkedin_feed --dry-run [--feed jobs.json]  # print roles as JSON lines, publish nothing
"""

import datetime as dt
import json
import os
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from collector import linkedin_jobspy
from collector.collector import coverage
from tools.build_feed_json import main as build_feed

LEASE_WAIT_SECONDS = 60
LEASE_WAIT_ATTEMPTS = int(os.getenv("LINKEDIN_LEASE_WAIT_ATTEMPTS", "12"))  # a full run may hold the lease


def _merge_and_publish(bucket, work, roles, status, jobs_generation, meta_generation):
    from tools.refresh_cloud_feed import _published_sources, automatic_review

    listings = work / "linkedin.jsonl"
    listings.write_text("".join(json.dumps(role, ensure_ascii=False) + "\n" for role in roles), encoding="utf-8")
    # build_feed merges into work/jobs.json (downloaded from the bucket) and writes a fresh meta.json.
    build_feed(listings, out=work, closures=())
    fresh = json.loads((work / "meta.json").read_text(encoding="utf-8"))
    published_meta = {}
    blob = bucket.get_blob("meta.json")
    if blob is not None:
        try:
            published_meta = json.loads(blob.download_as_text())
        except ValueError:
            published_meta = {}
    sources = {**_published_sources(bucket), "LinkedIn": status}
    meta = {**published_meta, "sources": sources, "coverage": coverage(sources),
            "linkedin": {"ranAt": fresh["ranAt"], "newCount": fresh["newCount"], "state": status["state"]}}
    if fresh["newCount"]:
        # The page's "last refreshed" time follows any run that changed the feed.
        meta.update(ranAt=fresh["ranAt"], ranAtLocal=fresh["ranAtLocal"], newCount=fresh["newCount"])
    jobs_path = work / "jobs.json"
    jobs = json.loads(jobs_path.read_text(encoding="utf-8"))
    try:
        meta["semantic_review"] = automatic_review(bucket, jobs)
        jobs_path.write_text(json.dumps(jobs, ensure_ascii=False), encoding="utf-8")
    except Exception as error:
        print("Semantic review unavailable:", type(error).__name__, file=sys.stderr)
    (work / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    for name, generation in (("jobs.json", jobs_generation), ("meta.json", meta_generation)):
        bucket.blob(name).upload_from_filename(work / name, content_type="application/json",
                                               if_generation_match=generation)
    print(f"LinkedIn: {status['state']}, {status['kept']} roles kept, {fresh['newCount']} new in the feed "
          f"(gs://{bucket.name}/)", file=sys.stderr)


def refresh_linkedin(bucket, collect=None, sleep=time.sleep):
    """Collect LinkedIn roles and publish them. Returns the LinkedIn status, or None when the lease stayed busy."""
    from google.api_core.exceptions import PreconditionFailed

    from tools.refresh_cloud_feed import _download_feed, with_refresh_lease

    collect = collect or linkedin_jobspy.collect
    result = {}

    def work():
        with TemporaryDirectory() as directory:
            work_dir = Path(directory)
            jobs_path = work_dir / "jobs.json"
            jobs_generation, meta_generation = _download_feed(bucket, jobs_path)
            feed = json.loads(jobs_path.read_text(encoding="utf-8")) if jobs_path.exists() else []
            roles, status = collect(feed_jobs=feed)
            result["status"] = status
            for attempt in (1, 2):
                if attempt == 2:
                    print("Feed changed during collection; merging into the newer feed", file=sys.stderr)
                    jobs_generation, meta_generation = _download_feed(bucket, jobs_path)
                try:
                    _merge_and_publish(bucket, work_dir, roles, status, jobs_generation, meta_generation)
                    return
                except PreconditionFailed:
                    if attempt == 2:
                        raise

    for attempt in range(max(1, LEASE_WAIT_ATTEMPTS)):
        if with_refresh_lease(bucket, work):
            return result.get("status")
        if attempt + 1 < LEASE_WAIT_ATTEMPTS:
            sleep(LEASE_WAIT_SECONDS)
    print("Feed lease stayed busy; LinkedIn roles are collected next run", file=sys.stderr)
    return None


def main(argv):
    if "--dry-run" in argv:
        feed = []
        if "--feed" in argv:
            feed = json.loads(Path(argv[argv.index("--feed") + 1]).read_text(encoding="utf-8"))
        roles, status = linkedin_jobspy.collect(feed_jobs=feed)
        for role in roles:
            print(json.dumps(role, ensure_ascii=False))
        print(json.dumps(status), file=sys.stderr)
        return 0
    from google.cloud import storage

    bucket = storage.Client().bucket(os.environ["FEED_BUCKET"])
    status = refresh_linkedin(bucket)
    print(f"{dt.datetime.now().isoformat(timespec='seconds')} LinkedIn status: {json.dumps(status)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
