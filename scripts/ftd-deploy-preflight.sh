#!/usr/bin/env bash
set -euo pipefail
cd /srv/ftd/management
test -z "$(git status --porcelain)"
test -w .
test -w /srv/ftd/backups
test -r /srv/ftd/data/ftd.sqlite
test -w server
id -Gn | tr ' ' '\n' | grep -qx ftd
command -v flock >/dev/null
command -v curl >/dev/null
sudo -n -l /bin/systemctl restart ftd-management >/dev/null
systemctl is-active --quiet ftd-management
python3 - <<'PY'
import sqlite3
with sqlite3.connect('file:/srv/ftd/data/ftd.sqlite?mode=ro', uri=True) as db:
    assert db.execute('PRAGMA quick_check').fetchall() == [('ok',)]
PY
curl -fsS --max-time 10 https://uren.funderingtotdakwerk.nl/health | grep -q FTD-ready
echo FTD_PREFLIGHT_PASS
