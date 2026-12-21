# DEPLOYMENT_GUIDE — EduNotes AI

## 1. Current Deployment Status

**Status: Not deployed yet (blocked on hosting account, domain/TLS, persistent disk, and live `LLM__API_KEY`).**
No fake URL is listed here. Complete the steps below on your chosen host to publish the live demo.

## 2. Hosting Requirements (Non-Negotiable)

EduNotes AI is a **stateful, single-instance** application in this release:
- **PostgreSQL 16+** database.
- **Persistent filesystem storage** for three directories:
  1. `/app/storage` — uploaded video files (`STORAGE__LOCAL_STORAGE_PATH`)
  2. `/app/data/faiss_index` — FAISS vector index & `metadata.json` (`PIPELINE__FAISS_INDEX_DIR`)
  3. `/app/legacy_ai/chunks` — per-video timestamped transcript JSON files
  4. `/app/data/cache` — cached Whisper and `sentence-transformers` model weights (avoids re-downloading on restart)
- **Single backend worker** (`uvicorn app.main:app --host 0.0.0.0 --port 8000`) — rate limiting and background task tracking are in-process.
- **CPU / RAM:** Whisper + PyTorch + SentenceTransformers require **at least 2 GB RAM** (4 GB recommended for `base`/`small` Whisper models).
- **ffmpeg** installed in the backend container (already included in `Dockerfile.backend`).

### Storage Backend Decision
| Backend | Status in This Release | Recommendation |
|---|---|---|
| `local` | **Fully implemented and tested** | **Use this** mounted on a persistent disk / Docker volume. |
| `minio` | Implemented (duplicate stub overrides fixed in this sprint); **not runtime-tested against live MinIO** | Optional if you run self-hosted MinIO. |
| `aws_s3` | Unimplemented skeleton (`NotImplementedError`) — **rejected at startup** | Do NOT configure. |
| `cloudflare_r2` | Unimplemented skeleton (`NotImplementedError`) — **rejected at startup** | Do NOT configure. |

## 3. Recommended Hosting Architecture

| Option | Compatibility | Persistent Disk | Background Jobs | Setup Effort | Cost / Notes |
|---|---|---|---|---|---|
| **1. Single VPS + Docker Compose (Recommended)** (Hetzner / DigitalOcean / Linode / EC2 + Caddy/Nginx TLS) | Full (`docker-compose.yml` works as-is) | Native Docker volumes on SSD | Runs reliably in long-lived container | Low (10–15 min) | ~$6–24/mo (4 GB RAM recommended); zero ephemeral-disk risk |
| **2. Railway / Render (Paid tier w/ persistent volume)** | Good (backend Docker + managed Postgres + mounted volume) | Requires paid persistent disk mounted at `/app/storage`, `/app/data`, `/app/legacy_ai/chunks` | Works on single-replica service | Medium (must adjust volume paths & `VITE_API_URL`) | Free tiers do **not** provide durable video storage or enough RAM for Whisper |
| **3. Vercel / Netlify (Frontend) + Ephemeral Free API** | **Not recommended** | **No** (videos, chunks, and FAISS vanish on restart) |Fragile / killed mid-transcription | High | Do not use for a real upload demo |

