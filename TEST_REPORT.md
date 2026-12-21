# TEST_REPORT — Stage 6

Everything below was actually executed in the build sandbox (Python 3.12.3,
pytest 8.2.0, pytest-asyncio 0.23.0, SQLAlchemy 2.0.30, FastAPI 0.110.0,
PostgreSQL 16.2 started with `pgserver`).

## Result

| Run | Outcome |
|-----|---------|
| Full suite (`python -m pytest`) | **102 passed**, 0 failed |
| Same suite with PostgreSQL unavailable (`pgserver` import blocked) | 29 passed, **73 skipped** (DB tests skip, never fake-pass) |
| Baseline before any change | 17 passed |
| Frontend `vite build` (temp copy, `npm ci`) | succeeded |
| Real `alembic upgrade head` → `downgrade 0003…` → `upgrade head` (project `env.py`, TCP PostgreSQL 16) | all succeeded; head = `0004_video_study_materials` |

## New tests (85) — `tests/study/`

| File | Tests | Covers |
|------|------:|--------|
| `test_video_selection.py` | 12 | video 1/2 select only their own chunks; root-level `video_N.json`; video 1 never matches 10/11/100; file declaring another video id rejected; unreadable file; sampling covers start→end of long transcripts; negative day key; **documents why the old day helpers could not see EduNotes files**; day-folder behaviour preserved |
| `test_study_persistence_pg.py` | 16 | quiz linked to `video_id` with day `-id`; idempotent save; replace; rollback on failure keeps old quiz; legacy Day-N quiz untouched by video operations (incl. legacy delete); DB-level one-quiz-per-video; cards stored with `video_id` + progress; idempotent; regeneration replaces without duplicates and leaves videos 2 and 10 untouched; progress only reset for replaced cards; rollback keeps old cards; legacy day cards preserved; orphan adoption; FK to `videos`; cascade on video delete |
| `test_study_gateways.py` | 15 | generate quiz / cards for a new video; prompt contains only that video's transcript (1 vs 2 vs 10); reuse makes **no** AI call; force replaces in place; legacy quiz preserved; AI failure / bad JSON surfaces the real reason and writes nothing; failed forced regeneration keeps old data; input validation (both/neither of day & video_id, unknown video, missing transcript); read-only fetch does not generate; legacy day validation unchanged |
| `test_study_service_and_pipeline.py` | 15 | status recorded on the video; quiz failure stored + logged while flashcards still succeed (and vice-versa); video status/summary untouched by failures; retry clears the error and regenerates only what was requested; other kind's error preserved; repeat runs no duplicates / no extra AI calls; force replaces only this video; unknown video / empty request; missing transcript is a recorded failure; **pipeline** invokes quiz + flashcard generation per video id with `force=False`; failures do not corrupt the video; service crash tolerated; end-to-end pipeline run + retry with no duplicates; end-to-end AI failure reported truthfully |
| `test_public_study_api.py` | 23 | public flashcards only that video's (1 vs 10/11 leak); legacy/orphan cards ignored; empty states; public quiz by `video_id`, **answer key absent** before submit; legacy Day-N quiz never served for video N; server-side grading, case-insensitive options, partial submission denominator, results for all questions; unknown / foreign-video / duplicate / bad-option / empty submissions rejected and not stored; no quiz → 404; retake; **unpublished video → 404** on GET flashcards, GET quiz, POST submit (and live publish/unpublish); **visitor isolation** (separate session hashes, forged token gets a new session, raw tokens never stored); **rate limit** (3×200 then 429, throttled requests not stored); owner-only endpoints reject anonymous (401/403) and non-owner (403); owner generation endpoint returns per-kind outcomes |
| `test_migration_0004.py` | 4 | upgrade on a pre-Stage-6 DB with legacy data: nothing lost, exact-match backfill only; idempotent; duplicate `video_id` skips the index without deleting; downgrade removes only what 0004 added |

## Mutation check
Re-introducing the old `OR day = :vid` quiz fallback and the old
`chunk_source LIKE '%video_N%'` flashcard filter made
`test_public_quiz_does_not_mix_in_another_videos_or_a_legacy_day_quiz` and
`test_public_flashcards_are_only_that_videos` fail; restored, 23/23 pass.

## Bugs the tests themselves caught during development (all fixed)
* Quiz context sampling cut off the end of long transcripts (window sizes ignored separators).
* `FlashcardsGateway.generate_flashcards(video_id=…, day=…)` silently ignored `day`.
* Stored failure reasons were wrapped 3× (`[quiz] … failed: [quiz] …`) and, once unwrapped, lost the useful gateway message; now the deepest project-level message is stored.

