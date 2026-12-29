# commit_crew experiment log

All versions: official `--check --all` passed; 0 crashes, NFZ violations, invalid actions and fallbacks on public maps.

| Version | Change | pub_01 | pub_02 | pub_03 | pub_04 | Composite | Fresh variants vs v0 (n=32) |
|---|---|---:|---:|---:|---:|---:|---:|
| v0 | baseline | 625.30 | 579.70 | 627.64 | 553.18 | 583.47 | - |
| v1 | freshness counted from LOAD tick | 644.82 | 582.35 | 609.24 | 577.94 | **595.89** | +2.99 ± 3.08 |
| v2 | v1 + surge ramp forecast, direct flight home when cheaper | 646.95 | 577.76 | 609.24 | 543.36 | 579.04 | +2.70 ± 3.08 |
| **v3** | v2 + fleet 1 HEAVY, 4 SCOUT, rest RUNNER | 651.87 | 562.59 | 628.56 | 596.52 | **595.70** | +0.83 ± 4.66 |

Variants are jittered public maps (`bench.py`); ± is one standard error of the paired difference.
No version is statistically better than v0 on fresh variants. Single-map scores move about ±30 from tiny timing changes.

v3 minus v2 fleet effect: +5.35 ± 3.75 (24 variants, seeds 100-105), about -1.9 (32 variants, seeds 500-507). Inconclusive.
v3 per map on fresh variants: pub_01 +4.6, pub_02 -18.3, pub_03 +15.5, pub_04 +1.5.

## Fleet sweep (v1 planner, public + 2 variants per map; H/S = heavies/scouts, rest runners)

| Fleet | Public | Variant avg | Delivered | On time | >7.5 kg delivered (of 32.8) | Efficiency | Flying % |
|---|---:|---:|---:|---:|---:|---:|---:|
| H0 S0 | 571.42 | 553.96 | 84.9 | 73.1 | 0 | 92.0 | 70.5 |
| H0 S4 | 582.39 | 588.95 | 91.8 | 79.5 | 0 | 91.4 | 68.5 |
| H0 S7 (1 crash, fixed in v2) | 564.25 | 602.51 | 91.6 | 80.9 | 0 | 89.7 | 63.1 |
| H0 S12 | 537.03 | 539.55 | 74.0 | 71.9 | 0 | 92.7 | 39.3 |
| H1 S2 | 601.36 | 593.54 | 90.6 | 79.2 | 4.2 | 92.7 | 71.0 |
| **H1 S4** | 597.72 | 599.45 | 91.9 | 79.6 | 4.8 | 92.1 | 68.1 |
| H2 S2 | 576.07 | 584.41 | 89.1 | 75.9 | 8.1 | 92.7 | 71.6 |
| H2 S5 | 573.21 | 595.76 | 89.9 | 77.5 | 8.0 | 90.9 | 67.5 |
| H3 S3 | 582.15 | 577.80 | 86.8 | 74.5 | 9.2 | 91.5 | 70.6 |
| H4 S3 | 568.82 | 562.18 | 83.3 | 69.5 | 11.2 | 91.5 | 72.3 |
| H6 S0 | 478.47 | 491.29 | 69.1 | 56.2 | 12.3 | 89.8 | 74.6 |

Weights x1.6 (variant avg): H0S3 492, H1S4 509, H2S3 520, H3S2 519. Budget 750: H0S3 545, H1S4 538, H1S2 546.

## Tried and rejected
MAX_STOPS 3/6, LAUNCH_RESERVE 5/10, more seeds/exact checks, AVOID_PAD 3, per-trip overhead
(+5.7 on tuning seeds, -0.4 ± 3.7 on fresh), energy cost in ranking, useful-work bonus, scarcity boost, one-trip look-ahead (worse).

## Ceilings (benefit given for free in scenario copies; public / variant avg; reference 595.70 / 598.14)
Unlimited pads 595.99 / 598.64. Free recon 612.15 / 599.26. Free relay to hub nearest destination 638.13 / 626.72.

## Reproduce
    python3 experiments/bench.py experiments/commit_crew_v0_baseline.py commit_crew.py --variants 8 --seed0 500
    python3 experiments/check_freshness.py experiments/commit_crew_v0_baseline.py commit_crew.py
    python3 experiments/fleet_sweep.py commit_crew.py 2 0 0,4 1,4 2,2
    python3 experiments/upper_bounds.py commit_crew.py 3 0 base pads recon relay
    python3 experiments/diagnose.py commit_crew.py

# Stage 3: fleet-wide multi-trip planning (v4)

