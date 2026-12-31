"""Reproduce the alternate September schema with synthetic data only."""
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from petrolab import import_apply
from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_preview import ImportCommandError


def create_september_project(root):
    database = root / "project.sqlite"
    migrations = root / "migrations"
    migrations.mkdir()
    for file in import_apply.MIGRATIONS.glob("*.sql"):
        if int(file.name.split("_")[0]) <= 10:
            (migrations / file.name).write_bytes(file.read_bytes())
    source = root / "test.csv"
    source.write_text("Analysis,SiO2 [wt.%],Li [ppm]\nA,40,<0.5\nB,42,0\n", encoding="utf8")
    with patch.object(import_apply, "MIGRATIONS", migrations):
        import_apply.apply_import_plan(database, source, suggest_import_recipe(source)["recipe"])
    with closing(sqlite3.connect(database)) as db, db:
        db.executescript(Path(__file__).with_name("pilot15.sql").read_text(encoding="utf8"))
        db.executemany("INSERT INTO schema_migration VALUES (?, 'pilot')", [(v,) for v in range(11, 16)])
        db.execute("UPDATE project_meta SET project_schema_version=4")
    return database, migrations


class SeptemberPilotTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.db, self.migrations = create_september_project(root)

    def test_backup_upgrade_and_reopen(self):
        for _ in range(2):
            with closing(import_apply.open_project(self.db)) as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                self.assertEqual(db.execute("SELECT count(*) FROM work_group").fetchone()[0], 0)
                backup, = self.db.parent.glob("*.before-v11-*.bak")
                db.execute("ATTACH ? AS old", (str(backup),))
                self.assertEqual(db.execute("SELECT count(*) FROM old.formula_run").fetchone()[0], 0)
                for table in ("analysis", "measurement", "source_cell_provenance", "source_file"):
                    for first, second in (("old", "main"), ("main", "old")):
                        self.assertFalse(db.execute(
                            f"SELECT * FROM {first}.{table} EXCEPT SELECT * FROM {second}.{table}"
                        ).fetchall())

    def test_refuse_nonempty_or_unknown(self):
        for sql in ("INSERT INTO formula_project VALUES (1,'test')", "DROP TABLE formula_project"):
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute(sql)
            original = self.db.read_bytes()
            with self.assertRaises(ImportCommandError):
                import_apply.open_project(self.db)
            self.assertEqual(self.db.read_bytes(), original)
        self.assertFalse(list(self.db.parent.glob("*.bak")))

    def test_rollback(self):
        for file in import_apply.MIGRATIONS.glob("*.sql"):
            (self.migrations / file.name).write_bytes(file.read_bytes())
        (self.migrations / "0029_fail.sql").write_text("SELECT * FROM missing_table;")
        original = self.db.read_bytes()
        with patch.object(import_apply, "MIGRATIONS", self.migrations), self.assertRaises(ImportCommandError):
            import_apply.open_project(self.db)
        self.assertEqual(self.db.read_bytes(), original)
        self.assertEqual(len(list(self.db.parent.glob("*.bak"))), 1)
