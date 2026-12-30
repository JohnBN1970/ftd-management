"""Regression: project > employee sale; frozen history, dashboard and real PDFs."""
import hashlib
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import server
from billing import preview
from finance import hours_weekly_status
from rate_levels import assign_approved_sales, set_customer_sell


class ProjectSalesDashboardPDFTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dbpatch = patch.object(server, 'DB', str(Path(self.tmp.name)/'test.sqlite'))
        self.dbpatch.start()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.dbpatch.stop)
        server.init()
        self.client = server.app.test_client()
        self.headers = {}
        with server.db() as c:
            for name, role in [('director','directie'),('admin','administratie'),('worker','uitvoerder'),('planner','planner')]:
                c.execute('INSERT INTO users(name,password,role) VALUES(?,?,?)',(name,'unused',role))
                token='token-'+name
                c.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),name,int(time.time())+3600))
                self.headers[name]={'Authorization':'Bearer '+token}
            c.execute("INSERT INTO works VALUES(1,'Project A'),(2,'Project B')")
            c.execute("INSERT INTO people VALUES(1,'Testpersoon',30,40)")
            set_customer_sell(c,1,50,'director')
            c.execute("INSERT INTO billing_settings(work,customer,g_percent,vat,term) VALUES(1,'Testklant',0,'21',30),(2,'Testklant',0,'21',30)")
            c.execute("INSERT INTO billing_contracts(work,mode,fixed_price_cents) VALUES(1,'regie',0),(2,'regie',0)")
            c.execute("INSERT INTO planning(work,year,week,count) VALUES(1,2026,53,1),(2,2026,53,1)")
            c.executemany("INSERT INTO hours(id,person,work,day,hours,owner,status) VALUES(?,1,?,?,?,'worker',?)",[
                (1,1,'2026-12-28',8,'submitted'),
                (2,1,'2026-12-29',6,'approved'),
                (3,1,'2026-12-30',4,'approved'),
                (4,2,'2026-12-28',7,'submitted'),
                (5,1,'2027-01-03',3,'approved'),
                (6,1,'2027-01-04',2,'open'),
                (7,2,'2026-12-31',1,'approved'),
            ])
            c.execute("INSERT INTO approved_hour_sales(hour_id,rate_cents,approved_by) VALUES(3,4800,'director')")
            # An invoiced historical hour without a pricing snapshot may not be changed.
            c.execute("INSERT INTO invoices(id,number,work,issued,actor,snapshot) VALUES(1,'2026001',1,'2026-12-31','director',?)",
                      ('{"term":30,"regular_cents":0,"g_cents":0,"net_cents":0,"total_cents":0,"customer":"Test"}',))
            c.execute("INSERT INTO invoice_hours VALUES(5,1)")

    def get(self,path,who='director'):
        return self.client.get(path,headers=self.headers[who])

    def post(self,path,data,who='director'):
        return self.client.post(path,json=data,headers=self.headers[who])

    def rate(self,work,amount,expected=None,assign=False,who='director'):
        row=next(x for x in self.get('/works/sales-rates').json if x['work']==work)
        return self.post('/works/sales-rates',dict(work=work,generation=row['generation'],rate_cents=amount,
                            expected_rate_cents=expected,assign_existing_sales=assign),who)

    def test_project_rate_priority_frozen_history_and_invoice_draft(self):
        self.assertEqual(self.rate(1,6250).status_code,200)
        # No implicit backfill or creation of invoices.
        self.assertEqual(self.get('/works/sales-rates').json[0]['unpriced_count'],1)
        self.assertEqual(self.post('/approve/1',{}).status_code,200)
        self.assertEqual(self.post('/approve/4',{}).status_code,200)
        with server.db() as c:
            self.assertEqual(dict(c.execute('SELECT hour_id,rate_cents FROM approved_hour_sales')),{1:6250,3:4800,4:5000})
            self.assertEqual(assign_approved_sales(c,1,'director'),2)
            self.assertEqual(dict(c.execute('SELECT hour_id,rate_cents FROM approved_hour_sales')),{1:6250,2:6250,3:4800,4:5000,7:5000})
        self.assertEqual(self.rate(1,7000,expected=6250,assign=True).json['assigned_sales'],0)
        self.assertEqual(self.rate(1,8000,expected=6250).status_code,409)
        self.assertEqual(self.rate(2,None,assign=False).status_code,200)
        with server.db() as c:
            self.assertEqual(preview(c,1,53,2026)['net_cents'],106700)
            self.assertEqual(preview(c,2,53,2026)['net_cents'],40000)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM invoices').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM invoice_hours').fetchone()[0],1)

    def test_explicit_project_backfill_and_regie_concept(self):
        response=self.rate(1,6000,assign=True)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json['assigned_sales'],1)
        self.assertEqual(self.post('/approve/1',{}).status_code,200)
        drafts=self.get('/invoices/drafts').json
        d=next(x for x in drafts if x['work']==1)
        self.assertEqual({x['rate'] for x in d['lines']},{'60.00','48.00'})
        self.assertEqual(sum(float(x['amount']) for x in d['lines']),1032)
        with server.db() as c:
            self.assertEqual(dict(c.execute('SELECT hour_id,rate_cents FROM approved_hour_sales')),{1:6000,2:6000,3:4800})
        self.assertEqual(self.rate(1,None,expected=6000).status_code,200)
        self.assertEqual(self.get('/invoices/drafts').json,drafts)

    def test_access_and_bad_inputs(self):
        for who in ('admin','planner','worker'):
            self.assertEqual(self.get('/works/sales-rates',who).status_code,403)
            self.assertEqual(self.rate(1,9000,who=who).status_code,403)
        for value in (0,-1,True,6.25,10000001):
            self.assertEqual(self.rate(1,value).status_code,400)
        self.assertEqual(self.rate(1,None,assign=True).status_code,400)
        self.assertEqual(self.rate(1,6250).status_code,200)
        self.assertNotIn('rate_cents',self.get('/works?status=active','admin').json[0])

    def test_dashboard_year_boundary_forecast_and_approved_status(self):
        self.assertEqual(self.rate(1,6000).status_code,200)
        self.assertEqual(self.rate(2,7000).status_code,200)
        self.assertEqual(self.post('/approve/1',{}).status_code,200)
        data=self.get('/finance/dashboard').json
        f=next(d for d in data['forecasts'] if d['year']==2026)
        self.assertEqual(f['hours_weekly_status'][-1],dict(week=53,open=0,submitted=7,approved=22))
        self.assertEqual(f['periods'][-1]['approved_hours'],22)
        self.assertEqual(f['periods'][-1]['net_cents'],520000)
        self.assertEqual(f['periods'][-1]['actual_sales_cents'],None)
        self.assertEqual(next(d for d in data['forecasts'] if d['year']==2027)['hours_weekly_status'][0]['open'],2)
        with server.db() as c:
            self.assertEqual(hours_weekly_status(c,2026)[-1]['approved'],22)

    def test_week_release_clears_obsolete_snapshots_and_concept(self):
        self.assertEqual(self.rate(1,6000).status_code,200)
        with server.db() as c:
            c.execute("INSERT INTO hours(id,person,work,day,hours,owner,status) VALUES(8,1,1,'2027-01-11',8,'worker','submitted')")
        self.assertEqual(self.post('/approve/8',{}).status_code,200)
        self.assertEqual(self.post('/week-locks/2027/2/close',{}).status_code,200)
        self.assertEqual(self.post('/week-locks/permissions',dict(name='director',can_release=True)).status_code,200)
        self.assertEqual(self.post('/week-locks/2027/2/release',dict(reason='Correctie')).status_code,200)
        with server.db() as c:
            self.assertEqual(c.execute('SELECT status FROM hours WHERE id=8').fetchone()[0],'open')
            self.assertIsNone(c.execute('SELECT 1 FROM approved_hour_sales WHERE hour_id=8').fetchone())
            self.assertIsNone(c.execute('SELECT 1 FROM approved_hour_costs WHERE hour_id=8').fetchone())
            self.assertIsNone(c.execute('SELECT 1 FROM invoice_drafts WHERE auto_work=1 AND auto_year=2027 AND auto_week=2 AND archived=0').fetchone())
            # Simulate the stale snapshot a legacy release could leave.
            c.execute("INSERT INTO approved_hour_sales(hour_id,rate_cents,approved_by) VALUES(8,6000,'director')")
        self.assertEqual(self.rate(1,6500,expected=6000).status_code,200)
        self.assertEqual(self.post('/hours/submit',dict(owner='worker',year=2027,week=2)).status_code,200)
        self.assertEqual(self.post('/approve/8',{}).status_code,200)
        with server.db() as c:
            self.assertEqual(c.execute('SELECT rate_cents FROM approved_hour_sales WHERE hour_id=8').fetchone()[0],6500)

    def test_real_report_pdf_access_status_and_failures(self):
        route='/works/1/hours-report.pdf?start=2026-12-28&end=2027-01-03&status=approved'
        for who in ('director','admin','planner'):
            r=self.get(route,who)
            self.assertEqual(r.status_code,200)
            self.assertEqual(r.mimetype,'application/pdf')
            self.assertTrue(r.data.startswith(b'%PDF-'))
            self.assertTrue(r.data.rstrip().endswith(b'%%EOF'))
            self.assertIn('attachment',r.headers['Content-Disposition'])
        self.assertEqual(self.get(route,'worker').status_code,403)
        self.assertEqual(self.get(route.replace('status=approved','status=bad')).status_code,400)
        self.assertEqual(self.get(route.replace('/1/','/999/')).status_code,404)
        with patch('work_hours_report.report',side_effect=RuntimeError('test render failure')):
            self.assertEqual(self.get(route).status_code,500)
        from reportlab.platypus import Table
        with patch('work_hours_report.Table',wraps=Table) as tbl:
            r=self.get(route)
            self.assertEqual(r.status_code,200)
            rows=tbl.call_args.args[0]
            self.assertEqual([x[1] for x in rows[1:]],['2026-12-29','2026-12-30','2027-01-03'])
            self.assertTrue(all(x[3]=='Goedgekeurd' for x in rows[1:]))


if __name__=='__main__':
    unittest.main()
