import unittest
import server
import test_lifecycle_operations as operations

class ArchivePermissionTests(unittest.TestCase):
    setUp = operations.LifecycleOperationsTests.setUp
    tearDown = operations.LifecycleOperationsTests.tearDown
    login = operations.LifecycleOperationsTests.login
    seed = operations.LifecycleOperationsTests.seed

    def grant(self,operation,allowed=True,role='planner'):
        return self.client.post(
            '/roles/functions',
            headers=self.login('director'),
            json={
                'role':role,
                'screen':'planning',
                'function':operation,
                'allowed':allowed
            }
        )

    def archive(self):
        return self.client.post(
            '/planning/records/archive',
            headers=self.login('planner'),
            json={
                'key':{'work':1,'week':1},
                'expected':5
            }
        )

    def test_default_deny(self):
        self.seed()
        self.assertEqual(self.archive().status_code,403)

    def test_grant_archive(self):
        self.seed()
        self.assertEqual(self.grant('archive').status_code,200)
        self.assertEqual(self.archive().status_code,200)

    def test_restore_separate_permission(self):
        self.seed()
        self.assertEqual(self.grant('archive').status_code,200)
        r=self.archive()
        self.assertEqual(r.status_code,200)

        data={'id':r.json['id']}
        path='/planning/records/restore'

        self.assertEqual(self.client.post(
            path,json=data,headers=self.login('planner')
        ).status_code,403)

        self.assertEqual(self.grant('restore').status_code,200)

        self.assertEqual(self.client.post(
            path,json=data,headers=self.login('planner')
        ).status_code,200)

    def test_view_separate_permission(self):
        path='/planning/records/archive_view'

        self.assertEqual(self.client.get(
            path,headers=self.login('planner')
        ).status_code,403)

        self.assertEqual(
            self.grant('archive_view').status_code,200
        )

        self.assertEqual(self.client.get(
            path,headers=self.login('planner')
        ).status_code,200)

    def test_revoke_permission(self):
        self.seed()
        self.assertEqual(self.grant('archive').status_code,200)
        self.assertEqual(self.grant('archive',False).status_code,200)
        self.assertEqual(self.archive().status_code,403)

    def test_worker_cannot_receive_unscoped_archive(self):
        self.assertEqual(
            self.grant('archive',role='uitvoerder').status_code,
            403
        )

    def test_individual_restriction(self):
        self.seed()
        self.assertEqual(self.grant('archive').status_code,200)

        with server.db() as c:
            c.execute("""
                INSERT INTO user_restrictions(name,denied,person)
                VALUES('planner','["planning_lifecycle_archive"]',NULL)
                ON CONFLICT(name) DO UPDATE SET denied=excluded.denied
            """)

        self.assertEqual(self.archive().status_code,403)
