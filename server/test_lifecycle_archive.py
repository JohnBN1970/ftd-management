import sqlite3
import unittest
import lifecycle_archive as archive

class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(':memory:')
        self.c.row_factory = sqlite3.Row
        self.c.execute(
            'CREATE TABLE works(id INTEGER PRIMARY KEY)'
        )
        self.c.execute(
            'CREATE TABLE people(id INTEGER PRIMARY KEY)'
        )
        archive.install(self.c)
        self.row = {'work':1,'week':1,'count':5,'year':2027}

    def tearDown(self):
        self.c.close()

    def test_install_idempotent(self):
        archive.install(self.c)
        self.assertEqual(
            self.c.execute('PRAGMA integrity_check').fetchone()[0],
            'ok'
        )

    def test_snapshot_preserved(self):
        archive.save(self.c,'planning',self.row,'director')
        result = archive.read(self.c,'planning')
        self.assertEqual(result[0]['snapshot'],dict(self.row,year=2027))
        self.assertEqual(result[0]['archived_by'],'director')

    def test_duplicate_archive_blocked(self):
        archive.save(self.c,'planning',self.row,'director')
        with self.assertRaises(sqlite3.IntegrityError):
            archive.save(self.c,'planning',self.row,'director')

    def test_restore_history(self):
        ident = archive.save(
            self.c,'planning',self.row,'director'
        )
        archive.mark_restored(self.c,ident,'director')
        self.assertEqual(archive.read(self.c,'planning'),[])
        history = archive.read(self.c,'planning','restored')
        self.assertEqual(history[0]['snapshot'],dict(self.row,year=2027))
        self.assertEqual(history[0]['restored_by'],'director')
        with self.assertRaises(RuntimeError):
            archive.mark_restored(self.c,ident,'director')

    def test_archive_again_after_restore(self):
        ident = archive.save(
            self.c,'planning',self.row,'director'
        )
        archive.mark_restored(self.c,ident,'director')
        archive.save(self.c,'planning',self.row,'director')
        self.assertEqual(
            len(archive.read(self.c,'planning','all')),2
        )

    def test_module_separation(self):
        archive.save(self.c,'planning',self.row,'director')
        self.assertEqual(archive.read(self.c,'hours'),[])
