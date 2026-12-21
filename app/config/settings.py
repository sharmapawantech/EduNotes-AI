"""Central configuration for the EduNotes AI backend.

This module defines the single :class:`Settings` object that every other
module in the application must depend on for configuration values. No
other module is permitted to call ``os.environ`` / ``os.getenv`` directly,
hardcode a file path, hardcode an API key, or hardcode a model name.

Configuration is grouped into logical sections (application, security,
database, llm, embedding, storage, logging, pipeline) using nested
Pydantic models. Values are populated from environment variables using
the ``__`` (double underscore) nesting delimiter, e.g.::

    DATABASE__HOST=localhost
    DATABASE__PORT=5432
    LLM__PROVIDER=groq
    LLM__API_KEY=sk-example

A cached :func:`get_settings` function is provided as the single entry
point the rest of the application imports.

Example:
    >>> from app.config.settings import get_settings
    >>> settings = get_settings()
    >>> settings.database.name
    'edunotes'
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

from pydantic import (
    BaseModel,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.config.constants import LLMProvider, StorageBackend


class ApplicationSettings(BaseModel):
    """Core application identity and runtime metadata.

    Attributes:
        name: Human-readable application name, used in logs and API docs.
        environment: Deployment environment. Controls environment-specific
            behavior such as debug toggles and documentation exposure.
        debug: Whether verbose, developer-oriented behavior is enabled.
            Must be ``False`` in production.
        api_prefix: URL prefix under which all versioned API routes are
            mounted.
        host: Network interface the API server binds to.
        port: TCP port the API server listens on.
    """

    name: str = Field(default="EduNotes AI")
    environment: Literal["development", "staging", "production"] = Field(
        default="development"
    )
    debug: bool = Field(default=False)
    api_prefix: str = Field(default="/api/v1")
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8000, ge=1, le=65535)

    @model_validator(mode="after")
    def _forbid_debug_in_production(self) -> "ApplicationSettings":
        """Ensure debug mode is never enabled in a production environment.

        Returns:
            The validated instance.

        Raises:
            ValueError: If ``debug`` is ``True`` while ``environment`` is
                ``"production"``.
        """
        if self.environment == "production" and self.debug:
            raise ValueError(
                "APPLICATION__DEBUG must be false when "
                "APPLICATION__ENVIRONMENT is 'production'."
            )
        return self


class SecuritySettings(BaseModel):
    """Authentication and transport security configuration.

    Attributes:
        secret_key: Symmetric key used to sign JWT access/refresh tokens.
            Required; has no default so the application fails fast if it
            is missing.
        jwt_algorithm: Signing algorithm used for JWTs.
        access_token_expire_minutes: Lifetime of a short-lived access
            token.
        refresh_token_expire_minutes: Lifetime of a long-lived refresh
            token.
        allowed_origins: CORS origins permitted to call the API.
    """

    secret_key: SecretStr
    jwt_algorithm: str = Field(default="HS256")
    access_token_expire_minutes: int = Field(default=60, gt=0)
    refresh_token_expire_minutes: int = Field(default=10_080, gt=0)
    stream_token_expire_minutes: int = Field(default=30, gt=0)
    allow_public_registration: bool = Field(default=False)
    rate_limit_enabled: bool = Field(default=True)
    rate_limit_login_per_minute: int = Field(default=10, gt=0)
    rate_limit_chat_per_minute: int = Field(default=20, gt=0)
    rate_limit_public_per_minute: int = Field(default=120, gt=0)
    rate_limit_search_per_minute: int = Field(default=30, gt=0)
    rate_limit_owner_heavy_per_minute: int = Field(default=30, gt=0)
    trusted_proxy_count: int = Field(
        default=0,
        ge=0,
        le=5,
        description="Reverse proxies in front of the API that append to X-Forwarded-For "
        "(0 = never trust the header; 1 = one nginx/ingress, as in the bundled docker-compose).",
    )
    allowed_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"])

    @field_validator("secret_key")
    @classmethod
    def _validate_secret_key_strength(cls, value: SecretStr) -> SecretStr:
        """Reject secret keys that are too short to be cryptographically safe.

        Args:
            value: The raw secret key wrapped in ``SecretStr``.

        Returns:
            The validated secret key.

        Raises:
            ValueError: If the key is shorter than 32 characters.
        """
        if len(value.get_secret_value()) < 32:
            raise ValueError(
                "SECURITY__SECRET_KEY must be at least 32 characters long."
            )
        return value


class DatabaseSettings(BaseModel):
    """PostgreSQL connection and pooling configuration.

    Attributes:
        host: Database server hostname.
        port: Database server port.
        name: Database/schema name.
        user: Connection username.
        password: Connection password. Required; no default.
        pool_size: Number of persistent connections kept in the pool.
        max_overflow: Number of temporary connections allowed above
            ``pool_size`` under load.
        pool_timeout_seconds: Seconds to wait for a connection before
            raising a timeout error.
        echo_sql: Whether the ORM should log every emitted SQL statement.
    """

    host: str = Field(default="localhost")
    port: int = Field(default=5432, ge=1, le=65535)
    name: str
    user: str
    password: SecretStr
    pool_size: int = Field(default=10, ge=1)
    max_overflow: int = Field(default=20, ge=0)
    pool_timeout_seconds: int = Field(default=30, gt=0)
    echo_sql: bool = Field(default=False)

    def build_dsn(self, *, driver: str = "postgresql+psycopg2") -> str:
        """Assemble a SQLAlchemy-compatible DSN from the individual fields.

        Args:
            driver: SQLAlchemy dialect+driver string to use in the DSN.

        Returns:
            A fully-formed database connection string. The password is
            resolved from ``SecretStr`` only at the point of use, never
            stored in plain text on the model.
        """
        from urllib.parse import quote_plus

        user = quote_plus(self.user)
        password = quote_plus(self.password.get_secret_value())
        return f"{driver}://{user}:{password}@{self.host}:{self.port}/{self.name}"


class LLMSettings(BaseModel):
    """Unified LLM provider configuration.

    Only one provider abstraction exists across the whole application;
    every service resolves its LLM client through this configuration
    rather than importing a vendor SDK with a hardcoded key.

    Attributes:
        provider: Active LLM provider for primary requests.
        api_key: API key for the active provider. Required; no default.
        model: Model identifier passed to the provider (e.g.
            ``"llama-3.3-70b-versatile"``).
        fallback_provider: Optional secondary provider used when the
            primary provider errors or rate-limits.
        fallback_api_key: API key for ``fallback_provider``. Required
            only when a fallback provider is configured.
        fallback_model: Model identifier for the fallback provider.
        request_timeout_seconds: Per-request timeout applied to LLM
            calls.
        max_retries: Maximum retry attempts against the primary provider
            before falling back or raising.
    """

    provider: LLMProvider = Field(default=LLMProvider.GROQ)
    api_key: SecretStr
    model: str = Field(default="llama-3.3-70b-versatile")

    fallback_provider: Optional[LLMProvider] = Field(default=None)
    fallback_api_key: Optional[SecretStr] = Field(default=None)
    fallback_model: Optional[str] = Field(default=None)

    request_timeout_seconds: int = Field(default=30, gt=0)
    max_retries: int = Field(default=3, ge=0)

    @model_validator(mode="after")
    def _require_fallback_key_when_fallback_provider_set(self) -> "LLMSettings":
        """Ensure a fallback provider always has an accompanying key.

        Returns:
            The validated instance.

        Raises:
            ValueError: If ``fallback_provider`` is set without a
                corresponding ``fallback_api_key``.
        """
        if (
            self.fallback_provider is not None
            and self.fallback_provider is not LLMProvider.OLLAMA
            and self.fallback_api_key is None
        ):
            raise ValueError(
                "LLM__FALLBACK_API_KEY is required when a non-Ollama "
                "LLM__FALLBACK_PROVIDER is set."
            )
        return self


class EmbeddingSettings(BaseModel):
    """Embedding model and chunking configuration.

    Attributes:
        model_name: SentenceTransformers model identifier used to encode
            text chunks.
        chunk_size_sentences: Number of transcript sentences merged into
            a single chunk before embedding.
        batch_size: Number of texts encoded per forward pass.
        vector_dimension: Expected output dimensionality of
            ``model_name``, used for FAISS index initialization
            validation.
    """

    model_name: str = Field(default="all-MiniLM-L6-v2")
    chunk_size_sentences: int = Field(default=4, gt=0)
    batch_size: int = Field(default=64, gt=0)
    vector_dimension: int = Field(default=384, gt=0)


class StorageSettings(BaseModel):
    """Object storage configuration for raw and derived artifacts.

    Attributes:
        backend: Which storage backend is active.
        bucket_name: Bucket/container name. Required for all non-local
            backends.
        endpoint_url: Custom S3-compatible endpoint (e.g. Cloudflare R2
            account endpoint). Not required for AWS S3.
        access_key_id: Access key for the storage backend.
        secret_access_key: Secret key for the storage backend.
        region: Storage region identifier.
        local_storage_path: Filesystem root used only when
            ``backend`` is ``StorageBackend.LOCAL`` (e.g. local
            development).
    """

    backend: StorageBackend = Field(default=StorageBackend.LOCAL)
    bucket_name: Optional[str] = Field(default=None)
    endpoint_url: Optional[str] = Field(default=None)
    access_key_id: Optional[SecretStr] = Field(default=None)
    secret_access_key: Optional[SecretStr] = Field(default=None)
    region: str = Field(default="auto")
    local_storage_path: Path = Field(default=Path("./storage"))

    @model_validator(mode="after")
    def _require_credentials_for_remote_backend(self) -> "StorageSettings":
        """Ensure remote backends are fully configured before use.

        Returns:
            The validated instance.

        Raises:
            ValueError: If a non-local backend is selected without a
                bucket name and credentials.
        """
        if self.backend is StorageBackend.LOCAL:
            return self

        missing = [
            field
            for field, value in (
                ("bucket_name", self.bucket_name),
                ("access_key_id", self.access_key_id),
                ("secret_access_key", self.secret_access_key),
            )
            if value is None
        ]
        if missing:
            raise ValueError(
                f"STORAGE__{{{', '.join(f.upper() for f in missing)}}} "
                f"required when STORAGE__BACKEND is '{self.backend.value}'."
            )
        return self


class LoggingSettings(BaseModel):
    """Structured logging configuration.

    Attributes:
        level: Minimum severity level emitted by the application logger.
        json_format: Whether logs are emitted as structured JSON
            (recommended in production) instead of plain text.
        request_id_header: HTTP header name used to correlate a request
            across services in log output.
    """

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO"
    )
    json_format: bool = Field(default=False)
    request_id_header: str = Field(default="X-Request-ID")


class PipelineSettings(BaseModel):
    """Video processing pipeline configuration.

    Attributes:
        faiss_index_dir: Directory the FAISS index and its metadata
            sidecar file are persisted to.
        faiss_lock_timeout_seconds: Maximum seconds to wait to acquire
            the write lock before an index update fails.
        whisper_model_size: Whisper checkpoint size used for
            transcription (e.g. ``"base"``, ``"small"``, ``"large-v2"``).
        whisper_language: Source language code for Whisper (e.g. ``"hi"``,
            ``"en"``). If None, Whisper auto-detects the language.
        whisper_task: Whisper task - ``"transcribe"`` (keep original
            language) or ``"translate"`` (translate to English).
        max_upload_size_mb: Maximum accepted upload size for a single
            video file.
        background_task_backend: Execution backend used for
            long-running pipeline stages.
        broker_url: Message broker URL, required when
            ``background_task_backend`` is ``"celery"`` or ``"rq"``.
        default_quiz_question_count: Default number of questions
            generated for a new quiz.
    """

    faiss_index_dir: Path = Field(default=Path("./data/faiss_index"))
    faiss_lock_timeout_seconds: int = Field(default=30, gt=0)
    whisper_model_size: str = Field(default="base")
    whisper_language: Optional[str] = Field(default=None, description="Source language for Whisper (None = auto-detect)")
    whisper_task: Literal["transcribe", "translate"] = Field(default="transcribe", description="Whisper task: transcribe or translate to English")
    max_upload_size_mb: int = Field(default=2048, gt=0)
    background_task_backend: Literal[
        "fastapi_background", "celery", "rq"
    ] = Field(default="fastapi_background")
    broker_url: Optional[str] = Field(default=None)
    default_quiz_question_count: int = Field(default=20, gt=0)
    low_relevance_threshold: float = Field(default=0.25, ge=0.0, le=1.0)
    chapter_group_minutes: int = Field(default=5, gt=0)
    summary_max_chunks_per_call: int = Field(default=18, gt=0)

    @field_validator("whisper_language", mode="before")
    @classmethod
    def _empty_language_to_none(cls, value: Optional[str]) -> Optional[str]:
        if isinstance(value, str) and not value.strip():
            return None
        if isinstance(value, str) and value.strip().lower() == "auto":
            return None
        return value

    @model_validator(mode="after")
    def _require_broker_for_queue_backend(self) -> "PipelineSettings":
        """Ensure a broker URL is present whenever a real queue is selected.

        Returns:
            The validated instance.

        Raises:
            ValueError: If ``background_task_backend`` is ``"celery"`` or
                ``"rq"`` without a ``broker_url``.
        """
        if self.background_task_backend in {"celery", "rq"} and not self.broker_url:
            raise ValueError(
                "PIPELINE__BROKER_URL is required when "
                "PIPELINE__BACKGROUND_TASK_BACKEND is "
                f"'{self.background_task_backend}'."
            )
        return self


class Settings(BaseSettings):
    """Root configuration object and single source of truth for the backend.

    All configuration is grouped by domain into nested settings models.
    Environment variables are mapped using a ``__`` delimiter, for
    example ``DATABASE__HOST`` populates ``Settings.database.host``.

    Attributes:
        application: Application identity and runtime metadata.
        security: Authentication and CORS configuration.
        database: PostgreSQL connection configuration.
        llm: Unified LLM provider configuration.
        embedding: Embedding model and chunking configuration.
        storage: Object storage configuration.
        logging: Logging configuration.
        pipeline: Video processing pipeline configuration.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        case_sensitive=False,
        extra="ignore",
    )

    application: ApplicationSettings = Field(default_factory=ApplicationSettings)
    security: SecuritySettings
    database: DatabaseSettings
    llm: LLMSettings
    embedding: EmbeddingSettings = Field(default_factory=EmbeddingSettings)
    storage: StorageSettings = Field(default_factory=StorageSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    pipeline: PipelineSettings = Field(default_factory=PipelineSettings)

    @model_validator(mode="after")
    def _production_guardrails(self) -> "Settings":
        """Refuse to start in production with an unsafe or unfinished configuration.

        Collects every problem so the operator can fix them in one pass.

        Raises:
            ValueError: If ``APPLICATION__ENVIRONMENT=production`` and a
                placeholder secret, wildcard CORS, disabled rate limiting
                or public registration is configured.
        """
        if self.application.environment != "production":
            return self
        problems: list[str] = []
        placeholders = (
            "replace-with",
            "change-me",
            "changeme",
            "test-secret",
            "example",
            "your-",
            "placeholder",
        )

        def _is_unsafe_secret(raw: Optional[SecretStr]) -> bool:
            if raw is None:
                return True
            value = raw.get_secret_value().strip().lower()
            return not value or any(marker in value for marker in placeholders)

        secret = self.security.secret_key.get_secret_value().lower()
        if any(marker in secret for marker in placeholders):
            problems.append("SECURITY__SECRET_KEY still looks like a placeholder; generate a random one.")
        db_password = self.database.password.get_secret_value().lower()
        if not db_password or any(marker in db_password for marker in placeholders):
            problems.append("DATABASE__PASSWORD is empty or still a placeholder.")
        if self.llm.provider is not LLMProvider.OLLAMA and _is_unsafe_secret(self.llm.api_key):
            problems.append(
                f"LLM__API_KEY is empty or still a placeholder for provider '{self.llm.provider.value}'."
            )
        if (
            self.llm.fallback_provider is not None
            and self.llm.fallback_provider is not LLMProvider.OLLAMA
            and _is_unsafe_secret(self.llm.fallback_api_key)
        ):
            problems.append(
                "LLM__FALLBACK_API_KEY is empty or still a placeholder for fallback provider "
                f"'{self.llm.fallback_provider.value}'."
            )
        origins = self.security.allowed_origins
        if not origins or any(o.strip() == "*" for o in origins):
            problems.append('SECURITY__ALLOWED_ORIGINS must list your real site origin(s); "*" is not allowed.')
        if not self.security.rate_limit_enabled:
            problems.append("SECURITY__RATE_LIMIT_ENABLED must be true.")
        if self.security.allow_public_registration:
            problems.append("SECURITY__ALLOW_PUBLIC_REGISTRATION must be false (single-owner platform).")
        if problems:
            raise ValueError("Unsafe production configuration:\n- " + "\n- ".join(problems))
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide, cached :class:`Settings` instance.

    This is the only supported way for application code to obtain
    configuration. The result is cached for the lifetime of the process
    so environment parsing and validation happen exactly once.

    Returns:
        The validated, immutable-in-practice application settings.

    Raises:
        pydantic.ValidationError: If required configuration is missing
            or fails validation. This is intentional: the application
            should fail fast at startup rather than at first use.
    """
    return Settings()
