# STAGE 7 — INTERIM WORK-DONE REPORT (partially complete)

**Status: Stage 7 is NOT finished.** This ZIP is a checkpoint requested by the owner
before the remaining work. Everything listed under "Done" was executed and verified as
stated; everything under "Not done" has not been started or completed. Nothing here claims
a deployment: no Docker image was built, no container was started, and no browser was used.

Base: the Stage 6 deliverable (`ZZZ_EDUNOTE_stage6.zip`), extracted fresh and audited.

---------------------------------------------------------------------------------------

## 1. Headline results

| Check | Result | How it was run |
|---|---|---|
| Backend test suite | **163 passed, 0 failed** (was 102 at Stage 6; +61 new) | `python -m pytest tests` (PostgreSQL 16 via `pgserver`) |
| Same tests, CI-style external PostgreSQL | **146 passed** (`tests/study` + `tests/stage7`) | `TEST_PG_ADMIN_URL=... pytest tests/study tests/stage7` against a TCP server |
| Test-order independence | passed in default and reversed directory order | fixed a real `conftest` import collision found by this run |
| Tests when PostgreSQL is unavailable | DB tests **skip** (never fake-pass) | verified at Stage 6 |
| Frontend lint (ESLint, `--max-warnings 0`) | **pass** | `npx eslint . --ext js,jsx` (the repo had *no* ESLint config before; one was added) |
| Frontend production build | **pass** | `npx vite build` |
| Secret scan | **pass** | `python scripts/check_secrets.py` |
| Compose / CI YAML syntax | parses | `yaml.safe_load` only — **not** `docker compose config`, **not** run on GitHub |
| Docker images, `docker compose up` | **NOT TESTED** (no Docker in the sandbox) | — |
| Real Whisper / embedding model / real LLM | **NOT RUN** | torch/whisper not installed; no paid calls were made |
| Browser / end-to-end journeys | **NOT RUN** | no browser tooling |

---------------------------------------------------------------------------------------

## 2. Defects found by auditing the Stage 6 code (and fixed)

| # | Severity | Defect | Evidence | Status |
|---|---|---|---|---|
| 1 | **High (data exposure)** | RAG source filter used a *substring* test, so a visitor allowed `video_1` also matched `chunks/video_10.json`. Unpublished video 10's transcript could be retrieved by chat/search for published video 1. | Reproduced against the **original** function: `_source_matches(video 10 chunk, allowed={1}) → True` | **Fixed** (exact id/stem match) + regression tests |
| 2 | **High (abuse)** | Rate limiting trusted the *first* `X-Forwarded-For` entry, which a client controls. A rotating fake header bypassed **every** limit, including login brute-force protection. | code reading + test | **Fixed**: `SECURITY__TRUSTED_PROXY_COUNT` (default 0 = ignore header; compose sets 1 and uses the proxy-appended address) + tests |
| 3 | Medium | Relevance score `1/(1+d²)` made the low-relevance threshold nearly unreachable, so the "I couldn't find that in the video" fallback rarely triggered. | analysis; test shows an unrelated question now scores < 0.25 | **Fixed**: true cosine similarity from the stored vector |
| 4 | Medium | No timeout on the LLM client; any provider error failed the whole request and leaked internal exception text to visitors. | code reading | **Fixed**: timeout/retries from settings; on provider failure the visitor gets the best transcript excerpt; public 5xx messages are generic |
| 5 | Medium | Owner-only YouTube import accepted any URL (SSRF surface) and ran a blocking download inside an async route. | code reading | **Fixed**: https YouTube hosts only; download runs in a worker thread |
| 6 | Medium | Expensive owner actions (upload, YouTube import, retry, summary, quiz/flashcard generation) had no rate limit. | route audit | **Fixed**: generous owner limit (30/min); normal owner calls unaffected (tested) |
| 7 | Medium | Nothing stopped `APPLICATION__ENVIRONMENT=production` starting with placeholder secrets, `*` CORS, disabled rate limiting or open registration. | code reading | **Fixed**: startup validation that lists every problem |
| 8 | Medium | `npm run lint` existed but there was **no ESLint config** — lint could never have passed in CI (and CI never ran it). | file listing | **Fixed**; code was already clean except one unused import in dead code |
| 9 | Low | Docker: Postgres, Redis and the raw API were published on all host interfaces; Redis is unused by the app; no `.dockerignore` (frontend `COPY . .` could copy `node_modules`/`.env`); model caches not persisted. | compose/Dockerfile review | **Fixed** in files (not built/run) |
| 10 | Low | Legacy prompts told the model it was a *web development* tutor and forced exactly 20 quiz questions / code cards for any video. | read the prompts | **Fixed**: subject-neutral, transcript-only, same language as the video, up to 20 questions |
| 11 | Low | Dead UI/LMS leftovers: 24 unreachable frontend files; dead `admin.api.js` called `/admin/*` endpoints that **do not exist**. | import-graph analysis | **Removed** (frontend only) |

