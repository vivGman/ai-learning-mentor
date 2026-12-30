# Learning Mentor

**A reusable AI tutoring workspace for learning any subject.**

Choose a subject and a goal. Your agent designs a curriculum, teaches one lesson at a time, creates practice, reviews evidence, and tracks progress across sessions. It works with a local filesystem and a Python journal instead of relying on a single chat history.

[Русский](README.md) · [Agent setup (RU)](docs/agents.md) · [Journal reference (RU)](docs/journal.md)

## Start learning

1. Copy or clone this repository and open its root in an agent with local file access and shell tools.
2. Install Python 3.10 or later. No third-party Python dependencies are required.
3. Send the agent:

> Read AGENTS.md and check the course status. I want to start learning a subject. Help me select a goal, create a curriculum, and agree on it before starting the first lesson. Use English.

Codex, OpenCode, Claude Code, Cursor, Gemini CLI and VS Code with GitHub Copilot have ready-to-use instruction entry points in this repository. For other compatible agents, explicitly ask them to read AGENTS.md. The core instructions are in Russian; the agent should teach in the chosen course language.

One repository can hold multiple independent courses. Say “Create a Python course”, agree on the plan, then create an English course in the same folder. “Show my courses” lists progress; “Switch to English” selects it; “Continue Python” resumes the named course. In a new session, “Continue” resumes the active course. In an existing session the agent keeps the explicitly selected course ID unless you request a switch.

## Workflow

- Select a subject, goal, experience level and preferred practice format.
- Agree on a personalized curriculum with measurable outcomes and prerequisites.
- Read a full lesson, ask questions, and explicitly confirm understanding.
- Receive scored practice with earlier material reviewed. Submit a written answer, code, project, scan or another agreed form of evidence.
- Receive a verdict and feedback. If necessary, work through a new attempt.
- Complete an independent assessment after each module. During it, ask only technical questions until the verdict.

Scoring and lesson counts are configurable. Defaults are 8/10 for homework, 80% overall and at least 50% per topic for module controls. Printing is optional and off by default. Scanning only starts on the learner’s signal.

## Local state and commands

```bash
python3 -X utf8 mentor.py courses --json
python3 -X utf8 mentor.py use python
python3 -X utf8 mentor.py --course python status --json
# After agreeing on a new plan:
python3 -X utf8 mentor.py --course english-b1 init drafts/english-b1/course.json
python3 -X utf8 mentor.py status --json
python3 -X utf8 mentor.py validate examples/programming.json
python3 -X utf8 -B -m unittest discover -s tests -v
```

On Windows replace `python3` with `py -3` or `python`.

Each agreed plan, journal, lessons, submissions and reviews is saved under `courses/ID/`. Course IDs are unique lowercase ASCII words with digits or hyphens. Drafts are under `drafts/ID/`. Both parent folders are ignored by Git. The default selection is stored in `courses/active.json`. Each session pins its course using `--course ID` so changes to the default in another session cannot redirect records or worksheets. Switching does not reset assignments or unlock an open control. Back up the complete `courses/` directory privately and open the same workspace when changing agents.

To copy a previous standalone course from `study/` into the registry, use `python3 mentor.py import legacy-course study`; the original remains intact. For advanced standalone use, `--study-dir PATH` is still available. See [journal reference (RU)](docs/journal.md). The example curricula are format demonstrations; no course is initialized in the distribution.

The journal validates transitions, dependencies, attempt versions and scoring rules, and prevents accidental reinitialization. It does not evaluate answers by itself. The mentor must review the evidence and record real results.

## License

[MIT](LICENSE). This project includes no hosted model, account credentials, private learning history, or printer configuration.
