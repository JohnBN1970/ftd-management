import json
import unittest
from unittest.mock import patch
from test_invoice_drafts_api import InvoiceDraftAPITests
import server

class AutoHourDraftTests(InvoiceDraftAPITests):
 def seed(self):
  with server.db() as c:
   c.execute("INSERT INTO people(id,name,inkoop,verkoop) VALUES(2,'Tweede',30,40)")
   c.execute("INSERT INTO employee_sales_rates(person,rate_cents,changed_by) VALUES(2,6500,'test')")
   c.execute("INSERT INTO works(id,name) VALUES(2,'Aangenomen werk')")
   c.executemany("INSERT INTO billing_settings(work,customer,g_percent,vat,term) VALUES(?, 'Klant',0,'21',30)",[(1,),(2,)])
   c.execute("INSERT INTO billing_contracts(work,mode,fixed_price_cents) VALUES(1,'regie',0)")
   c.execute("INSERT INTO billing_contracts(work,mode,fixed_price_cents) VALUES(2,'aanneemsom',100000)")
   c.executemany("INSERT INTO hours(id,person,work,day,hours,owner,status) VALUES(?,?,?,?,?,'other','submitted')",
                 [(1,1,1,'2027-01-04',8),(2,2,1,'2027-01-04',6),(3,1,2,'2027-01-05',8)])
 def approve(self,ident):
  self.assertEqual(self.call('POST','/approve/'+str(ident),data={}).status_code,200)
 def test_approval_regie_only_shared_and_exact_rates(self):
  self.seed()
  self.approve(1); self.approve(2); self.approve(3)
  drafts=self.call('GET','/invoices/drafts',who='director').json
  self.assertEqual(len(drafts),1)
  d=drafts[0]
  self.assertTrue(d['automatic'])
  self.assertEqual(d['work'],1)
  self.assertEqual({x['rate'] for x in d['lines']},{'52.00','65.00'})
  self.assertEqual(sum(float(x['amount']) for x in d['lines']),806)
  self.assertEqual(self.call('GET','/invoices/drafts',who='other').json,drafts)
  self.assertEqual(self.call('GET','/invoices/drafts',who='planner').status_code,403)
  self.assertEqual(self.call('GET','/invoices/hours-preview?work=2&year=2027&week=1').status_code,400)
  with server.db() as c:
   self.assertEqual(c.execute('SELECT COUNT(*) FROM invoices').fetchone()[0],0)
   c.execute('UPDATE employee_sales_rates SET rate_cents=9900 WHERE person=1')
  self.assertEqual(self.call('POST','/invoices/hours-drafts/sync',data={}).status_code,200)
  self.assertEqual(self.call('GET','/invoices/drafts').json,drafts)
 def test_release_updates_concept_and_stale_issue_rejected(self):
  self.seed();self.approve(1);self.approve(2)
  before=self.call('GET','/invoices/drafts').json[0]
  self.assertEqual(self.call('POST','/hours/2/release',who='director',data={'reason':'Correctie'}).status_code,200)
  after=self.call('GET','/invoices/drafts').json[0]
  self.assertEqual(before['id'],after['id'])
  self.assertEqual(len(after['lines']),1)
  data={k:v for k,v in before.items() if k not in ('id','archived','issued_number','automatic')}
  r=self.call('POST','/invoices',data=dict(work=1,year=2027,week=1,draft_id=before['id'],expected_draft=data,
                  expected_ids=[1,2],commercial_lines=data['lines'],g_percent=0))
  self.assertEqual(r.status_code,409)
  self.assertEqual(self.call('POST','/invoices/hours-drafts/sync',data={}).status_code,200)
  self.assertEqual(len(self.call('GET','/invoices/drafts').json),1)
 def test_missing_rate_does_not_prevent_approval(self):
  self.seed()
  with server.db() as c:c.execute('DELETE FROM employee_sales_rates WHERE person=1')
  self.approve(1)
  self.assertEqual(self.call('GET','/invoices/drafts').json,[])
  self.assertTrue(self.call('POST','/invoices/hours-drafts/sync',data={}).json['warnings'])

 def test_issue_requires_current_automatic_draft_and_no_double_billing(self):
  self.seed();self.approve(1);self.approve(2)
  d=self.call('GET','/invoices/drafts',who='other').json[0]
  base=dict(work=1,year=2027,week=1,expected_ids=[1,2],commercial_lines=d['lines'],g_percent=0)
  self.assertEqual(self.call('POST','/invoices',who='other',data=base).status_code,409)
  saved={k:v for k,v in d.items() if k not in ('id','archived','issued_number','automatic')}
  req=dict(base,draft_id=d['id'],expected_draft=saved)
  with patch('documents.archive',return_value=None):
   result=self.call('POST','/invoices',who='other',data=req)
   self.assertEqual(result.status_code,200,result.get_data(as_text=True))
   self.assertEqual(result.json['net_cents'],80600)
   self.assertEqual(self.call('POST','/invoices',who='director',data=req).status_code,409)
  with server.db() as c:
   self.assertEqual(c.execute('SELECT COUNT(*) FROM invoice_hours').fetchone()[0],2)
   self.assertEqual(c.execute('SELECT COUNT(*) FROM invoices').fetchone()[0],1)
  self.assertEqual(self.call('GET','/invoices/drafts',who='director').json,[])
 def test_select_regie_after_existing_approval_and_fixed_price_switch(self):
  self.seed()
  with server.db() as c:c.execute('DELETE FROM billing_contracts WHERE work=1')
  self.approve(1)
  self.assertEqual(self.call('GET','/invoices/drafts').json,[])
  self.assertTrue(self.call('POST','/invoices/hours-drafts/sync',data={}).json['warnings'])
  r=self.call('POST','/billing/contracts',data=dict(work=1,mode='regie',fixed_price=0,terms=[]))
  self.assertEqual(r.status_code,201)
  self.assertEqual(len(self.call('GET','/invoices/drafts').json),1)
  works=self.call('GET','/works?status=all').json
  self.assertEqual({w['id']:w['billing_mode'] for w in works},{1:'regie',2:'aanneemsom'})
  c=next(x for x in self.call('GET','/billing/contracts').json if x['work']==1)
  r=self.call('POST','/billing/contracts/'+str(c['id'])+'/edit',who='director',
       data=dict(expected=c,mode='aanneemsom',fixed_price=1000,terms=[dict(label='Oplevering',basis_points=10000)]))
  self.assertEqual(r.status_code,200,r.get_data(as_text=True))
  self.assertEqual(self.call('GET','/invoices/drafts').json,[])

 def test_legacy_opslag_is_not_sale_and_explicit_backfill_is_guarded(self):
  self.seed()
  with server.db() as c:c.execute('DELETE FROM employee_sales_rates WHERE person=1')
  self.approve(1)
  self.assertEqual(self.call('GET','/invoices/drafts').json,[])
  self.assertEqual(self.call('GET','/invoices/hours-preview?work=1&year=2027&week=1').status_code,400)
  person=self.call('GET','/people?status=active',who='director').json[0]
  data=dict(id=person['id'],generation=person['generation'],name=person['name'],
            expected={'name':person['name'],'customer_sell':None},customer_sell=45)
  self.assertEqual(person['verkoop'],35)
  self.assertEqual(self.call('POST','/people/manage',who='director',data=data).status_code,200)
  self.assertEqual(self.call('GET','/invoices/drafts').json,[])
  data['expected']['customer_sell']=45
  data['assign_existing_sales']=True
  self.assertEqual(self.call('POST','/people/manage',who='director',data=data).json['assigned_sales'],1)
  draft=self.call('GET','/invoices/drafts').json[0]
  self.assertEqual(draft['lines'][0]['rate'],'45.00')
  self.assertEqual(draft['lines'][0]['amount'],'360.00')
  with server.db() as c:
   self.assertEqual(c.execute('SELECT rate_cents FROM approved_hour_costs WHERE hour_id=1').fetchone()[0],3500)
   self.assertEqual(c.execute('SELECT rate_cents FROM approved_hour_sales WHERE hour_id=1').fetchone()[0],4500)

if __name__=='__main__': unittest.main()
