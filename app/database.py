"""
База данных MedDoc — SQLite + FTS5 для полнотекстового поиска.
"""

import os
import json
import uuid
import logging
from datetime import datetime

log = logging.getLogger(__name__)

SCHEMA_VERSION = 2


class Database:
    """Управление метаданными документов в SQLite."""

    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        self.db_path = os.path.join(data_dir, "meddoc.db")
        self.conn = None
        self._connect()
        self._migrate()

    def _connect(self):
        import sqlite3
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")

    def _migrate(self):
        c = self.conn.cursor()
        # Проверяем версию схемы
        version = 0
        try:
            row = c.execute("PRAGMA user_version").fetchone()
            version = row[0] if row else 0
        except Exception:
            pass

        if version < 1:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    file_name TEXT NOT NULL,
                    file_type TEXT DEFAULT '',
                    file_size INTEGER DEFAULT 0,
                    file_path TEXT DEFAULT '',
                    doc_type TEXT DEFAULT 'analysis',
                    doc_date TEXT DEFAULT '',
                    patient TEXT DEFAULT '',
                    doctor TEXT DEFAULT '',
                    clinic TEXT DEFAULT '',
                    note TEXT DEFAULT '',
                    ocr_text TEXT DEFAULT '',
                    created_at TEXT DEFAULT (datetime('now','localtime')),
                    updated_at TEXT DEFAULT (datetime('now','localtime'))
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
                    file_name, note, ocr_text, doc_type, patient,
                    content='documents', content_rowid='rowid'
                );
                CREATE TRIGGER IF NOT EXISTS documents_ai AFTER INSERT ON documents BEGIN
                    INSERT INTO documents_fts(rowid, file_name, note, ocr_text, doc_type, patient)
                    VALUES (new.rowid, new.file_name, new.note, new.ocr_text, new.doc_type, new.patient);
                END;
                CREATE TRIGGER IF NOT EXISTS documents_ad AFTER DELETE ON documents BEGIN
                    INSERT INTO documents_fts(documents_fts, rowid, file_name, note, ocr_text, doc_type, patient)
                    VALUES ('delete', old.rowid, old.file_name, old.note, old.ocr_text, old.doc_type, old.patient);
                END;
                CREATE TRIGGER IF NOT EXISTS documents_au AFTER UPDATE ON documents BEGIN
                    INSERT INTO documents_fts(documents_fts, rowid, file_name, note, ocr_text, doc_type, patient)
                    VALUES ('delete', old.rowid, old.file_name, old.note, old.ocr_text, old.doc_type, old.patient);
                    INSERT INTO documents_fts(rowid, file_name, note, ocr_text, doc_type, patient)
                    VALUES (new.rowid, new.file_name, new.note, new.ocr_text, new.doc_type, new.patient);
                END;
            """)
            c.execute("PRAGMA user_version = 1")
            version = 1

        if version < 2:
            # Добавляем колонку ocr_text если её нет
            try:
                c.execute("ALTER TABLE documents ADD COLUMN ocr_text TEXT DEFAULT ''")
            except Exception:
                pass
            c.execute("PRAGMA user_version = 2")
            version = 2

        if version < 3:
            # Добавляем колонки NLP
            try:
                c.execute("ALTER TABLE documents ADD COLUMN nlp_entities TEXT DEFAULT ''")
            except Exception:
                pass
            try:
                c.execute("ALTER TABLE documents ADD COLUMN nlp_summary TEXT DEFAULT ''")
            except Exception:
                pass
            c.execute("PRAGMA user_version = 3")
            version = 3

        if version < 4:
            # Добавляем колонку специализации врача
            try:
                c.execute("ALTER TABLE documents ADD COLUMN doctor_spec TEXT DEFAULT ''")
            except Exception:
                pass
            c.execute("PRAGMA user_version = 4")
            version = 4

        if version < 5:
            # Избранное и теги
            try:
                c.execute("ALTER TABLE documents ADD COLUMN starred INTEGER DEFAULT 0")
            except Exception:
                pass
            try:
                c.execute("ALTER TABLE documents ADD COLUMN tags TEXT DEFAULT ''")
            except Exception:
                pass
            c.execute("PRAGMA user_version = 5")
            version = 5

        self.conn.commit()

    # ─── CRUD ─────────────────────────────────────────────

    def add_document(self, data: dict) -> dict:
        """Добавить документ в базу."""
        doc_id = data.get("id", uuid.uuid4().hex[:12])
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        doc = {
            "id": doc_id,
            "file_name": data.get("file_name", "unknown"),
            "file_type": data.get("file_type", ""),
            "file_size": data.get("file_size", 0),
            "file_path": data.get("file_path", ""),
            "doc_type": data.get("doc_type", "analysis"),
            "doc_date": data.get("doc_date", ""),
            "patient": data.get("patient", ""),
            "doctor": data.get("doctor", ""),
            "clinic": data.get("clinic", ""),
            "note": data.get("note", ""),
            "ocr_text": data.get("ocr_text", ""),
            "nlp_entities": data.get("nlp_entities", ""),
            "nlp_summary": data.get("nlp_summary", ""),
            "doctor_spec": data.get("doctor_spec", ""),
            "starred": data.get("starred", 0),
            "tags": data.get("tags", ""),
            "created_at": now,
            "updated_at": now,
        }
        self.conn.execute("""
            INSERT INTO documents (id, file_name, file_type, file_size, file_path,
                doc_type, doc_date, patient, doctor, clinic, note, ocr_text,
                nlp_entities, nlp_summary, doctor_spec, starred, tags, created_at, updated_at)
            VALUES (:id, :file_name, :file_type, :file_size, :file_path,
                :doc_type, :doc_date, :patient, :doctor, :clinic, :note, :ocr_text,
                :nlp_entities, :nlp_summary, :doctor_spec, :starred, :tags, :created_at, :updated_at)
        """, doc)
        self.conn.commit()
        return doc

    def get_document(self, doc_id: str) -> dict | None:
        """Получить документ по ID."""
        row = self.conn.execute(
            "SELECT * FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        if row:
            return dict(row)
        return None

    def get_all_documents(self) -> list[dict]:
        """Получить все документы."""
        rows = self.conn.execute(
            "SELECT * FROM documents ORDER BY created_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def update_document(self, doc_id: str, updates: dict) -> bool:
        """Обновить поля документа."""
        if not updates:
            return False
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        updates["updated_at"] = now
        set_clause = ", ".join(f"{k}=?" for k in updates)
        values = list(updates.values()) + [doc_id]
        self.conn.execute(
            f"UPDATE documents SET {set_clause} WHERE id=?", values
        )
        self.conn.commit()
        return True

    def delete_document(self, doc_id: str) -> bool:
        """Удалить документ."""
        self.conn.execute("DELETE FROM documents WHERE id=?", (doc_id,))
        self.conn.commit()
        return True

    def search_documents(self, query: str) -> list[dict]:
        """Полнотекстовый поиск по FTS5."""
        if not query.strip():
            return self.get_all_documents()
        # Экранируем спецсимволы FTS5
        q = query.replace('"', '""')
        rows = self.conn.execute("""
            SELECT d.* FROM documents d
            JOIN documents_fts fts ON d.rowid = fts.rowid
            WHERE documents_fts MATCH ?
            ORDER BY rank
        """, (f'"{q}"',)).fetchall()
        return [dict(r) for r in rows]

    def get_statistics(self) -> dict:
        """Статистика по документам."""
        c = self.conn.execute("SELECT COUNT(*) FROM documents").fetchone()
        total = c[0] if c else 0
        c = self.conn.execute("SELECT SUM(file_size) FROM documents").fetchone()
        size = c[0] if c and c[0] else 0
        c = self.conn.execute(
            "SELECT doc_type, COUNT(*) as cnt FROM documents GROUP BY doc_type"
        ).fetchall()
        by_type = {r["doc_type"]: r["cnt"] for r in c} if c else {}
        # OCR status
        c_ocr = self.conn.execute("SELECT COUNT(*) FROM documents WHERE ocr_text IS NOT NULL AND ocr_text != ''").fetchone()
        ocr_done = c_ocr[0] if c_ocr else 0
        # Per month
        c_months = self.conn.execute(
            "SELECT strftime('%Y-%m', created_at) as m, COUNT(*) as cnt FROM documents GROUP BY m ORDER BY m"
        ).fetchall()
        by_month = [{"month": r["m"], "count": r["cnt"]} for r in c_months] if c_months else []
        # Per year
        c_years = self.conn.execute(
            "SELECT strftime('%Y', created_at) as y, COUNT(*) as cnt FROM documents GROUP BY y ORDER BY y"
        ).fetchall()
        by_year = [{"year": r["y"], "count": r["cnt"]} for r in c_years] if c_years else []
        return {
            "total": total,
            "total_size": size,
            "by_type": by_type,
            "ocr_done": ocr_done,
            "ocr_pending": total - ocr_done,
            "by_month": by_month,
            "by_year": by_year,
        }

    def close(self):
        """Закрыть соединение."""
        if self.conn:
            self.conn.close()
