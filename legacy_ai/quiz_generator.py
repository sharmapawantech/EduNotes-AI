"""
quiz_generator.py — AI-Powered MCQ Quiz Generator

FAISS existing embeddings se Day-wise 20 MCQ quiz generate karta hai.
Generated quiz DB mein save hoti hai — dobara generate nahi hoti.

Usage:
    python quiz_generator.py --day 1    # Day 1 ka quiz generate karo
    python quiz_generator.py --all      # Saare days ka quiz generate karo
    python quiz_generator.py --force 1  # Day 1 ka quiz force regenerate

Install:
    pip install groq psycopg2-binary faiss-cpu sentence-transformers numpy
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import faiss
import psycopg2
from groq import Groq
from sentence_transformers import SentenceTransformer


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

BASE_DIR      = Path(__file__).parent
FAISS_DIR     = BASE_DIR / "faiss_index"
INDEX_PATH    = FAISS_DIR / "video_index.faiss"
METADATA_PATH = FAISS_DIR / "metadata.json"
CHUNKS_DIR    = BASE_DIR / "chunks"
EMBED_MODEL   = "all-MiniLM-L6-v2"

TOTAL_QUESTIONS = 20
PASSING_MARKS   = 10
# ══════════════════════════════════════════════════════════════


# ──────────────────────────────────────────────
# DB Setup
# ──────────────────────────────────────────────
CREATE_QUIZZES_TABLE = """
CREATE TABLE IF NOT EXISTS quizzes (
    id         SERIAL PRIMARY KEY,
    day        INTEGER NOT NULL UNIQUE,
    title      TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT NOW()
);
"""

CREATE_QUESTIONS_TABLE = """
CREATE TABLE IF NOT EXISTS quiz_questions (
    id          SERIAL PRIMARY KEY,
    quiz_id     INTEGER REFERENCES quizzes(id) ON DELETE CASCADE,
    question    TEXT NOT NULL,
    option_a    TEXT NOT NULL,
    option_b    TEXT NOT NULL,
    option_c    TEXT NOT NULL,
    option_d    TEXT NOT NULL,
    answer      TEXT NOT NULL CHECK (answer IN ('A','B','C','D')),
    explanation TEXT,
    difficulty  TEXT CHECK (difficulty IN ('easy','medium','hard')),
    created_at  TIMESTAMP DEFAULT NOW()
);
"""

CREATE_ATTEMPTS_TABLE = """
CREATE TABLE IF NOT EXISTS quiz_attempts (
    id           SERIAL PRIMARY KEY,
    quiz_id      INTEGER REFERENCES quizzes(id) ON DELETE CASCADE,
    student_name TEXT NOT NULL,
    roll_number  TEXT NOT NULL,
    score        INTEGER NOT NULL,
    total        INTEGER NOT NULL,
    passed       BOOLEAN NOT NULL,
    answers      JSONB,
    attempted_at TIMESTAMP DEFAULT NOW()
);
"""

CREATE_IDX_QUIZ_DAY     = "CREATE INDEX IF NOT EXISTS idx_quiz_day ON quizzes (day);"
CREATE_IDX_ATTEMPTS     = "CREATE INDEX IF NOT EXISTS idx_attempts_quiz ON quiz_attempts (quiz_id);"
CREATE_IDX_ATTEMPTS_STU = "CREATE INDEX IF NOT EXISTS idx_attempts_student ON quiz_attempts (student_name, roll_number);"


def connect_db():
    try:
        return psycopg2.connect(**DB_CONFIG)
    except psycopg2.OperationalError as e:
        raise ConnectionError(f"\n❌ DB connect fail!\n   {e}")


def setup_tables(conn):
    cur = conn.cursor()
    cur.execute(CREATE_QUIZZES_TABLE)
    cur.execute(CREATE_QUESTIONS_TABLE)
    cur.execute(CREATE_ATTEMPTS_TABLE)
    cur.execute(CREATE_IDX_QUIZ_DAY)
    cur.execute(CREATE_IDX_ATTEMPTS)
    cur.execute(CREATE_IDX_ATTEMPTS_STU)
    conn.commit()
    cur.close()


def quiz_exists(conn, day: int) -> bool:
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM quizzes WHERE day = %s", (day,))
    count = cur.fetchone()[0]
    cur.close()
    return count > 0


def delete_quiz(conn, day: int):
    cur = conn.cursor()
    cur.execute("DELETE FROM quizzes WHERE day = %s", (day,))
    conn.commit()
    cur.close()


# ──────────────────────────────────────────────
# FAISS — Day wise chunks nikalo
# ──────────────────────────────────────────────
def load_faiss(embed_model: SentenceTransformer) -> tuple:
    index    = faiss.read_index(str(INDEX_PATH))
    with METADATA_PATH.open("r", encoding="utf-8") as f:
        metadata = json.load(f)
    return index, metadata


def get_day_chunks(day: int, metadata: list[dict]) -> list[dict]:
    """
    Metadata se Day-wise chunks nikalo.
    source mein 'Day - 01' pattern dhundho.
    """
    day_str = f"Day - {day:02d}"
    chunks  = [m for m in metadata if day_str in m.get("source", "")]
    return chunks


def get_day_context(day: int, metadata: list[dict], max_chars: int = 8000) -> str:
    """
    Day ke chunks ko ek context string mein join karo.
    Max chars limit rakho — Groq token limit ke liye.
    """
    chunks  = get_day_chunks(day, metadata)
    if not chunks:
        return ""

    # Source wise group karo
    sources = {}
    for c in chunks:
        src = c["source"]
        if src not in sources:
            sources[src] = []
        sources[src].append(c["text"])

    context_parts = []
    total_chars   = 0

    for src, texts in sources.items():
        # Video title nikalo
        title = Path(src).stem
        combined = " ".join(texts)

        part = f"[{title}]\n{combined}\n"
        if total_chars + len(part) > max_chars:
            # Truncate karo
            remaining = max_chars - total_chars
            if remaining > 200:
                context_parts.append(part[:remaining] + "...")
            break

        context_parts.append(part)
        total_chars += len(part)

    return "\n".join(context_parts)


# ──────────────────────────────────────────────
# AI — Quiz Generate
# ──────────────────────────────────────────────
SYSTEM_PROMPT = """You are an expert educator creating multiple choice quiz questions from a video lecture transcript.

