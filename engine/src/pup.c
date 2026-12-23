/* Power-up chess engine core: board, move generation, make-move, FEN,
 * perft and the baseline alpha-beta search.
 *
 * Every rule mirrors chess/__init__.py (the reference). Comments name the
 * Python function each part ports. Quirks are reproduced on purpose so that
 * legal move lists and resulting FENs are identical.
 */
#include "pup.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define BIT(s) (1ULL << (s))
#define FILE_OF(s) ((s) & 7)
#define RANK_OF(s) ((s) >> 3)
#define RANK_1 0x00000000000000FFULL
#define RANK_2 0x000000000000FF00ULL
#define RANK_4 0x00000000FF000000ULL
#define RANK_5 0x000000FF00000000ULL
#define RANK_7 0x00FF000000000000ULL
#define RANK_8 0xFF00000000000000ULL

static bb KNIGHT_ATT[64], KING_ATT[64], PAWN_CAP[64], PAWN_ATT[2][64];
static bb BETWEEN[64][64];
static int initialized = 0;

static inline int msb(bb x) { return 63 - __builtin_clzll(x); }
static inline int popcount(bb x) { return __builtin_popcountll(x); }

static bb step_attacks(int sq, const int (*d)[2], int n) {
    bb a = 0;
    for (int i = 0; i < n; i++) {
        int f = FILE_OF(sq) + d[i][0], r = RANK_OF(sq) + d[i][1];
        if (f >= 0 && f < 8 && r >= 0 && r < 8) a |= BIT(f + 8 * r);
    }
    return a;
}

void pup_init(void) {
    if (initialized) return;
    static const int KN[8][2] = {{1, 2}, {2, 1}, {2, -1}, {1, -2}, {-1, -2}, {-2, -1}, {-2, 1}, {-1, 2}};
    static const int KG[8][2] = {{1, 0}, {1, 1}, {0, 1}, {-1, 1}, {-1, 0}, {-1, -1}, {0, -1}, {1, -1}};
    static const int PC[4][2] = {{1, 1}, {-1, 1}, {1, -1}, {-1, -1}};
    static const int PW[2][2] = {{1, 1}, {-1, 1}};
    static const int PB[2][2] = {{1, -1}, {-1, -1}};
    for (int s = 0; s < 64; s++) {
        KNIGHT_ATT[s] = step_attacks(s, KN, 8);
        KING_ATT[s] = step_attacks(s, KG, 8);
        PAWN_CAP[s] = step_attacks(s, PC, 4);   /* BB_PAWN_CAPTURES: forward and backward */
        PAWN_ATT[WHITE][s] = step_attacks(s, PW, 2);
        PAWN_ATT[BLACK][s] = step_attacks(s, PB, 2);
    }
    for (int a = 0; a < 64; a++)
        for (int b = 0; b < 64; b++) {
            BETWEEN[a][b] = 0;
            int df = FILE_OF(b) - FILE_OF(a), dr = RANK_OF(b) - RANK_OF(a);
            if (a == b) continue;
            if (!(df == 0 || dr == 0 || df == dr || df == -dr)) continue;
            int sf = (df > 0) - (df < 0), sr = (dr > 0) - (dr < 0);
            int f = FILE_OF(a) + sf, r = RANK_OF(a) + sr;
            while (f + 8 * r != b) {
                BETWEEN[a][b] |= BIT(f + 8 * r);
                f += sf;
                r += sr;
            }
        }
    initialized = 1;
}

/* ---- attacks ------------------------------------------------------------ */

static inline bb slide(int sq, bb occ, int df, int dr) {
    bb a = 0;
    int f = FILE_OF(sq) + df, r = RANK_OF(sq) + dr;
    while (f >= 0 && f < 8 && r >= 0 && r < 8) {
        bb s = BIT(f + 8 * r);
        a |= s;
        if (occ & s) break;
        f += df;
        r += dr;
    }
    return a;
}

static inline bb rook_att(int sq, bb occ) {
    return slide(sq, occ, 1, 0) | slide(sq, occ, -1, 0) | slide(sq, occ, 0, 1) | slide(sq, occ, 0, -1);
}

static inline bb diag_att(int sq, bb occ) {
    return slide(sq, occ, 1, 1) | slide(sq, occ, 1, -1) | slide(sq, occ, -1, 1) | slide(sq, occ, -1, -1);
}

/* BaseBoard._bishop_bounce_attacks_mask */
static bb bounce_att(int sq, bb occ) {
    static const int D[4][2] = {{1, 1}, {1, -1}, {-1, 1}, {-1, -1}};
    bb att = 0;
    int f0 = FILE_OF(sq), r0 = RANK_OF(sq);
    for (int i = 0; i < 4; i++) {
        int df = D[i][0], dr = D[i][1];
        bb visited = 0;
        int f = f0 + df, r = r0 + dr;
        while (f >= 0 && f < 8 && r >= 0 && r < 8) {
            bb s = BIT(f + 8 * r);
            if (visited & s) break;
            visited |= s;
            att |= s;
            if (occ & s) break;
            if (f == 0 || f == 7) df = -df;
            if (r == 0 || r == 7) dr = -dr;
            f += df;
            r += dr;
        }
    }
    return att;
}

