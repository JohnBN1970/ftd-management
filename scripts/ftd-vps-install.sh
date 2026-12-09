#!/usr/bin/env bash
# Run as root on the VPS with the exact tested main SHA.
set -Eeuo pipefail
umask 077
target=${1:?Geef de volledige vrijgegeven main-SHA op}
[[ $target =~ ^[0-9a-f]{40}$ && $EUID -eq 0 ]]
cd /srv/ftd/management
unit=ftd-management
db=/srv/ftd/data/ftd.sqlite
root=/srv/ftd/backups
exec 9>"$root/deploy.lock"
flock -n 9
repo_owner=$(stat -c %U .git)
repo(){ runuser -u "$repo_owner" -- git "$@"; }
[[ -z $(repo status --porcelain) ]]
repo fetch origin main
[[ $(repo rev-parse origin/main) == "$target" ]]
old=$(repo rev-parse HEAD)
repo merge-base --is-ancestor "$old" "$target"
systemctl is-active --quiet "$unit"
pid=$(systemctl show -p MainPID --value "$unit")
tr '\0' '\n' <"/proc/$pid/environ" | grep -Fx "FTD_DB=$db" >/dev/null
# Isolate the private application port from the reverse proxy during validation.
# Only this root-owned smoke test connects while the gate is active.
ss -Hlnt '( sport = :8765 )' | awk '$4!="127.0.0.1:8765"{exit 1} END{if(NR!=1)exit 1}'
test -f "$db"
for tool in iptables curl runuser; do command -v "$tool" >/dev/null; done
# Provision OCR before stopping the application; package failures leave FTD running.
if ! command -v tesseract >/dev/null || ! command -v pdftoppm >/dev/null || ! tesseract --list-langs 2>/dev/null | grep -Fx nld >/dev/null || ! tesseract --list-langs 2>/dev/null | grep -Fx eng >/dev/null; then
 apt-get update
 DEBIAN_FRONTEND=noninteractive apt-get install -y tesseract-ocr tesseract-ocr-nld tesseract-ocr-eng poppler-utils
fi
command -v pdftoppm >/dev/null
tesseract --list-langs | grep -Fx nld
tesseract --list-langs | grep -Fx eng
backup=$(mktemp -d "$root/auto-release.XXXXXXXX")
echo "$old" >"$backup/previous-sha"
systemctl cat "$unit" >"$backup/service.conf"
if [[ -f /srv/ftd/data/company.json ]]; then cp -p /srv/ftd/data/company.json "$backup/"; fi
sqlite_op(){
 python3 - "$@" <<'PY'
import sqlite3,sys
from pathlib import Path
src=Path(sys.argv[1]).resolve().as_uri()+'?mode=ro'
def validate(c):
    if c.execute('PRAGMA integrity_check').fetchall()!=[('ok',)] or c.execute('PRAGMA foreign_key_check').fetchone():
        raise SystemExit('SQLite-validatie mislukt')
with sqlite3.connect(src,uri=True) as original:
    validate(original)
    if len(sys.argv)>2:
        with sqlite3.connect(sys.argv[2]) as output:
            original.backup(output)
            validate(output)
PY
}
fix_permissions(){
 repo ls-files -z server | xargs -0 -r chgrp ftd
 repo ls-files -z server | xargs -0 -r chmod g+r
 find server -type d -exec chgrp ftd {} + -exec chmod g+rx {} +
}
health(){
 for attempt in {1..20}; do
  if systemctl is-active --quiet "$unit" && [[ $(curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:8765/health) == FTD-ready ]]; then return 0; fi
  sleep 1
 done
 return 1
}
gate=(-p tcp -d 127.0.0.1 --dport 8765 -m owner ! --uid-owner 0 -m comment --comment ftd-release -j REJECT)
if iptables -w -C OUTPUT "${gate[@]}" 2>/dev/null; then echo 'Bestaande onderhoudsblokkade aangetroffen'; exit 1; fi
changed=0
rollback(){
 local rc=$1
 trap - ERR INT TERM
 set -e
 echo "Herstelpunt: $backup" >&2
 systemctl stop "$unit"
 if (( changed )); then
  (cd "$backup" && sha256sum -c SHA256SUMS)
  repo checkout --detach "$old"
  fix_permissions
  sqlite_op "$backup/ftd.sqlite" "$db"
 fi
 systemctl start "$unit"
 health
 iptables -w -D OUTPUT "${gate[@]}"
 echo "TERUGGEROLD=$old"
 exit "$rc"
}
iptables -w -I OUTPUT 1 "${gate[@]}"
trap 'rollback $?' ERR
trap 'rollback 130' INT
trap 'rollback 143' TERM
systemctl stop "$unit"
sqlite_op "$db" "$backup/ftd.sqlite"
(cd "$backup" && sha256sum ftd.sqlite >SHA256SUMS)
changed=1
repo checkout --detach "$target"
fix_permissions
systemctl start "$unit"
health
sqlite_op "$db"
# Use a short-lived session for an existing active director. No production
# business records are created. The session is revoked even on HTTP failure.
python3 - "$db" <<'PY'
import hashlib,json,secrets,sqlite3,sys,time,urllib.request
token=secrets.token_urlsafe(32)
digest=hashlib.sha256(token.encode()).hexdigest()
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
with sqlite3.connect(sys.argv[1]) as c:
    actor=c.execute("SELECT name FROM users WHERE role='directie' AND active=1 ORDER BY name LIMIT 1").fetchone()
    if actor is None: raise SystemExit('Geen actief directieaccount voor de praktijktest')
    c.execute('INSERT INTO sessions(token,name,expires) VALUES(?,?,?)',(digest,actor[0],time.time()+60))
    c.commit()
    try:
        for path in ('/hours','/hours/records/history','/expenses','/finance/dashboard'):
            req=urllib.request.Request('http://127.0.0.1:8765'+path,headers={'Authorization':'Bearer '+token})
            with opener.open(req,timeout=10) as res:
                if not isinstance(json.load(res),(dict,list)): raise ValueError(path)
    finally:
        c.execute('DELETE FROM sessions WHERE token=?',(digest,))
        c.commit()
PY
sqlite_op "$db"
iptables -w -D OUTPUT "${gate[@]}"
trap - ERR INT TERM
echo "VRIJGEGEVEN=$target HERSTELPUNT=$backup"
