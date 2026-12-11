"""SQLite storage: users (anonymous), rooms, messages. One connection, guarded by a lock."""
import hashlib
import os
import secrets
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, nickname TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS rooms (key TEXT PRIMARY KEY, title TEXT NOT NULL, kind TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, room_key TEXT NOT NULL, user_id INTEGER NOT NULL, nickname TEXT NOT NULL,
  text TEXT NOT NULL, spoiler INTEGER NOT NULL DEFAULT 0, position_sec REAL, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS match_cache (cache_key TEXT PRIMARY KEY, value TEXT NOT NULL, ts REAL NOT NULL);
CREATE INDEX IF NOT EXISTS msg_room ON messages(room_key, id);
"""


CACHE_MAX_AGE = 30 * 86400
ROOM_MAX_AGE = 7 * 86400


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class DB:
    def __init__(self, path: str | None = None):
        path = path or os.environ.get("CC_DB", "data/cc.sqlite")
        if path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._c = sqlite3.connect(path, check_same_thread=False)
        self._c.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._c.executescript(SCHEMA)

    def create_user(self, nickname: str) -> tuple[int, str]:
        token = secrets.token_urlsafe(32)
        with self._lock:
            cur = self._c.execute("INSERT INTO users(nickname, token_hash, created) VALUES (?,?,?)", (nickname, _h(token), time.time()))
            self._c.commit()
            return cur.lastrowid, token

    def user_by_token(self, token: str) -> sqlite3.Row | None:
        with self._lock:
            return self._c.execute("SELECT id, nickname FROM users WHERE token_hash=?", (_h(token),)).fetchone()

    def ensure_room(self, key: str, title: str, kind: str) -> None:
        with self._lock:
            self._c.execute("INSERT OR IGNORE INTO rooms(key, title, kind, created) VALUES (?,?,?,?)", (key, title, kind, time.time()))
            self._c.commit()

    def room(self, key: str) -> sqlite3.Row | None:
        with self._lock:
            return self._c.execute("SELECT key, title, kind FROM rooms WHERE key=?", (key,)).fetchone()

    def rename_user(self, user_id: int, nickname: str) -> None:
        with self._lock:
            self._c.execute("UPDATE users SET nickname=? WHERE id=?", (nickname, user_id))
            self._c.commit()

    def add_message(self, room_key: str, user_id: int, nickname: str, text: str, spoiler: bool, position_sec: float | None) -> dict:
        ts = time.time()
        with self._lock:
            cur = self._c.execute(
                "INSERT INTO messages(room_key,user_id,nickname,text,spoiler,position_sec,ts) VALUES (?,?,?,?,?,?,?)",
                (room_key, user_id, nickname, text, int(spoiler), position_sec, ts))
            self._c.commit()
        return {"id": cur.lastrowid, "userId": user_id, "user": nickname, "text": text, "spoiler": spoiler, "positionSec": position_sec, "ts": ts}

    def last_messages(self, room_key: str, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._c.execute("SELECT id,user_id,nickname,text,spoiler,position_sec,ts FROM messages WHERE room_key=? ORDER BY id DESC LIMIT ?",
                                   (room_key, limit)).fetchall()
        return [{"id": r["id"], "userId": r["user_id"], "user": r["nickname"], "text": r["text"], "spoiler": bool(r["spoiler"]),
                 "positionSec": r["position_sec"], "ts": r["ts"]} for r in reversed(rows)]

    def cache_get(self, key: str) -> tuple[str, float] | None:
        with self._lock:
            r = self._c.execute("SELECT value, ts FROM match_cache WHERE cache_key=?", (key,)).fetchone()
        return (r["value"], r["ts"]) if r else None

    def cache_set(self, key: str, value: str, ts: float | None = None) -> None:
        with self._lock:
            self._c.execute("INSERT OR REPLACE INTO match_cache(cache_key, value, ts) VALUES (?,?,?)", (key, value, ts or time.time()))
            self._c.commit()

    def room_keys(self) -> list[str]:
        with self._lock:
            return [r["key"] for r in self._c.execute("SELECT key FROM rooms")]

    def delete_room(self, key: str) -> None:
        with self._lock:
            self._c.execute("DELETE FROM messages WHERE room_key=?", (key,))
            self._c.execute("DELETE FROM rooms WHERE key=?", (key,))
            self._c.commit()

    def prune(self, now: float, keep_rooms: set[str] = frozenset()) -> None:
        """Drop stale cache rows and abandoned empty rooms (never ones with messages or live presence)."""
        with self._lock:
            self._c.execute("DELETE FROM match_cache WHERE ts < ?", (now - CACHE_MAX_AGE,))
            old = [r["key"] for r in self._c.execute(
                "SELECT key FROM rooms WHERE created < ? AND key NOT IN (SELECT room_key FROM messages)", (now - ROOM_MAX_AGE,))]
            self._c.executemany("DELETE FROM rooms WHERE key=?", [(k,) for k in old if k not in keep_rooms])
            self._c.commit()
