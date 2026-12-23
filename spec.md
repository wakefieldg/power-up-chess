# Power-Up Chess — Specification and Repo Notes

## 1. Basis

Power-Up Chess is a **standalone game** whose rules engine started as a fork of
**python-chess** (upstream: `niklasf/python-chess`, author Niklas Fiekas) at
version **2.0.0** (`powerup_chess.__version__ = "2.0.0"`, last upstream commit
`0ae24c07`). It is not a chess variant host: stock chess and the other
variants are not supported.

The rules package was renamed from `chess` to **`powerup_chess`**
(distribution name `powerup-chess`), so it can never be confused with, or
shadowed by, an installed python-chess. Import it as
`import powerup_chess` (inside the package and in tests the idiom
`import powerup_chess as chess` keeps the inherited code readable).

What remains of the library:

- `powerup_chess/__init__.py` — the rules: board, move generation, legality,
  FEN/SAN/UCI. All power-ups live here.
- `powerup_chess/pgn.py` — PGN reading/writing (uses `Board`; only power-up chess and
  Chess960 `Variant` tags are accepted, anything else is a parse error).
- `powerup_chess/svg.py` — board rendering.
- `powerup_chess/engine.py` — the UCI/XBoard protocol client. Kept deliberately,
  untouched, as the starting point for a future local engine. It still speaks
  stock chess (no power-up awareness), and still reads the `uci_variant` /
  `xboard_variant` class attributes of `Board`.
- `minimal_web_gui.py` — a minimal playable GUI (section 2.7).
- `tests/` (unit tests), `data/` (their PGN/CSV fixtures), `fuzz/` (atheris
  fuzzers for the FEN/EPD/PGN/packed/engine parsers), `examples/` (two small
  demos: `xray_attacks.py`, `chess960_pos_list.py`), packaging.

Removed (they only made sense for stock chess or for variants; recoverable
from git history, under the old `chess/` name): `syzygy.py`, `gaviota.py`, `chesstb.py`,
`polyglot.py`, `variant.py`, their tests, docs and `data/`
files (tablebases, opening books, suicide EPDs, variant PGNs), and the
variant hooks in `Board` (`is_variant_end/loss/win/draw`, `STATUS_VARIANT`,
`Termination.VARIANT_*`).

Also removed later, as stock-chess or upstream-only material: the Sphinx
documentation (`docs/`, `.readthedocs.yml`), `python-chess-stub/`, the
stock and variant perft suites and `examples/perft/perft.py`,
`examples/bratko_kopec/` (needs a stock UCI engine), `examples/push_san.py`
(the Immortal Game is illegal under power-up rules), and the unused
endgame EPDs and PGN fixtures in `data/`.

Packed setup (`Board.pack()` / `from_packed()`) is still the stock Lichess
format: it does not encode the power-up state (`blast_used`, `rook_teleport`),
so it is lossy for power-up positions. It still carries the upstream
`packed_variants` plumbing.

The point of the game is "power-up chess": a small set of non-standard powers
on top of the standard `Board` class. They are **always on**; `Board()` plays
power-up chess by default.

Run tests with:

```
PYTHONPATH=. python3 -m unittest discover tests
```

Current state: everything passes except 2 Stockfish-dependent engine tests
(`test_sf_analysis`, `test_sf_multipv`, "engine event loop dead"; they failed
before the cleanup too, are unrelated to the rules, and the engine test module
can occasionally hang when Stockfish does). The power-up behaviours have
their own files: `tests/test_blast.py`, `tests/test_teleport.py`,
`tests/test_queen_knight.py`, `tests/test_knight_jump.py`. The inherited tests in `test_core.py` and
`test_pgn.py` have been adapted to the new rules (see section 5).

## 1a. Repository layout and dependency rule

The repo is one project with separate layers. Each layer is a top-level
directory (a Python package where it is Python):

