#!/usr/bin/env python3
"""Chess game review: Stockfish analysis -> analysis.json -> self-contained report.html.

  review.py analyze GAME.pgn OUT_DIR [--depth 20]
  review.py build OUT_DIR            (uses OUT_DIR/analysis.json + optional OUT_DIR/notes.json)
"""
import argparse, shutil, json, math, os, re, statistics, sys
import base64, threading
from concurrent.futures import ThreadPoolExecutor, as_completed
import chess, chess.engine, chess.pgn, chess.svg

HERE = os.path.dirname(os.path.abspath(__file__))
WASM = os.path.join(HERE, "engine", "stockfish-19-lite-single.js")  # only in the packaged skill (skill/build_skill.py)


def find_engine():
    """(command, is_wasm): native Stockfish if there is one, else the bundled WASM build run by node."""
    native = os.environ.get("STOCKFISH") or shutil.which("stockfish")
    if not native and os.path.exists("/usr/games/stockfish"):
        native = "/usr/games/stockfish"
    if native:
        return native, False
    if os.path.exists(WASM) and shutil.which("node"):
        return [shutil.which("node"), WASM], True
    sys.exit("No engine: install stockfish (brew / apt-get install -y stockfish) or node for the bundled WASM build")


def cores():
    """CPUs this process may really use: containers often report the host's count."""
    if os.environ.get("REVIEW_CORES"):
        return int(os.environ["REVIEW_CORES"])
    n = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
    try:
        quota, period = open("/sys/fs/cgroup/cpu.max").read().split()
        if quota != "max":
            n = min(n, max(1, round(int(quota) / int(period))))
    except (OSError, ValueError):
        pass
    return max(1, n)


VAL = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}


def winp(cp):
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


def move_acc(loss):
    return max(0.0, min(100.0, 103.1668 * math.exp(-0.04354 * loss) - 3.1669))


def score(s):
    w = s.white()
    return {"cp": w.score(mate_score=10000), "mate": w.mate()}


def npm(board):  # non-pawn material, both sides
    return sum(VAL[p.piece_type] for p in board.piece_map().values() if p.piece_type not in (chess.PAWN, chess.KING))


def is_sacrifice(board_before, move, board_after):
    """Moved piece (>=3) left en prise: attacked by a cheaper piece, or attacked and undefended."""
    piece = board_after.piece_at(move.to_square)
    if not piece or piece.piece_type in (chess.KING, chess.PAWN) or move.promotion:
        return False
    v = VAL[piece.piece_type]
    captured = board_before.piece_at(move.to_square)
    gain = VAL[captured.piece_type] if captured else 0
    if gain >= v:
        return False
    attackers = board_after.attackers(not piece.color, move.to_square)
    if not attackers:
        return False
    cheapest = min(VAL[board_after.piece_at(s).piece_type] or 99 for s in attackers)
    defended = bool(board_after.attackers(piece.color, move.to_square))
    return cheapest < v or not defended


DECIDED_CP = 500   # |eval| above this (or a mate score) = the game is decided, a quick depth is enough
SWING = 10         # win-% change between neighbouring positions that counts as a turning point


def decided(sc):
    return sc["mate"] is not None or abs(sc["cp"]) > DECIDED_CP


