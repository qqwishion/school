#!/usr/bin/env bash
# Run as root: /usr/local/sbin/orbita-release [commit-or-origin/main]
set -euo pipefail
[[ $EUID -eq 0 ]] || { printf '%s\n' 'Run this command as root.' >&2; exit 1; }
[[ -f /etc/orbita/orbita.env ]] || { printf '%s\n' 'Missing /etc/orbita/orbita.env' >&2; exit 1; }
exec 9>/run/orbita-release.lock
flock -n 9 || { printf '%s\n' 'Another release is running.' >&2; exit 1; }
repository=/srv/orbita/repository
install -d -m 755 /srv/orbita/releases
if [[ ! -d "$repository/.git" ]]; then
    git clone --no-checkout https://github.com/qqwishion/school.git "$repository"
fi
git -C "$repository" fetch origin main
revision=$(git -C "$repository" rev-parse --verify "${1:-origin/main}^{commit}")
[[ "$revision" =~ ^[0-9a-f]{40}$ ]] || exit 1
release="/srv/orbita/releases/$revision"
if [[ ! -d "$release" ]]; then
    install -d -m 755 "$release"
    git -C "$repository" archive "$revision" | tar -x -C "$release"
fi
if [[ ! -x "$release/.venv/bin/python" ]]; then
    python3 -m venv "$release/.venv"
fi
"$release/.venv/bin/python" -m pip install --disable-pip-version-check -r "$release/requirements.txt"
set -a
. /etc/orbita/orbita.env
set +a
cd "$release"
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/python manage.py check --deploy
previous_release=$(readlink -f /srv/orbita/current 2>/dev/null || true)
was_active=0
if systemctl is-active --quiet orbita.service; then
    was_active=1
    systemctl stop orbita.service
fi
resume_previous() {
    if [[ "$was_active" == 1 && -n "$previous_release" ]]; then
        ln -sfn "$previous_release" /srv/orbita/current
        systemctl restart orbita.service
    fi
}
trap resume_previous EXIT
if [[ -L /srv/orbita/current ]]; then
    (cd /srv/orbita/current && .venv/bin/python manage.py backup --directory /var/backups/orbita)
fi
.venv/bin/python manage.py migrate --noinput
RELEASE_TARGET="$release" python3 - <<'PY'
import os
from pathlib import Path
root = Path('/srv/orbita')
target = Path(os.environ['RELEASE_TARGET']).resolve()
assert target.is_relative_to(root / 'releases')
current = root / 'current'
if current.exists() and not current.is_symlink():
    raise RuntimeError('Current release path must be a managed symlink')
pending = root / 'current.next'
if pending.exists() or pending.is_symlink():
    pending.unlink()
pending.symlink_to(target, target_is_directory=True)
pending.replace(current)
PY
systemctl enable orbita.service
systemctl start orbita.service
ready=0
for attempt in {1..20}; do
    if curl --fail --silent --max-time 3 --output /dev/null \
        -H 'Host: verubed.ru' -H 'X-Forwarded-Proto: https' \
        http://127.0.0.1:8080/assessments/; then
        ready=1
        break
    fi
    sleep 1
done
[[ "$ready" == 1 ]] || { printf '%s\n' 'Application readiness check failed.' >&2; exit 1; }
trap - EXIT
printf 'Activated release %s\n' "$revision"
