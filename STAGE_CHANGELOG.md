# STAGE_CHANGELOG — Stage 6: per-video quizzes & flashcards

Scope: make quizzes and flashcards work end-to-end for every uploaded and
published EduNotes video, reusing the legacy AI algorithms. Nothing in
Stage 7 was started.

## Root causes found (verified against the original code)

| # | Defect | Evidence |
|---|--------|----------|
| 1 | **Quiz: wrong selection layout.** `QuizGateway.validate(day=video_id)` looks the day up in FAISS metadata using the `Day - NN` folder convention. EduNotes sources are `chunks/video_N.json`, so no day is ever found. The gateway also loaded that metadata once at start-up, so videos added later were never visible. | `get_available_days([{"source": "chunks/video_5.json"}])` → `[]` |
| 2 | **Flashcards: wrong selection layout.** `get_chunk_files` takes the *day* from the parent folder name and the *video number* from an `NN.` file-name prefix. For `chunks/video_5.json` that is day 0 / video 0, so every filter returns nothing. | `get_chunk_files(day=5, video_num=1)` → `[]` |
| 3 | **Flashcards never linked to a video.** `get_video_id` queries `videos.chunk_source`, a column the EduNotes `videos` table does not have, so `flashcards.video_id` was always `NULL`. | Video model / migrations |
| 4 | **`day = video_id` collision.** The pipeline stored video quizzes under `day = video_id`. `day` is the legacy UNIQUE key, so video 5 collided with legacy "Day 5"; `force=True` called `delete_quiz(day)` and could delete a legacy quiz. The public quiz route even fell back to `day = :vid`, serving an unrelated legacy quiz. | `public.py` / `quizzes.py` (old) |
| 5 | **Cross-video leak in public flashcards.** Filter was `video_id = :v OR chunk_source LIKE '%video_{v}%'` — video 1 matched videos 10, 11, 100…. | reproduced |
| 6 | **Public study routes crashed.** They did `async with session_factory()`, but `SessionFactory` is not callable (`TypeError`), so the three public study routes could not work against a real database. Existing tests never reached them. | reproduced |
| 7 | **Regeneration duplicated cards** (`force=True` never deleted old rows; the read-back selected by `chunk_source`, returning old + new). | code reading |
| 8 | **Failures were invisible / reported as success.** The pipeline logged a one-line warning; the legacy AI functions swallow errors and return `[]`, which the gateway treated as "skipped". Nothing was stored for the owner. | code reading |
| 9 | **Submit validation.** Unknown question ids were silently skipped, duplicates accepted. | `public.py` (old) |

## What changed

### Storage strategy (no destructive schema change)
* **Quiz:** a video's quiz is stored in the existing `quizzes` table with `video_id` set and `day = -video_id`. Legacy days are always ≥ 1, so the two can never collide and a day-based delete can never touch a video quiz. A partial UNIQUE index on `quizzes(video_id)` (migration 0004) makes "one quiz per video" a database guarantee.
* **Flashcards:** stored with `flashcards.video_id` set and `chunk_source = 'chunks/video_<id>.json'`. All reads use `video_id =` only.
* **Owner visibility:** `videos.quiz_status`, `videos.flashcards_status` (`ready` / `failed` / NULL = never attempted) and `videos.study_materials_error` (real reason, one `kind: reason` line per failed kind).

### Legacy modules (additive; day helpers and CLIs untouched)
* `legacy_ai/quiz_generator.py`: `video_quiz_day`, `video_chunk_path`, `load_video_transcript`, `get_video_context` (samples evenly across the whole transcript), `get_video_quiz_id`, `video_exists`, `save_video_quiz` (atomic, advisory-locked, replace-safe), `fetch_video_quiz`. `generate_quiz_ai` gained optional `label` / `errors` arguments (defaults keep old behaviour).
* `legacy_ai/flashcard_generator.py`: `video_chunk_source`, `get_video_chunk_file` (exact file name, never a prefix match), `load_video_chunk`, `video_exists`, `fetch_video_flashcards`, `save_video_flashcards` (one transaction; replaces only this video's cards and their progress; adopts old NULL-video orphans of the same chunk file). `generate_flashcards_ai` gained an optional `errors` collector.

### Gateways / services
* `QuizGateway.generate_quiz(video_id=…)`, `fetch_video_quiz`; `FlashcardsGateway.generate_flashcards(video_id=…)`, `fetch_video_flashcards`. AI is called **before** any write; a failure raises with the real reason and leaves previous material intact. A missing FAISS index no longer prevents gateway start-up (the per-video path does not use it).
* `QuizService.get_for_video`, `FlashcardService.list_for_video`.
* **New `StudyMaterialService`** (registered as `study_material`): runs quiz and flashcards independently, records status + root-cause error on the video, never raises for AI failures, never touches the video's own status/summary/transcript. `force=False` reuses existing material (retries cost no AI calls and create no duplicates).

### Pipeline
`_run_generating_quiz` / `_run_generating_flashcards` now call `StudyMaterialService` (`force=False`). Failures are logged at ERROR with the reason, stored on the video, and the video still completes as `ready`. The old `day = video_id` helper `_get_video_metadata` was removed.

### API
* Public (paths unchanged): flashcards/quiz queries are strictly `video_id`-scoped; GET quiz never selects `answer`/`explanation`; submit validates ids (unknown/foreign → 422, duplicate → 422, bad option → 422), denominator = number of questions in the quiz, results returned for every question after grading. Logic lives in `StudyMaterialRepository` + pure `quiz_grading.grade_submission`.
* Owner: `GET /quizzes/{video_id}` and `GET /flashcards/{video_id}` are now read-only and video-scoped (they previously treated the id as a day and could trigger generation). **New** `POST /videos/{video_id}/study-materials` (`force`, `quiz`, `flashcards`) regenerates study material only — no re-transcription, no FAISS rebuild. Day-based `POST /quizzes/generate`, `/quizzes/day/*`, `POST /flashcards/generate` are unchanged.
* `VideoResponse` exposes `quiz_status`, `flashcards_status`, `study_materials_error`.
* `VideoService.delete` also removes the video's quiz (`quizzes.video_id` is `ON DELETE SET NULL` and would orphan it); flashcards cascade via their FK.

### Frontend (existing components only)
* `StudyPanels.jsx`: load-error + retry state for both tabs, guard against a stale card index, "x of N answered" counter.
* `OwnerVideos.jsx` + `videos.api.js`: per-video Quiz/Flashcards status chips, the stored failure reason, and a generate/regenerate button.

## Behaviour changes to be aware of
* Forced quiz regeneration replaces the quiz row, so earlier visitor attempts against the old questions are deleted with it (cascade).
* `GET /quizzes/{id}` / `GET /flashcards/{id}` no longer generate.
* Public quiz submit with a partial answer set is still accepted (unanswered = incorrect).
