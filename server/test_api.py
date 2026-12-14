import os,tempfile,unittest
from werkzeug.security import generate_password_hash
import server

class ApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.old=server.DB
        server.DB=os.path.join(self.tmp.name,'test.sqlite')
        server.init()
        with server.db() as c:
            for name,role in [('director','directie'),('worker','uitvoerder'),('planner','planner')]:
                c.execute('INSERT INTO users(name,password,role) VALUES(?,?,?)',(name,generate_password_hash('test-only-password'),role))
        self.client=server.app.test_client()
    def tearDown(self):
        server.DB=self.old
        self.tmp.cleanup()
    def login(self,name):
        r=self.client.post('/login',json={'name':name,'password':'test-only-password'})
        self.assertEqual(r.status_code,200)
        return {'Authorization':'Bearer '+r.json['token']}
    def test_health(self):
        r=self.client.get('/health')
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.headers['Cache-Control'],'no-store')
    def test_anonymous(self):
        for path in ['/people','/works','/planning','/hours','/invoices','/finance/ledger','/work-access']:
            self.assertEqual(self.client.get(path).status_code,401,path)
    def test_roles(self):
        h=self.login('worker')
        for path in ['/invoices','/finance/ledger','/finance/dashboard','/work-access','/planning']:
            self.assertEqual(self.client.get(path,headers=h).status_code,403,path)
        h=self.login('director')
        self.assertEqual(self.client.get('/work-access',headers=h).status_code,200)
    def test_explicit_planning_grant_and_revocation(self):
        with server.db() as c:
            c.execute('INSERT INTO users(name,password,role) VALUES(?,?,?)',('admin',generate_password_hash('test-only-password'),'administratie'))
            c.execute("INSERT INTO role_function_rights VALUES('administratie','planning.edit',1)")
        director=self.login('director')
        admin=self.login('admin')
        self.assertEqual(self.client.post('/planning/batch',json=[],headers=admin).status_code,403)
        for allowed,expected in [(True,200),(False,403)]:
            self.assertEqual(self.client.post('/roles/functions',json={'role':'administratie','screen':'planning','function':'edit','allowed':allowed},headers=director).status_code,200)
            admin=self.login('admin')
            self.assertEqual(self.client.post('/planning/batch',json=[],headers=admin).status_code,expected)
    def test_invoice_screen_denies_related_routes(self):
        with server.db() as c:
            c.execute('INSERT INTO users(name,password,role) VALUES(?,?,?)',('admin',generate_password_hash('test-only-password'),'administratie'))
        director=self.login('director')
        self.assertEqual(self.client.post('/roles/screens',json={'role':'administratie','screen':'invoices','allowed':False},headers=director).status_code,200)
        admin=self.login('admin')
        self.assertEqual(self.client.get('/invoices/drafts',headers=admin).status_code,403)
        self.assertEqual(self.client.get('/billing/contracts',headers=admin).status_code,403)
    def test_separate_rate_read_permissions(self):
        with server.db() as c:
            c.execute("INSERT INTO people(name,inkoop,verkoop) VALUES('Test person',25,50)")
        director=self.login('director')
        planner=self.login('planner')
        self.assertNotIn('inkoop',self.client.get('/people',headers=planner).json[0])
        self.assertNotIn('verkoop',self.client.get('/people',headers=planner).json[0])
        for allowed in (True,False):
            self.assertEqual(self.client.post('/roles/functions',headers=director,json={'role':'planner','screen':'people','function':'inkoop_view','allowed':allowed}).status_code,200)
            planner=self.login('planner')
            row=self.client.get('/people',headers=planner).json[0]
            self.assertEqual('inkoop' in row,allowed)
            self.assertNotIn('verkoop',row)
        self.assertEqual(self.client.get('/finance/rates',headers=planner).status_code,403)
    def test_independent_rate_write_permissions(self):
        with server.db() as c:
            ident=c.execute("INSERT INTO people(name,inkoop,verkoop) VALUES('Rate test',25,50)").lastrowid
        director=self.login('director')
        for operation in ('edit','inkoop_view','inkoop_edit'):
            self.assertEqual(self.client.post('/roles/functions',headers=director,json={'role':'planner','screen':'people','function':operation,'allowed':True}).status_code,200)
        planner=self.login('planner')
        data={'id':ident,'name':'Rate test','inkoop':30,'expected':{'name':'Rate test','inkoop':25}}
        self.assertEqual(self.client.post('/people/manage',headers=planner,json=data).status_code,200)
        data={'id':ident,'name':'Rate test','verkoop':60,'expected':{'name':'Rate test','verkoop':50}}
        self.assertEqual(self.client.post('/people/manage',headers=planner,json=data).status_code,403)
        with server.db() as c:
            row=c.execute('SELECT inkoop,verkoop FROM people WHERE id=?',(ident,)).fetchone()
            self.assertEqual(tuple(row),(30,50))
        self.assertEqual(self.client.post('/roles/functions',headers=director,json={'role':'planner','screen':'people','function':'inkoop_view','allowed':False}).status_code,200)
        planner=self.login('planner')
        self.assertEqual(self.client.post('/people/manage',headers=planner,json={'id':ident,'name':'Rate test','inkoop':35,'expected':{'name':'Rate test','inkoop':30}}).status_code,403)

    def test_management_employee_rate_update_is_guarded_and_preserves_approval(self):
        with server.db() as c:
            c.execute("INSERT INTO people(id,name,inkoop,verkoop) VALUES(1,'Rate test',25,50)")
            c.execute("INSERT INTO works(id,name) VALUES(1,'Regiewerk')")
            c.execute("INSERT INTO hours(id,person,work,day,hours,owner,status) VALUES(1,1,1,'2027-01-04',8,'worker','submitted')")
            c.execute("INSERT INTO employee_sales_rates(person,rate_cents,changed_by) VALUES(1,6000,'test')")
        director=self.login('director')
        self.assertEqual(self.client.post('/approve/1',json={},headers=director).status_code,200)
        row=self.client.get('/people?status=active',headers=director).json[0]
        data=dict(id=row['id'],generation=row['generation'],name=row['name'],
                  expected=dict(name=row['name'],customer_sell=row['customer_sell']),customer_sell=57.50)
        self.assertEqual(self.client.post('/people/manage',json=data,headers=director).status_code,200)
        self.assertEqual(self.client.post('/people/manage',json=data,headers=director).status_code,409)
        with server.db() as c:
            self.assertEqual(tuple(c.execute('SELECT inkoop,verkoop FROM people WHERE id=1').fetchone()),(25,50))
            self.assertEqual(c.execute('SELECT rate_cents FROM employee_sales_rates WHERE person=1').fetchone()[0],5750)
            self.assertEqual(c.execute('SELECT rate_cents FROM approved_hour_sales WHERE hour_id=1').fetchone()[0],6000)
            self.assertEqual(c.execute('SELECT rate_cents FROM approved_hour_costs WHERE hour_id=1').fetchone()[0],5000)
            import json
            audit=c.execute("SELECT action FROM audit WHERE action LIKE '%verkooptarief medewerker gewijzigd%'").fetchone()
            self.assertEqual(json.loads(audit[0])['after'],57.5)

    def test_logout(self):
        h=self.login('director')
        self.assertEqual(self.client.post('/logout',headers=h).status_code,200)
        self.assertEqual(self.client.get('/people',headers=h).status_code,401)
    def test_rate_limit(self):
        for i in range(5):
            self.assertEqual(self.client.post('/login',json={'name':'unknown','password':'wrong'}).status_code,401)
        self.assertEqual(self.client.post('/login',json={'name':'unknown','password':'wrong'}).status_code,429)

if __name__=='__main__': unittest.main(verbosity=2)