| Layer | Directory | What it is |
|---|---|---|
| Rules | `powerup_chess/` | The reference rules (board, move generation, FEN/SAN/UCI, PGN, SVG). Pure Python, stdlib only. |
| Engine | `engine/` | The C port of the rules and of the bot search (`libpup.so`, `pupc`), the ctypes wrapper `engine/pup.py`, endgame tables. |
| Bots | `bots/` | The players (`make_bot`, `Searcher`, `evaluate`, `is_pending`). Uses the C engine for power-up boards. |
| Analysis | `analysis/` | Research scripts and reports (perft, stats, openings), power-up vs stock python-chess. |
| GUIs / server / web | `minimal_web_gui.py`, `server/`, `web/` | Anything a player interacts with. `server/` is the multi-game web server for named users sharing a password (`python3 -m server`, see `server/README.md`); `web/` holds its pages. |

**Dependency rule: imports point one way only.**

```
powerup_chess  <-  engine  <-  bots  <-  analysis
                                     <-  GUIs / server / web
```

- A layer may import the layers to its left, never one to its right.
  `analysis` and the GUIs are sibling branches: neither imports the other.
  Something both need (as `is_pending` was) moves down into `bots/` or
  `powerup_chess/`.
- Only `analysis/` may import stock python-chess (`chess`), the fork-point
  snapshot extracted into `analysis/_stock/`.
- Test and verification scripts live with the highest layer they exercise
  and follow the same rule. For example, the C-vs-Python *search* check
  needs the bots' reference `Searcher`, so it is `bots/tests/verify_search.py`,
  not an engine test. `engine/tests/verify_movegen.py` checks only the rules.
- Across the boundaries, positions travel as extended FEN (`bu=`/`rt=`/`kj=`)
  and moves as UCI strings (`engine/pup.py` already works this way). Future
  clients (WASM build, web server, browser) should use the same interface.
- `tests/test_layering.py` enforces the rule by parsing every Python file's
  imports. It runs with the normal test suite, so a violation fails the
  build. Adding a layer (e.g. `server/`) means adding it there.

Run scripts from the repo root with `PYTHONPATH=.` (or let the script insert
the repo root itself, as the verification scripts and `analysis/common.py` do)
so that `powerup_chess`, `engine` and `bots` all import as top-level packages.

## 2. Power-up rules

All three modifications live in `Board` / `BaseBoard` in `powerup_chess/__init__.py`.

### 2.1 Backward pawn captures

**Basis:** upstream pawns capture only diagonally *forward*
(`BB_PAWN_ATTACKS[color]`, `_step_attacks` with `[-7, -9]` white and `[7, 9]`
black).

**Change:** pawns capture diagonally forward *and backward*. A pawn's capture
attack set is now symmetric for both colors:
- new bitboard table `BB_PAWN_CAPTURES[square] = _step_attacks(sq, [-7, -9, 7, 9])`
  (`powerup_chess/__init__.py:754`);
- `BaseBoard.attacks_mask()` for pawns returns `BB_PAWN_CAPTURES[square]`
  instead of `BB_PAWN_ATTACKS[color][square]`;
- `BaseBoard.attackers_mask()` uses `BB_PAWN_CAPTURES[square]` instead of
  `BB_PAWN_ATTACKS[not color][square]`;
- `Board._generate_moves()` captures include both forward and backward
  diagonal shifts (`shift_down_left/right` and `shift_up_left/right`) and
  `BB_PAWN_CAPTURES[from_square] & targets`.

Only reaching the **opponent's** backrank promotes. A reverse capture onto the
pawn's own backrank (e.g. white `exd1`) does not promote: the pawn stays a pawn
there, can move forward one step (never two: double steps only start from the
second rank), and `STATUS_PAWNS_ON_BACKRANK` now means a pawn on the
*opponent's* backrank.

Forward pawn *moves* (non-captures), promotions, en passant and king safety
are unchanged. Because `attackers_mask` now includes backward pawn attacks,
king-safety/check logic sees them too.

### 2.2 Bouncing bishops

**Basis:** upstream bishops attack along straight diagonals via
`BB_DIAG_ATTACKS[square][mask]` (precomputed rays, blocked by the first
occupied square).