---------------------------------------------------------------------------------------

## 3. What was implemented

### Retrieval, grounding and search (backend)
* Exact source filtering; cosine relevance; `video_id`/`title` on every retrieved chunk (per-video attribution).
* Grounding rules in the prompt (only excerpt timestamps, name the video when several, label general background separately).
* **Citation check**: timestamps the model writes as `[mm:ss]` that fall outside every retrieved chunk are returned as `unverified_timestamps`; `answer_mode` is `generated | excerpt | no_context`. Chat responses and the stream's final event carry both.
* **Global knowledge search**: `GET /api/v1/public/search?q=&folder_id=&limit=` — titles, descriptions and transcript passages of **published** videos only, grouped per video with excerpt, timestamp and folder. Reuses the existing FAISS index and allow-list (no second vector store, no LLM call, rate limited 30/min). Falls back to title/description matches if the index is unavailable.
* Cross-video retrieval: the service already supported library-wide chat (`video_id` omitted); chunks now carry their video, so citations stay attributable.

### Security / configuration
Items 2, 4, 5, 6, 7 above, plus: upload temp dir `0700`; `.env.example` extended (placeholders only); `scripts/check_secrets.py`.

### Frontend (existing identity preserved, no new libraries)
* Home: "Turn videos into searchable knowledge" hero with working search, plain-language feature copy.
* Explore: debounced search (was one request per keystroke), new **Knowledge search** results with excerpt + timestamp links, aria labels, pressed states.
* `/learn/video/:id?t=SECONDS` timestamp deep links (used by search results); autoplay-blocked state handled correctly.
* Chat: shows when the tutor was unavailable (excerpt shown) and when a cited timestamp could not be verified; per-source video titles on citation chips.
* Cleanup: 24 dead files removed, `student/` folders renamed (`components/workspace`, `pages/public/VideoPlayerPage.jsx`), package renamed `edunotes-frontend`.

### Deployment files (written, **not exercised**)
`docker-compose.yml` (only nginx published; Redis removed; model-cache volume; `SECURITY__TRUSTED_PROXY_COUNT=1`), `docker-compose.dev.yml` (loopback-only DB/API ports), `Dockerfile.backend` + `scripts/docker-entrypoint.sh` (migrations optional via `RUN_MIGRATIONS_ON_START`), `.dockerignore` ×2, hardened `frontend/nginx.conf`, new `.github/workflows/ci.yml` (compile, secret scan, migration up/down/up, pytest on a Postgres service, ESLint, build, compose validation, image builds, informational dependency audit; **no deploy workflow**).

### Tests added (61) — `tests/stage7/`
retrieval hardening (14), RAG evaluation set + metrics (7), global search service/endpoint (10), security hardening (28), owner dashboard accuracy (2). RAG evaluation is repeatable and offline (`tests/stage7/data/rag_eval_set.json`, hash embedder + real FAISS + mocked LLM): precision@1 = 1.00, unsupported-question refusal = 1.00, unpublished leaks = 0. **These numbers test the pipeline logic, not the quality of a real embedding model.**

---------------------------------------------------------------------------------------

## 4. Feature verification table (Part 2.2)

