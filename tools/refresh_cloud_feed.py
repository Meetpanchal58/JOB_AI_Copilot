"""Collect jobs and merge them into the dashboard's Cloud Storage feed."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from google.cloud import storage

from tools.build_feed_json import main as build_feed

ROOT = Path(__file__).resolve().parents[1]


def refresh(bucket: storage.Bucket, days: int, workers: int = 4) -> None:
    with TemporaryDirectory() as directory:
        work = Path(directory)
        status_path = work / "status.json"
        listings = work / "listings.jsonl"
        with listings.open("w", encoding="utf-8") as output:
            subprocess.run(
                [sys.executable, str(ROOT / "collector/collector.py"), "--days", str(days),
                 "--status", str(status_path), "--workers", str(workers)],
                stdout=output,
                check=True,
            )
        sources = json.loads(status_path.read_text(encoding="utf-8"))
        if not any(source["error"] is None or source["kept"] > 0 for source in sources.values()):
            raise RuntimeError("Every career source failed. The existing feed was kept.")

        current_jobs = bucket.get_blob("jobs.json")
        current_meta = bucket.get_blob("meta.json")
        jobs_path = work / "jobs.json"
        if current_jobs is not None:
            current_jobs.download_to_filename(jobs_path, if_generation_match=current_jobs.generation)

        build_feed(listings, out=work)
        meta_path = work / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["coverage"] = {"configured": len(sources), "successful": sum(s["error"] is None for s in sources.values()),
                            "unconfigured": sum(s["type"] == "none" for s in sources.values()),
                            "failed": sum(s["error"] is not None and s["type"] != "none" for s in sources.values())}
        meta["sources"] = sources
        meta_path.write_text(json.dumps(meta, indent=1), encoding="utf-8")
        for name, current in (("jobs.json", current_jobs), ("meta.json", current_meta)):
            # Stop if another publisher changed an object since this run read it.
            bucket.blob(name).upload_from_filename(
                work / name,
                content_type="application/json",
                if_generation_match=current.generation if current is not None else 0,
            )
        print(f"Published feed to gs://{bucket.name}/")


if __name__ == "__main__":
    bucket = storage.Client().bucket(os.environ["FEED_BUCKET"])
    refresh(bucket, days=int(os.environ.get("FEED_DAYS", "7")), workers=int(os.environ.get("FEED_WORKERS", "4")))
