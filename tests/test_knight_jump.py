import unittest

import powerup_chess as chess


# White Nd4 can chain captures: Nxc6, Nxa7, Nxb5.
CHAIN = "4k3/p7/2p5/1b6/3N4/8/8/4K3 w - - 0 1"


class KnightJumpTestCase(unittest.TestCase):
    def test_capture_leaves_pending_jump(self):
        board = chess.Board(CHAIN)
        board.push_san("Nxc6")
        # Same side to move, with the knight allowed to keep jumping.
        self.assertEqual(board.turn, chess.WHITE)
        self.assertEqual(board.knight_jump, chess.C6)
        self.assertTrue(board.is_knight_jump_pending())
        self.assertEqual(sorted(m.uci() for m in board.legal_moves), ["0000", "c6a7"])

    def test_multi_jump_chain(self):
        board = chess.Board(CHAIN)
        board.push_san("Nxc6")
        board.push_san("Nxa7")
        self.assertEqual(board.turn, chess.WHITE)
        self.assertEqual(board.knight_jump, chess.A7)
        board.push_san("Nxb5")
        # Nothing left to capture, so the turn passes.
        self.assertEqual(board.turn, chess.BLACK)
        self.assertIsNone(board.knight_jump)
        self.assertEqual(board.fen(), "4k3/8/8/1N6/8/8/8/4K3 b - - 0 1")

        # The whole chain can be undone one jump at a time.
        board.pop()
        self.assertEqual(board.knight_jump, chess.A7)
        board.pop()
        self.assertEqual(board.knight_jump, chess.C6)
        board.pop()
        self.assertEqual(board.fen(), CHAIN)

    def test_chain_can_be_declined(self):
        board = chess.Board(CHAIN)
        board.push_san("Nxc6")
        self.assertIn(chess.Move.null(), board.legal_moves)
        board.push(chess.Move.null())
        self.assertEqual(board.turn, chess.BLACK)
        self.assertIsNone(board.knight_jump)
        board.pop()
        self.assertEqual(board.knight_jump, chess.C6)

    def test_no_pending_without_further_capture(self):
        board = chess.Board("4k3/8/2p5/8/3N4/8/8/4K3 w - - 0 1")
        board.push_san("Nxc6")
        self.assertEqual(board.turn, chess.BLACK)
        self.assertIsNone(board.knight_jump)

    def test_non_capturing_knight_move_does_not_trigger(self):
        board = chess.Board(CHAIN)
        board.push_san("Nf5")
        self.assertEqual(board.turn, chess.BLACK)
        self.assertIsNone(board.knight_jump)

    def test_only_knights_trigger(self):
        # Neither a queen slider capture nor a queen knight-move capture starts
        # a multi-jump.
        for uci in ["d4a7", "d4c6"]:
            board = chess.Board("4k3/p7/2p5/8/3Q4/8/8/4K3 w - - 0 1")
            board.push(chess.Move.from_uci(uci))
            self.assertIsNone(board.knight_jump, uci)
            self.assertEqual(board.turn, chess.BLACK, uci)

    def test_only_capturing_jumps_continue(self):
        board = chess.Board(CHAIN)
        board.push_san("Nxc6")
        # Quiet knight moves, other pieces and the king blast are not allowed.
        for uci in ["c6e5", "c6d4", "e1e2", "e1d1", "K@e1", "c6c7"]:
            move = chess.Move.from_uci(uci)
            self.assertNotIn(move, board.legal_moves, uci)
            self.assertFalse(board.is_pseudo_legal(move), uci)
        self.assertIn(chess.Move.from_uci("c6a7"), board.legal_moves)
        self.assertTrue(board.is_pseudo_legal(chess.Move.from_uci("c6a7")))
        self.assertTrue(board.is_legal(chess.Move.from_uci("c6a7")))

    def test_check_ends_the_chain(self):
        # Nxc6 gives check to the king on e7, even though Nxa5-style
        # continuations (c6xa7) exist: the knight must stay.
        board = chess.Board("8/p3k3/2p5/8/3N4/8/8/4K3 w - - 0 1")
        move = chess.Move.from_uci("d4c6")
        self.assertIn(move, board.legal_moves)
        self.assertEqual(board.san(move), "Nxc6+")
        board.push(move)
        self.assertTrue(board.is_check())
        self.assertEqual(board.turn, chess.BLACK)
        self.assertIsNone(board.knight_jump)

    def test_discovered_check_also_ends_the_chain(self):
        # Nc4xe5 uncovers the rook on c1 against the king on c8, and the
        # knight could continue with Nxg6, but any check ends the chain.
        board = chess.Board("2k5/8/6p1/4p3/2N5/8/8/2R1K3 w - - 0 1")
        board.push_san("Nxe5+")
        self.assertEqual(board.turn, chess.BLACK)
        self.assertIsNone(board.knight_jump)

        # Without the discovered check the same capture continues.
        board = chess.Board("2k5/8/6p1/4p3/2N5/8/8/3RK3 w - - 0 1")
        board.push_san("Nxe5")
        self.assertEqual(board.turn, chess.WHITE)
        self.assertEqual(board.knight_jump, chess.E5)
        self.assertEqual(sorted(m.uci() for m in board.legal_moves), ["0000", "e5g6"])

    def test_continuation_must_not_expose_own_king(self):
        # Nxd4 blocks the a1-h8 diagonal against the bishop on g7. Every knight
        # move leaves the diagonal, so the continuation Nxb3 is not allowed and
        # no jump is left pending.
        board = chess.Board("7k/6b1/8/8/3p4/1p3N2/8/K7 w - - 0 1")
        board.push_san("Nxd4")
        self.assertEqual(board.turn, chess.BLACK)
        self.assertIsNone(board.knight_jump)

        # The knight itself could not take (pinned) if it was already there.
        board = chess.Board("7k/6b1/8/8/3N4/1p6/8/K7 w - - 0 1")
        self.assertNotIn(chess.Move.from_uci("d4b3"), board.legal_moves)

    def test_capture_resolving_check_can_continue(self):
        # The pawn on d2 checks the king on e1 (pawns capture backwards too).
        # Nxd2 removes the checker and may continue with Nxc4.
        board = chess.Board("4k3/8/8/8/2p5/1N6/3p4/4K3 w - - 0 1")
        self.assertTrue(board.is_check())
        move = chess.Move.from_uci("b3d2")
        self.assertIn(move, board.legal_moves)
        board.push(move)
        self.assertEqual(board.knight_jump, chess.D2)
        self.assertFalse(board.is_check())
        self.assertEqual(sorted(m.uci() for m in board.legal_moves), ["0000", "d2c4"])

    def test_black_move_numbers(self):
        board = chess.Board("4k3/8/8/3n4/8/2P1P3/4P3/4K3 b - - 0 7")
        board.push_san("Nxc3")
        # Still black's turn: the move number only advances once.
        self.assertEqual(board.turn, chess.BLACK)
        self.assertEqual(board.fullmove_number, 7)
        self.assertEqual(board.knight_jump, chess.C3)
        board.push_san("Nxe2")
        self.assertEqual(board.turn, chess.WHITE)
        self.assertEqual(board.fullmove_number, 8)

    def test_fen_and_epd_round_trip(self):
        board = chess.Board(CHAIN)
        board.push_san("Nxc6")
        fen = board.fen()
        self.assertEqual(fen, "4k3/p7/2N5/1b6/8/8/8/4K3 w - - 0 1 kj=c6")

        restored = chess.Board(fen)
        self.assertEqual(restored.knight_jump, chess.C6)
        self.assertEqual(restored, board)
        self.assertEqual(sorted(m.uci() for m in restored.legal_moves), ["0000", "c6a7"])

        epd = board.epd()
        self.assertEqual(epd, '4k3/p7/2N5/1b6/8/8/8/4K3 w - - kj "c6";')
        from_epd = chess.Board()
        operations = from_epd.set_epd(epd + "")
        self.assertEqual(from_epd.knight_jump, chess.C6)
        self.assertEqual(operations["kj"], "c6")

        # Move operands are parsed in the pending position.
        epd = board.epd({"pv": [chess.Move.from_uci("c6a7"), chess.Move.from_uci("a7b5")]})
        from_epd = chess.Board()
        operations = from_epd.set_epd(epd)
        self.assertEqual(operations["pv"], [chess.Move.from_uci("c6a7"), chess.Move.from_uci("a7b5")])
        self.assertEqual(from_epd.knight_jump, chess.C6)

        with self.assertRaises(ValueError):
            chess.Board("4k3/8/8/8/8/8/8/4K3 w - - 0 1 kj=z9")

    def test_copy_mirror_and_key(self):
        board = chess.Board(CHAIN)
        board.push_san("Nxc6")

        copy = board.copy()
        self.assertEqual(copy.knight_jump, chess.C6)
        self.assertEqual(copy, board)

        mirror = board.mirror()
        self.assertEqual(mirror.knight_jump, chess.C3)
        self.assertEqual(mirror.turn, chess.BLACK)
        self.assertEqual(sorted(m.uci() for m in mirror.legal_moves), ["0000", "c3a2"])

        # A pending jump is a different position from a finished turn.
        declined = board.copy()
        declined.push(chess.Move.null())
        declined.pop()
        self.assertEqual(declined._transposition_key(), board._transposition_key())
        other = chess.Board("4k3/p7/2N5/1b6/8/8/8/4K3 w - - 0 1")
        self.assertNotEqual(other._transposition_key(), board._transposition_key())

    def test_legal_and_pseudo_legal_agree(self):
        board = chess.Board(CHAIN)
        board.push_san("Nxc6")
        legal = list(board.legal_moves)
        for move in board.pseudo_legal_moves:
            self.assertEqual(move in legal, board.is_legal(move), move)
        # Masked generation never yields the decline.
        self.assertNotIn(chess.Move.null(), board.generate_legal_moves(chess.BB_C6, chess.BB_A7))
        self.assertEqual(list(board.generate_legal_captures()), [chess.Move.from_uci("c6a7")])

    def test_kings_cannot_be_jumped(self):
        board = chess.Board("4k3/8/2p5/8/3N4/8/8/4K3 w - - 0 1")
        board.push_san("Nxc6")
        self.assertIsNone(board.knight_jump)

    def test_checkmate_and_stalemate_with_pending_jump(self):
        board = chess.Board(CHAIN)
        board.push_san("Nxc6")
        self.assertFalse(board.is_checkmate())
        self.assertFalse(board.is_stalemate())
        self.assertFalse(board.is_game_over())


if __name__ == "__main__":
    unittest.main()
