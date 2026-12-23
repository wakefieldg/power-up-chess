PGN parsing and writing
=======================

Parsing
-------

.. autofunction:: powerup_chess.pgn.read_game

Writing
-------

If you want to export your game with all headers, comments and variations,
you can do it like this:

>>> import powerup_chess
>>> import powerup_chess.pgn
>>>
>>> game = powerup_chess.pgn.Game()
>>> game.headers["Event"] = "Example"
>>> node = game.add_variation(powerup_chess.Move.from_uci("e2e4"))
>>> node = node.add_variation(powerup_chess.Move.from_uci("e7e5"))
>>> node.comments = ["Comment"]
>>>
>>> print(game)
[Event "Example"]
[Site "?"]
[Date "????.??.??"]
[Round "?"]
[White "?"]
[Black "?"]
[Result "*"]
<BLANKLINE>
1. e4 e5 { Comment } *

Remember that games in files should be separated with extra blank lines.

>>> print(game, file=open("/dev/null", "w"), end="\n\n")

Use the :class:`~powerup_chess.pgn.StringExporter()` or
:class:`~powerup_chess.pgn.FileExporter()` visitors if you need more control.

Game model
----------

Games are represented as a tree of moves. Conceptually each node represents a
position of the game. The tree consists of one root node
(:class:`~powerup_chess.pgn.Game`, also holding game headers) and many child
nodes (:class:`~powerup_chess.pgn.ChildNode`).
Both extend :class:`~powerup_chess.pgn.GameNode`.

.. note:: Some basic methods have complexity `O(n)` for a game with n moves.
  When following a variation, it is often more efficient to use visitors
  or incrementally update state (like board, ply counter, or turn).

.. autoclass:: powerup_chess.pgn.GameNode
    :members:

.. autoclass:: powerup_chess.pgn.Game
    :members: headers, errors, setup, accept, time_control, set_time_control, from_board, without_tag_roster

.. autoclass:: powerup_chess.pgn.ChildNode
    :members: parent, move, starting_comments, starting_nags, san, uci, end

Visitors
--------

Visitors are an advanced concept for game tree traversal.

.. autoclass:: powerup_chess.pgn.BaseVisitor
    :members:

The following visitors are readily available.

.. autoclass:: powerup_chess.pgn.GameBuilder
    :members: handle_error, result

.. autoclass:: powerup_chess.pgn.HeadersBuilder

.. autoclass:: powerup_chess.pgn.BoardBuilder

.. autoclass:: powerup_chess.pgn.SkipVisitor

.. autoclass:: powerup_chess.pgn.StringExporter

.. autoclass:: powerup_chess.pgn.FileExporter

NAGs
----

Numeric anotation glyphs describe moves and positions using standardized codes
that are understood by many chess programs. During PGN parsing, annotations
like ``!``, ``?``, ``!!``, etc., are also converted to NAGs.

.. autodata:: powerup_chess.pgn.NAG_GOOD_MOVE
.. autodata:: powerup_chess.pgn.NAG_MISTAKE
.. autodata:: powerup_chess.pgn.NAG_BRILLIANT_MOVE
.. autodata:: powerup_chess.pgn.NAG_BLUNDER
.. autodata:: powerup_chess.pgn.NAG_SPECULATIVE_MOVE
.. autodata:: powerup_chess.pgn.NAG_DUBIOUS_MOVE

Time control
------------

.. autoclass:: powerup_chess.pgn.TimeControl
    :members:

.. autoclass:: powerup_chess.pgn.TimeControlPart
    :members:

Comments
--------

.. autoclass:: powerup_chess.pgn.Comment
    :members:

Arrows
------

.. autoclass:: powerup_chess.pgn.Arrow
    :members:


Skimming
--------

These functions allow for quickly skimming games without fully parsing them.

.. autofunction:: powerup_chess.pgn.read_headers

.. autofunction:: powerup_chess.pgn.skip_game
