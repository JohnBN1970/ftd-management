"""Invoice draft CRUD, account isolation and director-only margin access."""
import hashlib
import os
import tempfile
import time
import unittest
from unittest.mock import patch

import server as ftd

class InvoiceDraftAPITests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory()
  self.dbpath=os.path.join(self.tmp.name,'test.sqlite')
  self.dbpatch=patch.object(ftd,'DB',self.dbpath);self.dbpatch.start()
  ftd.init()
  self.client=ftd.app.test_client()
  self.headers={}
  with ftd.db() as c:
   c.execute("INSERT INTO works(name) VALUES('Testwerk')")
   c.execute("INSERT INTO people(name,inkoop,verkoop) VALUES('Testpersoon',30,35)")
   c.execute("INSERT INTO employee_sales_rates(person,rate_cents,changed_by) VALUES(1,5200,'test')")
   for name,role in [('director','directie'),('admin','administratie'),('other','administratie'),('planner','planner')]:
    c.execute("INSERT INTO users(name,password,role) VALUES(?,?,?)",(name,'unused',role))
    token='token-'+name
    c.execute("INSERT INTO sessions(token,name,expires) VALUES(?,?,?)",(hashlib.sha256(token.encode()).hexdigest(),name,int(time.time())+3600))
    self.headers[name]={'Authorization':'Bearer '+token}
 def tearDown(self):
  self.dbpatch.stop();self.tmp.cleanup()
 def call(self,method,path,who='admin',data=None):
  return self.client.open(path,method=method,headers=self.headers[who],json=data)
 def sample(self):
  return {'type':'overig','work':1,'customer':'','vat':'21','g_percent':0,'term':30,'week':1,'year':2027,
          'lines':[{'description':'Nog in te vullen','amount':''}]}
 def test_new_edit_copy_delete_and_account_isolation(self):
  first=self.call('POST','/invoices/drafts',data=self.sample())
  self.assertEqual(first.status_code,200)
  ident=first.json['id']
  self.assertEqual(len(self.call('GET','/invoices/drafts').json),1)
  self.assertEqual(self.call('GET','/invoices/drafts',who='other').json,[])
  edited=self.sample();edited.update(id=ident,customer='Nieuwe klant')
  self.assertEqual(self.call('POST','/invoices/drafts',data=edited).status_code,200)
  self.assertEqual(self.call('POST','/invoices/drafts',who='other',data=edited).status_code,404)
  copied=self.sample();copied['customer']='Kopie'
  second=self.call('POST','/invoices/drafts',data=copied)
  self.assertNotEqual(second.json['id'],ident)
  self.assertEqual(self.call('DELETE',f'/invoices/drafts/{ident}',who='other').status_code,404)
  self.assertEqual(self.call('DELETE',f'/invoices/drafts/{ident}').status_code,200)
  self.assertEqual(len(self.call('GET','/invoices/drafts').json),1)
 def test_invoice_year_and_iso_week_validation(self):
  from datetime import date
  from billing import issue
  with ftd.db() as conn:
   conn.execute("INSERT INTO billing_settings(work,customer,g_percent,vat,term) VALUES(1,'Testklant',0,'21',30)")
   with self.assertRaises(ValueError):
    issue(conn,1,53,'director',[],2027)
   with self.assertRaises(ValueError):
    issue(conn,1,1,'director',[],2019)
   self.assertEqual(date.fromisocalendar(2026,53,1).isocalendar().year,2026)
  bad=self.sample();bad['year']=2019
  self.assertEqual(self.call('POST','/invoices/drafts',data=bad).status_code,400)
  bad=self.sample();bad['week']=54
  self.assertEqual(self.call('POST','/invoices/drafts',data=bad).status_code,400)

 def test_permissions_and_validation(self):
  self.assertEqual(self.call('GET','/invoices/drafts',who='planner').status_code,403)
  self.assertEqual(self.call('GET','/finance/rates',who='admin').status_code,403)
  self.assertEqual(self.call('POST','/finance/rates',who='admin',data={'person':1,'ftd_buy':38}).status_code,403)
  self.assertEqual(self.call('POST','/finance/rates',who='director',data={'person':1,'ftd_buy':38}).status_code,200)
  row=self.call('GET','/finance/rates',who='director').json[0]
  self.assertEqual(row['ftd_margin_cents'],1400)
  bad=self.sample();bad['lines'][0]['amount']='NaN'
  self.assertEqual(self.call('POST','/invoices/drafts',data=bad).status_code,400)

if __name__=='__main__': unittest.main()
