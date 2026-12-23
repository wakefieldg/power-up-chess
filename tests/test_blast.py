import unittest

import powerup_chess as chess

class KingBlastTestCase(unittest.TestCase):
    def test_basic_blast(self):
        board = chess.Board("4k3/8/8/3p4/3K3p/4P3/8/8 w - - 0 1")
        self.assertEqual([m.uci() for m in board.legal_moves if m.drop == chess.KING], ["K@d4"])
        board.push(chess.Move.from_uci("K@d4"))
        # All adjacent pieces (both colors) removed, king stays.
        self.assertEqual(board.board_fen(), "4k3/8/8/8/3K3p/8/8/8")
        self.assertTrue(board.blast_used[chess.WHITE])
        self.assertFalse(board.blast_used[chess.BLACK])
        self.assertEqual(board.turn, chess.BLACK)

    def test_once_per_game(self):
        board = chess.Board("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        board.push(chess.Move.from_uci("K@e1"))
        self.assertNotIn("K@e1", [m.uci() for m in board.legal_moves])
        self.assertIn("K@e8", [m.uci() for m in board.legal_moves])
        board.push(chess.Move.from_uci("K@e8"))
        self.assertNotIn("K@e1", [m.uci() for m in board.legal_moves])
        self.assertNotIn("K@e8", [m.uci() for m in board.legal_moves])
        board.pop()
        board.pop()
        self.assertIn("K@e1", [m.uci() for m in board.legal_moves])

    def test_san_and_parse(self):
        board = chess.Board("4k3/8/8/3p4/3K4/8/8/8 w - - 0 1")
        move = next(m for m in board.legal_moves if m.drop == chess.KING)
        self.assertEqual(board.san(move), "Kd4!")
        self.assertEqual(board.parse_san("Kd4!"), move)
        self.assertEqual(board.variation_san([move]), "1. Kd4!")

    def test_fen_roundtrip(self):
        board = chess.Board("4k3/8/8/3p4/3K3p/4P3/8/8 w - - 0 1")
        board.push(chess.Move.from_uci("K@d4"))
        fen = board.fen()
        self.assertIn("bu=w", fen)
        restored = chess.Board(fen)
        self.assertEqual(restored.blast_used, [False, True])
        self.assertEqual(restored.fen(), fen)

    def test_safety_shield(self):
        # Blast that removes own adjacent shield and exposes the king is illegal.
        board = chess.Board("4r3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        self.assertNotIn("K@e1", [m.uci() for m in board.legal_moves])
        # Non-adjacent shield does not matter.
        board = chess.Board("4r3/8/8/4P3/8/8/8/4K3 w - - 0 1")
        self.assertIn("K@e1", [m.uci() for m in board.legal_moves])

    def test_check_evasion(self):
        # Contact checker can be captured by the blast.
        board = chess.Board("4k3/8/8/8/8/8/8/3rK3 w - - 0 1")
        self.assertTrue(board.is_check())
        self.assertIn("K@e1", [m.uci() for m in board.legal_moves])
        board.push(chess.Move.from_uci("K@e1"))
        self.assertFalse(board.is_check())
        self.assertIsNone(board.piece_at(chess.D1))
        # Far checker can not be resolved by the blast.
        board = chess.Board("4r3/8/8/8/8/8/8/4K3 w - - 0 1")
        self.assertNotIn("K@e1", [m.uci() for m in board.legal_moves])

    def test_blast_saves_from_checkmate(self):
        board = chess.Board("6k1/1p6/6K1/8/8/8/8/7Q w - - 0 1")
        board.push_san("Qh7+")
        self.assertFalse(board.is_checkmate())
        self.assertIn("K@g8", [m.uci() for m in board.legal_moves])
        # Once the blast is spent, it is checkmate.
        board = chess.Board("6k1/1p6/6K1/8/8/8/8/7Q w - - 0 1 bu=b")
        board.push_san("Qh7+")
        self.assertTrue(board.is_checkmate())

    def test_mirror(self):
        board = chess.Board("4k3/8/8/3p4/3K3p/4P3/8/8 w - - 0 1")
        board.push(chess.Move.from_uci("K@d4"))
        mirrored = board.mirror()
        self.assertTrue(mirrored.blast_used[chess.BLACK])
        self.assertFalse(mirrored.blast_used[chess.WHITE])
        self.assertEqual(mirrored.mirror(), board)

    def test_copy_and_stack(self):
        board = chess.Board("4k3/8/8/3p4/3K3p/4P3/8/8 w - - 0 1")
        fen = board.fen()
        move = chess.Move.from_uci("K@d4")
        board.push(move)
        self.assertTrue(board.copy().blast_used[chess.WHITE])
        board.pop()
        self.assertEqual(board.fen(), fen)
        self.assertFalse(board.blast_used[chess.WHITE])

    def test_predicates(self):
        board = chess.Board("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        move = chess.Move.from_uci("K@e1")
        self.assertTrue(board.is_king_blast(move))
        self.assertTrue(board.is_pseudo_legal(move))
        self.assertTrue(board.is_legal(move))
        self.assertTrue(board.is_capture(move))
        self.assertTrue(board.is_zeroing(move))
        board.push(move)
        self.assertFalse(board.is_legal(move))
        self.assertFalse(board.is_pseudo_legal(move))

    def test_transposition_key(self):
        board = chess.Board("4k3/8/8/8/8/8/8/4K3 w - - 0 1")
        key = board._transposition_key()
        board.push(chess.Move.from_uci("K@e1"))
        board.pop()
        self.assertEqual(board._transposition_key(), key)

    def test_epd_round_trip(self):
        board = chess.Board("4k3/8/8/8/8/8/8/4K3 w - - 0 1")
        self.assertEqual(board.epd(), "4k3/8/8/8/8/8/8/4K3 w - -")  # Unchanged when unused.

        board.push(chess.Move.from_uci("K@e1"))
        board.push(chess.Move.from_uci("K@e8"))
        epd = board.epd({"bm": chess.Move.from_uci("e1e2")})
        self.assertEqual(epd, '4k3/8/8/8/8/8/8/4K3 w - - bu "wb"; bm Ke2;')

        restored = chess.Board()
        operations = restored.set_epd(epd)
        self.assertEqual(restored.blast_used, [True, True])
        self.assertEqual(operations["bm"], [chess.Move.from_uci("e1e2")])
        self.assertEqual(restored.epd(), board.epd())  # Move counters are not part of EPD.
        self.assertFalse(restored.blast_available(chess.WHITE))
        # The fen() extension field is not duplicated.
        self.assertEqual(board.fen().count("bu="), 1)


if __name__ == "__main__":
    unittest.main()
