"""Per-video selection: a video sees only its own transcript.

Also documents WHY the legacy day-based helpers could not select an EduNotes
video, and proves the day-based behaviour is still intact.
"""

from __future__ import annotations

import json

import pytest


# ----------------------------------------------------------- video selection
def test_video_1_selects_only_video_1(legacy_mods, write_transcript):
    write_transcript(1, "alpha " * 60)
    write_transcript(2, "beta " * 60)

    context = legacy_mods.quiz.get_video_context(1)
    assert "alpha" in context and "beta" not in context

    _, data = legacy_mods.cards.load_video_chunk(1)
    assert "alpha" in json.dumps(data) and "beta" not in json.dumps(data)


def test_video_2_selects_only_video_2(legacy_mods, write_transcript):
    write_transcript(1, "alpha " * 60)
    write_transcript(2, "beta " * 60)

    context = legacy_mods.quiz.get_video_context(2)
    assert "beta" in context and "alpha" not in context
    assert legacy_mods.cards.get_video_chunk_file(2).name == "video_2.json"


def test_root_level_video_files_are_supported(legacy_mods, write_transcript, chunks_dir):
    write_transcript(7, "gamma " * 60)
    assert (chunks_dir / "video_7.json").parent == chunks_dir  # directly under chunks/
    assert legacy_mods.cards.get_video_chunk_file(7) is not None
    assert legacy_mods.quiz.video_chunk_path(7).is_file()
    assert legacy_mods.cards.video_chunk_source(7) == "chunks/video_7.json"


def test_video_1_never_matches_video_10_11_or_100(legacy_mods, write_transcript):
    for vid in (10, 11, 100):
        write_transcript(vid, f"other{vid} " * 60)

    assert legacy_mods.cards.get_video_chunk_file(1) is None
    with pytest.raises(FileNotFoundError):
        legacy_mods.quiz.get_video_context(1)
    with pytest.raises(FileNotFoundError):
        legacy_mods.cards.load_video_chunk(1)

    write_transcript(1, "mine " * 60)
    context = legacy_mods.quiz.get_video_context(1)
    assert "mine" in context and "other10" not in context


def test_file_declaring_another_video_id_is_rejected(legacy_mods, write_transcript):
    write_transcript(3, "delta " * 60, declared_id=4)  # video_3.json claims to be video 4
    with pytest.raises(ValueError, match="declares video_id=4"):
        legacy_mods.quiz.get_video_context(3)
    with pytest.raises(ValueError, match="declares video_id=4"):
        legacy_mods.cards.load_video_chunk(3)


def test_unreadable_transcript_is_a_clear_error(legacy_mods, chunks_dir):
    (chunks_dir / "video_5.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="unreadable"):
        legacy_mods.quiz.get_video_context(5)


@pytest.mark.parametrize("bad", [0, -1])
def test_non_positive_video_ids_are_rejected(legacy_mods, bad):
    with pytest.raises(ValueError):
        legacy_mods.quiz.video_chunk_path(bad)
    with pytest.raises(ValueError):
        legacy_mods.cards.video_chunk_source(bad)


def test_long_transcript_is_sampled_across_the_whole_video(legacy_mods, write_transcript):
    text = " ".join(
        ["START"] + [f"filler{i}" for i in range(4000)] + ["MIDDLE"] + [f"more{i}" for i in range(4000)] + ["END"]
    )
    write_transcript(9, text)
    context = legacy_mods.quiz.get_video_context(9, max_chars=4000)
    assert len(context) <= 4000
    assert "START" in context and "END" in context, "quiz context must cover beginning and end of the video"


def test_video_quiz_day_key_is_negative_and_collision_free(legacy_mods):
    assert legacy_mods.quiz.video_quiz_day(5) == -5
    # legacy days come from "Day - NN" and are always >= 1
    assert legacy_mods.quiz.get_available_days([{"source": "chunks/Day - 05/x.json"}]) == [5]
    assert legacy_mods.quiz.video_quiz_day(5) not in (5,)


# ------------------------------------------------- why the day path failed
def test_day_helpers_cannot_see_edunotes_chunk_files(legacy_mods, write_transcript):
    """Root cause: day is parsed from the parent folder name, video number from 'NN.' prefix."""
    write_transcript(1, "alpha " * 60)
    assert legacy_mods.cards.extract_day("chunks") == 0
    assert legacy_mods.cards.extract_video_number("video_1.json") == 0
    assert legacy_mods.cards.get_chunk_files(day=1, video_num=1) == []
    # and the FAISS metadata convention "Day - NN" never matches an EduNotes source
    metadata = [{"source": "chunks/video_1.json", "text": "alpha"}]
    assert legacy_mods.quiz.get_available_days(metadata) == []
    assert legacy_mods.quiz.get_day_chunks(1, metadata) == []


# ------------------------------------------------ day behaviour preserved
def test_day_based_selection_still_works(legacy_mods, chunks_dir):
    day_dir = chunks_dir / "Day-01"
    day_dir.mkdir()
    (day_dir / "04. Paragraph Element.json").write_text(json.dumps({"segments": []}), encoding="utf-8")
    (chunks_dir / "Day-02").mkdir()
    (chunks_dir / "Day-02" / "01. Intro.json").write_text(json.dumps({"segments": []}), encoding="utf-8")

    assert [p.name for p in legacy_mods.cards.get_chunk_files(day=1)] == ["04. Paragraph Element.json"]
    assert [p.name for p in legacy_mods.cards.get_chunk_files(day=1, video_num=4)] == ["04. Paragraph Element.json"]
    assert legacy_mods.cards.get_chunk_files(day=1, video_num=9) == []
    assert len(legacy_mods.cards.get_chunk_files()) == 2

    metadata = [
        {"source": "chunks/Day - 01/04. Paragraph.json", "text": "paragraph text"},
        {"source": "chunks/Day - 02/01. Intro.json", "text": "intro text"},
    ]
    assert legacy_mods.quiz.get_available_days(metadata) == [1, 2]
    context = legacy_mods.quiz.get_day_context(1, metadata)
    assert "paragraph text" in context and "intro text" not in context
