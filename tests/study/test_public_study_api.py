"""Public + owner HTTP behaviour of the per-video quiz/flashcard APIs.

Uses the project's ``test_env`` app (fake video service: video 1 published,
video 2 unpublished) with the study routes bound to a REAL PostgreSQL.
"""

from __future__ import annotations

import json
from copy import copy
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.dependencies import get_study_material_service, get_study_session
from study_support import make_cards_payload, make_quiz_payload

PUB = "/api/v1/public/videos"


@pytest.fixture
def api(test_env, pg, legacy, conn, db):
    """``test_env`` with the study routes pointed at the per-test PostgreSQL."""
    engine = create_async_engine(pg.async_url, poolclass=NullPool)
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)

    async def _session():
        async with maker() as s:
            yield s

    test_env.app.dependency_overrides[get_study_session] = _session
    for vid in (1, 2):  # mirror the fake store's videos in the DB (FK targets)
        db.add_video(vid, published=(vid == 1))

    def add_published_video(video_id: int) -> None:
        clone = copy(test_env.store.videos[1])
        clone.id, clone.title = video_id, f"Video {video_id}"
        test_env.store.videos[video_id] = clone
        db.add_video(video_id)

    def new_client() -> AsyncClient:
        return AsyncClient(transport=ASGITransport(app=test_env.app), base_url="http://test")

    return SimpleNamespace(
        env=test_env, db=db, legacy=legacy, conn=conn, add_published_video=add_published_video,
        new_client=new_client, client=test_env.client,
    )


def seed_quiz(api, video_id: int, prefix: str = "Q", n: int = 4, answer: str = "A") -> int:
    quiz_id, _ = api.legacy.quiz.save_video_quiz(api.conn, video_id, make_quiz_payload(prefix, n, answer))
    return quiz_id


def seed_cards(api, video_id: int, prefix: str = "C", n: int = 3) -> None:
    api.legacy.cards.save_video_flashcards(api.conn, video_id, make_cards_payload(prefix, n))


def question_ids(api, quiz_id: int) -> list[int]:
    return [r[0] for r in api.db.all("SELECT id FROM quiz_questions WHERE quiz_id = :i ORDER BY id", i=quiz_id)]


def all_keys(node) -> set[str]:
    if isinstance(node, dict):
        return set(node) | set().union(*(all_keys(v) for v in node.values())) if node else set()
    if isinstance(node, list):
        return set().union(*(all_keys(v) for v in node)) if node else set()
    return set()


# ============================================================== flashcards
async def test_public_flashcards_are_only_that_videos(api):
    api.add_published_video(10)
    api.add_published_video(11)
    seed_cards(api, 1, "ONE", 3)
    seed_cards(api, 10, "TEN", 4)
    seed_cards(api, 11, "ELEVEN", 2)

    r1 = await api.client.get(f"{PUB}/1/flashcards")
    assert r1.status_code == 200
    cards = r1.json()["cards"]
    assert [c["front"] for c in cards] == ["ONE front 1", "ONE front 2", "ONE front 3"], \
        "video 1 must not receive the cards of video 10/11 (the old LIKE '%video_1%' leak)"
    assert {"card_id", "front", "back", "card_type", "difficulty"} <= set(cards[0])

    r10 = await api.client.get(f"{PUB}/10/flashcards")
    assert len(r10.json()["cards"]) == 4 and all(c["front"].startswith("TEN") for c in r10.json()["cards"])


async def test_public_flashcards_ignore_legacy_and_orphan_cards(api):
    api.legacy.cards.save_flashcards(api.conn, make_cards_payload("LEGACY", 2), "chunks/Day-01/01. A.json", None)
    api.legacy.cards.save_flashcards(api.conn, make_cards_payload("ORPHAN", 2), "chunks/video_1.json", None)
    seed_cards(api, 1, "MINE", 1)
    cards = (await api.client.get(f"{PUB}/1/flashcards")).json()["cards"]
    assert [c["front"] for c in cards] == ["MINE front 1"]


async def test_public_flashcards_empty_state(api):
    r = await api.client.get(f"{PUB}/1/flashcards")
    assert r.status_code == 200 and r.json() == {"video_id": 1, "cards": []}