| Feature | Verification actually performed | Status |
|---|---|---|
| Single-owner auth, registration disabled | static route audit of the live app (all management routes require owner) + API tests with fake user service | PARTIALLY VERIFIED (not against a real user table in this stage) |
| Folders, video upload validation | code review (extension allow-list, magic bytes, streaming size limit, uuid storage keys); API tests with fakes | CODE PRESENT, validation reviewed; real upload NOT RUN |
| Processing (transcribe → chunks → embeddings) | not executed (no Whisper/torch) | CODE PRESENT, NOT RUNTIME VERIFIED |
| Summary / chapters | untouched; no run | CODE PRESENT, NOT RUNTIME VERIFIED |
| Public library / published-only access | API tests (fake video service) + search tests on real PostgreSQL | VERIFIED WORKING (API level) |
| Transcript / player / timestamp navigation | frontend build + lint only | CODE PRESENT, NOT RUNTIME VERIFIED in a browser |
| RAG retrieval, filtering, citations | real FAISS + deterministic embedder + mocked LLM | VERIFIED (logic); real model NOT RUN |
| Quiz & flashcards (per video) | Stage 6 + this stage's regression runs on real PostgreSQL, mocked LLM | VERIFIED WORKING (with mocked AI) |
| Owner dashboard statistics | count logic tested on real PostgreSQL | VERIFIED (backend); UI not viewed |
| Global knowledge search | service + endpoint tests, real PostgreSQL + FAISS | VERIFIED (backend); UI built, not viewed |

---------------------------------------------------------------------------------------

## 5. NOT done yet (remaining Stage 7 work)

Required documents not yet written: `README.md` rewrite (still describes the old "Video RAG platform"), `ARCHITECTURE.md`, `SECURITY_AUDIT.md`, `DEPLOYMENT_GUIDE.md`; `PROJECT_HANDOFF.md`, `IMPLEMENTATION_STATUS.md`, `STAGE_CHANGELOG.md`, `TEST_REPORT.md` still describe **Stage 6** (they are accurate for Stage 6, not updated for Stage 7).

Engineering/product not done:
* Video workspace polish, mobile/tablet/keyboard/contrast review, owner-dashboard UI review, upload/retry flows reviewed in a browser.
* Unused-import / duplicate-code / N+1 review (`pyflakes` not yet run); `RetrievalService` loads all published videos per query (fine for a personal library, to revisit at scale).
* Frontend library-wide "ask across all videos" mode (backend supports it; no UI).
* End-to-end owner and visitor journeys (BLOCKED here: no Whisper/torch, no browser, no Docker, no LLM credentials) — exact local commands still to be written.
* Docker image builds, `docker compose up`, persistence-across-restart check, GitHub Actions run.
* Real-model tuning of `PIPELINE__LOW_RELEVANCE_THRESHOLD` (0.25). The score is now cosine similarity, so the threshold is meaningful, but it has **not** been validated with the production embedding model.

### Feature prioritisation (Part 6) — decisions so far
| Feature | Decision |
|---|---|
| Global knowledge search | **Implemented** |
| Cross-video discovery | **Implemented in search** (one best passages per video, attributed); library-wide chat UI: implement after deployment |
| Topic tags | Implement after deployment (needs a migration + owner UI; folders stay for organisation) |
| Bookmarks / notes | Implement after deployment as **browser-local** (localStorage) per visitor — no accounts, no shared global notes |
| Persistent visitor progress, reminders | Future enhancement — needs a proper visitor identity design |
| Shared/global notes or progress for anonymous users | Not recommended (privacy / integrity) |

---------------------------------------------------------------------------------------

## 6. Things to be aware of when running this checkpoint

