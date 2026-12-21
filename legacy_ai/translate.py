"""legacy_ai/translate.py — Whisper transcription/translation engine.

Refactored for TranscriptionGateway (app/gateways/transcription.py).

WHY THIS FILE WAS CHANGED (and no other legacy file needed this):
    The original translate.py was a top-level SCRIPT: everything ran
    at module level the moment the file was imported — it loaded the
    Whisper model, walked vids/ for every video, and wrote JSON files,
    all as a side effect of `import translate`.

    That's fine for `python translate.py` on your laptop. It's fatal
    inside a FastAPI backend: the gateway's initialize() does
    `from legacy_ai import translate`, and Python runs a module's
    top-level code on its FIRST import. So the instant the backend
    started up, it would silently kick off a full batch transcription
    of every file in vids/ using a hardcoded Windows path
    (D:\\ai_project) — before any API request even arrived, on a
    directory that doesn't exist on the server, using paths no other
    module controls.

    The other legacy modules (embeddings.py, retrieval.py,
    quiz_generator.py, quiz_attempt.py, flashcard_generator.py,
    flashcard_review.py) already defined their logic as plain
    functions guarded by `if __name__ == "__main__":`, so importing
    them does nothing by itself — they only run when called. This
    file didn't have that guard, so it needed real surgery, not just
    a move.

    The fix: the exact same Whisper logic — same model, same
    language="hi", same task="translate", same fp16=False, same JSON
    shape — was moved unchanged into a function, transcribe_file(),
    that only runs when called explicitly. The original
    directory-walking behavior still exists, just moved under
    `if __name__ == "__main__":` so `python translate.py` still works
    standalone exactly like before.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

import whisper

# Standalone script configuration (only used when run directly via `python translate.py`)
# These can be overridden via environment variables for flexibility.
VIDS_DIR = Path(os.getenv("TRANSCRIBE_VIDS_DIR", "vids"))
CHUNKS_DIR = Path(os.getenv("TRANSCRIBE_CHUNKS_DIR", "chunks"))
SUPPORTED_EXTENSIONS = {".mp3", ".wav", ".mp4", ".mkv", ".mov", ".avi"}


def transcribe_file(
    file_path: str | Path,
    *,
    language: Optional[str] = None,
    task: str = "transcribe",
    model_size: str = "base",
    output_path: Optional[str | Path] = None,
) -> dict[str, Any]:
    """Transcribe/translate one file and return its JSON payload.

    This is the exact original Whisper call from the script version —
    same model, same parameters — just extracted so it can be called
    once per file instead of running automatically for every file in
    vids/ on import.

    Args:
        file_path: Path to the audio/video file to process.
        language: Source language code passed to Whisper.
        task: Whisper task, "transcribe" or "translate".
        model_size: Whisper model size to load (e.g. "base").
        output_path: If given, also writes the JSON payload to this
            path, mirroring the original script's on-disk output.

    Returns:
        {"filename": str, "full_text": str, "segments": list[dict]},
        the same shape the original script wrote to disk. Includes
        "output_path" only when output_path was provided.

    Raises:
        FileNotFoundError: If file_path does not exist.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")

    model = whisper.load_model(model_size)

    result = model.transcribe(str(path), language=language, task=task, fp16=False)

    payload: dict[str, Any] = {
        "filename": path.name,
        "language": str(result.get("language") or language or "en"),
        "full_text": result["text"],
        "segments": [
            {
                "start": segment["start"],
                "end": segment["end"],
                "text": segment["text"].strip(),
            }
            for segment in result["segments"]
        ],
    }

    if output_path is not None:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        payload["output_path"] = str(out)

    return payload


if __name__ == "__main__":
    # Original batch-processing behavior, unchanged: walk vids/,
    # skip files already processed, write one JSON per file into
    # chunks/. This only runs when you execute this file directly
    # (`python translate.py`) — never on import.
    CHUNKS_DIR.mkdir(parents=True, exist_ok=True)

    video_files = sorted(
        p for p in VIDS_DIR.rglob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )

    if not video_files:
        print("No audio/video files found in vids/")
        raise SystemExit(1)

    for fp in video_files:
        relative_path = fp.relative_to(VIDS_DIR)
        output_folder = CHUNKS_DIR / relative_path.parent
        output_folder.mkdir(parents=True, exist_ok=True)
        json_file = output_folder / f"{fp.stem}.json"

        if json_file.exists():
            print(f"Already processed: {relative_path}")
            continue

        print(f"Processing: {relative_path}")
        transcribe_file(fp, output_path=json_file)
        print(f"Saved: {json_file}")

    print("\nAll files processed.")
