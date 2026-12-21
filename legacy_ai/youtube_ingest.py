"""
youtube_ingest.py — YouTube Video/Playlist RAG Ingestion Pipeline

Flow:
    User pastes YouTube URL
        → Video ya Playlist detect karo
        → yt-dlp se sirf AUDIO download karo (mp3)
        → Whisper se transcribe karo (Hindi + English)
        → Chunks banao → chunks/youtube/ mein save karo
        → FAISS index mein incrementally add karo (fast ⚡)
        → PostgreSQL DB mein save karo
        → Audio delete karo (space bachao)
        → Turant RAG se pooch sako ✅

Install:
    pip install yt-dlp openai-whisper sentence-transformers faiss-cpu psycopg2-binary groq numpy
    Also install ffmpeg: https://ffmpeg.org/download.html

Usage:
    python youtube_ingest.py
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import faiss
import psycopg2
import whisper
import yt_dlp
from groq import Groq
from sentence_transformers import SentenceTransformer


# ══════════════════════════════════════════════════════════════
#  ✏️  CONFIG — apna config yahan bharo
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
CHUNKS_DIR    = BASE_DIR / "chunks" / "youtube"     # chunks/youtube/
FAISS_DIR     = BASE_DIR / "faiss_index"
INDEX_PATH    = FAISS_DIR / "video_index.faiss"
METADATA_PATH = FAISS_DIR / "metadata.json"
EMBED_MODEL   = "all-MiniLM-L6-v2"
WHISPER_MODEL = "base"                             # small/medium/large

ALLOWED_LANGUAGES = {"hi", "en"}                    # Hindi + English only
# ══════════════════════════════════════════════════════════════


# ──────────────────────────────────────────────
# Step 0 — DB Setup (yt tables)
# ──────────────────────────────────────────────
CREATE_YT_PLAYLISTS = """
CREATE TABLE IF NOT EXISTS yt_playlists (
    id             SERIAL PRIMARY KEY,
    playlist_url   TEXT NOT NULL UNIQUE,
    playlist_title TEXT,
    channel_name   TEXT,
    created_at     TIMESTAMP DEFAULT NOW()
);
"""

CREATE_YT_VIDEOS = """
CREATE TABLE IF NOT EXISTS yt_videos (
    id             SERIAL PRIMARY KEY,
    youtube_url    TEXT NOT NULL UNIQUE,
    title          TEXT NOT NULL,
    channel_name   TEXT,
    language       TEXT,
    chunk_source   TEXT NOT NULL,
    playlist_id    INTEGER REFERENCES yt_playlists(id) ON DELETE SET NULL,
    created_at     TIMESTAMP DEFAULT NOW()
);
"""

def setup_db_tables(conn):
    cur = conn.cursor()
    cur.execute(CREATE_YT_PLAYLISTS)
    cur.execute(CREATE_YT_VIDEOS)
    conn.commit()
    cur.close()


def connect_db():
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        return conn
    except psycopg2.OperationalError as e:
        raise ConnectionError(
            f"\n❌ PostgreSQL connect nahi ho paya!\n"
            f"   Error: {e}\n"
            f"   db_setup.py run kiya tha?\n"
        )


# ──────────────────────────────────────────────
# Step 1 — URL detect karo
# ──────────────────────────────────────────────
def is_playlist(url: str) -> bool:
    return "playlist" in url or "list=" in url


def get_playlist_videos(url: str) -> list[dict]:
    """Playlist ke saare videos ki info nikalo."""
    print("\n📋 Playlist videos fetch kar raha hun …")
    ydl_opts = {
        "quiet": True,
        "extract_flat": True,
        "skip_download": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    videos = []
    for entry in info.get("entries", []):
        if entry:
            videos.append({
                "url":     f"https://www.youtube.com/watch?v={entry['id']}",
                "title":   entry.get("title", "Unknown"),
                "channel": entry.get("uploader", "Unknown"),
            })

    return videos, info.get("title", "Unknown Playlist"), info.get("uploader", "Unknown")


def get_video_info(url: str) -> dict:
    """Single video ki basic info nikalo."""
    ydl_opts = {"quiet": True, "skip_download": True}
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
    return {
        "url":     url,
        "title":   info.get("title", "Unknown"),
        "channel": info.get("uploader", "Unknown"),
        "language": info.get("language", "unknown"),
    }


# ──────────────────────────────────────────────
# Step 2 — Audio download karo
# ──────────────────────────────────────────────
def download_audio(url: str, output_dir: Path) -> Path:
    """
    yt-dlp se sirf audio download karo as mp3.
    Returns path to downloaded mp3 file.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    output_template = str(output_dir / "%(title)s.%(ext)s")

    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": output_template,
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }],
        "quiet": False,
        "no_warnings": True,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        title = info.get("title", "audio")

    # Downloaded file dhundo
    mp3_files = list(output_dir.glob("*.mp3"))
    if not mp3_files:
        raise FileNotFoundError("Audio download fail ho gaya!")

    # Most recent file return karo
    return max(mp3_files, key=lambda f: f.stat().st_mtime)


