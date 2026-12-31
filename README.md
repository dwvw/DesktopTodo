<p align="center">
  <img src="assets/app.png" width="96" alt="DesktopTodo">
</p>

<h1 align="center">桌面待办 · DesktopTodo</h1>

<p align="center">基于 PyQt6 的 Windows 桌面悬浮待办清单</p>

<p align="center">
  <a href="#功能特性">功能</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#打包为-exe">打包</a> ·
  <a href="#目录结构">目录结构</a> ·
  <a href="#english">English</a>
</p>

---

一个常驻桌面的半透明待办清单：无边框悬浮、贴边自动隐藏，支持子任务、重复任务、多主题、系统原生通知。所有数据保存在本地 SQLite，不联网、不上传。

## 功能特性

### 窗口与外观
- 无边框悬浮窗，可拖动、可缩放，贴边自动隐藏
- 窗口可置底（不挡工作）或置顶，支持鼠标点击穿透
- **8 种主题**：自动跟随系统 / 深色 / 浅色 / 午夜蓝 / 森林绿 / 羊皮纸 / 海蓝 / 纯黑
- 深浅色通过注册表跟随 Windows 系统设置，切换即时生效
- 外观完全可调：标题文字与字号字体、字体颜色、背景色、背景图片、背景透明度（11 档，含完全透明）
- 列表动画可开关（新增 / 删除 / 勾选渐变动画）

### 任务管理
- 新增、编辑、删除待办，支持标签分类
- 自然语言时间解析（如「明天 9 点」「3 天后」「周五」），显示倒计时
- **子任务**：展开 / 折叠、完成进度、全部完成自动勾选父任务
- **重复任务**：每天 / 工作日 / 每周 / 每月 / 每年，完成后自动生成下一次
- 拖拽排序，顺序持久化到数据库
- 全局搜索，父任务与子任务命中都会正确展示

### 系统集成
- Windows 原生通知（winotify），失败自动回退托盘气泡
- 系统托盘常驻，支持显示/隐藏、快速添加、导出
- 全局快捷键：`Ctrl+Alt+N` 快速添加，`Ctrl+Alt+P` 切换鼠标穿透
- 单实例运行，重复启动会唤起已有窗口
- 启动自动备份数据库（在线备份 + 完整性校验 + 过期清理）
- 日志滚动记录，导出 Markdown

## 快速开始

环境要求：**Windows 10/11**，**Python 3.9+**

```bash
git clone <your-repo-url>
cd DesktopTodo
pip install -r requirements.txt
python app.py
```

首次启动会在 `%LOCALAPPDATA%\DesktopTodo\` 创建数据库与配置；若检测到旧版 JSON 数据会自动导入。

### 数据位置

| 文件 | 说明 |
| --- | --- |
| `todo.db` | SQLite 数据库（WAL 模式） |
| `settings.json` | 界面与行为配置 |
| `logs/app.log` | 运行日志（2MB × 5 滚动） |
| `backups/` | 启动时自动备份的数据库 |

可用环境变量 `TODO_DATA_DIR` 指定其他数据目录（便于测试或便携使用）：

```bash
set TODO_DATA_DIR=D:\MyTodoData
python app.py
```

## 打包为 exe

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build.ps1
```

或手动执行：

```powershell
pip install -r requirements-dev.txt
python -m PyInstaller --noconfirm --clean DesktopTodo.spec
```

产物位于 `dist\DesktopTodo.exe`（单文件、无控制台）。图标由 `assets/app.ico` 提供，`assets/` 会一并打包进 exe。

## 目录结构

```
DesktopTodo/
├── app.py                  # 程序入口
├── todo_app/
│   ├── config.py           # 路径、默认配置、设置读写
│   ├── core/
│   │   ├── db.py           # SQLite 访问与版本迁移
│   │   ├── models.py       # 扁平化任务模型（任务 + 子任务行）
│   │   ├── proxy.py        # 搜索过滤代理
│   │   └── timeparse.py    # 自然语言时间、重复规则计算
│   ├── services/
│   │   ├── backup.py       # 数据库在线备份
│   │   ├── logging_setup.py# 日志与异常捕获
│   │   ├── notifier.py     # 原生通知 / 托盘回退
│   │   ├── single_instance.py # 单实例守卫
│   │   └── theme.py        # 主题调色板与系统深浅色探测
│   └── ui/
│       ├── main_window.py  # 主窗口与各类交互
│       ├── task_view.py    # 自绘委托（勾选、标签、进度胶囊）
│       ├── dialogs.py      # 任务编辑弹窗、主题化输入框
│       └── animations.py   # 行级渐变/位移动画
├── assets/                 # 应用图标
├── tests/smoke.py          # 隔离环境的冒烟测试
├── scripts/build.ps1       # 一键打包脚本
├── DesktopTodo.spec        # PyInstaller 配置
└── requirements.txt
```

## 测试

冒烟测试使用独立的临时数据目录与离屏渲染，不会影响本机数据：

```bash
python tests/smoke.py
```

覆盖数据库迁移（旧版 JSON / v1 → v2）、重复任务生成、子任务级联、搜索命中、拖拽排序、备份完整性等。

## 配置项

`settings.json` 常用键（也可通过界面修改）：

| 键 | 说明 |
| --- | --- |
| `theme` | 主题：`auto` / `dark` / `light` / `midnight` / `forest` / `sepia` / `ocean` / `mono` |
| `title_text` | 窗口标题文字 |
| `title_size` / `title_family` | 标题字号、字体 |
| `text_color` | 字体颜色，空字符串表示跟随主题 |
| `bg_color` | 背景颜色，空字符串表示跟随主题 |
| `bg_image` | 背景图片路径 |
| `bg_alpha` | 背景不透明度（0–255） |
| `font_size` | 列表字号 |
| `animations` | 是否启用界面动画 |
| `stays_on_bottom` / `stays_on_top` | 窗口贴底 / 置顶 |
| `click_through` | 鼠标穿透 |

## 贡献

欢迎提交 Issue 与 Pull Request。提交前请：

1. 确认 `python tests/smoke.py` 全部通过；
2. 保持现有代码风格（模块按 `core` / `services` / `ui` 分层）；
3. 不要提交 `todo.db`、`settings.json`、`dist/`、`build/` 等本地文件（已在 `.gitignore` 中排除）。

## 许可证

[MIT License](LICENSE)

---

<a id="english"></a>

## English

**DesktopTodo** is a lightweight, always-on-desktop todo widget for Windows built with PyQt6.

Highlights: frameless translucent window with edge auto-hide, subtasks, recurring tasks, drag-to-reorder, global search, 8 themes with automatic Windows light/dark following, native notifications (winotify, with tray fallback), global hotkeys, single-instance guard, automatic SQLite backups, and Markdown export. All data stays local.

```bash
pip install -r requirements.txt
python app.py
```

Build a standalone executable:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build.ps1
```

Licensed under the MIT License.
