# Configuration System

Phase 2.1 — Foundation Configuration System for EduNotes AI.

This document explains how configuration works in this backend, how to
extend it safely, and how it behaves across local development, Docker,
and production.

## 1. How Configuration Works

There is exactly **one** source of truth: `app/config/settings.py`,
exposed through a single cached function, `get_settings()`.

```python
from app.config import get_settings

settings = get_settings()
settings.database.host
settings.llm.provider
settings.pipeline.faiss_index_dir
```

Rules enforced across the whole codebase:

- No module reads `os.environ` / `os.getenv` directly. Ever.
- No module hardcodes a file path, API key, model name, or credential.
- Every value the application needs at runtime comes from `Settings`.

### Structure

`Settings` (in `app/config/settings.py`) is a `pydantic-settings`
`BaseSettings` subclass composed of nested `BaseModel` sections:

| Section       | Purpose                                              |
|---------------|-------------------------------------------------------|
| `application` | App identity, environment, host/port                  |
| `security`    | JWT secret, token lifetimes, CORS origins              |
| `database`    | PostgreSQL connection + pooling                        |
| `llm`         | Unified LLM provider config (primary + fallback)       |
| `embedding`   | Embedding model + chunking parameters                  |
| `storage`     | Object storage backend + credentials                    |
| `logging`     | Log level and format                                    |
| `pipeline`    | FAISS paths, Whisper model size, background task backend|

### Environment variable naming

Nested fields are populated using a **double underscore (`__`)**
delimiter between section and field name:

```
DATABASE__HOST=localhost
DATABASE__PORT=5432
LLM__PROVIDER=groq
LLM__API_KEY=sk-example
```

This maps directly onto `settings.database.host`,
`settings.database.port`, `settings.llm.provider`, and
`settings.llm.api_key`.

### Constants vs. Configuration

`app/config/constants.py` holds values that are **fixed** and never
sourced from the environment: enums (pipeline stages, artifact status,
provider identifiers), default folder names, and allowed file
extensions. If a value can differ between environments or deployments,
it belongs in `settings.py`, not `constants.py`.

## 2. How to Add a New Environment Variable

1. Decide which section it belongs to (or whether a new section is
   needed).
2. Add a typed field to the relevant `BaseModel` in `settings.py`, with
   a Google-style docstring entry describing it.
3. If the value is a secret (API key, password, access token), type it
   as `pydantic.SecretStr` and give it **no default**, so the app fails
   to start if it is missing.
4. Add validation if the field has constraints (ranges, required
   combinations with other fields) using `field_validator` or
   `model_validator`.
5. Add the corresponding `SECTION__FIELD` entry to `.env.example`, with
   a comment explaining it and a safe example value (never a real
   secret).
6. Restart the application. `get_settings()` is cached per-process, so
   a running process will not pick up new variables until restart.

## 3. How Docker Will Load Configuration

The FastAPI container reads configuration exclusively from environment
variables injected by Docker Compose (via `env_file: .env` or an
orchestrator's secret injection mechanism). No `.env` file is baked
into any image.

```yaml
services:
  web:
    build: .
    env_file: .env
    ports:
      - "80:80"
```

`Settings.model_config` sets `env_file=".env"` as a **local development
convenience only** — `pydantic-settings` will read a `.env` file if
present, but in Docker/production the same variables should be
supplied directly by the orchestrator (Compose `env_file`, Kubernetes
Secrets, or a secrets manager) so no `.env` file needs to exist inside
the container at all.

## 4. How Local Development Works

1. Copy the example file: `cp .env.example .env`.
2. Fill in real local values (a local Postgres password, a personal LLM
   API key, a generated secret key).
3. Run the application normally. `pydantic-settings` automatically
   loads `.env` from the working directory.
4. Never commit `.env`. It must remain in `.gitignore`.

## 5. How Production Works

In production, environment variables are injected by the deployment
platform rather than read from a file:

- Docker Swarm / Compose: `env_file` pointing at a secrets-managed
  file, or Docker secrets mounted and exported as env vars at
  container start.
- Cloud platforms: the platform's native secrets manager (AWS Secrets
  Manager, Azure Key Vault, GCP Secret Manager, HashiCorp Vault)
  injects values as environment variables before the process starts.

The application code does not change between environments — only the
source of the environment variables changes. `APPLICATION__ENVIRONMENT`
should be set to `production`, which enables the guard rail described
below.

## 6. How Validation Works

Validation happens once, at startup, the first time `get_settings()` is
called:

- **Missing required secrets** (`SECURITY__SECRET_KEY`,
  `DATABASE__PASSWORD`, `LLM__API_KEY`) raise a `pydantic.ValidationError`
  immediately — the application fails fast instead of failing later at
  first use.
- **Type coercion and range checks** are enforced by field types
  (`SecretStr`, `Literal[...]`, `Field(gt=0)`, etc.).
- **Cross-field rules** are enforced by `model_validator`, for example:
  - `APPLICATION__DEBUG` cannot be `true` when
    `APPLICATION__ENVIRONMENT=production`.
  - `SECURITY__SECRET_KEY` must be at least 32 characters.
  - `LLM__FALLBACK_API_KEY` is required if `LLM__FALLBACK_PROVIDER` is
    set.
  - `STORAGE__BUCKET_NAME`, `STORAGE__ACCESS_KEY_ID`, and
    `STORAGE__SECRET_ACCESS_KEY` are required whenever
    `STORAGE__BACKEND` is not `local`.
  - `PIPELINE__BROKER_URL` is required whenever
    `PIPELINE__BACKGROUND_TASK_BACKEND` is `celery` or `rq`.

## 7. Common Mistakes

- **Reading `os.environ` directly in a service module.** Always import
  `get_settings` instead — this keeps the environment variable
  namespace centralized and testable.
- **Forgetting the `__` delimiter.** `DATABASE_HOST` (single
  underscore) will not populate `settings.database.host`; it must be
  `DATABASE__HOST`.
- **Committing a real `.env` file.** Only `.env.example` (with fake
  values) belongs in version control.
- **Adding a default value to a secret field.** Secrets must have no
  default so that a missing secret is a startup error, not a silent
  `None`.
- **Instantiating `Settings()` directly instead of calling
  `get_settings()`.** This bypasses the process-wide cache and can
  create multiple, possibly inconsistent, settings objects.
- **Putting a deployment-specific value in `constants.py`.** If it
  could ever legitimately differ between environments, it belongs in
  `settings.py`.

## 8. Best Practices

- Treat `Settings` as read-only after startup; nothing in the
  application should mutate configuration at runtime.
- Keep secrets as `SecretStr` all the way to the point of use, and call
  `.get_secret_value()` only at the last possible moment (e.g. inside
  `DatabaseSettings.build_dsn()`).
- Every new configuration field gets a docstring explaining what it
  controls and, where relevant, its unit (seconds, MB, minutes).
- Prefer adding validation in `settings.py` over adding "if env var is
  weird, work around it" logic in business code.
- When in doubt about which section a new field belongs to, match it to
  the service that will consume it (an embedding-related field goes in
  `embedding`, not `pipeline`).
