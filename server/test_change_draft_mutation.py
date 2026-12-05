import unittest
import server
import test_lifecycle_operations as operations

class ChangeDraftTests(unittest.TestCase):
    setUp = operations.LifecycleOperationsTests.setUp
    tearDown = operations.LifecycleOperationsTests.tearDown
    login = operations.LifecycleOperationsTests.login
    seed = operations.LifecycleOperationsTests.seed

    def prepare(self):
        self.seed()
        with server.db() as c:
            c.execute("""
                INSERT INTO billing_contracts
                (id,work,mode,fixed_price_cents)
                VALUES(1,1,'regie',0)
            """)
            c.execute("""
                INSERT INTO billing_change_orders
                (id,contract_id,description,amount_cents)
                VALUES(1,1,'Extra werkzaamheden',10000)
            """)

    def action(self,action,user='director',expected=None):
        if expected is None:
            expected={
                'description':'Extra werkzaamheden',
                'amount_cents':10000
            }
        return self.client.post(
            '/billing/changes/1/'+action,
            headers=self.login(user),
            json={
                'expected':expected,
                'description':'Gewijzigd meerwerk',
                'amount':150
            }
        )

    def test_edit(self):
        self.prepare()
        self.assertEqual(self.action('edit').status_code,200)
        with server.db() as c:
            row=c.execute("""
                SELECT description,amount_cents,status
                FROM billing_change_orders WHERE id=1
            """).fetchone()
            self.assertEqual(
                tuple(row),('Gewijzigd meerwerk',15000,'draft')
            )

    def test_delete(self):
        self.prepare()
        self.assertEqual(self.action('delete').status_code,200)
        with server.db() as c:
            self.assertIsNone(c.execute(
                'SELECT id FROM billing_change_orders WHERE id=1'
            ).fetchone())
            self.assertIsNotNone(c.execute("""
                SELECT id FROM audit
                WHERE action LIKE '%meerwerkconcept delete%'
            """).fetchone())

    def test_stale_edit(self):
        self.prepare()
        self.assertEqual(self.action('edit',expected={
            'description':'Extra werkzaamheden',
            'amount_cents':5000
        }).status_code,409)

    def test_approved_protected(self):
        self.prepare()
        r=self.client.post(
            '/billing/changes/1/approve',
            headers=self.login('director')
        )
        self.assertEqual(r.status_code,200)
        for action in ('edit','delete'):
            self.assertEqual(self.action(action).status_code,409)

    def test_invoiced_protected(self):
        self.prepare()
        with server.db() as c:
            c.execute("""
                UPDATE billing_change_orders
                SET status='invoiced',approved_by='director',
                    approved_at=CURRENT_TIMESTAMP
                WHERE id=1
            """)
        for action in ('edit','delete'):
            self.assertEqual(self.action(action).status_code,409)

    def test_planner_denied(self):
        self.prepare()
        for action in ('edit','delete'):
            self.assertEqual(
                self.action(action,user='planner').status_code,403
            )
