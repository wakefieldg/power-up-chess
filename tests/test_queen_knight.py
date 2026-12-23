import unittest

import powerup_chess as chess


KNIGHT_JUMPS_D4 = {"b3", "b5", "c2", "c6", "e2", "e6", "f3", "f5"}


def queen_targets(board, square):
    return {chess.square_name(m.to_square) for m in board.legal_moves if m.from_square == square}


class QueenKnightMoveTestCase(unittest.TestCase):
    def test_queen_generates_knight_moves(self):
        board = chess.Board("4k3/8/8/8/3Q4/8/8/4K3 w - - 0 1")
        self.assertTrue(KNIGHT_JUMPS_D4 <= queen_targets(board, chess.D4))

    def test_queen_keeps_slider_moves(self):
        board = chess.Board("4k3/8/8/8/3Q4/8/8/4K3 w - - 0 1")
        targets = queen_targets(board, chess.D4)
        self.assertTrue({"d8", "a4", "h4", "a1", "g7", "d1"} <= targets)

    def test_queen_knight_jumps_over_blockers(self):
        # Ring of own pawns around the queen: slider moves are blocked, jumps are not.
        board = chess.Board("4k3/8/8/2PPP3/2PQP3/2PPP3/8/4K3 w - - 0 1")
        targets = queen_targets(board, chess.D4)
        self.assertEqual(targets, KNIGHT_JUMPS_D4)

    def test_queen_knight_captures_enemy(self):
        board = chess.Board("4k3/8/8/5p2/3Q4/8/8/4K3 w - - 0 1")
        move = chess.Move.from_uci("d4f5")
        self.assertIn(move, board.legal_moves)
        self.assertTrue(board.is_capture(move))
        board.push(move)
        self.assertIsNone(board.piece_at(chess.D4))
        self.assertEqual(board.piece_at(chess.F5), chess.Piece(chess.QUEEN, chess.WHITE))

    def test_queen_cannot_knight_capture_own_piece(self):
        board = chess.Board("4k3/8/8/5P2/3Q4/8/8/4K3 w - - 0 1")
        self.assertNotIn(chess.Move.from_uci("d4f5"), board.legal_moves)

    def test_queen_gives_check_with_knight_jump(self):
        board = chess.Board("8/8/4k3/8/3Q4/8/8/4K3 b - - 0 1")
        self.assertTrue(board.is_check())
        self.assertIn(chess.D4, board.checkers())

    def test_king_cannot_step_into_queen_knight_attack(self):
        # Queen e4 knight-attacks f6 and g5 (and c3, c5, d2, d6, f2, g3).
        board = chess.Board("8/6k1/8/8/4Q3/8/8/K7 b - - 0 1")
        self.assertTrue(board.attacks_mask(chess.E4) & chess.BB_F6)
        self.assertNotIn(chess.Move.from_uci("g7f6"), board.legal_moves)
        self.assertIn(chess.Move.from_uci("g7h6"), board.legal_moves)

    def test_knight_checking_queen_can_be_captured(self):
        # Qd4 checks the king on e6 with a knight jump; the rook captures it.
        board = chess.Board("3r4/8/4k3/8/3Q4/8/8/4K3 b - - 0 1")
        self.assertTrue(board.is_check())
        self.assertIn(chess.Move.from_uci("d8d4"), board.legal_moves)
        for move in board.legal_moves:
            board.push(move)
            self.assertFalse(board.was_into_check())
            board.pop()

    def test_pinned_queen_cannot_knight_off_pin(self):
        # White queen on e2 pinned along the e-file by the rook on e8.
        board = chess.Board("4r2k/8/8/8/8/8/4Q3/4K3 w - - 0 1")
        targets = queen_targets(board, chess.E2)
        self.assertTrue({"e3", "e8"} <= targets)
        self.assertFalse({"c1", "c3", "d4", "f4", "g3", "g1"} & targets)

    def test_queen_knight_move_can_block_or_capture_checker(self):
        # Rook on e8 checks the king on e1; queen on c2 can jump to e3 (block)
        # or... knights from c2 reach e1,e3,a1,a3,b4,d4.
        board = chess.Board("4r2k/8/8/8/8/8/2Q5/4K3 w - - 0 1")
        self.assertTrue(board.is_check())
        self.assertIn(chess.Move.from_uci("c2e3"), board.legal_moves)
        self.assertNotIn(chess.Move.from_uci("c2d4"), board.legal_moves)

    def test_queen_knight_move_uci_san_roundtrip(self):
        board = chess.Board("4k3/8/8/8/3Q4/8/8/4K3 w - - 0 1")
        move = board.parse_san("Qf5")
        self.assertEqual(move, chess.Move.from_uci("d4f5"))
        self.assertEqual(board.san(move), "Qf5+" if board.gives_check(move) else "Qf5")

    def test_black_queen_knight_moves(self):
        board = chess.Board("4k3/8/8/8/3q4/8/8/4K3 b - - 0 1")
        self.assertTrue(KNIGHT_JUMPS_D4 <= queen_targets(board, chess.D4))

    def test_no_queen_knight_moves_for_other_pieces(self):
        board = chess.Board("4k3/8/8/8/3R4/8/8/4K3 w - - 0 1")
        self.assertFalse({"b3", "f5", "e6"} & queen_targets(board, chess.D4))


if __name__ == "__main__":
    unittest.main()
