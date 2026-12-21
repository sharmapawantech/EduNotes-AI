"""
flashcard_review.py — Spaced Repetition Flashcard Review

Terminal mein flashcards review karo with spaced repetition.

    Again 🔴 → kal phir dikhao
    Hard  🟡 → 3 din baad
    Easy  🟢 → 7 din baad

Usage:
    python flashcard_review.py              # due cards review karo
    python flashcard_review.py --day 1      # Day 1 ke cards
    python flashcard_review.py --all        # saare pending cards
    python flashcard_review.py --stats      # progress dekho

Install:
    pip install psycopg2-binary
"""

import argparse
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import psycopg2


# ══════════════════════════════════════════════════════════════
#  ✏️  CONFIG
# ══════════════════════════════════════════════════════════════
DB_CONFIG = {
    "host":     os.getenv("DATABASE__HOST", "localhost"),
    "port":     int(os.getenv("DATABASE__PORT", "5432")),
    "database": os.getenv("DATABASE__NAME", "ai_project"),
    "user":     os.getenv("DATABASE__USER", "postgres"),
    "password": os.getenv("DATABASE__PASSWORD", "1234"),
}
# ══════════════════════════════════════════════════════════════

# Spaced repetition intervals
INTERVALS = {
    "again": timedelta(days=1),
    "hard":  timedelta(days=3),
    "easy":  timedelta(days=7),
}

STATUS_MAP = {
    "again": "learning",
    "hard":  "learning",
    "easy":  "mastered",
}


# ──────────────────────────────────────────────
# DB
# ──────────────────────────────────────────────
def connect_db():
    try:
        return psycopg2.connect(**DB_CONFIG)
    except psycopg2.OperationalError as e:
        raise ConnectionError(f"\n❌ DB connect fail!\n   {e}")


def get_due_cards(conn, day: int = None, limit: int = 20) -> list[dict]:
    """
    Review ke liye due cards fetch karo.
    new cards + cards whose next_review <= NOW()
    """
    cur = conn.cursor()

    day_filter = ""
    params = []

    if day is not None:
        day_filter = """
            AND f.chunk_source LIKE %s
        """
        params.append(f"%Day - {day:02d}%")

    params.append(limit)

    cur.execute(f"""
        SELECT
            f.id,
            f.front,
            f.back,
            f.type,
            f.difficulty,
            f.chunk_source,
            COALESCE(fp.status, 'new') as status,
            COALESCE(fp.ease, 'again') as ease,
            fp.id as progress_id
        FROM flashcards f
        LEFT JOIN flashcard_progress fp ON fp.card_id = f.id
        WHERE (
            fp.id IS NULL
            OR fp.status = 'new'
            OR (fp.status = 'learning' AND fp.next_review <= NOW())
        )
        {day_filter}
        ORDER BY
            CASE COALESCE(fp.status, 'new')
                WHEN 'new'      THEN 1
                WHEN 'learning' THEN 2
                WHEN 'mastered' THEN 3
            END,
            fp.next_review ASC NULLS FIRST
        LIMIT %s;
    """, params)

    rows = cur.fetchall()
    cur.close()

    return [
        {
            "id":          r[0],
            "front":       r[1],
            "back":        r[2],
            "type":        r[3],
            "difficulty":  r[4],
            "source":      r[5],
            "status":      r[6],
            "ease":        r[7],
            "progress_id": r[8],
        }
        for r in rows
    ]


def update_progress(conn, card: dict, ease: str):
    """Card ka progress update karo after review."""
    cur = conn.cursor()
    next_review = datetime.now() + INTERVALS[ease]
    new_status  = STATUS_MAP[ease]

    if card["progress_id"]:
        # Update existing
        cur.execute("""
            UPDATE flashcard_progress
            SET ease        = %s,
                status      = %s,
                next_review = %s,
                reviewed_at = NOW()
            WHERE id = %s;
        """, (ease, new_status, next_review, card["progress_id"]))
    else:
        # Insert new progress
        cur.execute("""
            INSERT INTO flashcard_progress (card_id, status, ease, next_review, reviewed_at)
            VALUES (%s, %s, %s, %s, NOW());
        """, (card["id"], new_status, ease, next_review))

    conn.commit()
    cur.close()


