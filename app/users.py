"""
Управление пользователями MedDoc — users.db.

Каждый пользователь создаёт свою учётную запись (username + PIN).
Первый зарегистрировавшийся становится администратором.
Администратор видит всех пользователей и может удалять.
"""

import os
import uuid
import sqlite3
import hashlib
import logging
from datetime import datetime

log = logging.getLogger(__name__)


class UserManager:
    """Управление пользователями: регистрация, вход, администрирование."""

    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        self.db_path = os.path.join(data_dir, "users.db")
        self.conn = None
        self._connect()
        self._init_schema()

    def _connect(self):
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")

    def _init_schema(self):
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                pin_hash TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now','localtime')),
                is_active INTEGER DEFAULT 1
            );
        """)
        self.conn.commit()

    # ─── Хелперы ────────────────────────────────────

    @staticmethod
    def _hash_pin(pin: str) -> str:
        return hashlib.sha256(pin.encode()).hexdigest()

    @staticmethod
    def user_db_name(user_id: str) -> str:
        """Имя файла БД для конкретного пользователя."""
        return f"meddoc_{user_id}.db"

    def user_data_dir(self, user_id: str) -> str:
        """Папка с файлами для конкретного пользователя."""
        d = os.path.join(self.data_dir, user_id)
        os.makedirs(d, exist_ok=True)
        return d

    # ─── Регистрация и вход ─────────────────────────

    def register(self, username: str, pin: str) -> dict:
        """Создать нового пользователя. Первый пользователь — admin."""
        username = username.strip()
        if len(username) < 2:
            raise ValueError("Имя должно быть минимум 2 символа")
        if len(pin) < 4:
            raise ValueError("ПИН должен быть минимум 4 символа")

        existing = self.conn.execute(
            "SELECT id FROM users WHERE username=?", (username,)
        ).fetchone()
        if existing:
            raise ValueError(f"Пользователь '{username}' уже существует")

        # Первый регистрирующийся — admin
        is_first = self.conn.execute("SELECT COUNT(*) as cnt FROM users").fetchone()["cnt"] == 0
        role = "admin" if is_first else "user"

        user_id = str(uuid.uuid4())[:8]
        pin_hash = self._hash_pin(pin)
        self.conn.execute(
            "INSERT INTO users (id, username, role, pin_hash) VALUES (?, ?, ?, ?)",
            (user_id, username, role, pin_hash),
        )
        self.conn.commit()

        # Создаём папку пользователя
        self.user_data_dir(user_id)

        log.info("User registered: %s (id=%s, role=%s)", username, user_id, role)
        return {"id": user_id, "username": username, "role": role}

    def login(self, username: str, pin: str) -> dict | None:
        """Проверить ПИН пользователя. Вернуть данные пользователя или None."""
        row = self.conn.execute(
            "SELECT * FROM users WHERE username=? AND is_active=1", (username,)
        ).fetchone()
        if row and row["pin_hash"] == self._hash_pin(pin):
            return dict(row)
        return None

    def get_user(self, user_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        return dict(row) if row else None

    # ─── Администрирование ──────────────────────────

    def get_all_users(self) -> list[dict]:
        """Список всех пользователей (для admin)."""
        rows = self.conn.execute(
            "SELECT id, username, role, created_at, is_active FROM users ORDER BY created_at"
        ).fetchall()
        return [dict(r) for r in rows]

    def delete_user(self, user_id: str) -> bool:
        """Удалить пользователя по id (admin нельзя удалить)."""
        c = self.conn.execute(
            "DELETE FROM users WHERE id=? AND role!='admin'", (user_id,)
        )
        self.conn.commit()
        return c.rowcount > 0

    def get_admin(self) -> dict | None:
        """Вернуть admin-пользователя."""
        row = self.conn.execute("SELECT * FROM users WHERE role='admin'").fetchone()
        return dict(row) if row else None

    def user_count(self) -> int:
        row = self.conn.execute("SELECT COUNT(*) as cnt FROM users WHERE is_active=1").fetchone()
        return row["cnt"] if row else 0
