"""Local SQLite persistence for tokens, presence history, feedback, audit logs, and to-dos."""

from __future__ import annotations

import json
import secrets
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from roompulse.schemas import TodoItem


class LocalStore:
    """Thread-safe lightweight SQLite store (100% local)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS kv_store (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS presence_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    prev_state TEXT NOT NULL,
                    new_state TEXT NOT NULL,
                    verification_method TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS habit_feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    card_id TEXT,
                    trigger_type TEXT NOT NULL,
                    action TEXT NOT NULL,
                    label_positive INTEGER NOT NULL,
                    features_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS todos (
                    id TEXT PRIMARY KEY,
                    text TEXT NOT NULL,
                    done INTEGER NOT NULL DEFAULT 0,
                    context_tag TEXT NOT NULL DEFAULT 'general',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS action_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    action TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    executed INTEGER NOT NULL,
                    message TEXT NOT NULL
                );
                """
            )

    def get_or_create_secret(self, key: str, override: str = "", nbytes: int = 24) -> str:
        """Return configured secret or lazily generate & persist one in SQLite."""
        if override:
            return override
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM kv_store WHERE key = ?", (key,)).fetchone()
            if row:
                return str(row["value"])
            val = secrets.token_urlsafe(nbytes)
            conn.execute("INSERT INTO kv_store (key, value) VALUES (?, ?)", (key, val))
            return val

    def log_presence_event(
        self,
        event_type: str,
        prev_state: str,
        new_state: str,
        verification_method: str,
        payload: dict[str, Any],
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO presence_events (ts, event_type, prev_state, new_state, verification_method, payload_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (now, event_type, prev_state, new_state, verification_method, json.dumps(payload)),
            )

    def list_presence_events(self, limit: int = 25) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM presence_events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {
                "id": r["id"],
                "ts": r["ts"],
                "event_type": r["event_type"],
                "prev_state": r["prev_state"],
                "new_state": r["new_state"],
                "verification_method": r["verification_method"],
                "payload": json.loads(r["payload_json"]),
            }
            for r in rows
        ]

    def log_feedback(
        self,
        card_id: str | None,
        trigger_type: str,
        action: str,
        label_positive: int,
        features: dict[str, Any],
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO habit_feedback (ts, card_id, trigger_type, action, label_positive, features_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (now, card_id, trigger_type, action, int(label_positive), json.dumps(features)),
            )

    def count_recent_snoozes(self, hours: int = 24) -> int:
        cutoff = datetime.now(timezone.utc).timestamp() - hours * 3600
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT ts FROM habit_feedback WHERE action IN ('snooze', 'feedback_dismiss')"
            ).fetchall()
        count = 0
        for row in rows:
            try:
                ts = datetime.fromisoformat(row["ts"]).timestamp()
                if ts >= cutoff:
                    count += 1
            except ValueError:
                continue
        return count

    def log_action_audit(self, action: str, mode: str, executed: bool, message: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO action_audit (ts, action, mode, executed, message) VALUES (?, ?, ?, ?, ?)",
                (now, action, mode, int(executed), message),
            )

    def list_action_audit(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM action_audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def list_todos(self) -> list[TodoItem]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM todos ORDER BY created_at DESC").fetchall()
        return [
            TodoItem(
                id=r["id"],
                text=r["text"],
                done=bool(r["done"]),
                context_tag=r["context_tag"],
                created_at=datetime.fromisoformat(r["created_at"]),
            )
            for r in rows
        ]

    def add_todo(self, text: str, context_tag: str = "general") -> TodoItem:
        item = TodoItem(
            id=uuid.uuid4().hex[:10],
            text=text.strip(),
            done=False,
            context_tag=context_tag,
        )
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO todos (id, text, done, context_tag, created_at) VALUES (?, ?, ?, ?, ?)",
                (item.id, item.text, int(item.done), item.context_tag, item.created_at.isoformat()),
            )
        return item

    def update_todo(self, todo_id: str, text: str | None = None, done: bool | None = None) -> TodoItem | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
            if not row:
                return None
            new_text = text.strip() if text is not None else row["text"]
            new_done = int(done) if done is not None else row["done"]
            conn.execute("UPDATE todos SET text = ?, done = ? WHERE id = ?", (new_text, new_done, todo_id))
            return TodoItem(
                id=row["id"],
                text=new_text,
                done=bool(new_done),
                context_tag=row["context_tag"],
                created_at=datetime.fromisoformat(row["created_at"]),
            )

    def delete_todo(self, todo_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
            return cur.rowcount > 0