| Version | Change | pub_01 | pub_02 | pub_03 | pub_04 | Composite |
|---|---|---:|---:|---:|---:|---:|
| v3 | previous champion | 651.87 | 562.59 | 628.56 | 596.52 | 595.70 |
| **v4** | fleet plan, up to 3 trips per drone | 637.03 | 601.62 | 626.44 | 585.14 | **604.33** |

Paired v4 - v3, points per map (± one standard error). 0 crashes, NFZ, invalid, fallbacks everywhere.

| Set | Seeds | n | Difference |
|---|---|---:|---:|
| Tuning | 700-703 | 16 | +11.5 ± 5.2 |
| Fresh | 800-805 | 24 | +13.3 ± 4.1 |
| Fresh | 900-907 | 32 | +5.1 ± 4.1 |
| **Fresh pooled** | | 56 | **+8.6 ± 2.9** |
| Private-like | p800-806 | 28 | +3.2 ± 4.4 |
| Private-like | p900-907 | 32 | +2.0 ± 3.6 |
| **Private-like pooled** | | 60 | **+2.6 ± 2.8 (not significant)** |

Worst single variant (seeds 900+): fresh 517.5 vs v3 543.6; private-like 361.9 vs v3 406.1.
Flying empty (seeds 900-903): 56% -> 54%; detours to a farther hub 23% -> 19%; orders per trip 1.08 -> 1.08.

Rejected: TAU 20/80, LNS_ROUNDS 0/30, end-position value (tie), fleets H0S4/H2S3 (normal), H1S2/H2S3/H2S1/H3S2 (private-like).
Recon rejected: 17/24 zones already scanned in passing; free-scan ceiling +1.0 ± 3.5.
"Private-like" maps are our guess from the guide's description, not official data.

    python3 experiments/compare.py 8 900 "v3||" "v4||"      # fresh
    python3 experiments/compare.py 8 p900 "v3||" "v4||"     # private-like
    python3 experiments/empty_flying.py commit_crew.py 4 900

# Stage 4: charging-pad planning (v5)

Engine: each hub charges at most `charge_pads` drones per tick, lowest battery % first, even drones with no job.
v5: (1) only the drones closest to launching a job request a pad; (2) the fleet plan waits behind other drones' planned charging.

| Version | pub_01 | pub_02 | pub_03 | pub_04 | Composite |
|---|---:|---:|---:|---:|---:|
| v4 | 637.03 | 601.62 | 626.44 | 585.14 | 604.33 |
| **v5** | 637.03 | 601.62 | 656.68 | 571.26 | 603.03 |

| Paired v5 - v4 | Seeds | n | Difference | Worst map v4 -> v5 |
|---|---|---:|---:|---:|
| Private-like (tuning) | p1000-1003 | 16 | +11.7 ± 2.6 | 426.1 -> 438.2 |
| Private-like (fresh) | p1100-1106 | 28 | +6.7 ± 3.1 | 412.2 -> 396.9 |
| Normal (fresh) | 1100-1106 | 28 | +7.3 ± 2.6 | 529.9 -> 521.7 |

Ablation (tuning seeds): pad order only +8.0 ± 2.8, queue forecast only +1.6 ± 2.5, both +11.7 ± 2.6.

# Stage 5: private-map robustness audit (v6)

`private_suite.py` builds maps from scratch (7 single-stress kinds, 7 combinations). They are our interpretation of the guide, not the hidden maps.
v6 = v5 + two changes: (1) "hold": hover when every hub is blocked but one opens in time; (2) no HEAVY at budgets <= 750 (2 SCOUT + RUNNERs).
Public scores are unchanged from v5 (603.03).

| Paired test | n | Mean | Worst map | Worst 20% | Crashes |
|---|---:|---:|---:|---:|---|
| v5 vs v4, suite seeds 0-2 | 42 | +13.6 ± 3.0 | 258 -> 272 | 400.8 -> 414.4 | 0 -> 0 |
| hold vs v5, severe storms 39-44 | 30 | +2.6 ± 2.6 | 439 -> 439 | 462.3 -> 467.4 | 1 -> 0 (NFZ 6 -> 1) |
| hold vs v5, severe storms 500-505 (fresh) | 30 | +1.6 ± 1.9 | 416 -> 470 | 473.4 -> 482.5 | 1 -> 0 |
| hold vs v5, suite 304-305 | 28 | 0.0 (identical) | - | - | 0 -> 0 |
| H0S2 vs H1S4 at budget <= 750, 400-404 (discovery) | 15 | +6.0 ± 4.4 | 313 -> 299 | 316.6 -> 320.0 | 0 |
| H0S2 vs H1S4 at budget <= 750, 410-419 (fresh) | 30 | +11.3 ± 4.3 | 237 -> 241 | 282.0 -> 285.3 | 0 |
| v6 vs v5, suite 600-601 (fresh) | 28 | +2.6 ± 2.6 | 286 -> 283 | 409.2 -> 424.1 | 0 -> 0 |

