def allowed(c, actor, work, person=None):
    if not c.execute('SELECT 1 FROM work_access WHERE name=? AND work=?',(actor,work)).fetchone(): return False
    return person is None or bool(c.execute('SELECT 1 FROM assignments WHERE work=? AND person=? AND planned>0',(work,person)).fetchone())

def set_access(c, name, work, enabled, actor):
    if type(work) is not int or type(enabled) is not bool: raise ValueError('Ongeldige toewijzing')
    if not c.execute("SELECT 1 FROM users WHERE name=? AND role='uitvoerder' AND active=1",(name,)).fetchone(): raise ValueError('Geen actieve uitvoerder')
    if not c.execute('SELECT 1 FROM works WHERE id=?',(work,)).fetchone(): raise ValueError('Onbekend werk')
    if enabled: c.execute('INSERT OR IGNORE INTO work_access VALUES(?,?)',(name,work))
    else: c.execute('DELETE FROM work_access WHERE name=? AND work=?',(name,work))
    c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,f'werktoegang {name}/{work}: {enabled}'))
