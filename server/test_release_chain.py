"""One isolated acceptance chain using real HTTP routes, no live data or PDF mocks."""
import base64
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from datetime import date
from unittest.mock import patch

from reportlab.pdfgen import canvas
from werkzeug.security import generate_password_hash
import server


class ReleaseChainTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = patch.object(server,'DB',str(Path(tmp.name)/'chain.sqlite'))
        db.start()
        self.addCleanup(db.stop)
        cfg = Path(tmp.name)/'company.json'
        cfg.write_text(json.dumps(dict(name='Test FTD',address='Test address',kvk='TEST',
            vat='TEST',email='test@example.invalid',iban='TEST-REGULAR',g_iban='TEST-G')))
        env = patch.dict(os.environ,{'FTD_COMPANY_CONFIG':str(cfg)})
        env.start()
        self.addCleanup(env.stop)
        server.init()
        self.client = server.app.test_client()
        self.headers = {}
        with server.db() as c:
            for name,role in [('director','directie'),('worker','uitvoerder'),
                              ('reviewer','uitvoerder'),('admin','administratie'),('planner','planner')]:
                c.execute('INSERT INTO users(name,password,role) VALUES(?,?,?)',(name,generate_password_hash('test-only-password'),role))
        for name in ('director','worker','reviewer','admin','planner'):
            self.login(name)

    def login(self,name):
        r=self.client.post('/login',json={'name':name,'password':'test-only-password'})
        self.assertEqual(r.status_code,200)
        self.headers[name]={'Authorization':'Bearer '+r.json['token']}

    def call(self, method, path, who='director', data=None, expected=200):
        r=self.client.open(path,method=method,headers=self.headers[who],json=data)
        self.assertEqual(r.status_code,expected,(path,r.data[:500]))
        return r

    def post(self,path,data,who='director',expected=200):
        return self.call('POST',path,who,data,expected).json

    def get(self,path,who='director',expected=200):
        return self.call('GET',path,who,expected=expected).json

    def test_project_to_paid_invoice_and_expense(self):
        work=self.post('/works/manage',dict(name='Ketenproject'))['id']
        person=self.post('/people/manage',dict(name='Ketenmedewerker',inkoop=30,verkoop=40,customer_sell=50))['id']
        for who in ('worker','reviewer'):
            self.post('/work-access',dict(name=who,work=work,enabled=True))
            self.post('/users/rights',dict(name=who,denied=[],employee_scope=dict(mode='selected',people=[person])))
            self.login(who)
        self.post('/billing/settings',dict(work=work,customer='Test klant',g_percent=0,vat='21',term=30,expected=None))
        self.post('/billing/contracts',dict(work=work,mode='regie',fixed_price=0,terms=[]),expected=201)
        rate=next(r for r in self.get('/works/sales-rates') if r['work']==work)
        self.post('/works/sales-rates',dict(work=work,generation=rate['generation'],rate_cents=6250,expected_rate_cents=None))
        self.post('/planning',dict(work=work,year=2027,week=2,count=1,expected=None),'planner')
        self.post('/assignments',dict(work=work,person=person,day='2027-01-11',planned=8,expected=0),'planner')
        for day,h in [('2027-01-11',8),('2027-01-12',6)]:
            self.post('/hours',dict(work=work,person=person,day=day,hours=h),'worker')
        self.post('/hours/submit',dict(day='2027-01-11'),'worker')
        self.assertEqual({r['status'] for r in self.get('/hours','worker')},{'open','submitted'})
        self.post('/hours/submit',dict(year=2027,week=2),'worker')
        rows=self.get('/hours','worker')
        ids=[r['id'] for r in rows]
        self.assertEqual(len(ids),2)
        self.post('/approve/'+str(ids[0]),{},'reviewer',403)
        self.post('/roles/functions',dict(role='uitvoerder',screen='hours',function='approve',allowed=True))
        self.login('worker')
        self.login('reviewer')
        self.post('/approve/'+str(ids[0]),{},'worker',409)
        self.assertEqual({r['id'] for r in self.get('/hours/approval-queue','reviewer')},set(ids))
        for ident in ids:
            self.post('/approve/'+str(ident),{},'reviewer')
        self.assertEqual(self.get('/hours/approval-queue','reviewer'),[])
        self.assertEqual(sum(r['hours'] for r in self.get('/hours','worker') if r['status']=='approved'),14)
        f=next(r for r in self.get('/finance/dashboard')['forecasts'] if r['year']==2027)
        self.assertEqual(f['hours_weekly_status'][1]['approved'],14)
        self.assertEqual(self.get('/week/2?year=2027')[0]['status'],'approved')
        report=self.call('GET',f'/works/{work}/hours-report.pdf?start=2027-01-11&end=2027-01-17&status=approved')
        self.assertEqual(report.mimetype,'application/pdf')
        self.assertTrue(report.data.startswith(b'%PDF-') and report.data.rstrip().endswith(b'%%EOF'))

        exp=self.post('/expenses/save',dict(work=work,category='parking',day=date.today().isoformat(),
            description='Parkeren',supplier='Test leverancier',total_cents=1250,vat_cents=0),'worker')
        path='/expenses/'+str(exp['id'])
        receipt=io.BytesIO()
        pdf=canvas.Canvas(receipt)
        pdf.drawString(40,700,'Fictieve bon')
        pdf.save()
        self.post(path+'/receipt',dict(revision=1,mime='application/pdf',data=base64.b64encode(receipt.getvalue()).decode()),'worker')
        self.post(path+'/submit',dict(revision=2),'worker')
        self.post(path+'/review',dict(revision=3,status='approved'),'worker',403)
        self.post(path+'/review',dict(revision=3,status='approved'))
        self.assertEqual(self.get('/expenses','worker')[0]['status'],'approved')
        self.assertEqual(self.get('/expenses','reviewer'),[])
        self.post(path+'/paid',dict(revision=4,reference='TEST-EXP',day=date.today().isoformat()),'admin')
        self.assertEqual(self.get('/expenses','worker')[0]['status'],'paid')

        draft=self.get('/invoices/drafts')[0]
        self.assertTrue(draft['automatic'])
        self.assertEqual(sum(float(r['amount']) for r in draft['lines']),875)
        data={k:v for k,v in draft.items() if k not in ('id','archived','issued_number','automatic')}
        request=dict(work=work,year=2027,week=2,draft_id=draft['id'],expected_draft=data,
            expected_ids=ids,commercial_lines=draft['lines'],g_percent=0)
        invoice=self.post('/invoices',request)
        self.assertEqual(invoice['net_cents'],87500)
        number=invoice['number']
        self.assertEqual(invoice['total_cents'],105875)
        self.post('/invoices',request,expected=409)
        for kind in ('invoice','weekstaat'):
            route=f'/invoices/{number}/documents/{kind}'
            r=self.call('GET',route)
            self.assertTrue(r.data.startswith(b'%PDF-') and r.data.rstrip().endswith(b'%%EOF'))
            self.assertEqual(r.data,self.call('GET',route).data)
        self.post('/finance/payments',dict(number=number,reference='TEST-INV',day=date.today().isoformat(),
            amount_cents=105875,account='regular'))
        ledger=next(r for r in self.get('/finance/ledger') if r['number']==number)
        self.assertEqual((ledger['open_cents'],ledger['status']),(0,'betaald'))
        self.assertEqual(self.get('/invoices/drafts'),[])
        with server.db() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM invoice_hours').fetchone()[0],2)
            self.assertEqual({r[0] for r in c.execute('SELECT rate_cents FROM approved_hour_sales')},{6250})
            self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok')
