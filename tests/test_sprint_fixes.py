"""Regression tests for bugs found and fixed during the final release sprint."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.config.constants import StorageBackend
from app.config.settings import DatabaseSettings, Settings
from app.database.config import DatabaseConfig
from app.database.types import DatabaseBackend
from app.gateways.factory import create_gateway
from app.gateways.transcription import TranscriptionGateway
from app.gateways.types import GatewayType, TranscriptionResult
from app.services.transcript_service import TranscriptService
from app.storage.exceptions import StorageConfigurationError
from app.storage.factory import StorageFactory
from app.storage.implementations.minio import MinIOStorage


def test_dsn_url_encodes_special_characters():
    db = DatabaseSettings(
        host="db.internal",
        port=5432,
        name="edunotes",
        user="edu+user",
        password="p@ss:w/rd#1%2",
    )
    dsn = db.build_dsn(driver="postgresql+asyncpg")
    assert "edu%2Buser:p%40ss%3Aw%2Frd%231%252@db.internal:5432/edunotes" in dsn

    cfg = DatabaseConfig.from_settings(
        Settings(
            _env_file=None,
            security={"secret_key": "x" * 40},
            database={"name": "edunotes", "user": "edu+user", "password": "p@ss:w/rd#1%2"},
            llm={"api_key": "replace-with-key"},
        )
    )
    assert cfg.backend is DatabaseBackend.POSTGRESQL
    assert "edu%2Buser:p%40ss%3Aw%2Frd%231%252@" in cfg.build_url()


def test_storage_factory_rejects_unimplemented_remote_backends():
    for backend in (StorageBackend.AWS_S3, StorageBackend.CLOUDFLARE_R2):
        settings = Settings(
            _env_file=None,
            security={"secret_key": "x" * 40},
            database={"name": "edunotes", "user": "postgres", "password": "pw"},
            llm={"api_key": "replace-with-key"},
            storage={
                "backend": backend,
                "bucket_name": "bucket",
                "endpoint_url": "https://example.invalid",
                "access_key_id": "key",
                "secret_access_key": "secret",
            },
        )
        with pytest.raises(StorageConfigurationError, match="not implemented"):
            StorageFactory.create(settings)


async def test_minio_health_check_and_shutdown_are_implemented():
    storage = MinIOStorage(
        bucket_name="b",
        endpoint_url="http://localhost:9000",
        access_key_id="a",
        secret_access_key="s",
    )
    health = await storage.health_check()
    assert health.healthy is False
    assert "not initialized" in (health.details or "").lower()
    await storage.shutdown()


def test_transcription_gateway_factory_reads_pipeline_settings():
    settings = Settings(
        _env_file=None,
        security={"secret_key": "x" * 40},
        database={"name": "edunotes", "user": "postgres", "password": "pw"},
        llm={"api_key": "replace-with-key"},
        pipeline={"whisper_model_size": "small", "whisper_language": "", "whisper_task": "transcribe"},
    )
    gw = create_gateway(GatewayType.TRANSCRIPTION, settings=settings)
    assert isinstance(gw, TranscriptionGateway)
    assert gw.default_model_size == "small"
    assert gw.default_language is None
    assert gw.default_task == "transcribe"


async def test_transcription_gateway_preserves_auto_detect_and_detected_language(tmp_path: Path):
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"fake")
    seen: dict = {}

    class _FakeTranslate:
        @staticmethod
        def transcribe_file(file_path, *, language, task, model_size, output_path):
            seen.update(language=language, task=task, model_size=model_size, output_path=output_path)
            return {
                "filename": Path(file_path).name,
                "language": "en",
                "full_text": "Hello world.",
                "segments": [{"start": 0.0, "end": 2.0, "text": "Hello world."}],
                "output_path": str(output_path) if output_path else None,
            }

    gw = TranscriptionGateway()
    gw._legacy_module = _FakeTranslate
    gw._initialized = True

    out_path = tmp_path / "out.json"
    res = await gw.transcribe(file_path=media, language=None, task="transcribe", output_path=out_path)
    assert seen["language"] is None
    assert seen["task"] == "transcribe"
    assert seen["output_path"] == out_path
    assert res.language == "en"
    assert res.output_path == str(out_path)


async def test_transcript_service_forwards_output_path_and_preserves_on_failure(tmp_path: Path):
    captured: dict = {}

    class _FakeGW:
        def __init__(self, fail: bool = False):
            self.fail = fail

        async def transcribe(self, **kwargs):
            captured.update(kwargs)
            if self.fail:
                from app.gateways import LegacyModuleError

                raise LegacyModuleError("boom", gateway_name="transcription")
            return TranscriptionResult(
                source_file="v.mp4",
                full_text="Updated text",
                segments=(),
                language="en",
                task="transcribe",
                output_path=str(kwargs["output_path"]),
            )

    class _FakeGM:
        def __init__(self, gw):
            self.gw = gw

        async def get_gateway(self, _):
            return self.gw

    deleted: list[int] = []
    saved: list = []
    existing = SimpleNamespace(id=7, video_id=1, full_text="Old text", output_path="/old.json", language="en")

    class _FakeRepo:
        def __init__(self, session, model):
            pass

        async def get(self, video_id):
            return existing if video_id == 1 else None

        async def delete(self, tid):
            deleted.append(tid)

        async def save(self, entity):
            saved.append(entity)
            return entity

    class _FakeSession:
        async def flush(self):
            pass

        async def commit(self):
            pass

        async def rollback(self):
            pass

    from contextlib import asynccontextmanager

    class _FakeSF:
        @asynccontextmanager
        async def session(self):
            yield _FakeSession()

    import app.services.transcript_service as ts_mod

    orig_uow = ts_mod.UnitOfWork

    class _FakeUoW:
        def __init__(self, sf):
            self.session = _FakeSession()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def repository(self, *_a):
            return _FakeRepo(None, None)

        async def commit(self):
            pass

    ts_mod.UnitOfWork = _FakeUoW
    try:
        svc_fail = TranscriptService(session_factory=_FakeSF(), gateway_manager=_FakeGM(_FakeGW(fail=True)))
        with pytest.raises(Exception, match="boom"):
            await svc_fail.regenerate(video_id=1, file_path=tmp_path / "v.mp4", output_path=tmp_path / "o.json")
        assert deleted == [], "existing transcript must not be deleted before transcription succeeds"

        svc_ok = TranscriptService(session_factory=_FakeSF(), gateway_manager=_FakeGM(_FakeGW(fail=False)))
        out = await svc_ok.regenerate(video_id=1, file_path=tmp_path / "v.mp4", output_path=tmp_path / "o.json")
        assert captured["output_path"] == tmp_path / "o.json"
        assert deleted == [7]
        assert saved[0].output_path == str(tmp_path / "o.json")
        assert out.data.output_path == str(tmp_path / "o.json")
    finally:
        ts_mod.UnitOfWork = orig_uow


def test_legacy_llm_parsers_normalize_case_and_invalid_values():
    from legacy_ai import flashcard_generator as fc
    from legacy_ai import quiz_generator as qz

    quiz_client = MagicMock()
    quiz_client.chat.completions.create.return_value = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=json.dumps([
                        {
                            "question": "What is Python?",
                            "option_a": "Language",
                            "option_b": "Car",
                            "option_c": "Fruit",
                            "option_d": "Planet",
                            "answer": " a ",
                            "difficulty": "EXPERT",
                        },
                        {"question": "Bad row", "answer": 123},
                    ])
                )
            )
        ]
    )
    questions = qz.generate_quiz_ai(-1, "Python is a programming language.", quiz_client, label="Video 1")
    assert len(questions) == 1
    assert questions[0]["answer"] == "A"
    assert questions[0]["difficulty"] == "medium"

    card_client = MagicMock()
    card_client.chat.completions.create.return_value = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=json.dumps([
                        {"front": "Q?", "back": "A", "type": "Concept", "difficulty": " EASY "},
                        {"front": "", "back": "A", "type": "concept", "difficulty": "easy"},
                    ])
                )
            )
        ]
    )
    cards = fc.generate_flashcards_ai(
        "Test Video",
        [{"text": "This transcript is definitely longer than fifty characters so it passes validation."}],
        card_client,
    )
    assert len(cards) == 1
    assert cards[0]["type"] == "concept"
    assert cards[0]["difficulty"] == "easy"