# ===================================================================== quiz
async def test_public_quiz_is_fetched_by_video_id_and_hides_the_answer_key(api):
    quiz_id = seed_quiz(api, 1, "ONE", 3, answer="C")
    r = await api.client.get(f"{PUB}/1/quiz")
    body = r.json()
    assert r.status_code == 200 and body["quiz_id"] == quiz_id and len(body["questions"]) == 3
    assert set(body["questions"][0]) == {"question_id", "index", "question", "options", "difficulty"}
    assert set(body["questions"][0]["options"]) == {"A", "B", "C", "D"}
    leaked = all_keys(body) & {"answer", "correct_option", "correct", "explanation", "selected_option"}
    assert not leaked, f"answer key leaked before submission: {leaked}"
    assert "ONE explanation" not in r.text


async def test_public_quiz_does_not_mix_in_another_videos_or_a_legacy_day_quiz(api):
    api.add_published_video(2 + 8)  # id 10
    legacy_quiz = api.legacy.quiz.save_quiz(api.conn, 1, make_quiz_payload("LEGACYDAY1", 2))  # legacy "Day 1"
    seed_quiz(api, 10, "TEN", 3)

    body = (await api.client.get(f"{PUB}/1/quiz")).json()
    assert body["quiz_id"] is None and body["questions"] == [], \
        "video 1 has no quiz: the legacy Day-1 quiz (day == video_id) must NOT be served"
    seed_quiz(api, 1, "ONE", 2)
    body = (await api.client.get(f"{PUB}/1/quiz")).json()
    assert all(q["question"].startswith("ONE") for q in body["questions"]) and body["quiz_id"] != legacy_quiz


async def test_public_quiz_empty_state(api):
    body = (await api.client.get(f"{PUB}/1/quiz")).json()
    assert body == {"video_id": 1, "quiz_id": None, "title": None, "questions": []}


async def test_submit_grades_on_the_server_and_reveals_answers_afterwards(api):
    quiz_id = seed_quiz(api, 1, "ONE", 4, answer="B")
    qids = question_ids(api, quiz_id)
    answers = [
        {"question_id": qids[0], "selected_option": "B"},
        {"question_id": qids[1], "selected_option": "b"},  # case-insensitive
        {"question_id": qids[2], "selected_option": "A"},
        {"question_id": qids[3], "selected_option": "B"},
    ]
    r = await api.client.post(f"{PUB}/1/quiz/submit", json={"answers": answers})
    body = r.json()
    assert r.status_code == 200
    assert (body["score"], body["total_questions"], body["answered"], body["percentage"], body["passed"]) == (3, 4, 4, 75.0, True)
    by_q = {x["question_id"]: x for x in body["results"]}
    assert by_q[qids[2]]["correct"] is False and by_q[qids[2]]["correct_option"] == "B"
    assert by_q[qids[0]]["correct"] is True and by_q[qids[0]]["explanation"] == "ONE explanation 1"
    assert api.db.one("SELECT count(*) FROM quiz_attempts") == 1


async def test_partial_submission_uses_the_full_quiz_as_denominator(api):
    quiz_id = seed_quiz(api, 1, "ONE", 5, answer="A")
    qids = question_ids(api, quiz_id)
    r = await api.client.post(
        f"{PUB}/1/quiz/submit",
        json={"answers": [{"question_id": qids[0], "selected_option": "A"}, {"question_id": qids[1], "selected_option": "A"}]},
    )
    body = r.json()
    assert (body["score"], body["total_questions"], body["answered"], body["passed"]) == (2, 5, 2, False)
    assert len(body["results"]) == 5
    unanswered = [x for x in body["results"] if x["selected_option"] is None]
    assert len(unanswered) == 3 and all(x["correct"] is False for x in unanswered)


async def test_submit_rejects_invalid_duplicate_and_foreign_question_ids(api):
    api.add_published_video(10)
    quiz1 = seed_quiz(api, 1, "ONE", 3)
    quiz10 = seed_quiz(api, 10, "TEN", 3)
    q1, q10 = question_ids(api, quiz1), question_ids(api, quiz10)
    url = f"{PUB}/1/quiz/submit"

    unknown = await api.client.post(url, json={"answers": [{"question_id": 999999, "selected_option": "A"}]})
    assert unknown.status_code == 422 and "not part of this quiz" in unknown.json()["error"]["message"]

    foreign = await api.client.post(url, json={"answers": [{"question_id": q10[0], "selected_option": "A"}]})
    assert foreign.status_code == 422, "a question id from another video's quiz must be rejected"

    dup = await api.client.post(url, json={"answers": [
        {"question_id": q1[0], "selected_option": "A"}, {"question_id": q1[0], "selected_option": "B"}]})
    assert dup.status_code == 422 and "Duplicate" in dup.json()["error"]["message"]

    bad_option = await api.client.post(url, json={"answers": [{"question_id": q1[0], "selected_option": "E"}]})
    assert bad_option.status_code == 422
    empty = await api.client.post(url, json={"answers": []})
    assert empty.status_code == 422
    assert (await api.client.post(url, json={"answers": [{"question_id": q1[0]}]})).status_code == 422

    assert api.db.one("SELECT count(*) FROM quiz_attempts") == 0, "rejected submissions are never stored"


