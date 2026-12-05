import unittest
import test_api


class RecordControlTests(unittest.TestCase):
    setUp = test_api.ApiTest.setUp
    tearDown = test_api.ApiTest.tearDown
    login = test_api.ApiTest.login
    def test_record_lifecycle_and_foreign_key(self):
        headers = self.login('director')
        path = '/works/manage'
        work = self.client.post(path, headers=headers,json={'name':'Hal'}).json['id']
        row = self.client.get('/works?status=all',headers=headers).json[0]
        base = f'/records/works/{work}/'
        change = lambda action: self.client.post(base+action,headers=headers,json=row)
        self.assertEqual(change('archive').status_code,200)
        self.assertEqual(self.client.get('/works',headers=headers).json,[])
        self.assertEqual(self.client.post(path,headers=headers,json=dict(id=work,name='Nieuw',expected_name='Hal')).status_code,409)
        self.assertEqual(change('activate').status_code,200)
        self.assertEqual(self.client.get('/works',headers=headers).json[0]['id'],work)
        history=self.client.get(base+'history',headers=headers).json
        self.assertEqual([x['action'] for x in history],['activate','archive','add'])
        self.client.post('/planning',headers=headers,json=dict(work=work,week=1,count=1,expected=None))
        self.assertEqual(change('delete').status_code,409)
        for action in ('archive','activate','delete'):
            self.assertEqual(self.client.post(base+action,json=row).status_code,401)

    def test_planner_action_rights_are_independent(self):
        director=self.login('director')
        self.client.post('/works/manage',headers=director,json={'name':'Hal'})
        row=self.client.get('/works?status=all',headers=director).json[0]
        self.client.post('/roles/functions',headers=director,json=dict(role='planner',screen='works',function='archive',allowed=True))
        planner=self.login('planner')
        base=f"/records/works/{row['id']}/"
        self.assertEqual(self.client.post(base+'archive',headers=planner,json=row).status_code,200)
        for action in ('delete','activate'):
            self.assertEqual(self.client.post(base+action,headers=planner,json=row).status_code,403)
        self.assertEqual(self.client.get(base+'history',headers=planner).status_code,403)
