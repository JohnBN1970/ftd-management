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
 assert d['due_receipts']==[]
 upcoming=action_dashboard(c,date(2026,12,8))
 assert upcoming['due_receipts']==[dict(number='2026001',due='2026-12-09',open_cents=12100,regular_open_cents=12100,g_open_cents=0)]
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


def test_forecast_and_indexation():
 from finance import planning_forecast
 from rate_levels import add_customer_rate
 c=sqlite3.connect(':memory:')
 c.row_factory=sqlite3.Row
 init_finance(c)
 c.execute('CREATE TABLE planning(year INTEGER,week INTEGER,count REAL,work INTEGER)')
 c.execute('CREATE TABLE people(id INTEGER,verkoop REAL)')
 c.execute('CREATE TABLE hours(id INTEGER PRIMARY KEY,person INTEGER,status TEXT,hours REAL,day TEXT,work INTEGER)')
 c.execute('CREATE TABLE billing_settings(work INTEGER PRIMARY KEY,term INTEGER)')
 c.execute('CREATE TABLE employee_sales_rates(person INTEGER PRIMARY KEY,rate_cents INTEGER)')
 c.execute('CREATE TABLE approved_hour_sales(hour_id INTEGER PRIMARY KEY,rate_cents INTEGER)')
 c.execute('INSERT INTO billing_settings VALUES(1,8)')
 c.execute('INSERT INTO planning VALUES(2027,1,2,1)')
 c.execute('INSERT INTO people VALUES(1,40)')
 c.execute("INSERT INTO hours VALUES(1,1,'approved',8,'2027-01-04',1)")
 assert planning_forecast(c,2027)['periods'][0]['net_cents'] is None
 assert add_customer_rate(c,2026,50,0,'test')==5000
 assert add_customer_rate(c,2027,None,10,'test')==5500
 assert planning_forecast(c,2027)['periods'][0]['actual_sales_cents'] is None
 c.execute('INSERT INTO employee_sales_rates VALUES(1,7000)')
 assert planning_forecast(c,2027)['periods'][0]['actual_sales_cents'] is None
 c.execute('INSERT INTO approved_hour_sales VALUES(1,5500)')
 d=planning_forecast(c,2027)
 assert d['hours']==80
 assert d['fte']==80/1760
 p=d['periods'][0]
 assert p['net_cents']==440000
 assert p['actual_sales_cents']==44000
 assert p['actual_cost_cents']==32000
 assert p['actual_margin_cents']==12000
 assert p['expected_date']=='2027-01-25'
 assert p['planned_receipts']==[dict(work=1,due='2027-01-25',net_cents=440000)]

 assert p['approved_cost_cents'] is None
 c.execute("INSERT INTO approved_hour_costs(hour_id,rate_cents,approved_by) VALUES(1,4000,'test')")
 c.execute('UPDATE people SET verkoop=60 WHERE id=1')
 assert planning_forecast(c,2027)['periods'][0]['approved_cost_cents']==32000


def test_work_progress():
 from finance import work_progress
 c=sqlite3.connect(':memory:')
 c.row_factory=sqlite3.Row
 c.executescript("CREATE TABLE works(id INTEGER,name TEXT); CREATE TABLE planning(work INTEGER,year INTEGER,week INTEGER,count REAL); CREATE TABLE hours(work INTEGER,day TEXT,hours REAL,status TEXT); INSERT INTO works VALUES(1,'A'),(2,'B'); INSERT INTO planning VALUES(1,2027,1,2); INSERT INTO hours VALUES(1,'2027-01-04',8,'approved'),(1,'2027-01-05',4,'open'),(2,'2027-01-04',3,'submitted'),(1,'2026-12-01',99,'approved');")
 assert work_progress(c,2027)==[dict(work=1,name='A',week=1,planned=80,booked=12,approved=8),dict(work=2,name='B',week=1,planned=0,booked=3,approved=0)]
