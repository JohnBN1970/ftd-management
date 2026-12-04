import sqlite3
import unittest
from datetime import date
from week_lock import init_week_locks, close_week, release_week, assert_open

class WeekLockTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.c.executescript("""
        CREATE TABLE users(name TEXT PRIMARY KEY);
        INSERT INTO users VALUES('controller'),('releaser');
        CREATE TABLE hours(id INTEGER PRIMARY KEY,day TEXT,status TEXT);
        CREATE TABLE audit(id INTEGER PRIMARY KEY,actor TEXT,action TEXT,stamp TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE invoice_hours(hour_id INTEGER PRIMARY KEY,invoice_id INTEGER);
        """)
        init_week_locks(self.c)
        self.day=date.fromisocalendar(2027,4,1).isoformat()
        self.c.execute("INSERT INTO hours(id,day,status) VALUES(1,?,'approved')",(self.day,))

    def tearDown(self):
        self.c.close()

    def test_close_blocks_edits_and_release_requires_permission(self):
        close_week(self.c,2027,4,'controller')
        with self.assertRaises(RuntimeError): assert_open(self.c,self.day)
        with self.assertRaises(Exception): release_week(self.c,2027,4,'controller','correctie')
        self.c.execute("INSERT INTO week_lock_permissions VALUES('releaser',1)")
        release_week(self.c,2027,4,'releaser','correctie')
        assert_open(self.c,self.day)
        self.assertEqual(self.c.execute("SELECT status FROM hours WHERE id=1").fetchone()[0],'open')

    def test_close_requires_approved_hours(self):
        self.c.execute("UPDATE hours SET status='open'")
        with self.assertRaises(RuntimeError): close_week(self.c,2027,4,'controller')

    def test_invoiced_hours_cannot_be_released(self):
        close_week(self.c,2027,4,'controller')
        self.c.execute("INSERT INTO week_lock_permissions VALUES('releaser',1)")
        self.c.execute("INSERT INTO invoice_hours VALUES(1,1)")
        with self.assertRaises(RuntimeError): release_week(self.c,2027,4,'releaser','correctie')

if __name__=='__main__':
    unittest.main()