**Change:** bishop diagonal rays **reflect off the board edges**:
- `BaseBoard._bishop_bounce_attacks_mask(square, occupied)` walks each of the
  four diagonal directions; on reaching file 0/7 it flips `df`, on reaching
  rank 0/7 it flips `dr` (a corner flips both). Landing on an occupied square
  adds it to the attack mask and stops **inclusively** (the occupied square is
  attacked, the ray does not continue past it). It tracks visited squares to
  terminate. Rays therefore bounce around the board.
- `BaseBoard.attacks_mask()`: bishops no longer use `BB_DIAG_ATTACKS`; they use
  the bounce mask. (Queens keep straight diagonal attacks.)
- `BaseBoard.attackers_mask()`: added a loop over `self.bishops` using the
  bounce mask; if any bishop's bounce orbit reaches the target square (with
  the target removed from occupancy), that bishop is added as an attacker.
- `Board.is_into_check()`: the fast path is disabled when `self.bishops` is
  non-empty (`elif kings & (kings - 1) or self.bishops: return self._is_into_check_slow(move)`),
  because bouncing attacks cannot be modeled by the slider-blocker fast path.

### 2.3 Queen knight-moves

**Basis:** upstream `BaseBoard.attacks_mask()` has a combined
`if bishops or queens: ...` branch and no knight component for queens.

**Change:** queens also attack as knights:
- `attacks_mask()` splits the bishop/queen branch (`if self.bishops` uses the
  bounce mask, `elif self.queens` uses straight diagonal attacks), and for
  queens adds `attacks |= BB_KNIGHT_ATTACKS[square]`.
- `attackers_mask()` includes `self.queens` in the knight-attacker mask:
  `(BB_KNIGHT_ATTACKS[square] & (self.knights | self.queens))`.

Move *generation* needs no queen-specific code: `_generate_moves()` builds
non-pawn, non-king moves from `attacks_mask(from_square)`, so the knight
component is yielded as ordinary moves (jumping over blockers, capturing enemy
pieces, never own pieces). Legality goes through the generic slow path, so pins,
check blocks/captures and king safety all account for queen knight attacks.
Tested in `tests/test_queen_knight.py` (13 tests).

### 2.4 King blast (power-up)

**State:** `Board.blast_used: ByColor[bool]` (`powerup_chess/__init__.py:2090`),
initialized `[False, False]` in `__init__`, `reset_board`, `clear_board`;
snapshotted/restored in `_BoardState` as `blast_used_w` / `blast_used_b`
(`_BoardState.__slots__` and `__init__`/`restore`).

**Rule:** once per game, each side may blast: the king stays on its square
and **removes all pieces (of either color) adjacent to it**
(`BB_KING_ATTACKS[king] & occupied`). The king must be present; if the side has
multiple kings, no blast is generated.

**Encoding:** a king drop on its own square: `Move(king, king, drop=KING)`,
UCI `K@<square>` (e.g. `K@d4`). SAN is `K<square>!` (e.g. `Kd4!`).

**API:**
- `Board.blast_available(color=None)` — False if used or no king of that color.
- `Board.generate_king_blast(from_mask=BB_ALL, to_mask=BB_ALL)` — yields the
  single blast pseudo-move for the side to move, if available and its square is
  in `from_mask`/`to_mask`.
- `Board.is_king_blast(move)` — `drop == KING`, `from == to`, and the side to
  move has a king on that square.
- `Board._apply_king_blast(move)` — removes adjacent occupied squares (both
  colors), sets `blast_used[self.turn] = True`.
- `Board._is_blast_safe(move)` — pushes the blast and checks
  `was_into_check()`; a blast that removes own shielding pieces and exposes
  the king is illegal.

**Integration:**
- `_generate_moves()` yields blasts first (filtered by `_is_blast_safe` when
  a king/blocker fast path is supplied).
- `_generate_evasions()` yields a blast as a check evasion (it can capture a
  contact checker); filtered through `_is_blast_safe`.
