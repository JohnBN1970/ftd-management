import os,sqlite3,shutil,tempfile
from pathlib import Path
from datetime import datetime,timezone,timedelta
os.umask(0o077)
root=Path('/srv/ftd/backups')
data=Path('/srv/ftd/data')
stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
tmp=Path(tempfile.mkdtemp(prefix='.pending-',dir=root))
try:
    with sqlite3.connect((data/'ftd.sqlite').as_uri()+'?mode=ro',uri=True) as src:
        with sqlite3.connect(tmp/'ftd.sqlite') as dst:
            src.backup(dst)
            if dst.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:
                raise RuntimeError('Backup integrity failure')
    shutil.copyfile(data/'company.json',tmp/'company.json')
    tmp.rename(root/('ftd-'+stamp))
except BaseException:
    shutil.rmtree(tmp,ignore_errors=True)
    raise
cutoff=datetime.now(timezone.utc).timestamp()-30*86400
for p in root.glob('ftd-*'):
    if p.is_dir() and not p.is_symlink() and p.stat().st_mtime<cutoff:
        shutil.rmtree(p)
print('FTD_BACKUP=PASS')
