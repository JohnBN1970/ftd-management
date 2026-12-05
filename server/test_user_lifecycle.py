import unittest
import test_api

class UserLifecycleTests(unittest.TestCase):
    setUp = test_api.ApiTest.setUp
    tearDown = test_api.ApiTest.tearDown
    login = test_api.ApiTest.login

    def test_archive_restore(self):
        director = self.login('director')
        planner = self.login('planner')
        base = '/users/planner/lifecycle/'

        self.assertEqual(self.client.post(
            base+'archive', headers=planner,
            json={'expected_active': True}
        ).status_code, 403)

        self.assertEqual(self.client.post(
            base+'archive', headers=director,
            json={'expected_active': True}
        ).status_code, 200)

        self.assertEqual(self.client.get(
            '/works', headers=planner
        ).status_code, 401)

        self.assertEqual(self.client.post(
            base+'archive', headers=director,
            json={'expected_active': True}
        ).status_code, 409)

        self.assertEqual(self.client.post(
            base+'activate', headers=director,
            json={'expected_active': False}
        ).status_code, 200)

        restored = self.login('planner')
        self.assertEqual(self.client.get(
            '/works', headers=restored
        ).status_code, 200)

        history = self.client.get(
            base+'history', headers=director
        )
        self.assertEqual(history.status_code, 200)
        self.assertEqual(
            [r['action'] for r in history.json][:2],
            ['account activate planner',
             'account archive planner']
        )

    def test_protect_director(self):
        director = self.login('director')
        self.assertEqual(self.client.post(
            '/users/director/lifecycle/archive',
            headers=director,
            json={'expected_active': True}
        ).status_code, 403)
