"""Хранилище: SQLite."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterable

# при изменении схемы увеличить: база производная и пересоздаётся из кэша
SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS players (
    id TEXT PRIMARY KEY,
    first_name TEXT,
    last_name TEXT,
    full_name TEXT,
    photo TEXT,
    photo_src TEXT,
    tm_url TEXT,
    club TEXT,
    club_id TEXT,
    club_logo_src TEXT,
    league TEXT,
    league_id TEXT,
    country TEXT,
    country_id TEXT,
    position TEXT,
    birth TEXT,
    age INTEGER,
    season_id INTEGER,
    season_label TEXT,
    apps INTEGER DEFAULT 0,
    goals INTEGER DEFAULT 0,
    assists INTEGER DEFAULT 0,
    minutes INTEGER DEFAULT 0,
    nt_apps INTEGER DEFAULT 0,
    nt_goals INTEGER DEFAULT 0,
    nt_assists INTEGER DEFAULT 0,
    nt_minutes INTEGER DEFAULT 0,
    market_value INTEGER,
    market_value_prev INTEGER,
    market_value_date TEXT,
    last_match TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS player_competitions (
    player_id TEXT NOT NULL,
    season_id INTEGER,
    competition_id TEXT NOT NULL,
    competition_name TEXT,
    apps INTEGER DEFAULT 0,
    goals INTEGER DEFAULT 0,
    assists INTEGER DEFAULT 0,
    minutes INTEGER DEFAULT 0,
    PRIMARY KEY (player_id, season_id, competition_id)
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""

PLAYER_FIELDS = [
    "id", "first_name", "last_name", "full_name", "photo", "photo_src", "tm_url",
    "club", "club_id", "club_logo_src", "league", "league_id", "country", "country_id", "position",
    "birth", "age", "season_id", "season_label", "apps", "goals", "assists", "minutes",
    "nt_apps", "nt_goals", "nt_assists", "nt_minutes",
    "market_value", "market_value_prev", "market_value_date",
    "last_match", "updated_at",
]


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION:
            self.conn.executescript(
                "DROP TABLE IF EXISTS players;"
                "DROP TABLE IF EXISTS player_competitions;"
                "DROP TABLE IF EXISTS meta;"
            )
            self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # -------------------------------------------------------------- players
    def upsert_player(self, data: dict[str, Any]) -> None:
        row = {key: data.get(key) for key in PLAYER_FIELDS}
        columns = ", ".join(PLAYER_FIELDS)
        placeholders = ", ".join("?" for _ in PLAYER_FIELDS)
        updates = ", ".join(f"{key}=excluded.{key}" for key in PLAYER_FIELDS if key != "id")
        self.conn.execute(
            f"INSERT INTO players ({columns}) VALUES ({placeholders}) "
            f"ON CONFLICT(id) DO UPDATE SET {updates}",
            [row[key] for key in PLAYER_FIELDS],
        )

    def replace_competitions(self, player_id: str, season_id: int | None, rows: Iterable[dict[str, Any]]) -> None:
        self.conn.execute(
            "DELETE FROM player_competitions WHERE player_id=? AND season_id IS ?",
            (player_id, season_id),
        )
        for item in rows:
            self.conn.execute(
                "INSERT OR REPLACE INTO player_competitions "
                "(player_id, season_id, competition_id, competition_name, apps, goals, assists, minutes) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    player_id,
                    season_id,
                    item.get("id"),
                    item.get("name"),
                    item.get("apps", 0),
                    item.get("goals", 0),
                    item.get("assists", 0),
                    item.get("minutes", 0),
                ),
            )

    def commit(self) -> None:
        self.conn.commit()

    def players(self) -> list[sqlite3.Row]:
        return list(self.conn.execute("SELECT * FROM players ORDER BY minutes DESC, goals DESC"))

    def prune_before(self, stamp: str) -> int:
        """Удаляет игроков, которых не было в текущем прогоне."""
        cursor = self.conn.execute(
            "DELETE FROM players WHERE updated_at IS NULL OR updated_at < ?", (stamp,)
        )
        removed = cursor.rowcount or 0
        self.conn.execute(
            "DELETE FROM player_competitions WHERE player_id NOT IN (SELECT id FROM players)"
        )
        self.conn.commit()
        return removed

    def competitions_for(self, player_id: str) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                "SELECT * FROM player_competitions WHERE player_id=? ORDER BY minutes DESC",
                (player_id,),
            )
        )

    def set_meta(self, key: str, value: str) -> None:
        self.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default
