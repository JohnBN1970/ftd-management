import sqlite3
import unittest
from rate_levels import init_rates, set_ftd_rate, set_customer_sell, director_rates

class RateLevelsTests(unittest.TestCase):
 def setUp(self):
  self.c=sqlite3.connect(':memory:');self.c.row_factory=sqlite3.Row
  self.c.executescript("PRAGMA foreign_keys=ON; CREATE TABLE people(id INTEGER PRIMARY KEY,name TEXT,inkoop REAL,verkoop REAL); INSERT INTO people VALUES(1,'Test',30,52);")
  init_rates(self.c)
 def tearDown(self): self.c.close()
 def test_three_levels_and_margins(self):
  self.assertIsNone(director_rates(self.c)[0]['ftd_margin_cents'])
  set_ftd_rate(self.c,1,38)
  set_customer_sell(self.c,1,52,'test')
  row=director_rates(self.c)[0]
  self.assertEqual((row['original_cost_cents'],row['ftd_buy_cents'],row['customer_sell_cents']),(3000,3800,5200))
  self.assertEqual((row['supplier_margin_cents'],row['ftd_margin_cents'],row['total_margin_cents']),(800,1400,2200))
 def test_invalid_rate(self):
  for value in [-1,'NaN','Infinity',True]:
   with self.assertRaises(ValueError): set_ftd_rate(self.c,1,value)
  with self.assertRaises(ValueError): set_ftd_rate(self.c,999,10)

if __name__=='__main__': unittest.main()
