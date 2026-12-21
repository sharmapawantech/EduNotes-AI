"""Shared fixtures for the Stage 6 per-video quiz/flashcard tests.

* No real Groq request is ever made: ``FakeGroq`` returns canned JSON.
* Persistence tests run against a REAL PostgreSQL (the legacy modules use
  psycopg2 + Postgres-only SQL). A throw-away server is started with the
  ``pgserver`` package (``pip install -r requirements-dev.txt``); set
  ``TEST_PG_ADMIN_URL`` to use your own server instead. Without either, the
  database-backed tests are SKIPPED (never silently passed).
* Every test gets its own database cloned from a template that already has
  migrations 0001-0004 applied, so tests cannot affect each other.
"""

from __future__ import annotations

import importlib.util
import itertools
import json
import os
import sys
import types
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

# Unique import name: several conftest.py files exist, so `from conftest import ...` is ambiguous.
sys.modules.setdefault("study_support", sys.modules[__name__])

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "migrations" / "versions"
sys.path.insert(0, str(ROOT))


# --------------------------------------------------------------------------
# Legacy modules (import-safe even when sentence-transformers is not installed)
# --------------------------------------------------------------------------
def _ensure_sentence_transformers_stub() -> None:
    try:
        import sentence_transformers  # noqa: F401
    except Exception:  # not installed / torch missing: tests never encode text
        stub = types.ModuleType("sentence_transformers")

        class SentenceTransformer:  # noqa: D401 - minimal stand-in
            def __init__(self, *a: Any, **k: Any) -> None: ...

        setattr(stub, "SentenceTransformer", SentenceTransformer)
        sys.modules["sentence_transformers"] = stub


_ensure_sentence_transformers_stub()


# --------------------------------------------------------------------------
# Fake Groq client (no network, no cost)
# --------------------------------------------------------------------------
def make_quiz_payload(prefix: str = "Q", n: int = 4, answer: str = "A") -> list[dict]:
    return [
        {
            "question": f"{prefix} question {i}?",
            "option_a": f"{prefix} a{i}",
            "option_b": f"{prefix} b{i}",
            "option_c": f"{prefix} c{i}",
            "option_d": f"{prefix} d{i}",
            "answer": answer,
            "explanation": f"{prefix} explanation {i}",
            "difficulty": ["easy", "medium", "hard"][i % 3],
        }
        for i in range(1, n + 1)
    ]


def make_cards_payload(prefix: str = "C", n: int = 3) -> list[dict]:
    return [
        {
            "front": f"{prefix} front {i}",
            "back": f"{prefix} back {i}",
            "type": "concept" if i % 2 else "code",
            "difficulty": "easy",
        }
        for i in range(1, n + 1)
    ]


class FakeGroq:
    """Stands in for ``groq.Groq``; records every prompt it receives."""

    def __init__(self, reply: Any = None, *, raise_error: Exception | None = None) -> None:
        self.reply = reply
        self.raise_error = raise_error
        self.calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.raise_error:
            raise self.raise_error
        content = self.reply if isinstance(self.reply, str) else json.dumps(self.reply)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    @property
    def last_user_prompt(self) -> str:
        return next(m["content"] for m in reversed(self.calls[-1]["messages"]) if m["role"] == "user")


# --------------------------------------------------------------------------
# Transcript files
# --------------------------------------------------------------------------
@pytest.fixture
def chunks_dir(tmp_path: Path, monkeypatch) -> Path:
    """An empty per-test ``chunks`` directory wired into both legacy modules."""
    from legacy_ai import flashcard_generator as fc
    from legacy_ai import quiz_generator as qz

    d = tmp_path / "legacy_ai" / "chunks"
    d.mkdir(parents=True)
    monkeypatch.setattr(qz, "CHUNKS_DIR", d)
    monkeypatch.setattr(fc, "CHUNKS_DIR", d)
    monkeypatch.setattr(fc, "BASE_DIR", d.parent)
    return d


