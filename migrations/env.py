import asyncio
import sys
from logging.config import fileConfig
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from app.config import get_settings
from app.database.base import Base
from app.database.models import (  # noqa: F401
    Artifact,
    ChatConversation,
    ChatMessage,
    Chunk,
    Course,
    Folder,
    Transcript,
    User,
    Video,
)

config = context.config
settings = get_settings()
config.set_main_option(
    "sqlalchemy.url",
    settings.database.build_dsn(driver="postgresql+asyncpg").replace("%", "%%"),
)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def include_object(obj, name, type_, reflected, compare_to):
    """Never let autogenerate touch tables the ORM does not own.

    The legacy_ai modules create and manage their own tables (quizzes,
    quiz_questions, quiz_attempts, flashcards, flashcard_progress,
    yt_videos, yt_playlists). Without this filter ``alembic revision
    --autogenerate`` sees them as "extra" tables and emits
    ``op.drop_table(...)`` for each, which destroys data on upgrade.
    """
    if type_ == "table" and reflected and compare_to is None:
        return False
    return True


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_object=include_object,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())