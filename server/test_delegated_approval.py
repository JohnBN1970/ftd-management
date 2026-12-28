import os
import tempfile
import unittest
from werkzeug.security import generate_password_hash
import server
from employee_scope import save

class DelegatedApprovalTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = server.DB
        server.DB = os.path.join(
            self.tmp.name, 'approval.sqlite'
        )
        server.init()
        with server.db() as c:
            for name, role in (
                ('director', 'directie'),
                ('worker', 'uitvoerder'),
                ('other', 'uitvoerder')
            ):
                c.execute(
                    'INSERT INTO users(name,password,role) '
                    'VALUES(?,?,?)',
                    (name, generate_password_hash(
                        'test-password'), role)
                )

            c.execute("INSERT INTO works(id,name) VALUES(1,'A'),(2,'B')")
            c.execute("INSERT INTO people(id,name) VALUES(1,'A'),(2,'B')")
            c.execute("INSERT INTO work_access VALUES('worker',1)")
            save(c, 'worker', 'selected', [1])

            for ident, person, work, owner, day in (
                (1,1,1,'worker','2026-12-21'),
                (2,1,1,'other','2026-12-22'),
                (3,1,2,'other','2026-12-23'),
                (4,2,1,'other','2026-12-24'),
                (5,1,1,'other','2026-12-25')
            ):
                c.execute(
                    'INSERT INTO hours '
                    '(id,person,work,day,hours,owner,status) '
                    "VALUES(?,?,?,?,?,?,'submitted')",
                    (ident,person,work,day,8,owner)
                )

        self.client = server.app.test_client()
        self.director = self.login('director')

    def tearDown(self):
        server.DB = self.old
        self.tmp.cleanup()

    def login(self, name):
        r = self.client.post('/login', json={
            'name':name,
            'password':'test-password'
        })
        self.assertEqual(r.status_code,200)
        return {'Authorization':'Bearer '+r.json['token']}

    def grant(self, allowed):
        r = self.client.post(
            '/roles/functions',
            headers=self.director,
            json={
                'role':'uitvoerder',
                'screen':'hours',
                'function':'approve',
                'allowed':allowed
            }
        )
        self.assertEqual(r.status_code,200,r.data)

    def approve(self, ident, headers):
        return self.client.post(
            '/approve/'+str(ident),
            headers=headers,json={}
        )

    def test_approval_queue(self):
        worker = self.login('worker')
        route = '/hours/approval-queue'

        self.assertEqual(
            self.client.get(route, headers=worker).status_code,403
        )

        self.grant(True)
        worker = self.login('worker')

        response = self.client.get(route,headers=worker)
        self.assertEqual(response.status_code,200,response.data)

        rows = response.json
        self.assertEqual({r['id'] for r in rows},{2,5})

        for row in rows:
            self.assertNotEqual(row['owner'],'worker')
            self.assertEqual(row['employee'],'A')
            self.assertEqual(row['project'],'A')
            self.assertNotIn('rate_cents',row)

        own = self.client.get('/hours',headers=worker).json
        self.assertEqual({r['id'] for r in own},{1})

        self.assertEqual(self.approve(2,worker).status_code,200)
        rows = self.client.get(route,headers=worker).json
        self.assertEqual({r['id'] for r in rows},{5})

        self.grant(False)
        worker = self.login('worker')
        self.assertEqual(
            self.client.get(route,headers=worker).status_code,403
        )

    def test_four_eyes(self):
        worker = self.login('worker')

        self.assertEqual(
            self.approve(2,worker).status_code,403
        )
        print('PASS: onbevoegde goedkeuring geblokkeerd')

        self.grant(True)
        worker = self.login('worker')

        self.assertEqual(
            self.approve(1,worker).status_code,409
        )
        print('PASS: zelfgoedkeuring geblokkeerd')

        self.assertEqual(
            self.approve(3,worker).status_code,403
        )
        print('PASS: projectgrens gehandhaafd')

        self.assertEqual(
            self.approve(4,worker).status_code,403
        )
        print('PASS: medewerkersgrens gehandhaafd')

        r = self.approve(2,worker)
        self.assertEqual(r.status_code,200,r.data)
        print('PASS: bevoegde goedkeuring')

        with server.db() as c:
            self.assertEqual(c.execute(
                'SELECT status FROM hours WHERE id=2'
            ).fetchone()[0],'approved')
            self.assertTrue(c.execute(
                "SELECT 1 FROM audit WHERE actor='worker' "
                "AND action='approved 2'"
            ).fetchone())

        print('PASS: opslag en audit')

        r = self.client.post(
            '/week-locks/2026/52/close',
            headers=worker,json={}
        )
        self.assertEqual(r.status_code,403)
        print('PASS: weekafsluiting geblokkeerd')

        self.grant(False)
        worker = self.login('worker')

        self.assertEqual(
            self.approve(5,worker).status_code,403
        )
        print('PASS: ingetrokken bevoegdheid')

        r = self.approve(1,self.director)
        self.assertEqual(r.status_code,200,r.data)

        rows = self.client.get(
            '/hours',headers=worker
        ).json

        self.assertTrue(any(
            r['id']==1 and r['status']=='approved'
            for r in rows
        ))
        print('PASS: eigen goedgekeurde uren zichtbaar')

if __name__ == '__main__':
    unittest.main()