# ──────────────────────────────────────────────
# Step 3 — Whisper se transcribe karo
# ──────────────────────────────────────────────
def transcribe_audio(audio_path: Path, whisper_model) -> dict:
    """
    Whisper se audio transcribe karo.
    Returns dict with full_text and segments.
    """
    print(f"   🎙️  Transcribing: {audio_path.name} …")
    result = whisper_model.transcribe(
        str(audio_path),
        language=None,          # auto-detect language
        task="transcribe",      # translate nahi, transcribe karo
        verbose=False,
    )

    detected_lang = result.get("language", "unknown")
    print(f"   🌐 Detected language: {detected_lang}")

    # Language check
    if detected_lang not in ALLOWED_LANGUAGES:
        raise ValueError(
            f"❌ Language '{detected_lang}' supported nahi hai!\n"
            f"   Sirf Hindi (hi) aur English (en) allowed hai."
        )

    segments = []
    for seg in result.get("segments", []):
        text = seg.get("text", "").strip()
        if text:
            segments.append({
                "start": round(seg["start"], 2),
                "end":   round(seg["end"], 2),
                "text":  text,
            })

    return {
        "full_text": result.get("text", "").strip(),
        "language":  detected_lang,
        "segments":  segments,
    }


# ──────────────────────────────────────────────
# Step 4 — Chunks banao aur save karo
# ──────────────────────────────────────────────
def sanitize_filename(title: str) -> str:
    """Title se invalid characters hataao."""
    clean = re.sub(r'[\\/*?:"<>|]', "", title)
    clean = clean.strip().replace(" ", "_")
    return clean[:100]      # max 100 chars


def save_chunks(title: str, transcript: dict) -> Path:
    """
    Transcript ko chunks/youtube/<title>.json mein save karo.
    Returns path to saved JSON file.
    """
    CHUNKS_DIR.mkdir(parents=True, exist_ok=True)
    filename = sanitize_filename(title) + ".json"
    chunk_path = CHUNKS_DIR / filename

    data = {
        "filename":  title,
        "full_text": transcript["full_text"],
        "language":  transcript["language"],
        "segments":  transcript["segments"],
    }

    with chunk_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"   💾 Chunks saved: {chunk_path.relative_to(BASE_DIR)}")
    return chunk_path


# ──────────────────────────────────────────────
# Step 5 — FAISS incremental update ⚡
# ──────────────────────────────────────────────
def update_faiss_index(chunk_path: Path, embed_model: SentenceTransformer):
    """
    Existing FAISS index mein sirf naye chunks add karo.
    Poora rebuild NAHI hoga — fast incremental update! ⚡
    """
    print("   ⚡ FAISS index update kar raha hun …")

    # Load existing index + metadata
    index    = faiss.read_index(str(INDEX_PATH))
    with METADATA_PATH.open("r", encoding="utf-8") as f:
        metadata = json.load(f)

    current_max_id = max((m["id"] for m in metadata), default=-1)

    # Load naye chunks
    with chunk_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    segments = data.get("segments", [])
    source   = str(chunk_path.relative_to(BASE_DIR))

    new_texts    = []
    new_metadata = []
    chunk_id     = current_max_id + 1

    for seg in segments:
        text = seg.get("text", "").strip()
        if not text:
            continue
        new_texts.append(text)
        new_metadata.append({
            "id":     chunk_id,
            "source": source,
            "text":   text,
            "start":  seg.get("start", 0),
            "end":    seg.get("end", 0),
        })
        chunk_id += 1

    if not new_texts:
        print("   ⚠️  Koi naya chunk nahi mila.")
        return

    # Embed karo
    print(f"   🔢 {len(new_texts)} naye chunks embed kar raha hun …")
    new_embeddings = embed_model.encode(
        new_texts, show_progress_bar=True, convert_to_numpy=True
    ).astype(np.float32)

    # Index mein add karo
    index.add(new_embeddings)
    metadata.extend(new_metadata)

    # Save karo
    faiss.write_index(index, str(INDEX_PATH))
    with METADATA_PATH.open("w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)

    print(f"   ✅ FAISS updated! Total chunks: {index.ntotal}")


# ──────────────────────────────────────────────
# Step 6 — DB mein save karo
# ──────────────────────────────────────────────
def save_video_to_db(conn, video_info: dict, chunk_path: Path, playlist_id: int = None):
    """yt_videos table mein video save karo."""
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO yt_videos
            (youtube_url, title, channel_name, language, chunk_source, playlist_id)
        VALUES
            (%(url)s, %(title)s, %(channel)s, %(language)s, %(chunk_source)s, %(playlist_id)s)
        ON CONFLICT (youtube_url) DO UPDATE SET
            title        = EXCLUDED.title,
            channel_name = EXCLUDED.channel_name,
            language     = EXCLUDED.language,
            chunk_source = EXCLUDED.chunk_source;
    """, {
        "url":          video_info["url"],
        "title":        video_info["title"],
        "channel":      video_info.get("channel", "Unknown"),
        "language":     video_info.get("language", "unknown"),
        "chunk_source": str(chunk_path.relative_to(BASE_DIR)),
        "playlist_id":  playlist_id,
    })
    conn.commit()
    cur.close()
    print(f"   ✅ DB mein save ho gaya!")


def save_playlist_to_db(conn, playlist_url: str, playlist_title: str, channel: str) -> int:
    """yt_playlists table mein playlist save karo. Returns playlist id."""
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO yt_playlists (playlist_url, playlist_title, channel_name)
        VALUES (%s, %s, %s)
        ON CONFLICT (playlist_url) DO UPDATE SET
            playlist_title = EXCLUDED.playlist_title,
            channel_name   = EXCLUDED.channel_name
        RETURNING id;
    """, (playlist_url, playlist_title, channel))
    playlist_id = cur.fetchone()[0]
    conn.commit()
    cur.close()
    return playlist_id


