"""Lightweight SQLite WAL database (pokepet.db in XDG data dir on Linux, %LOCALAPPDATA%\\pokepet on Windows) (#93)."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from . import DB_PATH, get_db_path

_INITIAL_DB_PATH = DB_PATH


def default_db_path() -> Path:
    """Resolve the active SQLite database path dynamically for Linux/Windows while honoring test patches."""
    if DB_PATH != _INITIAL_DB_PATH:
        return DB_PATH
    return get_db_path()

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS pokedex (
    entry_id TEXT PRIMARY KEY,
    dex INTEGER NOT NULL,
    form TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL,
    is_shiny INTEGER NOT NULL DEFAULT 0,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL,
    encounters INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    entry_id TEXT NOT NULL,
    dex INTEGER NOT NULL,
    form TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL,
    is_shiny INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'spawn'
);

CREATE TABLE IF NOT EXISTS shiny_stats (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS teams (
    name TEXT PRIMARY KEY,
    entries_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS pc_box (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id TEXT NOT NULL,
    dex INTEGER NOT NULL,
    form TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL,
    is_shiny INTEGER NOT NULL DEFAULT 0,
    ultra_shiny INTEGER NOT NULL DEFAULT 0,
    nickname TEXT NOT NULL DEFAULT '',
    friendship INTEGER NOT NULL DEFAULT 0,
    everstone INTEGER NOT NULL DEFAULT 0,
    caught_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS favorites (
    dedup_key TEXT PRIMARY KEY,
    entry_id TEXT NOT NULL,
    display_name TEXT NOT NULL,
    added_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS blacklist (
    dedup_key TEXT PRIMARY KEY,
    entry_id TEXT NOT NULL,
    display_name TEXT NOT NULL,
    added_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS friendship (
    dedup_key TEXT PRIMARY KEY,
    points INTEGER NOT NULL DEFAULT 0,
    total_seconds REAL NOT NULL DEFAULT 0.0,
    everstone INTEGER NOT NULL DEFAULT 0,
    nickname TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS session_state (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_history_ts ON history(ts DESC);
CREATE INDEX IF NOT EXISTS idx_pokedex_dex ON pokedex(dex);
"""


