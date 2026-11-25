import pytest

from backend.security.url_policy import URLNotAllowed, URLPolicy, canonical_url


def test_allowed_hosts():
    p = URLPolicy("https://acme.wd3.myworkdayjobs.com/en-US/careers/job/R1", "workday", ["careers.acme.com"])
    assert p.is_allowed("https://acme.wd3.myworkdayjobs.com/en-US/careers/apply")
    assert p.is_allowed("https://other.wd5.myworkdayjobs.com/x"), "Workday platform domain"
    assert p.is_allowed("https://careers.acme.com/jobs")
    assert not p.is_allowed("https://evil.example.com/")
    assert not p.is_allowed("https://myworkdayjobs.com.evil.com/")


@pytest.mark.parametrize("url", ["http://acme.com/", "file:///etc/passwd", "https://127.0.0.1/", "https://10.0.0.5/",
                                 "https://169.254.169.254/latest/meta-data", "https://localhost/",
                                 "https://user:pass@acme.com/", "javascript:alert(1)"])
def test_ssrf_and_schemes_blocked(url):
    p = URLPolicy("https://jobs.lever.co/acme/1", "lever")
    assert not p.is_allowed(url)
    with pytest.raises(URLNotAllowed):
        p.require(url)


def test_bad_apply_url_rejected():
    with pytest.raises(URLNotAllowed):
        URLPolicy("http://jobs.lever.co/acme/1", "lever")


def test_canonical():
    assert canonical_url("https://Jobs.Lever.co/acme/1/apply?x=1#y") == "https://jobs.lever.co/acme/1"
