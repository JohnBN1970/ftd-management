import json
import sqlite3
import unittest
from datetime import date
from finance import action_dashboard, dashboard_agenda, dashboard_financial_year, init_finance


class DashboardTabTests(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(':memory:')
        self.c.row_factory = sqlite3.Row
        self.c.executescript("""
            CREATE TABLE invoices(id INTEGER PRIMARY KEY, number TEXT, work INTEGER, issued TEXT, snapshot TEXT);
            CREATE TABLE works(id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE assignments(person INTEGER, work INTEGER, day TEXT, planned REAL);
            CREATE TABLE hours(id INTEGER PRIMARY KEY, status TEXT, hours REAL, day TEXT);
            CREATE TABLE approved_hour_costs(hour_id INTEGER PRIMARY KEY, rate_cents INTEGER);
            CREATE TABLE expenses(status TEXT, day TEXT, total_cents INTEGER, vat_cents INTEGER);
            INSERT INTO works VALUES(1,'Project A');
            INSERT INTO assignments VALUES(1,1,'2026-12-10',8),(2,1,'2026-12-10',4),
                (1,1,'2026-12-23',2),(1,1,'2026-12-24',9),(1,1,'2026-12-09',7),
                (1,1,'2026-12-11',0);
            INSERT INTO hours VALUES(1,'approved',8,'2026-12-08'),(2,'submitted',2,'2026-12-09'),
                (3,'approved',20,'2025-12-31');
            INSERT INTO approved_hour_costs VALUES(1,4000);
            INSERT INTO expenses VALUES('approved','2026-12-09',12100,2100),
                ('paid','2026-12-09',2420,420),('draft','2026-12-09',99900,0),
                ('approved','2025-12-31',99900,0);
        """)
        init_finance(self.c)
        snapshot=json.dumps(dict(term=8,regular_cents=121000,g_cents=0,
                                 customer='Klant',net_cents=100000,total_cents=121000))
        self.c.execute("INSERT INTO invoices VALUES(1,'2026001',1,'2026-12-09',?)",(snapshot,))
        self.today=date(2026,12,10)

    def tearDown(self):
        self.c.close()

    def test_agenda(self):
        rows=dashboard_agenda(self.c,self.today)
        self.assertEqual([r['day'] for r in rows],['2026-12-10','2026-12-17','2026-12-23'])
        self.assertEqual((rows[0]['people'],rows[0]['hours']),(2,12))
        self.assertEqual(rows[1]['open_cents'],121000)
        self.c.execute("INSERT INTO payments(invoice_id,reference,day,amount_cents,account,actor) VALUES(1,'bank','2026-12-10',121000,'regular','test')")
        self.assertFalse(any(r['kind']=='invoice' for r in dashboard_agenda(self.c,self.today)))

    def test_hours_tasks_follow_iso_weeks_not_submission_dates(self):
        self.c.executemany("INSERT INTO hours VALUES(?,?,?,?)", [
            (4,'submitted',8,'2026-12-28'),
            (5,'submitted',7,'2027-01-03'),
            (6,'open',5,'2027-01-01'),
            (7,'submitted',3,'2027-01-04'),
            (8,'approved',9,'2027-01-05'),
        ])
        result=action_dashboard(self.c,date(2027,1,7))
        self.assertEqual(result['hours_tasks'],[
            dict(year=2027,week=1,status='submitted',count=1),
            dict(year=2026,week=53,status='submitted',count=2),
            dict(year=2026,week=53,status='open',count=1),
            dict(year=2026,week=50,status='submitted',count=1),
        ])
        self.assertEqual(sum(r['count'] for r in result['hours_tasks'] if r['status']=='submitted'),
                         result['hours_status']['submitted']['count'])
        self.c.execute("UPDATE hours SET status='approved' WHERE id IN (4,5)")
        self.assertNotIn(dict(year=2026,week=53,status='submitted',count=2),
                         action_dashboard(self.c)['hours_tasks'])

    def test_financial_result_excludes_vat_drafts_and_prior_year(self):
        row=dashboard_financial_year(self.c,2026,self.today)
        self.assertEqual(row['revenue_cents'],100000)
        self.assertEqual(row['labor_cost_cents'],32000)
        self.assertEqual(row['expense_cost_cents'],12000)
        self.assertEqual(row['result_cents'],56000)
        self.assertEqual(row['pending_hours'],2)
        self.c.execute("DELETE FROM approved_hour_costs")
        row=dashboard_financial_year(self.c,2026,self.today)
        self.assertIsNone(row['result_cents'])
        self.assertEqual(row['missing_cost_hours'],8)
        self.assertEqual(dashboard_financial_year(self.c,2027,self.today)['result_cents'],0)
