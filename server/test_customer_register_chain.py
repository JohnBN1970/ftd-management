import io
import sqlite3
import tempfile
import unittest
from pathlib import Path

from customer_register import install,save,link_work
from import_original import run_separate,rollback_batch


class CustomerChainTest(unittest.TestCase):

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=str(Path(self.temp.name)/"test.sqlite")
        self.c=sqlite3.connect(self.path)
        self.c.row_factory=sqlite3.Row
        self.c.execute("PRAGMA foreign_keys=ON")
        self.c.executescript("""
        CREATE TABLE works(
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL
        );
        CREATE TABLE audit(actor TEXT,action TEXT);
        CREATE TABLE billing_settings(
            work INTEGER PRIMARY KEY REFERENCES works(id),
            customer TEXT,
            g_percent INTEGER,
            vat TEXT,
            term INTEGER,
            invoice_address TEXT DEFAULT '',
            invoice_postcode TEXT DEFAULT '',
            invoice_city TEXT DEFAULT '',
            invoice_contact TEXT DEFAULT '',
            invoice_email TEXT DEFAULT ''
        );
        INSERT INTO works VALUES(1,'Testwerk A');
        INSERT INTO works VALUES(2,'Testwerk B');
        """)
        install(self.c)
        self.c.commit()

    def tearDown(self):
        self.c.close()
        self.temp.cleanup()

    def customer(self):
        return save(self.c,{
            "name":"Testklant BV",
            "address":"Teststraat 1",
            "invoice_email":"factuur@example.invalid",
            "term":8,
            "vat":"21",
            "g_percent":20
        },"test")

    def test_multiple_works(self):
        ident=self.customer()
        link_work(self.c,1,ident,None,None,"test")
        link_work(self.c,2,ident,None,None,"test")
        self.assertEqual(self.c.execute(
            "SELECT COUNT(*) FROM customer_works"
        ).fetchone()[0],2)

    def test_billing_data(self):
        ident=self.customer()
        link_work(self.c,1,ident,None,None,"test")
        row=self.c.execute(
            "SELECT * FROM billing_settings WHERE work=1"
        ).fetchone()
        self.assertEqual(row["invoice_email"],"factuur@example.invalid")
        self.assertEqual(row["invoice_address"],"Teststraat 1")
        self.assertEqual(row["term"],8)
        self.assertEqual(row["g_percent"],20)

    def test_preserve_work_terms(self):
        ident=self.customer()
        link_work(self.c,1,ident,None,None,"test")
        self.c.execute(
            "UPDATE billing_settings SET term=14,g_percent=10 WHERE work=1"
        )
        link_work(self.c,1,ident,None,ident,"test")
        row=self.c.execute(
            "SELECT term,g_percent FROM billing_settings WHERE work=1"
        ).fetchone()
        self.assertEqual(tuple(row),(14,10))

    def test_import_and_rollback(self):
        def source():
            return io.BytesIO(
                b"Bedrijfsnaam;Plaats\nImport BV;Sliedrecht\n"
            )
        preview=run_separate(
            self.path,source(),"customers",
            apply=False,csv_source=True
        )
        self.assertEqual(preview["customers"],1)
        self.assertEqual(self.c.execute(
            "SELECT COUNT(*) FROM customers"
        ).fetchone()[0],0)
        result=run_separate(
            self.path,source(),"customers",
            apply=True,csv_source=True
        )
        self.assertEqual(result["customers"],1)
        duplicate=run_separate(
            self.path,source(),"customers",
            apply=False,csv_source=True
        )
        self.assertEqual(duplicate["existing"],1)
        rollback_batch(self.path,result["batch_id"],"test")
        self.assertEqual(self.c.execute(
            "SELECT COUNT(*) FROM customers"
        ).fetchone()[0],0)


    def test_multiple_contacts(self):
        from customer_register import save_contact
        ident=self.customer()
        a=save_contact(self.c,ident,{
            "name":"Administratie",
            "role":"billing",
            "email":"admin@example.invalid"
        },"test")
        b=save_contact(self.c,ident,{
            "name":"Projectleider",
            "role":"project"
        },"test")
        self.assertNotEqual(a,b)
        link_work(self.c,1,ident,a,None,"test")
        row=self.c.execute(
            "SELECT invoice_contact,invoice_email FROM billing_settings WHERE work=1"
        ).fetchone()
        self.assertEqual(tuple(row),("Administratie","admin@example.invalid"))

    def test_customer_update_sync(self):
        ident=self.customer()
        link_work(self.c,1,ident,None,None,"test")
        link_work(self.c,2,ident,None,None,"test")
        d=dict(self.c.execute(
            "SELECT * FROM customers WHERE id=?",(ident,)
        ).fetchone())
        d["address"]="Nieuw adres 10"
        d["invoice_email"]="nieuw@example.invalid"
        save(self.c,d,"test")
        rows=self.c.execute(
            "SELECT invoice_address,invoice_email FROM billing_settings ORDER BY work"
        ).fetchall()
        self.assertEqual([tuple(r) for r in rows],[
            ("Nieuw adres 10","nieuw@example.invalid"),
            ("Nieuw adres 10","nieuw@example.invalid")
        ])

    def test_foreign_contact_rejected(self):
        from customer_register import save_contact
        a=self.customer()
        b=save(self.c,{"name":"Andere klant"},"test")
        contact=save_contact(self.c,b,{"name":"Contact B"},"test")
        with self.assertRaises(ValueError):
            link_work(self.c,1,a,contact,None,"test")

    def test_rollback_after_link_blocked(self):
        result=run_separate(
            self.path,
            io.BytesIO(b"Bedrijfsnaam;Plaats\nImport BV;Sliedrecht\n"),
            "customers",apply=True,csv_source=True
        )
        ident=self.c.execute("SELECT id FROM customers").fetchone()[0]
        link_work(self.c,1,ident,None,None,"test")
        self.c.commit()
        with self.assertRaises(ValueError):
            rollback_batch(self.path,result["batch_id"],"test")
        self.assertEqual(self.c.execute(
            "SELECT COUNT(*) FROM customers"
        ).fetchone()[0],1)


if __name__=="__main__":
    unittest.main()
