"""Which URLs the automation may open.

The browser may only go to (a) the job's own official apply host, (b) the hiring-system domains of
the platform that host belongs to, and (c) the company's configured careers host from
collector/ats_config.json. Everything else is refused, including private and loopback addresses
(SSRF), non-HTTPS schemes and URLs with credentials. Tests may allow http://127.0.0.1 mock portals
through ALLOW_LOCAL_TEST_PORTALS.
"""
from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit, urlunsplit

# Hiring-system domains that a posting on that platform may legitimately redirect between
# (login, SSO hand-off, file upload endpoints).
PLATFORM_DOMAINS: dict[str, tuple[str, ...]] = {
    "workday": ("myworkdayjobs.com", "myworkdaysite.com", "myworkday.com", "workday.com"),
    "greenhouse": ("greenhouse.io", "boards.greenhouse.io", "job-boards.greenhouse.io"),
    "lever": ("lever.co", "jobs.lever.co"),
    "ashby": ("ashbyhq.com", "jobs.ashbyhq.com"),
    "smartrecruiters": ("smartrecruiters.com",),
    "oracle_hcm": ("oraclecloud.com",),
    "successfactors": ("successfactors.com", "successfactors.eu", "sapsf.com", "sapsf.eu"),
    "icims": ("icims.com",),
    "eightfold": ("eightfold.ai",),
}

SAFE_SCHEMES = {"https"}


class URLNotAllowed(ValueError):
    pass


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().rstrip(".")


def registrable_suffix_match(host: str, domain: str) -> bool:
    host, domain = host.lower(), domain.lower().lstrip(".")
    return host == domain or host.endswith("." + domain)


def _is_private_host(host: str) -> bool:
    if host in ("localhost",) or host.endswith(".localhost") or host.endswith(".local") or host.endswith(".internal"):
        return True
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast \
        or ip.is_unspecified


def canonical_url(url: str) -> str:
    """Lower-cased host, no query/fragment, no trailing slash: used for duplicate detection."""
    p = urlsplit(url.strip())
    path = p.path.rstrip("/")
    for suffix in ("/apply", "/application", "/applynow"):
        if path.lower().endswith(suffix):
            path = path[: -len(suffix)]
    return urlunsplit((p.scheme.lower(), (p.hostname or "").lower() + (f":{p.port}" if p.port else ""), path, "", ""))


class URLPolicy:
    def __init__(self, apply_url: str, ats_type: str | None = None, extra_hosts: list[str] | None = None,
                 allow_local: bool = False):
        self.allow_local = allow_local
        self.check_basic(apply_url)
        self.apply_host = host_of(apply_url)
        allowed = {self.apply_host}
        for d in PLATFORM_DOMAINS.get(ats_type or "", ()):
            allowed.add(d)
        for h in extra_hosts or []:
            if h:
                allowed.add(h.lower())
        self.allowed = allowed

    def check_basic(self, url: str) -> None:
        p = urlsplit(url)
        host = (p.hostname or "").lower()
        if self.allow_local and p.scheme == "http" and host in ("127.0.0.1", "localhost"):
            return
        if p.scheme not in SAFE_SCHEMES:
            raise URLNotAllowed(f"only https URLs are allowed (got {p.scheme or 'none'})")
        if p.username or p.password:
            raise URLNotAllowed("URLs with embedded credentials are not allowed")
        if not host or _is_private_host(host):
            raise URLNotAllowed("private, loopback or local addresses are not allowed")

    def is_allowed(self, url: str) -> bool:
        if url.startswith(("about:blank", "data:,")) or url == "about:blank":
            return True
        try:
            self.check_basic(url)
        except URLNotAllowed:
            return False
        h = host_of(url)
        if self.allow_local and h in ("127.0.0.1", "localhost"):
            return True
        return any(registrable_suffix_match(h, d) for d in self.allowed)

    def require(self, url: str) -> str:
        if not self.is_allowed(url):
            raise URLNotAllowed(f"{host_of(url) or url[:60]} is not an approved destination for this application")
        return url
