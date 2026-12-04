import io
import sqlite3
import unittest
from work_hours_report import report

class WorkHoursReportTests(unittest.TestCase):
 def setUp(self):
  self.c=sqlite3.connect(':memory:')
  self.c.row_factory=sqlite3.Row
  self.c.executescript("""CREATE TABLE works(id INTEGER PRIMARY KEY,name TEXT);
  CREATE TABLE people(id INTEGER PRIMARY KEY,name TEXT);
  CREATE TABLE hours(id INTEGER PRIMARY KEY,person INTEGER,work INTEGER,day TEXT,hours REAL,status TEXT);
  INSERT INTO works VALUES(1,'Project A'),(2,'Project B');
  INSERT INTO people VALUES(1,'Medewerker A');
  INSERT INTO hours VALUES(1,1,1,'2027-01-05',8,'approved'),(2,1,2,'2027-01-05',3,'open'),
  (3,1,1,'2027-02-05',4,'open');""")
 def tearDown(self): self.c.close()
 def test_pdf_per_work_and_period(self):
  pdf=report(self.c,1,'2027-01-01','2027-01-31')
  self.assertTrue(pdf.startswith(b'%PDF-'))
  self.assertGreater(len(pdf),500)
 def test_empty_report(self):
  self.assertTrue(report(self.c,1,'2027-03-01','2027-03-31').startswith(b'%PDF-'))
 def test_invalid_period(self):
  for start,end in [('2027-02-01','2027-01-01'),('bad','2027-01-01'),('2026-01-01','2027-12-31')]:
   with self.assertRaises(ValueError): report(self.c,1,start,end)
 def test_unknown_work(self):
  with self.assertRaises(LookupError): report(self.c,999,'2027-01-01','2027-01-31')

if __name__=='__main__': unittest.main()
