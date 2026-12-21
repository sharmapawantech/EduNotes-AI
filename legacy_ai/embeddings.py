"""
embeddings.py — FAISS Index Builder with Merged Chunks

JSON files as-it-is rahenge — sirf FAISS ke liye
segments ko RAM mein merge karke better chunks banate hain.

Change:
    Pehle: har ek sentence = 1 chunk  (8966 chunks)
    Baad:  4 sentences = 1 chunk      (~2200 chunks)

Fayda:
    ✅ Better context — AI ko poora paragraph milta hai
    ✅ Better retrieval — relevant chunks milte hain
    ✅ Faster search — kam chunks = fast FAISS
    ✅ Better flashcards — meaningful content

Usage:
    python embeddings.py              # default 4 sentences per chunk
    python embeddings.py --chunk-size 3  # 3 sentences per chunk

Install:
    pip install sentence-transformers faiss-cpu numpy
"""

import argparse
import json
import os
from pathlib import Path

import faiss
import numpy as np
from sentence_transformers import SentenceTransformer


# ══════════════════════════════════════════════════════════════
#  CONFIG
# ══════════════════════════════════════════════════════════════
BASE_DIR   = Path(__file__).parent
CHUNKS_DIR = BASE_DIR / "chunks"
_ENV_FAISS = os.getenv("PIPELINE__FAISS_INDEX_DIR")
FAISS_DIR  = Path(_ENV_FAISS) if _ENV_FAISS else (BASE_DIR / "faiss_index")
MODEL_NAME = os.getenv("EMBEDDING__MODEL_NAME") or "all-MiniLM-L6-v2"

DEFAULT_CHUNK_SIZE = 4    # kitne sentences ek chunk mein merge hon
# ══════════════════════════════════════════════════════════════


# ──────────────────────────────────────────────
# Core — Segments merge karo
# ──────────────────────────────────────────────
def merge_segments(segments: list[dict], chunk_size: int) -> list[dict]:
    """
    Individual segments ko group karke merge karo.

    Example (chunk_size=4):
        seg1: "HTML kya hai?"          start=0.0,  end=3.5
        seg2: "Ye ek markup language"  start=3.5,  end=7.2
        seg3: "Web pages banane..."    start=7.2,  end=11.0
        seg4: "Browser isko read..."   start=11.0, end=15.3
            ↓
        merged: "HTML kya hai? Ye ek markup language Web pages banane... Browser isko read..."
                start=0.0, end=15.3  ✅
    """
    if not segments:
        return []

    merged = []
    for i in range(0, len(segments), chunk_size):
        group = segments[i : i + chunk_size]

        # Empty text wale skip karo
        valid = [s for s in group if str(s.get("text", "")).strip()]
        if not valid:
            continue

        merged_text  = " ".join(str(s["text"]).strip() for s in valid)
        merged_start = valid[0].get("start", 0)
        merged_end   = valid[-1].get("end", 0)

        merged.append({
            "start": merged_start,
            "end":   merged_end,
            "text":  merged_text,
        })

    return merged


