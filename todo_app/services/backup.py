import logging
import sqlite3
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


def backup_database(db_path: Path, backup_dir: Path, keep: int = 14):
    db_path = Path(db_path)
    backup_dir = Path(backup_dir)
    if not db_path.exists():
        logger.info("数据库尚不存在，跳过备份")
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = backup_dir / f"todo_{stamp}.db"
    try:
        source = sqlite3.connect(str(db_path), timeout=10)
        dest = sqlite3.connect(str(target))
        try:
            with dest:
                source.backup(dest)
            result = dest.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            source.close()
            dest.close()
    except sqlite3.Error as exc:
        logger.exception("数据库备份失败: %s", exc)
        return None
    if result != "ok":
        logger.error("备份完整性校验失败: %s", result)
        target.unlink(missing_ok=True)
        return None
    logger.info("数据库备份完成: %s", target)
    _prune_backups(backup_dir, max(1, keep))
    return target


def _prune_backups(backup_dir: Path, keep: int) -> None:
    backups = sorted(
        backup_dir.glob("todo_*.db"), key=lambda path: path.stat().st_mtime, reverse=True
    )
    for old in backups[keep:]:
        try:
            old.unlink()
            logger.info("清理过期备份: %s", old.name)
        except OSError as exc:
            logger.warning("清理备份失败 %s: %s", old, exc)
