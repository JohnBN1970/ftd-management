import unittest
import json
import server
import test_lifecycle_operations as operations

class InvoiceDraftArchiveTests(unittest.TestCase):
    setUp=operations.LifecycleOperationsTests.setUp
    tearDown=operations.LifecycleOperationsTests.tearDown
    login=operations.LifecycleOperationsTests.login
    seed=operations.LifecycleOperationsTests.seed

    def prepare(self):
        self.seed()
        self.data={
            'type':'overig',
            'work':1,
            'customer':'Testklant',
            'lines':[
                {'description':'Werkzaamheden','amount':'100'}
            ],
            'vat':'21',
            'g_percent':0,
            'term':30,
            'week':1,
            'year':2027
        }
        with server.db() as c:
            c.execute(
                'INSERT INTO invoice_drafts(id,actor,payload) VALUES(1,?,?)',
                ('director',json.dumps(self.data))
            )

    def action(self,action,expected=0,user='director'):
        return self.client.post(
            '/invoices/drafts/1/'+action,
            headers=self.login(user),
            json={'expected_archived':expected}
        )

    def test_archive_restore(self):
        self.prepare()
        self.assertEqual(self.action('archive').status_code,200)
        self.assertEqual(self.action('restore',1).status_code,200)
        with server.db() as c:
            row=c.execute(
                'SELECT payload,archived FROM invoice_drafts WHERE id=1'
            ).fetchone()
            self.assertEqual(json.loads(row['payload']),self.data)
            self.assertEqual(row['archived'],0)

    def test_active_and_archive_filters(self):
        self.prepare()
        self.assertEqual(self.action('archive').status_code,200)
        headers=self.login('director')
        for status,count in (
            ('active',0),('archived',1),('all',1)
        ):
            r=self.client.get(
                '/invoices/drafts?status='+status,
                headers=headers
            )
            self.assertEqual(r.status_code,200)
            self.assertEqual(len(r.json),count)

    def test_archived_edit_blocked(self):
        self.prepare()
        self.assertEqual(self.action('archive').status_code,200)
        r=self.client.post(
            '/invoices/drafts',
            headers=self.login('director'),
            json=dict(self.data,id=1,customer='Gewijzigd')
        )
        self.assertEqual(r.status_code,404)

    def test_archived_delete_blocked(self):
        self.prepare()
        self.assertEqual(self.action('archive').status_code,200)
        r=self.client.delete(
            '/invoices/drafts/1',
            headers=self.login('director')
        )
        self.assertEqual(r.status_code,404)

    def test_stale_archive_state(self):
        self.prepare()
        self.assertEqual(self.action('archive',1).status_code,409)

    def test_planner_denied(self):
        self.prepare()
        self.assertEqual(
            self.action('archive',user='planner').status_code,403
        )
