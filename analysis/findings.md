## Findings (summary)

**Validation.** The scripts reproduce the published stock-chess numbers exactly: perft to depth 6 (119,060,324 nodes, 10,828 mates) and distinct positions to 5 plies (822,518). So the counting method is sound, and the power-up numbers come from the same code.

1. **Raw move counts: ~1.2× stock chess per ply.** Implied branching per ply settles at about **30 vs 24.5**. That compounds to 2.96× the nodes at ply 6 (352M vs 119M) and **2.55× the distinct positions after 5 turns** (2.1M vs 0.82M). The extra moves come from:
   - queen knight-moves: 8.3% of leaf moves at ply 6
   - the king blast, which is always available until used: 2.8%
   - bouncing bishops: 2.7%
   - teleport, decline and knight-jump plies, which are rare in the first 6 plies (<0.3%) but common later: about 3–6 teleports and 3–4 jumps per game under bot play.
2. **Plausible openings: only ~1.4× stock.** Keeping only moves within 30 cp of best by a depth-2 search, power-up has 79k vs 57k distinct positions after 4 turns. Plausible turns per position are almost the same (~19–21 in both). The extra options are mostly bad moves, so the *useful* opening space grows much less than the raw tree.
3. **More tactical, more decisive, shorter games.**
   - Checkmates appear about 3–7× more often in the early tree. Mated positions after 4 turns: 20 vs 4; after 5 turns: 460 vs 105. Perft mates at ply 6: 71,946 vs 10,828.
   - Under bot play the sharpness shows. Between turns 6 and 40 the depth-2 search finds only **~4.5 plausible moves per position, vs ~11–15 in stock**: most moves lose material to queen-knight forks, bounce attacks or jump chains.
   - Greedy self-play: **20% draws vs 66%**, median game 64 turns vs 149.
   - Random self-play: 24% decisive vs 15%.
4. **Game-tree size along realistic lines is *smaller* than stock.** Shorter, more decisive games outweigh the extra branching: log10 game tree ≈ 140 vs 189 along depth-2 lines, and the effective tree (plausible moves only) ≈ 10^47 vs 10^98. The state space is chess-class (≥ 4.8×10^44, plus at most a couple of orders of magnitude for blast/teleport/jump state and back-rank pawns).
5. **The engine is the bottleneck, not the game.** The power-up engine runs about **7× slower than stock in random play** (700 vs 5,100 plies/s per core) and about **10× slower inside search** (3.8 vs 36 plies/s for the depth-2 bot). The cause: every legality check pushes the move and recomputes bouncing-bishop attacks (`_bishop_bounce_attacks_mask` and `_is_into_check_slow` dominate the profile).

### What this means for the RL question (preliminary)
- Complexity does not argue against learning. Power-up chess sits in the same class as chess, with a slightly wider raw tree but a *narrower* effective one and much denser win/loss signal. A tabula-rasa self-play learner should find it **at least as learnable as chess, probably easier at first**: decisive games give a clear reward early, and tactics punish mistakes quickly. Draw-heavy random games are the usual sparse-reward problem in chess RL, and here it is milder.
- Learning chess tabula rasa *well* takes far more than a few GPU-days; AlphaZero-scale results took thousands of TPU-days. With one consumer GPU and a few days, the realistic target is to beat simple search bots and casual human play, not strong play. This is the expectation to test, not a measured result.
- The binding constraint is **move-generation throughput**. At ~700 plies/s per core, MCTS self-play with 100 simulations per move and ~150-ply games tops out around **30k games/day on 8 cores**, before any neural-network cost. Small-scale AlphaZero reproductions typically use hundreds of thousands to millions of games, so that is roughly an order of magnitude short. A faster generator (Phase 3: profile-guided fixes, or a perft-validated Rust/numba port) is a prerequisite, not an option, for a few-day run.

### Caveats
- The bots use one simple eval (material + centralisation, stock piece values) for both games. They undervalue power-up pieces, and their weakness shortens bot games: stock depth-2 games end 94% in mate, which strong play would not.
- "Plausible" depends on that eval and on the 30 cp margin. Bot-game samples are modest (64 depth-2 games per engine).
- Game-tree estimates multiply branching along *played* lines, so they track game length as much as branching.
