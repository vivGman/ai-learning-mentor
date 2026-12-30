"""Render a validated, printable plain-text assignment to UTF-8 HTML (A4)."""
import argparse
import html
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mentor import course_options, nonempty, read_json, require, select_store, whole


def render(course, code, version, spec, course_id=None):
    require(code in course.items, f"Unknown item {code}")
    whole(version, 1, 999999, "version")
    item = course.items[code]
    rubric = course.scoring(code)
    title = nonempty(spec.get("title"), "title")
    instructions = nonempty(spec.get("instructions"), "instructions")
    tools = nonempty(spec.get("allowed_tools"), "allowed_tools")
    tasks = spec.get("tasks")
    require(isinstance(tasks, list) and tasks, "tasks: nonempty list required")
    total = dict.fromkeys(rubric["sections"], 0)
    russian = course.plan["language"].lower().split("-")[0] == "ru"
    blocks = []
    review_seen = False
    num_review = 0
    n = 0
    esc = html.escape
    for task in tasks:
        section = task["section"]
        text = nonempty(task["text"], "task.text")
        points = whole(task["points"], 0, rubric["total"], "task.points")
        lines = whole(task.get("lines", 0), 0, 20, "task.lines")
        if section == "review":
            require(item["kind"] == "homework" and points == 0, "Review is ungraded homework only")
            review_seen = True
            num_review += 1
            require(num_review <= 2, "At most two review tasks")
            label = f"{'Повторение' if russian else 'Review'} {num_review}"
        else:
            require(not review_seen, "Put review at the end")
            require(section in total and points > 0, f"Unknown or unscored section: {section}")
            total[section] += points
            n += 1
            label = f"{n}. ({points} {'б.' if russian else 'pts'})"
        rules = '<div class="line"></div>' * lines
        blocks.append(f'<section class="task"><b>{esc(label)}</b><p>{esc(text)}</p>{rules}</section>')
    require(list(total.values()) == rubric["maxima"], f"Points by section must equal {dict(zip(rubric['sections'], rubric['maxima']))}")
    mode = (("Контрольная" if item["kind"] == "control" else "Домашнее задание") if russian
            else ("Control" if item["kind"] == "control" else "Homework"))
    score_text = f"{'Зачёт от' if russian else 'Pass'} {rubric['pass_total']} / {rubric['total']}"
    if rubric["per_topic"] is not None:
        score_text += (f" и не менее {rubric['per_topic']} по каждой теме." if russian
                       else f"; at least {rubric['per_topic']} per topic section.")
    subject = course.plan["subject"] + (f" [{course_id}]" if course_id else "")
    return f'''<!doctype html>
<html lang="{esc(course.plan['language'], quote=True)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} — {esc(code)} v{version:02d}</title>
<style>
@page {{size:A4; margin:15mm}}
* {{box-sizing:border-box}}
body {{font:11.5pt/1.45 Arial, sans-serif; color:#111; max-width:180mm; margin:15mm auto}}
h1 {{font-size:22pt;line-height:1.2;margin:7mm 0 3mm}}
.meta {{font-size:10pt; border-bottom:1px solid #666; padding-bottom:2mm}}
.task {{border-top:1px solid #999; padding:3mm 0; break-inside:avoid-page}}
p {{white-space:pre-wrap;overflow-wrap:anywhere;margin:2mm 0}}
.line {{height:8mm;border-bottom:1px solid #aaa}}
@media print {{body {{margin:0;max-width:none}}}}
</style>
</head><body>
<header class="meta">{mode} · {esc(code)} · v{version:02d}<br>{esc(subject)}</header>
<h1>{esc(title)}</h1><p>{esc(instructions)}</p>
<p>{esc(score_text)}<br>{esc(tools)}</p>
{"".join(blocks)}
</body></html>
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code")
    parser.add_argument("version", type=int)
    parser.add_argument("spec", type=Path)
    course_options(parser)
    args = parser.parse_args()
    store, course_id = select_store(args)
    course, _, _ = store.read()
    output = render(course, args.code, args.version, read_json(args.spec), course_id)
    directory = store.work / args.code
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"v{args.version:02d}.html"
    with path.open("x", encoding="utf-8") as file:
        file.write(output)
    print(path)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError) as exc:
        sys.exit(f"Error: {exc}")
