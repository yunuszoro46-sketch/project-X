Raw output of the final tests. Release file (v11) sha256 9cfab7355fb5c7df4630dc1b9578f8f02e53f4559fdbac21a19ad7057695db85.

`v11/`: comparison with v9 on 114 new maps. `fresh_all_kinds_12000` (42 maps, row "warmrep1", the same rule behind an experiment switch),
`fresh_extreme_13000` (32, exact file), `fresh_hazards_public_variants_13000` (40, exact file), `screen_11100` (development maps), `official_check`.

Older logs below belong to v9.

Raw output of the v9 tests. v9 file sha256 c7ddd8286240a1f777698cbb418378d9cde89c3762699069bd3b8b16beaba306.

104-map comparison against 785f842: `v9_all_kinds_9800` (36 maps, row "any"), `v9_extreme_9800` (24, row "any"),
`v9_hazards_9900` (20, row "v9"), `v9_extreme_9900` (24, row "v9"). "any" is the same rule as v9 behind an experiment switch;
the rows "crit" and "always" are rejected alternatives. Per-map scores were not stored; rerun with:

    python3 experiments/score_lab.py 9900 5 7_hazard,F_hazard+pads,G_all,1_tight 3 v8=experiments/commit_crew_v8_blackout.py v9=commit_crew.py
    python3 experiments/extreme_bench.py 9900 24 3 v8=experiments/commit_crew_v8_blackout.py v9=commit_crew.py

CPU figures were measured with several maps running at once, so they are upper estimates.
