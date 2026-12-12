"""
Camada de persistência simples usando SQLite.
Guarda o vínculo entre o Discord ID do usuário e o username dele na Last.fm.
"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).parent / "widget_links.db"


def init_db() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS links (
                discord_id      TEXT PRIMARY KEY,
                lastfm_username TEXT NOT NULL,
                authorized      INTEGER NOT NULL DEFAULT 0,
                created_at      TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()


@contextmanager
def _connect():
    conn = sqlite3.connect(DB_PATH)
    try:
        yield conn
    finally:
        conn.close()


def upsert_link(discord_id: str, lastfm_username: str) -> None:
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO links (discord_id, lastfm_username)
            VALUES (?, ?)
            ON CONFLICT(discord_id) DO UPDATE SET lastfm_username = excluded.lastfm_username
            """,
            (discord_id, lastfm_username),
        )
        conn.commit()


def mark_authorized(discord_id: str) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE links SET authorized = 1 WHERE discord_id = ?",
            (discord_id,),
        )
        conn.commit()


def get_link(discord_id: str) -> tuple[str, bool] | None:
    """Retorna (lastfm_username, authorized) ou None se não existir."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT lastfm_username, authorized FROM links WHERE discord_id = ?",
            (discord_id,),
        ).fetchone()
        if row is None:
            return None
        return row[0], bool(row[1])


def get_all_authorized_links() -> list[tuple[str, str]]:
    """Retorna lista de (discord_id, lastfm_username) de todo mundo autorizado."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT discord_id, lastfm_username FROM links WHERE authorized = 1"
        ).fetchall()
        return [(r[0], r[1]) for r in rows]


def remove_link(discord_id: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM links WHERE discord_id = ?", (discord_id,))
        conn.commit()