async def test_submit_without_a_quiz_is_404(api):
    r = await api.client.post(f"{PUB}/1/quiz/submit", json={"answers": [{"question_id": 1, "selected_option": "A"}]})
    assert r.status_code == 404


async def test_retake_creates_a_second_independent_attempt(api):
    quiz_id = seed_quiz(api, 1, "ONE", 2, answer="A")
    qids = question_ids(api, quiz_id)
    wrong = {"answers": [{"question_id": q, "selected_option": "D"} for q in qids]}
    right = {"answers": [{"question_id": q, "selected_option": "A"} for q in qids]}
    first = (await api.client.post(f"{PUB}/1/quiz/submit", json=wrong)).json()
    second = (await api.client.post(f"{PUB}/1/quiz/submit", json=right)).json()
    assert (first["score"], second["score"]) == (0, 2)
    assert api.db.one("SELECT count(*) FROM quiz_attempts") == 2


# ================================================================ security
@pytest.mark.parametrize("path", ["flashcards", "quiz"])
async def test_unpublished_video_is_404_for_public_study_apis(api, path):
    seed_quiz(api, 2, "SECRET", 2)
    seed_cards(api, 2, "SECRET", 2)
    r = await api.client.get(f"{PUB}/2/{path}")
    assert r.status_code == 404 and "SECRET" not in r.text


async def test_unpublished_video_cannot_be_submitted_to(api):
    quiz_id = seed_quiz(api, 2, "SECRET", 2)
    qids = question_ids(api, quiz_id)
    r = await api.client.post(f"{PUB}/2/quiz/submit", json={"answers": [{"question_id": qids[0], "selected_option": "A"}]})
    assert r.status_code == 404
    assert api.db.one("SELECT count(*) FROM quiz_attempts") == 0
    assert (await api.client.get(f"{PUB}/999/quiz")).status_code == 404  # unknown id looks identical


async def test_owner_publishing_state_is_honoured_live(api):
    seed_cards(api, 2, "DRAFT", 1)
    assert (await api.client.get(f"{PUB}/2/flashcards")).status_code == 404
    await api.client.post("/api/v1/videos/2/publish", headers=api.env.owner_headers)
    assert (await api.client.get(f"{PUB}/2/flashcards")).status_code == 200
    await api.client.post("/api/v1/videos/2/unpublish", headers=api.env.owner_headers)
    assert (await api.client.get(f"{PUB}/2/flashcards")).status_code == 404


async def test_visitor_sessions_are_isolated_and_tamper_proof(api):
    quiz_id = seed_quiz(api, 1, "ONE", 2)
    payload = {"answers": [{"question_id": question_ids(api, quiz_id)[0], "selected_option": "A"}]}
    url = f"{PUB}/1/quiz/submit"

    async with api.new_client() as alice, api.new_client() as bob, api.new_client() as mallory:
        token_a = (await alice.post(f"{PUB.rsplit('/videos', 1)[0]}/session")).json()["session_token"]
        token_b = (await bob.post(f"{PUB.rsplit('/videos', 1)[0]}/session")).json()["session_token"]
        assert token_a != token_b
        await alice.post(url, json=payload, headers={"X-Visitor-Session": token_a})
        await alice.post(url, json=payload, headers={"X-Visitor-Session": token_a})
        await bob.post(url, json=payload, headers={"X-Visitor-Session": token_b})
        # an attacker who tries to reuse Alice's id with a forged signature gets a NEW session
        forged = token_a.split(".")[0] + ".deadbeef"
        await mallory.post(url, json=payload, headers={"X-Visitor-Session": forged})

    rows = api.db.all("SELECT session_hash, count(*) FROM quiz_attempts GROUP BY session_hash")
    counts = sorted(c for _, c in rows)
    assert counts == [1, 1, 2], "each visitor's attempts are stored under their own session hash"
    from app.api.auth import hash_session_token

    assert api.db.one("SELECT count(*) FROM quiz_attempts WHERE session_hash = :h", h=hash_session_token(token_a)) == 2
    assert api.db.one("SELECT count(*) FROM quiz_attempts WHERE session_hash = :h", h=hash_session_token(token_b)) == 1
    assert api.db.one("SELECT count(*) FROM quiz_attempts WHERE session_hash = :h", h=hash_session_token(forged)) == 0
    assert api.db.one("SELECT count(*) FROM quiz_attempts WHERE session_hash IS NULL") == 0
    raw_tokens = " ".join(str(r) for r in api.db.all("SELECT roll_number, session_hash FROM quiz_attempts"))
    assert token_a not in raw_tokens, "raw session tokens are never stored"


