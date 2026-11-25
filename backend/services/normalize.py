"""Deterministic field classification and value normalization.

classify() maps a form label to a semantic category using a fixed keyword table. Anything it can't
place is left to the LLM classifier (if configured) or to you.
"""
from __future__ import annotations

import datetime as dt
import re
from difflib import SequenceMatcher

from backend.schemas.forms import FieldOption, Sensitivity

# (category, regex, sensitivity). Order matters: first match wins.
CATEGORY_RULES: list[tuple[str, str, Sensitivity]] = [
    ("password", r"\bpassword\b|\bpasscode\b|verify password", "credential"),
    ("otp", r"\botp\b|one[- ]time|verification code|security code|(?:security|verification|login) pin\b|^pin(?: pin)?$", "credential"),
    ("declaration", r"i (hereby )?(certify|declare|confirm|acknowledge|agree|consent|understand)|terms (and|&) conditions|"
                    r"privacy (policy|notice|statement)|\bconsent\b|attest|accurate and complete|true and correct|"
                    r"electronic signature|e-?signature|background (check|verification) (consent|authori)",
     "declaration"),
    ("gender", r"\bgender\b|\bsex\b|pronoun", "sensitive"),
    ("ethnicity", r"race|ethnic|caste|tribe", "sensitive"),
    ("disability", r"disab|handicap|impairment|accommodation", "sensitive"),
    ("veteran", r"veteran|military|armed forces|protected veteran", "sensitive"),
    ("religion", r"religio", "sensitive"),
    ("marital_status", r"marital", "sensitive"),
    ("date_of_birth", r"date of birth|\bdob\b|birth ?date|\bage\b", "sensitive"),
    ("nationality", r"nationality|citizenship", "sensitive"),
    ("national_id", r"\bpan\b|aadhaa?r|passport|social security|\bssn\b|national id", "sensitive"),
    ("criminal", r"convict|criminal|offen[cs]e", "sensitive"),
    ("reason_for_change", r"(?:reason|why).{0,35}(?:switch|(?:job|career) change|chang(?:e|ing) (?:jobs|roles)|"
                          r"leav(?:e|ing) (?:your |the )?(?:current |last |previous )?(?:job|role|company|employer))|reason for leaving",
     "normal"),
    ("hiring_team_message", r"(?:message|note).{0,20}(?:hiring (?:team|manager)|recruiter)|message to employer", "normal"),
    ("company_interest", r"why.{0,35}(?:want to (?:work|join|apply)|interested in|applying (?:for|to))|"
                         r"what interests you (?:about|in)", "normal"),
    ("salary_current", r"current (ctc|salary|compensation|package|base)|present (ctc|salary)|last drawn", "volatile"),
    ("salary_expected", r"expected (ctc|salary|compensation|package)|salary expectation|desired (salary|pay)|"
                        r"compensation expectation", "volatile"),
    ("notice_period", r"notice period|how soon can you (join|start)|serving notice|joining time", "volatile"),
    ("start_date", r"(earliest|available|availability).{0,20}(start|join)|start date|date available", "volatile"),
    ("preferred_location", r"prefer(red)? (city|location|work location)|which (city|location) would you prefer|"
                           r"location preference", "normal"),
    ("first_name", r"first name|given name|forename|\bfname\b", "normal"),
    ("middle_name", r"middle name", "normal"),
    ("last_name", r"last name|family name|surname|\blname\b", "normal"),
    ("preferred_name", r"preferred name|nick ?name", "normal"),
    ("full_name", r"^(your )?(full )?name\b|full name|legal name", "normal"),
    ("email", r"e-?mail", "normal"),
    ("phone_country_code", r"country (phone )?code|phone country|dial(ing)? code", "normal"),
    ("phone_type", r"phone (device )?type", "normal"),
    ("phone", r"phone|mobile|contact number|cell", "normal"),
    ("address_line1", r"address( line)? ?1|street|^address$", "normal"),
    ("address_line2", r"address( line)? ?2", "normal"),
    ("postal_code", r"postal|zip|pin ?code", "normal"),
    ("city", r"\bcity\b|town", "normal"),
    ("state", r"\bstate\b|province|region", "normal"),
    ("country", r"\bcountry\b", "normal"),
    ("current_location", r"current location|where are you (based|located)|location", "normal"),
    ("linkedin", r"linkedin", "normal"),
    ("github", r"github", "normal"),
    ("portfolio", r"portfolio|personal (web)?site|website|blog", "normal"),
    ("resume", r"resume|\bcv\b|curriculum", "normal"),
    ("cover_letter", r"cover letter", "normal"),
    ("current_employer", r"current (employer|company|organi[sz]ation)|company name|employer", "normal"),
    ("current_title", r"current (job )?(title|designation|role|position)|job title|designation", "normal"),
    ("years_experience", r"years of (relevant |total |work |professional )?experience|total experience|"
                         r"how many years|experience \(years\)|work experience", "normal"),
    ("work_authorization", r"(legally )?(authori[sz]ed|eligible|permitted) to work|work (permit|authori[sz]ation)|"
                           r"right to work", "normal"),
    ("sponsorship", r"sponsor", "normal"),
    ("relocation", r"relocat", "normal"),
    ("work_mode", r"hybrid|remote|on-?site|work from office", "normal"),
    ("previously_employed", r"(previously|ever) (been )?(employed|worked)|former employee|worked (here|for us) before",
     "normal"),
    ("referral", r"referr|referred by|employee referral", "normal"),
    ("source", r"how did you (hear|find|learn)|source of (application|hire)|where did you (hear|see)", "normal"),
    ("education_degree", r"degree|qualification", "normal"),
    ("education_school", r"school|university|college|institution", "normal"),
    ("education_field", r"field of study|major|discipline|speciali[sz]ation", "normal"),
    ("graduation_year", r"graduat(ion|ed)|year of passing|passing year", "normal"),
    ("terms_sms", r"text messages|sms", "normal"),
]

