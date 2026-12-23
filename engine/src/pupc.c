/* pupc: command-line tool for the power-up chess C engine.
 *
 *   pupc perft <depth> [fen]          ply perft, split by root move
 *   pupc perft-turns <depth> [fen]    perft counting complete turns
 *   pupc search <depth> [fen]         baseline alpha-beta root scores
 *   pupc bench                        perft and search speed
 *   pupc tbgen <dir> [max_pieces] [CLASS]   build endgame tables (default 4 pieces)
 *   pupc tbprobe <dir> <fen>          probe a position
 */
#include "pup.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define START_FEN "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

static double now(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}

static int load(Board *b, int argc, char **argv, int i) {
    char fen[256] = START_FEN;
    if (argc > i) {
        fen[0] = 0;
        for (int k = i; k < argc; k++) {
            strcat(fen, argv[k]);
            if (k + 1 < argc) strcat(fen, " ");
        }
    }
    if (board_from_fen(b, fen)) {
        fprintf(stderr, "bad FEN: %s\n", fen);
        return -1;
    }
    return 0;
}

int main(int argc, char **argv) {
    pup_init();
    if (argc < 2) {
        fprintf(stderr, "usage: pupc perft|perft-turns|search <depth> [fen] | bench\n");
        return 2;
    }
    Board b;
    if (!strcmp(argv[1], "perft") || !strcmp(argv[1], "perft-turns")) {
        int turns = !strcmp(argv[1], "perft-turns");
        int depth = argc > 2 ? atoi(argv[2]) : 4;
        if (load(&b, argc, argv, 3)) return 1;
        for (int d = 1; d <= depth; d++) {
            double t = now();
            uint64_t n = turns ? perft_turns(&b, d) : perft(&b, d);
            double dt = now() - t;
            printf("depth %d  %llu  %.2fs  %.0f nodes/s\n", d, (unsigned long long)n, dt, dt > 0 ? n / dt : 0);
            fflush(stdout);
        }
        return 0;
    }
    if (!strcmp(argv[1], "search")) {
        int depth = argc > 2 ? atoi(argv[2]) : 2;
        if (load(&b, argc, argv, 3)) return 1;
        Searcher s = {depth, 4, 0, 0};
        Move ms[MAX_MOVES];
        int sc[MAX_MOVES];
        double t = now();
        int n = root_scores(&s, &b, 0, ms, sc);
        double dt = now() - t;
        for (int i = 0; i < n; i++) {
            char u[8];
            move_to_uci(ms[i], u);
            printf("%s %d\n", u, sc[i]);
        }
        printf("nodes %llu  %.3fs\n", (unsigned long long)s.nodes, dt);
        return 0;
    }
    if (!strcmp(argv[1], "tbgen")) {
        if (argc < 3) { fprintf(stderr, "usage: pupc tbgen <dir> [max_pieces] [CLASS]\n"); return 2; }
        int maxp = argc > 3 ? atoi(argv[3]) : 4;
        return tb_generate(argv[2], maxp, argc > 4 ? argv[4] : NULL, 2) ? 1 : 0;
    }
    if (!strcmp(argv[1], "tbprobe")) {
        if (argc < 4) { fprintf(stderr, "usage: pupc tbprobe <dir> <fen>\n"); return 2; }
        printf("%d tables loaded\n", tb_init(argv[2]));
        if (load(&b, argc, argv, 3)) return 1;
        int v;
        if (!tb_probe(&b, &v)) { printf("not in tables\n"); return 0; }
        if (v > 0) printf("win, mate in %d plies\n", TB_WIN_SCORE - v);
        else if (v < 0) printf("loss, mated in %d plies\n", v + TB_WIN_SCORE);
        else printf("draw\n");
        Move ms[MAX_MOVES];
        int n = gen_legal(&b, ms);
        for (int i = 0; i < n; i++) {
            Board c = b;
            make_move(&c, ms[i]);
            char u[8];
            move_to_uci(ms[i], u);
            int cv;
            if (!tb_probe(&c, &cv)) { printf("  %-6s ?\n", u); continue; }
            if (c.turn != b.turn) cv = -cv;
            printf("  %-6s %s %d\n", u, cv > 0 ? "win" : cv < 0 ? "loss" : "draw",
                   cv > 0 ? TB_WIN_SCORE - cv + 1 : cv < 0 ? cv + TB_WIN_SCORE + 1 : 0);
        }
        return 0;
    }
    if (!strcmp(argv[1], "bench")) {
        board_from_fen(&b, START_FEN);
        double t = now();
        uint64_t n = perft(&b, 5);
        double dt = now() - t;
        printf("perft 5 from start: %llu leaves in %.2fs (%.0f leaves/s)\n", (unsigned long long)n, dt, n / dt);
        const char *fens[] = {
            START_FEN,
            "r1bqk2r/1ppp2pp/2n1pp1n/1p6/1P2P3/3PBN2/PP3PPP/R2QKB1R w KQkq - 0 9",
            "r3k2r/pppbp1p1/4q3/4Pp2/3n2n1/2NP4/PPP2PPP/R1BQKB1R w KQkq - 1 8",
        };
        for (int i = 0; i < 3; i++) {
            board_from_fen(&b, fens[i]);
            Searcher s = {2, 4, 0, 0};
            Move ms[MAX_MOVES];
            int sc[MAX_MOVES];
            t = now();
            root_scores(&s, &b, 0, ms, sc);
            dt = now() - t;
            printf("depth-2 search, position %d: %llu nodes in %.3fs\n", i + 1, (unsigned long long)s.nodes, dt);
        }
        return 0;
    }
    fprintf(stderr, "unknown command %s\n", argv[1]);
    return 2;
}
