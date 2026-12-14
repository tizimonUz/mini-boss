"""Bazaning zaxira nusxasi: mysqldump → gzip, 14 kun saqlanadi.

    python -m app.backup            # zaxira olish
    python -m app.backup --restore FILE --db BAZA   # boshqa (bo'sh) bazaga tiklash — sinov uchun
"""
import gzip
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from app.config import TASHKENT, settings


def _env() -> dict:
    env = dict(os.environ)
    env["MYSQL_PWD"] = settings.db_password
    return env


def make_backup() -> Path:
    folder = Path(settings.backup_dir)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(TASHKENT).strftime("%Y%m%d_%H%M%S")
    target = folder / f"{settings.db_name}_{stamp}.sql.gz"
    tmp = target.with_suffix(".tmp")
    cmd = [settings.mysqldump_path, f"--host={settings.db_host}", f"--port={settings.db_port}",
           f"--user={settings.db_user}", "--single-transaction", "--routines", "--triggers", "--no-tablespaces",
           "--default-character-set=utf8mb4", settings.db_name]
    with open(tmp, "wb") as raw, gzip.GzipFile(filename=target.name[:-3], mode="wb", fileobj=raw) as out:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env())
        assert proc.stdout is not None
        shutil.copyfileobj(proc.stdout, out)
        err = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
        if proc.wait() != 0:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"mysqldump xato: {err.strip()}")
    tmp.replace(target)
    cutoff = datetime.now() - timedelta(days=settings.backup_keep_days)
    for old in folder.glob(f"{settings.db_name}_*.sql.gz"):
        if datetime.fromtimestamp(old.stat().st_mtime) < cutoff:
            old.unlink()
    return target


def restore(file: Path, database: str) -> None:
    mysql = str(Path(settings.mysqldump_path).with_name("mysql" + Path(settings.mysqldump_path).suffix))
    cmd = [mysql, f"--host={settings.db_host}", f"--port={settings.db_port}", f"--user={settings.db_user}",
           "--default-character-set=utf8mb4", database]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=_env())
    assert proc.stdin is not None
    with gzip.open(file, "rb") as src:
        shutil.copyfileobj(src, proc.stdin)
    proc.stdin.close()
    err = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
    if proc.wait() != 0:
        raise RuntimeError(f"mysql xato: {err.strip()}")


if __name__ == "__main__":
    if len(sys.argv) >= 5 and sys.argv[1] == "--restore" and sys.argv[3] == "--db":
        restore(Path(sys.argv[2]), sys.argv[4])
        print("Tiklandi:", sys.argv[4])
    else:
        print(make_backup())
