"""
flashcard_generator.py — AI-Powered Flashcard Generator

Reads chunks from chunks/ folder, uses Groq AI to generate
concept + code flashcards, and saves them to PostgreSQL.

Flow:
    chunks/Day-01/04. Paragraph Element.json
        → Groq AI reads all segments
        → Generates concept + code flashcards
        → Saves to PostgreSQL flashcards table

Usage:
    python flashcard_generator.py                    # all videos
    python flashcard_generator.py --day 1            # only Day 1
    python flashcard_generator.py --day 1 --video 4  # specific video

Install:
    pip install groq psycopg2-binary
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

import psycopg2
from groq import Groq


# ══════════════════════════════════════════════════════════════
#  ✏️  CONFIG
# ══════════════════════════════════════════════════════════════
import os
GROQ_API_KEY = os.getenv("GROQ_API_KEY") or os.getenv("LLM__API_KEY")
GROQ_MODEL   = os.getenv("GROQ_MODEL") or os.getenv("LLM__MODEL") or "llama-3.3-70b-versatile"

DB_CONFIG = {
    "host":     os.getenv("DATABASE__HOST", "localhost"),
    "port":     int(os.getenv("DATABASE__PORT", "5432")),
    "database": os.getenv("DATABASE__NAME", "ai_project"),
    "user":     os.getenv("DATABASE__USER", "postgres"),
    "password": os.getenv("DATABASE__PASSWORD", "1234"),
}

BASE_DIR   = Path(__file__).parent
CHUNKS_DIR = BASE_DIR / "chunks"
# ══════════════════════════════════════════════════════════════


# ──────────────────────────────────────────────
# DB Setup
# ──────────────────────────────────────────────
CREATE_FLASHCARDS_TABLE = """
CREATE TABLE IF NOT EXISTS flashcards (
    id           SERIAL PRIMARY KEY,
    video_id     INTEGER REFERENCES videos(id) ON DELETE CASCADE,
    chunk_source TEXT NOT NULL,
    front        TEXT NOT NULL,
    back         TEXT NOT NULL,
    type         TEXT NOT NULL CHECK (type IN ('concept', 'code')),
    difficulty   TEXT NOT NULL CHECK (difficulty IN ('easy', 'medium', 'hard')),
    created_at   TIMESTAMP DEFAULT NOW()
);
"""

CREATE_PROGRESS_TABLE = """
CREATE TABLE IF NOT EXISTS flashcard_progress (
    id          SERIAL PRIMARY KEY,
    card_id     INTEGER REFERENCES flashcards(id) ON DELETE CASCADE,
    status      TEXT DEFAULT 'new' CHECK (status IN ('new', 'learning', 'mastered')),
    ease        TEXT DEFAULT 'again' CHECK (ease IN ('again', 'hard', 'easy')),
    next_review TIMESTAMP DEFAULT NOW(),
    reviewed_at TIMESTAMP DEFAULT NOW()
);
"""

CREATE_IDX_CHUNK   = "CREATE INDEX IF NOT EXISTS idx_fc_chunk ON flashcards (chunk_source);"
CREATE_IDX_VIDEO   = "CREATE INDEX IF NOT EXISTS idx_fc_video ON flashcards (video_id);"
CREATE_IDX_REVIEW  = "CREATE INDEX IF NOT EXISTS idx_fp_review ON flashcard_progress (next_review);"


def connect_db():
    try:
        return psycopg2.connect(**DB_CONFIG)
    except psycopg2.OperationalError as e:
        raise ConnectionError(f"\n❌ DB connect fail!\n   {e}\n   db_setup.py run kiya?")


def setup_tables(conn):
    cur = conn.cursor()
    cur.execute(CREATE_FLASHCARDS_TABLE)
    cur.execute(CREATE_PROGRESS_TABLE)
    cur.execute(CREATE_IDX_CHUNK)
    cur.execute(CREATE_IDX_VIDEO)
    cur.execute(CREATE_IDX_REVIEW)
    conn.commit()
    cur.close()


# ──────────────────────────────────────────────
# Chunk file helpers
# ──────────────────────────────────────────────
def extract_day(folder: str) -> int:
    m = re.search(r"\d+", folder)
    return int(m.group()) if m else 0


def extract_video_number(filename: str) -> int:
    m = re.match(r"^(\d+)\.", filename)
    return int(m.group(1)) if m else 0


def get_chunk_files(day: int = None, video_num: int = None) -> list[Path]:
    """Return chunk JSON files filtered by day and/or video number."""
    all_files = sorted(CHUNKS_DIR.rglob("*.json"))

    if day is not None:
        all_files = [
            f for f in all_files
            if extract_day(f.parent.name) == day
        ]
    if video_num is not None:
        all_files = [
            f for f in all_files
            if extract_video_number(f.name) == video_num
        ]
    return all_files


def load_chunk(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def get_video_id(conn, chunk_source: str) -> int | None:
    """DB se video_id nikalo chunk_source ke basis pe.

    The ORM ``videos`` table has no ``chunk_source`` column (only the old
    legacy schema did). In that case there is nothing to link, so ``None``
    is returned; ``flashcards.video_id`` is nullable.
    """
    cur = conn.cursor()
    try:
        cur.execute("SELECT id FROM videos WHERE chunk_source = %s", (chunk_source,))
        row = cur.fetchone()
    except psycopg2.errors.UndefinedColumn:
        conn.rollback()
        return None
    finally:
        cur.close()
    return row[0] if row else None


def already_generated(conn, chunk_source: str) -> bool:
    """Check karo ki is chunk ke liye flashcards pehle se hain."""
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM flashcards WHERE chunk_source = %s", (chunk_source,))
    count = cur.fetchone()[0]
    cur.close()
    return count > 0


# ──────────────────────────────────────────────
# AI Flashcard Generation
# ──────────────────────────────────────────────
SYSTEM_PROMPT = """You are an expert educator creating flashcards for learners from a video lecture transcript.

