import sqlite3
import tempfile
import unittest
from pathlib import Path

from evidence.store import SCHEMA, LaboratoryStore, pack


class StoreMigrationTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parent.parent / ".local"
        scratch.mkdir(exist_ok=True)
        self.folder = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "lab.sqlite"

    def test_revision_one_plans_gain_scene_lists(self):
        connection = sqlite3.connect(self.path)
        connection.executescript(SCHEMA)
        connection.execute("PRAGMA user_version = 1")
        recipe = {
            "scene": "manifest", "operation": "list", "region": "north",
            "order": "reference", "limit": 32, "size": 2400, "seed": 71,
            "revision": 1,
        }
        plan = {
            "id": "exp-old", "created": "2026-01-01T00:00:00.000+00:00",
            "title": "Old plan", "scene": "manifest",
            "reference": "classic", "candidate": "indexed",
            "minimum": 2, "attempt_limit": 12, "size": 2400, "seed": 71,
            "timeout": 35,
            "budget": {
                key: {"absolute": 1, "relative": 1}
                for key in ("elapsed", "compute", "blocking", "bytes")
            },
            "recipe": recipe,
        }
        connection.execute(
            "INSERT INTO experiments(id, created, plan) VALUES (?, ?, ?)",
            (plan["id"], plan["created"], pack(plan)),
        )
        connection.commit()
        connection.close()

        store = LaboratoryStore(self.path)
        with store.session() as session:
            migrated = session.plan("exp-old")
        self.assertEqual(migrated["scenes"], ["manifest"])
        self.assertEqual(migrated["recipes"], {"manifest": recipe})
        self.assertNotIn("scene", migrated)
        self.assertNotIn("recipe", migrated)
        version = sqlite3.connect(self.path).execute(
            "PRAGMA user_version").fetchone()[0]
        self.assertEqual(version, 2)
        # Reopening the migrated store leaves the plans untouched.
        LaboratoryStore(self.path)
        with store.session() as session:
            self.assertEqual(session.plan("exp-old"), migrated)


if __name__ == "__main__":
    unittest.main()
