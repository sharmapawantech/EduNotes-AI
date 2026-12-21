"""Stage 7 security hardening: config guardrails, rate-limit IP trust, error hygiene, ingest URLs."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.api.dependencies import get_retrieval_service
from app.api.v1.videos import is_allowed_youtube_url
from app.config.settings import Settings
from app.services.exceptions import ExecutionError


# ---------------------------------------------------- production guardrails
def _settings(**overrides):
    base = {
        "application": {"environment": "production"},
        "security": {
            "secret_key": "k8Zq2mV9xTn4RwP7sLd3YhB6cJf1AeUo5GiXz0QvNt8MbWy",
            "allowed_origins": ["https://notes.example.org"],
            # explicit: the test environment exports RATE_LIMIT_ENABLED=false, and env vars merge into nested models
            "rate_limit_enabled": True,
            "allow_public_registration": False,
        },
        "database": {"host": "db", "name": "edunotes", "user": "edu", "password": "S0me-long-random-db-password"},
        "llm": {"provider": "groq", "api_key": "gsk-real-looking-key"},
    }
    for section, values in overrides.items():
        base[section] = {**base.get(section, {}), **values}
    return Settings(_env_file=None, **base)


def test_a_properly_configured_production_deployment_starts():
    assert _settings().application.environment == "production"


@pytest.mark.parametrize(
    "overrides,fragment",
    [
        ({"security": {"secret_key": "replace-with-a-random-32-plus-character-secret"}}, "SECRET_KEY"),
        ({"database": {"password": "replace-with-strong-postgres-password"}}, "DATABASE__PASSWORD"),
        ({"security": {"allowed_origins": ["*"]}}, "ALLOWED_ORIGINS"),
        ({"security": {"allowed_origins": []}}, "ALLOWED_ORIGINS"),
        ({"security": {"rate_limit_enabled": False}}, "RATE_LIMIT_ENABLED"),
        ({"security": {"allow_public_registration": True}}, "PUBLIC_REGISTRATION"),
    ],
)
def test_unsafe_production_configuration_is_rejected(overrides, fragment):
    with pytest.raises(ValidationError, match=fragment):
        _settings(**overrides)


def test_all_production_problems_are_reported_together():
    with pytest.raises(ValidationError) as err:
        _settings(security={"allowed_origins": ["*"], "rate_limit_enabled": False})
    text = str(err.value)
    assert "ALLOWED_ORIGINS" in text and "RATE_LIMIT_ENABLED" in text


def test_development_keeps_working_with_placeholder_values():
    s = _settings(application={"environment": "development"}, security={"allowed_origins": ["*"]})
    assert s.application.environment == "development"


# -------------------------------------------------- rate limit IP trust
async def _login_codes(test_env, monkeypatch, *, trusted: int, headers_for):
    from app.api.rate_limit import get_rate_limiter
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings.security, "rate_limit_enabled", True)
    monkeypatch.setattr(settings.security, "rate_limit_login_per_minute", 3)
    monkeypatch.setattr(settings.security, "trusted_proxy_count", trusted)
    get_rate_limiter().reset()
    codes = []
    try:
        for i in range(6):
            r = await test_env.client.post(
                "/api/v1/users/login", json={"email": "nobody@example.com", "password": "wrong-password"},
                headers=headers_for(i),
            )
            codes.append(r.status_code)
    finally:
        get_rate_limiter().reset()
    return codes


async def test_spoofed_x_forwarded_for_cannot_bypass_the_login_limit(test_env, monkeypatch):
    """Default (no trusted proxy): the header is ignored, so rotating it does not reset the limit."""
    codes = await _login_codes(test_env, monkeypatch, trusted=0, headers_for=lambda i: {"X-Forwarded-For": f"203.0.113.{i}"})
    assert codes[:3] != [429] * 3 and codes[3:] == [429, 429, 429]


async def test_behind_one_proxy_the_address_appended_by_the_proxy_is_used(test_env, monkeypatch):
    # nginx appends the real peer; whatever the client wrote to the left is irrelevant
    codes = await _login_codes(
        test_env, monkeypatch, trusted=1, headers_for=lambda i: {"X-Forwarded-For": f"198.51.100.{i}, 192.0.2.77"}
    )
    assert codes[3:] == [429, 429, 429]


async def test_different_real_clients_behind_the_proxy_are_limited_separately(test_env, monkeypatch):
    codes = await _login_codes(
        test_env, monkeypatch, trusted=1, headers_for=lambda i: {"X-Forwarded-For": f"10.0.0.{i}"}
    )
    assert 429 not in codes


async def test_owner_heavy_operations_are_rate_limited_but_normal_owner_calls_are_not(test_env, monkeypatch):
    from app.api.rate_limit import get_rate_limiter
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings.security, "rate_limit_enabled", True)
    monkeypatch.setattr(settings.security, "rate_limit_owner_heavy_per_minute", 2)
    get_rate_limiter().reset()
    try:
        heavy = [
            (await test_env.client.post("/api/v1/videos/1/summary", headers=test_env.owner_headers)).status_code
            for _ in range(4)
        ]
        normal = [
            (await test_env.client.get("/api/v1/videos", headers=test_env.owner_headers)).status_code for _ in range(6)
        ]
    finally:
        get_rate_limiter().reset()
    assert heavy[2:] == [429, 429] and heavy[:2] == [200, 200]
    assert normal == [200] * 6


# ----------------------------------------------------------- error hygiene
class _ExplodingRetrieval:
    async def retrieve(self, **_):
        raise ExecutionError("Retrieval failed: GroqError key gsk_SECRET at https://internal/", service_name="retrieval")


async def test_visitors_never_see_internal_error_details(test_env):
    test_env.app.dependency_overrides[get_retrieval_service] = lambda: _ExplodingRetrieval()
    r = await test_env.client.post("/api/v1/chat", json={"query": "hello there", "video_id": 1})
    body = r.json()
    assert r.status_code >= 500
    assert "gsk_SECRET" not in r.text and "internal" not in body["error"]["message"].lower()
    assert body["request_id"], "the request id lets the operator find the real reason in the logs"


# -------------------------------------------------------------- ingest URL
@pytest.mark.parametrize(
    "url,ok",
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", True),
        ("https://youtu.be/dQw4w9WgXcQ", True),
        ("https://m.youtube.com/shorts/abc123", True),
        ("http://www.youtube.com/watch?v=abc", False),
        ("file:///etc/passwd", False),
        ("https://169.254.169.254/latest/meta-data/", False),
        ("https://localhost:8000/admin", False),
        ("https://youtube.com.evil.example/watch?v=abc", False),
        ("https://evil.example/?u=https://youtube.com/watch?v=abc", False),
        ("https://user:pass@www.youtube.com/watch?v=abc", False),
        ("https://www.youtube.com:8443/watch?v=abc", False),
        ("", False),
        ("not a url", False),
    ],
)
def test_youtube_url_allow_list(url, ok):
    assert is_allowed_youtube_url(url) is ok


async def test_youtube_endpoint_rejects_bad_urls_before_downloading(test_env, monkeypatch):
    import sys
    import types

    def _must_not_run(*a, **k):
        raise AssertionError("downloader must not be called for a rejected URL")

    # stub module: keeps the test independent of whisper/yt-dlp being installed
    fake = types.ModuleType("legacy_ai.youtube_ingest")
    fake.download_youtube_video = _must_not_run
    monkeypatch.setitem(sys.modules, "legacy_ai.youtube_ingest", fake)
    for bad in ("http://169.254.169.254/latest", "file:///etc/passwd", "https://evil.example/watch?v=1"):
        r = await test_env.client.post("/api/v1/videos/youtube", params={"youtube_url": bad}, headers=test_env.owner_headers)
        assert r.status_code == 400, bad
    anon = await test_env.client.post("/api/v1/videos/youtube", params={"youtube_url": "https://youtu.be/abc"})
    assert anon.status_code in (401, 403)
