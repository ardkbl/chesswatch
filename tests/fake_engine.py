"""A small UCI engine for tests. It plays the first legal move.

Modes: normal, silent (never answers), plain (cannot rate several moves),
slow (thinks until told to stop), crash (exits on every search),
deepen (one level deeper every 10 ms),
crash-once FILE (exits on the first search only, and remembers that in FILE).
"""
import sys
import threading
import time
from pathlib import Path

import chess

mode = sys.argv[1]
lines = 1           # the MultiPV option
log = Path(sys.argv[2]) if len(sys.argv) > 2 else None
board, stopped, search = chess.Board(), threading.Event(), None


def think(seconds):
    if mode == "deepen":
        moves = list(board.legal_moves)
        end, depth = time.monotonic() + seconds, 0
        while time.monotonic() < end and not stopped.is_set():
            depth += 1
            for i in range(lines):
                print(f"info depth {depth} multipv {i + 1} score cp {depth - 50 * i} "
                      f"pv {moves[(depth + i) % len(moves)]}", flush=True)
            time.sleep(0.01)
        print("bestmove", moves[depth % len(moves)], flush=True)
        return
    if lines > 1:       # every move is half a pawn worse than the one before
        for i, move in enumerate(list(board.legal_moves)[:lines]):
            print(f"info depth 1 multipv {i + 1} score cp {25 - 50 * i} pv {move}", flush=True)
    else:
        print("info depth 1 score cp 25", flush=True)
    if mode == "slow":
        stopped.wait()
    else:
        time.sleep(0.02)
    print("bestmove", next(iter(board.legal_moves)), flush=True)


for line in sys.stdin:
    words = line.split()
    if mode == "silent" and words[0] != "quit":
        continue
    if line.startswith("uci\n"):
        print("id name Fake Engine 1.0")
        if mode != "plain":
            print("option name MultiPV type spin default 1 min 1 max 256")
        print("option name Threads type spin default 1 min 1 max 4\nuciok", flush=True)
    elif words[0] == "setoption" and words[2] == "MultiPV":
        lines = int(words[4])
    elif words[0] == "isready":
        print("readyok", flush=True)
    elif words[0] == "position":
        i = words.index("moves") if "moves" in words else len(words)
        board = chess.Board() if words[1] == "startpos" else chess.Board(" ".join(words[2:i]))
        for move in words[i + 1:]:
            board.push_uci(move)
    elif words[0] == "go":
        if mode == "crash" or (mode == "crash-once" and not log.exists()):
            if log:
                log.write_text("crashed")
            sys.exit(3)
        if search:
            search.join()
        stopped.clear()
        search = threading.Thread(target=think, args=(int(words[2]) / 1000,), daemon=True)
        search.start()
    elif words[0] == "stop":
        stopped.set()
    elif words[0] == "quit":
        break
