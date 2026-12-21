# EduNotes AI

A single-owner AI-powered video learning and knowledge platform. One owner uploads, organizes, processes, and publishes educational videos; public visitors browse published lectures, watch with timestamped transcripts, search across transcripts, ask grounded AI questions with timestamp citations, and study with generated summaries, chapters, quizzes, and flashcards — with no public signup and no LMS roles.

**Live demo:** Not deployed yet (pending hosting credentials & persistent disk provisioning — see [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md)).

## Key Features

### Owner Studio (`/owner`)
- Single-owner JWT authentication (`POST /api/v1/users/login`; public registration disabled).
- Folder CRUD (`POST/GET/PATCH/DELETE /api/v1/folders`) with safe deletion (videos move to Unfiled).
- Streaming video upload (`.mp4`, `.mkv`, `.mov`, `.avi`) with extension, MIME/magic-byte, filename-sanitization, and size validation.
- Optional YouTube HTTPS URL ingestion (`POST /api/v1/videos/youtube`, strict host allow-list, owner-only).
- Asynchronous processing pipeline: Whisper transcription (real segments & timestamps) → chunking → SentenceTransformers embeddings → FAISS index → summary/chapters → per-video quiz & flashcards.
- Owner controls to monitor status, retry/cancel processing, regenerate summaries or study materials (`force=false` reuses; `force=true` replaces atomically), preview unpublished videos with short-lived signed stream tokens, and publish/unpublish videos.

### Public Library (`/`, `/explore`, `/folders/:id`, `/learn/video/:id`)
- Published-only browsing, sorting, and folder filtering (unpublished videos always return `404` to visitors).
- Hybrid knowledge search (`GET /api/v1/public/search`) across titles, descriptions, and FAISS transcript chunks with timestamp deep links (`/learn/video/:id?t=SECONDS`).
- HTTP Range video streaming (`206 Partial Content`) with playback error handling.
- Searchable, clickable, auto-scrolling timestamped transcript panel.
- Contextual AI chat grounded strictly in authorized transcript excerpts, with cosine similarity low-relevance guard, unverified-timestamp warnings, excerpt fallback on LLM outage, and HMAC-signed anonymous visitor session isolation.
- Video summaries, chapters, interactive flip flashcards, and server-graded quizzes (answer key never leaves the server before submission).

## Architecture

```
Browser (React 18 + Vite + Tailwind)
        │  /api/v1/*  (same-origin via nginx in Docker Compose)
        ▼
FastAPI Backend (single worker — in-process rate limiter & pipeline tracker)
  ├── app/api/          HTTP & WebSocket routes, JWT auth, signed visitor sessions, rate limiting
  ├── app/services/     Business logic (video, folder, transcript, retrieval, study_material, quiz_grading...)
  ├── app/pipelines/    VideoPipeline state machine (upload -> transcribe -> chunk -> embed -> index -> study)
  ├── app/gateways/     Adapters over legacy_ai (transcription, embeddings, retrieval, quiz, flashcards...)
  ├── app/repositories/ Async SQLAlchemy repositories + plain SQL video-scoped study repository
  ├── app/database/     ORM models + async PostgreSQL engine
  ├── app/storage/      LocalStorage (default, tested) & MinIOStorage (S3/R2 stubs disabled at startup)
  └── legacy_ai/        Whisper, SentenceTransformers/FAISS, Groq quiz/flashcard generation
        │
        ▼
PostgreSQL 16/18 + Persistent Disk (uploaded videos, chunks JSON, FAISS index, model cache)
```

## Tech Stack

- **Backend:** Python 3.11, FastAPI 0.110, SQLAlchemy 2.0 (asyncpg + psycopg2), Alembic 1.13, Pydantic v2
- **AI / Search:** OpenAI Whisper, `sentence-transformers` (`all-MiniLM-L6-v2`), FAISS (`faiss-cpu`), Groq API (`llama-3.3-70b-versatile`)
- **Frontend:** React 18, Vite 8, Tailwind CSS 3, TanStack Query 5, Zustand 4, Axios, Framer Motion, ESLint 8
- **Infrastructure:** PostgreSQL 16+, Docker / Docker Compose, Nginx 1.27, GitHub Actions CI

## Local Setup (Development)

### Prerequisites
- Python 3.11+
- Node.js 20+ (and npm)
- PostgreSQL 16+ running locally (or via Docker Compose)
- `ffmpeg` on `PATH` (required by Whisper for audio extraction)
- Groq API key (optional to start the server; required for LLM chat answers, summaries, quizzes, and flashcards)

### 1. Environment Configuration
```powershell
Copy-Item .env.example .env
# Generate a strong secret key:
python -c "import secrets; print(secrets.token_urlsafe(48))"
# Edit .env with your DATABASE__*, SECURITY__SECRET_KEY, and LLM__API_KEY values.
```

