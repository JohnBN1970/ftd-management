import sqlite3
import json
from datetime import date
from finance import action_dashboard, init_finance

def test_action_dashboard():
 c=sqlite3.connect(':memory:')
 c.row_factory=sqlite3.Row
 c.execute('CREATE TABLE invoices(id INTEGER PRIMARY KEY,number TEXT,work INTEGER,issued TEXT,snapshot TEXT)')
 c.execute('CREATE TABLE hours(status TEXT,hours REAL,day TEXT)')
 init_finance(c)
 snapshot=json.dumps(dict(term=8,regular_cents=12100,g_cents=0,customer='Test',net_cents=10000,total_cents=12100))
 c.execute('INSERT INTO invoices VALUES(1,?,?,?,?)',('2026001',1,'2026-12-01',snapshot))
 c.executemany('INSERT INTO hours VALUES(?,?,?)',[('open',4,'2026-12-08'),('submitted',8,'2026-12-08'),('approved',6,'2026-12-08')])
 d=action_dashboard(c,date(2026,12,10))
 assert d['overdue_count']==1
 assert d['overdue_cents']==12100
 assert d['hours_status']['submitted']=={'count':1,'hours':8}
 assert d['months'][-1]['net_cents']==10000
 assert d['weeks'][-1]['hours']==18
 c.execute("UPDATE hours SET status='approved'")
 c.execute("INSERT INTO payments(invoice_id,reference,day,amount_cents,account,actor) VALUES(1,'test','2026-12-10',12100,'regular','test')")
 d=action_dashboard(c,date(2026,12,10))
 assert d['overdue_count']==0
 assert d['hours_status']['submitted']['count']==0
