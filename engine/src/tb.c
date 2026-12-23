/* Endgame tables for power-up chess: generator and prober.
 *
 * Every material combination of up to 4 pieces (kings included) gets a
 * table of exact game values with distance to mate (DTM) in plies, for both
 * sides to move and all 4 blast states. Pending teleport/jump sub-plies count
 * as plies.
 *
 * Table positions: no castling rights, no pending teleport/jump, and no
 * legal en passant capture. Positions with a legal en passant capture or a
 * pending state are evaluated on the fly from their children ("derived"
 * nodes). The 50/75-move rule and repetition are ignored.
 *
 * Classes are named like python-chess material: K<white extras>K<black
 * extras>, extras sorted Q R B N P, with White the stronger side (more
 * pieces, then higher pieces). Other positions are colour-mirrored first.
 *
 * Index: white king square reduced by symmetry (8-fold without pawns: a1-d1-d4
 * triangle; left-right mirror with pawns), then 64 per other piece, then side
 * to move (2) and blast flags (4).
 *
 * Generation is forward retrograde analysis: pass k resolves every position
 * whose value follows from children already known with DTM <= k-1 (a win in k,
 * a loss in k, or a draw once every child is final). Moves that leave the
 * table (captures, promotions, blasts that remove pieces) are looked up in
 * tables built earlier; build order is by piece count, then pawn count.
 *
 * Values: int16 score from the side to move's point of view: WIN - dtm for a
 * win, -WIN + dtm for a loss, 0 for a draw. Files store 1 byte per position
 * when all DTMs fit (0 draw, 1..127 win in v, 128..254 loss in v-128, 255
 * invalid), else 2 bytes.
 */
#include "pup.h"

#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define BIT(s) (1ULL << (s))
#define FILE_OF(s) ((s) & 7)
#define RANK_OF(s) ((s) >> 3)

#define TB_WIN 10000
#define TB_INVALID (-32768)
#define TB_UNKNOWN 32767
#define NO_LIMIT 30000

typedef struct {
    char name[8];
    int n;              /* pieces including kings */
    int type[4];        /* piece types: [0] white king, [1] black king, then extras */
    int color[4];
    int pawns;
    int64_t size;
    /* loaded data */
    int width;          /* 0 = not loaded, 1 or 2 bytes per entry */
    const uint8_t *data;
    size_t map_len;
    int16_t *gen;       /* table under construction */
    int missing;        /* file not found */
} Class;

static Class classes[64];
static int nclasses = 0;
static signed char CLASS_BY_KEY[6 * 6 * 6 * 6];   /* material key -> class index */

/* key of (white extras, black extras), each sorted descending, padded with 0 */
static inline int material_key(const int *w, int nw, const int *b, int nb) {
    return ((((nw > 0 ? w[0] : 0) * 6 + (nw > 1 ? w[1] : 0)) * 6 + (nb > 0 ? b[0] : 0)) * 6) + (nb > 1 ? b[1] : 0);
}
static char tb_dir[1024] = "";
static int max_ext_dtm = 0;

static const char LETTER[7] = {0, 'P', 'N', 'B', 'R', 'Q', 'K'};

/* ---- symmetry ----------------------------------------------------------- */

static int TRI[64];        /* square -> triangle index or -1 */
static int TRI_SQ[10];
static int PAWN_SQ[32];    /* king squares with file <= 3 */
static int PAWN_IDX[64];

static inline int transform(int sq, int t) {
    int f = FILE_OF(sq), r = RANK_OF(sq);
    if (t & 1) f = 7 - f;
    if (t & 2) r = 7 - r;
    if (t & 4) { int x = f; f = r; r = x; }
    return f + 8 * r;
}

static void sym_init(void) {
    int n = 0, m = 0;
    for (int sq = 0; sq < 64; sq++) {
        int f = FILE_OF(sq), r = RANK_OF(sq);
        TRI[sq] = -1;
        PAWN_IDX[sq] = -1;
        if (f <= 3 && r <= f) { TRI[sq] = n; TRI_SQ[n++] = sq; }
        if (f <= 3) { PAWN_IDX[sq] = m; PAWN_SQ[m++] = sq; }
    }
}

