import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from openpyxl import Workbook
from import_original import run_separate, import_history, rollback_batch

class SeparateImports(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=str(Path(self.tmp.name)/'test.sqlite')
        with sqlite3.connect(self.db) as c:
            c.executescript("""
            CREATE TABLE people(id INTEGER PRIMARY KEY,name TEXT UNIQUE,inkoop REAL,verkoop REAL);
            CREATE TABLE works(id INTEGER PRIMARY KEY,name TEXT UNIQUE);
            CREATE TABLE planning(work INTEGER REFERENCES works(id),year INTEGER,week INTEGER,count REAL,PRIMARY KEY(work,year,week));
            CREATE TABLE work_source_details(work INTEGER PRIMARY KEY REFERENCES works(id),customer TEXT,project TEXT,location TEXT,category TEXT);
            CREATE TABLE audit(actor TEXT,action TEXT);
            CREATE TABLE invoice_drafts(payload TEXT);
            """)
    def source(self,kind):
        w=Workbook()
        s=w.active
        if kind=='people':
            s.title='Personeel'
            s.append(['Medewerker','Inkoop per uur','Verkoop per uur'])
            s.append(['Test',25,50])
        else:
            s.title='2027 Planning'
            s.append(['Planning'])
            s.append(['Opdrachtgever','Werk','Locatie','Categorie']+list(range(1,53)))
            s.append(['Klant','Werk','Plaats','Montage',2])
        f=io.BytesIO()
        w.save(f)
        f.seek(0)
        return f
    def run_import(self,kind,apply=True):
        return run_separate(self.db,self.source(kind),kind,2027,apply,'test')
    def count(self,table):
        with sqlite3.connect(self.db) as c:
            return c.execute('SELECT count(*) FROM '+table).fetchone()[0]
    def test_preview_and_people_rollback(self):
        self.assertEqual(self.run_import('people',False)['people'],1)
        self.assertEqual(self.count('people'),0)
        self.assertEqual(import_history(self.db),[])
        batch=self.run_import('people')['batch_id']
        rollback_batch(self.db,batch,'test')
        self.assertEqual(self.count('people'),0)
        self.assertEqual(import_history(self.db)[0]['rolled_back'],1)
        self.assertEqual(self.run_import('people')['people'],1)
    def test_csv_mapping(self):
        source=io.BytesIO(b'Sell;Name;Buy\n50;Test;25\n')
        mapping={'Medewerker':'Name','Inkoop per uur':'Buy','Verkoop per uur':'Sell'}
        result=run_separate(self.db,source,'people',2027,True,'test',csv_source=True,mapping=mapping)
        self.assertEqual(result['people'],1)
        with sqlite3.connect(self.db) as c:
            self.assertEqual(c.execute('SELECT name,inkoop,verkoop FROM people').fetchone(),('Test',25,50))
    def test_opslagtarief_header_and_legacy_mapping(self):
        for caption in ('Opslagtarief per uur','Opslag per uur','Verkoop per uur'):
            with self.subTest(caption=caption):
                source=io.BytesIO(('Medewerker;Inkoop per uur;'+caption+'\nTest;30;35\n').encode())
                mapping={'Medewerker':'Medewerker','Inkoop per uur':'Inkoop per uur',caption:caption}
                result=run_separate(self.db,source,'people',2027,True,'test',csv_source=True,mapping=mapping)
                self.assertEqual(result['people'],1)
                with sqlite3.connect(self.db) as c:
                    self.assertEqual(c.execute('SELECT inkoop,verkoop FROM people').fetchone(),(30,35))
                rollback_batch(self.db,result['batch_id'],'test')
    def test_csv_people(self):
        source=io.BytesIO('Medewerker;Inkoop per uur;Verkoop per uur\nTest;25,50;50,75\n'.encode('utf-8-sig'))
        result=run_separate(self.db,source,'people',2027,True,'test',csv_source=True)
        self.assertEqual(result['people'],1)
        with sqlite3.connect(self.db) as c:
            self.assertEqual(c.execute('SELECT inkoop,verkoop FROM people').fetchone(),(25.5,50.75))
        rollback_batch(self.db,result['batch_id'],'test')
        self.assertEqual(self.count('people'),0)
    def test_csv_works_and_planning(self):
        header='Opdrachtgever;Werk;Locatie;Categorie'
        row='Klant;Werk;Plaats;Montage'
        run_separate(self.db,io.BytesIO((header+'\n'+row+'\n').encode()),'works',2027,True,'test',csv_source=True)
        source=io.BytesIO((header+';'+';'.join(map(str,range(1,53)))+'\n'+row+';2'+';'*51+'\n').encode())
        result=run_separate(self.db,source,'planning',2027,True,'test',csv_source=True)
        self.assertEqual(result['weeks'],1)
        rollback_batch(self.db,result['batch_id'],'test')
        self.assertEqual(self.count('planning'),0)
    def test_duplicate(self):
        self.run_import('people')
        self.assertEqual(self.run_import('people')['existing'],1)
        self.assertEqual(self.count('people'),1)
    def test_works_rollback(self):
        batch=self.run_import('works')['batch_id']
        rollback_batch(self.db,batch,'test')
        self.assertEqual(self.count('works'),0)
        self.assertEqual(self.count('work_source_details'),0)
    def test_planning_rollback(self):
        self.run_import('works')
        batch=self.run_import('planning')['batch_id']
        self.assertEqual(self.count('planning'),1)
        rollback_batch(self.db,batch,'test')
        self.assertEqual(self.count('planning'),0)
        self.assertEqual(self.count('works'),1)
    def test_unknown_work(self):
        with self.assertRaises(ValueError):
            self.run_import('planning')
        self.assertEqual(self.count('planning'),0)
    def test_changed_record_blocks_rollback(self):
        batch=self.run_import('people')['batch_id']
        with sqlite3.connect(self.db) as c:
            c.execute('UPDATE people SET inkoop=30')
        with self.assertRaises(ValueError):
            rollback_batch(self.db,batch,'test')
        self.assertEqual(self.count('people'),1)
    def test_invoice_dependency_blocks_rollback(self):
        batch=self.run_import('works')['batch_id']
        with sqlite3.connect(self.db) as c:
            c.execute('INSERT INTO invoice_drafts VALUES(?)',('{"work":1}',))
        with self.assertRaises(ValueError):
            rollback_batch(self.db,batch,'test')
        self.assertEqual(self.count('works'),1)

if __name__=='__main__':
    unittest.main()
