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
        post('/users/rights',dict(name='worker',denied=[],person=1),director)
        worker=self.login('worker')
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

    def test_multiple_employee_scope(self):
        with server.db() as c:
            c.executemany("INSERT INTO people(id,name) VALUES(?,?)",[(1,'A'),(2,'B'),(3,'C')])
            c.executemany("INSERT INTO works(id,name) VALUES(?,?)",[(1,'Allowed'),(2,'Restricted')])
        director=self.login('director')
        planner=self.login('planner')
        def post(path,data,h,status=200):
            r=self.client.post(path,json=data,headers=h)
            self.assertEqual(r.status_code,status,(path,r.get_data(as_text=True)))
        for person,work in [(1,1),(2,1),(3,1),(1,2)]:
            post('/assignments',dict(person=person,work=work,day='2027-01-04',planned=8,expected=0),planner)
        post('/work-access',dict(name='worker',work=1,enabled=True),director)
        def scope(mode,people):
            post('/users/rights',dict(name='worker',denied=[],employee_scope=dict(mode=mode,people=people)),director)
            return self.login('worker')
        worker=scope('selected',[1,2])
        for person,work,status in [(1,1,200),(2,1,200),(3,1,403),(1,2,403)]:
            post('/hours',dict(person=person,work=work,day='2027-01-04',hours=8),worker,status)
        self.assertEqual({r['person'] for r in self.client.get('/hours',headers=worker).json},{1,2})
        worker=scope('all',[])
        post('/hours',dict(person=3,work=1,day='2027-01-04',hours=8),worker)
        worker=scope('none',[])
        self.assertEqual(self.client.get('/hours',headers=worker).json,[])
        post('/hours',dict(person=1,work=1,day='2027-01-05',hours=8),worker,403)
