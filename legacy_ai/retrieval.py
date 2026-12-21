"""
retrieval.py — AI-Powered Video RAG with Groq

Flow:
    User Query
        → Groq AI (understand intent + expand query)
        → FAISS (semantic search on chunks)
        → Groq AI (generate final answer from chunks)
        → Print answer + source video + timestamp

Usage:
    python retrieval.py                           # interactive chat mode
    python retrieval.py --query "p tags kya hai"  # one-shot
    python retrieval.py -q "CSS colors" --verbose # show debug info

Install:
    pip install sentence-transformers faiss-cpu numpy groq
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import faiss
from sentence_transformers import SentenceTransformer
from groq import Groq


# ══════════════════════════════════════════════════════════════
#  ✏️  PASTE YOUR GROQ API KEY HERE
# ══════════════════════════════════════════════════════════════
import os
GROQ_API_KEY = os.getenv("GROQ_API_KEY") or os.getenv("LLM__API_KEY")
# ══════════════════════════════════════════════════════════════

GROQ_MODEL    = os.getenv("GROQ_MODEL") or os.getenv("LLM__MODEL") or "llama-3.3-70b-versatile"

BASE_DIR      = Path(__file__).parent
FAISS_DIR     = BASE_DIR / "faiss_index"
INDEX_PATH    = FAISS_DIR / "video_index.faiss"
METADATA_PATH = FAISS_DIR / "metadata.json"
EMBED_MODEL   = "all-MiniLM-L6-v2"
DEFAULT_TOP_K = 5


# ──────────────────────────────────────────────
# Loaders
# ──────────────────────────────────────────────
def load_embed_model() -> SentenceTransformer:
    print(f"Loading embedding model: {EMBED_MODEL} …")
    return SentenceTransformer(EMBED_MODEL)


def load_index() -> faiss.Index:
    if not INDEX_PATH.exists():
        raise FileNotFoundError(
            f"FAISS index not found at: {INDEX_PATH}\n"
            "Run embeddings.py first to build the index."
        )
    print("Loading FAISS index …")
    return faiss.read_index(str(INDEX_PATH))


def load_metadata() -> list[dict]:
    if not METADATA_PATH.exists():
        raise FileNotFoundError(
            f"Metadata not found at: {METADATA_PATH}\n"
            "Run embeddings.py first."
        )
    print("Loading metadata …")
    with METADATA_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_groq_client() -> Groq:
    if not GROQ_API_KEY:
        raise ValueError(
            "❌  Groq API key not set!\n"
            "    Set GROQ_API_KEY or LLM__API_KEY environment variable."
        )
    return Groq(api_key=GROQ_API_KEY)


# ──────────────────────────────────────────────
# Step 1 — AI Query Understanding
# ──────────────────────────────────────────────
def expand_query_with_ai(query: str, client: Groq) -> str:
    """
    Ask Groq to understand what concept the user is really asking about
    and return the best search query for a library of educational video transcripts.
    """
    prompt = f"""You are a search query optimizer for a library of educational video transcripts.

User asked: "{query}"

Your job:
1. Understand what concept the user is really asking about.
2. Return the BEST search query to find the video passage that TEACHES this concept.
3. Think about the lesson title, not just keywords.
4. Return ONLY the optimized search query — 5-6 lines of explanation, no quotes, no extra text.

Examples:
- "p tags kya hai"          → "Paragraph Element HTML tutorial"
- "list kaise banate hain"  → "Lists in HTML ordered unordered"
- "color kaise change kare" → "CSS color property background color"
- "form submit button"      → "Button Element HTML forms"
- "heading tag"             → "Heading Elements HTML h1 h2 h3"