/* ---- classes ------------------------------------------------------------ */

static void add_class(const int *w, int nw, const int *b, int nb) {
    Class *c = &classes[nclasses++];
    memset(c, 0, sizeof *c);
    char *p = c->name;
    *p++ = 'K';
    for (int i = 0; i < nw; i++) *p++ = LETTER[w[i]];
    *p++ = 'K';
    for (int i = 0; i < nb; i++) *p++ = LETTER[b[i]];
    *p = 0;
    c->n = 2 + nw + nb;
    c->type[0] = KING; c->color[0] = WHITE;
    c->type[1] = KING; c->color[1] = BLACK;
    for (int i = 0; i < nw; i++) { c->type[2 + i] = w[i]; c->color[2 + i] = WHITE; }
    for (int i = 0; i < nb; i++) { c->type[2 + nw + i] = b[i]; c->color[2 + nw + i] = BLACK; }
    for (int i = 2; i < c->n; i++) c->pawns += c->type[i] == PAWN;
    c->size = (c->pawns ? 32 : 10) * 8;
    for (int i = 1; i < c->n; i++) c->size *= 64;
}

static int cmp_class(const void *a, const void *b) {
    const Class *x = a, *y = b;
    if (x->n != y->n) return x->n - y->n;
    if (x->pawns != y->pawns) return x->pawns - y->pawns;
    return strcmp(x->name, y->name);
}

static void classes_init(void) {
    if (nclasses) return;
    sym_init();
    for (int a = QUEEN; a >= PAWN; a--) {
        int w[2] = {a};
        add_class(w, 1, NULL, 0);
    }
    for (int a = QUEEN; a >= PAWN; a--)
        for (int b = a; b >= PAWN; b--) {
            int w[2] = {a, b};
            add_class(w, 2, NULL, 0);
        }
    for (int a = QUEEN; a >= PAWN; a--)
        for (int b = a; b >= PAWN; b--) {
            int w[1] = {a}, bl[1] = {b};
            add_class(w, 1, bl, 1);
        }
    qsort(classes, nclasses, sizeof(Class), cmp_class);
    memset(CLASS_BY_KEY, -1, sizeof CLASS_BY_KEY);
    for (int i = 0; i < nclasses; i++) {
        const Class *c = &classes[i];
        int w[2], b[2], nw = 0, nb = 0;
        for (int j = 2; j < c->n; j++) {
            if (c->color[j] == WHITE) w[nw++] = c->type[j];
            else b[nb++] = c->type[j];
        }
        CLASS_BY_KEY[material_key(w, nw, b, nb)] = i;
    }
}

/* sorted descending piece types (excluding king) of one colour */
static int side_types(const Board *b, int color, int *out) {
    int n = 0;
    for (int t = QUEEN; t >= PAWN; t--) {
        bb x = b->pc[t] & b->co[color];
        while (x) {
            if (n >= 3) return 9;
            out[n++] = t;
            x &= x - 1;
        }
    }
    return n;
}

/* >0 if side a is "stronger" than side b (more pieces, then higher types) */
static int cmp_sides(const int *a, int na, const int *b, int nb) {
    if (na != nb) return na - nb;
    for (int i = 0; i < na; i++)
        if (a[i] != b[i]) return a[i] - b[i];
    return 0;
}

static void mirror_colors(Board *b) {
    Board m;
    memset(&m, 0, sizeof m);
    for (int t = PAWN; t <= KING; t++)
        for (int c = 0; c < 2; c++) {
            bb x = b->pc[t] & b->co[c];
            while (x) {
                int sq = __builtin_ctzll(x);
                x &= x - 1;
                m.pc[t] |= BIT(sq ^ 56);
                m.co[c ^ 1] |= BIT(sq ^ 56);
            }
        }
    m.turn = b->turn ^ 1;
    m.ep = b->ep >= 0 ? b->ep ^ 56 : -1;
    m.rt = b->rt >= 0 ? b->rt ^ 56 : -1;
    m.kj = b->kj >= 0 ? b->kj ^ 56 : -1;
    m.bu[WHITE] = b->bu[BLACK];
    m.bu[BLACK] = b->bu[WHITE];
    m.castling = 0;
    m.half = b->half;
    m.full = b->full;
    *b = m;
}

