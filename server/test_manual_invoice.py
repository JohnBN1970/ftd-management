import json
import sqlite3
import unittest
from unittest.mock import patch
from billing import init_billing
from manual_invoice import issue_manual

class ManualInvoiceTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(":memory:")
        self.c.row_factory=sqlite3.Row
        self.c.execute("PRAGMA foreign_keys=ON")
        self.c.executescript("""CREATE TABLE works(id INTEGER PRIMARY KEY,name TEXT);
            CREATE TABLE hours(id INTEGER PRIMARY KEY);
            CREATE TABLE audit(id INTEGER PRIMARY KEY,actor TEXT,action TEXT);
            INSERT INTO works VALUES(1,'Werk');""")
        init_billing(self.c)
        self.c.commit()

    def tearDown(self):
        self.c.close()

    def invoice(self,**overrides):
        data=dict(customer="Testklant",work=1,vat="21",g_percent=30,term=30,
                  lines=[dict(description="Werkzaamheden",amount="100.01")])
        data.update(overrides)
        self.c.execute("BEGIN IMMEDIATE")
        return issue_manual(self.c,data,"administratie")

    def test_creates_invoice_and_ledger(self):
        with self.c:
            result=self.invoice()
        self.assertEqual(result["net_cents"],10001)
        self.assertEqual(result["vat_cents"],2100)
        self.assertEqual(result["g_cents"],3000)
        self.assertEqual(result["regular_cents"],9101)
        from finance import init_finance,ledger
        init_finance(self.c)
        self.assertEqual(ledger(self.c)[0]["open_cents"],12101)

    def test_rejects_bad_data_without_invoice(self):
        for invalid in ({"customer":""},{"vat":"22"},{"lines":[]},{"g_percent":101},
                        {"lines":[{"description":"X","amount":"NaN"}]}):
            with self.assertRaises(ValueError):
                with self.c:
                    self.invoice(**invalid)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM invoices").fetchone()[0],0)

    def test_invoice_type_persisted_without_internal_margins(self):
        for kind in ("regie","termijn","overig"):
            with self.c:
                result=self.invoice(type=kind)
            self.assertEqual(result["kind"],kind)
            for forbidden in ("ftd_buy_cents","original_cost_cents","supplier_margin_cents","ftd_margin_cents","total_margin_cents"):
                self.assertNotIn(forbidden,result)

    def test_manual_pdf_and_email_for_all_types(self):
        from documents import render
        settings={'name':'Test BV','address':'Teststraat 1','kvk':'123','vat':'NL123',
                  'email':'test@example.invalid','iban':'NL00TEST','g_iban':'NL00GTEST'}
        for kind in ('regie','termijn','overig'):
            with self.c:
                result=self.invoice(type=kind)
            with patch('documents.company',return_value=settings):
                pdf=render(result,'2026-12-04')
            self.assertTrue(pdf.startswith(b'%PDF-'))
            self.assertNotIn(b'ftd_margin_cents',pdf)

    def test_visual_pdf_preserves_archived_invoice(self):
        from documents import archive
        settings={'name':'Test BV','address':'Teststraat 1','kvk':'123','vat':'NL123',
                  'email':'test@example.invalid','iban':'NL00TEST','g_iban':'NL00GTEST'}
        with self.c:
            result=self.invoice()
        with patch('documents.company',return_value=settings):
            first=archive(self.c,result['number'])
        with patch('documents.render',side_effect=AssertionError('Archived PDF must not be regenerated')):
            second=archive(self.c,result['number'])
        self.assertEqual(first,second)
        self.assertTrue(first[0].startswith(b'%PDF-'))

    def test_rejects_invalid_invoice_type(self):
        with self.assertRaises(ValueError):
            with self.c:
                self.invoice(type="uren")

    def test_no_contract_needed(self):
        with self.c:
            result=self.invoice(vat="verlegd",g_percent=0)
        self.assertEqual(result["vat_cents"],0)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM invoices").fetchone()[0],1)

if __name__=="__main__":
    unittest.main()
