import unittest
from unittest.mock import patch
from receipt_ocr import extract_fields, recognize_receipt

class ReceiptOCRTests(unittest.TestCase):
    def test_dutch_receipt(self):
        result = extract_fields("Bouwmarkt\n09-12-2025\nSubtotaal 100,00\nTotaal BTW 21,00\nTe betalen 121,00")
        self.assertEqual(result["supplier"], "Bouwmarkt")
        self.assertEqual(result["day"], "2025-12-09")
        self.assertEqual(result["total_cents"], 12100)
        self.assertEqual(result["vat_cents"], 2100)
        self.assertTrue(result["review_required"])

    def test_invoice_explicit_inclusive_total(self):
        result = extract_fields("Leverancier BV\nUitvoerdatum 08-12-2025\nFactuurdatum 09-12-2025\nTotaal excl. BTW 1.448,00\nBTW-bedrag 304,08\nTotaal incl. BTW 1.752,08")
        self.assertEqual(result["day"], "2025-12-09")
        self.assertEqual(result["total_cents"], 175208)
        self.assertEqual(result["vat_cents"], 30408)

    def test_invoice_table_totals(self):
        result = extract_fields("Leverancier BV\nTotaal excl. BTW    BTW    Totaal incl. BTW\n1.448,00             304,08    1.752,08")
        self.assertEqual(result["total_cents"], 175208)
        self.assertEqual(result["vat_cents"], 30408)

    def test_conflicting_totals_and_multiple_tax_rows_are_not_guessed(self):
        result = extract_fields("Leverancier\nTotaal incl. BTW 100,00\nTe betalen 125,00\nBTW 9% 9,00")
        self.assertNotIn("total_cents", result)
        self.assertNotIn("vat_cents", result)
        result = extract_fields("Leverancier\nBTW 9% 9,00\nBTW 21% 21,00\nTe betalen 230,00")
        self.assertEqual(result["total_cents"], 23000)
        self.assertNotIn("vat_cents", result)

    @patch("receipt_ocr.shutil.which", return_value="/usr/bin/pdftotext")
    @patch("receipt_ocr.subprocess.run")
    def test_native_pdf_text_precedes_raster_ocr(self, run, which):
        run.return_value.stdout = b"Supplier BV\nFactuurdatum 09-12-2025\nBTW-bedrag 21,00\nTotaal incl. BTW 121,00"
        result = recognize_receipt(b"%PDF-1.4", "application/pdf")
        self.assertEqual(result["total_cents"], 12100)
        self.assertEqual(result["vat_cents"], 2100)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0][0], "pdftotext")

    def test_invalid_values(self):
        result = extract_fields("Winkel\n31-02-2025\nSubtotaal 20,00\nTotaal BTW 50,00\nTotaal 10,00")
        self.assertNotIn("day", result)
        self.assertNotIn("vat_cents", result)
        self.assertEqual(result["total_cents"], 1000)

    def test_invalid_attachment(self):
        for data, mime in [(b"", "image/png"), (b"not png", "image/png"), (b"x"*1400001, "image/jpeg"), (b"%PDF-", "text/plain")]:
            with self.assertRaises(ValueError):
                recognize_receipt(data, mime)

    @patch("receipt_ocr.shutil.which", return_value=None)
    def test_missing_engine(self, which):
        with self.assertRaises(RuntimeError):
            recognize_receipt(b"%PDF-1.4", "application/pdf")

if __name__ == "__main__":
    unittest.main()