The subject can be anything the video teaches. Judge the level and terminology from the transcript itself.

Rules:
- Generate up to 20 questions; generate fewer if the transcript is short or covers little - never pad
- 4 options each (A, B, C, D); exactly one correct answer
- Roughly 30% easy (recall), 45% medium (understanding), 25% hard (application)
- Questions must be based ONLY on the provided transcript; never rely on outside knowledge
- Do not ask about anything the transcript does not actually say
- Do not repeat or rephrase a question; cover different parts of the content
- Write the questions in the same language as the transcript
- Include a brief explanation of why the correct answer is right, grounded in the transcript

Return ONLY a valid JSON array, no explanation, no markdown backticks:
[
  {
    "question": "Question text here?",
    "option_a": "First option",
    "option_b": "Second option",
    "option_c": "Third option",
    "option_d": "Fourth option",
    "answer": "A",
    "explanation": "Brief explanation why A is correct",
    "difficulty": "easy"
  }
]"""


def generate_quiz_ai(
    day: int,
    context: str,
    client: Groq,
    label: str | None = None,
    errors: list[str] | None = None,
) -> list[dict]:
    """Groq AI se 20 MCQ generate karo.

    Args:
        day: Legacy day number (used for the prompt heading when ``label`` is None).
        context: Transcript context the questions must be based on.
        client: Groq client.
        label: Optional heading replacing ``Day {day}`` — used by the EduNotes
            per-video path, where there is no meaningful day number.
        errors: Optional list; when given, the reason for any failure
            (JSON parse error, API error) is appended so callers can surface
            it instead of only seeing an empty result.
    """
    heading = label or f"Day {day}"

    user_prompt = f"""{heading} transcript:

{context}