int piece_at(const Board *b, int sq) {
    bb s = BIT(sq);
    if (!((b->co[0] | b->co[1]) & s)) return NONE;
    for (int t = PAWN; t <= KING; t++)
        if (b->pc[t] & s) return t;
    return NONE;
}

static inline bb occupied(const Board *b) { return b->co[0] | b->co[1]; }

/* BaseBoard.attacks_mask */
static bb attacks_mask(const Board *b, int sq) {
    bb s = BIT(sq), occ = occupied(b);
    if (s & b->pc[PAWN]) return PAWN_CAP[sq];
    if (s & b->pc[KNIGHT]) return KNIGHT_ATT[sq];
    if (s & b->pc[KING]) return KING_ATT[sq];
    bb a = 0;
    if (s & b->pc[BISHOP]) a = bounce_att(sq, occ);
    else if (s & b->pc[QUEEN]) a = diag_att(sq, occ);
    if (s & (b->pc[ROOK] | b->pc[QUEEN])) a |= rook_att(sq, occ);
    if (s & b->pc[QUEEN]) a |= KNIGHT_ATT[sq];
    return a;
}

/* BaseBoard.attackers_mask */
static bb attackers(const Board *b, int color, int sq, bb occ) {
    bb qr = b->pc[QUEEN] | b->pc[ROOK], qb = b->pc[QUEEN] | b->pc[BISHOP];
    bb a = (KING_ATT[sq] & b->pc[KING]) | (KNIGHT_ATT[sq] & (b->pc[KNIGHT] | b->pc[QUEEN])) |
           (rook_att(sq, occ) & qr) | (diag_att(sq, occ) & qb) | (PAWN_CAP[sq] & b->pc[PAWN]);
    if (b->pc[BISHOP]) a |= bounce_att(sq, occ ^ BIT(sq)) & b->pc[BISHOP];
    return a & b->co[color];
}

/* any king of `color` attacked by the other side */
int king_attacked(const Board *b, int color) {
    bb kings = b->pc[KING] & b->co[color], occ = occupied(b);
    while (kings) {
        int k = msb(kings);
        kings ^= BIT(k);
        if (attackers(b, color ^ 1, k, occ)) return 1;
    }
    return 0;
}

int is_check(const Board *b) { return king_attacked(b, b->turn); }
static int was_into_check(const Board *b) { return king_attacked(b, b->turn ^ 1); }

/* ---- board edits -------------------------------------------------------- */

static int remove_piece(Board *b, int sq) {
    int t = piece_at(b, sq);
    if (t) {
        bb m = ~BIT(sq);
        b->pc[t] &= m;
        b->co[0] &= m;
        b->co[1] &= m;
    }
    return t;
}

static void set_piece(Board *b, int sq, int t, int color) {
    remove_piece(b, sq);
    b->pc[t] |= BIT(sq);
    b->co[color] |= BIT(sq);
}

/* Board._knight_capture_exposes_king */
static int knight_exposes(const Board *b, int from, int to) {
    bb occ = occupied(b) ^ BIT(from);
    bb kings = b->pc[KING] & b->co[b->turn];
    while (kings) {
        int k = msb(kings);
        kings ^= BIT(k);
        if (attackers(b, b->turn ^ 1, k, occ) & ~BIT(to)) return 1;
    }
    return 0;
}

/* Board._has_knight_continuation */
static int knight_continuation(const Board *b, int sq) {
    bb t = KNIGHT_ATT[sq] & b->co[b->turn ^ 1] & ~b->pc[KING];
    while (t) {
        int to = msb(t);
        t ^= BIT(to);
        if (!knight_exposes(b, sq, to)) return 1;
    }
    return 0;
}

