"""Static constants for the EduNotes AI backend.

This module contains values that never change at runtime and are never
sourced from the environment: enums, default folder names, supported file
extensions, and status labels used across the pipeline.

This module must NOT contain:
    - Configuration values (those belong in ``settings.py``).
    - Secrets of any kind.
    - Environment-dependent values.

Everything defined here is a fixed vocabulary shared by every service in
the platform, so that state names, provider identifiers, and file
extensions are spelled identically everywhere they are used.
"""

from __future__ import annotations

from enum import Enum


class PipelineStage(str, Enum):
    """Ordered stages a video moves through in the processing pipeline."""

    UPLOADED = "uploaded"
    TRANSCRIBING = "transcribing"
    INDEXED = "indexed"
    READY_FOR_QUERY = "ready_for_query"
    GENERATING_FLASHCARDS = "generating_flashcards"
    GENERATING_QUIZ = "generating_quiz"
    COMPLETED = "completed"
    FAILED = "failed"


class ArtifactType(str, Enum):
    """Kind of artifact produced by a pipeline stage."""

    TRANSCRIPT = "transcript"
    CHUNKS = "chunks"
    EMBEDDINGS = "embeddings"
    SUMMARY = "summary"
    CHAPTERS = "chapters"
    FLASHCARD = "flashcard"
    QUIZ = "quiz"


class ArtifactStatus(str, Enum):
    """Lifecycle status of a single artifact record."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


class LLMProvider(str, Enum):
    """LLM providers supported by the unified provider interface."""

    GROQ = "groq"
    OPENAI = "openai"
    NVIDIA = "nvidia"
    GEMINI = "gemini"
    ANTHROPIC = "anthropic"
    OLLAMA = "ollama"


class StorageBackend(str, Enum):
    """Object storage backends supported for raw and derived artifacts."""

    CLOUDFLARE_R2 = "cloudflare_r2"
    AWS_S3 = "aws_s3"
    MINIO = "minio"
    LOCAL = "local"


class FlashcardDifficulty(str, Enum):
    """Difficulty levels assigned to a generated flashcard."""

    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class FlashcardType(str, Enum):
    """Content type of a generated flashcard."""

    CONCEPT = "concept"
    CODE = "code"


class FlashcardReviewGrade(str, Enum):
    """Student self-assessment grade during spaced-repetition review."""

    AGAIN = "again"
    HARD = "hard"
    EASY = "easy"


class FlashcardProgressStatus(str, Enum):
    """Mastery status of a flashcard for a given student."""

    NEW = "new"
    LEARNING = "learning"
    MASTERED = "mastered"


class UserRole(str, Enum):
    """Platform roles used for authorization checks."""

    STUDENT = "student"
    TEACHER = "teacher"
    ADMIN = "admin"


# ── Folder names ──────────────────────────────────────────────────────
# Logical, top-level folder names used consistently across local disk
# scratch space and object storage key prefixes.
RAW_VIDEOS_FOLDER: str = "videos"
TRANSCRIPTS_FOLDER: str = "transcripts"
CHUNKS_FOLDER: str = "chunks"
FAISS_INDEX_FOLDER: str = "faiss_index"
EXPORTS_FOLDER: str = "exports"

# ── FAISS index file names ────────────────────────────────────────────
FAISS_INDEX_FILENAME: str = "video_index.faiss"
FAISS_METADATA_FILENAME: str = "metadata.json"

# ── Allowed upload formats ────────────────────────────────────────────
ALLOWED_VIDEO_EXTENSIONS: frozenset[str] = frozenset(
    {".mp4", ".mkv", ".mov", ".avi"}
)
ALLOWED_AUDIO_EXTENSIONS: frozenset[str] = frozenset({".mp3", ".wav", ".m4a"})
ALLOWED_MEDIA_EXTENSIONS: frozenset[str] = (
    ALLOWED_VIDEO_EXTENSIONS | ALLOWED_AUDIO_EXTENSIONS
)

# ── Transcription languages ───────────────────────────────────────────
SUPPORTED_TRANSCRIPTION_LANGUAGES: frozenset[str] = frozenset({"hi", "en"})

# ── Quiz defaults shared across services ──────────────────────────────
DEFAULT_QUIZ_QUESTION_COUNT: int = 20
