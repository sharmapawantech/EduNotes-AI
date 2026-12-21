"""Repeatable RAG evaluation: retrieval relevance, citation correctness, unsupported-answer behaviour.

Runs fully offline: hash embedder + real FAISS + a mocked LLM. The numbers
below measure the *pipeline logic* (filtering, thresholding, timestamps,
citation checks) - not the quality of a production embedding model.
Run with ``-s`` to print the metric table.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rag_support import FakeLLM, make_gateway

DATA = json.loads((Path(__file__).parent / "data" / "rag_eval_set.json").read_text(encoding="utf-8"))
PUBLISHED = set(DATA["published_video_ids"])


def _segments():
    return [
        {"video_id": v["id"], "title": v["title"], "text": s["text"], "start": s["start"], "end": s["end"]}
        for v in DATA["videos"]
        for s in v["segments"]
    ]


def _visitor_filters():
    return [f"video_{i}" for i in sorted(PUBLISHED)], set(PUBLISHED)


def _overlaps(chunk, lo, hi):
    return chunk.start_seconds < hi and chunk.end_seconds > lo


def _question(qid):
    return next(q for q in DATA["questions"] if q["id"] == qid)


async def _ask(question: str, llm: FakeLLM, *, video_id: int | None = None, **kw):
    """Mirror RetrievalService: single-video mode keeps several passages of that video;
    library mode returns the best passage per published video."""
    gw = make_gateway(_segments(), llm=llm, **kw)
    if video_id is not None:
        return await gw.retrieve(
            query=question, top_k=3, allowed_sources=[f"video_{video_id}"], allowed_video_ids={video_id},
            allow_multiple_per_source=True,
        )
    sources, ids = _visitor_filters()
    return await gw.retrieve(query=question, top_k=3, allowed_sources=sources, allowed_video_ids=ids)


@pytest.mark.asyncio
async def test_answer_clearly_present_is_retrieved_first_with_the_right_timestamp():
    q = _question("present-clear")
    result = await _ask(q["question"], FakeLLM("Atomic values, no repeating groups [01:10]."))
    top = result.chunks[0]
    assert top.video_id == q["expect_video_id"]
    assert _overlaps(top, *q["expect_range"])
    assert result.unverified_timestamps == ()


@pytest.mark.asyncio
async def test_answer_distributed_across_chunks_retrieves_every_supporting_chunk():
    q = _question("present-distributed")
    result = await _ask(q["question"], FakeLLM("2NF [02:10], 3NF [03:10]."), video_id=q["expect_video_id"])
    for lo, hi in q["expect_ranges"]:
        assert any(c.video_id == q["expect_video_id"] and _overlaps(c, lo, hi) for c in result.chunks), (lo, hi)


@pytest.mark.asyncio
async def test_timestamp_question_cites_the_chunk_that_contains_the_explanation():
    q = _question("timestamp")
    result = await _ask(q["question"], FakeLLM("The handshake is explained at [01:45]."))
    assert result.chunks[0].video_id == q["expect_video_id"]
    assert _overlaps(result.chunks[0], *q["expect_range"])
    assert result.unverified_timestamps == (), "a timestamp inside a retrieved chunk is verified"


@pytest.mark.asyncio
async def test_answer_absent_from_every_video_is_refused_not_invented():
    llm = FakeLLM("A confident made up recipe [09:99].")
    result = await _ask(_question("absent")["question"], llm)
    assert result.answer_mode == "no_context" and result.chunks == ()
    assert llm.answer_calls == []


@pytest.mark.asyncio
async def test_unpublished_video_never_appears_for_visitors_but_does_for_the_owner():
    q = _question("private-content")
    visitor = await _ask(q["question"], FakeLLM("x"))
    assert all(c.video_id != q["forbidden_video_id"] for c in visitor.chunks)
    assert "Private Draft" not in visitor.answer

    gw = make_gateway(_segments(), llm=FakeLLM("x"))
    owner = await gw.retrieve(query=q["question"], top_k=3, allowed_sources=None, allowed_video_ids=None)
    assert any(c.video_id == q["forbidden_video_id"] for c in owner.chunks), "owner scope is unrestricted"


@pytest.mark.asyncio
async def test_fabricated_citation_is_detected_in_the_evaluation_set():
    q = _question("present-clear")
    result = await _ask(q["question"], FakeLLM("It requires atomic values [59:59]."))
    assert result.unverified_timestamps == ("59:59",)


@pytest.mark.asyncio
async def test_aggregate_metrics(capsys):
    """Compute and print the headline numbers; assert they meet the bar."""
    present = [_question(i) for i in ("present-clear", "timestamp")]
    hits = 0
    for q in present:
        r = await _ask(q["question"], FakeLLM("ok"))
        hits += int(bool(r.chunks) and r.chunks[0].video_id == q["expect_video_id"] and _overlaps(r.chunks[0], *q["expect_range"]))
    precision_at_1 = hits / len(present)

    refused = 0
    for q in [_question("absent")]:
        r = await _ask(q["question"], FakeLLM("invented"))
        refused += int(r.answer_mode == "no_context")
    unsupported_refusal_rate = refused / 1

    leak = await _ask(_question("private-content")["question"], FakeLLM("x"))
    leaked = sum(1 for c in leak.chunks if c.video_id not in PUBLISHED)

    print(f"\nRAG eval  precision@1={precision_at_1:.2f}  unsupported_refusal={unsupported_refusal_rate:.2f}  unpublished_leaks={leaked}")
    assert precision_at_1 == 1.0
    assert unsupported_refusal_rate == 1.0
    assert leaked == 0
