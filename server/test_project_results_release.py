import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from werkzeug.security import generate_password_hash
import server
from finance import project_results


class ProjectResultsReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        dbpatch=patch.object(server,'DB',str(Path(tmp.name)/'test.sqlite'))
        dbpatch.start()
        self.addCleanup(dbpatch.stop)
        server.init()
        self.client=server.app.test_client()
        with server.db() as c:
            for name,role in [('director','directie'),('worker','uitvoerder'),('admin','administratie'),('planner','planner')]:
                c.execute('INSERT INTO users(name,password,role) VALUES(?,?,?)',(name,generate_password_hash('local-password'),role))
            c.execute("INSERT INTO works VALUES(1,'Project A'),(2,'Project B'),(3,'Project C')")
            c.execute("INSERT INTO people VALUES(1,'Persoon',30,95)")
            c.executescript("""
              INSERT INTO hours(id,person,work,day,hours,owner,status) VALUES
                (1,1,1,'2020-12-01',8,'worker','approved'),
                (2,1,1,'2020-12-02',4,'worker','submitted'),
                (3,1,2,'2020-12-01',2,'worker','approved'),
                (4,1,3,'2020-12-01',1,'worker','approved');
              INSERT INTO approved_hour_costs(hour_id,rate_cents,approved_by) VALUES
                (1,4000,'director'),(4,3000,'director');
              INSERT INTO expenses(work,owner,category,day,description,total_cents,vat_cents,status) VALUES
                (1,'worker','material','2020-12-03','Materiaal',12100,2100,'approved'),
                (1,'worker','parking','2020-12-03','Parkeren',2420,420,'paid'),
                (1,'worker','other','2020-12-03','Open',10000,0,'submitted'),
                (1,'worker','other','2020-12-03','Afgekeurd',10000,0,'rejected');
              INSERT INTO billing_contracts(work,mode,fixed_price_cents) VALUES(1,'gemengd',250000);
              INSERT INTO invoice_drafts(actor,payload) VALUES('director','{}');
            """)
            for ident,work,net in [(1,1,100000),(2,1,-20000),(3,2,50000)]:
                snapshot=json.dumps(dict(term=30,customer='Test',regular_cents=net,g_cents=0,net_cents=net,total_cents=net))
                c.execute("INSERT INTO invoices(id,number,work,issued,actor,snapshot) VALUES(?,?,?,'2020-12-04','director',?)",(ident,str(ident),work,snapshot))
            c.execute("INSERT INTO payments(invoice_id,reference,day,amount_cents,account,actor) VALUES(1,'bank','2020-12-05',10000,'regular','director')")
    def login(self,name):
        response=self.client.post('/login',json=dict(name=name,password='local-password'))
        self.assertEqual(response.status_code,200)
        return response.json
    def headers(self,name):
        return {'Authorization':'Bearer '+self.login(name)['token']}
    def test_project_margin_frozen_and_without_double_counting(self):
        with server.db() as c:
            rows={r['work']:r for r in project_results(c,date(2020,12,31))}
            a,b,z=rows[1],rows[2],rows[3]
            self.assertEqual((a['revenue_cents'],a['labor_cost_cents'],a['expense_cost_cents'],a['result_cents'],a['margin_percent']),(80000,32000,12000,36000,45))
            self.assertEqual((a['pending_hours'],a['pending_expenses']),(4,1))
            self.assertIsNone(b['result_cents'])
            self.assertIsNone(b['margin_percent'])
            self.assertEqual(b['missing_cost_hours'],2)
            self.assertEqual(z['result_cents'],-3000)
            self.assertIsNone(z['margin_percent'])
            c.execute("UPDATE people SET verkoop=120 WHERE id=1")
            self.assertEqual(project_results(c,date(2020,12,31))[0],a)
            self.assertEqual(project_results(c,date(2019,12,31))[0]['revenue_cents'],0)
        h=self.headers('director')
        results=self.client.get('/finance/project-results',headers=h)
        self.assertEqual(results.status_code,200)
        self.assertEqual(results.json[0]['margin_percent'],45)
        dashboard=self.client.get('/finance/dashboard',headers=h)
        self.assertEqual(dashboard.status_code,200)
        self.assertEqual(dashboard.json['project_results'],results.json)
        for name in ('worker','admin','planner'):
            self.assertEqual(self.client.get('/finance/project-results',headers=self.headers(name)).status_code,403)
        self.assertEqual(self.client.get('/finance/project-results').status_code,401)
    def test_release_acknowledged_per_account_and_version(self):
        first=self.login('director')
        notice=first['release']
        self.assertEqual(notice['version'],server.RELEASE_VERSION)
        self.assertIsNotNone(self.login('director')['release'])
        h={'Authorization':'Bearer '+first['token']}
        self.assertEqual(self.client.post('/release/acknowledge',headers=h,json={'version':'unknown'}).status_code,409)
        self.assertEqual(self.client.post('/release/acknowledge',headers=h,json={'version':notice['version']}).status_code,200)
        self.assertIsNone(self.login('director')['release'])
        worker=self.login('worker')['release']
        self.assertIsNotNone(worker)
        self.assertFalse(any('projectresultaat' in v for v in worker['changes']))
        with patch.object(server,'RELEASE_VERSION','next-release'):
            self.assertEqual(self.login('director')['release']['version'],'next-release')