/* Board.push */
void make_move(Board *b, Move m) {
    int us = b->turn, them = us ^ 1;
    int ep_prev = b->ep;
    b->ep = -1;
    b->kj = -1;
    b->half++;
    if (us == BLACK) b->full++;

    if (m.flag == MV_NULL) {
        b->rt = -1;
        b->turn = them;
        return;
    }
    if (m.flag == MV_BLAST) {
        b->half = 0;
        bb blast = KING_ATT[m.from] & occupied(b);
        while (blast) {
            int s = msb(blast);
            blast ^= BIT(s);
            remove_piece(b, s);
        }
        b->bu[us] = 1;
        b->turn = them;
        return;
    }
    if (m.flag == MV_TELEPORT) {
        remove_piece(b, b->rt);
        set_piece(b, m.to, ROOK, us);
        b->rt = -1;
        b->turn = them;
        return;
    }

    int to = m.to;
    if (m.flag == MV_CASTLE) /* _to_chess960: e1g1 -> e1h1, e1c1 -> e1a1 */
        to = (FILE_OF(m.to) == 6) ? m.from + 3 : m.from - 4;

    bb touched = BIT(m.from) ^ BIT(to);
    if ((touched & b->pc[PAWN]) || (touched & b->co[them])) b->half = 0;

    int piece = remove_piece(b, m.from);
    int captured = piece_at(b, to);

    b->castling &= ~BIT(to) & ~BIT(m.from);
    if (piece == KING) b->castling &= ~(us == WHITE ? RANK_1 : RANK_8);

    if (piece == PAWN) {
        int diff = to - m.from;
        if (diff == 16 && RANK_OF(m.from) == 1) b->ep = m.from + 8;
        else if (diff == -16 && RANK_OF(m.from) == 6) b->ep = m.from - 8;
        else if (to == ep_prev && (diff == 7 || diff == 9 || diff == -7 || diff == -9) && !captured)
            captured = remove_piece(b, to + (us == WHITE ? -8 : 8));
    }
    if (m.promo) piece = m.promo;

    int castling = piece == KING && (b->co[us] & BIT(to));
    if (castling) {
        int a_side = FILE_OF(to) < FILE_OF(m.from);
        int rank = us == WHITE ? 0 : 56;
        remove_piece(b, to);
        set_piece(b, rank + (a_side ? 2 : 6), KING, us);
        set_piece(b, rank + (a_side ? 3 : 5), ROOK, us);
    } else {
        set_piece(b, to, piece, us);
    }

    if (piece == ROOK && captured && !castling && !m.promo) {
        b->rt = to;
        if (us == BLACK) b->full--;
        return;
    }
    if (piece == KNIGHT && captured && !castling && !king_attacked(b, them) && knight_continuation(b, to)) {
        b->kj = to;
        if (us == BLACK) b->full--;
        return;
    }
    b->turn = them;
}

/* ---- move generation ---------------------------------------------------- */

static inline void add(Move *out, int *n, int from, int to, int promo, int flag) {
    out[*n].from = from;
    out[*n].to = to;
    out[*n].promo = promo;
    out[*n].flag = flag;
    (*n)++;
}

/* Board._is_into_check_slow */
static int into_check_slow(const Board *b, Move m) {
    if (m.flag == MV_CASTLE && is_check(b)) return 1;
    Board c = *b;
    make_move(&c, m);
    if (c.rt >= 0) return 0;
    if (c.kj >= 0) return is_check(&c);
    return was_into_check(&c);
}

static int gen_teleports(const Board *b, Move *out) {
    int n = 0;
    bb own = b->co[b->turn];
    int anchor = -1;
    if (b->pc[QUEEN] & own) anchor = msb(b->pc[QUEEN] & own);
    else if (b->pc[KING] & own) anchor = msb(b->pc[KING] & own);
    if (anchor < 0) return 0;
    bb d = KING_ATT[anchor] & ~occupied(b);
    while (d) {
        int s = msb(d);
        d ^= BIT(s);
        add(out, &n, s, s, 0, MV_TELEPORT);
    }
    return n;
}

/* Board._rook_capture_has_legal_outcome */
static int rook_capture_ok(const Board *b, Move m) {
    Board c = *b;
    make_move(&c, m);
    if (!is_check(&c)) return 1;
    Move tp[16];
    int n = gen_teleports(&c, tp);
    for (int i = 0; i < n; i++) {
        Board d = c;
        make_move(&d, tp[i]);
        if (!was_into_check(&d)) return 1;
    }
    return 0;
}

/* Board.generate_castling_moves (standard chess, king on e1/e8) */
static int attacked_for_king(const Board *b, bb path, bb occ) {
    while (path) {
        int s = msb(path);
        path ^= BIT(s);
        if (attackers(b, b->turn ^ 1, s, occ)) return 1;
    }
    return 0;
}

static void gen_castling(const Board *b, Move *out, int *n) {
    int us = b->turn;
    bb backrank = us == WHITE ? RANK_1 : RANK_8;
    bb cand = b->castling & backrank;
    if (!cand) return;
    bb king = b->co[us] & b->pc[KING] & backrank;
    king &= -king;
    if (!king) return;
    int ks = msb(king);
    bb occ = occupied(b);
    while (cand) {
        int rs = msb(cand);
        cand ^= BIT(rs);
        bb rook = BIT(rs);
        int a_side = rs < ks;
        int rank = us == WHITE ? 0 : 56;
        int kto = rank + (a_side ? 2 : 6), rto = rank + (a_side ? 3 : 5);
        bb kpath = BETWEEN[ks][kto], rpath = BETWEEN[rs][rto];
        if ((occ ^ king ^ rook) & (kpath | rpath | BIT(kto) | BIT(rto))) continue;
        if (attacked_for_king(b, kpath | king, occ ^ king)) continue;
        if (attacked_for_king(b, BIT(kto), occ ^ king ^ rook ^ BIT(rto))) continue;
        /* _from_chess960: only a king on e1/e8 gets the king-two-squares encoding */
        if (ks == rank + 4 && (rs == rank + 7 || rs == rank))
            add(out, n, ks, rs == rank + 7 ? rank + 6 : rank + 2, 0, MV_CASTLE);
    }
}