def get_stats(conn) -> dict:
    """Overall progress stats."""
    cur = conn.cursor()
    cur.execute("""
        SELECT
            COUNT(DISTINCT f.id)                                          as total,
            COUNT(DISTINCT CASE WHEN fp.status = 'new'      THEN f.id END) as new_cards,
            COUNT(DISTINCT CASE WHEN fp.status = 'learning' THEN f.id END) as learning,
            COUNT(DISTINCT CASE WHEN fp.status = 'mastered' THEN f.id END) as mastered,
            COUNT(DISTINCT CASE WHEN fp.next_review <= NOW() THEN f.id END) as due_now
        FROM flashcards f
        LEFT JOIN flashcard_progress fp ON fp.card_id = f.id;
    """)
    row = cur.fetchone()
    cur.close()
    return {
        "total":    row[0],
        "new":      row[1],
        "learning": row[2],
        "mastered": row[3],
        "due_now":  row[4],
    }


def get_day_stats(conn) -> list[dict]:
    """Day wise stats."""
    cur = conn.cursor()
    cur.execute("""
        SELECT
            f.chunk_source,
            COUNT(f.id)                                                      as total,
            COUNT(CASE WHEN fp.status = 'mastered' THEN 1 END)              as mastered
        FROM flashcards f
        LEFT JOIN flashcard_progress fp ON fp.card_id = f.id
        GROUP BY f.chunk_source
        ORDER BY f.chunk_source;
    """)
    rows = cur.fetchall()
    cur.close()
    return [{"source": r[0], "total": r[1], "mastered": r[2]} for r in rows]


# ──────────────────────────────────────────────
# Display helpers
# ──────────────────────────────────────────────
def clear():
    os.system("cls" if os.name == "nt" else "clear")


def print_card_front(card: dict, current: int, total: int):
    clear()
    type_emoji = "💻" if card["type"] == "code" else "📖"
    diff_color = {"easy": "🟢", "medium": "🟡", "hard": "🔴"}

    print("=" * 60)
    print(f"  🃏 Flashcard Review   [{current}/{total}]")
    print(f"  {type_emoji} {card['type'].upper()}   {diff_color[card['difficulty']]} {card['difficulty'].upper()}")
    print("=" * 60)
    print()
    print(f"  ❓ QUESTION:")
    print()

    # Word wrap
    words = card["front"].split()
    line = []
    for w in words:
        if sum(len(x)+1 for x in line) + len(w) > 55:
            print(f"  {' '.join(line)}")
            line = [w]
        else:
            line.append(w)
    if line:
        print(f"  {' '.join(line)}")

    print()
    print("─" * 60)
    print()
    input("  Press ENTER to reveal answer … ")


def print_card_back(card: dict):
    clear()
    type_emoji = "💻" if card["type"] == "code" else "📖"

    print("=" * 60)
    print(f"  🃏 Flashcard Review   {type_emoji} {card['type'].upper()}")
    print("=" * 60)
    print()
    print(f"  ❓ {card['front']}")
    print()
    print("─" * 60)
    print()
    print(f"  ✅ ANSWER:")
    print()

    # Show answer — code blocks special formatting
    if card["type"] == "code":
        print("  ┌─ Code ──────────────────────────────────────────")
        for line in card["back"].split("\n"):
            print(f"  │  {line}")
        print("  └─────────────────────────────────────────────────")
    else:
        words = card["back"].split()
        line = []
        for w in words:
            if sum(len(x)+1 for x in line) + len(w) > 55:
                print(f"  {' '.join(line)}")
                line = [w]
            else:
                line.append(w)
        if line:
            print(f"  {' '.join(line)}")

    print()
    print("─" * 60)
    print()
    print("  How did you do?")
    print()
    print("  [1] 🔴 Again  — bilkul yaad nahi  (1 din baad)")
    print("  [2] 🟡 Hard   — thoda yaad tha    (3 din baad)")
    print("  [3] 🟢 Easy   — bilkul yaad tha   (7 din baad)")
    print()


