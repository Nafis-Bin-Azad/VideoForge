import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from video_forge.studio_legacy import list_projects, load_project, stage_snapshots


class TestLegacy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.index = self.root / "index.json"
        self.db = self.root / "legacy.sqlite3"

    def fixture(self, name):
        path = self.root / f"{name}.sqlite3"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            for table in ("projects", "shots", "prompt_artifacts", "media_artifacts", "story_bibles"):
                db.execute(f"CREATE TABLE {table}(id TEXT, project_id TEXT, payload TEXT)")
            for project in ("A", "B"):
                raw = json.dumps({"title": project, "settingsSnapshot": {"private": "do not return"}})
                db.execute("INSERT INTO projects VALUES (?,?,?)", (project, "", raw))
                for order in reversed(range(250)):
                    label = f"shot_{order}"
                    raw = json.dumps(
                        {
                            "order": order,
                            "approved": True,
                            "locked": True,
                            "duration": 3,
                            "imagePrompt": project,
                            "metadata": {"secret": "do not return"},
                        }
                    )
                    db.execute("INSERT INTO shots VALUES (?,?,?)", (label, project, raw))
                    raw = json.dumps({"shotId": label, "sourceArtifactIds": ["bible"]})
                    db.execute("INSERT INTO prompt_artifacts VALUES (?,?,?)", (label, project, raw))
                db.execute("INSERT INTO story_bibles VALUES ('bible',?, '{}')", (project,))
            db.execute("INSERT INTO shots VALUES ('extra','A', '{}')")
            # A matching shot in A cannot satisfy B's reference.
            db.execute("INSERT INTO media_artifacts VALUES ('m','B',?)", (json.dumps({"shotId": "extra"}),))
        return {
            "original": name,
            "snapshot": str(path),
            "counts": {"projects": 2, "shots": 501, "prompt_artifacts": 500, "media_artifacts": 1, "story_bibles": 2},
        }

    def stage(self, *entries):
        self.index.write_text(json.dumps(entries), encoding="utf-8")
        return stage_snapshots(self.index, self.db)

    def test_scoped_ids_locked_shots_and_replay(self):
        entries = [self.fixture(name) for name in ("source", "cache")]
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        report = self.stage(*entries)
        self.assertEqual(self.stage(*entries), report)
        self.assertFalse(list(self.root.glob("*-wal")))
        for name, contents in before.items():
            self.assertEqual((self.root / name).read_bytes(), contents)
        for source in report:
            self.assertEqual(source["rows"], 1006)
            self.assertEqual(source["warnings"], {"media_artifacts.missing_shot": 1})
        projects = list_projects(self.db)
        self.assertEqual(len(projects), 4)
        ids = set()
        for p in projects:
            item = load_project(self.db, p["id"])
            self.assertNotIn("do not return", json.dumps([p, item, report]))
            self.assertEqual(p["unresolved_links"], int(p["title"] == "B"))
            shots = item["shots"]
            self.assertEqual(len(shots), p["shot_count"])
            ids.update(s["id"] for s in shots)
            self.assertEqual(shots[-1]["order"], 249)
            self.assertEqual(shots[-1]["image_prompt"], p["title"])
            self.assertTrue(shots[-1]["approved"] and shots[-1]["locked"])
        self.assertEqual(len(ids), 1002)
        with closing(sqlite3.connect(self.db)) as db:
            row = db.execute("SELECT raw_row FROM records WHERE kind='projects' LIMIT 1").fetchone()
            self.assertIn("do not return", row[0])

    def test_failed_manifest_rolls_back_all_new_sources(self):
        first = self.fixture("first")
        second = self.fixture("second")
        third = self.fixture("third")
        self.stage(first)
        prior = list_projects(self.db)
        third["counts"]["shots"] = 1
        with self.assertRaisesRegex(ValueError, "count mismatch"):
            self.stage(second, third)
        self.assertEqual(list_projects(self.db), prior)

    def test_reject_unsafe_destinations_and_changes(self):
        entry = self.fixture("source")
        self.assertEqual(list_projects(self.db), [])
        with self.assertRaises(KeyError):
            load_project(self.db, "missing")
        self.stage(entry)
        with self.assertRaises(ValueError):
            stage_snapshots(self.index, Path(entry["snapshot"]))
        with closing(sqlite3.connect(entry["snapshot"])) as src, src:
            src.execute("UPDATE shots SET payload='{}'")
        with self.assertRaisesRegex(ValueError, "Source changed"):
            self.stage(entry)
        with closing(sqlite3.connect(self.root / "live.db")) as live:
            live.execute("CREATE TABLE projects(id TEXT)")
        with self.assertRaisesRegex(ValueError, "non-staging"):
            stage_snapshots(self.index, self.root / "live.db")

    def test_reject_open_wal_and_invalid_manifest(self):
        entry = self.fixture("source")
        with closing(sqlite3.connect(entry["snapshot"])) as live:
            live.execute("UPDATE projects SET payload='{}'")
            live.commit()
            with self.assertRaisesRegex(ValueError, "journal"):
                self.stage(entry)
        with self.assertRaisesRegex(ValueError, "repeated source"):
            self.stage(entry, entry)

    def test_bad_payload_and_conflicting_ownership_stay_in_staging(self):
        entry = self.fixture("source")
        with closing(sqlite3.connect(entry["snapshot"])) as src, src:
            src.execute("UPDATE shots SET payload='broken' WHERE id='extra'")
            src.execute(
                "UPDATE shots SET payload=? WHERE id='shot_0' AND project_id='A'",
                (json.dumps({"projectId": "B", "title": "belongs to B"}),),
            )
        report = self.stage(entry)[0]
        self.assertEqual(report["warnings"]["shots.invalid_payload"], 1)
        self.assertEqual(report["warnings"]["shots.conflicting_project"], 1)
        first = next(p for p in list_projects(self.db) if p["title"] == "A")
        self.assertEqual(first["shot_count"], 251)
        self.assertEqual(len(load_project(self.db, first["id"])["shots"]), 249)

    def test_refuse_destination_that_aliases_backup(self):
        entry = self.fixture("source")
        self.db.hardlink_to(entry["snapshot"])
        with self.assertRaisesRegex(ValueError, "separate staging"):
            self.stage(entry)
