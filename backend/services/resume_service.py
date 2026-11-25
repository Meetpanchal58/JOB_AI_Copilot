"""Builds the resume file for one application: tailored (Technical Skills only) or the original.

Files land in private/generated_resumes/ as <Name>_<CompanyShort>_<DA|BA|DS>.pdf, the same naming the feed
page uses. Each version is recorded with its SHA-256 so the uploader and the submission guard can verify
that the file uploaded is exactly the one you reviewed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from uuid import uuid4

from backend.agents.resume_tailor import tailor_skills
from backend.config import get_settings
from backend.database import repositories as repo
from backend.llm.provider import Budget
from backend.llm.schemas import JobAnalysis
from backend.services.applicant_profile import base_resume_hash, load_base_resume, load_profile
from backend.services.resume_generator import render_pdf, sha256_file

CO_SHORT: dict[str, str] = json.loads(r'''{"jpmorganchase":"JPMC","jpmorgan chase":"JPMC","jpmorgan":"JPMC","morgan stanley":"MS","s&p global":"SPGlobal","procter & gamble":"PG","p&g":"PG","colgate-palmolive":"Colgate","general mills":"GeneralMills","nielseniq":"NIQ","johnson & johnson":"JNJ","jio platforms":"Jio","jiostar":"JioStar","reliance retail":"Reliance","media.net":"MediaNet","netcore cloud":"Netcore","american express":"Amex","goldman sachs":"GS","bank of america":"BofA","deutsche bank":"DB","bnp paribas":"BNP","standard chartered":"StanChart","hdfc bank":"HDFC","icici bank":"ICICI","kotak mahindra bank":"Kotak","axis bank":"Axis","bajaj finance":"BajajFin","idfc first bank":"IDFC","hindustan unilever":"HUL","godrej consumer products":"GCPL","asian paints":"AsianPaints","diageo india":"Diageo","l'oreal india":"LOreal","mahindra & mahindra":"Mahindra","bajaj finserv":"BajajFinserv","tata consumer products":"TCPL","aditya birla capital":"ABCL","ab inbev":"ABInBev","walmart global tech":"Walmart","zomato & blinkit (eternal)":"Zomato","info edge (naukri)":"InfoEdge","optum (unitedhealth)":"Optum","policybazaar (pb fintech)":"Policybazaar","bajaj allianz (general & life)":"BajajAllianz","tata digital (tata neu)":"TataNeu","transunion cibil":"TransUnion","kotak mahindra bank (incl. kotak securities)":"Kotak","reliance retail (jiomart, ajio)":"Reliance","l'oréal india":"LOreal","hdfc ergo":"HDFCErgo","hdfc life":"HDFCLife","icici lombard":"ICICILombard","icici prudential life":"ICICIPru","axis max life":"AxisMaxLife","sbi card":"SBICard","l&t finance":"LTFinance","marks & spencer":"MandS","h&m":"HM","dbs bank":"DBS","wells fargo":"WellsFargo","bharti airtel":"Airtel","urban company":"UrbanCompany","tata capital":"TataCapital","angel one":"AngelOne","pernod ricard":"PernodRicard","ralph lauren":"RalphLauren","novo nordisk":"NovoNordisk","coca-cola":"CocaCola","sainsbury's":"Sainsburys","lowe's":"Lowes","makemytrip":"MakeMyTrip"}''')


def co_short(company: str) -> str:
    k = (company or "").lower().strip()
    if k in CO_SHORT:
        return CO_SHORT[k]
    w = re.sub(r"[^A-Za-z0-9 ]+", "", company or "").strip().split()
    return w[0] if w else "Company"


def role_short(title: str) -> str:
    t = (title or "").lower()
    if re.search(r"business analy", t):
        return "BA"
    if re.search(r"data scien|machine learning|\bml\b|decision scien|applied ai|genai|\bai\b|\bllm", t):
        return "DS"
    return "DA"


def name_prefix(resume: dict[str, Any]) -> str:
    n = str(resume.get("name") or "My")
    return re.sub(r"[^A-Za-z0-9]", "", "".join(w[:1].upper() + w[1:].lower() for w in n.split())) or "My"


def file_name(resume: dict[str, Any], job: dict[str, Any]) -> str:
    return f"{name_prefix(resume)}_{co_short(job.get('company', ''))}_{role_short(job.get('title', ''))}.pdf"


def _job_dir(job: dict[str, Any]) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", str(job.get("id", "job")))[:80]
    return get_settings().resumes_dir / safe


def build_original(job: dict[str, Any]) -> dict[str, Any]:
    base = load_base_resume()
    if base is None:
        raise FileNotFoundError("private/base_resume.json is missing")
    priv = get_settings().private_path
    supplied = priv / "original_resume.pdf"
    out = _job_dir(job) / uuid4().hex / file_name(base, job)
    if supplied.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(supplied.read_bytes())
        info = {"path": str(out), "sha256": sha256_file(out), "pages": None}
    else:
        info = render_pdf(base, out)
    return repo.add_resume_version(job_id=job.get("id"), kind="original", file_name=out.name, file_path=str(out),
                                   sha256=info["sha256"], base_sha256=base_resume_hash(base),
                                   skills=base.get("skills", []), report={"note": "original resume, unchanged"})


def build_tailored(job: dict[str, Any], analysis: JobAnalysis, *, budget: Budget | None = None,
                   app_id: int | None = None) -> dict[str, Any]:
    base = load_base_resume()
    if base is None:
        raise FileNotFoundError("private/base_resume.json is missing")
    profile = load_profile()
    tailored, report = tailor_skills(base, analysis, profile.approved_extra_skills, budget=budget, app_id=app_id,
                                     jd_text=str(job.get("descriptionText") or ""),
                                     use_llm=profile.allow_llm_processing)
    out = _job_dir(job) / uuid4().hex / file_name(base, job)
    info = render_pdf(tailored, out)
    report = {**report, "pages": info["pages"], "scale": info["scale"]}
    return repo.add_resume_version(job_id=job.get("id"), kind="tailored", file_name=out.name, file_path=str(out),
                                   sha256=info["sha256"], base_sha256=base_resume_hash(base),
                                   skills=tailored["skills"], report=report)


def is_allowed_upload(path: str, expected_sha: str) -> bool:
    """Uploads are limited to files inside private/generated_resumes whose hash matches the reviewed version."""
    p = Path(path).resolve()
    root = get_settings().resumes_dir.resolve()
    try:
        p.relative_to(root)
    except ValueError:
        return False
    return p.is_file() and p.suffix.lower() == ".pdf" and sha256_file(p) == expected_sha