/* Find the class of b, colour-mirroring b in place if needed. NULL if none. */
static Class *class_of(Board *b) {
    int w[4], k[4];
    int nw = side_types(b, WHITE, w), nb = side_types(b, BLACK, k);
    if (nw + nb > 2 || nw + nb == 0) return NULL;
    if (cmp_sides(w, nw, k, nb) < 0) {
        mirror_colors(b);
        int t[4];
        memcpy(t, w, sizeof t);
        memcpy(w, k, sizeof t);
        memcpy(k, t, sizeof t);
        int x = nw; nw = nb; nb = x;
    }
    int i = CLASS_BY_KEY[material_key(w, nw, k, nb)];
    return i >= 0 ? &classes[i] : NULL;
}

/* Index of b (already in the class's colour orientation). */
static int64_t index_of(const Class *c, const Board *b) {
    int sq[4];
    bb used = 0;
    for (int i = 0; i < c->n; i++) {
        bb x = b->pc[c->type[i]] & b->co[c->color[i]] & ~used;
        sq[i] = __builtin_ctzll(x);   /* duplicates: lowest square first */
        used |= BIT(sq[i]);
    }
    int t = 0;
    if (c->pawns) {
        if (FILE_OF(sq[0]) > 3) t = 1;
    } else {
        for (t = 0; t < 8; t++)
            if (TRI[transform(sq[0], t)] >= 0) break;
    }
    int64_t idx = c->pawns ? PAWN_IDX[transform(sq[0], t)] : TRI[transform(sq[0], t)];
    for (int i = 1; i < c->n; i++) idx = idx * 64 + transform(sq[i], t);
    idx = idx * 2 + (b->turn == WHITE);
    idx = idx * 4 + (b->bu[WHITE] | (b->bu[BLACK] << 1));
    return idx;
}

/* Decode an index; returns 0 if the position is invalid. */
static int decode(const Class *c, int64_t idx, Board *b) {
    memset(b, 0, sizeof *b);
    b->ep = b->rt = b->kj = -1;
    b->full = 1;
    int blast = idx & 3; idx >>= 2;
    b->bu[WHITE] = blast & 1;
    b->bu[BLACK] = blast >> 1;
    b->turn = (idx & 1) ? WHITE : BLACK; idx >>= 1;
    int sq[4];
    for (int i = c->n - 1; i >= 1; i--) { sq[i] = idx & 63; idx >>= 6; }
    sq[0] = c->pawns ? PAWN_SQ[idx] : TRI_SQ[idx];
    bb occ = 0;
    for (int i = 0; i < c->n; i++) {
        if (occ & BIT(sq[i])) return 0;
        if (c->type[i] == PAWN) {
            /* a pawn on the opponent's back rank would have promoted */
            if (c->color[i] == WHITE && RANK_OF(sq[i]) == 7) return 0;
            if (c->color[i] == BLACK && RANK_OF(sq[i]) == 0) return 0;
        }
        occ |= BIT(sq[i]);
        b->pc[c->type[i]] |= BIT(sq[i]);
        b->co[c->color[i]] |= BIT(sq[i]);
    }
    int df = FILE_OF(sq[0]) - FILE_OF(sq[1]), dr = RANK_OF(sq[0]) - RANK_OF(sq[1]);
    if (df >= -1 && df <= 1 && dr >= -1 && dr <= 1) return 0;   /* kings adjacent */
    if (king_attacked(b, b->turn ^ 1)) return 0;                 /* side not to move in check */
    return 1;
}

