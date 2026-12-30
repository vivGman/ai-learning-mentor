import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mentor import Registry, Store, summary

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "examples/programming.json"
ENGLISH = ROOT / "examples/language.json"
CODE = "M01-L01"


class RegistryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.registry = Registry(self.base / "courses")
        self.command = [sys.executable, "-X", "utf8", "-B", str(ROOT / "mentor.py"),
                        "--courses-dir", str(self.registry.root)]

    def cli(self, *args):
        return subprocess.check_output(self.command + list(args), encoding="utf-8")

    def fail(self, *args):
        result = subprocess.run(self.command + list(args), capture_output=True, encoding="utf-8")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Error:", result.stderr)
        return result.stderr

    def write(self, store, name, code=CODE):
        path = store.work / code / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("Synthetic test evidence", encoding="utf-8")

    def test_empty_registry_is_read_only(self):
        data = json.loads(self.cli("courses", "--json"))
        self.assertEqual(data, {"active_course": None, "courses": []})
        self.assertFalse(json.loads(self.cli("status", "--json"))["initialized"])
        self.assertFalse(json.loads(self.cli("--course", "python", "status", "--json"))["initialized"])
        self.fail("init", str(PLAN))
        self.fail("use", "python")
        self.assertFalse(self.registry.root.exists())

    def test_create_switch_and_pin_independent_courses(self):
        self.cli("--course", "python", "init", str(PLAN))
        python = self.registry.store("python")
        self.write(python, "lesson.md")
        self.cli("--course", "python", "record", CODE, "lesson", "--note", "Theory")
        self.cli("--course", "english", "init", str(ENGLISH))
        english = self.registry.store("english")
        self.assertEqual(self.registry.active(), "english")
        data = json.loads(self.cli("status", "--json"))
        self.assertEqual(data["course_id"], "english")
        self.assertIsNone(data["active"])
        # Pin the first session even though another session selected a different course.
        self.cli("--course", "python", "record", CODE, "confirm", "--note", "Confirmed")
        self.assertEqual(self.registry.active(), "english")
        self.assertEqual(summary(*python.read())["active"]["phase"], "ready")
        self.assertEqual(summary(*english.read())["event_count"], 0)
        self.write(english, "lesson.md")
        self.cli("record", CODE, "lesson", "--note", "English theory")
        self.cli("use", "python")
        self.assertEqual(json.loads(self.cli("status", "--json"))["active"]["phase"], "ready")
        self.assertEqual(json.loads(self.cli("--course", "english", "status", "--json"))["active"]["phase"], "theory")
        self.assertEqual(len(json.loads(self.cli("courses", "--json"))["courses"]), 2)
        self.assertEqual(json.loads(self.cli("--course", "english", "show", CODE))["course_id"], "english")
        self.assertEqual(len(json.loads(self.cli("history"))), 2)

    def test_worksheet_course_pin_and_marks_isolation(self):
        python = self.registry.create("python", PLAN)
        english = self.registry.create("english", ENGLISH)
        spec = self.base / "test.json"
        spec.write_text(json.dumps({"title": "Test", "instructions": "Test", "allowed_tools": "None",
                                    "tasks": [{"section": CODE, "text": "Test", "points": 10}]}), encoding="utf-8")
        for store, course_id in ((python, "python"), (english, "english")):
            self.write(store, "lesson.md")
            store.record(CODE, "lesson", "Synthetic")
            store.record(CODE, "confirm", "Synthetic")
            subprocess.check_output([sys.executable, "-X", "utf8", "-B", str(ROOT / "tools/worksheet.py"),
                                     "--courses-dir", str(self.registry.root), "--course", course_id,
                                     CODE, "1", str(spec)], encoding="utf-8")
            self.assertIn(f"[{course_id}]", (store.work / CODE / "v01.html").read_text(encoding="utf-8"))
        for name in ("v01.md", "v01-submission.md", "v01-review.md"):
            self.write(python, name)
        python.record(CODE, "issue", "Issued", 1)
        python.record(CODE, "submit", "Submitted", 1)
        self.cli("--course", "python", "record", CODE, "grade", "--version", "1", "--marks", "10", "--note", "Passed")
        self.assertEqual(summary(*python.read())["progress"]["homework"]["passed"], 1)
        self.assertEqual(summary(*english.read())["progress"]["homework"]["passed"], 0)
        self.assertEqual(summary(*english.read())["active"]["phase"], "ready")

    def test_duplicate_and_invalid_id_dont_change_selection_or_journal(self):
        p = self.registry.create("python", PLAN)
        self.registry.create("english", ENGLISH)
        old = p.log.read_bytes()
        for code in ("python", "UPPER", "../escape", "a/b", "nul", "con", "a" * 49):
            with self.subTest(code=code):
                self.fail("--course", code, "init", str(PLAN))
        self.fail("use", "missing")
        self.assertEqual(self.registry.active(), "english")
        self.assertEqual(p.log.read_bytes(), old)
        self.assertEqual(len(self.registry.list()["courses"]), 2)

    def test_import_legacy_preserves_history_and_files(self):
        legacy = Store(self.base / "study")
        legacy.initialize(PLAN)
        self.write(legacy, "lesson.md")
        legacy.record(CODE, "lesson", "Existing theory")
        legacy.record(CODE, "confirm", "Existing confirmation")
        plan, log = legacy.plan_path.read_bytes(), legacy.log.read_bytes()
        self.cli("import", "legacy", str(legacy.root))
        migrated = self.registry.store("legacy")
        self.assertEqual(migrated.plan_path.read_bytes(), plan)
        self.assertEqual(migrated.log.read_bytes(), log)
        self.assertEqual((migrated.work / CODE / "lesson.md").read_bytes(),
                         (legacy.work / CODE / "lesson.md").read_bytes())
        self.assertEqual(legacy.log.read_bytes(), log)
        migrated.record(CODE, "note", "Imported copy")
        self.assertEqual(legacy.log.read_bytes(), log)
        self.fail("import", "legacy", str(legacy.root))
        self.assertEqual(self.registry.active(), "legacy")

    def test_corruption_visible_and_can_reselect(self):
        self.registry.create("python", PLAN)
        english = self.registry.create("english", ENGLISH)
        english.log.write_text("broken", encoding="utf-8")
        rows = {r["course_id"]: r for r in self.registry.list()["courses"]}
        self.assertIn("error", rows["english"])
        self.assertNotIn("error", rows["python"])
        self.fail("use", "english")
        (self.registry.root / "active.json").write_text("bad JSON", encoding="utf-8")
        self.assertIn("active_error", self.registry.list())
        self.cli("use", "python")
        self.assertEqual(self.registry.active(), "python")
        self.assertNotIn("active_error", self.registry.list())

    def test_control_stays_locked_when_other_course_selected(self):
        p = self.registry.create("python", PLAN)
        course, _, _ = p.read()
        module = course.plan["modules"][0]
        for lesson in module["lessons"]:
            code = lesson["id"]
            for name in ("lesson.md", "v01.md", "v01-submission.md", "v01-review.md"):
                self.write(p, name, code)
            for action in ("lesson", "confirm"):
                p.record(code, action, "Synthetic")
            for action in ("issue", "submit"):
                p.record(code, action, "Synthetic", 1)
            p.record(code, "grade", "Synthetic", 1, [10])
        control = module["control"]["id"]
        self.write(p, "v01.md", control)
        p.record(control, "issue", "Synthetic", 1)
        self.registry.create("english", ENGLISH)
        self.assertTrue(summary(*p.read())["control_locked"])
        self.assertFalse(self.registry.list()["courses"][0]["control_locked"])
        self.cli("use", "python")
        self.assertTrue(json.loads(self.cli("status", "--json"))["control_locked"])
        self.fail("record", control, "pause", "--note", "Not allowed")


if __name__ == "__main__":
    unittest.main()
