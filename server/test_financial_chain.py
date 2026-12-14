import os,json,hashlib
from datetime import date
from pathlib import Path
from unittest.mock import patch
from email import policy
from email.parser import BytesParser
import test_api
import server

class FinancialChain(test_api.ApiTest):
    def test_invoice_to_payment(self):
        with server.db() as c:
            c.execute("INSERT INTO people VALUES(1,'Synthetic person',20,40)")
            c.execute("INSERT INTO works VALUES(1,'Synthetic work')")
            c.execute("INSERT INTO billing_settings(work,customer,g_percent,vat,term) VALUES(1,'Synthetic customer',30,'21',30)")
            c.execute("INSERT INTO hours(person,work,day,hours,owner,status) VALUES(1,1,'2027-01-04',8,'worker','approved')")
            c.execute("INSERT INTO employee_sales_rates(person,rate_cents,changed_by) VALUES(1,4000,'test')")
            c.execute("INSERT INTO approved_hour_sales(hour_id,rate_cents,approved_by) VALUES(1,4000,'test')")
        cfg=Path(self.tmp.name)/'company.json'
        cfg.write_text(json.dumps(dict(name='Test company',address='Test address',kvk='TEST',vat='TEST',email='test@example.invalid',iban='TEST-REGULAR',g_iban='TEST-G')))
        h=self.login('director')
        def post(path,data,status=200):
            r=self.client.post(path,json=data,headers=h)
            self.assertEqual(r.status_code,status,(path,r.get_data(as_text=True)))
            return r.json
        with patch.dict(os.environ,{'FTD_COMPANY_CONFIG':str(cfg)}):
            s=post('/invoices',dict(work=1,week=1,expected_ids=[1]))
            self.assertEqual((s['net_cents'],s['vat_cents'],s['total_cents'],s['g_cents'],s['regular_cents']),(32000,6720,38720,9600,29120))
            n=s['number']
            post('/invoices',dict(work=1,week=1,expected_ids=[1]),409)
            base='/invoices/'+n+'/documents/'
            for kind in ('invoice','weekstaat'):
                r=self.client.get(base+kind,headers=h)
                self.assertEqual(r.status_code,200)
                self.assertTrue(r.data.startswith(b'%PDF'))
                self.assertEqual(r.data,self.client.get(base+kind,headers=h).data)
            r=self.client.get(base+'email',headers=h)
            self.assertEqual(r.status_code,200)
            self.assertEqual(len(list(BytesParser(policy=policy.default).parsebytes(r.data).iter_attachments())),1)
            r=self.client.get(base+'email?weekstaat=1',headers=h)
            self.assertEqual(r.status_code,200)
            self.assertEqual(len(list(BytesParser(policy=policy.default).parsebytes(r.data).iter_attachments())),2)
            with server.db() as c:
                a,b,ah,bh=c.execute('SELECT invoice,weekstaat,invoice_hash,week_hash FROM invoice_documents').fetchone()
                self.assertEqual(hashlib.sha256(a).hexdigest(),ah)
                self.assertEqual(hashlib.sha256(b).hexdigest(),bh)
            def pay(ref,amount,account,status=200):
                post('/finance/payments',dict(number=n,reference=ref,day=str(date.today()),amount_cents=amount,account=account),status)
            pay('TEST-1',29120,'regular')
            pay('TEST-2',9601,'g',400)
            pay('TEST-3',9600,'g')
            row=self.client.get('/finance/ledger',headers=h).json[0]
            self.assertEqual(row['open_cents'],0)
            self.assertEqual(row['status'],'betaald')
            self.assertEqual(self.client.get('/finance/dashboard',headers=h).json['paid_cents'],38720)

    def test_commercial_hours_without_g_account(self):
        with server.db() as c:
            c.execute("INSERT INTO people VALUES(1,'Synthetic person',20,40)")
            c.execute("INSERT INTO works VALUES(1,'Synthetic work')")
            c.execute("INSERT INTO billing_settings(work,customer,g_percent,vat,term) VALUES(1,'Synthetic customer',30,'21',30)")
            c.execute("INSERT INTO hours(person,work,day,hours,owner,status) VALUES(1,1,'2027-01-04',8,'worker','approved')")
            c.execute("INSERT INTO employee_sales_rates(person,rate_cents,changed_by) VALUES(1,4000,'test')")
            c.execute("INSERT INTO approved_hour_sales(hour_id,rate_cents,approved_by) VALUES(1,4000,'test')")
            from billing import issue
            result=issue(c,1,1,'director',[1],2027,[dict(description='Montage',quantity='6',unit='uur',rate='50',amount='300')],g_percent=0)
            self.assertEqual(result['net_cents'],30000)
            self.assertEqual(result['g_cents'],0)
            self.assertEqual(result['regular_cents'],result['total_cents'])
            self.assertEqual(result['source_hours'][0]['hours'],8)
            self.assertEqual(result['lines'][0]['description'],'Montage')
            self.assertNotIn('name',result['lines'][0])
            self.assertEqual(c.execute('SELECT COUNT(*) FROM invoice_hours').fetchone()[0],1)
            with self.assertRaises(RuntimeError):
                issue(c,1,1,'director',[1],2027)

    def test_commercial_hours_invoice(self):
        with server.db() as c:
            c.execute("INSERT INTO people VALUES(1,'Synthetic person',20,40)")
            c.execute("INSERT INTO works VALUES(1,'Synthetic work')")
            c.execute("INSERT INTO billing_settings(work,customer,g_percent,vat,term) VALUES(1,'Synthetic customer',30,'21',30)")
            c.execute("INSERT INTO hours(person,work,day,hours,owner,status) VALUES(1,1,'2027-01-04',8,'worker','approved')")
            c.execute("INSERT INTO employee_sales_rates(person,rate_cents,changed_by) VALUES(1,4000,'test')")
            c.execute("INSERT INTO approved_hour_sales(hour_id,rate_cents,approved_by) VALUES(1,4000,'test')")
            from billing import issue
            result=issue(c,1,1,'director',[1],2027,[dict(description='Montage',quantity='6',unit='uur',rate='50',amount='300')])
            self.assertEqual(result['net_cents'],30000)
            self.assertEqual(result['source_hours'][0]['hours'],8)
            self.assertEqual(result['lines'][0]['description'],'Montage')
            self.assertNotIn('name',result['lines'][0])
            self.assertEqual(c.execute('SELECT COUNT(*) FROM invoice_hours').fetchone()[0],1)
            with self.assertRaises(RuntimeError):
                issue(c,1,1,'director',[1],2027)