Given a video transcript, generate high-quality flashcards. The subject can be anything the video teaches.

Rules:
- Base every card ONLY on the transcript; never add facts the transcript does not state
- Use "concept" cards for ideas, definitions and relationships
- Use "code" cards ONLY if the transcript actually shows code or commands; otherwise use concept cards only
- Code cards must have the actual code or command in the back
- AI decides how many cards based on content richness
- Each card must be self-contained and clear
- Write the cards in the same language as the transcript
- Difficulty: easy (basic recall), medium (understanding), hard (application)

Return ONLY a valid JSON array, no explanation, no markdown:
[
  {
    "front": "question here",
    "back": "answer here",
    "type": "concept",
    "difficulty": "easy"
  },
  {
    "front": "How to write a paragraph in HTML?",
    "back": "<p>Your text here</p>",
    "type": "code",
    "difficulty": "easy"
  }
]"""


def generate_flashcards_ai(
    title: str,
    segments: list[dict],
    client: Groq,
    errors: list[str] | None = None,
) -> list[dict]:
    """
    Groq AI se flashcards generate karo.
    Returns list of card dicts with front, back, type, difficulty.

    ``errors`` (optional): when given, the reason for an empty result
    (transcript too short, bad JSON, API failure) is appended so callers can
    report it instead of only seeing ``[]``.
    """
    # Build transcript text
    transcript = " ".join(
        seg.get("text", "").strip()
        for seg in segments
        if seg.get("text", "").strip()
    )

    if len(transcript) < 50:
        print(f"   ⚠️  Transcript too short, skipping.")
        if errors is not None:
            errors.append("Transcript is too short to generate flashcards.")
        return []

    # Truncate agar bahut lamba hai
    if len(transcript) > 6000:
        transcript = transcript[:6000] + "..."

    user_prompt = f"""Video Title: "{title}"

