/* Power-up chess engine core (C port of chess/__init__.py rules).
 *
 * The Python package `chess` is the reference implementation; this code
 * mirrors it exactly, including quirks, and is validated against it by
 * engine/tests/verify_movegen.py.
 */
#ifndef PUP_H
#define PUP_H

#include <stdint.h>

typedef uint64_t bb;

enum { NONE = 0, PAWN = 1, KNIGHT, BISHOP, ROOK, QUEEN, KING };
enum { BLACK = 0, WHITE = 1 };
enum { MV_NORMAL = 0, MV_BLAST, MV_TELEPORT, MV_NULL, MV_CASTLE };

typedef struct {
    uint8_t from, to, promo, flag;
} Move;

typedef struct {
    bb pc[7];          /* by piece type, both colours; pc[0] unused */
    bb co[2];          /* by colour */
    bb castling;       /* rook squares with castling rights (python-chess style) */
    int8_t turn;
    int8_t ep;         /* en passant square or -1 */
    int8_t rt;         /* pending rook teleport square or -1 */
    int8_t kj;         /* pending knight jump square or -1 */
    int8_t bu[2];      /* blast used, by colour */
    int16_t half, full;
} Board;

#define MAX_MOVES 256

void pup_init(void);
int board_from_fen(Board *b, const char *fen);   /* 0 on success */
void board_to_fen(const Board *b, char *out);    /* python Board.fen() */
int gen_legal(const Board *b, Move *out);
void make_move(Board *b, Move m);
int is_check(const Board *b);
int is_capture(const Board *b, Move m);
int piece_at(const Board *b, int sq);
void move_to_uci(Move m, char *out);
int move_from_uci(const Board *b, const char *uci, Move *out); /* 0 if legal */
static inline int pending(const Board *b) { return b->rt >= 0 || b->kj >= 0; }

int king_attacked(const Board *b, int color);
int legal_ep(const Board *b);
int insufficient_material(const Board *b);

uint64_t perft(const Board *b, int depth);
uint64_t perft_turns(const Board *b, int depth);

/* Search (port of bots/__init__.py Searcher) */
#define MATE 100000
typedef struct {
    int depth, qdepth;
    uint64_t nodes;
    int use_tb;        /* probe endgame tables at nodes with <= 4 pieces */
} Searcher;
int evaluate(const Board *b);
int root_scores(Searcher *s, const Board *b, int margin, Move *moves, int *scores);

/* Endgame tables (tb.c) */
#define TB_WIN_SCORE 10000
int tb_init(const char *dir);              /* returns number of tables found */
int tb_available(void);
int tb_probe(const Board *b, int *score);  /* 1 if covered; score: 10000-dtm win, -10000+dtm loss, 0 draw */
int tb_generate(const char *dir, int max_pieces, const char *only, int verbose);
const char *tb_class_name(int i);

#endif
