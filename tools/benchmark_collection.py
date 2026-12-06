"""Compare collector health and independently recorded official job inventories."""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

from collector.portal_probe import CONFIG, retired_names


def identities(row):
    """Match requisitions within one employer, allowing tracked and official IDs."""
    for field in ("reqId", "officialReqId"):
        value = row.get(field)
        if value is not None and str(value).strip():
            yield "id", str(value).strip().casefold()
    for field in ("applyLink", "officialApplicationUrl"):
        value = row.get(field)
        if value:
            url = urlsplit(value)
            if url.scheme == "https" and url.hostname and url.path.strip("/"):
                # Keep query identifiers on employer portals that use a common detail path.
                yield "url", url.hostname, url.path.rstrip("/"), url.query


def recall(company, expected, observed):
    """Score an independently captured, deduplicated eligible inventory for one company."""
    truth = [set(identities(row)) for row in expected]
    if any(not keys for keys in truth):
        raise ValueError(f"{company}: official ground truth requires an application URL or requisition ID")
    truth_keys = set().union(*truth)
    if len(truth_keys) != sum(map(len, truth)):
        raise ValueError(f"{company}: official ground truth contains duplicate identities")
    observed_keys = set().union(*(set(identities(row)) for row in observed))
    missing = [row for row, keys in zip(expected, truth) if not keys & observed_keys]
    return {"eligible": len(expected), "matched": len(expected) - len(missing), "missing": missing}


def audit(registry, statuses, *, jobs=(), truth=None):
    """Map a collection run to all registry rows, retaining explicit unknown and disabled states."""
    retired = retired_names(registry)
    jobs_by_company = defaultdict(list)
    for row in jobs:
        if row.get("status") != "closed":
            jobs_by_company[row["company"]].append(row)
    companies = {}
    for config in registry["companies"]:
        name = config["name"]
        if name in companies:
            raise ValueError(f"Duplicate company {name!r}")
        source = statuses.get(name) or {}
        if name.casefold() in retired:
            state = "retired"
        elif not config.get("enabled", True):
            state = "disabled"
        elif config["type"] == "none":
            state = "unconfigured"
        else:
            state = source.get("state") or "unmeasured"
        apify = source.get("apify_fallback") or {}
        observed = jobs_by_company[name]
        companies[name] = {
            "adapter": config["type"], "state": state,
            "career_url": config.get("supplied_career_url") or config.get("career_url"),
            "reason": source.get("error") or config.get("reason"),
            "native_listed": source.get("listed") if not source.get("active_source") else None,
            "kept_this_run": source.get("kept"),
            "fallback": {
                "active_source": source.get("active_source"),
                "accepted": apify.get("accepted", 0),
                "cached": apify.get("cached"),
                "possibly_truncated": apify.get("possibly_truncated"),
                "error": apify.get("error"),
            },
            **({"observed_open": len(observed),
                "observed_unverified": sum(bool(row.get("liveStatusUnverified")) for row in observed)} if jobs else {}),
        }
        if name in (truth or {}):
            companies[name]["official_recall"] = recall(name, truth[name], observed)
    counts = Counter(row["state"] for row in companies.values())
    active = len(companies) - counts["retired"] - counts["disabled"]
    scored = [row["official_recall"] for row in companies.values() if "official_recall" in row]
    matched = sum(row["matched"] for row in scored)
    eligible = sum(row["eligible"] for row in scored)
    return {
        "registered": len(companies), "active": active, "states": dict(counts),
        "clean_collection_or_empty": counts["ok"] + counts["empty"],
        "employers_with_fallback_rows": sum(row["fallback"]["accepted"] > 0 for row in companies.values()),
        "fallback_rows_accepted_this_run": sum(row["fallback"]["accepted"] for row in companies.values()),
        "official_recall": {"companies": len(scored), "matched": matched, "eligible": eligible,
                            "fraction": matched / eligible if eligible else None},
        "companies": companies,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=CONFIG)
    parser.add_argument("--status", type=Path, required=True, help="Collector status.json or published meta.json")
    parser.add_argument("--jobs", type=Path, help="JSON array of current feed jobs")
    parser.add_argument("--official", type=Path, help="JSON object mapping company names to eligible official jobs")
    args = parser.parse_args()
    if args.official and not args.jobs:
        parser.error("--official requires --jobs")
    registry = json.loads(args.registry.read_text(encoding="utf-8"))
    status = json.loads(args.status.read_text(encoding="utf-8"))
    jobs = json.loads(args.jobs.read_text(encoding="utf-8")) if args.jobs else ()
    truth = json.loads(args.official.read_text(encoding="utf-8")) if args.official else None
    if truth is not None:
        unknown = truth.keys() - {entry["name"] for entry in registry["companies"]}
        if unknown:
            parser.error("Official evidence contains unknown companies: " + ", ".join(sorted(unknown)))
    print(json.dumps(audit(registry, status.get("sources", status), jobs=jobs, truth=truth), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