Transcript:
{transcript}

Generate flashcards for this video. Remember: return ONLY JSON array."""

    try:
        response = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": user_prompt},
            ],
            max_tokens=2000,
            temperature=0.4,
        )
        raw = response.choices[0].message.content.strip()

        # JSON extract karo
        raw = re.sub(r"```json|```", "", raw).strip()
        cards = json.loads(raw)

        # Validate & normalize
        valid = []
        if isinstance(cards, list):
            for c in cards:
                if not isinstance(c, dict):
                    continue
                if not all(isinstance(c.get(k), str) and c[k].strip() for k in ("front", "back", "type", "difficulty")):
                    continue
                card_type = c["type"].strip().lower()
                diff = c["difficulty"].strip().lower()
                if card_type in ("concept", "code") and diff in ("easy", "medium", "hard"):
                    valid.append({
                        "front": c["front"].strip(),
                        "back": c["back"].strip(),
                        "type": card_type,
                        "difficulty": diff,
                    })
        return valid

    except json.JSONDecodeError as e:
        print(f"   ⚠️  JSON parse error: {e}")
        if errors is not None:
            errors.append(f"AI response was not valid JSON: {e}")
        return []
    except Exception as e:
        print(f"   ⚠️  AI error: {e}")
        if errors is not None:
            errors.append(f"AI request failed: {e}")
        return []


# ──────────────────────────────────────────────
# DB Save
# ──────────────────────────────────────────────
def save_flashcards(conn, cards: list[dict], chunk_source: str, video_id: int | None):
    """Flashcards DB mein save karo + progress entry banao."""
    cur = conn.cursor()
    saved = 0

    for card in cards:
        # Flashcard insert
        cur.execute("""
            INSERT INTO flashcards (video_id, chunk_source, front, back, type, difficulty)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id;
        """, (
            video_id,
            chunk_source,
            card["front"],
            card["back"],
            card["type"],
            card["difficulty"],
        ))
        card_id = cur.fetchone()[0]

        # Progress entry banao (new card)
        cur.execute("""
            INSERT INTO flashcard_progress (card_id, status, ease, next_review)
            VALUES (%s, 'new', 'again', NOW());
        """, (card_id,))

        saved += 1

    conn.commit()
    cur.close()
    return saved


# ══════════════════════════════════════════════════════════════
#  EduNotes per-video path (additive — the day/folder helpers above and
#  the legacy CLI are unchanged).
#
#  Why the day helpers cannot select an EduNotes video: ``get_chunk_files``
#  derives the "day" from the PARENT FOLDER name (``Day-01``) and the video
#  number from a ``NN.`` filename prefix. EduNotes writes
#  ``chunks/video_{id}.json`` straight under ``chunks/``, so the parent folder
#  is ``chunks`` (day 0) and the filename has no ``NN.`` prefix (video 0) —
#  every day/video filter therefore returns nothing. ``get_video_id`` also
#  queried a ``videos.chunk_source`` column that the EduNotes ``videos`` table
#  does not have, so cards were always stored with ``video_id = NULL``.
#
#  The per-video path is keyed by the EduNotes video id instead: the caller
#  supplies it, ``videos`` (the authority on identity) confirms it exists,
#  and cards are stored with ``flashcards.video_id`` set.
# ══════════════════════════════════════════════════════════════
VIDEO_FLASHCARD_LOCK_NAMESPACE = 7102   # pg_advisory_xact_lock(namespace, video_id)


def video_chunk_source(video_id: int) -> str:
    """``flashcards.chunk_source`` value for a video (POSIX-style, OS independent)."""
    video_id = int(video_id)
    if video_id < 1:
        raise ValueError("video_id must be a positive integer.")
    return f"chunks/video_{video_id}.json"


def get_video_chunk_file(video_id: int) -> Path | None:
    """Return ``chunks/video_{id}.json`` if it exists, else None.

    Exact-name lookup: video 1 never matches video 10, 11, 100, ...
    """
    path = CHUNKS_DIR / f"video_{int(video_id)}.json"
    return path if path.is_file() else None


def load_video_chunk(video_id: int) -> tuple[Path, dict]:
    """Load a video's chunk file and verify it really belongs to ``video_id``.

    Raises:
        FileNotFoundError: no transcript file for the video.
        ValueError: unreadable file, or it declares a different video id.
    """
    path = get_video_chunk_file(video_id)
    if path is None:
        raise FileNotFoundError(f"No transcript chunk file for video {video_id}.")
    try:
        data = load_chunk(path)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Transcript file for video {video_id} is unreadable: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Transcript file for video {video_id} has an unexpected shape.")
    declared = data.get("video_id")
    if declared is not None and str(declared) != str(video_id):
        raise ValueError(
            f"{path.name} declares video_id={declared}; refusing to use it for video {video_id}."
        )
    return path, data


def video_exists(conn, video_id: int) -> bool:
    """EduNotes' ``videos`` table is the authority on video identity."""
    cur = conn.cursor()
    try:
        cur.execute("SELECT 1 FROM videos WHERE id = %s", (int(video_id),))
        return cur.fetchone() is not None
    finally:
        cur.close()


