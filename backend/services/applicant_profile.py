"""Load, save and bootstrap the private applicant profile and base resume.

Both files live in private/ (gitignored, never served as static files):
  private/base_resume.json       verified resume content (same shape as web/config/base_resume.example.json)
  private/applicant_profile.json extra facts for application forms
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from backend.config import ROOT, get_settings
from backend.schemas.profile import ApplicantProfile, Education, Employment, parse_month


def base_resume_path() -> Path:
    return get_settings().private_path / "base_resume.json"


def profile_path() -> Path:
    return get_settings().private_path / "applicant_profile.json"


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:  # pragma: no cover - Windows
        pass


def migrate_legacy_resume() -> str | None:
    """Move web/config/base_resume.json (publicly served in v1) into private/. Returns a message if moved."""
    legacy = ROOT / "web" / "config" / "base_resume.json"
    target = base_resume_path()
    if legacy.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix="legacy-base-resume-", suffix=".json",
                                             delete=False) as backup:
                destination = Path(backup.name)
        else:
            destination = target
        shutil.move(str(legacy), destination)
        return f"Moved {legacy.relative_to(ROOT)} to {destination} so it is no longer web-served."
    return None


def load_base_resume() -> dict[str, Any] | None:
    p = base_resume_path()
    if not p.exists():
        return None
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("skills"), list):
        raise ValueError("private/base_resume.json is not a valid resume document")
    return data


def base_resume_hash(data: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def save_base_resume(data: dict[str, Any]) -> None:
    if not isinstance(data.get("name"), str) or not data["name"].strip():
        raise ValueError("The base resume JSON needs a name.")
    for section in ("contact", "skills", "experience", "projects", "education"):
        entries = data.get(section, [])
        if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
            raise ValueError(f"The resume section {section} must be a list of objects.")
    skills = data.get("skills")
    if not skills or any(not isinstance(section.get("items"), list) or
                         any(not isinstance(item, str) for item in section["items"]) for section in skills):
        raise ValueError("Add a Technical Skills section using the base resume template.")
    for entry in data.get("experience", []) + data.get("projects", []):
        bullets = entry.get("bullets", [])
        if not isinstance(bullets, list) or any(not isinstance(bullet, dict) for bullet in bullets):
            raise ValueError("Resume experience and project bullets must be lists of objects.")
    profile = profile_from_resume(data)
    _atomic_write(base_resume_path(), json.dumps(data, ensure_ascii=False, indent=2))
    if not profile_path().exists():
        save_profile(profile)


def load_profile() -> ApplicantProfile:
    p = profile_path()
    if p.exists():
        return ApplicantProfile.model_validate_json(p.read_text(encoding="utf-8"))
    resume = load_base_resume()
    return profile_from_resume(resume) if resume else ApplicantProfile()


def save_profile(profile: ApplicantProfile) -> None:
    _atomic_write(profile_path(), profile.model_dump_json(indent=2))


def _contact(resume: dict[str, Any]) -> dict[str, str | None]:
    out: dict[str, str | None] = {"email": None, "phone": None, "linkedin": None, "github": None, "city": None,
                                  "portfolio": None}
    for c in resume.get("contact") or []:
        text, url = str(c.get("text") or ""), str(c.get("url") or "")
        if url.startswith("mailto:") or re.fullmatch(r"[^@\s]+@[^@\s]+\.\w+", text):
            out["email"] = url[7:] if url.startswith("mailto:") else text
        elif "linkedin.com" in url:
            out["linkedin"] = url
        elif "github.com" in url:
            out["github"] = url
        elif re.fullmatch(r"\+?[\d\s\-()]{8,}", text):
            out["phone"] = text
        elif url.startswith("https://"):
            out["portfolio"] = url
        elif text and not url:
            out["city"] = text.split(",")[0].strip()
    return out


def profile_from_resume(resume: dict[str, Any]) -> ApplicantProfile:
    """Pre-fill a profile from verified resume content. Anything the resume does not state stays null."""
    name = str(resume.get("name") or "").strip()
    parts = [p.capitalize() if p.isupper() else p for p in name.split()]
    c = _contact(resume)
    phone, cc = c["phone"], None
    if phone:
        m = re.match(r"\s*(\+\d{1,3})[\s-]*(.*)", phone)
        if m:
            cc, phone = m.group(1), re.sub(r"\D", "", m.group(2))
        else:
            phone = re.sub(r"\D", "", phone)
    employment: list[Employment] = []
    for e in resume.get("experience") or []:
        heading = str(e.get("heading") or "")
        title, _, rest = heading.partition("·")
        employer, _, city = rest.rpartition(",") if "," in rest else (rest, "", "")
        dates = str(e.get("dates") or "")
        bits = re.split(r"\s*[–-]\s*", dates)
        start = parse_month(bits[0]) if bits else None
        current = len(bits) > 1 and bool(re.search(r"present|current|now", bits[1], re.I))
        end = None if current or len(bits) < 2 else parse_month(bits[1])
        if start:
            employment.append(Employment(employer=employer.strip() or rest.strip(), title=title.strip(),
                                         city=city.strip() or None, start=start, end=end, current=current))
    education: list[Education] = []
    for ed in resume.get("education") or []:
        left, right = str(ed.get("left") or ""), str(ed.get("right") or "")
        degree, _, inst = left.partition("—")
        inst, _, grade = inst.partition("|")
        years = [int(y) for y in re.findall(r"(19\d{2}|20\d{2})", right)]
        education.append(Education(degree=degree.strip(), institution=inst.strip(), grade=grade.strip() or None,
                                   start_year=years[0] if years else None,
                                   end_year=years[1] if len(years) > 1 else None,
                                   in_progress=bool(re.search(r"progress|pursuing", right, re.I))))
    cur = next((e for e in employment if e.current), None)
    return ApplicantProfile(
        first_name=parts[0] if parts else None, last_name=parts[-1] if len(parts) > 1 else None,
        middle_name=" ".join(parts[1:-1]) or None,
        email=c["email"], phone=phone, phone_country_code=cc, city=c["city"],
        country="India" if (cc == "+91" or (c["city"] or "").lower() in {"mumbai", "pune", "bengaluru"}) else None,
        linkedin=c["linkedin"], github=c["github"], portfolio=c["portfolio"],
        current_employer=cur.employer if cur else None, current_title=cur.title if cur else None,
        employment=employment, education=education,
    )


def bootstrap(force: bool = False) -> list[str]:
    """Create private/ files on first run. Never overwrites an existing profile unless force=True."""
    msgs: list[str] = []
    s = get_settings()
    s.ensure_dirs()
    moved = migrate_legacy_resume() if not s.allow_local_test_portals else None
    if moved:
        msgs.append(moved)
    resume = load_base_resume()
    if resume is None:
        msgs.append("No private/base_resume.json yet. Copy web/config/base_resume.example.json there and fill it in.")
        return msgs
    if force or not profile_path().exists():
        save_profile(profile_from_resume(resume))
        msgs.append("Created private/applicant_profile.json from your base resume. Fill in the null fields "
                    "(CTC, notice period, address, work authorization) on the Profile tab.")
    return msgs


def redacted_profile_for_llm(profile: ApplicantProfile) -> dict[str, Any]:
    """The subset of the profile an external LLM may see: no name, contact details, address or compensation."""
    yrs = profile.total_experience_years()
    return {
        "current_title": profile.current_title, "current_employer": profile.current_employer,
        "total_experience_years": yrs,
        "employment": [{"employer": e.employer, "title": e.title, "start": e.start, "end": e.end, "current": e.current}
                       for e in profile.employment],
        "education": [e.model_dump(exclude={"grade"}) for e in profile.education],
        "preferred_locations": profile.preferences.preferred_locations,
        "open_to_relocation": profile.preferences.open_to_relocation,
        "work_mode": profile.preferences.work_mode,
    }
