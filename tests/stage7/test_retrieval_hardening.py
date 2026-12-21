"""RAG gateway hardening: exact source filtering, cosine scoring, grounding, degradation."""

from __future__ import annotations

import pytest

from app.gateways.retrieval import find_unverified_timestamps
from app.gateways.types import RetrievedChunk
from rag_support import FakeLLM, make_gateway

SAME_TEXT = "first normal form requires atomic column values and no repeating groups"


def _two_videos_same_text():
    return [
        {"video_id": 1, "title": "Public One", "text": SAME_TEXT, "start": 10, "end": 40},
        {"video_id": 10, "title": "Private Ten", "text": SAME_TEXT, "start": 5, "end": 35},
    ]


# ------------------------------------------------ exact source filtering
def test_filter_does_not_match_video_10_when_only_video_1_is_allowed():
    """Regression: the old substring test let 'video_1' match 'chunks/video_10.json'."""
    gw = make_gateway(_two_videos_same_text())
    hits = gw._search_filtered_sync(
        query=SAME_TEXT, top_k=5, allowed_sources=["video_1"], allowed_video_ids={1}, allow_multiple_per_source=True
    )
    assert [h["video_id"] for h in hits] == [1]
    assert all("Private" not in str(h["title"]) for h in hits)


def test_filter_by_sources_only_is_an_exact_stem_match_for_legacy_chunks():
    segments = [
        {"video_id": None, "source": "chunks/video_1.json", "text": SAME_TEXT, "start": 0, "end": 10},
        {"video_id": None, "source": "chunks/video_10.json", "text": SAME_TEXT, "start": 0, "end": 10},
        {"video_id": None, "source": "chunks/Day-01/04. Paragraph.json", "text": SAME_TEXT, "start": 0, "end": 10},
    ]
    gw = make_gateway(segments)
    hits = gw._search_filtered_sync(
        query=SAME_TEXT, top_k=5, allowed_sources=["video_1"], allowed_video_ids=None, allow_multiple_per_source=True
    )
    assert [h["source"] for h in hits] == ["chunks/video_1.json"]


def test_chunk_with_video_id_is_authorised_by_id_not_by_name():
    # source claims video_1 but the authoritative metadata id is 10 (unpublished)
    segments = [{"video_id": 10, "source": "chunks/video_1.json", "text": SAME_TEXT, "start": 0, "end": 5}]
    gw = make_gateway(segments)
    hits = gw._search_filtered_sync(
        query=SAME_TEXT, top_k=5, allowed_sources=["video_1"], allowed_video_ids={1}, allow_multiple_per_source=True
    )
    assert hits == []


@pytest.mark.asyncio
async def test_unpublished_content_never_reaches_a_visitor_answer():
    llm = FakeLLM("Atomic values [00:10].")
    gw = make_gateway(_two_videos_same_text(), llm=llm)
    result = await gw.retrieve(query="what is first normal form", allowed_sources=["video_1"], allowed_video_ids={1})
    assert {c.video_id for c in result.chunks} == {1}
    prompt = llm.answer_calls[0]["messages"][-1]["content"]
    assert "Private Ten" not in prompt


# ------------------------------------------------------- relevance score
def test_score_is_true_cosine_similarity():
    gw = make_gateway([{"video_id": 1, "title": "T", "text": SAME_TEXT, "start": 0, "end": 5}])
    same = gw._search_filtered_sync(query=SAME_TEXT, top_k=1, allowed_sources=None, allowed_video_ids=None, allow_multiple_per_source=True)
    other = gw._search_filtered_sync(query="sourdough bread baking temperature", top_k=1, allowed_sources=None, allowed_video_ids=None, allow_multiple_per_source=True)
    assert same[0]["score"] >= 0.99
    assert other[0]["score"] < 0.25, "an unrelated question must fall below the low-relevance threshold"


@pytest.mark.asyncio
async def test_unrelated_question_gets_the_insufficient_context_answer():
    llm = FakeLLM("should never be called")
    gw = make_gateway(_two_videos_same_text(), llm=llm)
    result = await gw.retrieve(query="how do I bake sourdough bread", allowed_sources=None, allowed_video_ids=None)
    assert result.chunks == () and result.answer_mode == "no_context"
    assert "couldn't find" in result.answer.lower()
    assert llm.answer_calls == [], "the LLM must not be asked to answer without supporting context"


# --------------------------------------------------- citation verification
def _chunk(start, end):
    return RetrievedChunk(text="t", source="s", start_seconds=start, end_seconds=end, relevance_score=0.9)