def fetch_video_flashcards(conn, video_id: int) -> list[dict]:
    """All flashcards that belong to ``video_id`` (and only that video)."""
    cur = conn.cursor()
    try:
        cur.execute(
            """
            SELECT id, front, back, type, difficulty, chunk_source
            FROM flashcards WHERE video_id = %s ORDER BY id;
            """,
            (int(video_id),),
        )
        rows = cur.fetchall()
    finally:
        cur.close()
    return [
        {"id": r[0], "front": r[1], "back": r[2], "type": r[3], "difficulty": r[4], "chunk_source": r[5]}
        for r in rows
    ]


def save_video_flashcards(
    conn,
    video_id: int,
    cards: list[dict],
    replace: bool = False,
) -> tuple[list[int], bool]:
    """Persist a video's flashcards atomically (idempotent / safely replaceable).

    One transaction, guarded by a per-video advisory lock:

    * ``replace=False`` and cards already exist -> nothing is written.
    * ``replace=True`` -> only THIS video's cards are removed, their
      ``flashcard_progress`` rows are deleted explicitly, and the new cards +
      fresh progress rows are inserted. Cards left behind with
      ``video_id IS NULL`` for this video's own chunk file by the old CLI
      path are adopted (replaced) in either mode instead of duplicated.
    * Any failure rolls back: the previous cards survive untouched.
    * Other videos' cards and legacy day-folder cards are never touched.

    Returns:
        ``(card_ids, created)`` — ``created`` False means existing cards were kept.
    """
    video_id = int(video_id)
    chunk_source = video_chunk_source(video_id)
    cur = conn.cursor()
    try:
        cur.execute("SELECT pg_advisory_xact_lock(%s, %s)", (VIDEO_FLASHCARD_LOCK_NAMESPACE, video_id))
        cur.execute("SELECT id FROM flashcards WHERE video_id = %s", (video_id,))
        owned_ids = [r[0] for r in cur.fetchall()]
        if owned_ids and not replace:
            conn.rollback()
            return owned_ids, False

        # Cards for THIS video's own chunk file that the old CLI path stored
        # with video_id NULL are adopted (replaced) rather than duplicated.
        cur.execute(
            "SELECT id FROM flashcards WHERE video_id IS NULL AND chunk_source = %s",
            (chunk_source,),
        )
        orphan_ids = [r[0] for r in cur.fetchall()]
        stale_ids = owned_ids + orphan_ids
        if stale_ids:
            cur.execute("DELETE FROM flashcard_progress WHERE card_id = ANY(%s)", (stale_ids,))
            cur.execute("DELETE FROM flashcards WHERE id = ANY(%s)", (stale_ids,))

        new_ids: list[int] = []
        for card in cards:
            cur.execute(
                """
                INSERT INTO flashcards (video_id, chunk_source, front, back, type, difficulty)
                VALUES (%s, %s, %s, %s, %s, %s) RETURNING id;
                """,
                (video_id, chunk_source, card["front"], card["back"], card["type"], card["difficulty"]),
            )
            card_id = cur.fetchone()[0]
            cur.execute(
                "INSERT INTO flashcard_progress (card_id, status, ease, next_review) "
                "VALUES (%s, 'new', 'again', NOW());",
                (card_id,),
            )
            new_ids.append(card_id)
        conn.commit()
        return new_ids, True
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()