/* Board._generate_moves (pseudo-legal, normal state) */
static int gen_pseudo(const Board *b, Move *out) {
    int n = 0, us = b->turn, them = us ^ 1;
    bb own = b->co[us], occ = occupied(b);

    /* generate_king_blast */
    bb kings = b->pc[KING] & own;
    if (!b->bu[us] && kings && !(kings & (kings - 1)) && b->rt < 0 && b->kj < 0) {
        int k = msb(kings);
        add(out, &n, k, k, 0, MV_BLAST);
    }

    bb pieces = own & ~b->pc[PAWN];
    while (pieces) {
        int from = msb(pieces);
        pieces ^= BIT(from);
        bb mv = attacks_mask(b, from) & ~own;
        while (mv) {
            int to = msb(mv);
            mv ^= BIT(to);
            add(out, &n, from, to, 0, MV_NORMAL);
        }
    }
    gen_castling(b, out, &n);

    bb pawns = b->pc[PAWN] & own;
    if (!pawns) return n;
    bb promo_rank = us == WHITE ? RANK_8 : RANK_1;
    bb targets = b->co[them];
    bb p = pawns;
    while (p) {
        int from = msb(p);
        p ^= BIT(from);
        bb mv = PAWN_CAP[from] & targets;
        while (mv) {
            int to = msb(mv);
            mv ^= BIT(to);
            if (BIT(to) & promo_rank) {
                add(out, &n, from, to, QUEEN, MV_NORMAL);
                add(out, &n, from, to, ROOK, MV_NORMAL);
                add(out, &n, from, to, BISHOP, MV_NORMAL);
                add(out, &n, from, to, KNIGHT, MV_NORMAL);
            } else {
                add(out, &n, from, to, 0, MV_NORMAL);
            }
        }
    }
    bb single, dbl;
    if (us == WHITE) {
        single = (pawns << 8) & ~occ;
        dbl = (((pawns & RANK_2) << 8) & ~occ) << 8 & ~occ & RANK_4;
    } else {
        single = (pawns >> 8) & ~occ;
        dbl = (((pawns & RANK_7) >> 8) & ~occ) >> 8 & ~occ & RANK_5;
    }
    while (single) {
        int to = msb(single);
        single ^= BIT(to);
        int from = to + (us == BLACK ? 8 : -8);
        if (BIT(to) & promo_rank) {
            add(out, &n, from, to, QUEEN, MV_NORMAL);
            add(out, &n, from, to, ROOK, MV_NORMAL);
            add(out, &n, from, to, BISHOP, MV_NORMAL);
            add(out, &n, from, to, KNIGHT, MV_NORMAL);
        } else {
            add(out, &n, from, to, 0, MV_NORMAL);
        }
    }
    while (dbl) {
        int to = msb(dbl);
        dbl ^= BIT(to);
        add(out, &n, to + (us == BLACK ? 16 : -16), to, 0, MV_NORMAL);
    }
    /* generate_pseudo_legal_ep */
    if (b->ep > 0 && !(occ & BIT(b->ep))) {
        bb cap = pawns & PAWN_ATT[them][b->ep] & (us == WHITE ? RANK_5 : RANK_4);
        while (cap) {
            int from = msb(cap);
            cap ^= BIT(from);
            add(out, &n, from, b->ep, 0, MV_NORMAL);
        }
    }
    return n;
}

/* Board._is_rook_capture (rooks never capture en passant) */
static inline int is_rook_capture(const Board *b, Move m) {
    return m.flag == MV_NORMAL && (b->pc[ROOK] & b->co[b->turn] & BIT(m.from)) && (b->co[b->turn ^ 1] & BIT(m.to));
}

/* Board.generate_legal_moves */
int gen_legal(const Board *b, Move *out) {
    int n = 0;
    if (b->rt >= 0) {
        Move tp[16];
        int k = gen_teleports(b, tp);
        for (int i = 0; i < k; i++)
            if (!into_check_slow(b, tp[i])) out[n++] = tp[i];
        if (!is_check(b)) add(out, &n, 0, 0, 0, MV_NULL);
        return n;
    }
    if (b->kj >= 0) {
        int sq = b->kj;
        if (b->pc[KNIGHT] & b->co[b->turn] & BIT(sq)) {
            bb t = KNIGHT_ATT[sq] & b->co[b->turn ^ 1] & ~b->pc[KING];
            while (t) {
                int to = msb(t);
                t ^= BIT(to);
                if (!knight_exposes(b, sq, to)) add(out, &n, sq, to, 0, MV_NORMAL);
            }
        }
        if (!is_check(b)) add(out, &n, 0, 0, 0, MV_NULL);
        return n;
    }
    Move ps[MAX_MOVES];
    int k = gen_pseudo(b, ps);
    for (int i = 0; i < k; i++) {
        Move m = ps[i];
        int legal = is_rook_capture(b, m) ? rook_capture_ok(b, m) : !into_check_slow(b, m);
        if (legal) out[n++] = m;
    }
    return n;
}

