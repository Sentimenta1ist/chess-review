#!/usr/bin/env python3
"""Build the in-browser app: app/app_template.html -> app/index.html.

  python3 app/build_app.py [EXAMPLE_GAME_DIR]

EXAMPLE_GAME_DIR holds analysis.json (+ notes.json) produced by review.py; it is shown
before the first game is pasted. Default: examples/fried-liver.
"""
import json, os, sys
import chess.svg

here = os.path.dirname(os.path.abspath(__file__))
ex_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "..", "examples", "fried-liver")
data = json.load(open(os.path.join(ex_dir, "analysis.json"), encoding="utf-8"))
notes_p = os.path.join(ex_dir, "notes.json")
notes = json.load(open(notes_p, encoding="utf-8")) if os.path.exists(notes_p) else {}
js = lambda o: json.dumps(o, ensure_ascii=False).replace("<", "\\u003c")
tpl = open(os.path.join(here, "app_template.html"), encoding="utf-8").read()
html = tpl.replace("__PIECES__", js(dict(chess.svg.PIECES))).replace("__EXAMPLE__", js({"data": data, "notes": notes}))
out = os.path.join(here, "index.html")
open(out, "w", encoding="utf-8").write(html)
print(out, f"{len(html) // 1024} KB")
