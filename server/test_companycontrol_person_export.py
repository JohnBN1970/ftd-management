import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import record_controls
from companycontrol_person_export import export_people, SCHEMA


class CompanyControlPersonExportTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "fixture.sqlite"
        self.c = sqlite3.connect(self.path)
        self.c.row_factory = sqlite3.Row
        self.addCleanup(self.c.close)
        self.c.executescript("""
            CREATE TABLE works(id INTEGER PRIMARY KEY,name TEXT);
            CREATE TABLE people(id INTEGER PRIMARY KEY,name TEXT,inkoop REAL,verkoop REAL,private_email TEXT);
            INSERT INTO people VALUES(1,'Medewerker A',41,52,'a@private.example'),
                (2,'Medewerker A',51,62,'b@private.example'),(3,'Historisch',61,72,'c@private.example');
        """)
        record_controls.install(self.c)
        self.c.execute("UPDATE record_state SET archived=1 WHERE module='people' AND record_id=3")
        self.c.commit()

    def export(self):
        return export_people(self.path, "ftd-test")

    def test_complete_private_minimal_read_only_inventory(self):
        before = self.path.read_bytes()
        first = self.export()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(first["schema"], SCHEMA)
        self.assertEqual(first["person_count"], 3)
        rows = first["people"]
        self.assertEqual([x["id"] for x in rows], [1,2,3])
        self.assertEqual(rows[0]["name"], rows[1]["name"])
        self.assertNotEqual(rows[0]["generation"], rows[1]["generation"])
        self.assertTrue(rows[2]["archived"])
        self.assertEqual(set(rows[0]), {"id","generation","name","archived"})
        self.assertNotIn("private.example", json.dumps(first))
        self.assertEqual(rows, self.export()["people"])

    def test_reused_id_and_missing_identity(self):
        first = self.export()["people"][0]
        with self.c:
            self.c.execute("DELETE FROM people WHERE id=1")
            self.c.execute("INSERT INTO people VALUES(1,'Medewerker B',1,2,'hidden')")
        self.assertNotEqual(first["generation"], self.export()["people"][0]["generation"])
        with self.c:
            self.c.execute("DELETE FROM record_state WHERE module='people' AND record_id=1 AND deleted=0")
        with self.assertRaises(ValueError):
            self.export()

    def test_orphan_and_bad_name_fail_closed(self):
        with self.c:
            self.c.execute("INSERT INTO record_state(module,record_id) VALUES('people',999)")
        with self.assertRaises(ValueError):
            self.export()
        with self.c:
            self.c.execute("DELETE FROM record_state WHERE module='people' AND record_id=999")
            self.c.execute("UPDATE people SET name='   ' WHERE id=1")
        with self.assertRaises(ValueError):
            self.export()

    def test_invalid_source_and_missing_file(self):
        with self.assertRaises(ValueError):
            export_people(self.path, "invalid/source")
        with self.assertRaises(FileNotFoundError):
            export_people(self.path.parent / "missing.sqlite", "ftd-test")

    def test_empty_inventory(self):
        with self.c:
            self.c.execute("DELETE FROM people")
        result = self.export()
        self.assertEqual(result["person_count"], 0)
        self.assertEqual(result["people"], [])


if __name__ == "__main__":
    unittest.main()