Rejected: tracking several outages per hub (`rejected_v6a_multi_outage.py`): -2.2 ± 3.8, worst 20% 418.3 -> 407.7.
Known limits: relays are never used; some heavy long-distance orders are impossible without them (72/747 in heavy+long maps).
Recon is passive only. If every hub is blocked at once a crash or NFZ hits are still possible ("locked" test: 1 crash, 3 hits in 25 maps, v5 and hold alike).
Plan accuracy (`check_plans.py`): 98% of 2309 trips on the exact predicted tick, minimum landing battery 5.9.

# Stage 6: deliberate recon (v7, rollback baseline)

v7 = v6 + a "last call" scan: deliveries get first chance to pass a zone; 40 ticks before it is lost, one free drone is sent
if the hidden orders are worth the detour, the full trip is safe, and no committed route already passes it.
Public: 637.03 / 601.62 / 663.20 / 571.26 = 604.17 (v6 603.03). All 3 public zones scanned (v6: 2).

| Matched seeds, v7 vs v6 | n | Zones v6 -> v7 | Mean | Worst map | Worst 20% |
|---|---:|---:|---:|---:|---:|
| Ordinary zones, 1100-1109 (fresh) | 30 | 75 -> 88 of 90 | +3.7 ± 1.9 | 298 -> 303 | 306.2 -> 310.0 |
| Hard zones, 1100-1109 (fresh) | 30 | 29 -> 76 of 90 | +14.8 ± 3.8 | 293 -> 292 | 301.6 -> 311.6 |
| Other map kinds, 1200-1203 | 18 | 15 -> 17 of 18 | +1.0 ± 0.9 | 476 -> 480 | 491.9 -> 493.6 |
| Hard zones + severe storms, 1300-1307 | 24 | 20 -> 69 of 72 | +4.2 ± 5.1 | 235 -> 265 | 259.3 -> 274.6 |

Tuning (seeds 1000-1004 / 1010-1014): scanning at the first chance -5.7 ± 4.2 / +11.0 ± 5.0; RECON_LAST 20: -1.2 / +9.8; 40: +3.9 / +19.4; 70: -2.2 / +11.0.
The one crash in the storm set is identical in v6 and v7 (E_recon+ 1300, D01_H, no scan involved).

# Stage 7: heavy cargo (rejected, v7 kept)

Question: can orders over 7.5 kg (only a HEAVY can lift them) be served without losing ordinary deliveries? Tool: `heavy_bench.py`.
In v7 a HEAVY already gives most trips to heavy orders (about 2 light + 6 heavy), but earns about 1,450-1,750 points per 100 credits
against 3,100-3,500 for a SCOUT and 2,550-2,950 for a RUNNER. Fleet cost is the bottleneck, not planning.
The draft config holds no order data, so the bot cannot know at draft time that a map is heavy.

| Change vs v7 (matched seeds) | Seeds | n | Heavy delivered | Mean | Worst map | Worst 20% |
|---|---|---:|---:|---:|---:|---:|
| Heavy orders weighted x1.5 | 1400-1402 | 12 | 40 -> 43 of 842 | +1.9 ± 2.3 | 448 -> 447 | 448.0 -> 447.8 |
| Heavy orders weighted x1.5 | 1500-1502 (fresh) | 18 | 52 -> 56 of 1267 | -0.4 ± 1.6 | 256 -> 256 | 329.6 -> 329.6 |
| Weighted x3 | 1400-1402 | 12 | 40 -> 41 of 842 | -0.7 ± 3.1 | 448 -> 430 | 448.0 -> 441.4 |
| +1 HEAVY at every budget | 1400-1402 | 12 | 40 -> 97 of 842 | -6.3 ± 5.5 | 448 -> 455 | 448.0 -> 456.5 |
| +1 HEAVY at every budget, x1.5 | 1400-1402 | 12 | 40 -> 119 of 842 | -3.4 ± 7.5 | 448 -> 437 | 448.0 -> 447.2 |
| 2 HEAVY above 750, x1.5 | 1500-1502 (fresh) | 18 | 52 -> 102 of 1267 | -5.7 ± 5.4 | 256 -> 256 | 329.6 -> 329.6 |
| 1 HEAVY at <= 750, x1.5 | 1500-1502 (fresh) | 18 | 52 -> 105 of 1267 | -11.7 ± 4.2 | 256 -> 270 | 329.6 -> 312.5 |
| Planner pool respects lift capacity | 1400-1402 | 15 | 40 -> 31 of 1156 | -1.2 ± 3.3 | 311 -> 316 | 334.0 -> 323.2 |
| Planner pool respects lift capacity | 1600-1603 (fresh) | 20 | 54 -> 47 of 1521 | +0.6 ± 2.3 | 266 -> 267 | 311.8 -> 321.2 |

