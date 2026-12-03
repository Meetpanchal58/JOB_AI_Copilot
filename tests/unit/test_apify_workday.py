import json
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

import pytest

from collector import apify_workday


def test_actor_request_uses_bearer_auth_and_published_batch_schema(monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "test-token")

    class Opener:
        def open(self, request, timeout):
            url = urlsplit(request.full_url)
            assert request.get_header("Authorization") == "Bearer test-token"
            assert parse_qs(url.query) == {"timeout": ["10"], "maxTotalChargeUsd": ["0.02"]}
            assert json.loads(request.data) == {
                "companies": ["One", "Two"], "countries": ["IN"],
                "locations": ["Mumbai", "Navi Mumbai", "Thane"],
                "postedWithinDays": 8, "descriptionPreview": False, "maxItems": 600,
            }
            assert timeout == 10
            return BytesIO(b'[{"source": "workday", "title": "Analyst"}]')

    monkeypatch.setattr(apify_workday.urllib.request, "build_opener", lambda _: Opener())
    assert apify_workday.fetch(["One", "Two"], 8, 10) == [{"source": "workday", "title": "Analyst"}]


def test_invalid_actor_response_is_rejected(monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "test-token")

    class Opener:
        def open(self, request, timeout):
            return BytesIO(b'[{"error": "provider error"}]')

    monkeypatch.setattr(apify_workday.urllib.request, "build_opener", lambda _: Opener())
    with pytest.raises(ValueError, match="Invalid Apify response"):
        apify_workday.fetch(["One"], 8, 10)