## Not verified (be aware)
* **No real AI call was made.** Groq is replaced by `FakeGroq`; quality of generated questions/cards is untested.
* `sentence-transformers` / the embedding model, Whisper and a real FAISS index were not run (the gateways are put in the "initialized" state directly; a stub module is used only if `sentence_transformers` is not installed).
* The frontend was **built** but not exercised in a browser; no JS unit tests exist in the project.
* Windows-style paths were not exercised (`chunk_source` is written POSIX-style on purpose).
* The sandbox user was root, so file-permission behaviour in Docker was not exercised.

## Known limitations (legacy algorithm behaviour, intentionally not changed)
* The quiz system prompt still says "expert web development educator" and the user prompt "… Web Development Tutorial Content" — wording from the legacy generator.
* `generate_flashcards_ai` only reads the first 6000 characters of a transcript, so flashcards for very long videos cover the beginning (the quiz context, by contrast, is sampled across the whole video).
* The submit route's rate limit reuses `rate_limit_chat_per_minute` (per IP), as before.


---

## Final Release Sprint Addendum — 21 December 2026

This addendum records checks performed on the supplied `ZZZ EDUNOTE - Copy.zip`
after the Stage 7 historical test run above. It does **not** overwrite or
reinterpret the historical 163-test result.

### Checks executed in this audit workspace

| Check | Result | Evidence / limitation |
|---|---|---|
| ZIP integrity and hierarchy | PASS | Archive extracted successfully; 543 entries, 463 files and 80 directory entries observed. |
| Python compileall | PASS | `python -m compileall -q app legacy_ai migrations scripts tests` completed. |
| Secret scan | PASS | `python scripts/check_secrets.py` reported no committed secrets. |
| Pipeline progress helper | PASS | Direct check returned 0, 12.5, 25, 37.5, 50, 62.5, 75, 87.5 and 100 percent. |
| Production LLM key guardrail | PASS | Direct settings check rejected empty/placeholder active keys and accepted Ollama without a cloud key. |
| Full pytest collection | BLOCKED | The current audit environment is missing `faiss`; `tests/conftest.py` imports it before test collection. |
| Frontend lint/build | NOT RUN | `npm ci --no-audit --no-fund` was attempted but timed out; build/lint were not run. |
| Docker build / compose | NOT RUN | Docker daemon was not available in this audit workspace. |
| Live DB / video / AI end-to-end | NOT RUN | Requires PostgreSQL, FFmpeg, Whisper/model dependencies, FAISS, configured LLM credentials and a running application. |
| Public deployment | NOT RUN | No hosting account, DNS/TLS or deployment credentials were provided. |

### Source changes applied in this sprint

- `app/services/pipeline_service.py`: import and catch the real `PipelineError` class.
- `app/pipelines/execution.py`: add a bounded progress calculation; completed pipelines report 100%.
- `app/pipelines/manager.py`: use real pipeline progress, safely cancel concrete video execution, and clean up failed/cancelled pipeline initialization/execution.
- `app/pipelines/state_machine.py` and `app/pipelines/states.py`: align the state graph with the actual sequential quiz-then-flashcards execution.
- `app/pipelines/implementations/video_pipeline.py`: cancellation state persistence and transcript reuse before downloading the source video again.
- `app/config/settings.py`: reject empty/placeholder production LLM credentials for selected non-Ollama providers; allow Ollama fallback without a cloud key.
- `app/repositories/artifact_repository.py`: implement `delete_by_video`.
- `app/services/video_service.py`: close database units of work before long pipeline execution; prevent post-completion status overwrite; lock/deduplicate background tasks; avoid automatically reprocessing ready videos; recover interrupted processing records on startup; cancel and await tasks before delete/cancel/shutdown; delete artifact rows before video rows and clean storage after commit.
- `app/api/lifecycle.py`: mark interrupted in-process jobs failed/retryable during startup.
- `app/api/v1/users.py`: return uniform 401 responses for unknown email and incorrect password.
- `app/api/v1/health.py`: return HTTP 503 when readiness is false.
- `app/storage/implementations/local.py`: optimize exact-key object metadata lookup used by HTTP Range streaming.
- `tests/test_auth.py`: assert uniform invalid-login responses.
- `tests/test_release_sprint_fixes.py`: add focused regression tests for pipeline exception handling, progress, production LLM key validation and reprocess status preservation.

### Important remaining verification

The source changes compile, but the full test suite has **not** run in this audit workspace. Before calling this release-ready, install the exact project dependencies and run the complete backend suite, frontend lint/build, Docker checks, and a real owner-upload-to-public-watch smoke test. In particular, verify cancellation during an active transcription and video deletion with persisted transcript artifacts against PostgreSQL.