v6 vs v7 on 1500-1502: +0.8 ± 1.3, 54 heavy delivered. No crash, NFZ hit, invalid action or fallback in any run.
`rejected_v8_heavy.py` = v7 + the pool change (HEAVY_POOL) and an order weight (HEAVY_BOOST, off).
The pool change scored 609.26 on the four public maps (v7 604.17), but -0.5 ± 1.2 on 40 randomised public variants (4000-4009):
worst 529 -> 526, worst 20% 576.1 -> 575.8. The public gain is noise, so it stays rejected.

# Stage 8: drone-to-drone relays (rejected, v7 kept)

Engine (`relay_engine_test.py`): UNLOAD only within 25 units of a hub; any drone may LOAD there afterwards. Same-tick handoff works
only if the donor is earlier in the fleet list, otherwise +1 invalid. Freshness counts from the first LOAD; no relay bonus.

Optimistic census (`relay_census.py`, seeds 5000-5003, 28 maps): 702 orders impossible directly, 562 because of weight (a relay cannot help)
and 140 because of range (132 feasible with a relay). After paying for drone time they are worth 0-3.5 points per map
(pub_04: 8 orders, 27 gross, 5.5 net). Shorter trips add 0-4.3 points per map.

Tested: empty hub-to-hub flights and idle drones carry orders to a hub where they are worth more; the receiver plans after the drop.

| Variant vs v7 (matched seeds) | Seeds | n | Orders moved | Mean | Worst map | Worst 20% |
|---|---|---:|---:|---:|---:|---:|
| Strict | 5000-5002 | 12 | 2 | +1.2 ± 0.9 | 467 -> 467 | 483.7 -> 483.7 |
| Also orders already planned | 5000-5002 | 12 | 5 | -1.4 ± 2.7 | 467 -> 467 | 483.7 -> 482.8 |
| Drone time at 30% price | 5000-5002 | 12 | 15 | +0.9 ± 1.4 | 467 -> 461 | 483.7 -> 480.7 |
| Loose | 5000-5002 | 12 | 27 | -2.3 ± 3.0 | 467 -> 463 | 483.7 -> 481.6 |
| **Strict (fresh)** | 5100-5105 | 42 | 6 | **-0.7 ± 0.9** | 270 -> 270 | 347.4 -> 343.9 |

Fresh: 2 improved, 2 regressed, 38 unchanged. Public 603.08 (v7 604.17; pub_04 571.26 -> 568.96). No crash, NFZ hit, invalid action or fallback.
Not tested: planning both legs together with batching; one drone recharging mid-route with cargo aboard.

# Stage 9: blackout charging (v8_blackout, rollback baseline)

Bottleneck: ~250 drone-ticks/map docked at dark hubs with a low battery, mostly after flying there to fetch a job.
Removing blackouts gives v7 +53.1 ± 5.8 (n=28). Knowing all future outages gives only +6.8 ± 3.7 (n=14).
Changes: `_charge_first` (charge at a powered hub before a job at a dark one if it launches >= 5 ticks sooner),
4-tick top-up before trips landing at a dark hub, exact handling of several/overlapping outages.
Public: 637.03 / 601.62 / 657.17 / 583.81 = 609.08 (v7 604.17). Official check passed.