# ──────────────────────────────────────────────
# Single video process karo
# ──────────────────────────────────────────────
def process_single_video(
    url: str,
    embed_model: SentenceTransformer,
    whisper_model,
    conn,
    playlist_id: int = None,
):
    print(f"\n{'─'*55}")
    print(f"🎬 Processing: {url}")
    print(f"{'─'*55}")

    # Temp folder for audio
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)

        # 1. Video info
        print("\n📡 Step 1: Video info fetch kar raha hun …")
        video_info = get_video_info(url)
        print(f"   Title   : {video_info['title']}")
        print(f"   Channel : {video_info['channel']}")

        # 2. Audio download
        print("\n⬇️  Step 2: Audio download kar raha hun …")
        audio_path = download_audio(url, tmp_path)
        print(f"   Downloaded: {audio_path.name}")

        # 3. Transcribe
        print("\n🎙️  Step 3: Transcribe kar raha hun …")
        transcript = transcribe_audio(audio_path, whisper_model)
        video_info["language"] = transcript["language"]
        print(f"   Segments : {len(transcript['segments'])}")

        # Audio auto-delete (temp folder se automatically hoga)
        print("   🗑️  Audio delete ho gaya (temp folder)")

    # 4. Chunks save
    print("\n💾 Step 4: Chunks save kar raha hun …")
    chunk_path = save_chunks(video_info["title"], transcript)

    # 5. FAISS update
    print("\n⚡ Step 5: FAISS index update kar raha hun …")
    update_faiss_index(chunk_path, embed_model)

    # 6. DB save
    print("\n🗄️  Step 6: Database mein save kar raha hun …")
    save_video_to_db(conn, video_info, chunk_path, playlist_id)

    print(f"\n✅ '{video_info['title']}' successfully ingested!")
    return video_info