/* ---- loading and storage ------------------------------------------------ */

static int16_t decode_byte(uint8_t v) {
    if (v == 0) return 0;
    if (v == 255) return TB_INVALID;
    if (v < 128) return TB_WIN - v;
    return -TB_WIN + (v - 128);
}

static int16_t stored_value(const Class *c, int64_t idx) {
    if (c->gen) return c->gen[idx];
    if (c->width == 1) return decode_byte(c->data[16 + idx]);
    int16_t v;
    memcpy(&v, c->data + 16 + 2 * idx, 2);
    return v;
}

static int load_class(Class *c) {
    if (c->gen || c->width) return 1;
    if (c->missing || !tb_dir[0]) return 0;
    char path[1200];
    snprintf(path, sizeof path, "%s/%s.pup", tb_dir, c->name);
    int fd = open(path, O_RDONLY);
    if (fd < 0) { c->missing = 1; return 0; }
    struct stat st;
    fstat(fd, &st);
    void *p = mmap(NULL, st.st_size, PROT_READ, MAP_SHARED, fd, 0);
    close(fd);
    if (p == MAP_FAILED) { c->missing = 1; return 0; }
    const uint8_t *d = p;
    int width = d[6];
    if (memcmp(d, "PUPTB", 5) || (width != 1 && width != 2) || (size_t)st.st_size != 16 + (size_t)c->size * width) {
        munmap(p, st.st_size);
        c->missing = 1;
        fprintf(stderr, "tb: bad file %s\n", path);
        return 0;
    }
    c->data = d;
    c->map_len = st.st_size;
    c->width = width;
    return 1;
}

static int save_class(Class *c, const char *dir) {
    int maxd = 0;
    for (int64_t i = 0; i < c->size; i++) {
        int16_t v = c->gen[i];
        if (v == TB_INVALID || v == 0) continue;
        int d = v > 0 ? TB_WIN - v : v + TB_WIN;
        if (d > maxd) maxd = d;
    }
    int width = maxd <= 126 ? 1 : 2;
    char path[1200], tmp[1300];
    snprintf(path, sizeof path, "%s/%s.pup", dir, c->name);
    snprintf(tmp, sizeof tmp, "%s.tmp", path);
    FILE *f = fopen(tmp, "wb");
    if (!f) return -1;
    uint8_t hdr[16] = {'P', 'U', 'P', 'T', 'B', 1, (uint8_t)width};
    fwrite(hdr, 1, 16, f);
    if (width == 2) {
        fwrite(c->gen, 2, c->size, f);
    } else {
        uint8_t *buf = malloc(1 << 20);
        for (int64_t i = 0; i < c->size;) {
            int n = 0;
            for (; n < (1 << 20) && i < c->size; n++, i++) {
                int16_t v = c->gen[i];
                buf[n] = v == TB_INVALID ? 255 : v == 0 ? 0 : v > 0 ? (uint8_t)(TB_WIN - v) : (uint8_t)(128 + v + TB_WIN);
            }
            fwrite(buf, 1, n, f);
        }
        free(buf);
    }
    fclose(f);
    return rename(tmp, path);
}

/* ---- evaluation --------------------------------------------------------- */

static Class *generating = NULL;

/* step a child's score (already from the mover's view) back one ply */
static inline int step(int s) { return s > 0 ? s - 1 : s < 0 ? s + 1 : 0; }
static inline int dtm_of(int s) { return s > 0 ? TB_WIN - s : s < 0 ? s + TB_WIN : 0; }

/* Value of position b from its side to move's view. *known = 0 if it is not
 * (yet) determined within `lim` plies; draws are known once final. Returns
 * -1 in *known if no table covers the position. */
static int node_value(const Board *b0, int lim, int *known);

