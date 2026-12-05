import sqlite3
import unittest
import server
import lifecycle_archive as archive
import test_lifecycle_operations as operations

class ArchiveReferenceTests(unittest.TestCase):
    setUp = operations.LifecycleOperationsTests.setUp
    tearDown = operations.LifecycleOperationsTests.tearDown
    seed = operations.LifecycleOperationsTests.seed

    def test_archived_work_protected(self):
        self.seed()
        with server.db() as c:
            c.execute('DELETE FROM assignments')
            archive.archive_record(
                c,'planning',{'work':1,'week':1},
                5,'director'
            )

            with self.assertRaises(sqlite3.IntegrityError):
                c.execute('DELETE FROM works WHERE id=1')

    def test_archived_person_protected(self):
        self.seed()
        with server.db() as c:
            archive.archive_record(
                c,'assignments',
                {'person':1,'work':1,'day':'2027-01-04'},
                1,'director'
            )

            with self.assertRaises(sqlite3.IntegrityError):
                c.execute('DELETE FROM people WHERE id=1')

    def test_restored_history_protected(self):
        self.seed()
        with server.db() as c:
            ident=archive.archive_record(
                c,'assignments',
                {'person':1,'work':1,'day':'2027-01-04'},
                1,'director'
            )
            archive.restore_record(
                c,'assignments',ident,'director'
            )
            c.execute('DELETE FROM assignments')

            with self.assertRaises(sqlite3.IntegrityError):
                c.execute('DELETE FROM people WHERE id=1')

    def test_unlinked_master_deletion_allowed(self):
        with server.db() as c:
            c.execute("INSERT INTO works(id,name) VALUES(99,'Vrij werk')")
            c.execute("INSERT INTO people(id,name) VALUES(99,'Vrij persoon')")
            c.execute('DELETE FROM works WHERE id=99')
            c.execute('DELETE FROM people WHERE id=99')

            self.assertIsNone(c.execute(
                'SELECT id FROM works WHERE id=99'
            ).fetchone())

            self.assertIsNone(c.execute(
                'SELECT id FROM people WHERE id=99'
            ).fetchone())
