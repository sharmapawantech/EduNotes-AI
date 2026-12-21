"""
db_setup.py — PostgreSQL Database Setup for Video RAG

Creates the videos table in PostgreSQL.

Usage:
    python db_setup.py

Install:
    pip install psycopg2-binary
"""

import os

import psycopg2
from psycopg2 import sql


# ══════════════════════════════════════════════════════════════
#  ✏️  APNA POSTGRES CONFIG YAHAN BHARO
# ══════════════════════════════════════════════════════════════
DB_CONFIG = {
    "host":     "localhost",
    "port":     5432,
    "database": "ai_project",    # pehle ye database banao (neeche steps hain)
    "user":     "postgres",      # apna postgres username
    "password": os.getenv("LEGACY_DATABASE_PASSWORD", ""),
}
# ══════════════════════════════════════════════════════════════


CREATE_VIDEOS_TABLE = """
CREATE TABLE IF NOT EXISTS videos (
    id              SERIAL PRIMARY KEY,
    title           TEXT NOT NULL,
    day             INTEGER NOT NULL,
    video_number    INTEGER NOT NULL,
    local_path      TEXT NOT NULL UNIQUE,
    audio_path      TEXT,
    chunk_source    TEXT NOT NULL UNIQUE,
    youtube_url     TEXT DEFAULT NULL,
    duration_sec    REAL DEFAULT NULL,
    created_at      TIMESTAMP DEFAULT NOW()
);
"""

CREATE_INDEX_DAY = """
CREATE INDEX IF NOT EXISTS idx_videos_day
ON videos (day);
"""

CREATE_INDEX_CHUNK = """
CREATE INDEX IF NOT EXISTS idx_videos_chunk_source
ON videos (chunk_source);
"""


def connect(config: dict):
    """Connect to PostgreSQL and return connection."""
    if not config.get("password"):
        raise RuntimeError(
            "Set LEGACY_DATABASE_PASSWORD before running this legacy standalone CLI."
        )
    try:
        conn = psycopg2.connect(**config)
        conn.autocommit = True
        return conn
    except psycopg2.OperationalError as e:
        raise ConnectionError(
            f"\n❌ PostgreSQL se connect nahi ho paya!\n"
            f"   Error: {e}\n\n"
            f"   Check karo:\n"
            f"   1. PostgreSQL chal raha hai? (Services mein dekho)\n"
            f"   2. db_setup.py mein DB_CONFIG sahi hai?\n"
            f"   3. Database '{config['database']}' bana hua hai?\n"
        )


def create_database_if_not_exists(config: dict):
    """
    'ai_project' database exist nahi karta toh banao.
    postgres default database se connect karke banate hain.
    """
    if not config.get("password"):
        raise RuntimeError(
            "Set LEGACY_DATABASE_PASSWORD before running this legacy standalone CLI."
        )
    temp_config = {**config, "database": "postgres"}
    try:
        conn = psycopg2.connect(**temp_config)
        conn.autocommit = True
        cur = conn.cursor()

        db_name = config["database"]
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,))
        exists = cur.fetchone()

        if not exists:
            cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name)))
            print(f"✅ Database '{db_name}' create ho gaya!")
        else:
            print(f"ℹ️  Database '{db_name}' pehle se exist karta hai.")

        cur.close()
        conn.close()
    except Exception as e:
        print(f"⚠️  Database auto-create nahi ho paya: {e}")
        print(f"   Manually banao: psql -U postgres -c \"CREATE DATABASE {config['database']};\"")


def setup(config: dict = DB_CONFIG):
    print("=" * 50)
    print("  Video RAG — Database Setup")
    print("=" * 50)

    # Step 1 — Database banao agar nahi hai
    print("\n📦 Step 1: Database check kar raha hun …")
    create_database_if_not_exists(config)

    # Step 2 — Connect karo
    print("\n🔌 Step 2: Database se connect ho raha hun …")
    conn = connect(config)
    cur = conn.cursor()
    print("   Connected! ✅")

    # Step 3 — Tables banao
    print("\n🗄️  Step 3: Tables bana raha hun …")
    cur.execute(CREATE_VIDEOS_TABLE)
    print("   ✅ Table 'videos' ready!")

    # Step 4 — Indexes banao
    print("\n⚡ Step 4: Indexes bana raha hun …")
    cur.execute(CREATE_INDEX_DAY)
    cur.execute(CREATE_INDEX_CHUNK)
    print("   ✅ Indexes ready!")

    # Step 5 — Verify
    print("\n🔍 Step 5: Verify kar raha hun …")
    cur.execute("""
        SELECT column_name, data_type
        FROM information_schema.columns
        WHERE table_name = 'videos'
        ORDER BY ordinal_position;
    """)
    columns = cur.fetchall()
    print("\n   Videos table columns:")
    for col_name, col_type in columns:
        print(f"   • {col_name:<20} {col_type}")

    cur.close()
    conn.close()

    print("\n" + "=" * 50)
    print("  ✅ Setup complete! Ab db_populate.py run karo.")
    print("=" * 50)


if __name__ == "__main__":
    setup()