static int table_value(const Board *b0, int lim, int *known) {
    Board b = *b0;
    Class *c = class_of(&b);
    if (!c) {
        /* bare kings, or too many pieces */
        int nw = __builtin_popcountll(b.co[WHITE]), nb = __builtin_popcountll(b.co[BLACK]);
        if (nw + nb == 2) { *known = 1; return 0; }
        *known = -1;
        return 0;
    }
    if (!load_class(c)) { *known = -1; return 0; }
    int16_t v = stored_value(c, index_of(c, &b));
    if (v == TB_UNKNOWN || v == TB_INVALID) { *known = 0; return 0; }
    if (v != 0 && dtm_of(v) > lim) { *known = 0; return 0; }
    *known = 1;
    return v;
}

static int is_table_position(const Board *b) { return !pending(b) && !b->castling && !legal_ep(b); }

static int node_value(const Board *b, int lim, int *known) {
    if (is_table_position(b)) return table_value(b, lim, known);
    /* derived node: pending sub-ply or legal en passant */
    Move ms[MAX_MOVES];
    int n = gen_legal(b, ms);
    if (n == 0 && is_check(b)) { *known = lim >= 0; return -TB_WIN; }
    if (insufficient_material(b) || n == 0) { *known = 1; return 0; }
    int best = -TB_WIN - 1, unknown = 0;
    for (int i = 0; i < n; i++) {
        Board c = *b;
        make_move(&c, ms[i]);
        int k, v = node_value(&c, lim - 1, &k);
        if (k < 0) { *known = -1; return 0; }
        if (!k) { unknown = 1; continue; }
        if (c.turn != b->turn) v = -v;
        v = step(v);
        if (v > best) best = v;
    }
    if (best > 0) { *known = 1; return best; }
    if (unknown) { *known = 0; return 0; }
    *known = 1;
    return best;
}

/* Resolve one table entry at pass k (children known within k-1 plies). */
static int resolve(const Board *b, int k, int *out) {
    Move ms[MAX_MOVES];
    int n = gen_legal(b, ms);
    int best = -TB_WIN - 1, unknown = 0;
    for (int i = 0; i < n; i++) {
        Board c = *b;
        make_move(&c, ms[i]);
        int kn, v = node_value(&c, k - 1, &kn);
        if (kn < 0) return -1;   /* dependency missing */
        if (!kn) { unknown = 1; continue; }
        if (c.turn != b->turn) v = -v;
        v = step(v);
        if (v > best) best = v;
    }
    if (best > 0) { *out = best; return 1; }
    if (unknown) return 0;
    *out = best;
    return 1;
}

/* ---- generation --------------------------------------------------------- */

static double now(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}

static int generate_class(Class *c, const char *dir, int verbose) {
    double t0 = now();
    c->gen = malloc(sizeof(int16_t) * c->size);
    if (!c->gen) return -1;
    generating = c;
    int64_t valid = 0;
    /* pass 0: invalid and terminal positions */
#pragma omp parallel for schedule(dynamic, 65536) reduction(+ : valid)
    for (int64_t i = 0; i < c->size; i++) {
        Board b;
        if (!decode(c, i, &b)) { c->gen[i] = TB_INVALID; continue; }
        valid++;
        Move ms[MAX_MOVES];
        int n = gen_legal(&b, ms);
        if (n == 0 && is_check(&b)) c->gen[i] = -TB_WIN;
        else if (insufficient_material(&b) || n == 0) c->gen[i] = 0;
        else c->gen[i] = TB_UNKNOWN;
    }
    int missing = 0;
    for (int k = 1;; k++) {
        int64_t changed = 0;
#pragma omp parallel for schedule(dynamic, 65536) reduction(+ : changed, missing)
        for (int64_t i = 0; i < c->size; i++) {
            if (c->gen[i] != TB_UNKNOWN) continue;
            Board b;
            decode(c, i, &b);
            int v, r = resolve(&b, k, &v);
            if (r < 0) { missing++; continue; }
            if (r) { c->gen[i] = (int16_t)v; changed++; }
        }
        if (missing) {
            fprintf(stderr, "tb: %s: a dependency table is missing\n", c->name);
            free(c->gen); c->gen = NULL; generating = NULL;
            return -1;
        }
        if (verbose > 1) fprintf(stderr, "  %s pass %d: %lld resolved\n", c->name, k, (long long)changed);
        if (!changed && k > max_ext_dtm + 2) break;
    }
    int64_t w = 0, d = 0, l = 0;
    int maxd = 0;
    for (int64_t i = 0; i < c->size; i++) {
        if (c->gen[i] == TB_UNKNOWN) c->gen[i] = 0;
        int16_t v = c->gen[i];
        if (v == TB_INVALID) continue;
        if (v > 0) w++; else if (v < 0) l++; else d++;
        if (v && dtm_of(v) > maxd) maxd = dtm_of(v);
    }
    if (maxd > max_ext_dtm) max_ext_dtm = maxd;
    generating = NULL;
    if (save_class(c, dir)) { fprintf(stderr, "tb: cannot write %s\n", c->name); return -1; }
    if (verbose)
        fprintf(stderr, "%-6s %11lld positions: win %5.1f%%  draw %5.1f%%  loss %5.1f%%  max DTM %3d plies  %6.1fs\n",
                c->name, (long long)valid, 100.0 * w / valid, 100.0 * d / valid, 100.0 * l / valid, maxd, now() - t0);
    return 0;
}