def get_ease_input() -> str:
    """1/2/3 input lo aur ease return karo."""
    ease_map = {"1": "again", "2": "hard", "3": "easy"}
    while True:
        choice = input("  Choice (1/2/3): ").strip()
        if choice in ease_map:
            return ease_map[choice]
        print("  Sirf 1, 2 ya 3 enter karo!")


def print_stats(conn):
    """Stats print karo."""
    clear()
    stats = get_stats(conn)
    day_stats = get_day_stats(conn)

    print("=" * 60)
    print("  📊 Flashcard Progress")
    print("=" * 60)
    print()
    print(f"  Total Cards : {stats['total']}")
    print(f"  🆕 New      : {stats['new']}")
    print(f"  📚 Learning : {stats['learning']}")
    print(f"  ✅ Mastered : {stats['mastered']}")
    print(f"  ⏰ Due Now  : {stats['due_now']}")
    print()

    if stats["total"] > 0:
        pct = round(stats["mastered"] / stats["total"] * 100)
        bar = "█" * (pct // 5) + "░" * (20 - pct // 5)
        print(f"  Progress: [{bar}] {pct}%")

    print()
    print("─" * 60)
    print("  📁 Video-wise Progress:")
    print()

    prev_day = None
    for ds in day_stats:
        # Day header
        day_match = Path(ds["source"]).parent.name
        if day_match != prev_day:
            print(f"  📅 {day_match}")
            prev_day = day_match

        title = Path(ds["source"]).stem
        pct = round(ds["mastered"] / ds["total"] * 100) if ds["total"] > 0 else 0
        bar = "█" * (pct // 10) + "░" * (10 - pct // 10)
        print(f"     {title[:35]:<35} [{bar}] {ds['mastered']}/{ds['total']}")

    print()


# ──────────────────────────────────────────────
# Review Session
# ──────────────────────────────────────────────
def run_review(conn, day: int = None, show_all: bool = False):
    """Main review loop."""
    limit = 50 if show_all else 20
    cards = get_due_cards(conn, day=day, limit=limit)

    if not cards:
        clear()
        print("=" * 60)
        print("  🎉 Koi due card nahi hai!")
        print()
        if day:
            print(f"  Day {day} ke saare cards review ho gaye!")
        else:
            print("  Saare cards review ho gaye! Wapas aao kal.")
        print("=" * 60)
        return

    total = len(cards)
    session_stats = {"again": 0, "hard": 0, "easy": 0}

    for i, card in enumerate(cards, 1):
        # Front dikhao
        print_card_front(card, i, total)

        # Back dikhao
        print_card_back(card)

        # Input lo
        ease = get_ease_input()
        session_stats[ease] += 1

        # Progress update karo
        update_progress(conn, card, ease)

        print(f"\n  ✅ Saved! Next review: {ease} → {INTERVALS[ease].days} din baad")
        print()

        if i < total:
            input("  Press ENTER for next card … ")

    # Session summary
    clear()
    print("=" * 60)
    print("  🎊 Session Complete!")
    print("=" * 60)
    print()
    print(f"  Cards reviewed : {total}")
    print(f"  🔴 Again       : {session_stats['again']}")
    print(f"  🟡 Hard        : {session_stats['hard']}")
    print(f"  🟢 Easy        : {session_stats['easy']}")
    print()
    print("  Kal phir aana! 💪")
    print("=" * 60)


# ──────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────
def parse_args():
    parser = argparse.ArgumentParser(
        description="Spaced repetition flashcard review."
    )
    parser.add_argument("--day",   type=int,        default=None,  help="Day number (e.g. 1)")
    parser.add_argument("--all",   action="store_true",             help="Show all pending cards")
    parser.add_argument("--stats", action="store_true",             help="Progress stats dekho")
    return parser.parse_args()


def main():
    args = parse_args()

    try:
        conn = connect_db()
    except ConnectionError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)

    if args.stats:
        print_stats(conn)
        conn.close()
        return

    run_review(conn, day=args.day, show_all=args.all)
    conn.close()


if __name__ == "__main__":
    main()