Optimized query:"""

    response = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=60,
        temperature=0.2,
    )
    expanded = response.choices[0].message.content.strip().strip('"').strip("'")
    return expanded


# ──────────────────────────────────────────────
# Step 2 — FAISS Retrieval
# ──────────────────────────────────────────────
def format_timestamp(seconds: float) -> str:
    mins = int(seconds) // 60
    secs = int(seconds) % 60
    return f"{mins:02d}:{secs:02d}"


def retrieve_chunks(
    query: str,
    embed_model: SentenceTransformer,
    index: faiss.Index,
    metadata: list[dict],
    top_k: int = DEFAULT_TOP_K,
) -> list[dict]:
    """Embed query and return top_k matching chunks from FAISS."""
    query_vec = embed_model.encode([query], convert_to_numpy=True).astype(np.float32)
    k = min(top_k * 3, index.ntotal)
    distances, indices = index.search(query_vec, k)

    results = []
    seen_sources = set()

    for dist, idx in zip(distances[0], indices[0]):
        if idx == -1:
            continue
        meta = metadata[idx]
        source = meta["source"]

        # One chunk per video file — avoids returning 5 chunks from same video
        if source in seen_sources:
            continue
        seen_sources.add(source)

        results.append({
            "text":   meta["text"],
            "source": source,
            "start":  meta["start"],
            "end":    meta["end"],
            "score":  round(float(1 / (1 + dist)), 4),
        })

        if len(results) >= top_k:
            break

    return results


# ──────────────────────────────────────────────
# Step 3 — AI Answer Generation
# ──────────────────────────────────────────────
def generate_answer(original_query: str, chunks: list[dict], client: Groq) -> str:
    """
    Send retrieved chunks to Groq and get a clean, helpful answer
    that cites the source video and timestamp.
    """
    if not chunks:
        return "⚠️  Koi relevant content nahi mila. Alag query try karo."

    context_parts = []
    for i, c in enumerate(chunks, 1):
        ts = f"{format_timestamp(c['start'])} → {format_timestamp(c['end'])}"
        context_parts.append(
            f"[Source {i}] Video: {c['source']} | Time: {ts}\n{c['text']}"
        )
    context = "\n\n".join(context_parts)

    prompt = f"""You are a helpful tutor. A learner asked a question and you have retrieved relevant transcript excerpts from educational videos. Answer only from the excerpts.

Student's question: "{original_query}"

Retrieved transcript excerpts:
{context}

Instructions:
- Answer the student's question clearly and helpfully.
- Use simple language (mix of Hindi and English is fine).
- At the end, tell which video and timestamp has the best explanation.
- Format your answer like this:

[Your answer here in 3-5 lines]

📺 Best source: <video file name> at <timestamp>"""

    response = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=400,
        temperature=0.4,
    )
    return response.choices[0].message.content.strip()


# ──────────────────────────────────────────────
# Full Pipeline
# ──────────────────────────────────────────────
def smart_search(
    query: str,
    embed_model: SentenceTransformer,
    index: faiss.Index,
    metadata: list[dict],
    groq_client: Groq,
    top_k: int = DEFAULT_TOP_K,
    verbose: bool = False,
) -> None:
    """Run the full AI-powered RAG pipeline and print the result."""

    print("\n🔍 Analyzing your query …")
    expanded = expand_query_with_ai(query, groq_client)

    if verbose:
        print(f"   Original : {query}")
        print(f"   Expanded : {expanded}")

    print("📚 Searching video transcripts …")
    chunks = retrieve_chunks(expanded, embed_model, index, metadata, top_k)

    if verbose and chunks:
        print(f"\n   Top match : {chunks[0]['source']}")
        print(f"   Timestamp : {format_timestamp(chunks[0]['start'])} → {format_timestamp(chunks[0]['end'])}")
        print(f"   Score     : {chunks[0]['score']}")

    print("🤖 Generating answer …\n")
    answer = generate_answer(query, chunks, groq_client)

    print("─" * 60)
    print(answer)
    print("─" * 60)


# ──────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="AI-powered search over video transcripts (Groq + FAISS)."
    )
    parser.add_argument(
        "--query", "-q", type=str, default=None,
        help="Search query (omit for interactive chat mode)",
    )
    parser.add_argument(
        "--top-k", "-k", type=int, default=DEFAULT_TOP_K, dest="top_k",
        help=f"Number of chunks to retrieve (default: {DEFAULT_TOP_K})",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="Show expanded query and top chunk details",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    try:
        embed_model = load_embed_model()
        index       = load_index()
        metadata    = load_metadata()
        groq_client = load_groq_client()
    except (FileNotFoundError, ValueError) as e:
        print(f"\n[ERROR] {e}", file=sys.stderr)
        sys.exit(1)

    print(f"\n✅ Ready — {index.ntotal} chunks indexed.\n")

    # One-shot mode
    if args.query:
        smart_search(args.query, embed_model, index, metadata, groq_client,
                     args.top_k, args.verbose)
        return

    # Interactive chat mode
    print("💬 Chat mode — type 'quit' to exit.\n")
    while True:
        try:
            query = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye! 👋")
            break

        if query.lower() in {"quit", "exit", "q", "bye"}:
            print("Bye! 👋")
            break

        if not query:
            continue

        try:
            smart_search(query, embed_model, index, metadata, groq_client,
                         args.top_k, args.verbose)
        except Exception as e:
            print(f"[ERROR] {e}", file=sys.stderr)

        print()


if __name__ == "__main__":
    main()
