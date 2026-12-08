#!/usr/bin/env bash
set -euo pipefail
umask 027
target="${1:?target commit required}"
[[ "$target" =~ ^[0-9a-f]{40}$ ]]
cd /srv/ftd/management
exec 9>/srv/ftd/backups/deploy.lock
flock -n 9
test -z "$(git status --porcelain)"
old="$(git rev-parse HEAD)"
git fetch origin main
test "$(git rev-parse origin/main)" = "$target"
git merge-base --is-ancestor "$old" "$target"
db=/srv/ftd/data/ftd.sqlite
test -f "$db"
backup="$(mktemp -d /srv/ftd/backups/auto-release.XXXXXXXX)"
chmod 700 "$backup"
python3 - "$db" "$backup/ftd.sqlite" <<'PY'
import sqlite3, sys
from pathlib import Path
with sqlite3.connect(Path(sys.argv[1]).as_uri()+'?mode=ro', uri=True) as src, sqlite3.connect(sys.argv[2]) as dst:
    src.backup(dst)
    assert dst.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
PY
sha256sum "$backup/ftd.sqlite" > "$backup/SHA256SUMS"
fix_permissions() {
  git ls-files -z server | xargs -0 -r chgrp ftd
  git ls-files -z server | xargs -0 -r chmod g+r
  find server -type d -exec chgrp ftd {} + -exec chmod g+rx {} +
}
health() {
  for attempt in {1..15}; do
    if systemctl is-active --quiet ftd-management && curl -fsS --max-time 10 https://uren.funderingtotdakwerk.nl/health | grep -q FTD-ready; then return 0; fi
    sleep 2
  done
  return 1
}
rollback() {
  rc=$?
  trap - ERR
  echo "Deployment failed; restoring application $old"
  git checkout --detach "$old" && fix_permissions && sudo -n /bin/systemctl restart ftd-management && health || echo "ROLLBACK_REQUIRES_MANUAL_ATTENTION"
  exit "$rc"
}
trap rollback ERR
git checkout --detach "$target"
fix_permissions
sudo -n /bin/systemctl restart ftd-management
health
trap - ERR
echo "DEPLOYED=$target BACKUP=$backup"
