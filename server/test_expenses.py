import os
import tempfile
import unittest
import base64
from datetime import date
from werkzeug.security import generate_password_hash
import server


class ExpenseTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = server.DB
        server.DB = os.path.join(self.tmp.name,'test.sqlite')
        server.init()

        with server.db() as c:
            for name,role in (
                ('director','directie'),
                ('worker','uitvoerder'),
                ('other','uitvoerder'),
                ('admin','administratie'),
                ('planner','planner')
            ):
                c.execute(
                    'INSERT INTO users(name,password,role) VALUES(?,?,?)',
                    (name,generate_password_hash('test-password'),role)
                )

            c.execute("INSERT INTO works(id,name) VALUES(1,'Project A')")
            c.execute("INSERT INTO works(id,name) VALUES(2,'Project B')")
            c.execute("INSERT INTO work_access VALUES('worker',1)")
            c.execute("INSERT INTO work_access VALUES('other',1)")

        self.client = server.app.test_client()

    def tearDown(self):
        server.DB = self.old
        self.tmp.cleanup()

    def login(self,name):
        r=self.client.post('/login',json={
            'name':name,'password':'test-password'
        })
        self.assertEqual(r.status_code,200)
        return {'Authorization':'Bearer '+r.json['token']}

    def data(self):
        return {
            'work':1,
            'category':'parking',
            'day':date.today().isoformat(),
            'description':'Parkeren project A',
            'supplier':'Parkeergarage',
            'total_cents':1250,
            'vat_cents':0
        }

    def create(self,headers):
        r=self.client.post(
            '/expenses/save',headers=headers,json=self.data()
        )
        self.assertEqual(r.status_code,200)
        return '/expenses/'+str(r.json['id'])

    def receipt(self,path,headers):
        r=self.client.post(
            path+'/receipt',headers=headers,json={
                'revision':1,
                'mime':'application/pdf',
                'data':base64.b64encode(
                    b'%PDF-1.4 test'
                ).decode()
            }
        )
        self.assertEqual(r.status_code,200)

    def test_expense_chain(self):
        worker=self.login('worker')
        director=self.login('director')
        other=self.login('other')
        admin=self.login('admin')

        self.assertEqual(self.client.post(
            '/expenses/save',headers=worker,
            json={**self.data(),'work':2}
        ).status_code,403)

        path=self.create(worker)

        self.assertEqual(self.client.get(
            '/expenses',headers=other
        ).json,[])

        self.assertEqual(self.client.post(
            path+'/submit',headers=worker,json={'revision':1}
        ).status_code,400)

        self.receipt(path,worker)

        self.assertEqual(self.client.get(
            path+'/receipt',headers=other
        ).status_code,403)

        self.assertEqual(self.client.post(
            path+'/submit',headers=worker,json={'revision':1}
        ).status_code,409)

        self.assertEqual(self.client.post(
            path+'/submit',headers=worker,json={'revision':2}
        ).status_code,200)

        for headers in (worker,admin):
            self.assertEqual(self.client.post(
                path+'/review',headers=headers,
                json={'revision':3,'status':'approved'}
            ).status_code,403)

        self.assertEqual(self.client.post(
            path+'/review',headers=director,
            json={'revision':3,'status':'approved'}
        ).status_code,200)

        # Own history remains readable after approval, while other supervisors
        # on the very same project remain unable to see it.
        history=self.client.get('/expenses',headers=worker).json
        self.assertEqual([(r['owner'],r['status'],r['total_cents']) for r in history],
                         [('worker','approved',1250)])
        self.assertEqual(self.client.get('/expenses',headers=other).json,[])
        self.assertEqual(self.client.get(path+'/receipt',headers=worker).status_code,200)

        totals=self.client.get(
            '/expenses/totals',headers=director
        ).json

        self.assertEqual(totals[0]['total_cents'],1250)
        self.assertEqual(totals[0]['open_cents'],1250)

        self.assertEqual(self.client.post(
            path+'/paid',headers=admin,json={
                'revision':4,
                'reference':'BANK-TEST',
                'day':date.today().isoformat()
            }
        ).status_code,200)

        totals=self.client.get(
            '/expenses/totals',headers=director
        ).json

        self.assertEqual(totals[0]['open_cents'],0)
        self.assertEqual(totals[0]['total_cents'],1250)
        history=self.client.get('/expenses',headers=worker).json
        self.assertEqual([(r['owner'],r['status'],r['total_cents']) for r in history],
                         [('worker','paid',1250)])
        self.assertEqual(self.client.get('/expenses',headers=other).json,[])

    def test_access(self):
        self.assertEqual(
            self.client.get('/expenses').status_code,401
        )
        self.assertEqual(self.client.get(
            '/expenses',headers=self.login('planner')
        ).status_code,403)

    def test_invalid_amount(self):
        worker=self.login('worker')
        for amount in (0,-1,12.5,True):
            self.assertEqual(self.client.post(
                '/expenses/save',headers=worker,
                json={**self.data(),'total_cents':amount}
            ).status_code,400)

    def test_rejection_requires_reason(self):
        worker=self.login('worker')
        director=self.login('director')
        path=self.create(worker)
        self.receipt(path,worker)

        self.assertEqual(self.client.post(
            path+'/submit',headers=worker,
            json={'revision':2}
        ).status_code,200)

        self.assertEqual(self.client.post(
            path+'/review',headers=director,
            json={'revision':3,'status':'rejected'}
        ).status_code,400)

        self.assertEqual(self.client.post(
            path+'/review',headers=director,
            json={
                'revision':3,
                'status':'rejected',
                'note':'Bon onvoldoende leesbaar'
            }
        ).status_code,200)

    def test_self_approval_blocked(self):
        director=self.login('director')
        path=self.create(director)
        self.receipt(path,director)

        self.assertEqual(self.client.post(
            path+'/submit',headers=director,
            json={'revision':2}
        ).status_code,200)

        self.assertEqual(self.client.post(
            path+'/review',headers=director,
            json={'revision':3,'status':'approved'}
        ).status_code,403)

    def test_screen_permission(self):
        director=self.login('director')

        self.assertEqual(self.client.post(
            '/roles/screens',headers=director,json={
                'role':'uitvoerder',
                'screen':'expenses',
                'allowed':False
            }
        ).status_code,200)

        worker=self.login('worker')

        self.assertEqual(self.client.get(
            '/expenses',headers=worker
        ).status_code,403)

    def test_management_exposes_expense_rights(self):
        director = self.login('director')
        html = self.client.get('/').get_data(as_text=True)
        self.assertIn("screens=[['expenses','Declaraties']", html)
        self.assertIn("['Declaraties invoeren',['expenses_save','expenses_receipt_write','expenses_ocr']]", html)
        self.assertIn("moduleRights.expenses?.view!==false", html)
        rights = self.client.get('/roles/functions', headers=director).json
        self.assertEqual(set(rights['labels']['expenses']),
                         {'view','edit','submit','approve','payment'})
        self.assertTrue(rights['rights']['uitvoerder']['expenses']['edit'])
        self.assertFalse(rights['rights']['uitvoerder']['expenses']['approve'])

    def test_expense_function_denial_is_enforced(self):
        director = self.login('director')
        worker = self.login('worker')
        path = self.create(worker)
        self.receipt(path, worker)
        for operation, endpoint, data in (
            ('edit', '/expenses/save', self.data()),
            ('submit', path+'/submit', {'revision':2}),
        ):
            self.assertEqual(self.client.post('/roles/functions',
                headers=director, json={'role':'uitvoerder',
                'screen':'expenses','function':operation,
                'allowed':False}).status_code, 200)
            worker = self.login('worker')
            self.assertEqual(self.client.post(endpoint, headers=worker,
                json=data).status_code, 403)
        self.assertEqual(self.client.post('/roles/functions',
            headers=director, json={'role':'uitvoerder',
            'screen':'expenses','function':'view',
            'allowed':False}).status_code, 200)
        worker = self.login('worker')
        self.assertEqual(self.client.get('/expenses',headers=worker).status_code,403)
        self.assertEqual(self.client.get(path+'/receipt',headers=worker).status_code,403)
