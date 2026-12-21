"""Authentication and single-owner enforcement tests."""

from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_owner_login_succeeds(test_env):
    resp = await test_env.client.post(
        "/api/v1/users/login",
        json={"email": "owner@edunotes.dev", "password": "OwnerStrongPassword123!"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert body["user_id"] == 1
    assert len(body["access_token"]) > 20


@pytest.mark.asyncio
async def test_invalid_login_rejected_without_email_enumeration(test_env):
    wrong_password = await test_env.client.post(
        "/api/v1/users/login",
        json={"email": "owner@edunotes.dev", "password": "wrong-password"},
    )
    unknown_email = await test_env.client.post(
        "/api/v1/users/login",
        json={"email": "unknown@example.com", "password": "wrong-password"},
    )
    assert wrong_password.status_code == 401
    assert unknown_email.status_code == 401
    assert wrong_password.json()["error"]["message"] == unknown_email.json()["error"]["message"]


@pytest.mark.asyncio
async def test_public_registration_disabled(test_env):
    resp = await test_env.client.post(
        "/api/v1/users/register",
        json={
            "email": "attacker@example.com",
            "full_name": "Attacker",
            "password": "Password123!",
        },
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_owner_dashboard_protected(test_env):
    anon = await test_env.client.get("/api/v1/owner/dashboard")
    assert anon.status_code == 401

    non_owner = await test_env.client.get("/api/v1/owner/dashboard", headers=test_env.non_owner_headers)
    assert non_owner.status_code == 403

    owner = await test_env.client.get("/api/v1/owner/dashboard", headers=test_env.owner_headers)
    assert owner.status_code == 200
    stats = owner.json()
    assert stats["total_videos"] == 2
    assert stats["published_videos"] == 1
    assert stats["unpublished_videos"] == 1
    assert stats["total_folders"] == 2
