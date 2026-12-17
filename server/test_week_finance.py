import os
import tempfile
import unittest
from werkzeug.security import generate_password_hash
import server


class WeekFinanceTest(unittest.TestCase):
    path='/hours/week-finance/2026/53'

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.old=server.DB
        server.DB=os.path.join(self.tmp.name,'test.sqlite')
        server.init()
        with server.db() as c:
            for name,role in [('director','directie'),('worker','uitvoerder'),('other','uitvoerder'),('planner','planner'),('admin','administratie')]:
                c.execute('INSERT INTO users(name,password,role) VALUES(?,?,?)',(name,generate_password_hash('test-password'),role))
            c.executescript("""
              INSERT INTO people VALUES(1,'Monteur A',40,48),(2,'Monteur B',35,42),(3,'Afgeschermd',60,90),(4,'Ingepland',22,28);
              INSERT INTO works VALUES(1,'Werk A'),(2,'Werk B'),(3,'Verborgen werk');
              INSERT INTO employee_scope VALUES('worker','selected'),('other','all');
              INSERT INTO employee_scope_members VALUES('worker',1),('worker',2),('worker',4);
              INSERT INTO work_access VALUES('worker',1),('worker',2),('other',1);
              INSERT INTO assignments VALUES(4,1,'2026-12-29',8,1),(3,1,'2026-12-29',8,1);
              INSERT INTO hours(id,person,work,day,hours,owner,status) VALUES
              (1,1,1,'2026-12-28',8,'worker','submitted'),
              (2,1,1,'2026-12-29',2.5,'worker','open'),
              (3,2,2,'2027-01-03',8,'worker','submitted'),
              (4,3,1,'2026-12-30',8,'worker','open'),
              (5,1,3,'2026-12-31',8,'worker','open'),
              (6,2,1,'2026-12-31',8,'other','open'),
              (7,1,1,'2027-01-04',8,'worker','open');
              INSERT INTO expenses(id,work,owner,category,day,description,total_cents,vat_cents,status,receipt,receipt_type) VALUES
              (1,1,'worker','parking','2026-12-28','Parking',2500,0,'approved',X'255044462D','application/pdf'),
              (2,1,'worker','material','2026-12-29','Materiaal',12100,2100,'paid',NULL,NULL),
              (3,2,'worker','other','2027-01-03','Overig',500,0,'submitted',NULL,NULL),
              (4,2,'worker','other','2027-01-03','Concept',100,0,'draft',NULL,NULL),
              (5,2,'worker','other','2027-01-03','Afgewezen',100000,0,'rejected',NULL,NULL),
              (6,1,'other','other','2026-12-29','Andere eigenaar',900000,0,'paid',NULL,NULL),
              (7,3,'worker','other','2026-12-30','Verborgen',900000,0,'approved',NULL,NULL),
              (8,1,'worker','other','2027-01-04','Andere week',900000,0,'approved',NULL,NULL);
              INSERT INTO employee_sales_rates(person,rate_cents,changed_by) VALUES(1,10000,'director');
            """)
        self.client=server.app.test_client()

    def tearDown(self):
        server.DB=self.old
        self.tmp.cleanup()

    def login(self,name):
        response=self.client.post('/login',json={'name':name,'password':'test-password'})
        self.assertEqual(response.status_code,200)
        return {'Authorization':'Bearer '+response.json['token']}

    def report(self,headers):
        r=self.client.get(self.path,headers=headers)
        self.assertEqual(r.status_code,200,r.get_data(as_text=True))
        return r.json

    def test_scoped_live_totals_and_receipts(self):
        worker=self.login('worker')
        director=self.login('director')
        self.assertEqual(self.client.post('/approve/1',headers=director,json={}).status_code,200)
        r=self.report(worker)
        self.assertEqual((r['start'],r['end']),('2026-12-28','2027-01-03'))
        self.assertEqual([x['id'] for x in r['hour_lines']],[1,2,3])
        self.assertEqual([x['id'] for x in r['expenses']],[1,2,3,4,5])
        self.assertEqual({x['person'] for x in r['current_rates']},{1,2,4})
        self.assertEqual(r['registered']['hours'],18.5)
        self.assertEqual(r['registered']['buy_cents'],70000)
        self.assertEqual(r['registered']['all_in_cents'],84000)
        self.assertEqual(r['registered']['markup_cents'],14000)
        self.assertEqual(r['registered']['expense_cents'],15200)
        self.assertEqual(r['registered']['total_cents'],99200)
        self.assertEqual(r['approved']['total_cents'],53000)
        self.assertEqual(r['pending']['total_cents'],46200)
        self.assertFalse(r['complete'])
        self.assertEqual(sum(p['registered']['total_cents'] for p in r['projects']),99200)
        self.assertEqual(sum(p['registered']['total_cents'] for p in r['employees']),84000)
        self.assertNotIn('customer_sell',str(r))
        self.assertNotIn('Afgeschermd',str(r))
        self.assertEqual(self.client.get('/expenses/1/receipt',headers=worker).status_code,200)
        self.assertEqual(self.client.get('/expenses/6/receipt',headers=worker).status_code,403)
        self.assertEqual(self.client.post('/approve/3',headers=worker,json={}).status_code,403)
        self.assertEqual(self.client.get('/finance/rates',headers=worker).status_code,403)
        # Reopening the report after another registration reflects the new booked hours.
        with server.db() as c: c.execute('UPDATE hours SET hours=3 WHERE id=2')
        self.assertEqual(self.report(worker)['registered']['total_cents'],101600)

    def test_approval_freezes_both_rates_and_marks_legacy_unknown(self):
        worker=self.login('worker')
        director=self.login('director')
        self.assertEqual(self.client.post('/approve/1',headers=director,json={}).status_code,200)
        with server.db() as c:
            c.execute('UPDATE people SET inkoop=50,verkoop=60 WHERE id=1')
        r=self.report(worker)
        h=r['hour_lines'][0]
        self.assertEqual((h['buy_rate_cents'],h['all_in_rate_cents']), (4000,4800))
        self.assertEqual((r['hour_lines'][1]['buy_rate_cents'],r['hour_lines'][1]['all_in_rate_cents']),(5000,6000))
        with server.db() as c: c.execute('DELETE FROM approved_hour_original_costs WHERE hour_id=1')
        r=self.report(worker)
        self.assertIsNone(r['registered']['buy_cents'])
        self.assertIsNone(r['registered']['markup_cents'])
        self.assertEqual(r['registered']['missing_buy_hours'],8)
        self.assertIsNotNone(r['registered']['total_cents'])
        with server.db() as c: c.execute('DELETE FROM approved_hour_costs WHERE hour_id=1')
        self.assertIsNone(self.report(worker)['registered']['total_cents'])

    def test_close_then_reopen_and_reapprove(self):
        director=self.login('director')
        worker=self.login('worker')
        with server.db() as c:
            c.execute('DELETE FROM hours WHERE id IN (4,5,6)')
            c.execute("UPDATE hours SET status='submitted' WHERE id=2")
        for i in (1,2,3):
            self.assertEqual(self.client.post('/approve/'+str(i),headers=director,json={}).status_code,200)
        self.assertEqual(self.client.post('/week-locks/2026/53/close',headers=director,json={}).status_code,200)
        self.assertFalse(self.report(worker)['complete'])
        with server.db() as c:
            c.execute("UPDATE expenses SET status='approved' WHERE id IN (3,4)")
            c.execute("INSERT INTO week_lock_permissions VALUES('director',1)")
        self.assertTrue(self.report(worker)['complete'])
        self.assertEqual(self.client.post('/week-locks/2026/53/release',headers=director,json={'reason':'Correctie'}).status_code,200)
        self.assertFalse(self.report(worker)['closed'])
        with server.db() as c: c.execute("UPDATE hours SET status='submitted' WHERE id=1")
        self.assertEqual(self.client.post('/approve/1',headers=director,json={}).status_code,200)

    def test_permission_and_scope_denials(self):
        self.assertEqual(self.client.get(self.path).status_code,401)
        for role in ('planner','admin'):
            self.assertEqual(self.client.get(self.path,headers=self.login(role)).status_code,403)
        worker=self.login('worker')
        self.assertEqual(self.client.get('/hours/week-finance/2027/53',headers=worker).status_code,400)
        director=self.login('director')
        # Existing explicit rate denial remains authoritative.
        with server.db() as c: c.execute("INSERT INTO role_function_rights VALUES('uitvoerder','people.inkoop_view',0)")
        self.assertEqual(self.client.get(self.path,headers=worker).status_code,403)
        with server.db() as c:
            c.execute("DELETE FROM role_function_rights WHERE role='uitvoerder'")
            c.execute("INSERT INTO user_restrictions(name,denied) VALUES('worker','[\"expenses_read\"]')")
        self.assertEqual(self.client.get(self.path,headers=worker).status_code,403)
        with server.db() as c:
            c.execute("DELETE FROM user_restrictions WHERE name='worker'")
            c.execute("UPDATE employee_scope SET mode='none' WHERE name='worker'")
        r=self.report(worker)
        self.assertEqual(r['hour_lines'],[])
        self.assertEqual(r['current_rates'],[])
        self.assertEqual(r['registered']['expense_cents'],15200)
        with server.db() as c: c.execute("DELETE FROM work_access WHERE name='worker'")
        r=self.report(worker)
        self.assertEqual(r['registered']['total_cents'],0)
        self.assertEqual(r['expenses'],[])
        self.assertEqual(self.client.post('/roles/functions',headers=director,json={'role':'uitvoerder','screen':'hours','function':'week_finance','allowed':False}).status_code,200)
        self.assertEqual(self.client.get(self.path,headers=self.login('worker')).status_code,403)

if __name__=='__main__':
    unittest.main()