- `is_pseudo_legal()` accepts the blast; `push()` handles it before drops
  (`is_king_blast` branch: resets halfmove clock, applies blast, flips turn).
- `is_capture()` returns `bool(BB_KING_ATTACKS[from] & occupied)` for a blast;
  `is_zeroing()` returns `True`.
- `is_legal()`/`_is_into_check()` sees blasts through `is_king_blast`.
- SAN/parse: `san()` emits `K<sq>!`; `parse_san()` accepts `K<sq>![+#]?` and
  looks up the generated blast.
- FEN extension: side has used its blast → `bu=w`, `bu=b`, or `bu=wb` as an
  extra field after the fullmove number; `set_fen()` parses it (validates
  characters in `wb`).
- `_transposition_key()` includes `not blast_available(WHITE)`,
  `not blast_available(BLACK)` (so used blasts change the key).
- `mirror()`/`apply_mirror()` keeps/remaps `blast_used`; `copy()` copies it.
- `GameStatus`/`is_insufficient_material` etc. untouched.

Tested in `tests/test_blast.py` (13 tests: basics, once-per-game, SAN/parse,
FEN round-trip, shield safety, check evasion, checkmate save, mirror,
copy/stack, predicates, transposition key, variant coexistence).

### 2.5 Rook teleport (power-up)

**State:** `Board.rook_teleport: Square | None` (`powerup_chess/__init__.py:2096`),
initialized `None` in `__init__`, `reset_board`, `clear_board`; snapshotted in
`_BoardState` as `rook_teleport`.

**Rule:** after any **non-castling rook capture** (including en passant), the
capturing rook's square is stored in `rook_teleport`; the **same side remains
to move**. While pending, the only moves are:

- **teleport**: the rook jumps to any empty square adjacent to the side's own
  queen (`_teleport_anchor()`: `msb(queens)`; if no queen, `msb(kings)`; if
  neither, no teleport destinations). Destinations are
  `BB_KING_ATTACKS[anchor] & ~occupied` (filtered by `to_mask`). Encoded as a
  rook drop on the destination square: `Move(dest, dest, drop=ROOK)`, UCI
  `R@<square>` (e.g. `R@f2`), SAN `R@<square>`.
  `generate_rook_teleports(from_mask, to_mask)` yields them;
  `is_rook_teleport(move)` tests `drop == ROOK and from == to and
  rook_teleport is not None`.
- **decline**: a null move `Move.null()` (`0000`), legal only when the side is
  **not in check**.

The teleport executes by removing the rook at `rook_teleport` and placing it at
the destination; `rook_teleport` is cleared and the turn flips. Declining clears
`rook_teleport` and flips the turn. If the capturing side's king is in check
after the capture, the null move is not legal and only a teleport that resolves
the check is legal.

**Legality across the capture:** a rook capture that leaves the own king in
check is still legal if **some** legal teleport resolves it. Implemented by
`_is_rook_capture(move)` and `_rook_capture_has_legal_outcome(move)`: push the
capture, then if `was_into_check()` is false (can decline) it is legal;
otherwise any `generate_rook_teleports()` whose `_is_into_check_slow()` is
false makes it legal. `is_into_check()` special-cases the pending state:
non-teleport moves other than a legal null move are illegal;
`_is_into_check_slow()` returns `False` while `rook_teleport is not None`
(the pending teleport could still resolve check).

**Integration:**
- `push()`: in the rook-capture branch, after setting up the capture, if
  `piece_type == ROOK and captured_piece_type and not castling and not
  move.promotion` set `rook_teleport = move.to_square` and **return without
  flipping turn**. Castling rook captures do not trigger.
- `push()` also handles teleport moves (remove at `rook_teleport`, place rook at
  destination, clear, flip turn) and null-move decline before generic drops.
- `generate_pseudo_legal_moves()`: if `rook_teleport is not None`, yield only
  `generate_rook_teleports()` and return.
