"""Cross-platform local learning journal. Python 3.10+, standard library only."""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
COURSE_ROOT = ROOT / "courses"
COURSE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}\Z")
WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *(f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10))}
ID = re.compile(r"[A-Z][A-Z0-9-]{1,47}\Z")
DEFAULT_ASSESSMENT = {
    "homework_max": 10,
    "homework_pass_percent": 80,
    "control_topic_max": 4,
    "control_synthesis_max": 4,
    "control_pass_percent": 80,
    "control_topic_pass_percent": 50,
}
DEFAULT_PREFERENCES = {
    "homework_minutes": [25, 40],
    "control_minutes": [45, 60],
    "delivery": "digital",
    "auto_print": False,
    "printer": "",
    "scanner": "",
}
LOCKED = {"issued", "unclear", "submitted", "replace"}
LABELS = {
    "theory": "theory delivered; waiting for explicit understanding",
    "ready": "understanding confirmed; issue homework",
    "issued": "assignment issued; waiting for submission",
    "unclear": "incomplete or unreadable submission",
    "submitted": "submission received; grade required",
    "retry": "not passed; discuss errors and prepare a new attempt",
    "replace": "invalid assignment; issue a replacement",
    "passed": "passed",
}
VERSIONED = {"issue", "unclear", "submit", "void", "grade", "correct-grade"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    with Path(path).open(encoding="utf-8") as f:
        return json.load(f)


def nonempty(value, field):
    require(isinstance(value, str) and value.strip(), f"{field}: nonempty string required")
    return value.strip()


def string_list(value, field, minimum=1):
    require(isinstance(value, list) and len(value) >= minimum, f"{field}: list required")
    return [nonempty(x, field) for x in value]


def checked_object(value, keys, field, required=None):
    require(isinstance(value, dict), f"{field}: object required")
    required = keys if required is None else required
    missing = required - value.keys()
    extra = value.keys() - keys
    require(not missing and not extra, f"{field}: missing {sorted(missing)}, unknown {sorted(extra)}")
    return value


def whole(value, low, high, field):
    require(type(value) is int and low <= value <= high, f"{field}: integer {low}–{high} required")
    return value


def validate_plan(raw):
    keys = {"version", "subject", "goal", "starting_level", "language", "preferences", "assessment", "modules"}
    checked_object(raw, keys, "plan", keys - {"preferences", "assessment"})
    require(type(raw["version"]) is int and raw["version"] == 1, "Unsupported plan version")
    plan = {"version": 1}
    for key in ("subject", "goal", "starting_level", "language"):
        plan[key] = nonempty(raw[key], key)

    prefs = checked_object(raw.get("preferences", {}), set(DEFAULT_PREFERENCES), "preferences", set())
    prefs = {**DEFAULT_PREFERENCES, **prefs}
    for key in ("homework_minutes", "control_minutes"):
        duration = prefs[key]
        require(isinstance(duration, list) and len(duration) == 2, f"{key}: [min, max] required")
        low, high = [whole(n, 1, 1440, key) for n in duration]
        require(low <= high, f"{key}: min must not exceed max")
    require(prefs["delivery"] in ("digital", "paper", "mixed"), "delivery: digital, paper or mixed")
    require(type(prefs["auto_print"]) is bool, "auto_print: boolean required")
    require(all(isinstance(prefs[k], str) for k in ("printer", "scanner")), "printer/scanner: strings required")
    if prefs["auto_print"]:
        require(prefs["delivery"] != "digital" and prefs["printer"].strip(),
                "Automatic printing requires paper/mixed delivery and a named printer")
    plan["preferences"] = prefs

    rubric = checked_object(raw.get("assessment", {}), set(DEFAULT_ASSESSMENT), "assessment", set())
    rubric = {**DEFAULT_ASSESSMENT, **rubric}
    for field, val in rubric.items():
        whole(val, 1, 100, field)
    plan["assessment"] = rubric

    modules = raw["modules"]
    require(isinstance(modules, list) and modules, "At least one module is required")
    seen, module_ids = set(), set()
    normalized = []

    def item_id(value):
        require(isinstance(value, str) and ID.fullmatch(value), f"Invalid ID: {value!r}")
        require(value not in seen and value not in module_ids, f"Duplicate ID: {value}")
        return value

    for module in modules:
        checked_object(module, {"id", "title", "lessons", "control"}, "module")
        mid = item_id(module["id"])
        module_ids.add(mid)
        title = nonempty(module["title"], "module.title")
        require(isinstance(module["lessons"], list) and module["lessons"], f"{mid}: empty module")
        lessons = []
        for lesson in module["lessons"]:
            fields = {"id", "title", "outcomes", "requires"}
            checked_object(lesson, fields, "lesson", fields - {"requires"})
            code = item_id(lesson["id"])
            deps = string_list(lesson.get("requires", []), f"{code}.requires", 0)
            require(len(deps) == len(set(deps)), f"{code}: repeated prerequisite")
            require(set(deps) <= seen, f"{code}: prerequisites must refer to earlier lessons or controls")
            lessons.append({"id": code, "title": nonempty(lesson["title"], code),
                            "outcomes": string_list(lesson["outcomes"], code), "requires": deps})
            seen.add(code)
        control = module["control"]
        checked_object(control, {"id", "title", "outcomes"}, "control")
        code = item_id(control["id"])
        seen.add(code)
        normalized.append({"id": mid, "title": title, "lessons": lessons,
                           "control": {"id": code, "title": nonempty(control["title"], code),
                                       "outcomes": string_list(control["outcomes"], code)}})
    plan["modules"] = normalized
    return plan


def canonical_hash(plan):
    return hashlib.sha256(json.dumps(plan, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def atomic_write(path, contents):
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix=".write-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as output:
            output.write(contents)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextmanager
def exclusive(path):
    """OS-managed lock; released when the owning process exits."""
    with path.open("a+b") as lock:
        lock.seek(0, os.SEEK_END)
        if lock.tell() == 0:
            lock.write(b"\0")
            lock.flush()
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)


def ceil_percent(maximum, percent):
    return (maximum * percent + 99) // 100


class Course:
    def __init__(self, raw):
        self.plan = validate_plan(raw)
        self.items = {}
        for module in self.plan["modules"]:
            for lesson in module["lessons"]:
                self.items[lesson["id"]] = {**lesson, "kind": "homework", "module": module["id"]}
            control = module["control"]
            self.items[control["id"]] = {**control, "kind": "control", "module": module["id"],
                                         "requires": [l["id"] for l in module["lessons"]]}

    def eligible(self, code, states):
        return all(states.get(k, {}).get("phase") == "passed" for k in self.items[code]["requires"])

    def scoring(self, code):
        item, r = self.items[code], self.plan["assessment"]
        if item["kind"] == "homework":
            maxima = [r["homework_max"]]
            per_topic = None
            percent = r["homework_pass_percent"]
            sections = [code]
        else:
            maxima = [r["control_topic_max"]] * len(item["requires"]) + [r["control_synthesis_max"]]
            per_topic = ceil_percent(r["control_topic_max"], r["control_topic_pass_percent"])
            percent = r["control_pass_percent"]
            sections = item["requires"] + ["synthesis"]
        return {"sections": sections, "maxima": maxima, "total": sum(maxima),
                "pass_total": ceil_percent(sum(maxima), percent), "per_topic": per_topic}

    def verdict(self, code, marks):
        rubric = self.scoring(code)
        require(isinstance(marks, list) and len(marks) == len(rubric["maxima"]),
                f"{code}: expected {len(rubric['maxima'])} scores")
        for score, cap in zip(marks, rubric["maxima"]):
            whole(score, 0, cap, "score")
        passed = sum(marks) >= rubric["pass_total"]
        if rubric["per_topic"] is not None:
            passed = passed and all(n >= rubric["per_topic"] for n in marks[:-1])
        return passed


def active_code(states):
    return next((code for code, state in states.items()
                 if state["phase"] != "passed" and not state["paused"]), None)


def apply(course, states, event, work=None, previous=None):
    code, action = event["code"], event["action"]
    require(code in course.items, f"Unknown course item: {code}")
    nonempty(event["note"], "note")
    item = course.items[code]
    control = item["kind"] == "control"
    old = states.get(code, {"phase": None, "paused": False, "version": 0})
    state = dict(old)
    phase, active = state["phase"], active_code(states)
    if action in VERSIONED:
        expected = state["version"] + (action == "issue")
        require(type(event.get("version")) is int and event["version"] == expected and expected >= 1,
                f"{code}: expected attempt v{expected:02d}")
    else:
        require("version" not in event, "Version is only supplied for attempt-specific actions")
    if action not in ("grade", "correct-grade"):
        require("marks" not in event, "Marks only apply to grade/correct-grade")

    def file_required(name):
        if work is None:
            return
        path = work / code / name
        require(path.is_file() and path.stat().st_size > 0, f"Save {path} first")
        if path.suffix == ".md":
            require(path.read_text(encoding="utf-8").strip(), f"Empty file: {path}")

    if action == "note":
        require(phase is not None, "Begin the course item before recording a note")
    elif action == "resume":
        require(state["paused"] and active is None, "No free slot to resume this item")
        state["paused"] = False
    else:
        require(not state["paused"], "Resume the paused item first")
        require(active in (None, code), f"{active} is active; finish or pause it first")
        if action == "lesson":
            require(not control and phase is None, "This is not an unstarted lesson")
            require(course.eligible(code, states), "Prerequisites are not passed")
            file_required("lesson.md")
            state["phase"] = "theory"
        elif action == "confirm":
            require(phase == "theory", "No theory awaiting confirmation")
            state["phase"] = "ready"
        elif action == "issue":
            require(course.eligible(code, states), "Prerequisites are not passed")
            require(phase in {"ready", "retry", "replace"} or (control and phase is None),
                    "Cannot issue work at this stage")
            prefix = f"v{event['version']:02d}"
            file_required(prefix + ".md")
            if work is not None and course.plan["preferences"]["delivery"] == "paper":
                directory = work / code
                candidates = [directory / (prefix + ext) for ext in (".html", ".pdf")]
                require(any(p.is_file() and p.stat().st_size for p in candidates),
                        "Paper delivery requires the prepared HTML or PDF")
            state["version"], state["phase"] = event["version"], "issued"
            state.pop("marks", None)
        elif action == "pause":
            require(active == code, "Only the active item may be paused")
            require(phase != "submitted" and not (control and phase in LOCKED),
                    "An active control or pending verdict must be resolved first")
            state["paused"] = True
        elif action in ("unclear", "submit", "void"):
            require(phase in {"issued", "unclear", "submitted"}, "No open attempt")
            if action == "submit":
                require(phase != "submitted", "This attempt is already awaiting a verdict")
                file_required(f"v{state['version']:02d}-submission.md")
            state["phase"] = {"unclear": "unclear", "submit": "submitted", "void": "replace"}[action]
        elif action in ("grade", "correct-grade"):
            if action == "grade":
                require(phase == "submitted", "Submit readable evidence before grading")
            else:
                require(phase in {"passed", "retry"} and previous and
                        previous["action"] in {"grade", "correct-grade"} and
                        previous["code"] == code and previous["version"] == state["version"],
                        "Only the most recent verdict can be corrected before another transition")
            passed = course.verdict(code, event.get("marks"))
            file_required(f"v{state['version']:02d}-review.md")
            state["phase"] = "passed" if passed else "retry"
            state["marks"] = event["marks"]
        else:
            raise ValueError(f"Unknown action: {action}")
    state["last"] = event
    states[code] = state


class Store:
    def __init__(self, root=ROOT / "study"):
        self.root = Path(root)
        self.plan_path = self.root / "course.json"
        self.log = self.root / "journal.jsonl"
        self.work = self.root / "work"

    def initialize(self, source):
        course = Course(read_json(source))
        # mkdir(exist_ok=False) prevents resetting or blending independent courses.
        require(not self.root.exists(), f"{self.root} already exists; never overwrite an existing course")
        self.root.mkdir(parents=True, exist_ok=False)
        atomic_write(self.plan_path, json.dumps(course.plan, ensure_ascii=False, indent=2) + "\n")
        self.work.mkdir()
        header = {"action": "init", "version": 1, "at": utc_now(), "plan_sha256": canonical_hash(course.plan)}
        atomic_write(self.log, json.dumps(header, ensure_ascii=False) + "\n")
        return course

    def read(self):
        require(self.plan_path.is_file() and self.log.is_file(),
                f"Incomplete/missing course at {self.root}; check existing files before initialization")
        course = Course(read_json(self.plan_path))
        lines = self.log.read_text(encoding="utf-8").splitlines()
        require(lines, "Empty journal; restore from backup")
        header, *events = [json.loads(line) for line in lines]
        require(header.get("action") == "init" and header.get("version") == 1,
                "Unknown journal header")
        require(header.get("plan_sha256") == canonical_hash(course.plan),
                "Course plan changed after initialization; restore the matching plan")
        states, previous = {}, None
        for n, event in enumerate(events, 1):
            require(event.get("id") == n, "Journal sequence is broken")
            apply(course, states, event, previous=previous)
            if event["action"] != "note":
                previous = event
        return course, states, events

    def record(self, code, action, note, version=None, marks=None):
        require(self.root.is_dir(), "Initialize a course first")
        with exclusive(self.root / ".journal.lock"):
            course, states, events = self.read()
            event = {"id": len(events) + 1, "at": utc_now(), "code": code, "action": action, "note": note}
            if version is not None:
                event["version"] = version
            if marks is not None:
                event["marks"] = marks
            previous = next((e for e in reversed(events) if e["action"] != "note"), None)
            apply(course, states, event, self.work, previous)
            content = self.log.read_text(encoding="utf-8").rstrip("\n") + "\n"
            atomic_write(self.log, content + json.dumps(event, ensure_ascii=False) + "\n")
        return course, states, events + [event]


def summary(course, states, events):
    active = active_code(states)
    passed = [key for key, state in states.items() if state["phase"] == "passed"]
    ready = [key for key in course.items if key not in states and course.eligible(key, states)]
    # Prefer module controls once eligible.
    controls = [key for key in ready if course.items[key]["kind"] == "control"]
    next_item = (controls or ready or [None])[0] if active is None else None
    totals = {}
    for kind in ("homework", "control"):
        totals[kind] = {"passed": sum(course.items[k]["kind"] == kind for k in passed),
                        "total": sum(v["kind"] == kind for v in course.items.values())}

    def detail(code):
        item = course.items[code]
        state = states.get(code, {})
        return {"id": code, "title": item["title"], "kind": item["kind"], **state,
                "scoring": course.scoring(code)}

    return {"initialized": True, "subject": course.plan["subject"], "goal": course.plan["goal"],
            "language": course.plan["language"], "preferences": course.plan["preferences"], "progress": totals,
            "event_count": len(events), "active": detail(active) if active else None,
            "control_locked": bool(active and course.items[active]["kind"] == "control"
                                   and states[active]["phase"] in LOCKED),
            "paused": [detail(k) for k in course.items if states.get(k, {}).get("paused")],
            "available": [detail(k) for k in ready] if active is None else [],
            "next": detail(next_item) if next_item else None,
            "finished": len(passed) == len(course.items),
            "recent_verdicts": [e for e in events if e["action"] in {"grade", "correct-grade"}][-3:]}



def checked_course_id(value):
    require(isinstance(value, str) and COURSE_ID.fullmatch(value) and value not in WINDOWS_RESERVED,
            "Course ID: 1–48 lowercase ASCII letters, digits and hyphens; reserved names are forbidden")
    return value


class Registry:
    """Discover local course directories; keep only the active ID in a separate atomic file."""

    def __init__(self, root=COURSE_ROOT):
        self.root = Path(root).absolute()

    def store(self, course_id):
        code = checked_course_id(course_id)
        path = self.root / code
        require(not path.is_symlink(), f"Course directory must not be a symlink: {path}")
        return Store(path)

    def active(self):
        path = self.root / "active.json"
        if not path.exists():
            return None
        value = checked_object(read_json(path), {"version", "course_id"}, "active course")
        require(type(value["version"]) is int and value["version"] == 1, "Unknown active-file version")
        return checked_course_id(value["course_id"])

    def _select(self, course_id):
        atomic_write(self.root / "active.json", json.dumps({"version": 1, "course_id": course_id}) + "\n")

    def use(self, course_id):
        store = self.store(course_id)
        store.read()  # Do not select a missing, incomplete or damaged course.
        with exclusive(self.root / ".registry.lock"):
            self._select(course_id)
        return store

    def _create(self, course_id, populate):
        destination = self.store(course_id)
        self.root.mkdir(parents=True, exist_ok=True)
        with exclusive(self.root / ".registry.lock"):
            require(not destination.root.exists(), f"Course {course_id!r} already exists; never overwrite it")
            with tempfile.TemporaryDirectory(prefix=".new-", dir=self.root) as temp:
                staging = Store(Path(temp) / "course")
                populate(staging)
                staging.read()
                staging.root.rename(destination.root)
            # If selection fails, the complete course remains available via an explicit ID.
            self._select(course_id)
        return destination

    def create(self, course_id, source):
        # Validate before creating any private folders.
        Course(read_json(source))
        return self._create(course_id, lambda staging: staging.initialize(source))

    def import_course(self, course_id, source):
        """Copy a previous standalone or backup course; preserve its plan and full event log."""
        source = Path(source).resolve()
        self.store(course_id)
        require(source.is_dir(), f"Source directory does not exist: {source}")
        require(not self.root.resolve().is_relative_to(source),
                "Import source must not contain the courses registry")
        original = Store(source)
        original.read()
        def populate(staging):
            with exclusive(source / ".journal.lock"):
                original.read()
                require(not any(p.is_symlink() for p in source.rglob("*")),
                        "Import refuses symlinks; prepare a self-contained backup first")
                shutil.copytree(source, staging.root, ignore=shutil.ignore_patterns(".journal.lock"))
        return self._create(course_id, populate)

    def list(self):
        active, active_error = None, None
        try:
            active = self.active()
        except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
            active_error = str(exc)
        rows = []
        for path in sorted(self.root.iterdir()) if self.root.exists() else []:
            if not (COURSE_ID.fullmatch(path.name) and (path.is_dir() or path.is_symlink())):
                continue
            course_id = path.name
            try:
                store = self.store(course_id)
                data = summary(*store.read())
                rows.append({"course_id": course_id, "study_dir": str(store.root),
                             "subject": data["subject"], "goal": data["goal"],
                             "progress": data["progress"], "active": data["active"],
                             "control_locked": data["control_locked"], "finished": data["finished"]})
            except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
                rows.append({"course_id": course_id, "study_dir": str(path), "error": str(exc)})
        data = {"active_course": active, "courses": rows}
        if active_error:
            data["active_error"] = active_error
        elif active is not None and not any(row["course_id"] == active for row in rows):
            data["active_error"] = f"Active course {active!r} is missing"
        return data


def course_options(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--course", help="managed course ID; otherwise use the active course")
    group.add_argument("--study-dir", type=Path, help="standalone/legacy course directory (advanced)")
    parser.add_argument("--courses-dir", type=Path, default=COURSE_ROOT,
                        help="override the local registry directory (default: courses/)")


def select_store(args, *, allow_missing=False):
    """Resolve exactly one course. Pin args.course when working across several sessions."""
    if args.study_dir is not None:
        return Store(args.study_dir), None
    registry = Registry(args.courses_dir)
    code = args.course if args.course is not None else registry.active()
    if code is None:
        require(allow_missing, "No active course. Run courses, then use ID or --course ID init PLAN.")
        return None, None
    store = registry.store(code)
    if args.course is None:
        require(store.root.is_dir(), f"Active course {code!r} is missing; inspect courses or use another ID.")
    return store, code


def managed_status(store, code, data):
    if code is not None:
        return {"course_id": code, "study_dir": str(store.root), **data}
    return data


def show_courses(data, as_json=False):
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"Active course: {data['active_course'] or '(none)'}")
    if data.get("active_error"):
        print(f"Active selection error: {data['active_error']}. Select a valid course with use ID.")
    if not data["courses"]:
        print("No managed courses. Agree a plan, then --course ID init PLAN.")
    if data.get("legacy_study_dir"):
        print(f"Standalone course detected: {data['legacy_study_dir']}. See docs/journal.md for import.")
    for row in data["courses"]:
        marker = "*" if row["course_id"] == data["active_course"] else " "
        if "error" in row:
            print(f"{marker} {row['course_id']}: ERROR: {row['error']}")
            continue
        h, c = row["progress"]["homework"], row["progress"]["control"]
        phase = " | CONTROL OPEN" if row["control_locked"] else ""
        print(f"{marker} {row['course_id']} · {row['subject']} | Lessons {h['passed']}/{h['total']}"
              f" | Controls {c['passed']}/{c['total']}{phase}")


def show_status(data, as_json=False):
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    if not data["initialized"]:
        print("No course selected or initialized. Run courses; choose an existing ID or agree a new plan.")
        if data.get("legacy_study_dir"):
            print(f"Standalone course detected: {data['legacy_study_dir']}. See docs/journal.md for import.")
        return
    print(f"{data['course_id']} · {data['subject']}" if data.get("course_id") else data["subject"])
    h, c = data["progress"]["homework"], data["progress"]["control"]
    print(f"Lessons {h['passed']}/{h['total']} | Controls {c['passed']}/{c['total']} | Events {data['event_count']}")
    for label, items in (("Active", [data["active"]] if data["active"] else []),
                         ("Paused", data["paused"]), ("Next", [data["next"]] if data["next"] else [])):
        for item in items:
            version = f" v{item['version']:02d}" if item.get("version") else ""
            phase = LABELS[item["phase"]] if item.get("phase") else "not started"
            print(f"{label}: {item['id']}{version} · {item['title']} · {phase}")
            if item.get("last"):
                print("  " + item["last"]["note"])
    if data["control_locked"]:
        print("CONTROL OPEN — technical assistance only until the verdict.")
    if data["finished"]:
        print("Course complete. Summarize the outcomes.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    course_options(parser)
    cmds = parser.add_subparsers(dest="command")
    status = cmds.add_parser("status")
    status.add_argument("--json", action="store_true")
    listing = cmds.add_parser("courses", help="list all managed courses")
    listing.add_argument("--json", action="store_true")
    use = cmds.add_parser("use", help="select the default course")
    use.add_argument("course_id")
    imported = cmds.add_parser("import", help="copy a standalone course or backup into the registry")
    imported.add_argument("course_id")
    imported.add_argument("source", type=Path)
    for command in ("validate", "init"):
        p = cmds.add_parser(command)
        p.add_argument("plan", type=Path)
    show = cmds.add_parser("show")
    show.add_argument("code")
    cmds.add_parser("history")
    record = cmds.add_parser("record")
    record.add_argument("code")
    record.add_argument("action", choices=["lesson", "confirm", "issue", "note", "unclear", "submit",
                                            "grade", "correct-grade", "pause", "resume", "void"])
    record.add_argument("--note", required=True)
    record.add_argument("--version", type=int)
    record.add_argument("--marks", nargs="+", type=int)
    args = parser.parse_args(argv)
    registry = Registry(args.courses_dir)
    if args.command == "validate":
        course = Course(read_json(args.plan))
        print(f"Valid plan: {course.plan['subject']}; {len(course.items)} course items.")
        return
    if args.command in ("courses", "use", "import"):
        require(args.course is None and args.study_dir is None, "Registry commands do not take --course or --study-dir")
        if args.command == "courses":
            data = registry.list()
            legacy = ROOT / "study"
            if args.courses_dir == COURSE_ROOT and legacy.exists():
                data["legacy_study_dir"] = str(legacy)
            show_courses(data, args.json)
        else:
            store = (registry.use(args.course_id) if args.command == "use"
                     else registry.import_course(args.course_id, args.source))
            show_status(managed_status(store, args.course_id, summary(*store.read())))
        return
    if args.command == "init":
        if args.study_dir is not None:
            store, code = Store(args.study_dir), None
            store.initialize(args.plan)
        else:
            require(args.course is not None, "New managed courses require --course ID init PLAN")
            code = args.course
            store = registry.create(code, args.plan)
        show_status(managed_status(store, code, summary(*store.read())))
        return
    store, code = select_store(args, allow_missing=args.command in (None, "status"))
    if args.command == "record":
        show_status(managed_status(store, code, summary(*store.record(
            args.code, args.action, args.note, args.version, args.marks))))
    elif args.command in (None, "status"):
        if store is None:
            data = {"initialized": False, "course_id": None, "study_dir": None}
            legacy = ROOT / "study"
            if args.courses_dir == COURSE_ROOT and legacy.exists():
                data["legacy_study_dir"] = str(legacy)
        else:
            data = managed_status(store, code, summary(*store.read()) if store.root.exists() else {"initialized": False})
        show_status(data, getattr(args, "json", False))
    elif args.command in ("show", "history"):
        course, states, events = store.read()
        if args.command == "show":
            require(args.code in course.items, f"Unknown course item: {args.code}")
            value = {"item": course.items[args.code], "scoring": course.scoring(args.code),
                     "state": states.get(args.code), "events": [e for e in events if e["code"] == args.code]}
            if code is not None:
                value = managed_status(store, code, value)
        else:
            value = events
        print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError, AttributeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
