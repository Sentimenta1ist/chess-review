# chess-review

Game review for lichess PGNs in the style of chess.com Game Review: Stockfish evaluates every move, moves get quality badges (brilliant, great, best, excellent, good, book, inaccuracy, mistake, miss, blunder), each side gets an accuracy score (lichess formula) and ACPL, and the result is a single self-contained `report.html` with a chess.com-style report: a game overview (coach verdict, accuracy, move-quality counts, key moments, summary) and a move-by-move review (coach bubble, best line, jump between key moments) beside a lichess "metal" board with "merida" pieces.

## Setup
```bash
brew install stockfish          # macOS;  Linux: apt-get install -y stockfish
pip install -r requirements.txt
```
The engine is taken from `$STOCKFISH`, then `stockfish` on PATH, then `/usr/games/stockfish`.

## Usage
```bash
python3 review.py analyze <game.pgn or lichess URL> out/<game>   # engine pass -> out/<game>/analysis.json
# write out/<game>/notes.json (optional, see below)
python3 review.py build out/<game>                          # -> out/<game>/report.html
python3 review.py reclass out/<game>                        # re-run classification without the engine
```

## notes.json
All fields optional.
```json
{
  "me": "lichess-username",          
  "title": "One-line verdict",
  "intro": "Shown before move 1",
  "comments": {"17": "Comment on ply 17 (white move n = 2n-1, black = 2n)"},
  "moments": [{"ply": 17, "title": "short", "text": "one line"}],
  "summary": ["paragraph", "paragraph"],
  "lessons": ["what to train"]
}
```
`me` flips the board to that player's side and marks them as "(ты)".

## Classification
Loss is measured in win probability (lichess curve), per move:
- `book` — up to the last move carrying the ECO comment in the lichess PGN, if loss < 3
- `best` — engine move or loss < 0.3; `excellent` < 2; `good` < 5; `inaccuracy` < 10; `mistake` < 20; `blunder` ≥ 20
- `great` — engine move, second-best line at least 20 points worse, not a recapture, position not already decided (or punishing the opponent's mistake)
- `brilliant` — engine-level move that leaves a piece (≥ minor) en prise, still ≥ 50% after
- `miss` — the opponent just made a mistake/blunder, the mover was ≥ 60% and lost ≥ 5
- allowing a mate in ≤ 5 from a non-lost position is always a `blunder`; missed mates in ≤ 3 are tagged

## In-browser app
`app/` is a single-page version that needs no server: paste a PGN, Stockfish 10 (asm.js, from jsdelivr) analyses every position in a Web Worker, the same classification runs in JS, and on claude.ai the page asks Claude (`sample` capability) to write the Russian coach notes and answer questions about any move. Past reviews are kept in the browser's localStorage.
```bash
python3 app/build_app.py [examples/fried-liver]   # -> app/index.html (pieces + example game embedded)
```
Published as a claude.ai artifact; republish `app/index.html` after changes and keep `capabilities: {sample: {}}` declared.

## claude.ai skill
`skill/` packages the review as a skill for claude.ai, no Claude Code or installs needed: Stockfish.js (WASM, run by node) and python-chess are bundled.
```bash
python3 skill/build_skill.py    # -> out/chess-review.zip, upload it to claude.ai
```
In a Linux container without network a 37-move game takes ~16 s on 1 core, ~10 s on 2, ~6 s on 4. `--budget` caps the deep pass, `REVIEW_CORES` overrides the detected core count.

## Credits
Pieces: lichess "merida" set by Armando Hernandez Marroquin, GPLv2+. Board texture: lichess "metal" board by the lila authors, AGPLv3+ (github.com/lichess-org/lila, COPYING.md). Both live in `assets/` and are embedded into `report.html`.

## Engine passes
Every position is searched at `--quick` depth (10) first; positions where the game is not decided yet (|eval| ≤ 5 pawns, no mate) or where the win chance swings by ≥ 10 points against a neighbour are searched again at `--depth` (16). Positions are independent, so a pool of Stockfish processes with 2 threads each (cores / 2 of them) works through them in parallel: a 54-move game takes ~5 s on a 14-core Mac. Marked moves inside already decided positions are left out of the printed summary, and a side that is already lost does not get a "blunder" for allowing mate.
