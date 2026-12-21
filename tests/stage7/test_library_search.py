"""Global knowledge search: service + public endpoint against a real PostgreSQL."""

from __future__ import annotations

import pytest

from app.api.dependencies import get_retrieval_service
from app.gateways.exceptions import GatewayExecutionError
from app.services.retrieval_service import RetrievalService
from rag_support import make_gateway

NORMAL_FORMS = "first normal form requires atomic column values and no repeating groups in a table"
JOINS = "an inner join returns only the rows that have matching values in both tables"
NETWORK = "the tcp three way handshake opens a reliable connection using syn and ack"


class _GatewayManager:
    def __init__(self, gateway) -> None:
        self._gateway = gateway

    async def get_gateway(self, _type):
        return self._gateway


def _add_folder(db, folder_id: int, name: str) -> None:
    db.execute("INSERT INTO folders (id, name, created_at, updated_at) VALUES (:i, :n, now(), now())", i=folder_id, n=name)


def _add_video(db, vid: int, title: str, *, published: bool, folder_id: int | None = None, description: str | None = None):
    db.execute(
        "INSERT INTO videos (id, filename, title, description, status, is_published, folder_id, created_at, updated_at) "
        "VALUES (:i, 'f.mp4', :t, :d, 'ready', :p, :f, now(), now())",
        i=vid, t=title, d=description, p=published, f=folder_id,
    )


@pytest.fixture
def library(db):
    _add_folder(db, 1, "Databases")
    _add_folder(db, 2, "Networking")
    _add_video(db, 1, "Database Normalization", published=True, folder_id=1, description="Normal forms explained")
    _add_video(db, 2, "SQL Joins", published=True, folder_id=1)
    _add_video(db, 3, "Computer Networks", published=True, folder_id=2)
    _add_video(db, 10, "Private Draft", published=False, folder_id=1, description="normalization notes (draft)")
    segments = [
        {"video_id": 1, "title": "Database Normalization", "text": NORMAL_FORMS, "start": 60, "end": 120},
        {"video_id": 2, "title": "SQL Joins", "text": JOINS, "start": 30, "end": 90},
        {"video_id": 3, "title": "Computer Networks", "text": NETWORK, "start": 100, "end": 220},
        {"video_id": 10, "title": "Private Draft", "text": NORMAL_FORMS, "start": 5, "end": 50},
    ]
    return segments


def _service(session_factory, gateway) -> RetrievalService:
    return RetrievalService(gateway_manager=_GatewayManager(gateway), session_factory=session_factory)


async def test_transcript_match_returns_video_excerpt_timestamp_and_folder(library, session_factory):
    svc = _service(session_factory, make_gateway(library))
    data = (await svc.search_library(query="atomic column values repeating groups")).data
    top = data["results"][0]
    assert data["semantic_available"] is True
    assert (top["video_id"], top["folder_name"], top["match_type"]) == (1, "Databases", "transcript")
    assert top["excerpts"][0]["start_seconds"] == 60 and "atomic column values" in top["excerpts"][0]["text"]


async def test_search_never_returns_unpublished_videos(library, session_factory):
    svc = _service(session_factory, make_gateway(library))
    for query in ("first normal form", "private draft", "normalization notes draft"):
        results = (await svc.search_library(query=query)).data["results"]
        assert 10 not in {r["video_id"] for r in results}, query
        assert all("Private Draft" != r["title"] for r in results)


async def test_published_video_1_does_not_pull_in_unpublished_video_10(library, session_factory):
    """Same text in video 1 (published) and video 10 (draft): only video 1 may match."""
    svc = _service(session_factory, make_gateway(library))
    results = (await svc.search_library(query=NORMAL_FORMS)).data["results"]
    assert [r["video_id"] for r in results] == [1]


async def test_title_and_description_matches_rank_first(library, session_factory):
    svc = _service(session_factory, make_gateway(library))
    results = (await svc.search_library(query="sql joins")).data["results"]
    assert results[0]["video_id"] == 2 and "title" in results[0]["match_type"]
    desc = (await svc.search_library(query="normal forms explained")).data["results"]
    assert desc[0]["video_id"] == 1 and "description" in desc[0]["match_type"]


async def test_folder_filter_restricts_both_keyword_and_semantic_results(library, session_factory):
    svc = _service(session_factory, make_gateway(library))
    in_networking = (await svc.search_library(query="tcp handshake connection", folder_id=2)).data["results"]
    assert [r["video_id"] for r in in_networking] == [3]
    wrong_folder = (await svc.search_library(query="tcp handshake connection", folder_id=1)).data["results"]
    assert wrong_folder == []


async def test_unrelated_query_returns_no_results(library, session_factory):
    svc = _service(session_factory, make_gateway(library))
    assert (await svc.search_library(query="sourdough bread baking")).data["results"] == []


async def test_falls_back_to_title_search_when_the_index_is_unavailable(library, session_factory):
    class _Broken:
        async def search(self, **_):
            raise GatewayExecutionError("index not loaded", gateway_name="retrieval")

    svc = _service(session_factory, _Broken())
    data = (await svc.search_library(query="sql joins")).data
    assert data["semantic_available"] is False
    assert [r["video_id"] for r in data["results"]] == [2]


async def test_empty_library_returns_empty_results(session_factory, db):
    svc = _service(session_factory, make_gateway([{"video_id": 1, "title": "T", "text": NORMAL_FORMS, "start": 0, "end": 5}]))
    data = (await svc.search_library(query="normal form")).data
    assert data == {"results": [], "semantic_available": True}


# ------------------------------------------------------------------ HTTP
async def test_public_search_endpoint(test_env, library, session_factory):
    service = _service(session_factory, make_gateway(library))
    test_env.app.dependency_overrides[get_retrieval_service] = lambda: service
    client = test_env.client

    ok = await client.get("/api/v1/public/search", params={"q": "atomic column values"})
    body = ok.json()
    assert ok.status_code == 200 and body["total"] == 1 and body["semantic_available"] is True
    hit = body["results"][0]
    assert hit["video_id"] == 1 and hit["folder_name"] == "Databases"
    assert hit["excerpts"][0]["start_seconds"] == 60.0
    assert "answer" not in ok.text and "object_key" not in ok.text and "source" not in hit["excerpts"][0]

    assert (await client.get("/api/v1/public/search", params={"q": "x"})).status_code == 422
    assert (await client.get("/api/v1/public/search", params={"q": "ab", "limit": 99})).status_code == 422
    assert (await client.get("/api/v1/public/search")).status_code == 422
    # no login needed, and owner-only content stays out of the response
    assert "Private Draft" not in (await client.get("/api/v1/public/search", params={"q": "private draft normalization"})).text


async def test_public_search_is_rate_limited(test_env, library, session_factory, monkeypatch):
    from app.api.rate_limit import get_rate_limiter
    from app.config import get_settings

    service = _service(session_factory, make_gateway(library))
    test_env.app.dependency_overrides[get_retrieval_service] = lambda: service
    settings = get_settings()
    monkeypatch.setattr(settings.security, "rate_limit_enabled", True)
    monkeypatch.setattr(settings.security, "rate_limit_search_per_minute", 2)
    get_rate_limiter().reset()
    try:
        codes = [(await test_env.client.get("/api/v1/public/search", params={"q": "sql joins"})).status_code for _ in range(4)]
    finally:
        get_rate_limiter().reset()
    assert codes == [200, 200, 429, 429]
