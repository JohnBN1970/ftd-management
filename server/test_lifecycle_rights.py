import unittest
import test_api
import server

class LifecycleRightsTests(unittest.TestCase):
    setUp = test_api.ApiTest.setUp
    tearDown = test_api.ApiTest.tearDown
    login = test_api.ApiTest.login

    def test_default_permissions(self):
        with server.db() as c:
            for role in ('planner','administratie','uitvoerder'):
                rights = server.function_permissions(c,role)
                self.assertFalse(rights['planning']['delete'])
                self.assertFalse(rights['planning']['assignment_delete'])
                self.assertFalse(rights['hours']['delete'])

            rights = server.function_permissions(c,'directie')
            self.assertTrue(rights['planning']['delete'])
            self.assertTrue(rights['planning']['assignment_delete'])
            self.assertTrue(rights['hours']['delete'])

    def test_unauthorized_delete(self):
        headers = self.login('planner')
        for path in (
            '/planning/records/delete',
            '/assignments/records/delete',
            '/hours/records/1/delete'
        ):
            self.assertEqual(
                self.client.post(
                    path,headers=headers,json={}
                ).status_code,403
            )

    def test_endpoint_mapping(self):
        for endpoint,expected in (
            ('delete_planning_record',('planning','delete')),
            ('delete_assignment_record',('planning','assignment_delete')),
            ('delete_hour_record',('hours','delete'))
        ):
            self.assertEqual(
                server.FUNCTION_ENDPOINTS[endpoint],expected
            )
            self.assertIn(endpoint,server.RESTRICTABLE)
