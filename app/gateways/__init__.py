"""Gateway Layer — the only communication bridge to legacy AI modules.

This package isolates every legacy AI module (``translate.py``,
``embeddings.py``, ``retrieval.py``, ``quiz_generator.py``,
``flashcard_generator.py``, ``flashcard_review.py``,
``quiz_attempt.py``) behind stable, async, enterprise gateway classes.

Dependency direction::

    API -> Services -> Gateways -> Legacy AI Modules -> Providers -> External AI Models

No module outside :mod:`app.gateways` may import a legacy AI module
directly. The Service Layer (a later phase) depends only on the public
names re-exported here.

Example:
    >>> from app.gateways import GatewayType, get_gateway_manager
    >>> manager = await get_gateway_manager()
    >>> retrieval = await manager.get_gateway(GatewayType.RETRIEVAL)
    >>> result = await retrieval.retrieve(query="what is a p tag?")
"""

from __future__ import annotations

from app.gateways.attempts import AttemptsGateway
from app.gateways.base import BaseGateway
from app.gateways.embeddings import EmbeddingsGateway
from app.gateways.exceptions import (
    GatewayCompatibilityError,
    GatewayError,
    GatewayExecutionError,
    GatewayInitializationError,
    GatewayNotInitializedError,
    GatewayValidationError,
    LegacyModuleError,
    UnsupportedGatewayError,
)
from app.gateways.factory import create_gateway
from app.gateways.flashcards import FlashcardsGateway
from app.gateways.manager import GatewayManager, get_gateway_manager
from app.gateways.quiz import QuizGateway
from app.gateways.registry import (
    _register_builtin_gateways,
    gateway_exists,
    get_gateway_class,
    list_registered_gateway_types,
    register_gateway,
)
from app.gateways.retrieval import RetrievalGateway
from app.gateways.review import ReviewGateway
from app.gateways.transcription import TranscriptionGateway
from app.gateways.types import (
    DayReviewStats,
    EmbeddingIndexResult,
    Flashcard,
    FlashcardGenerationResult,
    GatewayHealth,
    GatewayHealthStatus,
    GatewayType,
    LeaderboardEntry,
    QuizAttemptAnswer,
    QuizAttemptResult,
    QuizExportResult,
    QuizGenerationResult,
    QuizQuestion,
    RetrievalResult,
    RetrievedChunk,
    ReviewCard,
    ReviewGrade,
    ReviewOutcome,
    ReviewStats,
    TranscriptionResult,
    TranscriptSegment,
)

_register_builtin_gateways()

__all__ = [
    # Base
    "BaseGateway",
    # Concrete gateways
    "TranscriptionGateway",
    "EmbeddingsGateway",
    "RetrievalGateway",
    "QuizGateway",
    "FlashcardsGateway",
    "ReviewGateway",
    "AttemptsGateway",
    # Lifecycle
    "GatewayManager",
    "get_gateway_manager",
    "create_gateway",
    "register_gateway",
    "get_gateway_class",
    "gateway_exists",
    "list_registered_gateway_types",
    # Exceptions
    "GatewayError",
    "GatewayInitializationError",
    "GatewayNotInitializedError",
    "GatewayExecutionError",
    "GatewayValidationError",
    "GatewayCompatibilityError",
    "LegacyModuleError",
    "UnsupportedGatewayError",
    # Types
    "GatewayType",
    "GatewayHealth",
    "GatewayHealthStatus",
    "TranscriptSegment",
    "TranscriptionResult",
    "EmbeddingIndexResult",
    "RetrievedChunk",
    "RetrievalResult",
    "QuizQuestion",
    "QuizGenerationResult",
    "Flashcard",
    "FlashcardGenerationResult",
    "ReviewCard",
    "ReviewGrade",
    "ReviewOutcome",
    "ReviewStats",
    "DayReviewStats",
    "QuizAttemptAnswer",
    "QuizAttemptResult",
    "LeaderboardEntry",
    "QuizExportResult",
]
