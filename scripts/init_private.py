#!/usr/bin/env python3
"""Set up the private/ folder (gitignored) that holds your resume, profile, database and browser profile.

    python scripts/init_private.py                                  # create folders and profile if missing
    python scripts/init_private.py --resume path/to/base_resume.json  # copy your base resume into private/
    python scripts/init_private.py --resume-pdf path/to/resume.pdf    # your original PDF, used as-is when you
                                                                      # choose "original resume"
    python scripts/init_private.py --store-api-key                  # save your LLM API key in the OS keyring
    python scripts/init_private.py --rebuild-profile                # regenerate the profile from the resume

A legacy web/config/base_resume.json (from the old static page) is moved into private/ automatically.
Nothing here sends data anywhere.
"""
from __future__ import annotations

import argparse
import getpass
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--resume", help="your base resume JSON (same shape as web/config/base_resume.example.json)")
    ap.add_argument("--resume-pdf", help="your original resume PDF")
    ap.add_argument("--store-api-key", action="store_true", help="prompt for the LLM API key and store it in the "
                                                                  "OS keyring")
    ap.add_argument("--rebuild-profile", action="store_true", help="overwrite private/applicant_profile.json")
    args = ap.parse_args()

    from backend.config import get_settings
    from backend.services.applicant_profile import base_resume_path, bootstrap

    s = get_settings()
    s.ensure_dirs()
    if args.resume:
        src = Path(args.resume)
        json.loads(src.read_text(encoding="utf-8"))  # fail early on invalid JSON
        shutil.copy(src, base_resume_path())
        base_resume_path().chmod(0o600)
        print(f"Copied your resume to {base_resume_path()}")
    if args.resume_pdf:
        dst = s.private_path / "original_resume.pdf"
        shutil.copy(args.resume_pdf, dst)
        dst.chmod(0o600)
        print(f"Copied your original PDF to {dst}")
    for msg in bootstrap(force=args.rebuild_profile):
        print(msg)
    if args.store_api_key:
        from backend.security.secrets import store_llm_api_key

        key = getpass.getpass("LLM API key (input hidden): ").strip()
        if key:
            store_llm_api_key(key)
            print("Stored in the OS keyring (service 'meet-role-feed', user 'llm').")
    print(f"Private data lives in {s.private_path} (gitignored).")


if __name__ == "__main__":
    main()