| Fresh matched seeds, v8_blackout vs v7 | n | Mean | Worst map | Worst 20% | Up/down/same |
|---|---:|---:|---:|---:|---:|
| 7 blackout kinds, 3100-3109 | 70 | +9.2 ± 2.2 | 267 -> 271 | 330.1 -> 341.0 | 43/21/6 |
| 4 kinds without blackouts, 3100-3103 | 16 | 0.0 (same scores) | 485 -> 485 | 520.0 -> 520.0 | 0/0/16 |
| Overlapping outages at one hub, 3100-3109 | 10 | +6.4 ± 5.2 | 473 -> 495 | 480.9 -> 500.1 | 7/3/0 |
| Second check: 5 suite kinds, 6300-6305 | 30 | +6.6 ± 2.2 | 273 -> 273 | 297.4 -> 306.5 | 11/5/14 |
| Second check: G_all, 6500-6503 | 4 | -9.3 ± 10.0 | 263 -> 243 | - | 1/3/0 |
| Second check: G_all, 7100-7109 | 10 | +9.3 ± 3.0 | 277 -> 288 | - | 6/0/4 |
| Second check: public variants + plain maps, 7000-7002 | 15 | +5.5 ± 2.7 | 571 -> 571 | 576.2 -> 583.9 | 5/0/10 |

Crashes 0, invalid 0; NFZ hits 0 -> 1 in 70 maps. Weak spot: pads+blackout -5.3 ± 3.7 (n=10), but +14 on 6300-6305 (n=6).
Rejected (tuning, n=14): several outages only -0.3 ± 3.4; that + ranking hubs by powered time -4.6 ± 4.4; top-up 6/8 alone +0.3/+1.2.

# Stage 10: recon follow-up (v8_recon, optional, not combined)

Cause of v7's 14 missed hard zones (1100-1109): in all 14, free drones could reach the zone but lacked charge.
Change: a docked drone may charge first if it would arrive within 12 ticks of the zone being lost. Those zones: 76 -> 88 of 90.
Fresh seeds 2100-2105, n=72: zones 198 -> 212 of 216, hidden points +3.9 ± 1.1, total score only +0.7 ± 0.9 (23/20/29),
worst map 230 -> 230, worst 20% 287.1 -> 288.0, ordinary deliveries 5651 -> 5561. Zones beside NFZs/blackouts: -3.6 ± 4.9 (n=6).
Public unchanged (604.17). No proven total gain, and untested together with v8_blackout.

# Stage 11: worst maps and low coverage (rejected)

`score_audit.py`, `worst_maps.py`: worst maps have full safety; points go to orders no drone can lift and orders nobody has time for.
Below 30% delivered the energy score is scaled down. Valuing every delivery more in that case (`rejected_v9_coverage.py`):
G_all 6400-6405 +16.3 ± 5.7 vs v7, but on top of v8_blackout it lost: 7100-7109 +0.2 vs +9.3 (n=10). Rejected.

# Stage 12: generalization checks and in-flight replanning (v9_replan, rollback baseline)

## Generalization check of the submitted bot (commit 785f842)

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

## Update: v9_replan is recommended over 785f842 (ACCEPT)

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

# Stage 13: carrying the plan forward (v11_warm, current submission)

Defect: v9 rebuilt the fleet plan from nothing every tick, so a good schedule could be lost.
v11 = v9 + (1) last tick's plan, minus finished orders, competes with the fresh one; (2) empty drones may also switch jobs when a drone has just emptied.
Public: 663.41 / 648.20 / 680.65 / 610.78 = 638.77 (v9 630.18; pub_01 -10.2 and pub_02 -4.8, pub_04 +23.1). Official check passed.

| v11 vs v9, fresh seeds | n | Mean | Worst map | Worst 20% | Better / worse / same |
|---|---:|---:|---:|---:|---:|
| 14 suite kinds, 12000-12002 (same rule behind a switch) | 42 | +7.7 ± 2.3 | 348 -> 351 | 449.3 -> 448.5 | 30/11/1 |
| Extreme maps, 13000-13031 (exact file) | 32 | +5.4 ± 2.5 | 249 -> 249 | 291.1 -> 289.8 | 15/12/5 |
| Hazards, tight, pads, public variants, 13000-13003 (exact file) | 40 | +4.8 ± 2.2 | 308 -> 306 | 404.2 -> 409.5 | 24/14/2 |

0 crashes, zone hits, invalid actions or fallbacks. Most CPU: 22.7 s with 8 maps running at once (v9 20.1 s).
Screened on seeds 11100-11101 (n=28, `v11_switches.py`): change (1) alone +6.1, then +3.3 ± 2.3 on fresh maps; change (2) alone -3.2 ± 2.4;
replan every tick +2.6; regret insertion +2.6; HEAVY steered away from light orders +0.6; TAU 55 +4.2, then +0.9 ± 2.2 on fresh maps;
smaller reserve +0.1; 5 stops 0.0; 4 trips +0.1; 2 trips -1.5. None adopted. v10 (leave before a no-fly zone closes): +1.5 ± 1.5, rejected.
