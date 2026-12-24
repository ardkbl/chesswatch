<p align="center"><img src="docs/icon.png" width="110" alt="Chesswatch icon"></p>
<h1 align="center">Chesswatch</h1>
<p align="center">Watches the chess board on your screen and shows you the best move.</p>

![A chess board with a blue arrow for the best move, next to the Chesswatch window](docs/overview.png)

Play against the computer as usual, for example in your browser. Chesswatch follows the game by
itself, draws the best move on the board and tells you who is winning.

> **Only for games against the computer and for analysis.** Please do not use it against other
> people. Chess sites forbid engine help there, even in casual games. Chesswatch never moves
> your mouse and never plays a move for you.

## Set it up

You need a PC with Windows 10 or 11. You only have to do this once.

**1. Install Python.** Go to [python.org/downloads](https://www.python.org/downloads/), click the
big download button, open the file and follow the steps. You can keep all the settings as they are.

**2. Get a chess engine.** This is the program that finds the moves. Stockfish is free and one of
the strongest: open [stockfishchess.org/download](https://stockfishchess.org/download/) and
download the **Windows (x86-64)** version. Right-click the downloaded file, choose
**Extract All**, and keep the folder somewhere you will find it again.

**3. Get Chesswatch.** At the top of this page, click the green **Code** button and then
**Download ZIP**. Right-click the file, choose **Extract All**, and put the folder where it can
stay, for example in Documents.

**4. Install it.** Open the folder and double-click **install.bat**. It downloads what it needs,
which takes a few minutes, puts a **Chesswatch** shortcut on your desktop and opens the app.
If Windows shows a warning because the file comes from the internet, click **More info** and then
**Run anyway**.

**5. Choose the engine.** In the app, click **Choose…** next to "Chess engine". Open the Stockfish
folder from step 2 and pick the file that ends in `.exe`.

<img src="docs/first-start.png" width="330" alt="The app on its first start, with the Choose button in the settings">

**6. Show it your board.** Start a new game against the computer, so that all pieces are in their
starting places, and click **Calibrate**. Drag a rectangle over the board. It does not have to be
exact. Say which side is at the bottom and click **Save**.

![Selecting the board: a green frame snaps to the edges of the board](docs/calibrate.png)

That's it, Chesswatch is now watching your game.

## Play

Open Chesswatch from your desktop, bring your game to the screen and click **Start**. When it is
your turn, an arrow shows the best move. Click right through it, it is never in the way.

Keep the Chesswatch window and other windows off the board, and leave the board where it is. If you
scroll the page, scroll back. If you change the zoom, the size of the window or the look of the
pieces, start a new game and click **Recalibrate**.

## What else it can do

### Three best moves and a copy of the board

**Top 3 moves** lists the best three moves and how the game could go on. **Board copy** opens your
board at the side with all three as arrows. Your real board only ever shows one move.

![The window with the three best moves and a copy of the board](docs/board-copy.png)

### Practise saving a bad position

Lower the **Accuracy** and an orange arrow shows a weaker move on purpose. Play a few of them, then
switch off **Show moves** and try to save the game on your own. The bar shows how you are doing.
Go back to 100% whenever you want the best moves again.

![At 50% accuracy an orange arrow shows a mistake](docs/accuracy.png)

A good start is 70% for three moves. At 30% or less, the game is usually lost after three moves.

### Three looks

Warm, Christmas and Simple. You can change them in the settings.

![The three themes side by side](docs/themes.png)

### All the buttons

| Button | What it does |
|---|---|
| **Flip board** | Use it if the app thinks the wrong side is at the bottom |
| **Resync** | If the app has lost track of the game, it continues from the board as it is now |
| **Last screenshot** | Shows what the app last saw |
| **Copy FEN** | Copies the position, so that you can paste it into other chess programs |
| **Show moves for** | Whose moves you see: yours, White's, Black's or both |
| **Think time** | More time finds better moves but shows them later |
| **Desktop shortcut** | Creates the shortcut again if you have deleted it or moved the folder |

A **+** in front of the evaluation means White is better, a **-** means Black is better. **M2** means
that White can force checkmate in 2 moves.

## If something does not work

| What you see | What to do |
|---|---|
| "Python 3.11 or newer was not found" | Do step 1, then double-click **install.bat** again |
| "Please unzip the whole folder first" | Right-click the ZIP file, choose **Extract All**, and use the new folder |
| The app does not open any more | Did you move the folder? Double-click **install.bat** in it again |
| "The board is not visible at its saved place" | Uncover the board or scroll back. If that does not help, start a new game and click **Recalibrate** |
| "Out of sync" | Wait a moment. If it stays, click **Resync** |
| The arrow is missing in your own screenshots | That is normal. It is hidden there so that the app does not see its own arrow |

To remove Chesswatch, delete its folder and the shortcut on your desktop.

---

Developed with [Claude Code](https://claude.com/claude-code). Chesswatch is free software under the
[GNU General Public License, version 3](LICENSE). It is not connected to Stockfish or any chess
site. The chess pieces in the pictures are by Colin M.L. Burnett.