# ──────────────────────────────────────────────
# RAG — Question poochho
# ──────────────────────────────────────────────
def ask_question(groq_client: Groq, embed_model: SentenceTransformer):
    """Naye ingested content se turant RAG karo."""
    print("\n" + "="*55)
    print("  💬 RAG Ready! Ab sawaal poochho.")
    print("  Type 'quit' to exit.")
    print("="*55)

    # Load updated index + metadata
    index = faiss.read_index(str(INDEX_PATH))
    with METADATA_PATH.open("r", encoding="utf-8") as f:
        metadata = json.load(f)

    def format_ts(sec):
        return f"{int(sec)//60:02d}:{int(sec)%60:02d}"

    while True:
        try:
            query = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye! 👋")
            break

        if query.lower() in {"quit", "exit", "q"}:
            print("Bye! 👋")
            break
        if not query:
            continue

        # Embed query
        qvec = embed_model.encode([query], convert_to_numpy=True).astype(np.float32)
        distances, indices = index.search(qvec, 5)

        chunks = []
        seen = set()
        for dist, idx in zip(distances[0], indices[0]):
            if idx == -1: continue
            meta = metadata[idx]
            if meta["source"] in seen: continue
            seen.add(meta["source"])
            chunks.append({
                "text":   meta["text"],
                "source": meta["source"],
                "start":  meta["start"],
                "end":    meta["end"],
                "score":  round(1/(1+float(dist)), 4),
            })

        # Build context
        context = "\n\n".join([
            f"[Source {i+1}] {c['source']} | {format_ts(c['start'])} → {format_ts(c['end'])}\n{c['text']}"
            for i, c in enumerate(chunks)
        ])

        # Groq answer
        response = groq_client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[{
                "role": "user",
                "content": f"""You are a helpful tutor. Answer based on these transcript excerpts:

{context}

Question: {query}

Answer clearly. At the end mention:
📺 Source: <video title> at <timestamp>
🔗 Watch: <youtube url if available, else local path>"""
            }],
            max_tokens=400,
            temperature=0.4,
        )

        print("\n" + "─"*55)
        print(response.choices[0].message.content.strip())
        print("─"*55)


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────
def main():
    print("=" * 55)
    print("  🎬 YouTube RAG Ingestion Pipeline")
    print("=" * 55)

    # Init
    print("\n⚙️  Loading models …")
    embed_model   = SentenceTransformer(EMBED_MODEL)
    whisper_mdl   = whisper.load_model(WHISPER_MODEL)
    groq_client   = Groq(api_key=os.getenv("GROQ_API_KEY") or os.getenv("LLM__API_KEY"))

    print("\n🔌 Connecting to database …")
    try:
        conn = connect_db()
        setup_db_tables(conn)
        print("   Connected! ✅")
    except ConnectionError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)

    # Video ya playlist?
    print("\n" + "─"*55)
    print("  Kya process karna hai?")
    print("  1️⃣  Single Video")
    print("  2️⃣  Playlist")
    print("─"*55)

    while True:
        choice = input("\nChoice (1/2): ").strip()
        if choice in {"1", "2"}:
            break
        print("Sirf 1 ya 2 enter karo.")

    url = input("\nYouTube URL paste karo: ").strip()
    if not url:
        print("URL empty hai!")
        sys.exit(1)

    try:
        # ── Single Video ──────────────────────────
        if choice == "1":
            process_single_video(url, embed_model, whisper_mdl, conn)

        # ── Playlist ─────────────────────────────
        else:
            videos, playlist_title, channel = get_playlist_videos(url)

            print(f"\n📋 Playlist: {playlist_title}")
            print(f"   Channel : {channel}")
            print(f"   Videos  : {len(videos)}\n")

            for i, v in enumerate(videos, 1):
                print(f"   {i:>3}. {v['title']}")

            confirm = input(f"\n{len(videos)} videos process karne hain. Confirm? (y/n): ").strip().lower()
            if confirm != "y":
                print("Cancelled.")
                sys.exit(0)

            # Save playlist to DB
            playlist_id = save_playlist_to_db(conn, url, playlist_title, channel)

            # Process each video
            failed = []
            for i, v in enumerate(videos, 1):
                print(f"\n[{i}/{len(videos)}]")
                try:
                    process_single_video(
                        v["url"], embed_model, whisper_mdl, conn, playlist_id
                    )
                except ValueError as e:
                    print(f"   ⚠️  Skipped: {e}")
                    failed.append(v["title"])
                except Exception as e:
                    print(f"   ❌ Error: {e}")
                    failed.append(v["title"])

            print(f"\n{'='*55}")
            print(f"  Playlist done! {len(videos) - len(failed)}/{len(videos)} processed.")
            if failed:
                print(f"  Skipped: {', '.join(failed)}")
            print(f"{'='*55}")

    except Exception as e:
        print(f"\n[ERROR] {e}", file=sys.stderr)
        conn.close()
        sys.exit(1)

    conn.close()

    # RAG mode
    ask_rag = input("\n🤖 Abhi sawaal poochna hai? (y/n): ").strip().lower()
    if ask_rag == "y":
        ask_question(groq_client, embed_model)


# ──────────────────────────────────────────────
# API Wrapper — Download YouTube video for API use
# ──────────────────────────────────────────────
async def download_youtube_video(youtube_url: str, output_dir: Path) -> Path:
    """Download YouTube video audio as MP3 for API ingestion.

    Args:
        youtube_url: YouTube video URL.
        output_dir: Directory to save the downloaded file.

    Returns:
        Path to the downloaded MP3 file.

    Raises:
        Exception: If download fails.
    """
    import yt_dlp
    import asyncio

    output_dir.mkdir(parents=True, exist_ok=True)
    output_template = str(output_dir / "%(title)s.%(ext)s")

    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": output_template,
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }],
        "quiet": True,
        "no_warnings": True,
    }

    # Run yt-dlp in thread pool since it's blocking
    loop = asyncio.get_event_loop()

    def _download():
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(youtube_url, download=True)
            title = info.get("title", "audio")

        # Find downloaded file
        mp3_files = list(output_dir.glob("*.mp3"))
        if not mp3_files:
            raise FileNotFoundError("Audio download failed!")
        return max(mp3_files, key=lambda f: f.stat().st_mtime)

    return await loop.run_in_executor(None, _download)


if __name__ == "__main__":
    main()
