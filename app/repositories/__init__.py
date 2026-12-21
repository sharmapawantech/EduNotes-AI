"""Repository layer — Phase 2.6.

This package is the *only* layer allowed to execute database queries.
It sits directly on top of the Database Infrastructure Layer
(:mod:`app.database`) and exposes a generic, typed Repository Pattern
plus a Unit of Work so the Service Layer never issues SQLAlchemy
statements itself. Mirrors the public-surface style of
``app.database``, ``app.providers``, and ``app.storage``.

This layer never imports :mod:`app.providers`, :mod:`app.storage`, or
:mod:`app.pipelines`, and never contains business, validation, or
orchestration logic — see the individual modules' docstrings,
especially :mod:`app.repositories.base`, for the design rationale
behind injecting mapped entity classes rather than importing them
(entity models remain a Service Layer concern, per
``app.database.models``).

Typical usage:
    >>> from app.database.session import SessionFactory
    >>> from app.repositories import UnitOfWork, VideoRepository
    >>> async with UnitOfWork(session_factory) as uow:
    ...     video_repo = uow.repository(VideoRepository, Video)
    ...     video = await video_repo.create(Video(...))
    ...     await uow.commit()
"""

from app.repositories.artifact_repository import ArtifactRepository
from app.repositories.base import BaseRepository
from app.repositories.chunk_repository import ChunkRepository
from app.repositories.conversation_repository import ChatMessageRepository, ConversationRepository
from app.repositories.course_repository import CourseRepository
from app.repositories.embedding_repository import EmbeddingRepository
from app.repositories.exceptions import (
    DuplicateEntityError,
    EntityNotFoundError,
    InvalidFilterError,
    RepositoryError,
    TransactionError,
)
from app.repositories.flashcard_repository import FlashcardRepository
from app.repositories.folder_repository import FolderRepository
from app.repositories.quiz_repository import QuizRepository
from app.repositories.transcript_repository import TranscriptRepository
from app.repositories.unit_of_work import UnitOfWork
from app.repositories.user_repository import UserRepository
from app.repositories.video_repository import VideoRepository

__all__ = [
    "BaseRepository",
    "UnitOfWork",
    "VideoRepository",
    "ArtifactRepository",
    "TranscriptRepository",
    "ChunkRepository",
    "ConversationRepository",
    "ChatMessageRepository",
    "EmbeddingRepository",
    "FolderRepository",
    "QuizRepository",
    "FlashcardRepository",
    "CourseRepository",
    "UserRepository",
    "RepositoryError",
    "EntityNotFoundError",
    "DuplicateEntityError",
    "TransactionError",
    "InvalidFilterError",
]