def test_find_unverified_timestamps():
    chunks = [_chunk(60, 100), _chunk(300, 330)]
    answer = "See [01:10] and (05:10) but also [12:00]; later [1:01:05] too. Not a cite: 3:00 pm."
    assert find_unverified_timestamps(answer, chunks) == ("12:00", "1:01:05")
    assert find_unverified_timestamps("Right at [00:57].", chunks) == (), "5s tolerance"
    assert find_unverified_timestamps("No citations here.", chunks) == ()


@pytest.mark.asyncio
async def test_fabricated_timestamp_is_flagged_but_real_one_is_not():
    llm = FakeLLM("It is defined at [00:20]. Later [45:00] it is revisited.")
    gw = make_gateway([{"video_id": 1, "title": "T", "text": SAME_TEXT, "start": 10, "end": 40}], llm=llm)
    result = await gw.retrieve(query="first normal form", allowed_sources=None, allowed_video_ids=None)
    assert result.answer_mode == "generated"
    assert result.unverified_timestamps == ("45:00",)


@pytest.mark.asyncio
async def test_prompt_contains_only_real_timestamps_and_grounding_rules():
    llm = FakeLLM("ok [00:10]")
    gw = make_gateway([{"video_id": 1, "title": "Normalization", "text": SAME_TEXT, "start": 10, "end": 40}], llm=llm)
    await gw.retrieve(query="first normal form", allowed_sources=None, allowed_video_ids=None)
    system = llm.answer_calls[0]["messages"][0]["content"]
    user = llm.answer_calls[0]["messages"][-1]["content"]
    assert "never invent one" in system and "General background (not from the video):" in system
    assert "Normalization (00:10 - 00:40)" in user


# ------------------------------------------------ provider failure handling
@pytest.mark.asyncio
@pytest.mark.parametrize("llm", [FakeLLM(error=TimeoutError("read timed out")), FakeLLM(reply="")])
async def test_llm_failure_degrades_to_the_best_excerpt(llm):
    gw = make_gateway([{"video_id": 1, "title": "T", "text": SAME_TEXT, "start": 10, "end": 40}], llm=llm)
    result = await gw.retrieve(query="first normal form", allowed_sources=None, allowed_video_ids=None)
    assert result.answer_mode == "excerpt"
    assert "temporarily unavailable" in result.answer and "atomic column values" in result.answer
    assert result.chunks and result.unverified_timestamps == ()
    assert "timed out" not in result.answer, "provider error details are not shown to visitors"


@pytest.mark.asyncio
async def test_no_llm_configured_returns_excerpt_mode():
    gw = make_gateway([{"video_id": 1, "title": "T", "text": SAME_TEXT, "start": 10, "end": 40}], llm=None)
    result = await gw.retrieve(query="first normal form", allowed_sources=None, allowed_video_ids=None)
    assert result.answer_mode == "excerpt" and result.chunks


# ----------------------------------------------------------------- search()
@pytest.mark.asyncio
async def test_search_spreads_results_across_videos_and_respects_the_allow_list():
    segments = [
        {"video_id": 1, "title": "One", "text": SAME_TEXT + " alpha", "start": 0, "end": 10},
        {"video_id": 1, "title": "One", "text": SAME_TEXT + " beta", "start": 10, "end": 20},
        {"video_id": 1, "title": "One", "text": SAME_TEXT + " gamma", "start": 20, "end": 30},
        {"video_id": 2, "title": "Two", "text": SAME_TEXT, "start": 0, "end": 10},
        {"video_id": 10, "title": "Hidden", "text": SAME_TEXT, "start": 0, "end": 10},
    ]
    gw = make_gateway(segments)
    chunks = await gw.search(query=SAME_TEXT, top_k=10, max_per_source=2, allowed_sources=["video_1", "video_2"], allowed_video_ids={1, 2})
    by_video: dict[int, int] = {}
    for c in chunks:
        by_video[c.video_id] = by_video.get(c.video_id, 0) + 1
    assert by_video == {1: 2, 2: 1}, "at most 2 passages per video, unpublished video 10 excluded"
    assert all(c.title in {"One", "Two"} for c in chunks)


@pytest.mark.asyncio
async def test_search_with_empty_allow_list_returns_nothing():
    gw = make_gateway(_two_videos_same_text())
    assert await gw.search(query=SAME_TEXT, allowed_sources=[], allowed_video_ids=set()) == []
    assert await gw.search(query=SAME_TEXT, allowed_sources=None, allowed_video_ids=set()) == []
