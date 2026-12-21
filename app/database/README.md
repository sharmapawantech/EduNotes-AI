# Migrations

Reserved for Alembic migration scripts.

No migration tooling or migration files are part of the Database
Infrastructure Layer (Phase 2.5). `app.database.exceptions.MigrationError`
exists so that whichever phase introduces Alembic has a
layer-consistent exception type to raise into, but this layer does not
configure or invoke Alembic itself.

`app.database.base.metadata` uses an explicit naming convention
specifically so that, when Alembic is introduced, `alembic revision
--autogenerate` produces deterministic constraint names instead of
driver-generated ones that differ between environments.
