from test_api import ApiTest
import server

class ChainTest(ApiTest):
    def test_planning_hours_chain(self):
        with server.db() as c:
            c.execute("INSERT INTO people(id,name,inkoop,verkoop) VALUES(1,'Synthetic person',20,40)")
            c.execute("INSERT INTO works(id,name) VALUES(1,'Synthetic work')")
        director=self.login('director')
        planner=self.login('planner')
        worker=self.login('worker')
        def post(path,data,h,status=200):
            r=self.client.post(path,json=data,headers=h)
            self.assertEqual(r.status_code,status,(path,r.get_data(as_text=True)))
        p=dict(work=1,week=1,count=1,expected=None)
        post('/planning',p,planner)
        post('/planning',p,planner,409)
        a=dict(person=1,work=1,day='2027-01-04',planned=8,expected=0)
        post('/assignments',a,planner)
        post('/assignments',a,planner,409)
        h=dict(person=1,work=1,day='2027-01-04',hours=8)
        post('/hours',h,worker,403)
        post('/work-access',dict(name='worker',work=1,enabled=True),director)
        post('/hours',h,worker,403)
        with server.db() as c:
            c.execute("INSERT INTO user_restrictions(name,denied,person) VALUES('worker','[]',1)")
        post('/hours',h,worker)
        rows=self.client.get('/hours',headers=worker).json
        self.assertEqual(len(rows),1)
        ident=rows[0]['id']
        post('/approve/'+str(ident),{},worker,403)
        post('/approve/'+str(ident),{},director,409)
        post('/hours/submit',dict(day='2027-01-04'),worker)
        post('/hours',dict(h,expected=8),worker,409)
        post('/approve/'+str(ident),{},director)
        post('/hours',dict(h,expected=8),worker,409)
        rows=self.client.get('/week/1',headers=director).json
        self.assertEqual(rows[0]['planned'],8)
        self.assertEqual(rows[0]['actual'],8)
        self.assertEqual(rows[0]['status'],'approved')
        post('/hours/'+str(ident)+'/release',dict(reason='Correctie na controle'),worker,403)
        post('/hours/'+str(ident)+'/release',dict(reason=''),director,400)
        post('/hours/'+str(ident)+'/release',dict(reason='Correctie na controle'),director)
        post('/hours',dict(h,expected=8,hours=7),worker)
        post('/hours/submit',dict(day='2027-01-04'),worker)
        post('/approve/'+str(ident),{},director)
        post('/work-access',dict(name='worker',work=1,enabled=False),director)
        self.assertEqual(self.client.get('/hours',headers=worker).json,[])
