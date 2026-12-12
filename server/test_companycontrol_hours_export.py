import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask
import record_controls
import companycontrol_hour_identity as identities
from companycontrol_hours_export import export_week, install_hours_export, SCHEMA


class CompanyControlHoursExportTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "fixture.sqlite"
        self.c = sqlite3.connect(self.path)
        self.c.row_factory = sqlite3.Row
        self.addCleanup(self.c.close)
        self.c.executescript("""
            CREATE TABLE works(id INTEGER PRIMARY KEY,name TEXT);
            CREATE TABLE people(id INTEGER PRIMARY KEY,name TEXT,inkoop REAL,verkoop REAL);
            CREATE TABLE hours(id INTEGER PRIMARY KEY,person INTEGER,work INTEGER,day TEXT,hours REAL,
                owner TEXT,status TEXT,UNIQUE(person,work,day));
            CREATE TABLE invoice_hours(hour_id INTEGER PRIMARY KEY,invoice_id INTEGER);
            CREATE TABLE week_locks(year INTEGER,week INTEGER,status TEXT,PRIMARY KEY(year,week));
            INSERT INTO works VALUES(1,'Project A'),(2,'Project B'),(3,'Privaat werk');
            INSERT INTO people VALUES(1,'Werknemer A',41,52),(2,'Niet bevoegd',31,72);
            INSERT INTO hours VALUES(10,1,1,'2026-12-07',8,'owner-secret','submitted'),
                (11,1,2,'2026-12-08',5.125,'owner-secret','open'),
                (12,1,3,'2026-12-07',1,'hidden-owner','open'),
                (13,2,1,'2026-12-07',2,'hidden-owner','open'),
                (14,1,1,'2026-12-14',3,'owner-secret','approved'),
                (15,1,2,'2026-12-09',0,'owner-secret','approved');
            INSERT INTO invoice_hours VALUES(15,100);
        """)
        record_controls.install(self.c)
        identities.install(self.c)
        self.c.commit()
        self.scope = {
            "source_instance": "ftd-test",
            "works": [[i, record_controls.state(self.c, "works", i)["generation"]] for i in (1, 2)],
            "people": [[1, record_controls.state(self.c, "people", 1)["generation"]]],
            "first_week": [2026, 50], "last_week": [2027, 1],
        }
        self.token = "a" * 64
        app = Flask(__name__)
        install_hours_export(app, lambda: self.path)
        self.client = app.test_client()
        self.env = {
            "FTD_COMPANYCONTROL_EXPORT_ENABLED": "enabled",
            "FTD_COMPANYCONTROL_EXPORT_TOKEN": self.token,
            "FTD_COMPANYCONTROL_EXPORT_SCOPE": json.dumps(self.scope),
        }

    def snapshot(self, year=2026, week=50):
        return export_week(self.path, self.scope, year, week)

    def test_scoped_exact_hours_and_status(self):
        before = self.path.read_bytes()
        first = self.snapshot()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(first["schema"], SCHEMA)
        self.assertTrue(first["complete"])
        self.assertEqual(first["row_count"], 3)
        rows = first["records"]
        self.assertEqual([r["source_id"] for r in rows], [10, 11, 15])
        self.assertEqual(rows[1]["written_hours_decimal"], "5.125")
        self.assertEqual(rows[0]["ftd_status"], "submitted")
        self.assertTrue(rows[2]["ftd_invoiced"])
        self.assertEqual(first["snapshot_sha256"], self.snapshot()["snapshot_sha256"])
        for secret in ("owner-secret", "hidden-owner", "Werknemer A", "Privaat werk", "inkoop", "verkoop", "invoice_id"):
            self.assertNotIn(secret, json.dumps(first))

    def test_correction_and_removal_change_snapshot_without_doubling(self):
        first = self.snapshot()
        with self.c:
            self.c.execute("UPDATE hours SET hours=7.25,status='submitted' WHERE id=10")
            self.c.execute("DELETE FROM hours WHERE id=11")
        updated = self.snapshot()
        self.assertEqual(updated["row_count"], 2)
        self.assertEqual(updated["records"][0]["source_id"], 10)
        self.assertEqual(updated["records"][0]["source_generation"], first["records"][0]["source_generation"])
        self.assertEqual(updated["records"][0]["written_hours_decimal"], "7.25")
        self.assertNotEqual(first["records"][0]["content_sha256"], updated["records"][0]["content_sha256"])
        self.assertNotEqual(first["snapshot_sha256"], updated["snapshot_sha256"])
        self.assertEqual(first["scope_sha256"], updated["scope_sha256"])

    def test_noncanonical_scoped_dates_fail_before_week_filter(self):
        for bad in ("20261207", "2026-W50-1", "2026-02-30"):
            with self.subTest(day=bad):
                with self.c:
                    self.c.execute("UPDATE hours SET day=? WHERE id=10", (bad,))
                with self.assertRaises(ValueError):
                    self.snapshot()
                with patch.dict(os.environ, self.env):
                    self.assertEqual(self.get(token=self.token).status_code, 503)
        with self.c:
            self.c.execute("UPDATE hours SET day='2026-12-07' WHERE id=10")
            self.c.execute("UPDATE hours SET day='20261207' WHERE id=12")
        self.assertEqual(self.snapshot()["row_count"], 3)

    def test_hour_id_reuse_and_restart_do_not_reuse_generation(self):
        first = self.snapshot()["records"][0]
        with self.c:
            self.c.execute("DELETE FROM hours WHERE id=10")
            self.c.execute("INSERT INTO hours VALUES(10,1,1,'2026-12-07',8,'owner-secret','submitted')")
        recreated = self.snapshot()["records"][0]
        self.assertEqual(first["source_id"], recreated["source_id"])
        self.assertNotEqual(first["source_generation"], recreated["source_generation"])
        self.assertNotEqual(first["content_sha256"], recreated["content_sha256"])
        with self.c:
            identities.install(self.c)
        self.assertEqual(recreated, self.snapshot()["records"][0])
        with self.c:
            self.c.execute("UPDATE hours SET day='2026-12-10' WHERE id=10")
        rekeyed = next(r for r in self.snapshot()["records"] if r["source_id"] == 10)
        self.assertNotEqual(recreated["source_generation"], rekeyed["source_generation"])

    def test_replace_and_restore_get_new_active_generation(self):
        first = self.snapshot()["records"][0]
        with self.c:
            self.c.execute("INSERT OR REPLACE INTO hours VALUES(20,1,1,'2026-12-07',8,'owner-secret','submitted')")
            identities.install(self.c)
        replacement = self.snapshot()["records"][0]
        self.assertNotEqual(first["source_generation"], replacement["source_generation"])
        with self.c:
            self.c.execute("DELETE FROM hours WHERE id=20")
            self.c.execute("INSERT INTO hours VALUES(20,1,1,'2026-12-07',8,'owner-secret','submitted')")
        self.assertNotEqual(replacement["source_generation"], self.snapshot()["records"][0]["source_generation"])

    def test_broken_identity_registry_fails_closed(self):
        with self.c:
            self.c.execute("DELETE FROM companycontrol_hour_identity WHERE hour_id=10")
        with self.assertRaises(ValueError):
            self.snapshot()
        with self.assertRaises(ValueError):
            with self.c:
                identities.install(self.c)
        with self.c:
            self.c.execute("DROP TRIGGER companycontrol_hour_identity_insert")
        with self.assertRaises(ValueError):
            self.snapshot()

    def test_generation_reuse_and_schema_failure(self):
        with self.c:
            self.c.execute("DELETE FROM works WHERE id=2")
            self.c.execute("INSERT INTO works VALUES(2,'Ander project')")
        with self.assertRaises(ValueError):
            self.snapshot()
        with self.c:
            self.c.execute("DROP TABLE invoice_hours")
        with self.assertRaises(ValueError):
            self.snapshot()

    def test_week_scope_zero_rows_and_week_53(self):
        with self.assertRaises(PermissionError):
            self.snapshot(2026, 49)
        empty = self.snapshot(2026, 53)
        self.assertEqual(empty["start_date"], "2026-12-28")
        self.assertEqual(empty["end_date"], "2027-01-03")
        self.assertEqual(empty["row_count"], 0)
        self.assertTrue(empty["complete"])
        with self.assertRaises(ValueError):
            self.snapshot(2027, 53)

    def test_locked_or_invalid_data_fails_closed(self):
        with self.c:
            self.c.execute("INSERT INTO week_locks VALUES(2026,50,'closed')")
        with self.assertRaises(ValueError):
            self.snapshot()
        with self.c:
            self.c.execute("UPDATE hours SET status='approved' WHERE day BETWEEN '2026-12-07' AND '2026-12-13'")
        self.assertEqual(self.snapshot()["ftd_week_status"], "closed")
        with self.c:
            self.c.execute("UPDATE hours SET hours=25 WHERE id=10")
        with self.assertRaises(ValueError):
            self.snapshot()

    def get(self, week=50, token=None, url="https://localhost", query=""):
        headers = {} if token is None else {"Authorization": "Bearer " + token}
        return self.client.get(f"/integrations/companycontrol/v1/hours/2026/{week}{query}",
                               base_url=url, headers=headers)

    def test_machine_route_default_off_and_authorization(self):
        with patch.dict(os.environ, {"FTD_COMPANYCONTROL_EXPORT_ENABLED": "disabled"}):
            self.assertEqual(self.get(token=self.token).status_code, 404)
        with patch.dict(os.environ, self.env):
            self.assertEqual(self.get().status_code, 401)
            self.assertEqual(self.get(token="b" * 64).status_code, 401)
            self.assertEqual(self.get(token=self.token, url="http://localhost").status_code, 403)
            self.assertEqual(self.get(week=49, token=self.token).status_code, 403)
            self.assertEqual(self.get(token=self.token, query="?work=3").status_code, 400)
            result = self.get(token=self.token)
            self.assertEqual(result.status_code, 200)
            self.assertIn("no-store", result.headers["Cache-Control"])
            self.assertEqual(result.json["row_count"], 3)
            self.assertEqual(self.client.post("/integrations/companycontrol/v1/hours/2026/50").status_code, 405)

    def test_bad_configuration_does_not_export(self):
        for invalid in ("", "{}", '{"works": []}'):
            with patch.dict(os.environ, {**self.env, "FTD_COMPANYCONTROL_EXPORT_SCOPE": invalid}):
                self.assertEqual(self.get(token=self.token).status_code, 503)
        with patch.dict(os.environ, {**self.env, "FTD_COMPANYCONTROL_EXPORT_TOKEN": "short"}):
            self.assertEqual(self.get(token=self.token).status_code, 503)


if __name__ == "__main__":
    unittest.main()