Generate up to 20 MCQ questions based ONLY on this transcript.
Return ONLY JSON array."""

    try:
        response = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": user_prompt},
            ],
            max_tokens=4000,
            temperature=0.3,
        )
        raw = response.choices[0].message.content.strip()
        raw = re.sub(r"```json|```", "", raw).strip()

        questions = json.loads(raw)

        # Validate & normalize
        valid = []
        if isinstance(questions, list):
            for q in questions:
                if not isinstance(q, dict):
                    continue
                required = ("question", "option_a", "option_b", "option_c", "option_d", "answer")
                if not all(isinstance(q.get(k), str) and q[k].strip() for k in required):
                    continue
                ans = q["answer"].strip().upper()
                if ans not in ("A", "B", "C", "D"):
                    continue
                diff = str(q.get("difficulty") or "medium").strip().lower()
                if diff not in ("easy", "medium", "hard"):
                    diff = "medium"
                valid.append({
                    "question": q["question"].strip(),
                    "option_a": q["option_a"].strip(),
                    "option_b": q["option_b"].strip(),
                    "option_c": q["option_c"].strip(),
                    "option_d": q["option_d"].strip(),
                    "answer": ans,
                    "difficulty": diff,
                    "explanation": str(q.get("explanation") or "").strip(),
                })

        return valid[:20]    # max 20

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
def save_quiz(conn, day: int, questions: list[dict]) -> int:
    """Quiz aur questions DB mein save karo. Returns quiz_id."""
    cur = conn.cursor()

    # Quiz entry
    cur.execute("""
        INSERT INTO quizzes (day, title)
        VALUES (%s, %s)
        RETURNING id;
    """, (day, f"Day {day} Assessment Quiz"))
    quiz_id = cur.fetchone()[0]

    # Questions save
    for q in questions:
        cur.execute("""
            INSERT INTO quiz_questions
                (quiz_id, question, option_a, option_b, option_c, option_d,
                 answer, explanation, difficulty)
            VALUES
                (%s, %s, %s, %s, %s, %s, %s, %s, %s);
        """, (
            quiz_id,
            q["question"],
            q["option_a"],
            q["option_b"],
            q["option_c"],
            q["option_d"],
            q["answer"],
            q["explanation"],
            q["difficulty"],
        ))

    conn.commit()
    cur.close()
    return quiz_id


# ──────────────────────────────────────────────
# Process
# ──────────────────────────────────────────────
def process_day(day: int, metadata: list, conn, client: Groq, force: bool = False):
    print(f"\n{'─'*55}")
    print(f"  📝 Day {day} Quiz Generate kar raha hun …")
    print(f"{'─'*55}")

    # Already exists check
    if not force and quiz_exists(conn, day):
        print(f"  ⏭️  Day {day} quiz already exists! (--force to regenerate)")
        return

    if force and quiz_exists(conn, day):
        delete_quiz(conn, day)
        print(f"  🗑️  Purana quiz delete kiya.")

    # Context nikalo
    context = get_day_context(day, metadata)
    if not context:
        print(f"  ⚠️  Day {day} ke chunks nahi mile! embeddings mein hai?")
        return

    chunks_count = len(get_day_chunks(day, metadata))
    print(f"  📚 {chunks_count} chunks mile Day {day} ke liye")
    print(f"  🤖 AI se 20 questions generate kar raha hun …")

    # Generate
    questions = generate_quiz_ai(day, context, client)

    if not questions:
        print(f"  ❌ Questions generate nahi hue!")
        return

    if len(questions) < 20:
        print(f"  ⚠️  Sirf {len(questions)} questions generate hue (20 chahiye the)")

    # Save
    quiz_id = save_quiz(conn, day, questions)

    easy   = sum(1 for q in questions if q["difficulty"] == "easy")
    medium = sum(1 for q in questions if q["difficulty"] == "medium")
    hard   = sum(1 for q in questions if q["difficulty"] == "hard")

    print(f"  ✅ {len(questions)} questions saved! (Quiz ID: {quiz_id})")
    print(f"     🟢 Easy: {easy}  🟡 Medium: {medium}  🔴 Hard: {hard}")


# ══════════════════════════════════════════════════════════════
#  EduNotes per-video path (additive — the day-based helpers above are
#  untouched and the legacy CLI keeps working exactly as before).
#
#  EduNotes writes one transcript file per uploaded video:
#      chunks/video_{video_id}.json
#  and owns video identity in its ``videos`` table. Quizzes for a video are
#  stored in the same ``quizzes`` table, linked through ``quizzes.video_id``.
#  ``quizzes.day`` is NOT NULL UNIQUE (legacy), so a video quiz stores the
#  NEGATIVE video id there: legacy days are always >= 1, therefore a video
#  quiz can never collide with (or be deleted by) a day-based quiz.
# ══════════════════════════════════════════════════════════════
VIDEO_QUIZ_LOCK_NAMESPACE = 7101   # pg_advisory_xact_lock(namespace, video_id)


def video_quiz_day(video_id: int) -> int:
    """Legacy ``day`` key used to store a video's quiz (always negative)."""
    video_id = int(video_id)
    if video_id < 1:
        raise ValueError("video_id must be a positive integer.")
    return -video_id