1. **Behind a reverse proxy set `SECURITY__TRUSTED_PROXY_COUNT`** (compose does). If you leave it at 0 behind nginx, all visitors share one rate-limit bucket.
2. With `APPLICATION__ENVIRONMENT=production` the app now **refuses to start** with placeholder secrets, `"*"` CORS, rate limiting off or public registration on — by design; fix the `.env`.
3. Relevance scores in chat responses changed meaning (now cosine similarity). With a real model more off-topic questions will correctly get the "couldn't find it" answer; if answers feel too strict, lower `PIPELINE__LOW_RELEVANCE_THRESHOLD`.
4. Public 5xx responses on `/public/*` and `/chat*` no longer include internal error text (the `request_id` in the body maps to the server log).
5. Legacy routes `/courses/*` and `/reviews/*` are kept for compatibility and marked *deprecated* in the OpenAPI docs; no database tables or data were touched and **no new migration** was added in Stage 7 (head is still `0004_video_study_materials`).
6. The CI workflow has never run on GitHub.

---------------------------------------------------------------------------------------

## 7. Exact file changes since Stage 6

**Created:** `.dockerignore`, `docker-compose.dev.yml`, `frontend/.dockerignore`, `frontend/.eslintrc.cjs`,
`app/api/v1/owner.py` (renamed from `admin.py`), `app/schemas/search.py`, `scripts/check_secrets.py`,
`scripts/docker-entrypoint.sh`, `frontend/src/api/search.api.js`,
`frontend/src/components/workspace/` (renamed from `components/student/`, plus new `KnowledgeResults.jsx`),
`frontend/src/pages/public/VideoPlayerPage.jsx` (moved from `pages/student/VideoPlayer.jsx`),
`tests/stage7/` (`conftest.py`, `rag_support.py`, `data/rag_eval_set.json`, `test_retrieval_hardening.py`,
`test_rag_eval.py`, `test_library_search.py`, `test_security_hardening.py`, `test_owner_dashboard.py`).

**Modified:** `.env.example`, `.github/workflows/ci.yml`, `Dockerfile.backend`, `docker-compose.yml`,
`app/api/errors.py`, `app/api/rate_limit.py`, `app/api/router.py`, `app/api/v1/{flashcards,public,quizzes,retrieval,transcripts,upload,videos}.py`,
`app/config/settings.py`, `app/gateways/{retrieval,types}.py`, `app/schemas/chat.py`, `app/services/retrieval_service.py`,
`legacy_ai/{flashcard_generator,quiz_generator,retrieval}.py` (prompts), `frontend/nginx.conf`, `frontend/package.json`,
`frontend/package-lock.json` (name only), frontend `layouts/PublicLayout.jsx`, `pages/owner/{OwnerFolders,OwnerVideos}.jsx`,
`pages/public/{ExplorePage,FolderViewPage,HomePage}.jsx`, `routes/AppRouter.jsx`, `utils/utils.js`, workspace components
(`AIChatDock`, `ChatMessage`, `VideoPlayerLayout`, `VideoSection`, `SearchBar`), `tests/study/*` (unique import name for shared fixtures).

**Deleted (all unreachable, frontend only; no backend file or table removed):**
`frontend/src/api/{admin,flashcards,quiz}.api.js`, `components/layout/RoleRoute.jsx` (unused duplicate),
`components/student/{AIInsights,ActivityTimeline,FilterPills,ProgressRing,RecentVideos,RecommendationRow,StatsGrid,StreakWidget}.jsx`,
`pages/admin/*` (3), `pages/teacher/*` (4), `pages/student/{Flashcards,QuizPage,StudentDashboard,VideoList}.jsx`, `pages/auth/Register.jsx`.

Backend legacy modules classified (nothing deleted): `courses.py`, `reviews.py` → DEPRECATE (kept, marked deprecated);
`quizzes.py` day-based routes, `flashcards.py` day routes, `users.py` register/progress → KEEP AS LEGACY COMPATIBILITY;
`owner.py` (was `admin.py`) → KEEP (it is the owner dashboard); `legacy_ai/*` → KEEP (used by the pipelines).

## 8. Commands to reproduce the verification locally

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest                                   # expect 163 passed
python -m pytest tests/stage7 -s                   # prints the RAG evaluation metrics line
python scripts/check_secrets.py                    # expect: no committed secrets found
cd frontend && npm ci && npm run lint && npm run build
```
