"""Queue totals and statuses must come from the authoritative billing sources."""
import unittest
from unittest.mock import patch
from test_auto_hour_drafts import AutoHourDraftTests
import server

class BillingQueueTests(AutoHourDraftTests):
 def test_queue_tracks_approval_sales_and_issued_hours(self):
  self.seed()
  path='/finance/billing-workqueue'
  r=self.call('GET',path)
  self.assertEqual(r.status_code,200)
  self.assertEqual(len(r.json),1) # fixed-price hours are not receivables
  self.assertEqual((r.json[0]['status'],r.json[0]['pending_hours']),('pending',14))
  self.approve(1)
  row=self.call('GET',path).json[0]
  self.assertEqual((row['status'],row['approved_hours'],row['pending_hours'],row['net_cents']),('concept',8,6,41600))
  self.assertIsNotNone(row['draft_id'])
  with server.db() as c:
   c.execute('DELETE FROM employee_sales_rates WHERE person=2')
  self.approve(2)
  row=self.call('GET',path).json[0]
  self.assertEqual((row['status'],row['missing_sales_hours'],row['net_cents']),('blocked',6,None))
  self.assertEqual(self.call('GET','/invoices/drafts').json,[])
  self.assertEqual(self.call('GET',path,who='planner').status_code,403)
  with server.db() as c:
   self.assertEqual(c.execute('SELECT COUNT(*) FROM invoices').fetchone()[0],0)
   c.execute("INSERT INTO role_screen_rights VALUES('administratie','ledger',0)")
  self.assertEqual(self.call('GET',path,who='admin').status_code,403)

 def test_queue_fixed_term_reservation_not_invoice(self):
  self.seed()
  with server.db() as c:
   c.execute("INSERT INTO billing_milestones(id,contract_id,sequence,label,basis_points,status) VALUES(1,2,1,'Start',10000,'ready')")
  path='/finance/billing-workqueue'
  row=next(r for r in self.call('GET',path).json if r['kind']=='termijn')
  self.assertEqual((row['status'],row['net_cents']),('ready',100000))
  self.assertEqual(self.call('POST','/billing/milestones/1/reserve',data={}).status_code,201)
  row=next(r for r in self.call('GET',path).json if r['kind']=='termijn')
  self.assertEqual(row['status'],'reserved')
  with patch('documents.archive',return_value=None):
   r=self.call('POST','/billing/invoices/termijn/1',data={})
   self.assertIn(r.status_code,(200,201),r.get_data(as_text=True))
  self.assertFalse(any(r['kind']=='termijn' for r in self.call('GET',path).json))

if __name__=='__main__': unittest.main()
