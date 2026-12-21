"""Custom exceptions for the gateway layer.

Every error raised anywhere inside ``app.gateways`` must be an instance
of :class:`GatewayError` (or one of its subclasses) so that calling
code (the future Service Layer) can catch gateway-layer failures with
a single, predictable exception type instead of depending on
legacy-module-specific or vendor-SDK-specific exceptions. Mirrors
``app.providers.exceptions`` and ``app.pipelines.exceptions`` in
structure.

This module defines exception *types* only. It contains no logic
beyond constructing informative error messages.
"""

from __future__ import annotations

from typing import Optional


class GatewayError(Exception):
    """Base class for every exception raised by the gateway layer.

    Attributes:
        message: Human-readable description of the failure.
        gateway_name: Optional name of the gateway involved, if known.
    """

    def __init__(self, message: str, *, gateway_name: Optional[str] = None) -> None:
        """Initialize the exception.

        Args:
            message: Human-readable description of the failure.
            gateway_name: Optional name of the gateway involved.
        """
        self.message = message
        self.gateway_name = gateway_name
        super().__init__(self._format_message())

    def _format_message(self) -> str:
        """Build the final exception message, including gateway context.

        Returns:
            The formatted message string.
        """
        if self.gateway_name:
            return f"[{self.gateway_name}] {self.message}"
        return self.message


class GatewayInitializationError(GatewayError):
    """Raised when a gateway fails to initialize.

    Covers failures loading models/indices/clients that the wrapped
    legacy module depends on, or a missing/misconfigured dependency
    (e.g. the legacy module could not be imported), before the gateway
    is considered ready for use.
    """


class GatewayNotInitializedError(GatewayError):
    """Raised when a gateway is used before :meth:`initialize` has run.

    This protects callers from silently operating against a gateway
    instance that has not completed its startup sequence (model
    loading, index loading, client construction, etc.).
    """


class GatewayExecutionError(GatewayError):
    """Raised when a gateway's underlying legacy call fails at runtime.

    This wraps the underlying failure without inspecting its meaning —
    the gateway layer isolates and normalizes the failure, it does not
    interpret domain-specific error semantics that belong to a future
    Service Layer.
    """


class GatewayValidationError(GatewayError):
    """Raised when a gateway rejects its input before invoking legacy code.

    Examples include a missing required argument, an out-of-range
    value (e.g. a non-positive ``top_k``), or a file path that does
    not exist.
    """


class GatewayCompatibilityError(GatewayError):
    """Raised when a gateway detects it is incompatible with its legacy dependency.

    Examples include a legacy module whose importable surface no
    longer matches what the gateway expects (a missing function, an
    unexpected signature) — signaling that the legacy module changed
    in a way the gateway was never meant to tolerate silently.
    """


class LegacyModuleError(GatewayError):
    """Raised when a legacy AI module itself raises or reports a failure.

    This is the exception every gateway converts legacy-module
    exceptions and legacy-module error signals (e.g. a legacy
    ``SystemExit``, ``ConnectionError``, or empty-result sentinel)
    into, so nothing above the gateway layer ever needs to know that a
    legacy module was involved at all.
    """


class UnsupportedGatewayError(GatewayError):
    """Raised when a requested gateway type has no registered implementation."""