class PokepetDB:
    """Thread-safe SQLite WAL storage for Pokédex, history, teams, PC box, favorites, and session."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = default_db_path() if db_path is None else Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._conn.executescript(SCHEMA_SQL)
        self._conn.commit()

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass

    def journal_mode(self) -> str:
        row = self._conn.execute("PRAGMA journal_mode;").fetchone()
        return str(row[0]).lower() if row else ""

    # --- Pokédex, History & Shiny Hunting Stats ---

    def record_encounter(
        self,
        entry: dict[str, Any],
        source: str = "spawn",
        ts: float | None = None,
    ) -> None:
        now = time.time() if ts is None else ts
        entry_id = str(entry["id"])
        dex = int(entry["dex"])
        form = str(entry.get("form") or "")
        display_name = str(entry["display_name"])
        is_shiny = 1 if entry.get("is_shiny") else 0

        with self._conn:
            self._conn.execute(
                """
                INSERT INTO pokedex (entry_id, dex, form, display_name, is_shiny, first_seen, last_seen, encounters)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                ON CONFLICT(entry_id) DO UPDATE SET
                    last_seen = excluded.last_seen,
                    encounters = pokedex.encounters + 1
                """,
                (entry_id, dex, form, display_name, is_shiny, now, now),
            )
            self._conn.execute(
                """
                INSERT INTO history (ts, entry_id, dex, form, display_name, is_shiny, source)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (now, entry_id, dex, form, display_name, is_shiny, source),
            )
            total = self._get_stat_int("total_encounters", 0) + 1
            self._set_stat("total_encounters", str(total))
            if is_shiny:
                since = self._get_stat_int("encounters_since_shiny", 0) + 1
                longest = max(self._get_stat_int("longest_phase", 0), since)
                shinies = self._get_stat_int("total_shinies", 0) + 1
                self._set_stat("longest_phase", str(longest))
                self._set_stat("encounters_since_shiny", "0")
                self._set_stat("total_shinies", str(shinies))
            else:
                since = self._get_stat_int("encounters_since_shiny", 0) + 1
                longest = max(self._get_stat_int("longest_phase", 0), since)
                self._set_stat("encounters_since_shiny", str(since))
                self._set_stat("longest_phase", str(longest))

    def _get_stat_int(self, key: str, default: int = 0) -> int:
        row = self._conn.execute("SELECT value FROM shiny_stats WHERE key = ?", (key,)).fetchone()
        if not row:
            return default
        try:
            return int(row["value"])
        except ValueError:
            return default

    def _set_stat(self, key: str, value: str) -> None:
        self._conn.execute(
            "INSERT INTO shiny_stats (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def get_history(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT id, ts, entry_id, dex, form, display_name, is_shiny, source FROM history ORDER BY id DESC LIMIT ?",
            (max(1, int(limit)),),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_pokedex(self, shiny_only: bool = False) -> list[dict[str, Any]]:
        if shiny_only:
            rows = self._conn.execute(
                "SELECT * FROM pokedex WHERE is_shiny = 1 ORDER BY dex ASC, entry_id ASC"
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM pokedex ORDER BY dex ASC, entry_id ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def get_shiny_stats(self) -> dict[str, Any]:
        total = self._get_stat_int("total_encounters", 0)
        shinies = self._get_stat_int("total_shinies", 0)
        since = self._get_stat_int("encounters_since_shiny", 0)
        longest = self._get_stat_int("longest_phase", 0)
        shiny_rows = self._conn.execute(
            "SELECT ts, entry_id, display_name, source FROM history WHERE is_shiny = 1 ORDER BY id DESC LIMIT 50"
        ).fetchall()
        return {
            "total_encounters": total,
            "total_shinies": shinies,
            "encounters_since_shiny": since,
            "longest_phase": longest,
            "observed_rate": (shinies / total) if total > 0 else 0.0,
            "recent_shinies": [dict(r) for r in shiny_rows],
        }

    # --- Favorites & Blacklist ---

    def add_favorite(self, dedup_key: str, entry_id: str, display_name: str) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO favorites (dedup_key, entry_id, display_name, added_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(dedup_key) DO UPDATE SET entry_id = excluded.entry_id, display_name = excluded.display_name
                """,
                (dedup_key, entry_id, display_name, time.time()),
            )

    def remove_favorite(self, dedup_key: str) -> int:
        with self._conn:
            cur = self._conn.execute("DELETE FROM favorites WHERE dedup_key = ?", (dedup_key,))
            return cur.rowcount

    def list_favorites(self) -> list[dict[str, Any]]:
        return [
            dict(r)
            for r in self._conn.execute("SELECT * FROM favorites ORDER BY added_at ASC").fetchall()
        ]

    def add_blacklist(self, dedup_key: str, entry_id: str, display_name: str) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO blacklist (dedup_key, entry_id, display_name, added_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(dedup_key) DO UPDATE SET entry_id = excluded.entry_id, display_name = excluded.display_name
                """,
                (dedup_key, entry_id, display_name, time.time()),
            )

    def remove_blacklist(self, dedup_key: str) -> int:
        with self._conn:
            cur = self._conn.execute("DELETE FROM blacklist WHERE dedup_key = ?", (dedup_key,))
            return cur.rowcount

    def list_blacklist(self) -> list[dict[str, Any]]:
        return [
            dict(r)
            for r in self._conn.execute("SELECT * FROM blacklist ORDER BY added_at ASC").fetchall()
        ]

    # --- Teams, PC Box, Friendship & Session ---

    def save_team(self, name: str, entry_ids: list[str]) -> None:
        now = time.time()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO teams (name, entries_json, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET entries_json = excluded.entries_json, updated_at = excluded.updated_at
                """,
                (name, json.dumps(entry_ids), now, now),
            )

    def load_team(self, name: str) -> list[str] | None:
        row = self._conn.execute("SELECT entries_json FROM teams WHERE name = ?", (name,)).fetchone()
        if not row:
            return None
        return [str(x) for x in json.loads(row["entries_json"])]

    def list_teams(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT name, entries_json, updated_at FROM teams ORDER BY name ASC").fetchall()
        return [
            {"name": r["name"], "entries": json.loads(r["entries_json"]), "updated_at": r["updated_at"]}
            for r in rows
        ]

    def delete_team(self, name: str) -> int:
        with self._conn:
            return self._conn.execute("DELETE FROM teams WHERE name = ?", (name,)).rowcount

    def add_pc_pokemon(
        self,
        entry: dict[str, Any],
        nickname: str = "",
        ultra_shiny: bool = False,
    ) -> int:
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO pc_box (entry_id, dex, form, display_name, is_shiny, ultra_shiny, nickname, caught_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(entry["id"]),
                    int(entry["dex"]),
                    str(entry.get("form") or ""),
                    str(entry["display_name"]),
                    1 if entry.get("is_shiny") else 0,
                    1 if ultra_shiny else 0,
                    nickname,
                    time.time(),
                ),
            )
            return int(cur.lastrowid or 0)

    def list_pc_box(self) -> list[dict[str, Any]]:
        return [
            dict(r) for r in self._conn.execute("SELECT * FROM pc_box ORDER BY id ASC").fetchall()
        ]

    def rename_pc_pokemon(self, box_id: int, nickname: str) -> int:
        with self._conn:
            return self._conn.execute(
                "UPDATE pc_box SET nickname = ? WHERE id = ?",
                (nickname, box_id),
            ).rowcount

    def release_pc_pokemon(self, box_id: int) -> int:
        with self._conn:
            return self._conn.execute("DELETE FROM pc_box WHERE id = ?", (box_id,)).rowcount

    def get_friendship(self, dedup_key: str) -> dict[str, Any]:
        row = self._conn.execute("SELECT * FROM friendship WHERE dedup_key = ?", (dedup_key,)).fetchone()
        if row:
            return dict(row)
        return {
            "dedup_key": dedup_key,
            "points": 0,
            "total_seconds": 0.0,
            "everstone": 0,
            "nickname": "",
        }

    def update_friendship(
        self,
        dedup_key: str,
        add_points: int = 0,
        add_seconds: float = 0.0,
        everstone: bool | None = None,
        nickname: str | None = None,
    ) -> dict[str, Any]:
        cur = self.get_friendship(dedup_key)
        points = max(0, min(255, int(cur["points"]) + add_points))
        secs = max(0.0, float(cur["total_seconds"]) + add_seconds)
        ev = int(cur["everstone"]) if everstone is None else (1 if everstone else 0)
        nick = str(cur["nickname"]) if nickname is None else nickname
        now = time.time()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO friendship (dedup_key, points, total_seconds, everstone, nickname, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(dedup_key) DO UPDATE SET
                    points = excluded.points,
                    total_seconds = excluded.total_seconds,
                    everstone = excluded.everstone,
                    nickname = excluded.nickname,
                    updated_at = excluded.updated_at
                """,
                (dedup_key, points, secs, ev, nick, now),
            )
        return self.get_friendship(dedup_key)

    def save_session(self, key: str, value: dict[str, Any]) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO session_state (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                """,
                (key, json.dumps(value, ensure_ascii=False), time.time()),
            )

    def load_session(self, key: str) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT value_json FROM session_state WHERE key = ?", (key,)).fetchone()
        if not row:
            return None
        try:
            data = json.loads(row["value_json"])
            return data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            return None
