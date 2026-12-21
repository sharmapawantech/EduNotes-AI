"""Deterministic RAG test helpers: hash embedder + real FAISS index + fake LLM.

No model download and no network: texts are embedded with a hashed
bag-of-words (unit-normalised), so retrieval, filtering, scoring and
citation logic run for real against a real ``faiss.IndexFlatL2``. What is
NOT covered is the quality of a real sentence-transformer model.
"""

from __future__ import annotations

import hashlib
import re
from types import SimpleNamespace
from typing import Any, Iterable

import faiss
import numpy as np

from app.gateways.retrieval import RetrievalGateway

DIM = 512
_STOP = frozenset("a an the is are of to in and or it that this for with on as by be at from how what why do does".split())
_WORD = re.compile(r"[a-z0-9]+")


class HashEmbedder:
    """Maps text to a unit vector by hashing its (non-stop) words."""

    def encode(self, texts: Iterable[str], convert_to_numpy: bool = True, **_: Any) -> np.ndarray:
        out = np.zeros((len(list(texts)) if not isinstance(texts, list) else len(texts), DIM), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in _WORD.findall(text.lower()):
                if word in _STOP:
                    continue
                out[row, int(hashlib.md5(word.encode()).hexdigest(), 16) % DIM] += 1.0
            norm = np.linalg.norm(out[row])
            if norm > 0:
                out[row] /= norm
        return out


class FakeLLM:
    """Stands in for the Groq client. Query expansion (max_tokens=60) echoes the question."""

    def __init__(self, reply: str | None = "Answer [00:10].", *, error: Exception | None = None) -> None:
        self.reply, self.error = reply, error
        self.answer_calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw: Any) -> Any:
        prompt = kw["messages"][-1]["content"]
        if kw.get("max_tokens") == 60:  # query expansion call
            question = prompt.rsplit("Question:", 1)[-1].split("Search query:")[0].strip()
            return self._resp(question)
        self.answer_calls.append(kw)
        if self.error:
            raise self.error
        return self._resp(self.reply)

    @staticmethod
    def _resp(text: str | None) -> Any:
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


def make_gateway(
    segments: list[dict],
    *,
    llm: FakeLLM | None = None,
    threshold: float = 0.25,
    default_top_k: int = 5,
) -> RetrievalGateway:
    """Build an initialised gateway over ``segments``.

    Each segment: ``{"video_id", "title", "text", "start", "end"}`` (``video_id``
    may be ``None`` to simulate legacy chunks that have no id).
    """
    embedder = HashEmbedder()
    vectors = embedder.encode([s["text"] for s in segments])
    index = faiss.IndexFlatL2(DIM)
    index.add(vectors)

    gw = RetrievalGateway(default_top_k=default_top_k)
    gw._index = index
    gw._embed_model = embedder
    gw._low_relevance_threshold = threshold
    gw._groq_client = llm
    gw._metadata = [
        {
            "source": s.get("source") or f"chunks/video_{s['video_id']}.json",
            **({"video_id": s["video_id"]} if s.get("video_id") is not None else {}),
            **({"title": s["title"]} if s.get("title") else {}),
            "text": s["text"],
            "start": s["start"],
            "end": s["end"],
        }
        for s in segments
    ]
    gw._initialized = True
    return gw
