"""
db_populate.py — Auto-populate PostgreSQL with video metadata

Scans vids/ folder automatically and inserts all videos into the database.
Matches each video with its corresponding audio and chunk files.

Usage:
    python db_populate.py           # insert all videos
    python db_populate.py --dry-run # preview without inserting

Install:
    pip install psycopg2-binary
"""

import argparse
import os
import re
import sys
from pathlib import Path

import psycopg2
from psycopg2.extras import execute_values


# ══════════════════════════════════════════════════════════════
#  ✏️  APNA CONFIG YAHAN BHARO (db_setup.py jaisa hi hona chahiye)
# ══════════════════════════════════════════════════════════════
DB_CONFIG = {
    "host":     "localhost",
    "port":     5432,
    "database": "ai_project",
    "user":     "postgres",
    "password": os.getenv("LEGACY_DATABASE_PASSWORD", ""),
}

BASE_DIR   = Path(__file__).parent        # D:\ai_project
VIDS_DIR   = BASE_DIR / "vids"
AUDIOS_DIR = BASE_DIR / "audios"
CHUNKS_DIR = BASE_DIR / "chunks"
# ══════════════════════════════════════════════════════════════

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".avi"}
AUDIO_EXTENSIONS = {".mp3", ".wav"}


# ──────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────
def extract_day(folder_name: str) -> int:
    """'Day - 01' → 1"""
    match = re.search(r"\d+", folder_name)
    return int(match.group()) if match else 0


def extract_video_number(filename: str) -> int:
    """'04. Paragraph Element.mp4' → 4"""
    match = re.match(r"^(\d+)\.", filename)
    return int(match.group(1)) if match else 0


def extract_title(filename: str) -> str:
    """'04. Paragraph Element.mp4' → 'Paragraph Element'"""
    # Remove leading number and dot
    name = re.sub(r"^\d+\.\s*", "", Path(filename).stem)
    return name.strip()


def find_matching_audio(video_path: Path) -> str | None:
    """
    vids/Day - 01/04. Paragraph Element.mp4
    → audios/Day - 01/04. Paragraph Element.mp3
    """
    relative = video_path.relative_to(VIDS_DIR)
    for ext in AUDIO_EXTENSIONS:
        audio_path = AUDIOS_DIR / relative.parent / (relative.stem + ext)
        if audio_path.exists():
            return str(audio_path.relative_to(BASE_DIR))
    return None


def find_matching_chunk(video_path: Path) -> str | None:
    """
    vids/Day - 01/04. Paragraph Element.mp4
    → chunks/Day - 01/04. Paragraph Element.json
    """
    relative = video_path.relative_to(VIDS_DIR)
    chunk_path = CHUNKS_DIR / relative.parent / (relative.stem + ".json")
    if chunk_path.exists():
        return str(chunk_path.relative_to(BASE_DIR))
    return None


# ──────────────────────────────────────────────
# Scanner
# ──────────────────────────────────────────────
def scan_videos() -> list[dict]:
    """Scan vids/ folder and return list of video metadata dicts."""
    if not VIDS_DIR.exists():
        raise FileNotFoundError(
            f"vids/ folder nahi mila at: {VIDS_DIR}\n"
            "BASE_DIR sahi set hai?"
        )

    videos = []
    video_files = sorted([
        p for p in VIDS_DIR.rglob("*")
        if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
    ])

    if not video_files:
        print("⚠️  Koi video file nahi mili vids/ folder mein!")
        return []

    for vf in video_files:
        day_folder = vf.parent.name           # "Day - 01"
        day = extract_day(day_folder)
        video_number = extract_video_number(vf.name)
        title = extract_title(vf.name)
        local_path = str(vf.relative_to(BASE_DIR))
        audio_path = find_matching_audio(vf)
        chunk_source = find_matching_chunk(vf)

        if not chunk_source:
            print(f"   ⚠️  Chunk nahi mila for: {local_path} — skipping")
            continue

        videos.append({
            "title":        title,
            "day":          day,
            "video_number": video_number,
            "local_path":   local_path,
            "audio_path":   audio_path,
            "chunk_source": chunk_source,
        })

    return videos


