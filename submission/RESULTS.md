# Current submission: v11 (sha256 9cfab7355fb5c7df4630dc1b9578f8f02e53f4559fdbac21a19ad7057695db85)

v11 = v9 + the previous plan competes with each new one, and empty drones may switch jobs when a drone has just emptied.
114 new generated maps, not the private maps: +7.7 ± 2.3 (42), +5.4 ± 2.5 (32), +4.8 ± 2.2 (40); 69 better, 37 worse, 8 same; worst maps about equal.
Public: 663.41 / 648.20 / 680.65 / 610.78 = 638.77 (v9 630.18). Official check passed. No crashes, zone hits or invalid actions.
Details: Stage 13 in `experiments/EXPERIMENT_LOG.md`. The sections below are the history up to v9.

# Generalization check of the submitted bot (commit 785f842)

Recommendation: keep the submitted bot. No tested change beat it. Generated maps, not the private maps.

**Submitted bot vs v7 on 50 extreme maps** (`extreme_bench.py`, seeds 9000-9049: budgets $400-1500, fleets of 6-14, 1-4 pads,
light to very heavy cargo, skewed priorities, extra blackouts and no-fly zones):
+7.0 ± 2.1, worst 252 -> 272, worst 20% 352.3 -> 359.4, 26 better / 8 worse / 16 same,
0 crashes, zone hits, invalid actions or fallbacks, at most 16.7 s CPU.

| Change vs the submitted bot | Maps | Mean | Worst map | Worst 20% | Better / worse / same | Result |
|---|---|---:|---:|---:|---:|---|
| Add recon charging (v8_recon merge) | 24 suite | -0.9 ± 0.7 | 345 -> 345 | 433.9 -> 433.9 | 0/2/22 | Reject |
| Credit for energy-score work | 24 suite | -2.6 ± 3.8 | 345 -> 366 | 433.9 -> 436.0 | 9/15/0 | Reject |
| Charge trips for battery used | 24 suite | +0.2 ± 3.0 | 345 -> 360 | 433.9 -> 437.1 | 11/12/1 | Reject |
| Critical orders x1.4 | 24 suite | +1.5 ± 3.6 | 345 -> 375 | 433.9 -> 449.9 | 13/9/2 | Retested below |
| Critical orders x1.4 | 50 extreme | -1.1 | 272 -> 272 | 359.4 -> 355.8 | - | Reject |
| 3x planning effort | 24 suite | -1.8 ± 2.3 | 345 -> 345 | 433.9 -> 440.0 | 7/9/8 | Reject (33.8 s CPU, over the limit) |
| Shorter planning horizon | 24 suite | -0.9 ± 3.4 | 345 -> 360 | 433.9 -> 439.5 | 14/10/0 | Reject |
| No HEAVY at any budget | 40 extreme | -2.3 ± 3.8 | 250 -> 250 | 330.6 -> 323.8 | 11/13/16 | Reject |
| 1 HEAVY + 7 SCOUTs | 40 extreme | -8.9 ± 4.3 | 250 -> 250 | 330.6 -> 314.0 | 8/17/15 | Reject |
| 4 SCOUTs on tight budgets | 40 extreme | +1.9 ± 4.0 | 250 -> 195 | 330.6 -> 330.8 | 10/5/25 | Reject (worst map) |

Suite seeds 8000-8001 (12 kinds), extreme fleet seeds 9100-9139. No crash, zone hit or invalid action in any run.

Remaining weaknesses: heavy cargo on tight budgets, blackouts with few pads (mixed results), and maps with every hazard at once (about 320 points).

# Update: v9_replan is recommended over 785f842 (ACCEPT)

Defect: a drone flying in empty to fetch a job was locked to it, even when a better order appeared on the way.
Fix (3 lines in `_decide`): on ticks when a new order appears, empty drones in flight may be planned again.

| v9 vs 785f842, fresh seeds | n | Mean | Worst map | Worst 20% | Better / worse / same |
|---|---:|---:|---:|---:|---:|
| 14 suite kinds + public variants, 9800-9801 | 36 | +14.9 ± 3.1 | 291 -> 298 | 444.8 -> 459.4 | 29/7/0 |
| Extreme maps, 9800-9823 | 24 | +7.0 ± 3.7 | 245 -> 248 | 306.0 -> 306.1 | 14/9/1 |
| Hazards, G_all, tight (exact final file), 9900-9904 | 20 | +13.0 ± 3.1 | 247 -> 244 | 312.8 -> 321.9 | 18/2/0 |
| Extreme maps (exact final file), 9900-9923 | 24 | +11.9 ± 3.6 | 257 -> 267 | 290.6 -> 304.9 | 18/5/1 |

Discovery seeds 9700+: +13.2 ± 2.9 (n=21) and +18.7 ± 4.8 (n=24).
Public: 673.64 / 653.03 / 679.18 / 587.69 = 630.18 (785f842: 609.08). Official check passed. 0 crashes; 1 zone hit in both bots.

Rejected in the same audit: counting blackouts from the tick a pad is free (first +2.0 and +1.4, then -1.8 ± 1.1 and -1.2 ± 0.9 on 82 new maps);
replanning only for critical orders (+14.2 / +6.0, but 1 crash); replanning every tick (+19.5 / +3.4, more CPU).
Low-battery waiting at powered hubs is a real pad shortage: a pad was almost never free while a low drone waited.