### 2. Backend Setup
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt
pip install -r requirements-dev.txt  # optional: adds pgserver for local DB tests

# Apply migrations (never run alembic revision --autogenerate for setup)
alembic upgrade head

# Create the single owner account (password prompted interactively, min 8 chars)
python -m scripts.create_admin owner@example.com "Platform Owner"
#pass = 12345678

# Start API (single worker)
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
Health probes: `http://127.0.0.1:8000/live`, `/ready`, `/health`. API docs (dev only): `http://127.0.0.1:8000/docs`.

### 3. Frontend Setup
```powershell
cd frontend
npm ci
npm run dev
```
Open `http://localhost:5173`. Vite proxies `/api` to `http://localhost:8000`.

### 4. Production Build & Tests
```powershell
# Secret scan + syntax check + tests
python scripts/check_secrets.py
python -m compileall -q app legacy_ai migrations scripts tests
python -m pytest -q

# Frontend lint & build
cd frontend
npm run lint
npm run build
```

## Docker Compose Deployment (Recommended)

```bash
cp .env.example .env
# Set APPLICATION__ENVIRONMENT=production, strong secrets, real DATABASE__PASSWORD,
# real LLM__API_KEY, and real SECURITY__ALLOWED_ORIGINS (never "*" in production).
docker compose up -d --build
docker compose exec backend alembic current
docker compose exec backend python -m scripts.create_admin owner@yourdomain.com "Platform Owner"
```

See [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) for hosting comparisons, persistent storage decisions, TLS reverse proxy notes, and troubleshooting.

## Key Environment Variables

| Variable | Description | Default |
|---|---|---|
| `APPLICATION__ENVIRONMENT` | `development` \| `staging` \| `production` | `development` |
| `SECURITY__SECRET_KEY` | Random secret (≥ 32 chars; placeholder refused in prod) | required |
| `SECURITY__ALLOW_PUBLIC_REGISTRATION` | Must remain `false` in single-owner mode | `false` |
| `SECURITY__TRUSTED_PROXY_COUNT` | Reverse proxies appending `X-Forwarded-For` (`0` direct, `1` bundled nginx) | `0` |
| `SECURITY__ALLOWED_ORIGINS` | JSON array of CORS origins (`"*"` refused in prod) | localhost Vite |
| `DATABASE__HOST` / `PORT` / `NAME` / `USER` / `PASSWORD` | PostgreSQL connection (credentials are URL-encoded safely) | required password |
| `LLM__API_KEY` / `LLM__MODEL` | Groq API key and model | `llama-3.3-70b-versatile` |
| `STORAGE__BACKEND` | `local` (default) or `minio` (`aws_s3`/`cloudflare_r2` disabled) | `local` |
| `STORAGE__LOCAL_STORAGE_PATH` | Persistent directory for uploaded videos | `./storage` |
| `PIPELINE__FAISS_INDEX_DIR` | Persistent directory for FAISS index & metadata | `./data/faiss_index` |
| `PIPELINE__WHISPER_MODEL_SIZE` | Whisper checkpoint (`tiny`, `base`, `small`, ...) | `base` |
| `PIPELINE__WHISPER_LANGUAGE` | Empty for auto-detect, or ISO code (e.g. `en`, `hi`) | auto-detect |
| `PIPELINE__WHISPER_TASK` | `transcribe` (preserve language) or `translate` (to English) | `transcribe` |
| `VITE_API_URL` (frontend build arg) | Empty for same-origin nginx proxy, or backend origin for split hosting | `""` |

## Security Notes

- Never commit `.env`, API keys, uploaded videos, or FAISS index files. Run `python scripts/check_secrets.py` before pushing.
- In production (`APPLICATION__ENVIRONMENT=production`), startup refuses placeholder secrets, wildcard CORS, disabled rate limiting, debug mode, or open public registration.
- Rate limiting and background pipeline tracking are **in-process** — keep Uvicorn at **1 worker** (`scripts/docker-entrypoint.sh`).
- Public registration is disabled; all management routes enforce `require_owner` (`role == "admin"`).
- Legacy deprecated routers (`/api/v1/courses`, `/api/v1/reviews`) and day-based quiz/flashcard endpoints remain mounted for compatibility and are authenticated.

## Documentation

- [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) — Hosting architecture, persistent storage, deployment steps
- [PROJECT_HANDOFF.md](PROJECT_HANDOFF.md) — Architecture, sprint changes, manual release steps
- [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) — Honest feature-by-feature status
- [TEST_REPORT.md](TEST_REPORT.md) — Verified PASS / FAIL / BLOCKED / NOT RUN results
- [docs/README_CONFIGURATION.md](docs/README_CONFIGURATION.md) — Configuration system details
