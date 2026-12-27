#!/usr/bin/env python3
"""Package the review as a claude.ai skill: out/chess-review.zip (engine, python-chess and assets inside).

Downloads the pinned Stockfish.js and python-chess once into out/cache/.
"""
import io, json, os, shutil, tarfile, urllib.request, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "out")
CACHE = os.path.join(OUT, "cache")
PKG = os.path.join(OUT, "chess-review")
SF, CHESS = "19.0.2", "1.11.2"


def fetch(url, name):
    path = os.path.join(CACHE, name)
    if not os.path.exists(path):
        data = urllib.request.urlopen(url, timeout=300).read()
        with open(path, "wb") as f:
            f.write(data)
    return path


def put(rel, data):
    path = os.path.join(PKG, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


os.makedirs(CACHE, exist_ok=True)
shutil.rmtree(PKG, ignore_errors=True)

sf = tarfile.open(fetch(f"https://registry.npmjs.org/stockfish/-/stockfish-{SF}.tgz", f"stockfish-{SF}.tgz"))
for src in ("bin/stockfish-19-lite-single.js", "bin/stockfish-19-lite-single.wasm", "Copying.txt"):
    put("scripts/engine/" + os.path.basename(src), sf.extractfile("package/" + src).read())

meta = json.load(urllib.request.urlopen(f"https://pypi.org/pypi/chess/{CHESS}/json", timeout=60))
sdist = next(u["url"] for u in meta["urls"] if u["packagetype"] == "sdist")
pc = tarfile.open(fetch(sdist, f"chess-{CHESS}.tar.gz"))
for m in pc.getmembers():
    parts = m.name.split("/")
    if m.isfile() and len(parts) == 3 and parts[1] == "chess" and parts[2].endswith(".py"):
        put("scripts/chess/" + parts[2], pc.extractfile(m).read())

for f in ("SKILL.md", "NOTICE.md"):
    put(f, open(os.path.join(HERE, f), "rb").read())
for f in ("review.py", "template.html"):
    put("scripts/" + f, open(os.path.join(ROOT, f), "rb").read())
shutil.copytree(os.path.join(ROOT, "assets"), os.path.join(PKG, "scripts", "assets"))

zpath = os.path.join(OUT, "chess-review.zip")
with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
    for d, _, files in sorted(os.walk(PKG)):
        for f in sorted(files):
            if not f.startswith("."):
                p = os.path.join(d, f)
                z.write(p, os.path.relpath(p, OUT))
print(zpath, f"{os.path.getsize(zpath) // 1024} KB")
