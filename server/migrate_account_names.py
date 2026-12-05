"""Eenmalige, herhaalbare migratie voor accountweergavenamen en weekstatus."""
import os
import sqlite3
import sys
from pathlib import Path
from datetime import datetime

db_path = os.environ.get('FTD_DB')
if not db_path:
    sys.exit('FTD_DB ontbreekt: geef expliciet het pad naar de bestaande database op')
db_file = Path(db_path)
if not db_file.is_file():
    sys.exit('Database bestaat niet: ' + str(db_file))
backup_file = db_file.with_name(db_file.name + '.backup-' + datetime.now().strftime('%Y%m%d-%H%M%S'))
with sqlite3.connect(str(db_file)) as source, sqlite3.connect(str(backup_file)) as backup:
    source.backup(backup)
print('DATABASE_BACKUP=' + str(backup_file))
with sqlite3.connect(str(db_file)) as connection:
    connection.execute('BEGIN IMMEDIATE')
    if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'").fetchone():
        sys.exit('Gebruikerstabel ontbreekt; migratie afgebroken')
    columns = {row[1] for row in connection.execute('PRAGMA table_info(users)')}
    if 'display_name' not in columns:
        connection.execute('ALTER TABLE users ADD COLUMN display_name TEXT')
    connection.execute("UPDATE users SET display_name='Edwin' WHERE name='directie' AND (display_name IS NULL OR TRIM(display_name)='')")
    connection.execute("UPDATE users SET display_name='Tomasz' WHERE name='tomasz' AND (display_name IS NULL OR TRIM(display_name)='')")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from week_lock import init_week_locks
    init_week_locks(connection)
    print('ACCOUNT_NAMES=' + str(connection.execute("SELECT name,display_name FROM users WHERE name IN ('directie','tomasz') ORDER BY name").fetchall()))
print('FTD_SCHEMA_MIGRATION=SUCCESS')