/* Board.is_capture */
int is_capture(const Board *b, Move m) {
    if (m.flag == MV_TELEPORT || m.flag == MV_NULL) return 0;
    if (m.flag == MV_BLAST) return (KING_ATT[m.from] & occupied(b)) != 0;
    if (m.flag == MV_CASTLE) return 0;
    bb touched = BIT(m.from) ^ BIT(m.to);
    if (touched & b->co[b->turn ^ 1]) return 1;
    /* is_en_passant */
    int diff = m.to - m.from;
    return b->ep >= 0 && m.to == b->ep && (b->pc[PAWN] & BIT(m.from)) &&
           (diff == 7 || diff == 9 || diff == -7 || diff == -9) && !(occupied(b) & BIT(m.to));
}

/* Board.has_insufficient_material / is_insufficient_material */
#define BB_DARK 0xAA55AA55AA55AA55ULL
#define BB_LIGHT 0x55AA55AA55AA55AAULL
static int insufficient_for(const Board *b, int color) {
    bb own = b->co[color], other = b->co[color ^ 1];
    if (own & (b->pc[PAWN] | b->pc[ROOK] | b->pc[QUEEN])) return 0;
    if (own & b->pc[KNIGHT])
        return popcount(own) <= 2 && !(other & ~b->pc[KING] & ~b->pc[QUEEN]);
    if (own & b->pc[BISHOP]) {
        int same_color = !(b->pc[BISHOP] & BB_DARK) || !(b->pc[BISHOP] & BB_LIGHT);
        return same_color && !b->pc[PAWN] && !b->pc[KNIGHT];
    }
    return 1;
}

int insufficient_material(const Board *b) { return insufficient_for(b, WHITE) && insufficient_for(b, BLACK); }

/* ---- notation ----------------------------------------------------------- */

static const char PIECE_CH[] = " pnbrqk";

void move_to_uci(Move m, char *out) {
    if (m.flag == MV_NULL) {
        strcpy(out, "0000");
    } else if (m.flag == MV_BLAST || m.flag == MV_TELEPORT) {
        sprintf(out, "%c@%c%d", m.flag == MV_BLAST ? 'K' : 'R', 'a' + FILE_OF(m.to), RANK_OF(m.to) + 1);
    } else {
        sprintf(out, "%c%d%c%d", 'a' + FILE_OF(m.from), RANK_OF(m.from) + 1, 'a' + FILE_OF(m.to), RANK_OF(m.to) + 1);
        if (m.promo) {
            int l = strlen(out);
            out[l] = PIECE_CH[m.promo];
            out[l + 1] = 0;
        }
    }
}

int move_from_uci(const Board *b, const char *uci, Move *out) {
    Move ms[MAX_MOVES];
    int n = gen_legal(b, ms);
    char buf[8];
    for (int i = 0; i < n; i++) {
        move_to_uci(ms[i], buf);
        if (!strcmp(buf, uci)) {
            *out = ms[i];
            return 0;
        }
    }
    return -1;
}

static int parse_square(const char *s) {
    if (s[0] < 'a' || s[0] > 'h' || s[1] < '1' || s[1] > '8') return -1;
    return (s[0] - 'a') + 8 * (s[1] - '1');
}

static int unique_king(const Board *b, int color) {
    bb k = b->pc[KING] & b->co[color];
    return (k && !(k & (k - 1))) ? msb(k) : -1;
}