- `generate_legal_moves()`: if `rook_teleport is not None`, yield legal
  teleports and (when not in check) `Move.null()`, then return. Otherwise it
  iterates `_generate_moves()` and explicitly filters rook captures via
  `_rook_capture_has_legal_outcome()` (bypassing the fast path) and other moves
  via `_is_into_check_slow()`.
- `is_pseudo_legal()`: null move is pseudo-legal only when a teleport is
  pending and not in check; `R@sq` teleports accepted when a teleport is
  pending and in `generate_rook_teleports()`; all other moves are rejected
  while a teleport is pending.
- `is_capture()` returns `False` for a teleport; `is_zeroing()` returns `False`.
- SAN/parse: `san()` emits `R@<sq>` through the drop branch; `parse_san()`
  accepts `^R@([a-h][1-8])[+#]?\Z` and checks against
  `generate_rook_teleports()`.
- FEN extension: pending teleport → `rt=<square>` (e.g. `rt=d5`) after the
  fullmove number (after `bu=...` if present); `set_fen()` parses and validates
  it against `SQUARE_NAMES`.
- `_transposition_key()` includes `rook_teleport`; `mirror()`/`apply_mirror()`
  maps it via `^= 56`; `copy()` copies it.

Tested in `tests/test_teleport.py` (12 tests: pending state, anchor selection,
destinations, execution, decline, check-exposing capture resolution, illegal
destinations, missing king/queen, FEN/mirror/copy round-trip, SAN parse,
push/pop state).

### 2.6 Knight multi-jump (power-up)

**State:** `Board.knight_jump: Square | None` — the square of a knight that may
keep jumping. Initialised `None` in `__init__`/`reset_board`/`clear_board`,
snapshotted in `_BoardState`, copied by `copy()`, mapped by `mirror()` (`^= 56`)
and included in `_transposition_key()`.

**Rule:** when a knight captures a piece, the same side stays on the move and
that knight may jump again, **only by capturing**. The chain continues for as
long as the player keeps capturing; there is no limit. Details:

- The continuation is **optional**: declining is the null move `0000`.
- A continuation is an ordinary knight move onto an enemy piece
  (`Move(from, to)`, SAN `Nxe5`). Quiet knight moves, other pieces and the king
  blast are not available while the jump is pending.
- If the capture **gives check** (including a discovered check by another
  piece), the chain ends: the turn passes and the knight stays where it is.
- Every jump must itself be safe for the own king, like any legal move. A jump
  that would expose the king is not offered.
- A jump is only left pending if it has at least one legal continuation, so
  most knight captures behave exactly as before and nothing new shows up in
  SAN or PGN.
- Kings cannot be jumped (a capture next to the king would already be check).
- Only a piece that moves as a knight triggers it: queen knight-move captures
  and pawns promoting to a knight do not.
- Move numbers advance once per turn, however long the chain (this also fixed
  the rook teleport, which used to advance a black move number twice).

**API / integration:** `generate_knight_jumps()` (pseudo-legal continuations),
`is_knight_jump_pending()`, `_knight_capture_exposes_king()` (legality without
pushing), `_has_knight_continuation()`. `push()` decides whether to leave the
jump pending; `generate_legal_moves()`, `generate_pseudo_legal_moves()`,
`is_pseudo_legal()` and `is_into_check()` handle the pending state. The decline
(`0000`) is only generated when `from_mask`/`to_mask` are unrestricted, so
masked generation (e.g. `parse_san`) never yields it. The king blast is not
available while any multi-jump or teleport is pending.

**Notation:** FEN `kj=<square>` (after `bu=` and `rt=`), e.g.
`4k3/p7/2N5/1b6/8/8/8/4K3 w - - 0 1 kj=c6`; EPD operation `kj "c6";`
(read back before move operands are parsed, like `bu` and `rt`).

Tested in `tests/test_knight_jump.py` (17 tests: pending state, chains, decline,
no pending without a capture, check and discovered check, king safety, check
resolution, move numbers, FEN/EPD, copy/mirror/key, legal/pseudo-legal
agreement).

