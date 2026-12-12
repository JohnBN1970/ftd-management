import sqlite3
import tempfile
import unittest
from pathlib import Path

import record_controls
from companycontrol_project_export import export_projects, SCHEMA


class CompanyControlProjectExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "ftd fixture.sqlite"
        self.c = sqlite3.connect(self.path)
        self.c.row_factory = sqlite3.Row
        self.addCleanup(self.c.close)
        self.c.executescript("""
            CREATE TABLE works(id INTEGER PRIMARY KEY,name TEXT NOT NULL);
            CREATE TABLE people(id INTEGER PRIMARY KEY,name TEXT NOT NULL);
            CREATE TABLE customers(id INTEGER PRIMARY KEY,name TEXT NOT NULL,
                archived INTEGER NOT NULL, email TEXT, address TEXT);
            CREATE TABLE customer_works(work INTEGER PRIMARY KEY,customer INTEGER);
            INSERT INTO works VALUES(1,'Project A'),(2,'Project B');
            INSERT INTO customers VALUES(3,'Klant A',0,'private@example.test','Privaat');
            INSERT INTO customer_works VALUES(1,3);
        """)
        record_controls.install(self.c)
        self.c.execute("UPDATE record_state SET archived=1 WHERE module='works' AND record_id=2")
        self.c.commit()

    def export(self):
        return export_projects(self.path, "ftd-test")

    def test_inventory_archive_customer_and_minimisation(self):
        data = self.export()
        self.assertEqual(data["schema"], SCHEMA)
        self.assertEqual(data["source_instance"], "ftd-test")
        self.assertEqual(data["project_count"], 2)
        self.assertTrue(data["customer_source_available"])
        a, b = data["projects"]
        self.assertEqual(a["id"], 1)
        self.assertFalse(a["archived"])
        self.assertEqual(a["customer"], {"id": 3, "name": "Klant A", "archived": False})
        self.assertTrue(b["archived"])
        self.assertIsNone(b["customer"])
        self.assertNotEqual(a["generation"], b["generation"])
        self.assertNotIn("private@example.test", str(data))
        self.assertNotIn("Privaat", str(data))
        self.assertEqual(self.export()["projects"], data["projects"])

    def test_reused_id_has_new_generation(self):
        old = self.export()["projects"][1]
        with self.c:
            self.c.execute("DELETE FROM works WHERE id=2")
            self.c.execute("INSERT INTO works VALUES(2,'Ander werk')")
        new = self.export()["projects"][1]
        self.assertEqual(old["id"], new["id"])
        self.assertNotEqual(old["generation"], new["generation"])
        self.assertFalse(new["archived"])

    def test_read_only_and_missing_file(self):
        before = self.path.read_bytes()
        self.export()
        self.assertEqual(before, self.path.read_bytes())
        missing = self.path.parent / "missing.sqlite"
        with self.assertRaises(FileNotFoundError):
            export_projects(missing, "ftd-test")
        self.assertFalse(missing.exists())

    def test_missing_generation_fails_closed(self):
        with self.c:
            self.c.execute("DELETE FROM record_state WHERE module='works' AND record_id=1")
        with self.assertRaises(ValueError):
            self.export()

    def test_missing_customer_is_distinct_from_unknown_source(self):
        with self.c:
            self.c.execute("DROP TABLE customer_works")
            self.c.execute("DROP TABLE customers")
        data = self.export()
        self.assertFalse(data["customer_source_available"])
        self.assertEqual(data["project_count"], 2)
        self.assertTrue(all(x["customer"] is None for x in data["projects"]))

    def test_partial_customer_schema_and_dangling_link_fail(self):
        with self.c:
            self.c.execute("UPDATE customer_works SET customer=999")
        with self.assertRaises(ValueError):
            self.export()
        with self.c:
            self.c.execute("DROP TABLE customers")
        with self.assertRaises(ValueError):
            self.export()

    def test_invalid_source_identity_fails(self):
        for source in ("", " ", "a/b", None):
            with self.subTest(source=source), self.assertRaises(ValueError):
                export_projects(self.path, source)


if __name__ == "__main__":
    unittest.main()