int board_from_fen(Board *b, const char *fen) {
    memset(b, 0, sizeof *b);
    b->ep = b->rt = b->kj = -1;
    b->full = 1;
    char buf[256];
    strncpy(buf, fen, sizeof buf - 1);
    buf[sizeof buf - 1] = 0;
    char *save, *tok = strtok_r(buf, " ", &save);
    if (!tok) return -1;
    int r = 7, f = 0;
    for (const char *p = tok; *p; p++) {
        if (*p == '/') {
            r--;
            f = 0;
        } else if (*p >= '1' && *p <= '8') {
            f += *p - '0';
        } else {
            const char *q = strchr(PIECE_CH + 1, *p | 32);
            if (!q || f > 7 || r < 0) return -1;
            set_piece(b, f + 8 * r, (int)(q - PIECE_CH), (*p >= 'a') ? BLACK : WHITE);
            f++;
        }
    }
    tok = strtok_r(NULL, " ", &save);
    b->turn = (!tok || tok[0] == 'w') ? WHITE : BLACK;
    tok = strtok_r(NULL, " ", &save);
    if (tok && strcmp(tok, "-")) {
        for (const char *p = tok; *p; p++) {
            if (*p == 'K') b->castling |= BIT(7);
            else if (*p == 'Q') b->castling |= BIT(0);
            else if (*p == 'k') b->castling |= BIT(63);
            else if (*p == 'q') b->castling |= BIT(56);
        }
    }
    /* clean_castling_rights (standard chess, empty move stack) */
    bb c = b->castling & b->pc[ROOK];
    bb wc = c & RANK_1 & b->co[WHITE] & (BIT(0) | BIT(7));
    bb bc = c & RANK_8 & b->co[BLACK] & (BIT(56) | BIT(63));
    if (unique_king(b, WHITE) != 4) wc = 0;
    if (unique_king(b, BLACK) != 60) bc = 0;
    b->castling = wc | bc;
    tok = strtok_r(NULL, " ", &save);
    if (tok && strcmp(tok, "-")) b->ep = parse_square(tok);
    tok = strtok_r(NULL, " ", &save);
    if (tok && !strchr(tok, '=')) {
        b->half = atoi(tok);
        tok = strtok_r(NULL, " ", &save);
        if (tok && !strchr(tok, '=')) {
            b->full = atoi(tok);
            tok = strtok_r(NULL, " ", &save);
        }
    }
    for (; tok; tok = strtok_r(NULL, " ", &save)) {
        if (!strncmp(tok, "bu=", 3)) {
            for (const char *p = tok + 3; *p; p++) {
                if (*p == 'w') b->bu[WHITE] = 1;
                else if (*p == 'b') b->bu[BLACK] = 1;
                else return -1;
            }
        } else if (!strncmp(tok, "rt=", 3)) {
            b->rt = parse_square(tok + 3);
            if (b->rt < 0) return -1;
        } else if (!strncmp(tok, "kj=", 3)) {
            b->kj = parse_square(tok + 3);
            if (b->kj < 0) return -1;
        }
    }
    return 0;
}

/* has_legal_en_passant */
int legal_ep(const Board *b) {
    if (b->ep < 0 || (occupied(b) & BIT(b->ep))) return 0;
    if (pending(b)) return 0;
    int us = b->turn;
    bb cap = b->pc[PAWN] & b->co[us] & PAWN_ATT[us ^ 1][b->ep] & (us == WHITE ? RANK_5 : RANK_4);
    while (cap) {
        int from = msb(cap);
        cap ^= BIT(from);
        Move m = {from, b->ep, 0, MV_NORMAL};
        if (!into_check_slow(b, m)) return 1;
    }
    return 0;
}

void board_to_fen(const Board *b, char *out) {
    char *p = out;
    for (int r = 7; r >= 0; r--) {
        int empty = 0;
        for (int f = 0; f < 8; f++) {
            int sq = f + 8 * r, t = piece_at(b, sq);
            if (!t) {
                empty++;
                continue;
            }
            if (empty) *p++ = '0' + empty, empty = 0;
            char ch = PIECE_CH[t];
            *p++ = (b->co[WHITE] & BIT(sq)) ? ch - 32 : ch;
        }
        if (empty) *p++ = '0' + empty;
        if (r) *p++ = '/';
    }
    *p++ = ' ';
    *p++ = b->turn == WHITE ? 'w' : 'b';
    *p++ = ' ';
    /* castling_xfen: rights are listed per colour whose king exists */
    char *cs = p;
    if (b->pc[KING] & b->co[WHITE]) {
        if (b->castling & BIT(7)) *p++ = 'K';
        if (b->castling & BIT(0)) *p++ = 'Q';
    }
    if (b->pc[KING] & b->co[BLACK]) {
        if (b->castling & BIT(63)) *p++ = 'k';
        if (b->castling & BIT(56)) *p++ = 'q';
    }
    if (p == cs) *p++ = '-';
    *p++ = ' ';
    if (legal_ep(b)) {
        *p++ = 'a' + FILE_OF(b->ep);
        *p++ = '1' + RANK_OF(b->ep);
    } else {
        *p++ = '-';
    }
    p += sprintf(p, " %d %d", b->half, b->full);
    if (b->bu[WHITE] || b->bu[BLACK])
        p += sprintf(p, " bu=%s%s", b->bu[WHITE] ? "w" : "", b->bu[BLACK] ? "b" : "");
    if (b->rt >= 0) p += sprintf(p, " rt=%c%d", 'a' + FILE_OF(b->rt), RANK_OF(b->rt) + 1);
    if (b->kj >= 0) p += sprintf(p, " kj=%c%d", 'a' + FILE_OF(b->kj), RANK_OF(b->kj) + 1);
    *p = 0;
}

/* ---- perft -------------------------------------------------------------- */

uint64_t perft(const Board *b, int depth) {
    Move ms[MAX_MOVES];
    int n = gen_legal(b, ms);
    if (depth <= 1) return depth == 1 ? (uint64_t)n : 1;
    uint64_t total = 0;
    for (int i = 0; i < n; i++) {
        Board c = *b;
        make_move(&c, ms[i]);
        total += perft(&c, depth - 1);
    }
    return total;
}

