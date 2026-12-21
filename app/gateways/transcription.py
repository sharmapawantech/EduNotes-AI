"""Transcription gateway — wraps the legacy ``translate.py`` module.

Isolates the Whisper-based transcription/translation engine behind a
stable, async, enterprise interface. Nothing outside this module may
import ``translate`` directly.

Compatibility note (read before wiring this up):
    As originally written, ``translate.py`` is a top-level script: it
    loads the Whisper model and walks/transcribes an entire directory
    tree via bare module-level statements, executing immediately on
    ``import`` rather than exposing a callable function. That makes it
    unsafe to import from a long-lived backend process as-is — simply
    importing the module would trigger a full batch transcription run
    with hardcoded paths.

    Per this phase's mandate to modify legacy modules only when
    "absolutely necessary to expose a clean importable function," this
    gateway assumes ``translate.py`` has received exactly one
    mechanical change: its existing logic moved, unchanged, into a
    function::

        def transcribe_file(
            file_path: str | Path,
            *,
            language: str = "hi",
            task: str = "translate",
            model_size: str = "base",
            output_path: str | Path | None = None,
        ) -> dict:
            \"\"\"Transcribe/translate one file and return its JSON payload.

            Returns the same ``{"filename", "full_text", "segments"}``
            shape the legacy script already wrote to disk; also writes
            that JSON to ``output_path`` when given, preserving the
            script's original on-disk behavior.
            \"\"\"
            ...

    with the directory-walking loop kept, unchanged in behavior, under
    ``if __name__ == "__main__":``. No transcription logic, model
    choice, or prompt/parameter changes — a pure extraction. This
    gateway calls only ``transcribe_file``.

No other legacy files required this kind of change; all other
wrapped modules already expose plain, side-effect-free functions.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Optional

from app.gateways.base import BaseGateway
from app.gateways.exceptions import (
    GatewayExecutionError,
    GatewayInitializationError,
    GatewayValidationError,
    LegacyModuleError,
)
from app.gateways.types import (
    GatewayHealth,
    GatewayHealthStatus,
    GatewayType,
    TranscriptSegment,
    TranscriptionResult,
)

logger = logging.getLogger(__name__)

_SUPPORTED_EXTENSIONS = {".mp3", ".wav", ".mp4", ".mkv", ".mov", ".avi"}


class TranscriptionGateway(BaseGateway[TranscriptionResult]):
    """Gateway wrapping the legacy Whisper transcription/translation engine.

    Attributes:
        default_model_size: Whisper model size used when a call does
            not specify one.
        default_language: Source language code used when a call does
            not specify one.
        default_task: Whisper task (``"transcribe"`` or
            ``"translate"``) used when a call does not specify one.
    """

    def __init__(
        self,
        *,
        default_model_size: str = "base",
        default_language: Optional[str] = None,
        default_task: str = "transcribe",
    ) -> None:
        """Store construction-time defaults.

        Args:
            default_model_size: Default Whisper model size.
            default_language: Default source language code.
            default_task: Default Whisper task.
        """
        super().__init__(gateway_type=GatewayType.TRANSCRIPTION)
        self.default_model_size = default_model_size
        self.default_language = default_language
        self.default_task = default_task
        self._legacy_module: Any = None

    async def initialize(self) -> None:
        """Import the legacy ``translate`` module.

        Whisper's model itself is loaded lazily per call (see
        :meth:`transcribe`) rather than here, since the legacy engine
        loads a model per invocation and different calls may request
        different model sizes.

        Raises:
            GatewayInitializationError: If the legacy module cannot be
                imported.
        """
        try:
            from legacy_ai import translate as legacy_translate
        except ImportError as exc:
            raise GatewayInitializationError(
                "Could not import legacy 'translate' module. Ensure "
                "legacy_ai/translate.py and its dependencies (openai-whisper) "
                "are installed and importable.",
                gateway_name=self.gateway_type.value,
            ) from exc

        if not hasattr(legacy_translate, "transcribe_file"):
            raise GatewayInitializationError(
                "legacy_ai.translate does not expose 'transcribe_file'. "
                "See app.gateways.transcription module docstring for the "
                "required minimal extraction.",
                gateway_name=self.gateway_type.value,
            )

        self._legacy_module = legacy_translate
        self._initialized = True
        logger.info("TranscriptionGateway initialized.")

    async def validate(self, **kwargs: Any) -> None:
        """Validate transcription input.

        Args:
            **kwargs: Expects ``file_path`` (required).

        Raises:
            GatewayValidationError: If ``file_path`` is missing, does
                not exist, or has an unsupported extension.
        """
        file_path = kwargs.get("file_path")
        if not file_path:
            raise GatewayValidationError(
                "file_path is required.", gateway_name=self.gateway_type.value
            )
        path = Path(file_path)
        if not path.exists():
            raise GatewayValidationError(
                f"file_path does not exist: {path}",
                gateway_name=self.gateway_type.value,
            )
        if path.suffix.lower() not in _SUPPORTED_EXTENSIONS:
            raise GatewayValidationError(
                f"Unsupported media extension '{path.suffix}'. Supported: "
                f"{sorted(_SUPPORTED_EXTENSIONS)}",
                gateway_name=self.gateway_type.value,
            )

    async def execute(self, **kwargs: Any) -> TranscriptionResult:
        """Generic entry point delegating to :meth:`transcribe`.

        Args:
            **kwargs: Forwarded to :meth:`transcribe`.

        Returns:
            The normalized transcription result.
        """
        return await self.transcribe(**kwargs)

    async def transcribe(
        self,
        *,
        file_path: str | Path,
        language: Optional[str] = None,
        task: Optional[str] = None,
        model_size: Optional[str] = None,
        output_path: Optional[str | Path] = None,
    ) -> TranscriptionResult:
        """Transcribe (and, by default, translate to English) a media file.

        Args:
            file_path: Path to the audio/video file to process.
            language: Source language code. Defaults to
                :attr:`default_language`.
            task: Whisper task, ``"transcribe"`` or ``"translate"``.
                Defaults to :attr:`default_task`.
            model_size: Whisper model size. Defaults to
                :attr:`default_model_size`.
            output_path: Optional path to also persist the raw JSON
                artifact to, mirroring the legacy script's original
                on-disk output.

        Returns:
            The normalized transcription result.

        Raises:
            GatewayNotInitializedError: If called before
                :meth:`initialize`.
            GatewayValidationError: If ``file_path`` is invalid.
            LegacyModuleError: If the legacy engine raises during
                transcription.
            GatewayExecutionError: For any other unexpected failure.
        """
        self._ensure_initialized()
        await self.validate(file_path=file_path)

        resolved_language = language if language is not None else self.default_language
        resolved_task = task or self.default_task
        resolved_model_size = model_size or self.default_model_size

        logger.info(
            "Transcribing %s (language=%s, task=%s, model=%s)",
            file_path,
            resolved_language,
            resolved_task,
            resolved_model_size,
        )

        try:
            payload: dict[str, Any] = await asyncio.to_thread(
                self._legacy_module.transcribe_file,
                file_path,
                language=resolved_language,
                task=resolved_task,
                model_size=resolved_model_size,
                output_path=output_path,
            )
        except FileNotFoundError as exc:
            raise GatewayValidationError(
                str(exc), gateway_name=self.gateway_type.value
            ) from exc
        except Exception as exc:  # noqa: BLE001 - normalize any legacy failure
            raise LegacyModuleError(
                f"Legacy transcription engine failed: {exc}",
                gateway_name=self.gateway_type.value,
            ) from exc

        return self._normalize(payload, language=resolved_language, task=resolved_task)

    def _normalize(
        self, payload: dict[str, Any], *, language: Optional[str], task: str
    ) -> TranscriptionResult:
        """Convert the legacy engine's raw JSON payload into a normalized result.

        Args:
            payload: Raw ``{"filename", "full_text", "segments"}`` dict
                returned by the legacy engine.
            language: The language the transcription was run with (``None`` for auto-detect).
            task: The task the transcription was run with.

        Returns:
            The normalized transcription result.

        Raises:
            GatewayExecutionError: If ``payload`` is missing expected
                keys.
        """
        try:
            detected_language = str(payload.get("language") or language or "en")[:16]
            segments = tuple(
                TranscriptSegment(
                    start_seconds=float(segment["start"]),
                    end_seconds=float(segment["end"]),
                    text=str(segment["text"]).strip(),
                )
                for segment in payload.get("segments", [])
            )
            return TranscriptionResult(
                source_file=str(payload["filename"]),
                full_text=str(payload["full_text"]),
                segments=segments,
                language=detected_language,
                task=task,
                output_path=payload.get("output_path"),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise GatewayExecutionError(
                f"Legacy transcription engine returned an unexpected payload "
                f"shape: {exc}",
                gateway_name=self.gateway_type.value,
            ) from exc

    async def health_check(self) -> GatewayHealth:
        """Report whether the legacy module is importable and ready.

        Returns:
            The gateway's current health status.
        """
        if not self._initialized or self._legacy_module is None:
            return GatewayHealth(
                status=GatewayHealthStatus.UNHEALTHY,
                gateway_type=self.gateway_type,
                detail="Gateway is not initialized.",
            )
        if not hasattr(self._legacy_module, "transcribe_file"):
            return GatewayHealth(
                status=GatewayHealthStatus.UNHEALTHY,
                gateway_type=self.gateway_type,
                detail="Legacy module no longer exposes 'transcribe_file'.",
            )
        return GatewayHealth(
            status=GatewayHealthStatus.HEALTHY,
            gateway_type=self.gateway_type,
        )

    async def shutdown(self) -> None:
        """Release the reference to the legacy module."""
        self._legacy_module = None
        self._initialized = False
        logger.info("TranscriptionGateway shut down.")
