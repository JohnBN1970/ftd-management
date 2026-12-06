import unittest
from server import app
class WebTest(unittest.TestCase):
 def test_root(self):
  with app.test_client() as c:
   r=c.get('/')
   self.assertEqual(r.status_code,200)
   self.assertIn(b'<title>FTD Management</title>',r.data)
   self.assertIn(b'Factuur aanmaken',r.data)
 def test_health(self):
  with app.test_client() as c:
   self.assertEqual(c.get('/health').data,b'FTD-ready')
