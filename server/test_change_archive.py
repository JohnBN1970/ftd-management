import unittest
import sqlite3
import server
import test_change_draft_mutation as drafts

class ChangeArchiveTests(unittest.TestCase):
    setUp = drafts.ChangeDraftTests.setUp
    tearDown = drafts.ChangeDraftTests.tearDown
    login = drafts.ChangeDraftTests.login
    seed = drafts.ChangeDraftTests.seed
    prepare = drafts.ChangeDraftTests.prepare

    def action(self,action,expected=0,user='director'):
        return self.client.post(
            '/billing/changes/1/'+action,
            headers=self.login(user),
            json={'expected_archived':expected}
        )

    def test_archive_restore(self):
        self.prepare()
        self.assertEqual(self.action('archive').status_code,200)
        with server.db() as c:
            self.assertEqual(c.execute(
                'SELECT archived FROM billing_change_orders WHERE id=1'
            ).fetchone()[0],1)

        self.assertEqual(self.action('restore',1).status_code,200)
        with server.db() as c:
            self.assertEqual(c.execute(
                'SELECT archived FROM billing_change_orders WHERE id=1'
            ).fetchone()[0],0)

    def test_archived_approval_blocked(self):
        self.prepare()
        self.assertEqual(self.action('archive').status_code,200)
        r=self.client.post(
            '/billing/changes/1/approve',
            headers=self.login('director')
        )
        self.assertEqual(r.status_code,409)

    def test_archived_delete_blocked(self):
        self.prepare()
        self.assertEqual(self.action('archive').status_code,200)
        with server.db() as c:
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute(
                    'DELETE FROM billing_change_orders WHERE id=1'
                )

    def test_approved_archive_blocked(self):
        self.prepare()
        r=self.client.post(
            '/billing/changes/1/approve',
            headers=self.login('director')
        )
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.action('archive').status_code,409)

    def test_stale_state_blocked(self):
        self.prepare()
        self.assertEqual(self.action('archive',1).status_code,409)

    def test_planner_denied(self):
        self.prepare()
        self.assertEqual(
            self.action('archive',user='planner').status_code,403
        )