_COMPILED = [(c, re.compile(rx, re.I), s) for c, rx, s in CATEGORY_RULES]


def normalize_question(text: str) -> str:
    t = re.sub(r"[*:?()\[\]]", " ", (text or "").lower())
    t = re.sub(r"\b(please|kindly|enter|select|provide|your|the|a|an|required|optional)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()[:400]


def classify(label: str, name: str | None = None, ftype: str | None = None) -> tuple[str | None, Sensitivity]:
    text = " ".join(x for x in (label, name or "") if x)
    if ftype == "file":
        if re.search(r"cover", text, re.I):
            return "cover_letter", "normal"
        return "resume", "normal"
    if ftype == "password":
        return "password", "credential"
    for cat, rx, sens in _COMPILED:
        if rx.search(text):
            return cat, sens
    return None, "normal"


# ---------------------------------------------------------------- value normalization
def digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def normalize_phone(number: str, country_code: str | None, want: str = "national") -> str:
    d = digits(number)
    cc = digits(country_code or "")
    if cc and d.startswith(cc) and len(d) > 10:
        d = d[len(cc):]
    if want == "e164" and cc:
        return f"+{cc}{d}"
    return d


def normalize_date(value: str, fmt: str = "%Y-%m-%d") -> str | None:
    for f in ("%Y-%m-%d", "%Y-%m", "%d/%m/%Y", "%m/%d/%Y", "%d %b %Y", "%b %Y", "%B %Y"):
        try:
            d = dt.datetime.strptime(value.strip(), f)
            return d.strftime(fmt)
        except ValueError:
            continue
    return None


def money_to_units(amount: float, unit: str) -> str:
    """Express an annual INR amount in the unit a form asks for: rupees, lakhs (LPA) or crores."""
    unit = unit.lower()
    if "lakh" in unit or "lpa" in unit or unit == "l":
        v = amount / 1e5
    elif "crore" in unit or unit == "cr":
        v = amount / 1e7
    elif "month" in unit:
        v = amount / 12
    else:
        v = amount
    return f"{v:.2f}".rstrip("0").rstrip(".")


def detect_money_unit(label: str) -> str:
    t = label.lower()
    if re.search(r"lakh|lpa|\bl\b|in lacs", t):
        return "lakh"
    if "crore" in t:
        return "crore"
    if re.search(r"month", t):
        return "month"
    return "rupees"


def years_for_field(years: float, label: str, options: list[FieldOption]) -> str:
    """Express verified experience in the form's format, never rounding up past a band boundary."""
    if options:
        best = match_range_option(years, options)
        if best:
            return best
    if re.search(r"month", label, re.I):
        return str(int(round(years * 12)))
    whole = int(years)  # floor: "2.5 years" -> "2" for integer-only inputs
    return f"{years:g}" if re.search(r"decimal|e\.g\.\s*\d+\.\d", label, re.I) else str(whole)


def match_range_option(years: float, options: list[FieldOption]) -> str | None:
    """Pick the experience band containing `years`. Bands are read as [low, high); if none matches that way
    (e.g. a closed "3-5" with exactly 5.0 and no "5+" option), the inclusive reading is used."""
    def bands(inclusive: bool) -> str | None:
        for o in options:
            t = o.label.lower()
            m = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)", t)
            if m:
                lo, hi = float(m.group(1)), float(m.group(2))
                if lo <= years < hi or (inclusive and years == hi):
                    return o.label
                continue
            m = re.search(r"(less than|under|<)\s*(\d+(?:\.\d+)?)", t)
            if m and years < float(m.group(2)):
                return o.label
            m = re.search(r"(\d+(?:\.\d+)?)\s*\+|(more than|over|above)\s*(\d+(?:\.\d+)?)", t)
            if m and years >= float(m.group(1) or m.group(3)):
                return o.label
        return None
    return bands(False) or bands(True)


YES = re.compile(r"^\s*(yes|y|true|i am|i do|i will|i have)\b", re.I)
NO = re.compile(r"^\s*(no|n|false|i am not|i do not|i don't|i will not|i won't)\b", re.I)


def match_option(value: str, options: list[FieldOption]) -> str | None:
    """Pick the option that means the same as value. Returns the option label or None (never a guess)."""
    if not options:
        return value
    v = (value or "").strip().lower()
    if not v:
        return None
    labels = [o.label for o in options if o.label and not re.fullmatch(r"(select( one)?|choose.*|--+|please select)\W*",
                                                                          o.label.strip(), re.I)]
    for lab in labels:
        if lab.strip().lower() == v or (next((o.value for o in options if o.label == lab), None) or "").lower() == v:
            return lab
    if YES.match(v) or NO.match(v):
        want = YES if YES.match(v) else NO
        hits = [lab for lab in labels if want.match(lab)]
        if len(hits) == 1:
            return hits[0]
    contains = [lab for lab in labels if v in lab.lower() or lab.lower() in v]
    if len(contains) == 1:
        return contains[0]
    scored = sorted(((SequenceMatcher(None, v, lab.lower()).ratio(), lab) for lab in labels), reverse=True)
    if scored and scored[0][0] >= 0.85 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.1):
        return scored[0][1]
    return None


def yes_no(flag: bool | None) -> str | None:
    if flag is None:
        return None
    return "Yes" if flag else "No"


def checkbox_checked(value: str) -> bool:
    return value.strip().lower() in ("yes", "true", "checked", "1", "on", "y")
