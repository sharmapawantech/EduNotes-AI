# PROJECT_HANDOFF — EduNotes AI (state after Stage 6)

Note: the uploaded project did not contain a `PROJECT_HANDOFF.md`; this file
is new. Stage 6 = per-video quizzes and flashcards, end to end.

## 1. How study material works now

```
upload → transcription → chunks/video_{id}.json → embeddings/FAISS → summary/chapters
       → StudyMaterialService (quiz, then flashcards; each independent)
       → COMPLETED  (video is "ready" even if a study-material step failed)
```

* **Identity:** the EduNotes `videos` table owns video identity. The per-video
  transcript is `legacy_ai/chunks/video_{id}.json` (exact file name, never a
  prefix/LIKE match). A file that declares a different `video_id` is refused.
* **Quiz storage:** `quizzes.video_id = <id>`, `quizzes.day = -<id>` (legacy
  days are ≥ 1 → no collision). Partial unique index `uq_quizzes_video_id`.
* **Flashcard storage:** `flashcards.video_id = <id>`,
  `chunk_source = 'chunks/video_<id>.json'`.
* **Status for the owner:** `videos.quiz_status`, `videos.flashcards_status`
  (`ready` | `failed` | NULL never attempted), `videos.study_materials_error`.
* **Generation rules:** AI runs first, DB write second (single transaction +
  per-video advisory lock). `force=False` (pipeline default) reuses existing
  material; `force=True` replaces only that video's material; any failure keeps
  the previous material.
* **Public API** (`/api/v1/public/videos/{id}/…`): `flashcards`, `quiz`
  (no answer key), `quiz/submit` (server grading; unknown/duplicate/foreign
  question ids → 422; rate limited; attempts stored under the verified
  visitor-session hash). Unpublished videos → 404.
* **Owner API:** `POST /api/v1/videos/{id}/study-materials`
  body `{"force": bool, "quiz": bool, "flashcards": bool}` → per-kind
  `{status, reused, count, error}`. `GET /quizzes/{video_id}` and
  `GET /flashcards/{video_id}` are read-only, video-scoped.

## 2. Code map (Stage 6 additions)

| Layer | File |
|-------|------|
| Legacy helpers (additive) | `legacy_ai/quiz_generator.py`, `legacy_ai/flashcard_generator.py` (sections "EduNotes per-video path") |
| Gateways | `app/gateways/quiz.py`, `app/gateways/flashcards.py`, `app/gateways/types.py` |
| Services | `app/services/study_material_service.py` (new, registered as `study_material`), `quiz_service.py`, `flashcard_service.py`, `video_service.py` (delete cleanup), `quiz_grading.py` (new, pure) |
| Persistence for public reads | `app/repositories/study_material_repository.py` (new; every query scoped by `video_id`) |
| Pipeline | `app/pipelines/implementations/video_pipeline.py` |
| API | `app/api/v1/public.py`, `quizzes.py`, `flashcards.py`, `videos.py`, `app/api/dependencies.py` |
| Schema | `app/database/models/video.py`, `app/schemas/video.py`, `app/schemas/quiz.py`, `migrations/versions/0004_video_study_materials.py` |
| Frontend | `StudyPanels.jsx`, `OwnerVideos.jsx`, `api/videos.api.js` |
| Tests | `tests/study/*` (+ `requirements-dev.txt`) |

## 3. Database migration

Additive revision `0004_video_study_materials` (down: `0003_single_owner_platform`):
adds 3 nullable columns to `videos`, creates `uq_quizzes_video_id` (skipped
with a printed warning if duplicate `video_id`s already exist — nothing is
deleted), and links `flashcards` rows whose `chunk_source` is exactly
`chunks/video_<id>.json` and `video_id IS NULL` to that video when it exists.
Legacy day-folder cards/quizzes are untouched. `downgrade` removes only what
0004 added.

