import sqlite3
import unittest
import server
import test_lifecycle_operations as operations

class FinancialHistoryGuardTests(unittest.TestCase):
    setUp = operations.LifecycleOperationsTests.setUp
    tearDown = operations.LifecycleOperationsTests.tearDown
    seed = operations.LifecycleOperationsTests.seed

    def prepare(self,c):
        c.execute("""
            INSERT INTO billing_contracts
            (id,work,mode,fixed_price_cents)
            VALUES(1,1,'gemengd',100000)
        """)
        c.execute("""
            INSERT INTO billing_milestones
            (id,contract_id,sequence,label,basis_points,status)
            VALUES(1,1,1,'Termijn 1',10000,'invoiced')
        """)
        c.execute("""
            INSERT INTO billing_change_orders
            (id,contract_id,description,amount_cents,status,
             approved_by,approved_at)
            VALUES(1,1,'Meerwerk',10000,'invoiced',
                   'director',CURRENT_TIMESTAMP)
        """)

    def test_invoiced_milestone_protected(self):
        self.seed()
        with server.db() as c:
            self.prepare(c)
            for sql in (
                "DELETE FROM billing_milestones WHERE id=1",
                "UPDATE billing_milestones SET label='Anders' WHERE id=1"
            ):
                with self.assertRaises(sqlite3.IntegrityError):
                    c.execute(sql)

    def test_invoiced_change_protected(self):
        self.seed()
        with server.db() as c:
            self.prepare(c)
            for sql in (
                "DELETE FROM billing_change_orders WHERE id=1",
                "UPDATE billing_change_orders SET amount_cents=1 WHERE id=1"
            ):
                with self.assertRaises(sqlite3.IntegrityError):
                    c.execute(sql)

    def test_issued_contract_protected(self):
        self.seed()
        with server.db() as c:
            self.prepare(c)
            c.execute("""
                INSERT INTO billing_issued_items
                (kind,source_id,work,amount_cents,snapshot,issued_by)
                VALUES('termijn',1,1,100000,'{}','director')
            """)
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("DELETE FROM billing_contracts WHERE id=1")
