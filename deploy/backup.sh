#!/usr/bin/env bash
set -euo pipefail
umask 077
set -a
. /etc/orbita/orbita.env
set +a
cd /srv/orbita/current
.venv/bin/python manage.py clearsessions
.venv/bin/python manage.py cleanup_workspace
.venv/bin/python manage.py backup --directory /var/backups/orbita
# Prune only completed timestamped snapshots made by this backup command.
python3 - <<'PY'
import re
import shutil
import time
from pathlib import Path
root = Path('/var/backups/orbita').resolve()
cutoff = time.time() - 14 * 24 * 60 * 60
for item in root.iterdir():
    if item.is_symlink() or not item.is_dir() or not re.fullmatch(r'\d{8}T\d{12}Z', item.name):
        continue
    if not item.resolve().is_relative_to(root):
        raise RuntimeError('Backup path outside backup directory')
    if item.stat().st_mtime < cutoff and (item / 'database.dump').is_file() and (item / 'private_media.tar.gz').is_file():
        shutil.rmtree(item)
PY
