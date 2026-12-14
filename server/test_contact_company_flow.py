"""Atomic company/contact creation and independent many-to-many links."""
import json
import unittest
import server
import test_invoice_drafts_api as fixtures

class ContactCompanyFlowTests(unittest.TestCase):
 setUp=fixtures.InvoiceDraftAPITests.setUp
 tearDown=fixtures.InvoiceDraftAPITests.tearDown
 call=fixtures.InvoiceDraftAPITests.call

 def company(self,name='Bestaand BV'):
  response=self.call('POST','/customers',data={'name':name})
  self.assertEqual(response.status_code,200)
  return response.json['id']

 def test_multiple_contacts_and_multiple_companies(self):
  company=self.company()
  first=self.call('POST','/contacts',data={'name':'A','email':'a@example.test',
   'association':{'customer':company,'function':'Administratie','role':'billing','expected':None}})
  second=self.call('POST','/contacts',data={'name':'B',
   'association':{'customer':company,'function':'Projectleider','role':'project','expected':None}})
  self.assertEqual(first.status_code,200)
  self.assertEqual(second.status_code,200)
  standalone=self.call('POST','/contacts',data={'name':'C'}).json['id']
  self.assertEqual(self.call('POST','/contacts/link',data={'contact':standalone,'customer':company,'expected':None}).status_code,200)
  # Repeating a new-link operation does not replace its existing role.
  self.assertEqual(self.call('POST','/contacts/link',data={'contact':standalone,'customer':company,'role':'billing','expected':None}).status_code,409)
  contacts=self.call('GET','/customers').json['contacts']
  self.assertEqual({x['name'] for x in contacts if x['customer']==company},{'A','B','C'})
  legacy_a=next(x['id'] for x in contacts if x['name']=='A')
  self.assertEqual(self.call('POST','/customers/link',data={'work':1,'customer':company,'contact_id':legacy_a,'expected':None}).status_code,200)
  other=self.company('Tweede BV')
  master=next(x for x in self.call('GET','/contacts').json['contacts'] if x['id']==first.json['id'])
  changed=dict(master,email='nieuw@example.test',archived=False,association={'customer':other,'function':'Adviseur','role':'general','expected':None})
  self.assertEqual(self.call('POST','/contacts',data=changed).status_code,200)
  with server.db() as c:
   links=c.execute('SELECT customer,legacy_id,role FROM contact_customer_links WHERE contact=? ORDER BY customer',(master['id'],)).fetchall()
   self.assertEqual([x['customer'] for x in links],[company,other])
   self.assertEqual(links[0]['legacy_id'],legacy_a)
   self.assertEqual(links[0]['role'],'billing')
   self.assertEqual(c.execute('SELECT invoice_email FROM billing_settings WHERE work=1').fetchone()[0],'nieuw@example.test')

 def test_create_company_and_contact_as_one_transaction(self):
  data={'name':'Nieuw contact','association':{'new_customer':{'name':'Nieuw BV','city':'Utrecht','kvk':'12345678'},'role':'billing','function':'Inkoop'}}
  response=self.call('POST','/contacts',data=data)
  self.assertEqual(response.status_code,200)
  company=response.json['customer_id'];contact=response.json['id']
  listing=self.call('GET','/contacts').json
  self.assertTrue(any(x['contact']==contact and x['customer']==company and x['role']=='billing' for x in listing['links']))
  duplicate=self.call('POST','/contacts',data={'name':'Ander','association':{'new_customer':{'name':' nieuw  BV '}}})
  self.assertEqual(duplicate.status_code,409)
  self.assertIn('Bedrijf bestaat al',duplicate.json['error'])
  invalid=self.call('POST','/contacts',data={'name':'','association':{'new_customer':{'name':'Niet opslaan BV'}}})
  self.assertEqual(invalid.status_code,409)
  invalid=self.call('POST','/contacts',data={'name':'Onbekend','association':{'customer':999999}})
  self.assertEqual(invalid.status_code,409)
  with server.db() as c:
   self.assertEqual(c.execute('SELECT COUNT(*) FROM customers').fetchone()[0],1)
   self.assertEqual(c.execute('SELECT COUNT(*) FROM contacts').fetchone()[0],1)
   self.assertEqual(c.execute('SELECT COUNT(*) FROM contact_customer_links').fetchone()[0],1)

 def test_permissions_for_combined_save_and_legacy_routes(self):
  company=self.company()
  self.assertEqual(self.call('GET','/contacts',who='planner').status_code,403)
  with server.db() as c:
   c.execute('INSERT INTO user_restrictions(name,denied) VALUES(?,?)',('admin',json.dumps(['customers_save'])))
  self.assertEqual(self.call('POST','/contacts',data={'name':'Verboden','association':{'new_customer':{'name':'Verboden BV'}}}).status_code,403)
  self.assertEqual(self.call('POST','/contacts',data={'name':'Toegestaan','association':{'customer':company}}).status_code,200)
  with server.db() as c:
   c.execute('UPDATE user_restrictions SET denied=? WHERE name=?',(json.dumps(['customers_contact_save']),'admin'))
  self.assertEqual(self.call('POST','/contacts',data={'name':'Verboden'}).status_code,403)
  self.assertEqual(self.call('POST','/contacts/link',data={'contact':1,'customer':company}).status_code,403)
  with server.db() as c:
   c.execute('UPDATE user_restrictions SET denied=? WHERE name=?',(json.dumps(['contacts_link']),'admin'))
  self.assertEqual(self.call('POST','/contacts',data={'name':'Verboden','association':{'customer':company}}).status_code,403)
  self.assertEqual(self.call('POST','/customers/'+str(company)+'/contacts',data={'name':'Omweg'}).status_code,403)
  with server.db() as c:
   c.execute("INSERT INTO role_screen_rights VALUES('administratie','invoices',0)")
   self.assertEqual(c.execute('SELECT COUNT(*) FROM contacts').fetchone()[0],1)
   self.assertEqual(c.execute('SELECT COUNT(*) FROM customers').fetchone()[0],1)
  self.assertEqual(self.call('GET','/contacts').status_code,403)

if __name__=='__main__': unittest.main()