def analyze(pgn_path, out_dir, depth, quick=10, budget=25):
    """Two passes: every position at `quick` depth, then `depth` only where it matters
    (the game is not decided yet, or the eval swings around this position).
    `budget`: rough cap in seconds for the deep pass, shared between its positions."""
    m = re.match(r"(?:https?://)?(?:www\.)?lichess\.org/(?:game/(?:export/)?)?([A-Za-z0-9]{8})", pgn_path)
    if m and not os.path.exists(pgn_path):
        import urllib.request
        req = urllib.request.Request(f"https://lichess.org/game/export/{m.group(1)}?clocks=true&evals=false&literate=false",
                                     headers={"Accept": "application/x-chess-pgn", "User-Agent": "chess-review"})
        try:
            pgn_text = urllib.request.urlopen(req, timeout=15).read().decode("utf-8")
        except OSError as e:
            sys.exit(f"NO_NETWORK: lichess.org is not reachable from here ({e}). Pass the PGN as a file instead.")
        os.makedirs(out_dir, exist_ok=True)
        pgn_path = os.path.join(out_dir, "game.pgn")
        open(pgn_path, "w", encoding="utf-8").write(pgn_text)
    game = chess.pgn.read_game(open(pgn_path, encoding="utf-8-sig"))
    nodes = list(game.mainline()) if game else []
    if not nodes:
        sys.exit("BAD_PGN: no moves found in the PGN")
    h = game.headers
    boards = [game.board()]
    for node in nodes:
        b = boards[-1].copy()
        b.push(node.move)
        boards.append(b)
    infos, used = [None] * len(boards), [0] * len(boards)

    # positions are independent: a pool of small engines (2 threads each) beats one engine on all cores
    # at these short depths, where search threads mostly get in each other's way
    cmd, wasm = find_engine()
    n_cores = cores()
    threads = 1 if wasm or n_cores < 4 else 2
    workers = max(1, n_cores // threads)
    local = threading.local()
    engines = []
    lock = threading.Lock()

    def engine():
        if not hasattr(local, "eng"):
            e = chess.engine.SimpleEngine.popen_uci(cmd)
            e.configure({"Hash": 32} if wasm else {"Threads": threads, "Hash": 128})
            local.eng = e
            with lock:
                engines.append(e)
        return local.eng

    def run(k, d, limit=4):
        if boards[k].is_game_over():
            return
        infos[k] = engine().analyse(boards[k], chess.engine.Limit(depth=d, time=limit), multipv=2)
        used[k] = d

    def run_all(ks, d, label, limit=4):
        done = 0
        with ThreadPoolExecutor(workers) as pool:
            for _ in as_completed([pool.submit(run, k, d, limit) for k in ks]):
                done += 1
                print(f"\r{label} {done}/{len(ks)}   ", end="", file=sys.stderr, flush=True)

    run_all(range(len(boards)), quick, "quick")
    sc = [score(i[0]["score"]) if i else None for i in infos]
    wpw = [winp(x["cp"]) if x else None for x in sc]
    deep = []
    for k in range(len(boards)):
        if not infos[k]:
            continue
        swing = any(0 <= j < len(boards) and wpw[j] is not None and abs(wpw[j] - wpw[k]) >= SWING for j in (k - 1, k + 1))
        if not decided(sc[k]) or swing:
            deep.append(k)
    run_all(deep, depth, "deep", max(0.2, min(4, budget * workers / max(1, len(deep)))))
    for e in engines:
        e.quit()

    board = game.board()
    book_end = 0
    plies = []
    prev_clock = {True: None, False: None}
    for i, node in enumerate(nodes, start=1):
        mv, turn = node.move, board.turn
        info = infos[i - 1]
        if re.search(r"\b[A-E]\d\d\b", " ".join(getattr(node, "comments", None) or [getattr(node, "comment", "")])):
            book_end = i
        top = info[0]
        best = top["pv"][0]
        pv_moves = top["pv"][:8]
        tmp = board.copy()
        pv = []
        for m in pv_moves:
            pv.append({"san": tmp.san(m), "uci": m.uci()})
            tmp.push(m)
            pv[-1]["fen"] = tmp.fen()
        second = score(info[1]["score"]) if len(info) > 1 else None
        legal = board.legal_moves.count()
        before_board = board.copy()
        rec = {
            "ply": i, "white": turn, "san": board.san(mv), "uci": mv.uci(),
            "fen_before": board.fen(), "best_san": board.san(best), "best_uci": best.uci(),
            "pv": pv, "before": score(top["score"]), "second": second, "legal": legal, "depth": used[i - 1],
        }
        board.push(mv)
        rec["fen"] = board.fen()
        rec["check"] = board.is_check()
        rec["capture"] = before_board.is_capture(mv)
        rec["mate_now"] = board.is_checkmate()
        rec["recapture"] = bool(rec["capture"] and before_board.move_stack and before_board.peek().to_square == mv.to_square)
        if board.is_game_over():
            rec["after"] = {"cp": 10000 if board.is_checkmate() and turn else (-10000 if board.is_checkmate() else 0), "mate": None}
        else:
            rec["after"] = score(infos[i][0]["score"])
        rec["sac"] = is_sacrifice(before_board, mv, board)
        rec["npm"] = npm(board)
        clk = node.clock()
        rec["clock"] = clk
        rec["spent"] = None
        if clk is not None and prev_clock[turn] is not None:
            inc = 0
            m = re.match(r"\d+\+(\d+)", h.get("TimeControl", ""))
            if m:
                inc = int(m.group(1))
            rec["spent"] = round(max(0, prev_clock[turn] + inc - clk), 1)
        prev_clock[turn] = clk
        plies.append(rec)
    print(file=sys.stderr)

    classify(plies, book_end)
    summary = summarize(plies)
    data = {
        "headers": dict(h), "book_end": book_end, "depth": f"{quick}/{depth}", "deep_positions": len(deep),
        "engine": "Stockfish", "start_fen": game.board().fen(), "plies": plies, "summary": summary,
    }
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "analysis.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print_summary(data)


def classify(plies, book_end):
    prev = None
    for r in plies:
        s = 1 if r["white"] else -1
        wb, wa = winp(s * r["before"]["cp"]), winp(s * r["after"]["cp"])
        loss = max(0.0, wb - wa)
        r["win_before"], r["win_after"], r["loss"] = round(wb, 1), round(wa, 1), round(loss, 2)
        r["acc"] = round(move_acc(loss), 1)
        r["cpl"] = max(0, min(1000, s * (r["before"]["cp"] - r["after"]["cp"])))
        played_best = r["uci"] == r["best_uci"]
        tags = []
        if r["ply"] <= book_end and loss < 3:
            c = "book"
        elif r["legal"] == 1:
            c = "forced"
        elif played_best or loss < 0.3:
            c = "best"
        elif loss < 2:
            c = "excellent"
        elif loss < 5:
            c = "good"
        elif loss < 10:
            c = "inaccuracy"
        elif loss < 20:
            c = "mistake"
        else:
            c = "blunder"
        if c == "best":
            gap = wb - winp(s * r["second"]["cp"]) if r["second"] else 0
            if r["sac"] and wa >= 50 and wb < 97 and loss < 2:
                c = "brilliant"
            elif gap >= 20 and not r.get("recapture") and (25 < wb < 90 or (prev and prev["cls"] in ("mistake", "blunder") and wb < 99.5)):
                c = "great"
        # chance given by opponent and not taken
        if prev and prev["cls"] in ("mistake", "blunder") and c in ("inaccuracy", "mistake", "blunder") and wb >= 60:
            c = "miss"
        bm, am = r["before"]["mate"], r["after"]["mate"]
        if not r.get("mate_now") and bm is not None and s * bm > 0 and abs(bm) <= 3:
            if am is None or s * am <= 0 or abs(am) > abs(bm):
                tags.append(f"missed_mate_{abs(bm)}")
        mated_before = bm is not None and s * bm < 0
        # an already lost side (mated or under 5% before the move) does not "blunder" into mate
        if am is not None and s * am < 0 and not mated_before and wb >= 5 and abs(am) <= 5:
            tags.append(f"allows_mate_{abs(am)}")
            if c not in ("forced",):
                c = "blunder"
        r["cls"], r["tags"] = c, tags
        prev = r


def phase_of(r, book_end):
    if r["ply"] <= max(book_end, 16) and r["ply"] <= 24:
        return "opening"
    if r["npm"] <= 26:
        return "endgame"
    return "middlegame"


def summarize(plies):
    book_end = 0
    for r in plies:
        if r["cls"] == "book":
            book_end = r["ply"]
    wl = [winp(plies[0]["before"]["cp"])] + [winp(r["after"]["cp"]) for r in plies]
    n = len(plies)
    w = max(2, min(8, n // 10))
    vols = []
    for i in range(n):
        win = wl[max(0, i - w + 1): max(0, i - w + 1) + w + 1] if i < w else wl[i - w + 1: i + 2]
        vols.append(max(0.5, min(12.0, statistics.pstdev(win))))
    out = {}
    for side in (True, False):
        idx = [i for i, r in enumerate(plies) if r["white"] == side]
        acc = [plies[i]["acc"] for i in idx]
        ws = [vols[i] for i in idx]
        if not acc:
            continue
        wm = sum(a * b for a, b in zip(acc, ws)) / sum(ws)
        hm = statistics.harmonic_mean([max(a, 1) for a in acc])
        counts = {}
        for i in idx:
            counts[plies[i]["cls"]] = counts.get(plies[i]["cls"], 0) + 1
        phases = {}
        for i in idx:
            ph = phase_of(plies[i], book_end)
            plies[i]["phase"] = ph
            phases.setdefault(ph, []).append(plies[i]["acc"])
        # accuracy while the game was still undecided (|eval| < 5 before move)
        live = [plies[i]["acc"] for i in idx if abs(plies[i]["before"]["cp"]) < 500]
        out["white" if side else "black"] = {
            "accuracy": round((wm + hm) / 2, 1),
            "accuracy_live": round(statistics.mean(live), 1) if live else None,
            "acpl": round(statistics.mean([plies[i]["cpl"] for i in idx])),
            "counts": counts,
            "phases": {k: round(statistics.mean(v), 1) for k, v in phases.items()},
            "think": round(sum(plies[i]["spent"] or 0 for i in idx)),
        }
    return out


def print_summary(data):
    s, h, plies = data["summary"], data["headers"], data["plies"]
    print(" | ".join(f"{k}: {h[k]}" for k in ("White", "WhiteElo", "Black", "BlackElo", "Result", "Termination", "TimeControl", "Opening", "Date") if h.get(k)))
    print(f'last ply {len(plies)}: {plies[-1]["san"]}{" (mate)" if plies[-1].get("mate_now") else ""}, eval {plies[-1]["after"]["cp"]/100:+.2f}')
    for side in ("white", "black"):
        print(side, s[side])
    skipped = 0
    for r in data["plies"]:
        if r["cls"] in ("brilliant", "great", "miss", "inaccuracy", "mistake", "blunder") or r["tags"]:
            # both before and after decided for the same side: nothing to learn, leave it out
            if decided(r["before"]) and decided(r["after"]) and (r["before"]["cp"] > 0) == (r["after"]["cp"] > 0):
                skipped += 1
                continue
            mn = (r["ply"] + 1) // 2
            dots = "." if r["white"] else "..."
            # the engine's answer to the move that was played: shows what is wrong with it
            nxt = plies[r["ply"]]["pv"][:4] if r["ply"] < len(plies) and r["uci"] != r["best_uci"] else []
            reply = " | reply " + " ".join(p["san"] for p in nxt) if nxt else ""
            spent = f' | {r["spent"]:.0f}s' if r.get("spent") is not None else ""
            print(f'[ply {r["ply"]}] {mn}{dots}{r["san"]:7} {r["cls"]:10} {r["before"]["cp"]/100:+.2f}->{r["after"]["cp"]/100:+.2f} '
                  f'best {r["best_san"]:6} {" ".join(p["san"] for p in r["pv"][:5])}{reply}{spent} {" ".join(r["tags"])}')
    if skipped:
        print(f"({skipped} marked moves in already decided positions left out)")
    if "deep_positions" in data:
        print(f'depth {data["depth"]}, deep positions: {data["deep_positions"]}')


def reclass(out_dir):
    p = os.path.join(out_dir, "analysis.json")
    data = json.load(open(p, encoding="utf-8"))
    board = chess.Board(data["start_fen"])
    for r in data["plies"]:
        mv = chess.Move.from_uci(r["uci"])
        r["recapture"] = bool(board.is_capture(mv) and board.move_stack and board.peek().to_square == mv.to_square)
        board.push(mv)
        r["mate_now"] = board.is_checkmate()
    classify(data["plies"], data["book_end"])
    data["summary"] = summarize(data["plies"])
    json.dump(data, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    print_summary(data)


def build(out_dir):
    data = json.load(open(os.path.join(out_dir, "analysis.json"), encoding="utf-8"))
    notes_path = os.path.join(out_dir, "notes.json")
    notes = json.load(open(notes_path, encoding="utf-8")) if os.path.exists(notes_path) else {}
    tpl = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "template.html"), encoding="utf-8").read()
    here = os.path.dirname(os.path.abspath(__file__))
    # lichess "merida" pieces and "metal" board (see README, Credits), embedded as data URIs
    pieces = {}
    for k in "KQRBNPkqrbnp":
        svg = open(os.path.join(here, "assets", "merida", ("w" if k.isupper() else "b") + k.upper() + ".svg"), "rb").read()
        pieces[k] = "data:image/svg+xml;base64," + base64.b64encode(svg).decode()
    board = "data:image/jpeg;base64," + base64.b64encode(open(os.path.join(here, "assets", "board", "metal.jpg"), "rb").read()).decode()
    h = data["headers"]
    title = f'{h.get("White","?")} — {h.get("Black","?")}, {h.get("Date","").replace(".", "-")}'
    payload = json.dumps({"data": data, "notes": notes, "pieces": pieces, "board": board}, ensure_ascii=False).replace("</", "<\\/")
    html = tpl.replace("__TITLE__", title.replace("&", "&amp;").replace("<", "&lt;")).replace("__PAYLOAD__", payload)
    path = os.path.join(out_dir, "report.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    print(path, f"{len(html)//1024} KB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze"); a.add_argument("pgn"); a.add_argument("out"); a.add_argument("--depth", type=int, default=16); a.add_argument("--quick", type=int, default=10); a.add_argument("--budget", type=float, default=25)
    b = sub.add_parser("build"); b.add_argument("out")
    c = sub.add_parser("reclass"); c.add_argument("out")
    args = ap.parse_args()
    if args.cmd == "analyze":
        analyze(args.pgn, args.out, args.depth, args.quick, args.budget)
    elif args.cmd == "reclass":
        reclass(args.out)
    else:
        build(args.out)
