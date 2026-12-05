from test_api import ApiTest
import server

class RoleFunctionTests(ApiTest):
    def test_function_rights_only_for_accounts_and_server_enforced(self):
        director=self.login('director')
        worker=self.login('worker')
        r=self.client.get('/roles/functions',headers=worker)
        self.assertEqual(r.status_code,403)
        self.assertEqual(self.client.get('/works',headers=worker).status_code,200)
        r=self.client.post('/roles/functions',headers=director,json={'role':'uitvoerder','screen':'works','function':'view','allowed':False})
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.client.get('/works',headers=worker).status_code,401)
        worker=self.login('worker')
        self.assertEqual(self.client.get('/works',headers=worker).status_code,403)
        self.assertEqual(self.client.get('/hours',headers=worker).status_code,200)
        self.assertEqual(self.client.post('/roles/functions',headers=worker,json={'role':'uitvoerder','screen':'works','function':'view','allowed':True}).status_code,403)
        self.assertEqual(self.client.post('/roles/functions',headers=director,json={'role':'uitvoerder','screen':'invoices','function':'view','allowed':True}).status_code,403)
        self.assertEqual(self.client.post('/roles/functions',headers=director,json={'role':'uitvoerder','screen':'works','function':'view','allowed':True}).status_code,200)
        worker=self.login('worker')
        self.assertEqual(self.client.get('/works',headers=worker).status_code,200)
