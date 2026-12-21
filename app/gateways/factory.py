"""Gateway factory.

This module is the **only** place in the codebase responsible for
deciding how a gateway instance is constructed and with what
configuration. All gateway construction flows through
:func:`create_gateway`; no other module should instantiate a gateway
class directly.

Construction only wires configuration values into a gateway instance
— it never calls
:meth:`~app.gateways.base.BaseGateway.initialize`, imports a legacy
module, or performs any I/O. There is no singleton/caching logic here;
that is the responsibility of :mod:`app.gateways.manager`.
"""

from __future__ import annotations

from typing import Optional

from app.config import Settings, get_settings
from app.gateways.base import BaseGateway
from app.gateways.registry import get_gateway_class
from app.gateways.types import GatewayType


def create_gateway(
    gateway_type: GatewayType,
    *,
    settings: Optional[Settings] = None,
) -> BaseGateway:
    """Construct a gateway instance for ``gateway_type``.

    Args:
        gateway_type: Which gateway implementation to construct.
        settings: Optional settings instance to read configuration
            defaults from. Defaults to the process-wide cached
            settings via :func:`app.config.get_settings`.

    Returns:
        An un-initialized gateway instance. Callers are responsible
        for awaiting
        :meth:`~app.gateways.base.BaseGateway.initialize` before use.

    Raises:
        UnsupportedGatewayError: If ``gateway_type`` has no registered
            gateway class.
    """
    resolved_settings = settings or get_settings()
    gateway_class = get_gateway_class(gateway_type)
    builder = _BUILDERS.get(gateway_type, _build_default)
    return builder(gateway_class, resolved_settings)


def _build_transcription(gateway_class: type[BaseGateway], settings: Settings) -> BaseGateway:
    """Construct the transcription gateway from ``settings.pipeline``."""
    return gateway_class(
        default_model_size=settings.pipeline.whisper_model_size,
        default_language=settings.pipeline.whisper_language,
        default_task=settings.pipeline.whisper_task,
    )


def _build_embeddings(gateway_class: type[BaseGateway], settings: Settings) -> BaseGateway:
    """Construct the embeddings gateway using shared embedding settings.

    Args:
        gateway_class: The concrete ``EmbeddingsGateway`` class.
        settings: Resolved application settings, read for
            ``settings.embedding.chunk_size_sentences``.

    Returns:
        An un-initialized embeddings gateway instance.
    """
    return gateway_class(default_chunk_size=settings.embedding.chunk_size_sentences)


def _build_retrieval(gateway_class: type[BaseGateway], settings: Settings) -> BaseGateway:
    """Construct the retrieval gateway with a default top-k.

    Args:
        gateway_class: The concrete ``RetrievalGateway`` class.
        settings: Resolved application settings (unused beyond the
            common construction path today; accepted for interface
            consistency and future configurability).

    Returns:
        An un-initialized retrieval gateway instance.
    """
    del settings
    return gateway_class(default_top_k=5)


def _build_default(gateway_class: type[BaseGateway], settings: Settings) -> BaseGateway:
    """Construct a gateway that takes no configuration beyond defaults.

    Used for the quiz, flashcards, review, and attempts gateways,
    whose wrapped legacy modules already define their own operational
    constants (``TOTAL_QUESTIONS``, spaced-repetition intervals, etc.)
    that this phase does not override.

    Args:
        gateway_class: The concrete gateway class to construct.
        settings: Resolved application settings (unused).

    Returns:
        An un-initialized gateway instance.
    """
    del settings
    return gateway_class()


_BUILDERS = {
    GatewayType.TRANSCRIPTION: _build_transcription,
    GatewayType.EMBEDDINGS: _build_embeddings,
    GatewayType.RETRIEVAL: _build_retrieval,
}
