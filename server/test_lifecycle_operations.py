import unittest
import test_api
import server

class LifecycleOperationsTests(unittest.TestCase):
    setUp = test_api.ApiTest.setUp
    tearDown = test_api.ApiTest.tearDown
    login = test_api.ApiTest.login

    def seed(self):
        with server.db() as c:
            c.execute("INSERT INTO works(id,name) VALUES(1,'Testwerk')")
            c.execute("INSERT INTO people(id,name) VALUES(1,'Testmedewerker')")
            c.execute("INSERT INTO planning(work,week,count) VALUES(1,1,5)")
            c.execute("INSERT INTO assignments VALUES(1,1,'2027-01-04',8,1)")

    def close_week(self):
        with server.db() as c:
            c.execute("""INSERT INTO week_locks
                (year,week,status,checked_by)
                VALUES(2027,1,'closed','director')""")

    def test_planning_delete(self):
        self.seed()
        h=self.login('director')
        path='/planning/records/delete'
        data={'work':1,'week':1,'expected':4}
        self.assertEqual(self.client.post(
            path,headers=h,json=data).status_code,409)
        data['expected']=5
        self.assertEqual(self.client.post(
            path,headers=h,json=data).status_code,200)
        with server.db() as c:
            self.assertEqual(c.execute(
                'SELECT count(*) FROM planning'
            ).fetchone()[0],0)

    def test_closed_planning(self):
        self.seed()
        self.close_week()
        self.assertEqual(self.client.post(
            '/planning/records/delete',
            headers=self.login('director'),
            json={'work':1,'week':1,'expected':5}
        ).status_code,409)

    def test_assignment_revision(self):
        self.seed()
        h=self.login('director')
        path='/assignments/records/delete'
        data={'person':1,'work':1,
              'day':'2027-01-04','expected':0}
        self.assertEqual(self.client.post(
            path,headers=h,json=data).status_code,409)
        data['expected']=1
        self.assertEqual(self.client.post(
            path,headers=h,json=data).status_code,200)

    def test_closed_assignment(self):
        self.seed()
        self.close_week()
        self.assertEqual(self.client.post(
            '/assignments/records/delete',
            headers=self.login('director'),
            json={'person':1,'work':1,
                  'day':'2027-01-04','expected':1}
        ).status_code,409)

    def seed_hours(self,status='open'):
        self.seed()
        with server.db() as c:
            c.execute("""INSERT INTO hours
                (id,person,work,day,hours,owner,status)
                VALUES(1,1,1,'2027-01-04',8,'director',?)""",
                (status,))

    def test_open_hours_delete(self):
        self.seed_hours()
        h=self.login('director')
        path='/hours/records/1/delete'
        self.assertEqual(self.client.post(
            path,headers=h,json={'expected':7}
        ).status_code,409)
        self.assertEqual(self.client.post(
            path,headers=h,json={'expected':8}
        ).status_code,200)

    def test_approved_hours_protected(self):
        self.seed_hours('approved')
        self.assertEqual(self.client.post(
            '/hours/records/1/delete',
            headers=self.login('director'),
            json={'expected':8}
        ).status_code,409)

    def test_assignment_with_hours_protected(self):
        self.seed_hours()
        self.assertEqual(self.client.post(
            '/assignments/records/delete',
            headers=self.login('director'),
            json={'person':1,'work':1,
                  'day':'2027-01-04','expected':1}
        ).status_code,409)

    def test_closed_hours(self):
        self.seed_hours()
        self.close_week()
        self.assertEqual(self.client.post(
            '/hours/records/1/delete',
            headers=self.login('director'),
            json={'expected':8}
        ).status_code,409)

    def test_grant_revoke(self):
        self.seed()
        director=self.login('director')
        path='/planning/records/delete'
        data={'work':1,'week':1,'expected':5}

        for allowed,expected in [(False,403),(True,409),(False,403)]:
            self.assertEqual(self.client.post(
                '/roles/functions',headers=director,
                json={'role':'planner','screen':'planning',
                      'function':'delete','allowed':allowed}
            ).status_code,200)

            planner=self.login('planner')
            self.assertEqual(self.client.post(
                path,headers=planner,
                json={**data,'expected':99}
            ).status_code,expected)

    def test_invoiced_hours_protected(self):
        self.seed_hours()
        with server.db() as c:
            c.execute("""INSERT INTO invoices
                (id,number,work,issued,actor,snapshot)
                VALUES(1,'TEST-001',1,'2027-01-05',
                       'director','{}')""")
            c.execute("INSERT INTO invoice_hours VALUES(1,1)")

        self.assertEqual(self.client.post(
            '/hours/records/1/delete',
            headers=self.login('director'),
            json={'expected':8}
        ).status_code,409)

        with server.db() as c:
            self.assertEqual(c.execute(
                'SELECT count(*) FROM invoice_hours'
            ).fetchone()[0],1)
            self.assertEqual(c.execute(
                'SELECT count(*) FROM hours'
            ).fetchone()[0],1)

    def test_row_delete_is_atomic_and_rejects_stale_membership(self):
        self.seed_hours()
        with server.db() as c:
            c.execute("""INSERT INTO hours(person,work,day,hours,owner,status)
                VALUES(1,1,'2027-01-05',3,'worker','submitted')""")
        headers=self.login('director')
        path='/hours/records/row/delete'
        expected=[[1,'2027-01-04',8,'director']]
        data=dict(person=1,work=1,year=2027,week=1,expected=expected)
        self.assertEqual(self.client.post(path,json=data,headers=headers).status_code,409)
        expected.append([2,'2027-01-05',3,'worker'])
        self.assertEqual(self.client.post(path,json=data,headers=headers).status_code,409)
        with server.db() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM hours').fetchone()[0],2)
            c.execute("UPDATE hours SET status='open' WHERE id=2")
        self.assertEqual(self.client.post(path,json=data,headers=headers).status_code,200)
        history=self.client.get('/hours/records/history',headers=headers).json
        self.assertEqual(len(history),2)
        self.assertTrue(all(entry['actor']=='director' for entry in history))
        with server.db() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM assignments').fetchone()[0],1)

    def test_correction_requires_review_and_preserves_invoices(self):
        self.seed_hours('approved')
        director=self.login('director')
        path='/hours/records/1/correct'
        original=self.client.get('/hours',headers=director).json[0]
        data=dict(original,expected=8,hours=6,reason='Werkbon gecontroleerd')
        self.assertEqual(self.client.post(path,headers=self.login('worker'),json=data).status_code,403)
        self.assertEqual(self.client.post(path,headers=director,json=data).status_code,200)
        self.assertEqual(self.client.post(path,headers=director,json=data).status_code,409)
        updated=self.client.get('/hours',headers=director).json[0]
        self.assertEqual((updated['status'],updated['hours']),('submitted',6))
        with server.db() as c:
            c.execute("INSERT INTO invoices VALUES(1,'F1',1,'2027-01-05','director','{}')")
            c.execute('INSERT INTO invoice_hours VALUES(1,1)')
        data.update(status='submitted',expected=6,hours=5)
        self.assertEqual(self.client.post(path,headers=director,json=data).status_code,409)
        self.assertIn('Werkbon gecontroleerd',self.client.get('/hours/records/history',headers=director).json[0]['action'])