```bash
# back up first
pg_dump -Fc -h <host> -U <user> <db> > edunotes_before_stage6.dump

alembic current            # expect 0003_single_owner_platform
alembic upgrade head       # -> 0004_video_study_materials
alembic current            # expect 0004_video_study_materials (head)

# rollback if needed (keeps all quiz/flashcard rows)
alembic downgrade 0003_single_owner_platform
```
Docker: `docker compose exec backend alembic upgrade head` (service name as in
your `docker-compose.yml`). Already-processed videos have no study material:
generate it from the owner library (book-check icon) or
`POST /api/v1/videos/{id}/study-materials`.

## 4. Running the tests

```bash
pip install -r requirements.txt -r requirements-dev.txt   # dev file adds `pgserver`
python -m pytest                       # everything (102 tests)
python -m pytest tests/study           # Stage 6 tests only (85)
python -m pytest tests/study/test_video_selection.py   # no database needed
```
DB tests use a throw-away PostgreSQL started by `pgserver`; to use your own
server set `TEST_PG_ADMIN_URL=postgresql+psycopg2://user:pass@host:5432/postgres`
(the user needs `CREATEDB`). Without either, those tests are **skipped**.
No test calls Groq. `sentence-transformers` is not required for the tests
(a stub is used only if it is not installed).

Frontend: `cd frontend && npm ci && npm run build`.

## 5. Things to know / gotchas

* Quiz prompt wording ("web development") and the flashcard 6000-character
  transcript window come from the legacy algorithm and were left unchanged.
* Forced quiz regeneration deletes old visitor attempts for that quiz (cascade).
* `pytest 8.2.0` + `pytest-asyncio 0.23.0` (pinned) cannot run async *generator*
  fixtures; new fixtures are synchronous for that reason. Bumping
  `pytest-asyncio` to ≥ 0.23.7 would lift it.
* The legacy CLIs (`python legacy_ai/flashcard_generator.py`) still process
  root-level `video_N.json` files as video-less cards if run with no filter;
  the per-video path adopts those rows instead of duplicating them.

## 6. Files

**Created (16):**
`app/repositories/study_material_repository.py`, `app/services/study_material_service.py`,
`app/services/quiz_grading.py`, `migrations/versions/0004_video_study_materials.py`,
`requirements-dev.txt`, `PROJECT_HANDOFF.md`, `IMPLEMENTATION_STATUS.md`,
`STAGE_CHANGELOG.md`, `TEST_REPORT.md`, and `tests/study/`:
`conftest.py`, `test_video_selection.py`, `test_study_persistence_pg.py`,
`test_study_gateways.py`, `test_study_service_and_pipeline.py`,
`test_public_study_api.py`, `test_migration_0004.py`.

**Modified (23):**
`app/api/dependencies.py`, `app/api/v1/flashcards.py`, `app/api/v1/public.py`,
`app/api/v1/quizzes.py`, `app/api/v1/videos.py`, `app/database/models/video.py`,
`app/gateways/flashcards.py`, `app/gateways/quiz.py`, `app/gateways/types.py`,
`app/pipelines/implementations/video_pipeline.py`, `app/schemas/quiz.py`,
`app/schemas/video.py`, `app/services/__init__.py`, `app/services/factory.py`,
`app/services/flashcard_service.py`, `app/services/quiz_service.py`,
`app/services/registry.py`, `app/services/video_service.py`,
`frontend/src/api/videos.api.js`, `frontend/src/components/student/StudyPanels.jsx`,
`frontend/src/pages/owner/OwnerVideos.jsx`, `legacy_ai/flashcard_generator.py`,
`legacy_ai/quiz_generator.py`.

**Deleted:** no source files. Only build artefacts that were inside the
uploaded ZIP were left out of the new ZIP (`__pycache__/`, `.pytest_cache/`).
Removed code: `VideoPipeline._get_video_metadata` (it encoded the broken
`day = video_id` scheme).
