import json
import logging
import sqlite3
from pathlib import Path

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 2


class TodoDB:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), timeout=10)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self._migrate()

    def _migrate(self) -> None:
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version >= SCHEMA_VERSION:
            return
        logger.info("数据库迁移开始: v%s -> v%s", version, SCHEMA_VERSION)
        migrations = {1: self._migration_v1, 2: self._migration_v2}
        for target in range(version + 1, SCHEMA_VERSION + 1):
            try:
                with self.conn:
                    migrations[target](self.conn)
                    self.conn.execute(f"PRAGMA user_version = {target}")
            except sqlite3.Error as exc:
                logger.exception("数据库迁移失败于 v%s: %s", target, exc)
                raise
        logger.info("数据库迁移完成: v%s", SCHEMA_VERSION)

    @staticmethod
    def _migration_v1(conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                text             TEXT    NOT NULL,
                tag              TEXT    NOT NULL DEFAULT '',
                remind_time      TEXT    NOT NULL DEFAULT '',
                is_done          INTEGER NOT NULL DEFAULT 0,
                sort_order       INTEGER NOT NULL DEFAULT 0,
                created_at       TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
                completed_at     TEXT,
                last_notified_at TEXT
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_order ON tasks(sort_order, id)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )

    @staticmethod
    def _migration_v2(conn: sqlite3.Connection) -> None:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(tasks)")}
        additions = [
            ("repeat_type", "TEXT NOT NULL DEFAULT 'none'"),
            ("repeat_interval", "INTEGER NOT NULL DEFAULT 1"),
            ("repeat_until", "TEXT NOT NULL DEFAULT ''"),
            ("series_id", "INTEGER"),
            ("occurrence_index", "INTEGER NOT NULL DEFAULT 0"),
        ]
        for name, ddl in additions:
            if name not in cols:
                conn.execute(f"ALTER TABLE tasks ADD COLUMN {name} {ddl}")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS subtasks (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id    INTEGER NOT NULL,
                text       TEXT    NOT NULL,
                is_done    INTEGER NOT NULL DEFAULT 0,
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_subtasks_task ON subtasks(task_id, sort_order)")

    def get_meta(self, key: str, default: str | None = None):
        row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value)
            )

    def count_tasks(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]

    def fetch_all(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, text, tag, remind_time, is_done, sort_order, "
            "created_at, completed_at, last_notified_at, "
            "repeat_type, repeat_interval, repeat_until, series_id, occurrence_index "
            "FROM tasks ORDER BY sort_order ASC, id ASC"
        ).fetchall()
        return [dict(row) for row in rows]

    def add_task(self, text: str, tag: str = "", remind_time: str = "",
                 repeat_type: str = "none", repeat_interval: int = 1,
                 repeat_until: str = "") -> int:
        cursor = self.conn.execute(
            "INSERT INTO tasks (text, tag, remind_time, is_done, sort_order, "
            "repeat_type, repeat_interval, repeat_until, series_id, occurrence_index) "
            "VALUES (?, ?, ?, 0, COALESCE((SELECT MAX(sort_order) + 1 FROM tasks), 0), "
            "?, ?, ?, NULL, 0)",
            (text, tag, remind_time, repeat_type, repeat_interval, repeat_until),
        )
        self.conn.commit()
        logger.debug("新增任务 id=%s text=%s", cursor.lastrowid, text)
        return cursor.lastrowid

    def delete_task(self, task_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            self._renumber()
        logger.debug("删除任务 id=%s", task_id)

    def set_done(self, task_id: int, done: bool) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE tasks SET is_done = ?, "
                "completed_at = CASE WHEN ? = 1 THEN datetime('now', 'localtime') ELSE NULL END "
                "WHERE id = ?",
                (1 if done else 0, 1 if done else 0, task_id),
            )
        logger.debug("任务状态 id=%s done=%s", task_id, done)

    def update_task(self, task_id: int, text: str, tag: str, remind_time: str) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE tasks SET text = ?, tag = ?, remind_time = ?, "
                "last_notified_at = NULL WHERE id = ?",
                (text, tag, remind_time, task_id),
            )
        logger.debug("更新任务 id=%s", task_id)

    def mark_notified(self, task_id: int) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE tasks SET last_notified_at = datetime('now', 'localtime') WHERE id = ?",
                (task_id,),
            )

    def save_order(self, ordered_ids: list[int]) -> None:
        with self.conn:
            self.conn.executemany(
                "UPDATE tasks SET sort_order = ? WHERE id = ?",
                [(index, task_id) for index, task_id in enumerate(ordered_ids)],
            )
        logger.debug("排序已落库: %s", ordered_ids)

    def _renumber(self) -> None:
        rows = self.conn.execute(
            "SELECT id FROM tasks ORDER BY sort_order ASC, id ASC"
        ).fetchall()
        self.conn.executemany(
            "UPDATE tasks SET sort_order = ? WHERE id = ?",
            [(index, row["id"]) for index, row in enumerate(rows)],
        )

    def import_legacy_json(self, json_path: Path) -> int:
        if self.get_meta("json_migrated") == "1":
            return 0
        if self.count_tasks() > 0:
            self.set_meta("json_migrated", "1")
            return 0
        path = Path(json_path)
        if not path.exists():
            self.set_meta("json_migrated", "1")
            return 0
        try:
            with open(path, "r", encoding="utf-8") as file:
                items = json.load(file)
        except (OSError, ValueError) as exc:
            logger.error("读取旧 JSON 失败: %s", exc)
            return 0
        if not isinstance(items, list):
            return 0
        count = 0
        with self.conn:
            for index, item in enumerate(items):
                if not isinstance(item, dict):
                    continue
                text = str(item.get("text", "")).strip()
                if not text:
                    continue
                remind_time = str(item.get("time") or item.get("remind_time") or "")
                tag = str(item.get("tag") or "")
                done = 1 if (item.get("done") or item.get("is_done")) else 0
                self.conn.execute(
                    "INSERT INTO tasks (text, tag, remind_time, is_done, sort_order, completed_at) "
                    "VALUES (?, ?, ?, ?, ?, CASE WHEN ? = 1 THEN datetime('now', 'localtime') ELSE NULL END)",
                    (text, tag, remind_time, done, index, done),
                )
                count += 1
            self.conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('json_migrated', '1')"
            )
        logger.info("旧 JSON 数据导入完成: %s 条", count)
        return count

    def update_task_repeat(self, task_id: int, repeat_type: str, repeat_interval: int,
                           repeat_until: str, series_id=None, occurrence_index: int = 0) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE tasks SET repeat_type=?, repeat_interval=?, repeat_until=?, "
                "series_id=?, occurrence_index=? WHERE id=?",
                (repeat_type, repeat_interval, repeat_until, series_id, occurrence_index, task_id),
            )

    def insert_occurrence(self, text: str, tag: str, remind_time: str, sort_order: int,
                          repeat_type: str, repeat_interval: int, repeat_until: str,
                          series_id, occurrence_index: int) -> int:
        cur = self.conn.execute(
            "INSERT INTO tasks (text, tag, remind_time, is_done, sort_order, "
            "repeat_type, repeat_interval, repeat_until, series_id, occurrence_index) "
            "VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?)",
            (text, tag, remind_time, sort_order, repeat_type, repeat_interval,
             repeat_until, series_id, occurrence_index),
        )
        self.conn.commit()
        return cur.lastrowid

    def fetch_all_subtasks(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, task_id, text, is_done, sort_order FROM subtasks "
            "ORDER BY task_id ASC, sort_order ASC, id ASC"
        ).fetchall()
        return [dict(row) for row in rows]

    def add_subtask(self, task_id: int, text: str) -> int:
        cur = self.conn.execute(
            "INSERT INTO subtasks (task_id, text, is_done, sort_order) "
            "VALUES (?, ?, 0, COALESCE((SELECT MAX(sort_order)+1 FROM subtasks WHERE task_id=?), 0))",
            (task_id, text, task_id),
        )
        self.conn.commit()
        return cur.lastrowid

    def delete_subtask(self, subtask_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM subtasks WHERE id=?", (subtask_id,))

    def set_subtask_done(self, subtask_id: int, done: bool) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE subtasks SET is_done=? WHERE id=?",
                (1 if done else 0, subtask_id),
            )

    def update_subtask(self, subtask_id: int, text: str) -> None:
        with self.conn:
            self.conn.execute("UPDATE subtasks SET text=? WHERE id=?", (text, subtask_id))

    def close(self) -> None:
        try:
            self.conn.close()
        except sqlite3.Error:
            pass
