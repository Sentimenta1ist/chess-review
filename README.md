# chess-review

Game review for lichess PGNs in the style of chess.com Game Review: Stockfish evaluates every move, moves get quality badges (brilliant, great, best, excellent, good, book, inaccuracy, mistake, miss, blunder), each side gets an accuracy score (lichess formula) and ACPL, and the result is a single self-contained `report.html` with a board, eval bar, eval graph, move list, key moments and coach comments.

## Setup
```bash
brew install stockfish          # macOS;  Linux: apt-get install -y stockfish
pip install -r requirements.txt
```
The engine is taken from `$STOCKFISH`, then `stockfish` on PATH, then `/usr/games/stockfish`.

## Usage
```bash
python3 review.py analyze game.pgn out/<game> --depth 20   # engine pass -> out/<game>/analysis.json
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
