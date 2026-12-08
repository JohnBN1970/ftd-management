"""Regression coverage for contract invoice issuance, using an isolated SQLite database."""
import json
import sqlite3
import unittest
from billing import init_billing
from billing_contracts import init_contract_billing
from billing_invoice_issue import init_invoice_links, issue_reserved

class ContractInvoiceIssueTests(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(":memory:")
        self.c.row_factory = sqlite3.Row
        self.c.execute("PRAGMA foreign_keys=ON")
        self.c.executescript("""
            CREATE TABLE works(id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE hours(id INTEGER PRIMARY KEY);
            CREATE TABLE audit(id INTEGER PRIMARY KEY, actor TEXT, action TEXT);
            INSERT INTO works VALUES(1,'Project');
        """)
        init_billing(self.c)
        init_contract_billing(self.c)
        init_invoice_links(self.c)
        self.c.execute("INSERT INTO billing_settings(work,customer,g_percent,vat,term) VALUES(1,'Klant',30,'21',30)")
        self.c.execute("INSERT INTO billing_contracts(work,mode,fixed_price_cents) VALUES(1,'aanneemsom',10001)")
        self.c.execute("""INSERT INTO billing_issued_items(kind,source_id,work,amount_cents,snapshot,issued_by)
          VALUES('termijn',7,1,10001,?,'directie')""",
          (json.dumps({"kind":"termijn","label":"Termijn 1"}),))
        self.c.commit()

    def tearDown(self):
        self.c.close()

    def test_real_invoice_and_g_account(self):
        self.c.execute("BEGIN IMMEDIATE")
        invoice = issue_reserved(self.c,"termijn",7,"directie")
        self.c.commit()
        self.assertEqual(invoice["net_cents"],10001)
        self.assertEqual(invoice["vat_cents"],2100)
        self.assertEqual(invoice["g_cents"],3000)
        self.assertEqual(invoice["total_cents"],12101)
        self.assertEqual(invoice["regular_cents"],9101)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM invoices").fetchone()[0],1)

    def test_duplicate_issue_rejected(self):
        with self.c:
            self.c.execute("BEGIN IMMEDIATE")
            issue_reserved(self.c,"termijn",7,"directie")
        with self.assertRaises(RuntimeError):
            with self.c:
                self.c.execute("BEGIN IMMEDIATE")
                issue_reserved(self.c,"termijn",7,"directie")
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM invoices").fetchone()[0],1)

    def test_invalid_g_percentage_rolls_back(self):
        self.c.execute("PRAGMA ignore_check_constraints=ON")
        self.c.execute("UPDATE billing_settings SET g_percent=101 WHERE work=1")
        self.c.commit()
        with self.assertRaises(ValueError):
            with self.c:
                self.c.execute("BEGIN IMMEDIATE")
                issue_reserved(self.c,"termijn",7,"directie")
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM invoices").fetchone()[0],0)

    def test_missing_actor_rejected(self):
        with self.assertRaises(ValueError):
            with self.c:
                self.c.execute("BEGIN IMMEDIATE")
                issue_reserved(self.c,"termijn",7,"")
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM invoices").fetchone()[0],0)

if __name__ == "__main__":
    unittest.main()
