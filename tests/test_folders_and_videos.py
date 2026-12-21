"""Folder CRUD, video upload/validation, publishing, and public isolation tests."""

from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_folder_crud_and_safe_deletion(test_env):
    # Owner creates folder
    created = await test_env.client.post(
        "/api/v1/folders",
        json={"name": "Algorithms", "description": "Sorting and graphs"},
        headers=test_env.owner_headers,
    )
    assert created.status_code == 201
    folder_id = created.json()["id"]
    assert created.json()["name"] == "Algorithms"

    # Owner renames folder
    renamed = await test_env.client.patch(
        f"/api/v1/folders/{folder_id}",
        json={"name": "Data Structures & Algorithms"},
        headers=test_env.owner_headers,
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Data Structures & Algorithms"

    # Move published video into folder, then delete folder — video MUST remain preserved!
    moved = await test_env.client.patch(
        "/api/v1/videos/1",
        json={"folder_id": folder_id},
        headers=test_env.owner_headers,
    )
    assert moved.status_code == 200
    assert moved.json()["folder_id"] == folder_id

    deleted = await test_env.client.delete(
        f"/api/v1/folders/{folder_id}",
        headers=test_env.owner_headers,
    )
    assert deleted.status_code == 200
    assert 1 in test_env.store.videos
    assert test_env.store.videos[1].folder_id is None


@pytest.mark.asyncio
async def test_unauthorized_folder_mutations_rejected(test_env):
    assert (await test_env.client.post("/api/v1/folders", json={"name": "Hack"})).status_code == 401
    assert (
        await test_env.client.post("/api/v1/folders", json={"name": "Hack"}, headers=test_env.non_owner_headers)
    ).status_code == 403
    assert (await test_env.client.delete("/api/v1/folders/10")).status_code == 401
    assert (
        await test_env.client.delete("/api/v1/folders/10", headers=test_env.non_owner_headers)
    ).status_code == 403


@pytest.mark.asyncio
async def test_owner_video_upload_and_invalid_extension(test_env):
    # Invalid extension rejected
    bad = await test_env.client.post(
        "/api/v1/videos/upload",
        files={"file": ("malware.exe", b"MZ\x90\x00\x03\x00\x00\x00", "application/octet-stream")},
        headers=test_env.owner_headers,
    )
    assert bad.status_code == 400

    # Disguised non-MP4 content rejected by magic bytes check
    fake_mp4 = await test_env.client.post(
        "/api/v1/videos/upload",
        files={"file": ("fake.mp4", b"<html>not a video</html>", "video/mp4")},
        headers=test_env.owner_headers,
    )
    assert fake_mp4.status_code == 400

    # Valid MP4 upload by owner into folder 10
    good = await test_env.client.post(
        "/api/v1/videos/upload",
        data={"folder_id": "10", "title": "Lecture 3 — Loops", "auto_process": "false"},
        files={"file": ("lecture_3.mp4", test_env.mp4_bytes, "video/mp4")},
        headers=test_env.owner_headers,
    )
    assert good.status_code == 201
    body = good.json()
    assert body["title"] == "Lecture 3 — Loops"
    assert body["folder_id"] == 10
    assert body["is_published"] is False  # Always starts private!

    # Public & non-owner cannot upload
    assert (
        await test_env.client.post(
            "/api/v1/videos/upload",
            files={"file": ("x.mp4", test_env.mp4_bytes, "video/mp4")},
            headers=test_env.non_owner_headers,
        )
    ).status_code == 403


@pytest.mark.asyncio
async def test_public_and_private_video_isolation(test_env):
    # Public list returns ONLY published video (id=1), never id=2
    pub_list = await test_env.client.get("/api/v1/public/videos")
    assert pub_list.status_code == 200
    ids = [v["id"] for v in pub_list.json()["items"]]
    assert ids == [1]

    # Public folder list hides folder 11 (contains only unpublished videos!)
    pub_folders = await test_env.client.get("/api/v1/public/folders")
    assert pub_folders.status_code == 200
    assert [f["id"] for f in pub_folders.json()["items"]] == [10]
    assert (await test_env.client.get("/api/v1/public/folders/11")).status_code == 404

    # Public access to published video + transcript + range stream works
    assert (await test_env.client.get("/api/v1/public/videos/1")).status_code == 200
    pub_t = await test_env.client.get("/api/v1/public/videos/1/transcript")
    assert pub_t.status_code == 200
    assert pub_t.json()["segments"][0]["start"] == 12.0

    stream_res = await test_env.client.get(
        "/api/v1/public/videos/1/stream",
        headers={"Range": "bytes=0-31"},
    )
    assert stream_res.status_code == 206
    assert len(stream_res.content) == 32
    assert stream_res.headers["accept-ranges"] == "bytes"

    # Public access to UNPUBLISHED video metadata, transcript, and stream MUST be blocked (404)
    assert (await test_env.client.get("/api/v1/public/videos/2")).status_code == 404
    assert (await test_env.client.get("/api/v1/public/videos/2/transcript")).status_code == 404
    assert (await test_env.client.get("/api/v1/public/videos/2/stream")).status_code == 404
    assert (await test_env.client.get("/api/v1/videos/stream/2")).status_code == 404
    assert (await test_env.client.get("/api/v1/transcripts/2")).status_code == 404

    # Owner short-lived stream token grants preview access ONLY to matching video
    tok_res = await test_env.client.get("/api/v1/videos/2/stream-token", headers=test_env.owner_headers)
    assert tok_res.status_code == 200
    stream_url = tok_res.json()["stream_url"]
    assert (await test_env.client.get(stream_url)).status_code == 200
    # Token cannot be reused for another video id
    wrong_url = stream_url.replace("/stream/2?", "/stream/999?")
    assert (await test_env.client.get(wrong_url)).status_code in (403, 404)

    # Unauthorized publishing rejected
    assert (await test_env.client.post("/api/v1/videos/2/publish")).status_code == 401
    assert (
        await test_env.client.post("/api/v1/videos/2/publish", headers=test_env.non_owner_headers)
    ).status_code == 403
