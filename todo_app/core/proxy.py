from PyQt6.QtCore import QModelIndex, QSortFilterProxyModel, Qt

from todo_app.core.models import TaskModel


class TaskFilterProxy(QSortFilterProxyModel):
    """标签过滤 + 关键字搜索。过滤激活时禁用拖拽，避免子集下重排语义错乱。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tag = "全部标签"
        self._search = ""
        self.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.setDynamicSortFilter(True)

    def set_tag_filter(self, tag: str) -> None:
        self._tag = tag
        self.invalidateFilter()

    def set_search(self, text: str) -> None:
        self._search = (text or "").strip().lower()
        self.invalidateFilter()

    def is_filtering(self) -> bool:
        return bool(self._search) or self._tag != "全部标签"

    def filterAcceptsRow(self, source_row, source_parent):
        model: TaskModel = self.sourceModel()
        if not isinstance(model, TaskModel):
            return True
        if not 0 <= source_row < len(model.rows):
            return True
        r = model.rows[source_row]
        # 标签过滤基于所属顶层任务
        if self._tag != "全部标签":
            parent = next((t for t in model.tasks if t["id"] == r.task_id), None)
            if parent is None or (parent.get("tag") or "") != self._tag:
                return False
        if not self._search:
            return True
        if r.kind == "task":
            # 父命中显示全部子任务；任一子任务命中也显示父
            if self._search in f"{r.text} {r.tag}".lower():
                return True
            return any(self._search in s["text"].lower()
                       for s in model._subtasks_by_task.get(r.id, []))
        # 子任务：父命中则全部显示，否则仅自身命中显示
        parent = next((t for t in model.tasks if t["id"] == r.task_id), None)
        if parent and self._search in f"{parent.get('text','')} {parent.get('tag','')}".lower():
            return True
        return self._search in r.text.lower()

    def flags(self, index):
        base = super().flags(index)
        if self.is_filtering():
            base &= ~Qt.ItemFlag.ItemIsDragEnabled
        return base
