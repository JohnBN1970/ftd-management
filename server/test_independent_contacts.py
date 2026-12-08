import sqlite3
import customer_register as cr

def test_independent_contacts():
    c=sqlite3.connect(':memory:')
    c.row_factory=sqlite3.Row
    c.execute('CREATE TABLE works(id INTEGER PRIMARY KEY)')
    c.execute('CREATE TABLE audit(actor TEXT,action TEXT)')
    c.execute('CREATE TABLE billing_settings(work INTEGER PRIMARY KEY,customer TEXT,g_percent INTEGER,vat TEXT,term INTEGER,invoice_address TEXT,invoice_postcode TEXT,invoice_city TEXT,invoice_contact TEXT,invoice_email TEXT)')
    cr.install(c)
    a=cr.save(c,{'name':'A'},'test')
    b=cr.save(c,{'name':'B'},'test')
    legacy=cr.save_contact(c,a,{'name':'Legacy','email':'old@example.test'},'test')
    cr.install(c)
    master=c.execute('SELECT contact FROM contact_customer_links WHERE legacy_id=?',(legacy,)).fetchone()[0]
    cr.install(c)
    assert c.execute('SELECT count(*) FROM contacts').fetchone()[0]==1
    cr.link_independent_contact(c,master,b,'Manager','billing','test')
    standalone=cr.save_independent_contact(c,{'name':'Independent'},'test')
    assert standalone!=master
    assert c.execute('SELECT count(*) FROM contact_customer_links WHERE contact=?',(standalone,)).fetchone()[0]==0
    c.execute('INSERT INTO works VALUES(1)')
    cr.link_work(c,1,a,legacy,None,'test')
    revision=c.execute('SELECT revision FROM contacts WHERE id=?',(master,)).fetchone()[0]
    cr.save_independent_contact(c,{'id':master,'revision':revision,'name':'Updated','email':'new@example.test'},'test')
    assert c.execute('SELECT count(*) FROM customer_contacts WHERE name=?',('Updated',)).fetchone()[0]==2
    assert c.execute('SELECT invoice_email FROM billing_settings WHERE work=1').fetchone()[0]=='new@example.test'
    assert c.execute('SELECT count(*) FROM contact_customer_links WHERE contact=?',(master,)).fetchone()[0]==2
    c.close()
