"""Location scope shared by the collector and the job feed."""

import re

# Keep the existing Mumbai metro coverage, including Navi Mumbai and Thane.
MUMBAI = re.compile(
    r"\b(?:mumbai|bombay|thane|powai|goregaon|vikhroli|andheri|vashi|airoli|"
    r"belapur|bkc|bandra(?: kurla)?|(?:lower )?parel|worli|malad|turbhe)\b",
    re.I,
)


def clean_location(loc):
    """Drop machine-readable fragments some portals append to location text."""
    if not isinstance(loc, str) or "{" not in loc and "[" not in loc:
        return loc
    parts = []
    for part in re.split(r"\s*\|\s*", loc):
        part = part.strip()
        if not part or part.startswith(("{", "[")) or re.search(r"['\"]\w+['\"]\s*:", part):
            continue
        if part not in parts:
            parts.append(part)
    return " | ".join(parts)


def location_ok(loc):
    return isinstance(loc, str) and bool(MUMBAI.search(clean_location(loc)))


def job_in_scope(job):
    """A feed row is in scope when it is in the Mumbai metro, or an India-remote role (LinkedIn source) that
    Meet can do from Mumbai."""
    if not isinstance(job, dict):
        return False
    return location_ok(job.get("location")) or (job.get("remoteIndia") is True and job.get("workMode") == "Remote")