/* ---- public API --------------------------------------------------------- */

int tb_init(const char *dir) {
    pup_init();
    classes_init();
    for (int i = 0; i < nclasses; i++) {
        Class *c = &classes[i];
        if (c->width && c->data) munmap((void *)c->data, c->map_len);
        c->width = 0; c->data = NULL; c->missing = 0;
    }
    strncpy(tb_dir, dir, sizeof tb_dir - 1);
    int n = 0;
    for (int i = 0; i < nclasses; i++) n += load_class(&classes[i]);
    return n;
}

int tb_available(void) {
    for (int i = 0; i < nclasses; i++)
        if (classes[i].width) return 1;
    return 0;
}

/* 1 and *score (side to move's view: TB_WIN - dtm win, -TB_WIN + dtm loss,
 * 0 draw) if the tables cover b, else 0. */
int tb_probe(const Board *b, int *score) {
    if (!nclasses || b->castling) return 0;
    if (__builtin_popcountll(b->co[0] | b->co[1]) > 4) return 0;
    int known, v = node_value(b, NO_LIMIT, &known);
    if (known != 1) return 0;
    *score = v;
    return 1;
}

int tb_generate(const char *dir, int max_pieces, const char *only, int verbose) {
    pup_init();
    classes_init();
    strncpy(tb_dir, dir, sizeof tb_dir - 1);
    mkdir(dir, 0755);
    double t0 = now();
    for (int i = 0; i < nclasses; i++) {
        Class *c = &classes[i];
        if (c->n > max_pieces) continue;
        int target = !only || !strcmp(only, c->name);
        if ((only && !target) || (!only && load_class(c))) {
            if (!load_class(c)) continue;   /* --only: a class that is not built (yet) */
            int maxd = 0;   /* already built: track its DTM range for the stop rule */
            for (int64_t j = 0; j < c->size; j++) {
                int16_t v = stored_value(c, j);
                if (v && v != TB_INVALID && dtm_of(v) > maxd) maxd = dtm_of(v);
            }
            if (maxd > max_ext_dtm) max_ext_dtm = maxd;
            if (verbose && !only) fprintf(stderr, "%-6s exists, skipped (max DTM %d)\n", c->name, maxd);
            continue;
        }
        if (only) c->missing = 0;
        if (generate_class(c, dir, verbose)) return -1;
        /* switch from the in-memory table to the saved file */
        free(c->gen);
        c->gen = NULL;
        c->missing = 0;
        load_class(c);
    }
    if (verbose) fprintf(stderr, "done in %.1fs\n", now() - t0);
    return 0;
}

const char *tb_class_name(int i) {
    classes_init();
    return i < nclasses ? classes[i].name : NULL;
}
