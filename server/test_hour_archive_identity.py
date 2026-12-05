import unittest
import server
import test_lifecycle_operations as operations

class HourArchiveIdentityTests(unittest.TestCase):
    setUp=operations.LifecycleOperationsTests.setUp
    tearDown=operations.LifecycleOperationsTests.tearDown
    login=operations.LifecycleOperationsTests.login
    seed=operations.LifecycleOperationsTests.seed
    seed_hours=operations.LifecycleOperationsTests.seed_hours

    def test_archived_identity_preserved(self):
        from lifecycle_archive import archive_record,restore_record
        from hours_chain import record

        self.seed_hours()

        with server.db() as c:
            ident=archive_record(
                c,'hours',
                {'person':1,'work':1,'day':'2027-01-04'},
                8,'director'
            )

            record(
                c,1,1,'2027-01-05',
                6,'director'
            )

            new=c.execute(
                "SELECT id FROM hours WHERE day='2027-01-05'"
            ).fetchone()[0]

            self.assertGreater(new,1)

            restore_record(c,'hours',ident,'director')

            restored=c.execute(
                "SELECT id,hours FROM hours WHERE day='2027-01-04'"
            ).fetchone()

            self.assertEqual(restored['id'],1)
            self.assertEqual(restored['hours'],8)

    def test_edit_preserves_identity(self):
        from hours_chain import record

        self.seed_hours()

        with server.db() as c:
            record(
                c,1,1,'2027-01-04',
                7,'director',expected=8
            )

            row=c.execute(
                'SELECT id,hours FROM hours'
            ).fetchone()

            self.assertEqual(row['id'],1)
            self.assertEqual(row['hours'],7)
