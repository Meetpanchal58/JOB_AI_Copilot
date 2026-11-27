# Career portal coverage V2 — draft implementation

This first increment adds a read-only inventory and browser discovery probe. It does not change production collection or claim new verified sources.

Run inventory: `python collector/portal_probe.py`.
For a reviewed official URL, install Playwright and Chromium, then run
`python collector/portal_probe.py --url https://example.com/careers`.
For Obscura, start a reviewed release locally with `obscura serve --port 9222` (no stealth) and pass `--cdp ws://127.0.0.1:9222`.
Reference: https://github.com/h4ckf0r0day/obscura/blob/main/docs/Use-with-Playwright.md

## Merge gates (not yet satisfied)
- Inventory all 112 original employers, verify regional official portals and permitted collection paths.
- Prioritize RippleHire, TurboHire, PeopleStrong, Avature, BrassRing and custom JS portals. Validate open-source adapter licenses and implementations before reuse.
- Validate pagination, location/date filtering and requisition IDs against official listings. Probe output is discovery evidence, not verified jobs.
- Integrate validated adapters with collector status, retain prior listings on failed refresh, deduplicate and track changes.
- Stop on challenges or restricted paths; investigate official alerts and authorized feeds instead.
- Run fixture tests, full CI, live portal comparisons and Cloud Run staging. Do not merge or deploy before these gates pass.