def video_chunk_path(video_id: int) -> Path:
    """Path of the transcript file EduNotes writes for ``video_id``.

    The id is formatted as an integer into the file name, so ``video_1``
    can never match ``video_10`` / ``video_11`` (no prefix/substring matching).
    """
    video_id = int(video_id)
    if video_id < 1:
        raise ValueError("video_id must be a positive integer.")
    return CHUNKS_DIR / f"video_{video_id}.json"


def load_video_transcript(video_id: int) -> dict:
    """Load ``chunks/video_{video_id}.json`` and verify it belongs to the video.

    Raises:
        FileNotFoundError: The video has no transcript file yet.
        ValueError: The file is unreadable or declares a different video id.
    """
    path = video_chunk_path(video_id)
    if not path.is_file():
        raise FileNotFoundError(f"No transcript chunk file for video {video_id}: {path.name}")
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Transcript file for video {video_id} is unreadable: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Transcript file for video {video_id} has an unexpected shape.")
    declared = data.get("video_id")
    if declared is not None and str(declared) != str(video_id):
        raise ValueError(
            f"{path.name} declares video_id={declared}; refusing to use it for video {video_id}."
        )
    return data


def get_video_context(video_id: int, max_chars: int = 8000) -> str:
    """Build the quiz context for ONE video (the per-video ``get_day_context``).

    Uses only that video's transcript. When the transcript is longer than
    ``max_chars`` it is sampled in evenly spaced windows across the whole
    video, so questions cover the lecture end-to-end instead of only its
    first minutes.
    """
    data = load_video_transcript(video_id)
    segments = data.get("segments") or []
    texts = [str(s.get("text", "")).strip() for s in segments if str(s.get("text", "")).strip()]
    if not texts:
        full = str(data.get("full_text") or "").strip()
        texts = [full] if full else []
    if not texts:
        return ""

    combined = " ".join(texts)
    title = str(data.get("title") or Path(str(data.get("filename") or f"video_{video_id}")).stem)
    header = f"[{title}]\n"
    budget = max_chars - len(header) - 1
    if len(combined) > budget:
        windows = 8
        separator = " … "
        window_size = max((budget - len(separator) * (windows - 1)) // windows, 1)
        # Evenly spaced windows; the last one ends exactly at the end of the transcript.
        step = (len(combined) - window_size) / (windows - 1)
        parts = [combined[int(i * step): int(i * step) + window_size] for i in range(windows)]
        combined = separator.join(p.strip() for p in parts)[:budget]
    return f"{header}{combined}\n"


def get_video_quiz_id(conn, video_id: int) -> int | None:
    cur = conn.cursor()
    try:
        cur.execute("SELECT id FROM quizzes WHERE video_id = %s", (int(video_id),))
        row = cur.fetchone()
    finally:
        cur.close()
    return row[0] if row else None


def video_quiz_exists(conn, video_id: int) -> bool:
    return get_video_quiz_id(conn, video_id) is not None


def video_exists(conn, video_id: int) -> bool:
    """EduNotes' ``videos`` table is the authority on video identity."""
    cur = conn.cursor()
    try:
        cur.execute("SELECT 1 FROM videos WHERE id = %s", (int(video_id),))
        return cur.fetchone() is not None
    finally:
        cur.close()


def save_video_quiz(
    conn,
    video_id: int,
    questions: list[dict],
    title: str | None = None,
    replace: bool = False,
) -> tuple[int, bool]:
    """Persist a video's quiz atomically.

    Everything happens in ONE transaction guarded by a per-video advisory
    lock: concurrent generations for the same video serialize, and a failure
    at any point leaves the previous quiz (if any) untouched.

    Args:
        replace: When False and the video already has a quiz, nothing is
            written and the existing quiz id is returned.

    Returns:
        ``(quiz_id, created)`` — ``created`` is False when an existing quiz
        was kept.
    """
    video_id = int(video_id)
    day = video_quiz_day(video_id)
    cur = conn.cursor()
    try:
        cur.execute("SELECT pg_advisory_xact_lock(%s, %s)", (VIDEO_QUIZ_LOCK_NAMESPACE, video_id))
        cur.execute("SELECT id FROM quizzes WHERE video_id = %s", (video_id,))
        existing = cur.fetchone()
        if existing and not replace:
            conn.rollback()
            return existing[0], False
        if existing:
            # Questions (and attempts against them) cascade with the quiz.
            cur.execute("DELETE FROM quizzes WHERE video_id = %s", (video_id,))

        cur.execute(
            "INSERT INTO quizzes (day, title, video_id) VALUES (%s, %s, %s) RETURNING id;",
            (day, title or f"Video {video_id} Quiz", video_id),
        )
        quiz_id = cur.fetchone()[0]
        for q in questions:
            cur.execute(
                """
                INSERT INTO quiz_questions
                    (quiz_id, question, option_a, option_b, option_c, option_d,
                     answer, explanation, difficulty)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s);
                """,
                (
                    quiz_id, q["question"], q["option_a"], q["option_b"], q["option_c"],
                    q["option_d"], q["answer"], q["explanation"], q["difficulty"],
                ),
            )
        conn.commit()
        return quiz_id, True
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()


def fetch_video_quiz(conn, video_id: int) -> dict | None:
    """Read a video's quiz (including the answer key — server side only)."""
    cur = conn.cursor()
    try:
        cur.execute("SELECT id, title FROM quizzes WHERE video_id = %s", (int(video_id),))
        quiz = cur.fetchone()
        if quiz is None:
            return None
        cur.execute(
            """
            SELECT id, question, option_a, option_b, option_c, option_d,
                   answer, explanation, difficulty
            FROM quiz_questions WHERE quiz_id = %s ORDER BY id;
            """,
            (quiz[0],),
        )
        rows = cur.fetchall()
    finally:
        cur.close()
    return {
        "quiz_id": quiz[0],
        "title": quiz[1],
        "questions": [
            {
                "id": r[0], "question": r[1], "option_a": r[2], "option_b": r[3],
                "option_c": r[4], "option_d": r[5], "answer": r[6],
                "explanation": r[7] or "", "difficulty": r[8],
            }
            for r in rows
        ],
    }


# ──────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────
def parse_args():
    parser = argparse.ArgumentParser(
        description="Generate Day-wise MCQ Quiz from FAISS chunks."
    )
    parser.add_argument("--day",   type=int, default=None, help="Specific day (e.g. 1)")
    parser.add_argument("--all",   action="store_true",    help="Saare days ka quiz generate karo")
    parser.add_argument("--force", type=int, default=None, help="Force regenerate specific day")
    return parser.parse_args()


def get_available_days(metadata: list) -> list[int]:
    """Metadata se available days nikalo."""
    days = set()
    for m in metadata:
        match = re.search(r"Day - (\d+)", m.get("source", ""))
        if match:
            days.add(int(match.group(1)))
    return sorted(days)


def main():
    args = parse_args()

    print("=" * 55)
    print("  📝 Quiz Generator — Day wise MCQ")
    print("=" * 55)

    # DB connect
    print("\n🔌 Connecting …")
    try:
        conn = connect_db()
        setup_tables(conn)
        print("   DB connected! ✅")
    except ConnectionError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)

    # Groq client
    client = Groq(api_key=GROQ_API_KEY)

    # FAISS load
    print("\n📦 FAISS load kar raha hun …")
    embed_model = SentenceTransformer(EMBED_MODEL)
    _, metadata = load_faiss(embed_model)
    print(f"   ✅ {len(metadata)} chunks loaded!")

    # Available days
    available_days = get_available_days(metadata)
    print(f"   📅 Available days: {available_days}")

    # Force regenerate
    if args.force:
        process_day(args.force, metadata, conn, client, force=True)

    # Specific day
    elif args.day:
        if args.day not in available_days:
            print(f"\n❌ Day {args.day} chunks nahi mile!")
            print(f"   Available: {available_days}")
            sys.exit(1)
        process_day(args.day, metadata, conn, client)

    # All days
    elif args.all:
        print(f"\n📅 {len(available_days)} days process karunga …")
        for day in available_days:
            try:
                process_day(day, metadata, conn, client)
                time.sleep(2)   # Rate limit avoid karo
            except Exception as e:
                print(f"   ❌ Day {day} error: {e}")

    else:
        print("\n⚠️  Kuch specify nahi kiya!")
        print("   python quiz_generator.py --day 1")
        print("   python quiz_generator.py --all")
        sys.exit(0)

    conn.close()

    print(f"\n{'='*55}")
    print(f"  ✅ Quiz generation done!")
    print(f"  Ab quiz_attempt.py run karo! 🎯")
    print(f"{'='*55}")


if __name__ == "__main__":
    main()
