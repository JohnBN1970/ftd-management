#!/usr/bin/env bash
set -euo pipefail
test "$(id -u)" = 0
test -x /srv/ftd/venv/bin/gunicorn
id ftd >/dev/null
test -d /srv/ftd/data
test -d /srv/ftd/logs
target=/srv/ftd/management
unit=/etc/systemd/system/ftd-management.service
test ! -e "$unit" || { echo 'Existing service: stop for review'; exit 1; }
test ! -e "$target/.git" || { echo 'Existing checkout: stop for review'; exit 1; }
test -z "$(ls -A "$target")" || { echo 'Target not empty'; exit 1; }
if ss -H -ltn 'sport = :8765' | grep -q .; then echo 'Port occupied'; exit 1; fi
git clone https://github.com/JohnBN1970/ftd-management.git "$target"
chown -R root:ftd "$target"
chmod -R g+rX,o-rwx "$target"
runuser -u ftd -- test -w /srv/ftd/data
runuser -u ftd -- test -w /srv/ftd/logs
cd "$target/server"
runuser -u ftd -- /srv/ftd/venv/bin/python -m unittest discover -v
install -m 0644 "$target/deploy/ftd-management.service" "$unit"
systemd-analyze verify "$unit"
systemctl daemon-reload
systemctl start ftd-management
if ! curl --retry 5 --retry-connrefused --retry-delay 1 -fsS http://127.0.0.1:8765/health; then
 systemctl stop ftd-management
 exit 1
fi
echo
echo FTD_LOCAL_SERVICE=PASS
systemctl enable ftd-management