**Selected architecture:** Single Linux VPS (4 GB RAM, 40+ GB SSD) running the bundled `docker-compose.yml` behind a TLS reverse proxy (Caddy or host Nginx + Let's Encrypt).

## 4. Step-by-Step VPS Deployment (Docker Compose)

### 4.1 Provision the Server
1. Ubuntu 22.04/24.04 VPS with **4 GB+ RAM**, **40 GB+ SSD**, Docker Engine + Docker Compose plugin.
2. Point your DNS `A` record (e.g. `edunotes.yourdomain.com`) at the server IP.
3. Open ports `80` and `443` (keep `5432` and `8000` closed — Compose does not publish them).

### 4.2 Clone & Configure Environment
```bash
git clone <YOUR_GITHUB_REPO_URL> edunotes
cd edunotes
cp .env.example .env
```
Edit `.env` with real values:
```env
APPLICATION__ENVIRONMENT=production
APPLICATION__DEBUG=false

# Generate: python3 -c "import secrets; print(secrets.token_urlsafe(48))"
SECURITY__SECRET_KEY=<64-char-random-secret>
SECURITY__ALLOW_PUBLIC_REGISTRATION=false
SECURITY__RATE_LIMIT_ENABLED=true
SECURITY__TRUSTED_PROXY_COUNT=1
SECURITY__ALLOWED_ORIGINS=["https://edunotes.yourdomain.com"]

DATABASE__NAME=edunotes
DATABASE__USER=postgres
DATABASE__PASSWORD=<strong-random-password>

LLM__PROVIDER=groq
LLM__API_KEY=<your-groq-api-key>
LLM__MODEL=llama-3.3-70b-versatile

STORAGE__BACKEND=local
STORAGE__LOCAL_STORAGE_PATH=/app/storage

PIPELINE__FAISS_INDEX_DIR=/app/data/faiss_index
PIPELINE__WHISPER_MODEL_SIZE=base
PIPELINE__WHISPER_LANGUAGE=
PIPELINE__WHISPER_TASK=transcribe

HTTP_PORT=8080
RUN_MIGRATIONS_ON_START=true
```
> **Note on HTTPS & cookies:** When `APPLICATION__ENVIRONMENT=production`, visitor session cookies are marked `Secure`. Serve the app over **HTTPS** (otherwise non-localhost browsers will drop the session cookie). Put Caddy or host Nginx on ports `80`/`443` terminating TLS and proxying to `http://127.0.0.1:8080` (with `SECURITY__TRUSTED_PROXY_COUNT=2` if both host Caddy and bundled nginx append `X-Forwarded-For`).

### 4.3 Build, Start & Initialize Owner Account
```bash
docker compose up -d --build
docker compose ps
docker compose exec backend alembic current
# Expected: 0004_video_study_materials (head)

docker compose exec backend python -m scripts.create_admin owner@yourdomain.com "Platform Owner"
```

### 4.4 Post-Deploy Verification Checklist
1. `curl -fsS https://edunotes.yourdomain.com/live` → `{"status":"alive"}`
2. `curl -fsS https://edunotes.yourdomain.com/ready` → check database and services are healthy (retrieval may show `degraded` until the first video is indexed).
3. Open `https://edunotes.yourdomain.com/` → public homepage loads with no console errors.
4. Sign in at `/login` with the owner account.
5. Create a folder → upload a short MP4 (15–60s) → wait for `completed` status.
6. Verify transcript timestamps match real audio, summary/chapters populated, quiz & flashcards generated.
7. Publish the video → open `/explore` in an incognito browser → verify playback, transcript seek, AI question with timestamp citation, flashcards, and quiz submission.
8. Verify unpublished drafts return `404` in incognito.
9. Run `docker compose restart backend` → verify videos, transcripts, and AI search still work (confirms persistent volumes).

## 5. Known Production Caveats
- **In-process rate limiter & pipeline tracker:** Do not scale `backend` above 1 replica or 1 Uvicorn worker without replacing both with shared infrastructure (e.g., Redis/Celery).
- **In-flight jobs on restart:** Processing uses an in-process task in this single-instance release. A restart interrupts the task; startup recovery marks any video left in `processing` as `failed` with a retry message. Re-trigger it from `/owner/videos` using Retry. Keep one Uvicorn worker and one backend replica.
- **Same-origin vs split hosting:** In Docker Compose, `frontend/nginx.conf` proxies `/api/` to `backend:8000` so `VITE_API_URL` stays empty. If hosting the frontend on a separate domain, rebuild with `VITE_API_URL=https://api.yourdomain.com` and set `SECURITY__ALLOWED_ORIGINS` accordingly.
- **CORS/CSRF/Backups:** Schedule daily `pg_dump` backups plus snapshots of the `video_storage`, `faiss_data`, and `legacy_chunks` Docker volumes.
