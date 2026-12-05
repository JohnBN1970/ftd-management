import unittest
import server
import test_lifecycle_operations as operations

class ArchiveIntegrationTests(unittest.TestCase):
    setUp = operations.LifecycleOperationsTests.setUp
    tearDown = operations.LifecycleOperationsTests.tearDown
    login = operations.LifecycleOperationsTests.login
    seed = operations.LifecycleOperationsTests.seed
    seed_hours = operations.LifecycleOperationsTests.seed_hours
    close_week = operations.LifecycleOperationsTests.close_week

    def post(self,module,action,data,user='director'):
        return self.client.post(
            f'/{module}/records/{action}',
            headers=self.login(user),json=data
        )

    def archive(self,module,key,expected):
        return self.post(module,'archive',{
            'key':key,'expected':expected
        })

    def count(self,table):
        with server.db() as c:
            return c.execute(
                'SELECT COUNT(*) FROM '+table
            ).fetchone()[0]

    def test_planning_roundtrip(self):
        self.seed()
        key={'work':1,'week':1}
        r=self.archive('planning',key,5)
        self.assertEqual(r.status_code,200)
        ident=r.json['id']
        self.assertEqual(self.count('planning'),0)

        self.assertEqual(self.client.post(
            '/planning',headers=self.login('director'),
            json={**key,'count':6,'expected':None}
        ).status_code,409)

        self.assertEqual(self.post(
            'planning','restore',{'id':ident}
        ).status_code,200)

        self.assertEqual(self.count('planning'),1)

        with server.db() as c:
            self.assertEqual(c.execute(
                'SELECT count FROM planning'
            ).fetchone()[0],5)

        self.assertEqual(self.post(
            'planning','restore',{'id':ident}
        ).status_code,404)

    def test_assignment_roundtrip(self):
        self.seed()
        key={'person':1,'work':1,'day':'2027-01-04'}
        r=self.archive('assignments',key,1)
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.count('assignments'),0)

        self.assertEqual(self.post(
            'assignments','restore',{'id':r.json['id']}
        ).status_code,200)

        with server.db() as c:
            row=c.execute(
                'SELECT planned,revision FROM assignments'
            ).fetchone()
            self.assertEqual(tuple(row),(8,2))

    def test_hours_roundtrip(self):
        self.seed_hours()
        key={'person':1,'work':1,'day':'2027-01-04'}
        r=self.archive('hours',key,8)
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.count('hours'),0)

        self.assertEqual(self.post(
            'hours','restore',{'id':r.json['id']}
        ).status_code,200)

        with server.db() as c:
            row=c.execute(
                'SELECT id,hours,owner,status FROM hours'
            ).fetchone()
            self.assertEqual(tuple(row),(1,8,'director','open'))

    def test_closed_week(self):
        self.seed()
        self.close_week()
        self.assertEqual(self.archive(
            'planning',{'work':1,'week':1},5
        ).status_code,409)

    def test_restore_closed_week(self):
        self.seed()
        r=self.archive('planning',{'work':1,'week':1},5)
        self.assertEqual(r.status_code,200)
        self.close_week()

        self.assertEqual(self.post(
            'planning','restore',{'id':r.json['id']}
        ).status_code,409)
        self.assertEqual(self.count('planning'),0)

    def test_approved_hours(self):
        self.seed_hours('approved')
        self.assertEqual(self.archive(
            'hours',
            {'person':1,'work':1,'day':'2027-01-04'},8
        ).status_code,409)

    def test_invoiced_hours(self):
        self.seed_hours()
        with server.db() as c:
            c.execute("""INSERT INTO invoices
                (id,number,work,issued,actor,snapshot)
                VALUES(1,'ARCHIVE-TEST',1,'2027-01-05',
                       'director','{}')""")
            c.execute("INSERT INTO invoice_hours VALUES(1,1)")

        self.assertEqual(self.archive(
            'hours',
            {'person':1,'work':1,'day':'2027-01-04'},8
        ).status_code,409)
        self.assertEqual(self.count('hours'),1)
        self.assertEqual(self.count('invoice_hours'),1)

    def test_assignment_linked_hours(self):
        self.seed_hours()
        self.assertEqual(self.archive(
            'assignments',
            {'person':1,'work':1,'day':'2027-01-04'},1
        ).status_code,409)

    def test_stale_record(self):
        self.seed()
        self.assertEqual(self.archive(
            'planning',{'work':1,'week':1},99
        ).status_code,409)

    def test_permissions(self):
        for module in ('planning','assignments','hours'):
            for action in ('archive','restore'):
                self.assertEqual(self.post(
                    module,action,{},'planner'
                ).status_code,403)

            self.assertEqual(self.client.get(
                f'/{module}/records/archive_view',
                headers=self.login('planner')
            ).status_code,403)

    def test_daily_limit_restore(self):
        self.seed()
        r=self.archive(
            'assignments',
            {'person':1,'work':1,'day':'2027-01-04'},1
        )
        self.assertEqual(r.status_code,200)

        with server.db() as c:
            c.execute("INSERT INTO works(id,name) VALUES(2,'Werk 2')")
            c.execute("""INSERT INTO assignments
                VALUES(1,2,'2027-01-04',20,1)""")

        self.assertEqual(self.post(
            'assignments','restore',{'id':r.json['id']}
        ).status_code,409)

    def test_archive_history(self):
        self.seed()
        r=self.archive('planning',{'work':1,'week':1},5)
        self.assertEqual(r.status_code,200)

        h=self.login('director')
        result=self.client.get(
            '/planning/records/archive_view',headers=h
        )
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json[0]['snapshot']['count'],5)
        self.assertEqual(result.json[0]['archived_by'],'director')
