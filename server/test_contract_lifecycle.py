import unittest
import server
import test_lifecycle_operations as operations

class ContractLifecycleTests(unittest.TestCase):
    setUp=operations.LifecycleOperationsTests.setUp
    tearDown=operations.LifecycleOperationsTests.tearDown
    login=operations.LifecycleOperationsTests.login
    seed=operations.LifecycleOperationsTests.seed

    def prepare(self):
        self.seed()
        with server.db() as c:
            c.execute("""
                INSERT INTO billing_contracts
                (id,work,mode,fixed_price_cents)
                VALUES(1,1,'regie',0)
            """)

    def action(self,action,archived=0,user='director'):
        return self.client.post(
            '/billing/contracts/1/'+action,
            headers=self.login(user),
            json={
                'expected':{
                    'mode':'regie',
                    'fixed_price_cents':0,
                    'archived':archived,'terms':[]
                },
                'mode':'aanneemsom',
                'fixed_price':1000,
                'terms':[
                    {'basis_points':5000},
                    {'basis_points':5000}
                ]
            }
        )

    def test_edit(self):
        self.prepare()
        self.assertEqual(self.action('edit').status_code,200)
        with server.db() as c:
            self.assertEqual(c.execute(
                'SELECT fixed_price_cents FROM billing_contracts'
            ).fetchone()[0],100000)
            self.assertEqual(c.execute(
                'SELECT count(*) FROM billing_milestones'
            ).fetchone()[0],2)

    def test_archive_restore(self):
        self.prepare()
        self.assertEqual(self.action('archive').status_code,200)
        self.assertEqual(self.action('restore',1).status_code,200)

    def test_delete(self):
        self.prepare()
        self.assertEqual(self.action('delete').status_code,200)

    def test_linked_change_blocks_mutations(self):
        self.prepare()
        with server.db() as c:
            c.execute("""
                INSERT INTO billing_change_orders
                (contract_id,description,amount_cents)
                VALUES(1,'Meerwerk',1000)
            """)
        for action in ('edit','delete','archive'):
            self.assertEqual(self.action(action).status_code,409)

    def test_archived_change_creation_blocked(self):
        self.prepare()
        self.assertEqual(self.action('archive').status_code,200)
        r=self.client.post(
            '/billing/contracts/1/changes',
            headers=self.login('director'),
            json={'description':'Meerwerk','amount':100}
        )
        self.assertEqual(r.status_code,409)

    def test_planner_denied(self):
        self.prepare()
        self.assertEqual(
            self.action('edit',user='planner').status_code,403
        )

    def test_stale_archive_state(self):
        self.prepare()
        self.assertEqual(self.action('archive',1).status_code,409)



    def test_stale_schedule_blocked(self):
        self.prepare()

        with server.db() as c:
            c.execute(
                "UPDATE billing_contracts SET mode='aanneemsom',"
                "fixed_price_cents=100000 WHERE id=1"
            )
            c.execute(
                "INSERT INTO billing_milestones "
                "(contract_id,sequence,label,basis_points) "
                "VALUES(1,1,'Gewijzigde termijn',10000)"
            )

        r=self.client.post(
            '/billing/contracts/1/delete',
            headers=self.login('director'),
            json={'expected':{
                'mode':'aanneemsom',
                'fixed_price_cents':100000,
                'archived':0,
                'terms':[]
            }}
        )

        self.assertEqual(r.status_code,409)

        with server.db() as c:
            self.assertEqual(c.execute(
                'SELECT count(*) FROM billing_milestones'
            ).fetchone()[0],1)

    def test_complete_contract_audit(self):
        import json
        self.prepare()
        self.assertEqual(self.action('edit').status_code,200)

        with server.db() as c:
            row=c.execute(
                'SELECT action FROM audit ORDER BY id DESC LIMIT 1'
            ).fetchone()

        event=json.loads(row['action'])
        self.assertEqual(event['before']['terms'],[])
        self.assertEqual(len(event['after']['terms']),2)
        self.assertEqual(
            event['after']['fixed_price_cents'],100000
        )
