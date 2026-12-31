import json
import logging
from dataclasses import dataclass

from PyQt6.QtCore import QAbstractListModel, QMimeData, QModelIndex, Qt, pyqtSignal

from todo_app.core.db import TodoDB
from todo_app.core.timeparse import next_occurrence

MIME_TYPE = "application/x-desktop-todo-rows"
logger = logging.getLogger(__name__)


@dataclass
class TaskRow:
    kind: str          # 'task' | 'subtask'
    id: int            # 自身 id（任务 id 或子任务 id）
    task_id: int       # 所属顶层任务 id
    parent_id: int     # 0 表示顶层任务，否则为父任务 id
    depth: int
    text: str
    tag: str = ""
    remind_time: str = ""
    is_done: bool = False
    sort_order: int = 0
    repeat_type: str = "none"
    repeat_interval: int = 1
    repeat_until: str = ""
    expanded: bool = False
    subtotal: int = 0
    subdone: int = 0


class TaskModel(QAbstractListModel):
    IdRole = Qt.ItemDataRole.UserRole + 1
    DoneRole = Qt.ItemDataRole.UserRole + 2
    TagRole = Qt.ItemDataRole.UserRole + 3
    TimeRole = Qt.ItemDataRole.UserRole + 4
    SortRole = Qt.ItemDataRole.UserRole + 5
    TaskIdRole = Qt.ItemDataRole.UserRole + 6
    KindRole = Qt.ItemDataRole.UserRole + 7
    ParentIdRole = Qt.ItemDataRole.UserRole + 8
    DepthRole = Qt.ItemDataRole.UserRole + 9
    ExpandedRole = Qt.ItemDataRole.UserRole + 10
    SubtotalRole = Qt.ItemDataRole.UserRole + 11
    SubdoneRole = Qt.ItemDataRole.UserRole + 12
    RepeatRole = Qt.ItemDataRole.UserRole + 13

    orderChanged = pyqtSignal(list)

    def __init__(self, db: TodoDB, parent=None):
        super().__init__(parent)
        self.db = db
        self.tasks: list[dict] = []
        self._subtasks: list[dict] = []
        self._subtasks_by_task: dict[int, list[dict]] = {}
        self._expanded: set[int] = set()
        self.rows: list[TaskRow] = []
        self.reload()

    # ---------- 内部：构建扁平行 ----------
    def _index_subtasks(self) -> None:
        self._subtasks_by_task = {}
        for s in self._subtasks:
            self._subtasks_by_task.setdefault(s["task_id"], []).append(s)

    def _rebuild_rows(self) -> None:
        rows: list[TaskRow] = []
        for task in self.tasks:
            subs = self._subtasks_by_task.get(task["id"], [])
            total = len(subs)
            done = sum(1 for s in subs if s["is_done"])
            expanded = task["id"] in self._expanded and total > 0
            rows.append(TaskRow(
                kind="task", id=task["id"], task_id=task["id"], parent_id=0, depth=0,
                text=task["text"], tag=task.get("tag") or "",
                remind_time=task.get("remind_time") or "",
                is_done=bool(task["is_done"]), sort_order=task["sort_order"],
                repeat_type=task.get("repeat_type") or "none",
                repeat_interval=int(task.get("repeat_interval") or 1),
                repeat_until=task.get("repeat_until") or "",
                expanded=expanded, subtotal=total, subdone=done,
            ))
            if expanded:
                for s in subs:
                    rows.append(TaskRow(
                        kind="subtask", id=s["id"], task_id=task["id"],
                        parent_id=task["id"], depth=1, text=s["text"],
                        is_done=bool(s["is_done"]), sort_order=s["sort_order"],
                    ))
        self.rows = rows

    def _task_index_at_flat(self, flat_row: int) -> int:
        """返回 flat_row 之前（含）出现的顶层任务数量，即顶层插入位置。"""
        return sum(1 for r in self.rows[:flat_row] if r.kind == "task")

    # ---------- 模型接口 ----------
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        r = self.rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return r.text
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{r.text}\n{r.remind_time}".strip()
        if role == self.IdRole:
            return r.id
        if role == self.DoneRole:
            return r.is_done
        if role == self.TagRole:
            return r.tag
        if role == self.TimeRole:
            return r.remind_time
        if role == self.SortRole:
            return r.sort_order
        if role == self.TaskIdRole:
            return r.task_id
        if role == self.KindRole:
            return r.kind
        if role == self.ParentIdRole:
            return r.parent_id
        if role == self.DepthRole:
            return r.depth
        if role == self.ExpandedRole:
            return r.expanded
        if role == self.SubtotalRole:
            return r.subtotal
        if role == self.SubdoneRole:
            return r.subdone
        if role == self.RepeatRole:
            return r.repeat_type
        return None

    def flags(self, index):
        base = super().flags(index)
        if index.isValid():
            if 0 <= index.row() < len(self.rows) and self.rows[index.row()].kind == "task":
                base |= Qt.ItemFlag.ItemIsDragEnabled
            base |= Qt.ItemFlag.ItemIsDropEnabled
            return base
        return base | Qt.ItemFlag.ItemIsDropEnabled

    def supportedDragActions(self):
        return Qt.DropAction.MoveAction

    def supportedDropActions(self):
        return Qt.DropAction.MoveAction

    def mimeTypes(self):
        return [MIME_TYPE]

    def mimeData(self, indexes):
        ids = []
        for index in indexes:
            if not index.isValid():
                continue
            row = index.row()
            if 0 <= row < len(self.rows) and self.rows[row].kind == "task":
                ids.append(self.rows[row].id)
        ids = list(dict.fromkeys(ids))
        if not ids:
            return QMimeData()
        mime = QMimeData()
        mime.setData(MIME_TYPE, json.dumps({"ids": ids}).encode("utf-8"))
        return mime

    def dropMimeData(self, data, action, row, column, parent):
        if action == Qt.DropAction.IgnoreAction:
            return False
        if not data.hasFormat(MIME_TYPE):
            return False
        try:
            payload = json.loads(bytes(data.data(MIME_TYPE)).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return False
        ids = [i for i in payload.get("ids", []) if any(t["id"] == i for t in self.tasks)]
        if not ids:
            return False

        if row != -1:
            dest = self._task_index_at_flat(row)
        elif parent.isValid():
            dest = self._task_index_at_flat(parent.row() + 1)
        else:
            dest = len(self.tasks)
        dest = max(0, min(dest, len(self.tasks)))

        moving_ids = set(ids)
        moving = [t for t in self.tasks if t["id"] in moving_ids]
        remaining = [t for t in self.tasks if t["id"] not in moving_ids]
        before_dest = sum(1 for i, t in enumerate(self.tasks) if t["id"] in moving_ids and i < dest)
        insert_at = max(0, min(dest - before_dest, len(remaining)))
        new_tasks = remaining[:insert_at] + moving + remaining[insert_at:]
        new_ids = [t["id"] for t in new_tasks]

        if new_ids == [t["id"] for t in self.tasks]:
            return True
        try:
            self.db.save_order(new_ids)
        except Exception:
            logger.exception("拖拽排序落库失败")
            return False
        self.reload()
        self.orderChanged.emit([t["id"] for t in moving])
        return True

    # ---------- 业务操作 ----------
    def reload(self) -> None:
        self.beginResetModel()
        self.tasks = self.db.fetch_all()
        self._subtasks = self.db.fetch_all_subtasks()
        self._index_subtasks()
        self._rebuild_rows()
        self.endResetModel()

    def add_task(self, text: str, tag: str = "", remind_time: str = "",
                 repeat_type: str = "none", repeat_interval: int = 1,
                 repeat_until: str = "") -> int:
        task_id = self.db.add_task(text, tag, remind_time, repeat_type,
                                   repeat_interval, repeat_until)
        self.reload()
        return task_id

    def add_subtask(self, task_id: int, text: str) -> int:
        sid = self.db.add_subtask(task_id, text)
        self._expanded.add(task_id)
        self.reload()
        return sid

    def remove_row(self, row: int) -> None:
        if not 0 <= row < len(self.rows):
            return
        r = self.rows[row]
        if r.kind == "task":
            self.db.delete_task(r.id)
        else:
            self.db.delete_subtask(r.id)
        self.reload()

    def remove_by_own_id(self, own_id: int) -> None:
        row = self.row_for_own_id(own_id)
        if row >= 0:
            self.remove_row(row)

    def row_for_own_id(self, own_id: int) -> int:
        for i, r in enumerate(self.rows):
            if r.id == own_id:
                return i
        return -1

    def row_for_id(self, task_id: int) -> int:
        """返回顶层任务 id 对应的扁平行号（用于编辑定位）。"""
        for i, r in enumerate(self.rows):
            if r.kind == "task" and r.id == task_id:
                return i
        return -1

    def toggle_expand(self, row: int) -> None:
        if not 0 <= row < len(self.rows):
            return
        r = self.rows[row]
        if r.kind != "task" or r.subtotal == 0:
            return
        task_id = r.id
        subs = self._subtasks_by_task.get(task_id, [])
        if task_id in self._expanded:
            self.beginRemoveRows(QModelIndex(), row + 1, row + len(subs))
            self._expanded.discard(task_id)
            self._rebuild_rows()
            self.endRemoveRows()
        else:
            self.beginInsertRows(QModelIndex(), row + 1, row + len(subs))
            self._expanded.add(task_id)
            self._rebuild_rows()
            self.endInsertRows()
        idx = self.index(row)
        self.dataChanged.emit(idx, idx, [self.ExpandedRole, self.SubtotalRole, self.SubdoneRole])

    def set_done(self, row: int, done: bool) -> None:
        if not 0 <= row < len(self.rows):
            return
        r = self.rows[row]
        if r.kind == "task":
            becoming_done = done and not r.is_done
            if becoming_done and r.repeat_type and r.repeat_type != "none":
                self._spawn_next_occurrence(r, row)
            self.db.set_done(r.id, done)
            self.reload()
            new_row = self.row_for_own_id(r.id)
            if new_row >= 0:
                self.dataChanged.emit(self.index(new_row), self.index(new_row),
                                      [self.DoneRole, Qt.ItemDataRole.DisplayRole])
        else:
            self.db.set_subtask_done(r.id, done)
            self._subtasks = self.db.fetch_all_subtasks()
            self._index_subtasks()
            self._rebuild_rows()
            self.dataChanged.emit(self.index(row), self.index(row),
                                  [self.DoneRole, Qt.ItemDataRole.DisplayRole])
            self._maybe_complete_parent(r.parent_id)

    def _maybe_complete_parent(self, task_id: int) -> None:
        subs = self._subtasks_by_task.get(task_id, [])
        if not subs:
            return
        if all(s["is_done"] for s in subs):
            task = next((t for t in self.tasks if t["id"] == task_id), None)
            if task and not task["is_done"]:
                self.db.set_done(task_id, True)
                self.reload()

    def _spawn_next_occurrence(self, r: TaskRow, row: int) -> None:
        nxt = next_occurrence(r.remind_time, r.repeat_type, r.repeat_interval)
        if not nxt:
            return
        if r.repeat_until:
            try:
                from datetime import datetime as _dt
                if nxt > _dt.strptime(r.repeat_until, "%Y-%m-%d %H:%M"):
                    return
            except ValueError:
                pass
        new_sort = (r.sort_order or 0) + 1
        self.db.insert_occurrence(
            r.text, r.tag, nxt.strftime("%Y-%m-%d %H:%M"), new_sort,
            r.repeat_type, r.repeat_interval, r.repeat_until,
            r.id, 0,
        )

    def update_row(self, row: int, text: str, tag: str, remind_time: str,
                   repeat_type: str = "none", repeat_interval: int = 1,
                   repeat_until: str = "") -> None:
        if not 0 <= row < len(self.rows):
            return
        r = self.rows[row]
        if r.kind != "task":
            return
        self.db.update_task(r.id, text, tag, remind_time)
        self.db.update_task_repeat(r.id, repeat_type, repeat_interval, repeat_until,
                                   r.id if repeat_type != "none" else None, 0)
        self.reload()

    def rename_subtask(self, row: int, text: str) -> None:
        if not 0 <= row < len(self.rows):
            return
        r = self.rows[row]
        if r.kind != "subtask":
            return
        self.db.update_subtask(r.id, text)
        self.reload()

    def move_task(self, row: int, delta: int) -> bool:
        if not 0 <= row < len(self.rows):
            return False
        r = self.rows[row]
        if r.kind != "task":
            return False
        task_idx = self._task_index_at_flat(row + 1) - 1
        ids = [t["id"] for t in self.tasks]
        target = task_idx + delta
        if not 0 <= target < len(ids):
            return False
        ids.insert(target, ids.pop(task_idx))
        try:
            self.db.save_order(ids)
        except Exception:
            logger.exception("移动排序落库失败")
            return False
        self.reload()
        return True

    def tags(self) -> list[str]:
        seen = []
        for task in self.tasks:
            tag = task.get("tag") or ""
            if tag and tag not in seen:
                seen.append(tag)
        return seen

    def refresh_countdowns(self) -> None:
        if not self.rows:
            return
        self.dataChanged.emit(self.index(0), self.index(len(self.rows) - 1), [self.TimeRole])
