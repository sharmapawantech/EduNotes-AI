"""Create or update the single platform owner account.

Usage (from the project root, after ``alembic upgrade head``)::

    python -m scripts.create_admin owner@example.com "Platform Owner"

The password is read from the ``ADMIN_PASSWORD`` (or ``OWNER_PASSWORD``)
environment variable or prompted for interactively; it is never hardcoded
or echoed. Database settings come from the same ``.env`` the application uses.
"""

from __future__ import annotations

import asyncio
import getpass
import os
import sys

import asyncpg
from passlib.context import CryptContext

from app.config import get_settings

_pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


async def create_admin(email: str, full_name: str, password: str) -> None:
    """Insert the admin user, or promote and reset an existing account.

    Args:
        email: Account email (stored lower-cased).
        full_name: Display name.
        password: Plaintext password (min. 8 characters); stored bcrypt-hashed.
    """
    dsn = get_settings().database.build_dsn(driver="postgresql")
    conn = await asyncpg.connect(dsn)
    try:
        row = await conn.fetchrow(
            """
            INSERT INTO users (email, full_name, password_hash, role, created_at)
            VALUES ($1, $2, $3, 'admin', NOW())
            ON CONFLICT (email) DO UPDATE
                SET password_hash = EXCLUDED.password_hash, role = 'admin'
            RETURNING id, email, role
            """,
            email.lower(),
            full_name,
            _pwd_context.hash(password),
        )
        print(f"Admin ready: id={row['id']} email={row['email']} role={row['role']}")
    finally:
        await conn.close()


def main() -> None:
    """Parse arguments, obtain the password, and create the admin."""
    if len(sys.argv) < 2:
        sys.exit('usage: python -m scripts.create_admin EMAIL ["Full Name"]')
    email = sys.argv[1]
    full_name = sys.argv[2] if len(sys.argv) > 2 else "Admin"
    password = (
        os.environ.get("OWNER_PASSWORD")
        or os.environ.get("ADMIN_PASSWORD")
        or getpass.getpass("Owner password: ")
    )
    if len(password) < 8:
        sys.exit("Password must be at least 8 characters.")
    asyncio.run(create_admin(email, full_name, password))


if __name__ == "__main__":
    main()
