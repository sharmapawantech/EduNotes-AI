"""Regression tests for verified final-release audit findings."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import SecretStr, ValidationError

from app.config.constants import LLMProvider
from app.config.settings import DatabaseSettings, SecuritySettings, Settings, LLMSettings
from app.pipelines.exceptions import PipelineValidationError
from app.pipelines.execution import build_pipeline_progress
from app.pipelines.state_machine import PipelineStateMachine
from app.pipelines.states import PipelineState
from app.pipelines.types import PipelineType
from app.services.exceptions import ExecutionError
from app.services.pipeline_service import PipelineService


class _FailingPipelineManager:
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def start_pipeline(self, *args, **kwargs):
        raise self.error

    async def retry_pipeline(self, *args, **kwargs):
        raise self.error

    async def cancel_pipeline(self, *args, **kwargs):
        raise self.error

    def get_status(self, *args, **kwargs):
        raise self.error


@pytest.mark.asyncio
async def test_pipeline_service_catches_pipeline_error_class_not_string():
    manager = _FailingPipelineManager(
        PipelineValidationError("pipeline is not registered", pipeline_id="p-1")
    )
    service = PipelineService(pipeline_manager=manager)
    context = SimpleNamespace(
        pipeline_id="p-1",
        pipeline_type=PipelineType.VIDEO_PROCESSING,
    )

    with pytest.raises(ExecutionError, match="pipeline is not registered"):
        await service.execute(context=context)


def test_pipeline_progress_is_bounded_and_completed_is_100_percent():
    state_machine = PipelineStateMachine()
    assert build_pipeline_progress("p-1", state_machine).percent_complete == 0.0

    state_machine.transition(PipelineState.TRANSCRIBING)
    first = build_pipeline_progress("p-1", state_machine)
    assert 0.0 < first.percent_complete < 100.0

    for state in (
        PipelineState.CHUNKING,
        PipelineState.EMBEDDING,
        PipelineState.INDEXING,
        PipelineState.READY_FOR_QUERY,
        PipelineState.GENERATING_QUIZ,
        PipelineState.GENERATING_FLASHCARDS,
    ):
        state_machine.transition(state)

    state_machine.transition(PipelineState.COMPLETED)
    assert build_pipeline_progress("p-1", state_machine).percent_complete == 100.0

    failed = PipelineStateMachine()
    failed.transition(PipelineState.TRANSCRIBING)
    failed.transition(PipelineState.FAILED)
    assert build_pipeline_progress("p-2", failed).percent_complete < 100.0


def _production_settings(api_key: str, *, provider: LLMProvider = LLMProvider.GROQ) -> Settings:
    return Settings(
        _env_file=None,
        application={"environment": "production", "debug": False},
        security=SecuritySettings(
            secret_key=SecretStr("random-production-secret-key-which-is-long-enough"),
            allowed_origins=["https://edunotes.example"],
            rate_limit_enabled=True,
            allow_public_registration=False,
        ),
        database=DatabaseSettings(
            host="db",
            name="edunotes",
            user="edunotes",
            password=SecretStr("database-password-strong-928374"),
        ),
        llm=LLMSettings(provider=provider, api_key=SecretStr(api_key)),
    )


@pytest.mark.parametrize("placeholder", ["", "   ", "replace-with-key", "your-api-key", "example-key"])
def test_production_rejects_placeholder_active_llm_key(placeholder: str):
    with pytest.raises(ValidationError, match="LLM__API_KEY"):
        _production_settings(placeholder)


def test_production_allows_ollama_without_cloud_api_key():
    settings = _production_settings("local", provider=LLMProvider.OLLAMA)
    assert settings.llm.provider is LLMProvider.OLLAMA



@pytest.mark.asyncio
async def test_reprocess_does_not_overwrite_pipeline_completed_ready_status(monkeypatch):
    import app.services.video_service as video_service_module
    from app.services.video_service import VideoService

    video = SimpleNamespace(
        id=7,
        status="failed",
        pipeline_stage="failed",
        pipeline_id="video-7",
        object_key="videos/7.mp4",
        failure_reason="previous failure",
    )
    active_uow_count = {"value": 0}

    class FakeRepository:
        async def get(self, video_id):
            return video if video_id == 7 else None

        async def update(self, video_id, **values):
            for key, value in values.items():
                setattr(video, key, value)
            return video

        async def mark_failed(self, video_id, reason=None):
            video.status = "failed"
            video.failure_reason = reason
            return video

    class FakeUnitOfWork:
        def __init__(self, _session_factory):
            self.session = object()

        async def __aenter__(self):
            active_uow_count["value"] += 1
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            active_uow_count["value"] -= 1
            return False

        def repository(self, *_args):
            return FakeRepository()

        async def commit(self):
            return None

    class FakePipelineManager:
        async def start_pipeline(self, _context, replace_terminal=False):
            assert active_uow_count["value"] == 0, "DB UnitOfWork must be closed during pipeline execution"
            video.status = "ready"
            video.pipeline_stage = "completed"
            return SimpleNamespace(success=True)

        async def shutdown(self):
            return None

    monkeypatch.setattr(video_service_module, "UnitOfWork", FakeUnitOfWork)
    service = VideoService(
        session_factory=object(),
        storage=object(),
        pipeline_manager=FakePipelineManager(),
    )

    result = await service.reprocess(video_id=7)
    assert result.success is True
    assert result.data.status == "ready"
    assert result.data.pipeline_stage == "completed"
    assert active_uow_count["value"] == 0