/* depth counts complete turns: same-side sub-plies do not use depth */
uint64_t perft_turns(const Board *b, int depth) {
    if (depth == 0) return 1;
    Move ms[MAX_MOVES];
    int n = gen_legal(b, ms);
    uint64_t total = 0;
    for (int i = 0; i < n; i++) {
        Board c = *b;
        make_move(&c, ms[i]);
        if (c.turn == b->turn) {
            Move cm[MAX_MOVES];
            if (gen_legal(&c, cm) == 0) total += depth == 1;  /* turn ended: no move left */
            else total += perft_turns(&c, depth);
        } else {
            total += perft_turns(&c, depth - 1);
        }
    }
    return total;
}

/* ---- search: port of bots/__init__.py Searcher -------------------------- */

static const int VALUE[7] = {0, 100, 300, 325, 500, 900, 0};
static int CENTRE[64];

int evaluate(const Board *b) {
    if (!CENTRE[27]) /* lazily fill: centre squares have the max bonus 3 */
        for (int sq = 0; sq < 64; sq++) {
            int df = abs(2 * FILE_OF(sq) - 7), dr = abs(2 * RANK_OF(sq) - 7);
            CENTRE[sq] = 3 - (df > dr ? df : dr) / 2;
        }
    int s = 0;
    for (int color = 0; color < 2; color++) {
        int sign = color == WHITE ? 1 : -1;
        for (int t = PAWN; t <= QUEEN; t++) {
            bb pcs = b->pc[t] & b->co[color];
            s += sign * VALUE[t] * popcount(pcs);
            if (t == KNIGHT || t == BISHOP || t == PAWN) {
                int w = t == KNIGHT ? 6 : 3;
                while (pcs) {
                    int sq = msb(pcs);
                    pcs ^= BIT(sq);
                    s += sign * w * CENTRE[sq];
                }
            }
        }
    }
    return b->turn == WHITE ? s : -s;
}

static int victim_value(const Board *b, Move m) {
    if (m.flag == MV_NULL) return 0;
    return VALUE[piece_at(b, m.to)];
}

/* _ordered: stable sort by -(victim*10 + is_capture) */
static void order_moves(const Board *b, Move *ms, int n) {
    int key[MAX_MOVES];
    for (int i = 0; i < n; i++) key[i] = victim_value(b, ms[i]) * 10 + is_capture(b, ms[i]);
    for (int i = 1; i < n; i++) {
        Move m = ms[i];
        int k = key[i], j = i - 1;
        while (j >= 0 && key[j] < k) {
            ms[j + 1] = ms[j];
            key[j + 1] = key[j];
            j--;
        }
        ms[j + 1] = m;
        key[j + 1] = k;
    }
}

static int qsearch(Searcher *s, const Board *b, Move *moves, int n, int alpha, int beta, int ply, int qd);

static int pending_q(Searcher *s, const Board *b, Move *moves, int n, int alpha, int beta, int ply, int qd) {
    int side = b->turn, best = -MATE * 2;
    for (int i = 0; i < n; i++) {
        Board c = *b;
        make_move(&c, moves[i]);
        Move cm[MAX_MOVES];
        int cn = gen_legal(&c, cm), v;
        if (!cn) {
            v = is_check(&c) ? -MATE + ply + 1 : 0;
            if (c.turn != side) v = -v;
        } else if (c.turn == side) {
            v = pending_q(s, &c, cm, cn, alpha, beta, ply + 1, qd - 1);
        } else {
            v = -qsearch(s, &c, cm, cn, -beta, -alpha, ply + 1, qd - 1 > 0 ? qd - 1 : 0);
        }
        if (v > best) best = v;
        if (v > alpha) alpha = v;
        if (alpha >= beta) break;
    }
    return best;
}

static int qsearch(Searcher *s, const Board *b, Move *moves, int n, int alpha, int beta, int ply, int qd) {
    int stand = evaluate(b);
    if (stand >= beta || qd <= 0) return stand;
    if (stand > alpha) alpha = stand;
    int best = stand, side = b->turn;
    Move caps[MAX_MOVES];
    int nc = 0;
    for (int i = 0; i < n; i++)
        if (is_capture(b, moves[i])) caps[nc++] = moves[i];
    order_moves(b, caps, nc);
    for (int i = 0; i < nc; i++) {
        Board c = *b;
        make_move(&c, caps[i]);
        Move cm[MAX_MOVES];
        int cn = gen_legal(&c, cm), v;
        if (!cn) {
            v = is_check(&c) ? -MATE + ply + 1 : 0;
            if (c.turn != side) v = -v;
        } else if (c.turn == side) {
            v = pending_q(s, &c, cm, cn, alpha, beta, ply + 1, qd - 1);
        } else {
            v = -qsearch(s, &c, cm, cn, -beta, -alpha, ply + 1, qd - 1);
        }
        if (v > best) best = v;
        if (v > alpha) alpha = v;
        if (alpha >= beta) break;
    }
    return best;
}

