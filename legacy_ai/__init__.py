"""legacy_ai package — makes legacy modules importable by the gateway layer.

Heavy dependencies (Whisper/PyTorch, yt-dlp) are imported lazily so that
importing a light module such as ``legacy_ai.quiz_attempt`` does not drag
them in.
"""

from __future__ import annotations

from typing import Any

__all__ = ["transcribe_file", "download_youtube_video"]


def __getattr__(name: str) -> Any:
    """Lazily expose the helpers the gateway layer imports from the package.

    Args:
        name: The attribute being looked up on the package.

    Returns:
        The requested callable.

    Raises:
        AttributeError: If ``name`` is not a lazily exposed helper.
    """
    if name == "transcribe_file":
        from .translate import transcribe_file

        return transcribe_file
    if name == "download_youtube_video":
        from .youtube_ingest import download_youtube_video

        return download_youtube_video
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
