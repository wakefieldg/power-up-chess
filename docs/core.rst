Core
====

Colors
------

Constants for the side to move or the color of a piece.

.. py:data:: powerup_chess.WHITE
    :type: powerup_chess.Color
    :value: True

.. py:data:: powerup_chess.BLACK
    :type: powerup_chess.Color
    :value: False

You can get the opposite *color* using ``not color``.

.. autoclass:: powerup_chess.ByColor

Piece types
-----------

.. py:data:: powerup_chess.PAWN
    :type: powerup_chess.PieceType
    :value: 1
.. py:data:: powerup_chess.KNIGHT
    :type: powerup_chess.PieceType
    :value: 2
.. py:data:: powerup_chess.BISHOP
    :type: powerup_chess.PieceType
    :value: 3
.. py:data:: powerup_chess.ROOK
    :type: powerup_chess.PieceType
    :value: 4
.. py:data:: powerup_chess.QUEEN
    :type: powerup_chess.PieceType
    :value: 5
.. py:data:: powerup_chess.KING
    :type: powerup_chess.PieceType
    :value: 6

.. autofunction:: powerup_chess.piece_symbol

.. autofunction:: powerup_chess.piece_name

Squares
-------

.. py:data:: powerup_chess.A1
    :type: powerup_chess.Square
    :value: 0
.. py:data:: powerup_chess.B1
    :type: powerup_chess.Square
    :value: 1

and so on to

.. py:data:: powerup_chess.G8
    :type: powerup_chess.Square
    :value: 62
.. py:data:: powerup_chess.H8
    :type: powerup_chess.Square
    :value: 63

.. py:data:: powerup_chess.SQUARES
    :value: [powerup_chess.A1, powerup_chess.B1, ..., powerup_chess.G8, powerup_chess.H8]

.. py:data:: powerup_chess.SQUARE_NAMES
    :value: ['a1', 'b1', ..., 'g8', 'h8']

.. py:data:: powerup_chess.FILE_NAMES
    :value: ['a', 'b', ..., 'g', 'h']

.. py:data:: powerup_chess.RANK_NAMES
    :value: ['1', '2', ..., '7', '8']

.. autofunction:: powerup_chess.parse_square

.. autofunction:: powerup_chess.square_name

.. autofunction:: powerup_chess.square

.. autofunction:: powerup_chess.square_file

.. autofunction:: powerup_chess.square_rank

.. autofunction:: powerup_chess.square_distance

.. autofunction:: powerup_chess.square_manhattan_distance

.. autofunction:: powerup_chess.square_knight_distance

.. autofunction:: powerup_chess.square_flip_vertical

.. autofunction:: powerup_chess.square_flip_horizontal

.. autofunction:: powerup_chess.square_flip_diagonal

.. autofunction:: powerup_chess.square_flip_anti_diagonal

.. autofunction:: powerup_chess.square_rotate_90

.. autofunction:: powerup_chess.square_rotate_180

.. autofunction:: powerup_chess.square_rotate_270

.. autofunction:: powerup_chess.square_mirror

Pieces
------

.. autoclass:: powerup_chess.Piece
    :members:

Moves
-----

.. autoclass:: powerup_chess.Move
    :members:

Board
-----

.. autodata:: powerup_chess.STARTING_FEN

.. autodata:: powerup_chess.STARTING_BOARD_FEN

.. autoclass:: powerup_chess.Board
    :members:
    :exclude-members: set_piece_at, remove_piece_at, reset_board, set_board_fen, set_piece_map, set_chess960_pos, apply_transform

.. autoclass:: powerup_chess.BaseBoard
    :members:

Outcome
-------

.. autoclass:: powerup_chess.Outcome
    :members:

.. autoclass:: powerup_chess.Termination
    :members:

Validity
--------

.. autoclass:: powerup_chess.Status
    :members:

Square sets
-----------

.. autoclass:: powerup_chess.SquareSet
    :members:

Common integer masks are:

.. py:data:: powerup_chess.BB_EMPTY
    :type: powerup_chess.Bitboard
    :value: 0
.. py:data:: powerup_chess.BB_ALL
    :type: powerup_chess.Bitboard
    :value: 0xFFFF_FFFF_FFFF_FFFF

Single squares:

.. py:data:: powerup_chess.BB_SQUARES
    :value: [powerup_chess.BB_A1, powerup_chess.BB_B1, ..., powerup_chess.BB_G8, powerup_chess.BB_H8]

Ranks and files:

.. py:data:: powerup_chess.BB_RANKS
    :value: [powerup_chess.BB_RANK_1, ..., powerup_chess.BB_RANK_8]


.. py:data:: powerup_chess.BB_FILES
    :value: [powerup_chess.BB_FILE_A, ..., powerup_chess.BB_FILE_H]

Other masks:

.. py:data:: powerup_chess.BB_LIGHT_SQUARES
    :type: powerup_chess.Bitboard
    :value: 0x55AA_55AA_55AA_55AA
.. py:data:: powerup_chess.BB_DARK_SQUARES
    :type: powerup_chess.Bitboard
    :value: 0xAA55_AA55_AA55_AA55

.. py:data:: powerup_chess.BB_BACKRANKS
    :value: powerup_chess.BB_RANK_1 | powerup_chess.BB_RANK_8

.. py:data:: powerup_chess.BB_CORNERS
    :value: powerup_chess.BB_A1 | powerup_chess.BB_H1 | powerup_chess.BB_A8 | powerup_chess.BB_H8
.. py:data:: powerup_chess.BB_CENTER
    :value: powerup_chess.BB_D4 | powerup_chess.BB_E4 | powerup_chess.BB_D5 | powerup_chess.BB_E5

Bitboard transformations, also usable with :func:`powerup_chess.BaseBoard.transform()`:

.. autofunction:: powerup_chess.flip_vertical

.. autofunction:: powerup_chess.flip_horizontal

.. autofunction:: powerup_chess.flip_diagonal

.. autofunction:: powerup_chess.flip_anti_diagonal

.. autofunction:: powerup_chess.rotate_90

.. autofunction:: powerup_chess.rotate_180

.. autofunction:: powerup_chess.rotate_270

.. autofunction:: powerup_chess.shift_down

.. autofunction:: powerup_chess.shift_2_down

.. autofunction:: powerup_chess.shift_up

.. autofunction:: powerup_chess.shift_2_up

.. autofunction:: powerup_chess.shift_right

.. autofunction:: powerup_chess.shift_2_right

.. autofunction:: powerup_chess.shift_left

.. autofunction:: powerup_chess.shift_2_left

.. autofunction:: powerup_chess.shift_up_left

.. autofunction:: powerup_chess.shift_up_right

.. autofunction:: powerup_chess.shift_down_left

.. autofunction:: powerup_chess.shift_down_right
