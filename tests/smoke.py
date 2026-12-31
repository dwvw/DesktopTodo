"""集成冒烟测试：隔离 TODO_DATA_DIR，无界面运行。用法：python tests/smoke.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 必须在导入 todo_app 前设定数据目录
_WORK = tempfile.mkdtemp(prefix="todo_smoke_", dir=os.getcwd())
os.environ["TODO_DATA_DIR"] = _WORK
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import sqlite3

from PyQt6.QtWidgets import QApplication

from todo_app.config import DB_PATH, ensure_dirs
from todo_app.core.db import SCHEMA_VERSION, TodoDB
from todo_app.core.models import TaskModel
from todo_app.core.proxy import TaskFilterProxy
from todo_app.core.timeparse import next_occurrence
from todo_app.services.backup import backup_database
from todo_app.services.theme import detect_system_theme

app = QApplication(sys.argv)
failures = []


def check(name, cond, detail=""):
    status = "PASS" if cond else "FAIL"
    print(f"[{status}] {name}" + (f"  -> {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def fresh_db():
    ensure_dirs()
    return TodoDB(DB_PATH)


# 1. 全新库迁移 v0 -> v2，包含 ALTER 加列路径
db = fresh_db()
check("fresh db reaches v2",
      db.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION)
cols = {r[1] for r in db.conn.execute("PRAGMA table_info(tasks)")}
check("tasks has repeat columns",
      {"repeat_type", "repeat_interval", "repeat_until", "series_id",
       "occurrence_index"} <= cols)
check("subtasks table exists",
      db.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='subtasks'").fetchone() is not None)
db.close()

# 2. 模拟已有 v1 库 → 升级到 v2，旧数据保留
v1_path = os.path.join(_WORK, "v1.db")
conn = sqlite3.connect(v1_path)
conn.executescript("""
CREATE TABLE tasks (id INTEGER PRIMARY KEY, text TEXT, tag TEXT, remind_time TEXT,
  is_done INTEGER DEFAULT 0, sort_order INTEGER DEFAULT 0,
  created_at TEXT DEFAULT (datetime('now','localtime')),
  completed_at TEXT, last_notified_at TEXT);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
INSERT INTO meta VALUES('user_version','1');
INSERT INTO tasks (text, tag, sort_order) VALUES ('旧任务A','work',0);
""")
conn.commit()
conn.close()
# 用 TodoDB 打开这个 v1 库
db2 = TodoDB(v1_path)
check("v1 db migrates to v2",
      db2.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION)
check("v1 data preserved after migration",
      db2.fetch_all()[0]["text"] == "旧任务A")
db2.close()

# 3. next_occurrence 各规则
check("daily", str(next_occurrence("2026-01-01 09:00", "daily", 1)) == "2026-01-02 09:00:00")
check("weekly", str(next_occurrence("2026-01-01 09:00", "weekly", 1)) == "2026-01-08 09:00:00")
check("monthly", str(next_occurrence("2026-01-31 09:00", "monthly", 1)) == "2026-02-28 09:00:00")
check("yearly", str(next_occurrence("2024-02-29 09:00", "yearly", 1)) == "2025-02-28 09:00:00")
check("weekdays", str(next_occurrence("2026-01-02 09:00", "weekdays", 1)) == "2026-01-05 09:00:00")

# 4. 模型：子任务 / 展开 / 自动完成 / 重复生成 / 级联删除 / 搜索 / 拖拽
ensure_dirs()
db3 = TodoDB(DB_PATH)
model = TaskModel(db3)
proxy = TaskFilterProxy()
proxy.setSourceModel(model)

tid = model.add_task("日报", "work", "2026-12-10 09:00", "daily", 1, "")
model.add_subtask(tid, "写内容")
model.add_subtask(tid, "校对")
check("add_subtask auto-expands", len(model.rows) == 3)
model.toggle_expand(0)
check("collapse hides subtasks", len(model.rows) == 1)
model.toggle_expand(0)
check("expand shows subtasks", len(model.rows) == 3 and model.rows[0].subtotal == 2)

model.set_done(1, True)
check("partial subtasks done keeps parent open",
      model.rows[0].subdone == 1 and not model.rows[0].is_done)
model.set_done(2, True)
check("all subtasks done auto-completes parent", model.rows[0].is_done)

tid2 = model.add_task("站会", "work", "2026-12-10 09:00", "daily", 1, "")
before = len(model.tasks)
model.set_done(model.row_for_id(tid2), True)
occ = [t for t in model.tasks if t["series_id"] == tid2]
check("recurring completion spawns next occurrence",
      len(model.tasks) == before + 1 and len(occ) == 1 and occ[0]["remind_time"] == "2026-12-11 09:00")

model.remove_row(model.row_for_id(tid))
check("deleting task cascades subtasks",
      all(s["task_id"] != tid for s in db3.fetch_all_subtasks()))

t3 = model.add_task("买菜", "life", "", "none", 1, "")
model.add_subtask(t3, "胡萝卜")
model.add_subtask(t3, "牛奶")
proxy.set_search("胡萝卜")
visible = {model.rows[proxy.mapToSource(proxy.index(i, 0)).row()].text
           for i in range(proxy.rowCount())}
check("search: child hit shows parent + matching child only",
      visible == {"买菜", "胡萝卜"})
proxy.set_search("买菜")
visible2 = {model.rows[proxy.mapToSource(proxy.index(i, 0)).row()].text
            for i in range(proxy.rowCount())}
check("search: parent hit shows all children",
      visible2 == {"买菜", "胡萝卜", "牛奶"})
proxy.set_search("")

ta = model.add_task("A", "", "", "none", 1, "")
tb = model.add_task("B", "", "", "none", 1, "")
model.move_task(model.row_for_id(tb), -1)
ids = [t["id"] for t in model.tasks]
check("move_task reorders top-level only", ids.index(tb) < ids.index(ta))

# 5. 备份完整性
bak = backup_database(DB_PATH, os.path.join(_WORK, "backups"))
check("backup created and passes integrity_check", bak is not None)
db3.close()

# 6. 主题探测不抛异常
theme = detect_system_theme()
check("detect_system_theme returns dark/light", theme in ("dark", "light"), theme)

import shutil
shutil.rmtree(_WORK, ignore_errors=True)

print()
if failures:
    print(f"RESULT: {len(failures)} FAILED -> {failures}")
    sys.exit(1)
print("RESULT: ALL PASS")
