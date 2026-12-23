import unittest

import powerup_chess as chess


class RookTeleportTestCase(unittest.TestCase):
    def test_rook_capture_leaves_pending_teleport(self):
        board = chess.Board("4k3/8/8/3p4/3R4/8/8/4K3 w - - 0 1")
        board.push(chess.Move.from_uci("d4d5"))
        # Same side to move, pending teleport on the capturing rook's square.
        self.assertEqual(board.turn, chess.WHITE)
        self.assertEqual(board.rook_teleport, chess.D5)
        # Own queen is absent, so the anchor is the own king on e1.
        legal = sorted(m.uci() for m in board.legal_moves)
        self.assertIn("R@d1", legal)
        self.assertIn("R@f2", legal)
        self.assertIn("0000", legal)

    def test_non_capture_rook_move_does_not_trigger(self):
        board = chess.Board("4k3/8/8/8/3R4/8/8/4K3 w - - 0 1")
        board.push(chess.Move.from_uci("d4d5"))
        self.assertIsNone(board.rook_teleport)
        self.assertEqual(board.turn, chess.BLACK)

    def test_non_rook_capture_does_not_trigger(self):
        board = chess.Board("4k3/8/8/3p4/3Q4/8/8/4K3 w - - 0 1")
        board.push(chess.Move.from_uci("d4d5"))
        self.assertIsNone(board.rook_teleport)
        self.assertEqual(board.turn, chess.BLACK)

    def test_teleport_lands_next_to_own_queen(self):
        board = chess.Board("4k3/8/8/p7/R3Q3/8/8/4K3 w - - 0 1")
        board.push(chess.Move.from_uci("a4a5"))
        dests = sorted(m.uci() for m in board.legal_moves if m.drop == chess.ROOK)
        self.assertEqual(dests, ["R@d3", "R@d4", "R@d5", "R@e3", "R@e5", "R@f3", "R@f4", "R@f5"])

    def test_teleport_executes_and_flips_turn(self):
        board = chess.Board("4k3/8/8/3p4/3R4/8/8/4K3 w - - 0 1")
        board.push(chess.Move.from_uci("d4d5"))
        board.push(chess.Move.from_uci("R@f2"))
        self.assertEqual(board.board_fen(), "4k3/8/8/8/8/8/5R2/4K3")
        self.assertIsNone(board.rook_teleport)
        self.assertEqual(board.turn, chess.BLACK)

    def test_decline_with_null_move(self):
        board = chess.Board("4k3/8/8/3p4/3R4/8/8/4K3 w - - 0 1")
        board.push(chess.Move.from_uci("d4d5"))
        self.assertTrue(board.is_legal(chess.Move.null()))
        board.push(chess.Move.null())
        self.assertIsNone(board.rook_teleport)
        self.assertEqual(board.turn, chess.BLACK)
        self.assertEqual(board.board_fen(), "4k3/8/8/3R4/8/8/8/4K3")

    def test_capture_exposing_own_king_needs_resolving_teleport(self):
        # Pinned rook captures the pawn on d2, exposing the king to Re8.
        # Only the teleport back to e2 (blocking the check) is legal.
        board = chess.Board("4r3/8/8/8/8/8/3pR3/4K3 w - - 0 1")
        self.assertTrue(board.is_legal(chess.Move.from_uci("e2d2")))
        board.push(chess.Move.from_uci("e2d2"))
        self.assertTrue(board.is_check())
        self.assertFalse(board.is_legal(chess.Move.null()))
        legal = [m.uci() for m in board.legal_moves]
        self.assertEqual(legal, ["R@e2"])
        board.push(chess.Move.from_uci("R@e2"))
        self.assertFalse(board.is_check())

    def test_illegal_teleport_destination(self):
        board = chess.Board("4k3/8/8/3p4/3R4/8/8/4K3 w - - 0 1")
        board.push(chess.Move.from_uci("d4d5"))
        # Not adjacent to the anchor (own king on e1).
        self.assertFalse(board.is_legal(chess.Move.from_uci("R@a8")))
        # Occupied square.
        self.assertFalse(board.is_legal(chess.Move.from_uci("R@e1")))

    def test_no_teleport_when_queen_gone_and_king_missing(self):
        board = chess.Board("4k3/8/8/3p4/3R4/8/8/8 w - - 0 1")
        board.push(chess.Move.from_uci("d4d5"))
        self.assertEqual([m.uci() for m in board.legal_moves], ["0000"])

    def test_fen_roundtrip_and_mirror_and_copy(self):
        board = chess.Board("4k3/8/8/3p4/3R4/8/8/4K3 w - - 0 1")
        board.push(chess.Move.from_uci("d4d5"))
        fen = board.fen()
        self.assertIn("rt=d5", fen)
        restored = chess.Board(fen)
        self.assertEqual(restored.rook_teleport, chess.D5)
        self.assertEqual(restored.fen(), fen)
        self.assertEqual(board.copy().rook_teleport, chess.D5)
        self.assertEqual(board.mirror().rook_teleport, chess.D4)
        self.assertEqual(board.mirror().mirror().rook_teleport, chess.D5)

    def test_san_parse(self):
        board = chess.Board("4k3/8/8/3p4/3R4/8/8/4K3 w - - 0 1")
        board.push_san("Rxd5")
        self.assertEqual(board.rook_teleport, chess.D5)
        move = board.parse_san("R@f2")
        self.assertEqual(move, chess.Move.from_uci("R@f2"))
        self.assertEqual(board.san(move), "R@f2")

    def test_capture_does_not_trigger_twice_if_declined(self):
        board = chess.Board("4k3/8/8/3p4/3R4/8/8/4K3 w - - 0 1")
        board.push(chess.Move.from_uci("d4d5"))
        board.push(chess.Move.from_uci("R@f2"))
        board.push(chess.Move.null())
        self.assertIsNone(board.rook_teleport)

    def test_push_pop_restores_pending_state(self):
        board = chess.Board("4k3/8/8/3p4/3R4/8/8/4K3 w - - 0 1")
        fen0 = board.fen()
        board.push(chess.Move.from_uci("d4d5"))
        fen1 = board.fen()
        board.push(chess.Move.from_uci("R@f2"))
        board.pop()
        self.assertEqual(board.fen(), fen1)
        board.pop()
        self.assertEqual(board.fen(), fen0)

    def test_pinned_rook_capture_without_resolving_teleport_is_illegal(self):
        # Rd4 is pinned to Ka1 by Bg7. Rxh4 would expose the king, and the only
        # teleport squares (next to the queen on h1) do not block the diagonal.
        board = chess.Board("4k3/6b1/8/8/3R3r/8/8/K6Q w - - 0 1")
        self.assertNotIn(chess.Move.from_uci("d4h4"), board.legal_moves)
        self.assertFalse(board.is_legal(chess.Move.from_uci("d4h4")))

    def test_pinned_rook_capture_with_resolving_teleport_is_legal(self):
        # Without the queen the anchor is the king on a1: the rook can teleport
        # to b2 and block the diagonal.
        board = chess.Board("4k3/6b1/8/8/3R3r/8/8/K7 w - - 0 1")
        move = chess.Move.from_uci("d4h4")
        self.assertIn(move, board.legal_moves)
        board.push(move)
        legal = {m.uci() for m in board.legal_moves}
        self.assertIn("R@b2", legal)
        self.assertNotIn("0000", legal)  # Cannot decline while in check.

    def test_epd_round_trip(self):
        board = chess.Board("4k3/8/8/3p4/3R4/8/8/4K3 w - - 0 1")
        board.push(chess.Move.from_uci("d4d5"))
        epd = board.epd()
        self.assertEqual(epd, '4k3/8/8/3R4/8/8/8/4K3 w - - rt "d5";')

        restored = chess.Board()
        restored.set_epd(epd)
        self.assertEqual(restored.rook_teleport, chess.D5)
        self.assertEqual(restored, board)

        # Move operands are parsed in the pending-teleport position.
        epd = board.epd({"pv": [chess.Move.from_uci("R@d2"), chess.Move.from_uci("e8e7")]})
        restored = chess.Board()
        operations = restored.set_epd(epd)
        self.assertEqual(operations["pv"], [chess.Move.from_uci("R@d2"), chess.Move.from_uci("e8e7")])
        self.assertEqual(restored.rook_teleport, chess.D5)

    def test_epd_combined_with_blast(self):
        board = chess.Board("4k3/8/8/3p4/3R4/8/8/4K3 w - - 0 1 bu=b")
        board.push(chess.Move.from_uci("d4d5"))
        restored = chess.Board()
        restored.set_epd(board.epd())
        self.assertTrue(restored.blast_used[chess.BLACK])
        self.assertFalse(restored.blast_used[chess.WHITE])
        self.assertEqual(restored.rook_teleport, chess.D5)

    def test_blast_not_available_while_teleport_pending(self):
        board = chess.Board("4k3/8/8/3p4/3R4/8/8/4K3 w - - 0 1")
        board.push(chess.Move.from_uci("d4d5"))
        blast = chess.Move.from_uci("K@e1")
        self.assertNotIn(blast, board.legal_moves)
        self.assertFalse(board.is_pseudo_legal(blast))


if __name__ == "__main__":
    unittest.main()