# ──────────────────────────────────────────────
# Database insert
# ──────────────────────────────────────────────
def connect():
    if not DB_CONFIG.get("password"):
        raise RuntimeError(
            "Set LEGACY_DATABASE_PASSWORD before running this legacy standalone CLI."
        )
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        return conn
    except psycopg2.OperationalError as e:
        raise ConnectionError(
            f"\n❌ PostgreSQL se connect nahi ho paya!\n"
            f"   Error: {e}\n"
            f"   Pehle db_setup.py run kiya?\n"
        )


def insert_videos(videos: list[dict], conn) -> tuple[int, int]:
    """
    Insert videos into DB.
    Returns (inserted_count, skipped_count).
    """
    inserted = 0
    skipped = 0
    cur = conn.cursor()

    for v in videos:
        try:
            cur.execute("""
                INSERT INTO videos
                    (title, day, video_number, local_path, audio_path, chunk_source)
                VALUES
                    (%(title)s, %(day)s, %(video_number)s,
                     %(local_path)s, %(audio_path)s, %(chunk_source)s)
                ON CONFLICT (local_path) DO UPDATE SET
                    title        = EXCLUDED.title,
                    day          = EXCLUDED.day,
                    video_number = EXCLUDED.video_number,
                    audio_path   = EXCLUDED.audio_path,
                    chunk_source = EXCLUDED.chunk_source;
            """, v)
            inserted += 1
        except Exception as e:
            print(f"   ⚠️  Insert fail: {v['local_path']} → {e}")
            skipped += 1

    conn.commit()
    cur.close()
    return inserted, skipped


# ──────────────────────────────────────────────
# Preview (dry run)
# ──────────────────────────────────────────────
def print_preview(videos: list[dict]) -> None:
    print(f"\n{'─'*70}")
    print(f"  {'#':<4} {'Day':<6} {'No.':<5} {'Title':<35} {'Audio':<6} {'Chunk':<6}")
    print(f"{'─'*70}")
    for i, v in enumerate(videos, 1):
        has_audio = "✅" if v["audio_path"] else "❌"
        has_chunk = "✅" if v["chunk_source"] else "❌"
        print(
            f"  {i:<4} {v['day']:<6} {v['video_number']:<5} "
            f"{v['title'][:34]:<35} {has_audio:<6} {has_chunk:<6}"
        )
    print(f"{'─'*70}")
    print(f"  Total: {len(videos)} videos\n")


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────
def parse_args():
    parser = argparse.ArgumentParser(
        description="Auto-populate PostgreSQL with video metadata."
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Preview what will be inserted without touching the database"
    )
    return parser.parse_args()


def main():
    args = parse_args()

    print("=" * 50)
    print("  Video RAG — Database Populate")
    print("=" * 50)

    # Step 1 — Scan
    print(f"\n📂 Step 1: vids/ folder scan kar raha hun …")
    print(f"   Base dir: {BASE_DIR}")
    try:
        videos = scan_videos()
    except FileNotFoundError as e:
        print(f"\n[ERROR] {e}", file=sys.stderr)
        sys.exit(1)

    if not videos:
        print("Koi video nahi mili. Khatam.")
        return

    print(f"   {len(videos)} videos mili! ✅")

    # Step 2 — Preview
    print(f"\n📋 Step 2: Preview —")
    print_preview(videos)

    # Dry run mode
    if args.dry_run:
        print("ℹ️  Dry run mode — database mein kuch insert nahi hua.")
        print("   Actual insert ke liye: python db_populate.py")
        return

    # Step 3 — Connect
    print("🔌 Step 3: Database se connect ho raha hun …")
    try:
        conn = connect()
        print("   Connected! ✅")
    except ConnectionError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)

    # Step 4 — Insert
    print("\n💾 Step 4: Database mein insert kar raha hun …")
    inserted, skipped = insert_videos(videos, conn)
    conn.close()

    # Step 5 — Summary
    print(f"\n{'='*50}")
    print(f"  ✅ Done!")
    print(f"  Inserted / Updated : {inserted}")
    print(f"  Skipped (errors)   : {skipped}")
    print(f"{'='*50}")
    print("\n  Ab retrieval.py mein video DB lookup add kar sakte hain! 🚀")


if __name__ == "__main__":
    main()
