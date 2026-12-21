"""Centralized registry mapping gateway types to gateway classes.

This is the single place in the codebase where a
:class:`~app.gateways.types.GatewayType` is associated with the
concrete :class:`~app.gateways.base.BaseGateway` subclass that
implements it. No other module should build this mapping
independently. Mirrors ``app.providers.registry`` and
``app.pipelines.registry``.
"""

from __future__ import annotations

from app.gateways.base import BaseGateway
from app.gateways.exceptions import GatewayValidationError, UnsupportedGatewayError
from app.gateways.types import GatewayType

_GATEWAY_REGISTRY: dict[GatewayType, type[BaseGateway]] = {}


def register_gateway(
    gateway_type: GatewayType,
    gateway_class: type[BaseGateway],
    *,
    overwrite: bool = False,
) -> None:
    """Register a concrete gateway implementation for a gateway type.

    Args:
        gateway_type: The gateway type ``gateway_class`` implements.
        gateway_class: The :class:`~app.gateways.base.BaseGateway`
            subclass to register.
        overwrite: Whether to silently replace an existing
            registration for ``gateway_type``. Defaults to ``False``
            so accidental double-registration is caught early.

    Raises:
        GatewayValidationError: If ``gateway_class`` is not a subclass
            of :class:`~app.gateways.base.BaseGateway`, or if
            ``gateway_type`` is already registered and ``overwrite``
            is ``False``.
    """
    if not (isinstance(gateway_class, type) and issubclass(gateway_class, BaseGateway)):
        raise GatewayValidationError(
            f"Cannot register '{gateway_class!r}' for "
            f"'{gateway_type.value}': it is not a BaseGateway subclass."
        )
    if not overwrite and gateway_type in _GATEWAY_REGISTRY:
        raise GatewayValidationError(
            f"'{gateway_type.value}' is already registered to "
            f"'{_GATEWAY_REGISTRY[gateway_type].__name__}'. Pass "
            f"overwrite=True to replace it intentionally."
        )
    _GATEWAY_REGISTRY[gateway_type] = gateway_class


def get_gateway_class(gateway_type: GatewayType) -> type[BaseGateway]:
    """Resolve a gateway type to its concrete gateway class.

    Args:
        gateway_type: The gateway type to resolve.

    Returns:
        The :class:`~app.gateways.base.BaseGateway` subclass
        registered for ``gateway_type``.

    Raises:
        UnsupportedGatewayError: If no gateway class is registered for
            ``gateway_type``.
    """
    try:
        return _GATEWAY_REGISTRY[gateway_type]
    except KeyError as exc:
        raise UnsupportedGatewayError(
            f"No gateway implementation registered for '{gateway_type.value}'.",
            gateway_name=gateway_type.value,
        ) from exc


def gateway_exists(gateway_type: GatewayType) -> bool:
    """Check whether a gateway implementation is registered for a type.

    Args:
        gateway_type: The gateway type to check.

    Returns:
        ``True`` if a gateway class is registered for ``gateway_type``.
    """
    return gateway_type in _GATEWAY_REGISTRY


def list_registered_gateway_types() -> tuple[GatewayType, ...]:
    """List every gateway type currently registered.

    Returns:
        A tuple of all registered :class:`GatewayType` values.
    """
    return tuple(_GATEWAY_REGISTRY.keys())


def _register_builtin_gateways() -> None:
    """Register the seven built-in gateway implementations.

    Called once at package import time (see
    :mod:`app.gateways.__init__`) so that
    :func:`get_gateway_class` resolves correctly without every caller
    needing to remember to import each gateway module first.
    """
    # Imported lazily, inside the function, to avoid a circular import
    # between this module and the concrete gateway modules (each of
    # which imports GatewayType from this package's ``types`` module).
    from app.gateways.attempts import AttemptsGateway
    from app.gateways.embeddings import EmbeddingsGateway
    from app.gateways.flashcards import FlashcardsGateway
    from app.gateways.quiz import QuizGateway
    from app.gateways.retrieval import RetrievalGateway
    from app.gateways.review import ReviewGateway
    from app.gateways.transcription import TranscriptionGateway

    for gateway_type, gateway_class in (
        (GatewayType.TRANSCRIPTION, TranscriptionGateway),
        (GatewayType.EMBEDDINGS, EmbeddingsGateway),
        (GatewayType.RETRIEVAL, RetrievalGateway),
        (GatewayType.QUIZ, QuizGateway),
        (GatewayType.FLASHCARDS, FlashcardsGateway),
        (GatewayType.REVIEW, ReviewGateway),
        (GatewayType.ATTEMPTS, AttemptsGateway),
    ):
        if not gateway_exists(gateway_type):
            register_gateway(gateway_type, gateway_class)