# ──────────────────────────────────────────────
# Main builder
# ──────────────────────────────────────────────
def build_index(chunk_size: int = DEFAULT_CHUNK_SIZE):
    FAISS_DIR.mkdir(parents=True, exist_ok=True)

    print("=" * 55)
    print("  FAISS Index Builder — Merged Chunks")
    print("=" * 55)
    print(f"\n  Chunk size : {chunk_size} sentences per chunk")
    print(f"  Chunks dir : {CHUNKS_DIR}")
    print(f"  Model      : {MODEL_NAME}")

    # Step 1 — Model load
    print(f"\n📦 Loading embedding model …")
    model = SentenceTransformer(MODEL_NAME)
    print(f"   ✅ Model ready!")

    # Step 2 — JSON files scan
    print(f"\n📂 Scanning chunks/ folder …")
    json_files = sorted(CHUNKS_DIR.rglob("*.json"))
    if not json_files:
        raise SystemExit("❌ Koi JSON file nahi mili chunks/ mein!")
    print(f"   ✅ {len(json_files)} JSON files mili!")

    # Step 3 — Segments load + merge
    print(f"\n🔀 Segments merge kar raha hun (chunk_size={chunk_size}) …")
    all_texts    = []
    all_metadata = []
    chunk_id     = 0
    skipped      = 0

    for json_file in json_files:
        rel_path = str(json_file.relative_to(BASE_DIR))
        try:
            with json_file.open("r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"   ⚠️  Error loading {rel_path}: {e}")
            skipped += 1
            continue

        segments = data.get("segments", [])

        # Agar segments nahi hain toh full_text use karo
        if not segments:
            full_text = data.get("full_text", "").strip()
            if full_text:
                segments = [{"start": 0, "end": 0, "text": full_text}]

        # Merge karo
        merged = merge_segments(segments, chunk_size)

        for seg in merged:
            text = seg["text"].strip()
            if not text:
                continue

            all_texts.append(text)
            meta_entry = {
                "id":     chunk_id,
                "source": rel_path,
                "text":   text,
                "start":  seg["start"],
                "end":    seg["end"],
            }
            if data.get("video_id") is not None:
                meta_entry["video_id"] = int(data["video_id"])
            if data.get("title"):
                meta_entry["title"] = str(data["title"])
            all_metadata.append(meta_entry)
            chunk_id += 1

    if not all_texts:
        raise SystemExit("❌ Koi valid text chunk nahi mila!")

    print(f"   ✅ Total merged chunks : {len(all_texts)}")
    if skipped:
        print(f"   ⚠️  Skipped files     : {skipped}")

    # Step 4 — Embeddings generate karo
    print(f"\n🔢 Embeddings generate kar raha hun …")
    embeddings = model.encode(
        all_texts,
        show_progress_bar=True,
        convert_to_numpy=True,
        batch_size=64,
    ).astype(np.float32)
    print(f"   ✅ Embeddings shape: {embeddings.shape}")

    # Step 5 — FAISS index banao
    print(f"\n⚡ FAISS index bana raha hun …")
    dimension = embeddings.shape[1]
    index     = faiss.IndexFlatL2(dimension)
    index.add(embeddings)
    print(f"   ✅ Index ready! Vectors: {index.ntotal}")

    # Step 6 — Save karo
    print(f"\n💾 Saving …")
    index_path    = FAISS_DIR / "video_index.faiss"
    metadata_path = FAISS_DIR / "metadata.json"

    faiss.write_index(index, str(index_path))
    print(f"   ✅ FAISS index saved : {index_path}")

    with metadata_path.open("w", encoding="utf-8") as f:
        json.dump(all_metadata, f, ensure_ascii=False, indent=2)
    print(f"   ✅ Metadata saved    : {metadata_path}")

    # Step 7 — Quick test
    print(f"\n🧪 Quick retrieval test …")
    test_query = "What is HTML?"
    q_vec      = model.encode([test_query], convert_to_numpy=True).astype(np.float32)
    distances, indices = index.search(q_vec, 3)

    print(f"   Query: '{test_query}'")
    for i, idx in enumerate(indices[0]):
        if idx == -1:
            continue
        meta = all_metadata[idx]
        print(f"\n   Result {i+1}:")
        print(f"   Source : {meta['source']}")
        print(f"   Time   : {int(meta['start'])//60:02d}:{int(meta['start'])%60:02d} → {int(meta['end'])//60:02d}:{int(meta['end'])%60:02d}")
        # Preview — first 100 chars
        preview = meta["text"][:100] + "..." if len(meta["text"]) > 100 else meta["text"]
        print(f"   Text   : {preview}")

    # Summary
    print(f"\n{'='*55}")
    print(f"  ✅ Done!")
    print(f"  JSON files    : {len(json_files)} (unchanged ✅)")
    print(f"  Old chunks    : ~8966 (single sentences)")
    print(f"  New chunks    : {len(all_texts)} (merged, {chunk_size} sentences each)")
    reduction = round((1 - len(all_texts)/8966) * 100)
    print(f"  Reduction     : ~{reduction}% smaller index ⚡")
    print(f"{'='*55}")
    print(f"\n  Ab retrieval.py run karo — better results milenge! 🚀")


# ──────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────
def parse_args():
    parser = argparse.ArgumentParser(
        description="Build FAISS index with merged chunks for better retrieval."
    )
    parser.add_argument(
        "--chunk-size", "-c",
        type=int,
        default=DEFAULT_CHUNK_SIZE,
        dest="chunk_size",
        help=f"Sentences per chunk (default: {DEFAULT_CHUNK_SIZE})",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    build_index(chunk_size=args.chunk_size)