### 2.7 Minimal web GUI (`minimal_web_gui.py`)

A stdlib-only HTTP server (piece graphics: the Cburnett SVG set that
`powerup_chess/svg.py` already bundles) (default port 8001, `--port` to change) serving a
grid board with:

- legal-move dots/capture rings for the selected square;
- a **King blast** panel beside the board showing, for each colour, a king icon that
  is lit while the blast is still available and greyed out ("used") afterwards
  (click the king, then its own square again to fire; a hint is shown);
- a **blue marker** on `state.teleport` (pending teleport rook); click it,
  then a blue destination to teleport, or click it again to decline (`0000`);
- a **purple marker** on `state.knight_jump` (knight that may keep jumping):
  click it, then a capture target, or click it again to stop;
- **player selectors** above the board: *White* and *Black*, each Human /
  Random bot / Greedy bot / Depth-2/3/4/5 bot (the baseline bots of the
  `bots` package), a
  swap button and **New game** (starts a game with the selected players;
  `--white`/`--black` set the first game). Human vs bot on either side and bot
  vs bot both work. Bot moves are computed in a background thread on a board
  copy while the page polls `/api/state` ("… thinking..." status, board clicks
  ignored; the depth-5 bot usually answers in ~1 s but can take 10-15 s in
  sharp positions); bot vs bot is slowed to >= 0.5 s per move. A bot completes
  pending teleport/knight-jump sub-plies itself, pausing 2 s (`CHAIN_DELAY`)
  before each follow-up ply so the chain can be followed on the board;
- **Undo**: against a bot it goes back to the start of the human's previous
  turn (also discarding a bot move still being computed); otherwise one ply;
- status line;
- a **transcript** box with a *Copy transcript* button, for bug reports: players,
  start FEN, every move (ply, side, SAN, UCI; declines show as `--`/`0000`),
  current FEN with power-up fields, status, the full list of legal moves, and
  events (illegal click attempts, undos, bot errors).

API: `GET /api/state`, `POST /api/move` (`from`, `to`), `POST /api/reset`
(`white`, `black`: `human|random|greedy|ab2|ab3|ab4|ab5`; `GET /api/reset` keeps the
current players), `POST /api/undo`. UCI engines are not supported (stock
engines cannot play power-up rules). Start it with an explicit port on hosts
where 8000/2283/8123 are already occupied by containers.

### 2.8 C engine (`engine/`)

A C port of the power-up rules and of the baseline search, used by the bots
for speed. `powerup_chess/__init__.py` remains the reference; the C code mirrors it
exactly, quirks included (bounce-ray visited set, the `occupied ^ square`
orbit check in `attackers_mask`, push-based legality, rook captures that are
legal only through a resolving teleport, knight-jump pending decisions,
move-number adjustment on open turns, raw castling rights after a blast).

- `engine/src/pup.c`, `pup.h`: board (bitboards, copy-make), legal move
  generation, `push()` port, FEN in/out with `bu=`/`rt=`/`kj=`, perft (plies
  and turns), and a port of the `bots` package's `Searcher` (turn-aware
  alpha-beta + quiescence, same eval). Exported for ctypes:
  `pup_legal_moves`, `pup_apply`, `pup_fen`, `pup_perft`, `pup_root_scores`.
- `engine/src/pupc.c`: CLI `pupc perft|perft-turns|search <depth> [fen]`, `pupc bench`.
- `engine/pup.py`: ctypes wrapper (FEN/UCI strings in and out); runs `make`
  automatically if `libpup.so` is missing or older than its sources.
- `engine/Makefile`: `make -C engine` builds `libpup.so` and `pupc` (gcc, no
  other dependencies).
- `bots/__init__.py`: `Searcher.root_scores` uses the C search for
  `powerup_chess.Board` positions (so the depth-2/greedy bots in the GUI and
  the analysis scripts use it). Stock boards, a missing library,
  `Searcher(pure_python=True)` or `PUP_PURE_PYTHON=1` fall back to the Python
  search. The bots take the rules module from the board's class (`bots.rules(board)`),
  so they work on stock boards for the analysis without importing `analysis`.

