import json
import unittest
from test_invoice_drafts_api import InvoiceDraftAPITests
import server

class AutoHourDraftTests(InvoiceDraftAPITests):
 def seed(self):
  with server.db() as c:
   c.execute("INSERT INTO people(id,name,inkoop,verkoop) VALUES(2,'Tweede',30,65)")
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
   c.execute('UPDATE people SET verkoop=99 WHERE id=1')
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
  with server.db() as c:c.execute('UPDATE people SET verkoop=NULL WHERE id=1')
  self.approve(1)
  self.assertEqual(self.call('GET','/invoices/drafts').json,[])
  self.assertTrue(self.call('POST','/invoices/hours-drafts/sync',data={}).json['warnings'])

if __name__=='__main__': unittest.main()