# ──────────────────────────────────────────────
# Main Process
# ──────────────────────────────────────────────
def process_chunk_file(
    chunk_path: Path,
    conn,
    client: Groq,
    force: bool = False,
) -> int:
    """
    Ek chunk file ke liye flashcards generate karo.
    Returns number of cards saved.
    """
    chunk_source = str(chunk_path.relative_to(BASE_DIR))

    # Already generated check
    if not force and already_generated(conn, chunk_source):
        print(f"   ⏭️  Already done, skipping. (--force to regenerate)")
        return 0

    # Load chunk
    data = load_chunk(chunk_path)
    title    = data.get("filename", chunk_path.stem)
    segments = data.get("segments", [])

    if not segments:
        print(f"   ⚠️  No segments found.")
        return 0

    # Video ID nikalo
    video_id = get_video_id(conn, chunk_source)

    # AI se cards banao
    print(f"   🤖 AI generating flashcards …")
    cards = generate_flashcards_ai(title, segments, client)

    if not cards:
        print(f"   ⚠️  No cards generated.")
        return 0

    # Save karo
    saved = save_flashcards(conn, cards, chunk_source, video_id)
    print(f"   ✅ {saved} flashcards saved! ({sum(1 for c in cards if c['type']=='concept')} concept, {sum(1 for c in cards if c['type']=='code')} code)")
    return saved


# ──────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────
def parse_args():
    parser = argparse.ArgumentParser(
        description="Generate AI flashcards from video chunks."
    )
    parser.add_argument("--day",   type=int, default=None, help="Specific day (e.g. 1)")
    parser.add_argument("--video", type=int, default=None, help="Specific video number (e.g. 4)")
    parser.add_argument("--force", action="store_true",    help="Regenerate even if already done")
    return parser.parse_args()


def main():
    args = parse_args()

    print("=" * 55)
    print("  🃏 Flashcard Generator")
    print("=" * 55)

    # Init
    print("\n🔌 Connecting …")
    try:
        conn = connect_db()
        setup_tables(conn)
        print("   DB connected! ✅")
    except ConnectionError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)

    client = Groq(api_key=GROQ_API_KEY)

    # Chunk files dhundo
    chunk_files = get_chunk_files(args.day, args.video)
    if not chunk_files:
        print("\n⚠️  Koi chunk file nahi mili! Day/video number check karo.")
        sys.exit(0)

    print(f"\n📂 {len(chunk_files)} chunk files mili\n")

    # Process each file
    total_cards = 0
    for i, cf in enumerate(chunk_files, 1):
        rel = cf.relative_to(BASE_DIR)
        print(f"[{i}/{len(chunk_files)}] {rel}")
        try:
            saved = process_chunk_file(cf, conn, client, args.force)
            total_cards += saved
            # Rate limit avoid karne ke liye
            if saved > 0:
                time.sleep(1)
        except Exception as e:
            print(f"   ❌ Error: {e}")

    conn.close()

    print(f"\n{'='*55}")
    print(f"  ✅ Done! Total flashcards generated: {total_cards}")
    print(f"  Ab flashcard_review.py run karo! 🃏")
    print(f"{'='*55}")


if __name__ == "__main__":
    main()