Validation (`PYTHONPATH=. python3 engine/tests/verify_movegen.py --games 3000` for the rules,
`PYTHONPATH=. python3 bots/tests/verify_search.py --search 300` for the search):
perft from the start position matches Python at every depth tested (ply:
23 / 528 / 14,353 / 383,938 / 11,741,740; turns to 12,027,544); on 538,782
random-game positions (15,394 with a pending teleport/jump) the legal move
lists, FEN round-trips and the FENs after all 1.69M applied moves are
identical; the depth-2 search returns the same best-move sets as the Python
`Searcher` on 300 positions. (Before the layering change the search check
called `Searcher` without disabling the C engine, so it compared C with C.
It now uses `Searcher(2, pure_python=True)`, and still finds 0 mismatches
on 300 positions.)

Speed (one core): perft ~21M leaves/s (Python ~23k/s per core); a depth-2
bot move ~1,000x faster than the Python search (e.g. 0.001 s vs 0.8 s).

### 2.9 Endgame tables (`engine/src/tb.c`, `engine/tables/`)

Exact values with distance to mate (DTM, in plies; pending teleport/jump
sub-plies count as plies) for every material combination of up to 4 pieces
including the kings: 35 tables, 1.1 GB, gitignored. Build (about 66 min on 8
cores) and probe:

```
make -C engine
engine/pupc tbgen engine/tables 4          # skips tables that already exist
engine/pupc tbprobe engine/tables <fen>    # value plus every move's value
```

- Table names are `K<white extras>K<black extras>` with the stronger side as
  White; other positions are colour-mirrored. The index uses the white king
  square reduced by symmetry (8-fold for pawnless tables, left-right with
  pawns), 64 squares per other piece, side to move and the 4 blast states.
- Table positions have no castling rights, no pending state and no legal en
  passant capture; positions with a pending teleport/jump or a legal en
  passant are evaluated on the fly from their children. Positions with
  castling rights are not covered. The 50/75-move rule and repetition are
  ignored.
- Generation is forward retrograde analysis with the C move generator: pass k
  resolves wins in k, losses in k, and draws whose children are all final;
  captures, promotions and piece-removing blasts look up tables built
  earlier (order: piece count, then pawn count). Files store 1 byte per
  position (all DTMs fit; the longest are 72 plies in KNPK and KPPK).
- Use: `engine/pup.py` `tb_init()` / `tb_probe(fen)`; the C search probes at
  nodes with <= 4 pieces when `use_tb` is set (`bots.make_bot(name, rng,
  tb=True)`), turning table values into mate scores. The GUI's bots use the
  tables; the analysis scripts and the C/Python equivalence check do not.
- Verified by `engine/tests/verify_tables.py` (Python engine generates the
  moves; 2,000 random positions per table: value = best child value,
  terminal rules, symmetry and colour-mirror invariance; 0 errors) and
  `bots/tests/playout_tables.py` (table bots play won positions to mate in
  exactly the predicted number of plies; 150/150 games).
