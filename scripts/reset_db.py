from __future__ import annotations

import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
configured = os.environ.get("XINGLV_DB")
if not configured:
    env_file = ROOT / "backend" / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("XINGLV_DB="):
                configured = stripped.split("=", 1)[1].strip().strip('"').strip("'")
                break
configured = configured or "xinglv.sqlite3"
db_path = Path(configured)
if not db_path.is_absolute():
    db_path = ROOT / db_path
db_path = db_path.resolve()

backup_dir = ROOT / "backups"
sidecars = [Path(str(db_path) + suffix) for suffix in ("-wal", "-shm")]

print(f"数据库位置：{db_path}")
if not db_path.exists():
    print("没有找到本地数据库，无需清理。")
    raise SystemExit(0)

print("即将执行：备份数据库 → 校验备份 → 删除当前数据库及 SQLite 临时文件。")
print("备份将保留上传的 PDF 原件、简历记录、历史版本和其他本地数据。")
confirmation = input('确认清理请输入 RESET（其他输入均取消）：').strip()
if confirmation != "RESET":
    print("已取消，没有删除任何文件。")
    raise SystemExit(0)

backup_dir.mkdir(parents=True, exist_ok=True)
stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
backup_path = backup_dir / f"xinglv-before-reset-{stamp}.sqlite3"

source = sqlite3.connect(str(db_path), timeout=30)
destination = sqlite3.connect(str(backup_path))
try:
    source.backup(destination)
    integrity = destination.execute("PRAGMA integrity_check").fetchone()
    if not integrity or integrity[0] != "ok":
        raise RuntimeError(f"备份完整性检查失败：{integrity[0] if integrity else '无结果'}")
finally:
    destination.close()
    source.close()

if not backup_path.exists() or backup_path.stat().st_size == 0:
    raise RuntimeError("备份文件不存在或为空，已停止清理。")

# Only remove the live database after a successful, verified backup.
for path in [db_path, *sidecars]:
    if path.exists():
        path.unlink()

print("")
print("本地数据库已清理。")
print(f"安全备份：{backup_path}")
print("下次运行 npm run dev 时，FastAPI 会自动创建数据库并执行现有迁移。")
print("注意：旧简历不会出现在新数据库中；需要恢复时请使用上面的备份文件。")
