"""Scoped delegation: employee management, frozen hourly costs and own PDF reporting."""
import os
import tempfile
import unittest
from unittest.mock import patch
from werkzeug.security import generate_password_hash
from reportlab.platypus import Table
from employee_scope import save, read
import server


class SupervisorEmployeeReportsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = server.DB
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(setattr, server, 'DB', self.old)
        server.DB = os.path.join(self.tmp.name, 'supervisor.sqlite')
        server.init()
        with server.db() as c:
            for name, role in [('director','directie'),('supervisor','uitvoerder'),('other','uitvoerder')]:
                c.execute('INSERT INTO users(name,password,role) VALUES(?,?,?)',
                          (name,generate_password_hash('local-password'),role))
            c.execute("INSERT INTO works(id,name) VALUES(1,'Eigen project'),(2,'Ander project')")
            c.execute("INSERT INTO people(id,name,inkoop,verkoop) VALUES(1,'Eigen medewerker',30,40),(2,'Andere medewerker',99,199)")
            c.execute("INSERT INTO work_access VALUES('supervisor',1)")
            save(c,'supervisor','selected',[1])
            save(c,'other','selected',[2])
        self.client=server.app.test_client()
        self.director=self.login('director')

    def login(self,name):
        r=self.client.post('/login',json={'name':name,'password':'local-password'})
        self.assertEqual(r.status_code,200)
        return {'Authorization':'Bearer '+r.json['token']}

    def get(self,path,h): return self.client.get(path,headers=h)
    def post(self,path,h,data): return self.client.post(path,headers=h,json=data)
    def grant(self,screen,operation,allowed=True):
        r=self.post('/roles/functions',self.director,dict(role='uitvoerder',screen=screen,function=operation,allowed=allowed))
        self.assertEqual(r.status_code,200,r.data)
    def enable(self):
        r=self.post('/roles/screens',self.director,dict(role='uitvoerder',screen='people',allowed=True))
        self.assertEqual(r.status_code,200)
        for op in ('add','edit','inkoop_view','inkoop_edit','verkoop_view','verkoop_edit'):
            self.grant('people',op)
        self.grant('hours','report')
        self.grant('hours','approve')
        return self.login('supervisor')
    def person_data(self,h,id):
        return next(r for r in self.get('/people?status=all',h).json if r['id']==id)
    def url(self,work=1,extra=''):
        return f'/works/{work}/hours-report.pdf?start=2026-12-01&end=2026-12-31{extra}'
    def test_explicit_grants_scoped_create_and_edit(self):
        h=self.login('supervisor')
        data=dict(name='Nieuw',inkoop=32,verkoop=42)
        self.assertEqual(self.post('/people/manage',h,data).status_code,403)
        self.assertEqual(self.get('/people',h).status_code,403)
        self.assertEqual(self.get(self.url(),h).status_code,403)
        h=self.enable()
        r=self.post('/people/manage',h,data)
        self.assertEqual(r.status_code,200,r.data)
        ident=r.json['id']
        with server.db() as c:
            self.assertEqual(read(c,'supervisor')['people'],[1,ident])
            self.assertEqual(read(c,'other')['people'],[2])
        # No assignments required; immediately available for hour entry.
        self.assertEqual({r['id'] for r in self.get('/hours/people',h).json},{1,ident})
        self.assertEqual({r['id'] for r in self.get('/people?status=all',h).json},{1,ident})
        row=self.person_data(h,ident)
        self.assertEqual((row['inkoop'],row['verkoop']),(32,42))
        self.assertNotIn('customer_sell',row)
        self.assertEqual(self.post('/people/manage',h,dict(id=2,name='Ander',inkoop=2,expected={})).status_code,403)
        self.assertEqual(self.post('/people/manage',h,dict(name='Verboden',customer_sell=99)).status_code,403)
        self.assertEqual(self.post('/people/manage',h,dict(id=ident,name=row['name'],expected=row,inkoop=-1)).status_code,400)
        edit=dict(id=ident,name=row['name'],generation=row['generation'],expected=row,inkoop=33,verkoop=43)
        self.assertEqual(self.post('/people/manage',h,edit).status_code,200)
        self.assertEqual(self.post('/people/manage',h,edit).status_code,409)
        self.grant('people','verkoop_view',False)
        h=self.login('supervisor')
        row=self.person_data(h,ident)
        self.assertNotIn('verkoop',row)
        self.assertEqual(self.post('/people/manage',h,dict(id=ident,name=row['name'],expected=row,verkoop=44)).status_code,403)
        self.assertEqual(self.get('/finance/project-results',h).status_code,403)
        self.assertEqual(self.get('/finance/rates',h).status_code,403)
        self.grant('people','add',False)
        h=self.login('supervisor')
        self.assertEqual(self.post('/people/manage',h,dict(name='Nieuw 2')).status_code,403)

    def test_full_hours_chain_pdf_and_frozen_cost(self):
        h=self.enable()
        row=self.post('/people/manage',h,dict(name='Nieuwe kracht',inkoop=32,verkoop=42)).json
        ident=row['id']
        data=dict(person=ident,work=1,day='2026-12-21',hours=8,expected=None)
        self.assertEqual(self.post('/hours',h,data).status_code,200)
        self.assertEqual(self.post('/hours/submit',h,dict(day='2026-12-21')).status_code,200)
        hour=self.get('/hours',h).json[0]
        self.assertEqual(self.post('/approve/'+str(hour['id']),h,{}).status_code,409)
        self.assertEqual(self.post('/approve/'+str(hour['id']),self.director,{}).status_code,200)
        self.assertEqual(self.get('/hours',h).json[0]['status'],'approved')
        person=self.person_data(h,ident)
        self.assertEqual(self.post('/people/manage',h,dict(id=ident,name=person['name'],expected=person,verkoop=50)).status_code,200)
        with server.db() as c:
            self.assertEqual(c.execute('SELECT rate_cents FROM approved_hour_costs WHERE hour_id=?',(hour['id'],)).fetchone()[0],4200)
            for person,work,owner,day in [(ident,1,'other','2026-12-22'),(2,1,'supervisor','2026-12-23'),(ident,2,'supervisor','2026-12-24')]:
                c.execute("INSERT INTO hours(person,work,day,hours,owner,status) VALUES(?,?,?,?,?,'approved')",(person,work,day,7,owner))
        with patch('work_hours_report.Table',wraps=Table) as tbl:
            r=self.get(self.url(extra='&status=approved'),h)
            self.assertEqual(r.status_code,200,r.data[:100])
            self.assertTrue(r.data.startswith(b'%PDF-'))
            self.assertEqual([x[1] for x in tbl.call_args.args[0][1:]],['2026-12-21'])
        self.assertEqual(self.get(self.url(extra=f'&person={ident}'),h).status_code,200)
        self.assertEqual(self.get(self.url(extra='&person=2'),h).status_code,403)
        self.assertEqual(self.get(self.url(2),h).status_code,403)
        self.assertEqual(self.get(self.url(extra='&person=-1'),h).status_code,400)
        self.grant('hours','report',False)
        h=self.login('supervisor')
        self.assertEqual(self.get(self.url(),h).status_code,403)

    def test_none_scope_and_individual_denials(self):
        h=self.enable()
        with server.db() as c: save(c,'supervisor','none',[])
        self.assertEqual(self.post('/people/manage',h,dict(name='Geen bereik')).status_code,403)
        self.assertEqual(self.get('/people',h).json,[])
        with server.db() as c:
            save(c,'supervisor','all',[])
            c.execute("INSERT INTO user_restrictions(name,denied) VALUES('supervisor','[\"manage_person\",\"work_hours_report_pdf\"]')")
        h=self.login('supervisor')
        self.assertEqual(self.post('/people/manage',h,dict(name='Geen recht')).status_code,403)
        self.assertEqual(self.get(self.url(),h).status_code,403)
        self.assertEqual({r['id'] for r in self.get('/people',h).json},{1,2})