@pytest.fixture
def write_transcript(chunks_dir: Path):
    def _write(video_id: int, text: str, *, declared_id: Any = "same", filename: str | None = None) -> Path:
        words = text.split()
        segments = [
            {"start": float(i * 5), "end": float(i * 5 + 5), "text": " ".join(words[i * 10 : i * 10 + 10])}
            for i in range((len(words) + 9) // 10)
        ]
        payload = {
            "video_id": video_id if declared_id == "same" else declared_id,
            "filename": f"video_{video_id}.mp4",
            "title": f"Lecture {video_id}",
            "full_text": text,
            "segments": segments,
        }
        if payload["video_id"] is None:
            del payload["video_id"]
        path = chunks_dir / (filename or f"video_{video_id}.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    return _write


def lorem(marker: str, words: int = 120) -> str:
    return " ".join(f"{marker}{i}" for i in range(words))


# --------------------------------------------------------------------------
# PostgreSQL
# --------------------------------------------------------------------------
def _load_migration(name: str) -> Any:
    migration_path = MIGRATIONS / f"{name}.py"

    spec = importlib.util.spec_from_file_location(name, migration_path)

    if spec is None or spec.loader is None:
        raise ImportError(
            f"Could not load migration module: {migration_path}"
        )

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


def apply_migrations(sync_url: str, names: list[str], *, direction: str = "upgrade") -> None:
    """Run alembic migration modules against ``sync_url`` (no env.py needed)."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine

    engine = create_engine(sync_url)
    try:
        with engine.begin() as conn:
            ctx = MigrationContext.configure(conn)
            with Operations.context(ctx):
                for name in names:
                    getattr(_load_migration(name), direction)()
    finally:
        engine.dispose()


ALL_MIGRATIONS = [
    "0001_initial_schema",
    "0002_legacy_tables",
    "0003_single_owner_platform",
    "0004_video_study_materials",
]


class PgServer:
    def __init__(self, socket_dir: str | None, admin_url: str | None) -> None:
        self.socket_dir = socket_dir
        self.admin_url = admin_url  # sync SQLAlchemy URL (psycopg2)
        self._counter = itertools.count(1)

    # URL builders ---------------------------------------------------------
    def sync_url(self, db: str) -> str:
        if self.socket_dir:
            return (
                f"postgresql+psycopg2://postgres@/{db}"
                f"?host={self.socket_dir}"
            )

        if self.admin_url is None:
            raise RuntimeError(
                "Neither socket_dir nor admin_url is configured."
            )

        from sqlalchemy.engine import make_url

        return make_url(self.admin_url).set(
            database=db
        ).render_as_string(hide_password=False)

    def async_url(self, db: str) -> str:
        from sqlalchemy.engine import make_url

        if self.socket_dir:
            return f"postgresql+asyncpg://postgres@/{db}?host={self.socket_dir}"

        return make_url(self.sync_url(db)).set(
            drivername="postgresql+asyncpg"
        ).render_as_string(hide_password=False)

    def legacy_config(self, db: str) -> dict:
        if self.socket_dir:
            return {"host": self.socket_dir, "port": 5432, "database": db, "user": "postgres", "password": ""}
        from sqlalchemy.engine import make_url

        u = make_url(self.sync_url(db))
        return {"host": u.host, "port": u.port or 5432, "database": db, "user": u.username, "password": u.password or ""}

    # database management ---------------------------------------------------
    def create_database(self, name: str, template: str | None = None) -> None:
        from sqlalchemy import create_engine, text

        engine = create_engine(self.sync_url("postgres"), isolation_level="AUTOCOMMIT")
        try:
            with engine.connect() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
                tpl = f' TEMPLATE "{template}"' if template else ""
                conn.execute(text(f'CREATE DATABASE "{name}"{tpl}'))
        finally:
            engine.dispose()

    def new_database(self, *, migrations: list[str] | None = None, from_template: bool = True) -> str:
        name = f"edu_{os.getpid()}_{next(self._counter)}"
        if migrations is None and from_template:
            self.create_database(name, template="edu_template")
        else:
            self.create_database(name)
            apply_migrations(self.sync_url(name), migrations or ALL_MIGRATIONS)
        return name


@pytest.fixture(scope="session")
def pg_server(tmp_path_factory):
    admin = os.environ.get("TEST_PG_ADMIN_URL")
    server: Any | None = None

    if admin:
        pg = PgServer(None, admin)
    else:
        try:
            import pgserver  # type: ignore
        except ImportError:
            pytest.skip(
                "PostgreSQL tests need `pip install pgserver` "
                "(see requirements-dev.txt) or TEST_PG_ADMIN_URL"
            )

        get_server = getattr(pgserver, "get_server", None)

        if not callable(get_server):
            pytest.skip(
                "Installed pgserver package does not expose get_server."
            )

        server = cast(
            Any,
            get_server(
                tmp_path_factory.mktemp("pg"),
                cleanup_mode="stop",
            ),
        )

        admin_url = server.get_uri()
        pg = PgServer(None, admin_url)

    pg.create_database("edu_template")
    apply_migrations(pg.sync_url("edu_template"), ALL_MIGRATIONS)

    yield pg

    if server is not None:
        server.cleanup()


@pytest.fixture
def pg(pg_server: PgServer):
    """A fresh, fully migrated database for this test."""
    name = pg_server.new_database()
    return SimpleNamespace(
        server=pg_server,
        name=name,
        sync_url=pg_server.sync_url(name),
        async_url=pg_server.async_url(name),
        legacy_config=pg_server.legacy_config(name),
    )


@pytest.fixture
def db(pg):
    """Sync helper: ``db.execute(sql, **params)`` / ``db.all(sql, **params)`` / ``db.one``."""
    from sqlalchemy import create_engine, text

    engine = create_engine(pg.sync_url)

    class _DB:
        def execute(self, sql: str, **params: Any) -> None:
            with engine.begin() as c:
                c.execute(text(sql), params)

        def all(self, sql: str, **params: Any) -> list[tuple]:
            with engine.connect() as c:
                return [tuple(r) for r in c.execute(text(sql), params).fetchall()]

        def one(self, sql: str, **params: Any) -> Any:
            rows = self.all(sql, **params)
            return rows[0][0] if rows else None

        def add_video(self, video_id: int, *, published: bool = True, title: str | None = None) -> None:
            self.execute(
                "INSERT INTO videos (id, filename, title, status, is_published, created_at, updated_at) "
                "VALUES (:i, :f, :t, 'ready', :p, now(), now())",
                i=video_id, f=f"video_{video_id}.mp4", t=title or f"Video {video_id}", p=published,
            )
            self.execute("SELECT setval(pg_get_serial_sequence('videos','id'), (SELECT max(id) FROM videos))")

    yield _DB()
    engine.dispose()


@pytest.fixture
def legacy_mods(chunks_dir):
    """The legacy modules with their chunk directory redirected (no database)."""
    from legacy_ai import flashcard_generator as fc
    from legacy_ai import quiz_generator as qz

    return SimpleNamespace(quiz=qz, cards=fc)


@pytest.fixture
def legacy(pg, legacy_mods, monkeypatch):
    """Legacy modules pointed at the per-test database and chunk directory."""
    monkeypatch.setattr(legacy_mods.quiz, "DB_CONFIG", pg.legacy_config)
    monkeypatch.setattr(legacy_mods.cards, "DB_CONFIG", pg.legacy_config)
    return legacy_mods


@pytest.fixture
def conn(legacy):
    c = legacy.quiz.connect_db()
    yield c
    c.close()


# --------------------------------------------------------------------------
# Initialized gateways (bypassing initialize(): no FAISS, no embedding model)
# --------------------------------------------------------------------------
@pytest.fixture
def make_gateways(legacy):
    from app.gateways.flashcards import FlashcardsGateway
    from app.gateways.quiz import QuizGateway

    def _make(quiz_groq: FakeGroq | None = None, cards_groq: FakeGroq | None = None):
        qg = QuizGateway()
        qg._legacy_module = legacy.quiz
        qg._groq_client = quiz_groq or FakeGroq(make_quiz_payload())
        qg._metadata = []
        qg._initialized = True
        fg = FlashcardsGateway()
        fg._legacy_module = legacy.cards
        fg._groq_client = cards_groq or FakeGroq(make_cards_payload())
        fg._initialized = True
        return qg, fg

    return _make


class StubGatewayManager:
    def __init__(self, quiz_gw: Any, cards_gw: Any) -> None:
        self._gws = {"quiz": quiz_gw, "flashcards": cards_gw}

    async def get_gateway(self, gateway_type: Any) -> Any:
        return self._gws[getattr(gateway_type, "value", gateway_type)]


@pytest.fixture
def real_services(make_gateways):
    """QuizService + FlashcardService wired to initialized gateways (fake Groq)."""
    from app.services.flashcard_service import FlashcardService
    from app.services.quiz_service import QuizService

    def _make(quiz_groq: FakeGroq | None = None, cards_groq: FakeGroq | None = None):
        qg, fg = make_gateways(quiz_groq, cards_groq)
        gm = StubGatewayManager(qg, fg)
        return (
            QuizService(gateway_manager=cast(Any, gm)),
            FlashcardService(gateway_manager=cast(Any, gm)),
            qg,
            fg,
        )

    return _make


# --------------------------------------------------------------------------
# Async session factory shaped like app.database.session.SessionFactory
# --------------------------------------------------------------------------
@pytest.fixture
def session_factory(pg):
    """Factory shaped like ``app.database.session.SessionFactory`` (``.session()`` context manager).

    A plain (sync) fixture with ``NullPool``: the pinned pytest 8.2 /
    pytest-asyncio 0.23.0 pair cannot run async generator fixtures, and with
    no pool there is nothing to dispose on the (already closed) test loop.
    """
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    engine = create_async_engine(pg.async_url, poolclass=NullPool)
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)

    class _Factory:
        @asynccontextmanager
        async def session(self):
            s: AsyncSession = maker()
            try:
                yield s
            finally:
                await s.close()

    return _Factory()
