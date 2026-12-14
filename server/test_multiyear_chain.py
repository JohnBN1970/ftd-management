import sqlite3
import unittest

from billing import init_billing, issue
from hours_chain import record, week_rows
from week_lock import init_week_locks, close_week, is_closed
from lifecycle_archive import install, save, read, mark_restored
from planning_year import migrate, valid_week


class MultiYearChainTests(unittest.TestCase):

    def setUp(self):
        self.c = sqlite3.connect(':memory:')
        self.c.row_factory = sqlite3.Row
        self.c.executescript("""
        CREATE TABLE works(id INTEGER PRIMARY KEY,name TEXT);
        CREATE TABLE people(
            id INTEGER PRIMARY KEY,name TEXT,verkoop REAL
        );
        CREATE TABLE users(name TEXT PRIMARY KEY);
        CREATE TABLE audit(actor TEXT,action TEXT);
        CREATE TABLE planning(
            work INTEGER,week INTEGER,count REAL,
            PRIMARY KEY(work,week)
        );
        CREATE TABLE assignments(
            person INTEGER,work INTEGER,day TEXT,planned REAL
        );
        CREATE TABLE hours(
            id INTEGER PRIMARY KEY,
            person INTEGER,work INTEGER,day TEXT,
            hours REAL,owner TEXT,status TEXT DEFAULT 'open'
        );
        INSERT INTO works VALUES(1,'Testproject');
        INSERT INTO people VALUES(1,'Testmedewerker',50);
        INSERT INTO planning VALUES(1,1,5);
        """)

        install(self.c)
        init_billing(self.c)
        init_week_locks(self.c)

        self.c.execute("""
            INSERT INTO billing_settings(work,customer,g_percent,vat,term) VALUES(1,'Testklant',30,'21',30)
        """)

        self.c.commit()

    def tearDown(self):
        self.c.close()

    def test_migration_and_archive(self):
        c = self.c

        migrate(c)
        migrate(c)

        self.assertEqual(
            tuple(c.execute(
                'SELECT work,year,week,count FROM planning'
            ).fetchone()),
            (1,2027,1,5)
        )

        for year in (2027,2028):
            save(c,'planning',{
                'work':1,'year':year,'week':1,'count':5
            },'director')

        archived = read(c,'planning')
        self.assertEqual(len(archived),2)

        item = next(
            r for r in archived
            if r['snapshot']['year']==2028
        )

        mark_restored(c,item['id'],'director')

        remaining = read(c,'planning')
        self.assertEqual(len(remaining),1)
        self.assertEqual(
            remaining[0]['snapshot']['year'],2027
        )

    def test_hours_lock_and_invoice(self):
        c = self.c

        self.assertTrue(valid_week(2026,53))
        self.assertFalse(valid_week(2027,53))

        for day,hours in [
            ('2026-12-28',8),
            ('2027-01-04',6),
            ('2028-01-03',4)
        ]:
            c.execute(
                'INSERT INTO assignments VALUES(1,1,?,?)',
                (day,hours)
            )
            record(c,1,1,day,hours,'worker')

        for year,week,expected in [
            (2026,53,8),(2027,1,6),(2028,1,4)
        ]:
            rows = week_rows(c,week,year=year)
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['actual'],expected)
            self.assertEqual(rows[0]['planned'],expected)

        with self.assertRaises(RuntimeError):
            close_week(c,2026,53,'director')

        c.execute("""
            UPDATE hours SET status='approved'
            WHERE day='2026-12-28'
        """)

        close_week(c,2026,53,'director')

        self.assertTrue(is_closed(c,'2026-12-28'))
        self.assertFalse(is_closed(c,'2027-01-04'))
        self.assertFalse(is_closed(c,'2028-01-03'))

        with self.assertRaises(RuntimeError):
            record(c,1,1,'2026-12-28',9,'worker',8)

        ident = c.execute("""
            SELECT id FROM hours
            WHERE day='2026-12-28'
        """).fetchone()[0]

        c.execute("INSERT INTO employee_sales_rates(person,rate_cents,changed_by) VALUES(1,5000,'director')")
        c.execute("INSERT INTO approved_hour_sales(hour_id,rate_cents,approved_by) VALUES(?,5000,'director')",(ident,))
        invoice = issue(
            c,1,53,'director',[ident],year=2026
        )

        self.assertEqual(invoice['year'],2026)
        self.assertEqual(invoice['week'],53)
        self.assertEqual(invoice['net_cents'],40000)
        self.assertEqual(invoice['total_cents'],48400)
        self.assertEqual(invoice['g_cents'],12000)
        self.assertEqual(len(invoice['lines']),1)

        with self.assertRaises(RuntimeError):
            issue(c,1,53,'director',[ident],year=2026)

        self.assertEqual(c.execute(
            'SELECT COUNT(*) FROM invoice_hours'
        ).fetchone()[0],1)

        self.assertEqual(c.execute(
            'PRAGMA integrity_check'
        ).fetchone()[0],'ok')


if __name__ == '__main__':
    unittest.main()
