import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mentor import Course, Store, atomic_write, summary, validate_plan
from tools.worksheet import render

ROOT = Path(__file__).resolve().parents[1]
FIRST = "M01-L01"
SECOND = "M01-L02"
THIRD = "M01-L03"
CONTROL = "M01-C"


class MentorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "study")
        self.plan = json.loads((ROOT / "examples/programming.json").read_text(encoding="utf-8"))
        self.planfile = self.root / "plan.json"
        self.planfile.write_text(json.dumps(self.plan, ensure_ascii=False), encoding="utf-8")
        self.store.initialize(self.planfile)

    def status(self):
        return summary(*self.store.read())

    def file(self, code, name, contents="Test evidence FICTITIOUS"):
        path = self.store.work / code / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
        return path

    def record(self, code, action, version=None, marks=None):
        return self.store.record(code, action, "Synthetic test event", version, marks)

    def reject(self, code, action, version=None, marks=None):
        before = self.store.log.read_bytes()
        with self.assertRaises(ValueError):
            self.record(code, action, version, marks)
        self.assertEqual(self.store.log.read_bytes(), before)

    def start(self, code):
        self.file(code, "lesson.md")
        self.record(code, "lesson")
        self.record(code, "confirm")

    def issue(self, code, version=1):
        self.file(code, f"v{version:02d}.md")
        self.record(code, "issue", version)

    def submit(self, code, version=1):
        self.file(code, f"v{version:02d}-submission.md")
        self.record(code, "submit", version)

    def grade(self, code, marks, version=1, action="grade"):
        self.file(code, f"v{version:02d}-review.md")
        self.record(code, action, version, marks)

    def pass_first_module(self):
        for code in (FIRST, SECOND, THIRD):
            self.start(code)
            self.issue(code)
            self.submit(code)
            self.grade(code, [8])

    def test_initial_status_and_no_reset(self):
        status = self.status()
        self.assertEqual(status["progress"]["homework"], {"passed": 0, "total": 5})
        self.assertEqual(status["progress"]["control"], {"passed": 0, "total": 2})
        self.assertEqual(status["next"]["id"], FIRST)
        self.assertFalse(status["control_locked"])
        with self.assertRaises(ValueError):
            self.store.initialize(self.planfile)
        self.assertEqual(len(self.store.log.read_text().splitlines()), 1)

    def test_uninitialized_cli_does_not_create_directory(self):
        path = self.root / "new"
        output = subprocess.check_output([sys.executable, "-X", "utf8", str(ROOT / "mentor.py"),
                                          "--study-dir", str(path), "status", "--json"], text=True)
        self.assertEqual(json.loads(output), {"initialized": False})
        self.assertFalse(path.exists())

    def test_prerequisites_and_control_admission(self):
        self.file(SECOND, "lesson.md")
        self.reject(SECOND, "lesson")
        self.file(CONTROL, "v01.md")
        self.reject(CONTROL, "issue", 1)
        self.pass_first_module()
        self.assertEqual(self.status()["next"]["id"], CONTROL)
        self.file("M02-L01", "lesson.md")
        self.reject("M02-L01", "lesson")

    def test_requires_consent_and_files(self):
        self.reject(FIRST, "confirm")
        self.file(FIRST, "v01.md")
        self.reject(FIRST, "issue", 1)
        self.reject(FIRST, "lesson")
        self.file(FIRST, "lesson.md")
        self.record(FIRST, "lesson")
        self.reject(FIRST, "issue", 1)
        self.record(FIRST, "confirm")
        self.file(FIRST, "v01.md").unlink()
        self.reject(FIRST, "issue", 1)
        self.issue(FIRST)
        self.reject(FIRST, "submit", 1)
        self.reject(FIRST, "grade", 1, [8])
        self.submit(FIRST)
        self.reject(FIRST, "grade", 1, [8])
        self.grade(FIRST, [8])
        self.assertEqual(self.status()["next"]["id"], SECOND)

    def test_partial_submission_and_attempt_validation(self):
        self.start(FIRST)
        self.issue(FIRST)
        self.reject(FIRST, "issue", 2)
        self.reject(FIRST, "submit", 2)
        self.record(FIRST, "unclear", 1)
        self.reject(FIRST, "grade", 1, [9])
        self.submit(FIRST)
        self.reject(FIRST, "submit", 1)
        self.reject(FIRST, "pause")
        self.reject(FIRST, "grade", 1, [11])
        self.grade(FIRST, [7])
        self.assertEqual(self.status()["active"]["phase"], "retry")
        self.reject(FIRST, "issue", 1)
        self.issue(FIRST, 2)
        self.assertNotIn("marks", self.status()["active"])
        self.reject(FIRST, "submit", 1)
        self.submit(FIRST, 2)
        self.grade(FIRST, [10], 2)
        self.assertEqual(self.status()["progress"]["homework"]["passed"], 1)
        self.assertTrue((self.store.work / FIRST / "v01-review.md").is_file())

    def test_control_dynamic_rubric_and_lock(self):
        self.pass_first_module()
        course, _, _ = self.store.read()
        self.assertEqual(course.scoring(CONTROL), {"sections": [FIRST, SECOND, THIRD, "synthesis"],
                         "maxima": [4, 4, 4, 4], "total": 16, "pass_total": 13, "per_topic": 2})
        self.issue(CONTROL)
        self.assertTrue(self.status()["control_locked"])
        self.reject(CONTROL, "pause")
        self.record(CONTROL, "unclear", 1)
        self.assertTrue(self.status()["control_locked"])
        self.submit(CONTROL)
        self.reject(CONTROL, "grade", 1, [4, 4, 4])
        self.grade(CONTROL, [1, 4, 4, 4])
        self.assertFalse(self.status()["control_locked"])
        self.assertEqual(self.status()["active"]["phase"], "retry")
        self.issue(CONTROL, 2)
        self.submit(CONTROL, 2)
        self.grade(CONTROL, [2, 4, 3, 4], 2)
        self.assertEqual(self.status()["progress"]["control"]["passed"], 1)
        self.assertEqual(self.status()["next"]["id"], "M02-L01")

    def test_pause_resume_and_independent_learning(self):
        independent = copy.deepcopy(self.plan)
        independent["modules"][0]["lessons"][1]["requires"] = []
        source = self.root / "independent.json"
        source.write_text(json.dumps(independent), encoding="utf-8")
        self.store = Store(self.root / "study-second")
        self.store.initialize(source)
        self.start(FIRST)
        self.issue(FIRST)
        self.record(FIRST, "pause")
        self.start(SECOND)
        self.reject(FIRST, "resume")
        self.issue(SECOND)
        self.submit(SECOND)
        self.grade(SECOND, [10])
        self.record(FIRST, "resume")
        self.assertEqual(self.status()["active"]["version"], 1)
        self.submit(FIRST)
        self.grade(FIRST, [10])
        self.assertEqual(self.status()["next"]["id"], THIRD)

    def test_void_replacement(self):
        self.start(FIRST)
        self.issue(FIRST)
        self.record(FIRST, "void", 1)
        self.assertEqual(self.status()["active"]["phase"], "replace")
        self.issue(FIRST, 2)
        self.submit(FIRST, 2)
        self.grade(FIRST, [8], 2)

    def test_recent_grade_correction_preserves_history(self):
        self.start(FIRST)
        self.issue(FIRST)
        self.submit(FIRST)
        self.grade(FIRST, [7])
        self.record(FIRST, "note")
        self.grade(FIRST, [8], action="correct-grade")
        event_scores = [e["marks"] for e in self.store.read()[2] if "marks" in e]
        self.assertEqual(event_scores, [[7], [8]])
        self.assertEqual(self.status()["next"]["id"], SECOND)
        self.start(SECOND)
        self.reject(FIRST, "correct-grade", 1, [7])

    def test_plan_integrity_and_journal_sequence(self):
        course = json.loads(self.store.plan_path.read_text(encoding="utf-8"))
        course["assessment"]["homework_pass_percent"] = 1
        self.store.plan_path.write_text(json.dumps(course), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "plan changed"):
            self.store.read()
        original = validate_plan(self.plan)
        atomic_write(self.store.plan_path, json.dumps(original))
        self.start(FIRST)
        lines = self.store.log.read_text(encoding="utf-8").splitlines()
        event = json.loads(lines[-1])
        event["id"] = 90
        lines[-1] = json.dumps(event)
        atomic_write(self.store.log, "\n".join(lines) + "\n")
        with self.assertRaisesRegex(ValueError, "sequence"):
            self.store.read()

    def test_invalid_plan(self):
        for mutation in ("duplicate", "future", "invalid_id", "auto_print", "empty_module", "bad_threshold"):
            with self.subTest(mutation=mutation):
                raw = copy.deepcopy(self.plan)
                m = raw["modules"][0]
                if mutation == "duplicate":
                    m["lessons"][1]["id"] = FIRST
                elif mutation == "future":
                    m["lessons"][0]["requires"] = [SECOND]
                elif mutation == "invalid_id":
                    m["lessons"][0]["id"] = "../escape"
                elif mutation == "auto_print":
                    raw["preferences"]["auto_print"] = True
                elif mutation == "empty_module":
                    m["lessons"] = []
                else:
                    raw["assessment"] = {"homework_pass_percent": 120}
                with self.assertRaises(ValueError):
                    validate_plan(raw)

    def test_adjustable_assessment_and_single_lesson_module(self):
        language = json.loads((ROOT / "examples/language.json").read_text(encoding="utf-8"))
        language["assessment"] = {"homework_max": 20, "homework_pass_percent": 75,
                                  "control_topic_max": 5, "control_synthesis_max": 7,
                                  "control_topic_pass_percent": 60, "control_pass_percent": 75}
        course = Course(language)
        self.assertEqual(course.scoring(FIRST)["pass_total"], 15)
        self.assertEqual(course.scoring("M02-C")["maxima"], [5, 7])
        self.assertEqual(course.scoring("M02-C")["pass_total"], 9)
        self.assertEqual(course.scoring("M02-C")["per_topic"], 3)
        self.assertFalse(course.verdict("M02-C", [2, 7]))
        self.assertTrue(course.verdict("M02-C", [3, 6]))

    def test_paper_work_requires_printable_artifact(self):
        raw = copy.deepcopy(self.plan)
        raw["preferences"]["delivery"] = "paper"
        path = self.root / "paper.json"
        path.write_text(json.dumps(raw), encoding="utf-8")
        self.store = Store(self.root / "study-paper")
        self.store.initialize(path)
        self.start(FIRST)
        self.file(FIRST, "v01.md")
        self.reject(FIRST, "issue", 1)
        self.file(FIRST, "v01.html", "<html>test worksheet</html>")
        self.issue(FIRST)

    def test_worksheet_rendering_validates_rubric_and_escapes(self):
        course, _, _ = self.store.read()
        spec = {"title": "Пример", "instructions": "Complete all tasks", "allowed_tools": "None",
                "tasks": [{"section": FIRST, "text": "<script>alert(1)</script> Русский текст", "points": 10, "lines": 2},
                          {"section": "review", "text": "Review", "points": 0}]}
        html = render(course, FIRST, 1, spec)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>alert", html)
        self.assertIn("Русский текст", html)
        self.assertIn("size:A4", html)
        self.assertEqual(html.count('class="line"'), 2)
        spec["tasks"][0]["points"] = 9
        with self.assertRaises(ValueError):
            render(course, FIRST, 1, spec)

    def test_cli_round_trip_and_generated_worksheet(self):
        study = self.root / "study-cli"
        cmd = [sys.executable, "-X", "utf8", "-B", str(ROOT / "mentor.py"), "--study-dir", str(study)]
        def cli(*args):
            return subprocess.check_output(cmd + list(args), encoding="utf-8")
        cli("init", str(self.planfile))
        folder = study / "work" / FIRST
        folder.mkdir()
        (folder / "lesson.md").write_text("Synthetic explanation", encoding="utf-8")
        cli("record", FIRST, "lesson", "--note", "Synthetic lesson")
        cli("record", FIRST, "confirm", "--note", "Synthetic understanding")
        spec = self.root / "worksheet.json"
        spec.write_text(json.dumps({"title": "Test", "instructions": "Test",
                                     "allowed_tools": "None", "tasks": [
                                         {"section": FIRST, "points": 10, "text": "Synthetic exercise"}]}),
                        encoding="utf-8")
        subprocess.check_output([sys.executable, "-X", "utf8", "-B", str(ROOT / "tools/worksheet.py"),
                                 FIRST, "1", str(spec), "--study-dir", str(study)], encoding="utf-8")
        self.assertTrue((folder / "v01.html").is_file())
        (folder / "v01.md").write_text("Synthetic exercise", encoding="utf-8")
        cli("record", FIRST, "issue", "--version", "1", "--note", "Issued")
        (folder / "v01-submission.md").write_text("Synthetic answer", encoding="utf-8")
        cli("record", FIRST, "submit", "--version", "1", "--note", "Received")
        (folder / "v01-review.md").write_text("Synthetic review", encoding="utf-8")
        cli("record", FIRST, "grade", "--version", "1", "--marks", "9", "--note", "Passed")
        data = json.loads(cli("status", "--json"))
        self.assertEqual(data["progress"]["homework"]["passed"], 1)
        self.assertEqual(data["next"]["id"], SECOND)
        item = json.loads(cli("show", FIRST))
        self.assertEqual(item["state"]["marks"], [9])
        self.assertEqual(len(json.loads(cli("history"))), 5)

    def test_end_to_end_course_completion_and_restart(self):
        course, _, _ = self.store.read()
        for code, item in course.items.items():
            if item["kind"] == "homework":
                self.start(code)
            self.issue(code)
            self.submit(code)
            self.grade(code, course.scoring(code)["maxima"])
            self.store = Store(self.store.root)  # simulate a different session
        status = self.status()
        self.assertTrue(status["finished"])
        self.assertIsNone(status["active"])
        self.assertIsNone(status["next"])
        self.assertEqual(status["progress"]["homework"]["passed"], 5)


if __name__ == "__main__":
    unittest.main()