async def test_quiz_submission_is_rate_limited(api, monkeypatch):
    from app.api.rate_limit import get_rate_limiter
    from app.config import get_settings

    quiz_id = seed_quiz(api, 1, "ONE", 2)
    payload = {"answers": [{"question_id": question_ids(api, quiz_id)[0], "selected_option": "A"}]}
    settings = get_settings()
    monkeypatch.setattr(settings.security, "rate_limit_enabled", True)
    monkeypatch.setattr(settings.security, "rate_limit_chat_per_minute", 3)
    get_rate_limiter().reset()
    try:
        codes = [(await api.client.post(f"{PUB}/1/quiz/submit", json=payload)).status_code for _ in range(5)]
    finally:
        get_rate_limiter().reset()
    assert codes == [200, 200, 200, 429, 429]
    assert api.db.one("SELECT count(*) FROM quiz_attempts") == 3, "throttled requests are not graded or stored"


# ---------------------------------------------------- owner-only operations
class FakeStudyService:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def generate(self, *, video_id, force=False, quiz=True, flashcards=True):
        from app.services.study_material_service import StudyMaterialOutcome, StudyMaterialsResult

        self.calls.append({"video_id": video_id, "force": force, "quiz": quiz, "flashcards": flashcards})
        data = StudyMaterialsResult(
            video_id=video_id,
            quiz=StudyMaterialOutcome("quiz", "ready", count=5) if quiz else None,
            flashcards=StudyMaterialOutcome("flashcards", "failed", error="cards boom") if flashcards else None,
        )
        return SimpleNamespace(data=data)


OWNER_ONLY = [
    ("POST", "/api/v1/videos/1/study-materials", {"json": {}}),
    ("GET", "/api/v1/quizzes/1", {}),
    ("GET", "/api/v1/flashcards/1", {}),
    ("POST", "/api/v1/quizzes/generate", {"json": {"day": 1}}),
    ("POST", "/api/v1/flashcards/generate", {"json": {"video_id": 1}}),
]


@pytest.mark.parametrize("method,url,kwargs", OWNER_ONLY)
async def test_owner_only_endpoints_reject_visitors_and_non_owners(api, method, url, kwargs):
    anon = await api.client.request(method, url, **kwargs)
    assert anon.status_code in (401, 403)
    other = await api.client.request(method, url, headers=api.env.non_owner_headers, **kwargs)
    assert other.status_code == 403


async def test_owner_can_trigger_study_generation_and_sees_per_kind_outcomes(api):
    fake = FakeStudyService()
    api.env.app.dependency_overrides[get_study_material_service] = lambda: fake
    r = await api.client.post(
        "/api/v1/videos/1/study-materials", json={"force": True, "flashcards": True}, headers=api.env.owner_headers
    )
    body = r.json()
    assert r.status_code == 200 and fake.calls == [{"video_id": 1, "force": True, "quiz": True, "flashcards": True}]
    assert body["success"] is False
    assert body["quiz"] == {"status": "ready", "reused": False, "count": 5, "error": None}
    assert body["flashcards"]["status"] == "failed" and body["flashcards"]["error"] == "cards boom"

    default = await api.client.post("/api/v1/videos/1/study-materials", headers=api.env.owner_headers)  # no body
    assert default.status_code == 200 and fake.calls[-1] == {"video_id": 1, "force": False, "quiz": True, "flashcards": True}
