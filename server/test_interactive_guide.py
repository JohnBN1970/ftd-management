"""Static regression checks for the contextual FTD walkthrough."""
from pathlib import Path
import unittest

HTML = (Path(__file__).parent / "templates" / "index.html").read_text(encoding="utf-8")

class GuideTests(unittest.TestCase):
    def test_controls_present(self):
        for identifier in ("ftd-guide-launch", "ftd-guide-box", "ftd-guide-prev",
                           "ftd-guide-next", "ftd-guide-close", "ftd-guide-progress"):
            self.assertIn('id="' + identifier + '"', HTML)

    def test_supported_workflows(self):
        for route in ("/invoices/new", "/hours", "/invoices", "/finance/ledger"):
            self.assertIn("'" + route + "':[", HTML)

    def test_navigation_and_cleanup(self):
        for code in ("target.classList.remove('ftd-guide-target')",
                     "index++;paint()", "index--;paint()", "byId('ftd-guide-close').onclick=close"):
            self.assertIn(code, HTML)

    def test_no_automatic_invoice_submission(self):
        guide = HTML.split('id="ftd-guide-launch"', 1)[1]
        self.assertNotIn(".submit()", guide)
        self.assertNotIn(".requestSubmit()", guide)

if __name__ == "__main__":
    unittest.main()
