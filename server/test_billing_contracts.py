import unittest
import sqlite3
from billing_contracts import init_contract_billing, validate_schedule, allocate_fixed_price, money_cents

class ContractBillingTests(unittest.TestCase):
    def test_schedule(self):
        self.assertTrue(validate_schedule([{"basis_points":2000},{"basis_points":1250},{"basis_points":6750}]))
        with self.assertRaises(ValueError):
            validate_schedule([{"basis_points":9999}])
    def test_exact_total(self):
        terms=[{"basis_points":3333},{"basis_points":3333},{"basis_points":3334}]
        self.assertEqual(sum(allocate_fixed_price(10001,terms)),10001)
    def test_negative(self):
        with self.assertRaises(ValueError):
            money_cents("-1")
    def test_schema(self):
        c=sqlite3.connect(":memory:")
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("CREATE TABLE works(id INTEGER PRIMARY KEY)")
        init_contract_billing(c)
        init_contract_billing(c)
        c.execute("INSERT INTO works VALUES(1)")
        c.execute("INSERT INTO billing_contracts(work,mode,fixed_price_cents) VALUES(1,'gemengd',10000)")
        with self.assertRaises(sqlite3.IntegrityError):
            c.execute("INSERT INTO billing_contracts(work,mode) VALUES(1,'regie')")
        c.close()

if __name__=="__main__":
    unittest.main()