- Selected results (win/draw/loss shares are over both sides to move): KQK
  max DTM 10 plies (the queen's knight moves make it much faster than stock),
  KRK 38, KPK 54, KQKR 42, KRKN 70; KBBK, KBNK and KQKQ are decisive in
  most positions; KBKB, KBKN, KNKN, KNNK are (almost) entirely drawn.

## 3. FEN / notation extensions summary

Standard FEN fields are unchanged. Optional trailing extension fields:

| Field  | Meaning                                  | Example                          |
|--------|------------------------------------------|----------------------------------|
| `bu=…` | sides whose king blast is used (`w`, `b`, or `wb`) | `4k3/8/8/8/8/8/8/4K3 w - - 0 1 bu=w` |
| `rt=…` | square of a rook with a pending teleport | `… w - - 0 1 rt=d5`             |
| `kj=…` | square of a knight with a pending multi-jump | `… w - - 0 1 kj=c6`          |

`bu=`, `rt=`, `kj=` appear in that order when several are present. Parsing validates `bu` characters
and `rt` as a legal square name. `fen()` emits these fields only when
relevant (so normal positions keep standard FENs). `shredder_fen()` does not
include them.

In EPD the same state is written as operations, placed before any user
operations: `bu "wb";`, `rt "d5";` and `kj "c6";` (e.g. `... w - - bu "w"; rt "d5";`).
`set_epd()` reads them back, including before parsing move operands such as
`pv`, `bm` and `am`; they are also returned in the operations dict like
`hmvc`/`fmvn`. Standard positions keep standard EPDs.

SAN extensions: `K<sq>!` (king blast), `R@<sq>` (rook teleport). UCI
extensions: `K@<sq>`, `R@<sq>`; `0000` is the teleport decline when legal.

## 4. Known rough edges / current state

- **Stalemate cannot occur while the side to move still has its blast**
  (`K@sq` is always a legal move for a lone king). Stalemate tests use
  `bu=w`/`bu=b`.
- The base `Board` fast legal-move path was replaced by a generic
  `_is_into_check_slow()` loop (because of bouncing bishops and rook
  captures), so the Python engine is slow; the bots use the C engine
  (section 2.8) instead. Any rule change must be made in both
  `powerup_chess/__init__.py` and `engine/src/pup.c`, then re-verified.
- `Board.attacks_mask()`/`attackers_mask()` treat bouncing bishops with a
  per-bishop loop; fine for correctness, not optimized.
- The web GUI plays only the simple baseline bots; there is no power-up-aware
  engine protocol (`powerup_chess/engine.py` is stock-chess only).
- Packed setup is lossy for power-up state (see section 1).
- Stock `san()` now adds a rank when two pawns on one file can capture on the
  same square (`c4xb5` vs `c6xb5`), since pawns capture backwards.
- Chess960 support remains in `Board` and is untested with power-ups.
- `README.rst` is partly upstream text (its links still point at the
  python-chess documentation).

## 5. Testing

```
PYTHONPATH=. python3 -m unittest discover tests
PYTHONPATH=. python3 -m unittest tests.test_blast tests.test_teleport tests.test_queen_knight
```

`tests/test_layering.py` checks the dependency rule of section 1a. The
engine and bot cross-checks are scripts, not unit tests:

```
PYTHONPATH=. python3 engine/tests/verify_movegen.py --games 400   # C rules vs powerup_chess
PYTHONPATH=. python3 engine/tests/verify_tables.py                # endgame tables
PYTHONPATH=. python3 bots/tests/verify_search.py --search 200     # C search vs Python Searcher
PYTHONPATH=. python3 bots/tests/playout_tables.py --games 20      # table bots mate on time
```

How the inherited stock-chess tests were adapted (behaviour that legitimately
changed, not bugs):

- **Move counts** gained the king blast (+1 in the start position), and the
  start position has 23 legal moves (20 + 2 queen knight moves + blast).
- **Stock mates/stalemates** changed: the fool's mate and scholar's mate are no
  longer mate (the queen can block or capture with a knight move); replaced by
  a back-rank mate and a queen knight mate (`test_queen_knight_mate`).
- **Attackers** include backward pawn captures; promotions to a queen can give
  knight-move check (`f1=Q+`); a queen on a2 knight-attacks c1, which changed
  a 960 castling test position.
- **Real games** in `data/pgn/` are stock games, so those fixtures were
  truncated at their first power-up-illegal move (typically after a rook
  capture or a knight capture that could continue), keeping their headers.
- Tests for removed modules (Syzygy, Gaviota, ChessTB, Polyglot, variants)
  were deleted. The packed-setup reference CSV was cut to the `chess` rows.

A real bug found and fixed while adapting tests: a rook capture that exposed
the capturer's own king was judged legal even when no teleport could resolve
the check (`_rook_capture_has_legal_outcome` called `was_into_check()` while
the turn had not flipped). Regression tests are in `tests/test_teleport.py`.