static int search(Searcher *s, const Board *b, int depth, int alpha, int beta, int ply) {
    s->nodes++;
    if (s->use_tb && !pending(b) && __builtin_popcountll(b->co[0] | b->co[1]) <= 4) {
        int v;
        if (tb_probe(b, &v)) {  /* exact: convert distance to mate into a mate score */
            if (v > 0) return MATE - (ply + (TB_WIN_SCORE - v));
            if (v < 0) return -MATE + ply + (v + TB_WIN_SCORE);
            return 0;
        }
    }
    Move ms[MAX_MOVES];
    int n = gen_legal(b, ms);
    if (!n) return is_check(b) ? -MATE + ply : 0;
    if (depth <= 0 && !pending(b)) return qsearch(s, b, ms, n, alpha, beta, ply, s->qdepth);
    order_moves(b, ms, n);
    int side = b->turn, best = -MATE * 2;
    for (int i = 0; i < n; i++) {
        Board c = *b;
        make_move(&c, ms[i]);
        int v = (c.turn == side) ? search(s, &c, depth, alpha, beta, ply + 1)
                                 : -search(s, &c, depth - 1, -beta, -alpha, ply + 1);
        if (v > best) best = v;
        if (v > alpha) alpha = v;
        if (alpha >= beta) break;
    }
    return best;
}

/* Searcher.root_scores: moves scoring more than `margin` below the best may
 * be reported as fail-low bounds. Returns the number of root moves. */
int root_scores(Searcher *s, const Board *b, int margin, Move *moves, int *scores) {
    int n = gen_legal(b, moves);
    order_moves(b, moves, n);
    int side = b->turn, best = -MATE * 2;
    for (int i = 0; i < n; i++) {
        Board c = *b;
        make_move(&c, moves[i]);
        int lo = best - margin - 1, v;
        if (c.turn == side) v = search(s, &c, s->depth, lo, MATE * 2, 1);
        else v = -search(s, &c, s->depth - 1, -MATE * 2, -lo, 1);
        scores[i] = v;
        if (v > best) best = v;
    }
    return n;
}

/* ---- exported API for ctypes (engine/pup.py) ----------------------------- */

/* Space-separated legal moves in UCI; returns count or -1 on a bad FEN. */
int pup_legal_moves(const char *fen, char *out) {
    pup_init();
    Board b;
    if (board_from_fen(&b, fen)) return -1;
    Move ms[MAX_MOVES];
    int n = gen_legal(&b, ms);
    char *p = out;
    *p = 0;
    for (int i = 0; i < n; i++) {
        char u[8];
        move_to_uci(ms[i], u);
        p += sprintf(p, i ? " %s" : "%s", u);
    }
    return n;
}

/* FEN after applying a legal UCI move; returns 0, or -1 if illegal. */
int pup_apply(const char *fen, const char *uci, char *out) {
    pup_init();
    Board b;
    Move m;
    if (board_from_fen(&b, fen) || move_from_uci(&b, uci, &m)) return -1;
    make_move(&b, m);
    board_to_fen(&b, out);
    return 0;
}

int pup_fen(const char *fen, char *out) {
    pup_init();
    Board b;
    if (board_from_fen(&b, fen)) return -1;
    board_to_fen(&b, out);
    return 0;
}

long long pup_perft(const char *fen, int depth, int turns) {
    pup_init();
    Board b;
    if (board_from_fen(&b, fen)) return -1;
    return (long long)(turns ? perft_turns(&b, depth) : perft(&b, depth));
}

/* "uci score" pairs, space separated; returns the number of root moves.
 * *nodes receives the node count. */
int pup_root_scores(const char *fen, int depth, int qdepth, int margin, int use_tb, char *out, long long *nodes) {
    pup_init();
    Board b;
    if (board_from_fen(&b, fen)) return -1;
    Searcher s = {depth, qdepth, 0, use_tb && tb_available()};
    Move ms[MAX_MOVES];
    int sc[MAX_MOVES];
    int n = root_scores(&s, &b, margin, ms, sc);
    char *p = out;
    *p = 0;
    for (int i = 0; i < n; i++) {
        char u[8];
        move_to_uci(ms[i], u);
        p += sprintf(p, i ? " %s %d" : "%s %d", u, sc[i]);
    }
    if (nodes) *nodes = (long long)s.nodes;
    return n;
}

/* Load endgame tables from dir; returns the number of tables found. */
int pup_tb_init(const char *dir) { return tb_init(dir); }

/* 1 and *score (side to move's view: 10000-dtm win, -10000+dtm loss, 0
 * draw) if the tables cover the position, 0 if not, -1 on a bad FEN. */
int pup_tb_probe(const char *fen, int *score) {
    pup_init();
    Board b;
    if (board_from_fen(&b, fen)) return -1;
    return tb_probe(&b, score);
}
