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
