# Commit Crew: autonomous drone fleet for Decode the Storm

Team `commit_crew` · Team code `DD-2026-10BEAE7F` · Decode December Final Round · Engine 2.1.0

A drone fleet has 240 ticks to deliver medical and relief orders across a disaster zone with moving storms, no-fly zones, hub blackouts and more orders than it can serve. Our controller buys the fleet, then decides every drone's action on every tick.

The main idea is **plan, check, then fly**. A fast planner schedules the whole fleet. Before a drone takes on a job, a copy of the engine's movement and battery rules flies the full trip, and the drone goes only if it is predicted to land safely.

## What it does

| Capability | How it works |
|---|---|
| Fleet choice | Mixes SCOUTs, RUNNERs and one HEAVY. At $750 or less it skips the HEAVY to keep more drones |
| Order choice | Values each order as the scorer does: reward × priority × freshness, on-time credit and early bonus |
| Coordination | Plans up to three trips ahead per drone, with up to four orders per trip and no order assigned twice |
| Replanning | When a new order appears or a drone finishes its drops, drones flying empty can switch to a better job. Each new plan also competes with the previous one |
| Charging | Charges only what the next trip needs, and forecasts queues for charging pads |
| Blackouts | Charges at a powered hub first when that starts the job sooner |
| Recon | Scans zones in passing. Sends a drone only when a zone is about to be lost and the detour pays |

It does not use hub-to-hub relays. We built and tested them, and they did not raise the score.

## Architecture

```mermaid
flowchart TD
    S[Game state, every tick] --> F[Forecast<br/>wind, storms, no-fly zones, blackouts]
    F --> C{Drone carrying cargo?}
    C -- yes --> R[Re-check the route from here]
    C -- no --> P[Fleet planner<br/>insert orders, then improve]
    P --> X[Exact trip simulation<br/>charge, drops, landing]
    X -- unsafe --> G[Best safe single trip,<br/>charge, or return to hub]
    X -- safe --> A[Actions<br/>move, load, deliver, charge]
    R -- safe --> A
    R -- unsafe --> D[Reorder drops or divert to a hub]
    D --> A
    G --> A
    A --> E[Game engine]
    E --> S
```

## How a decision is made

1. **Forecast.** Predict wind, storm paths and surges for 110 ticks, and read the announced no-fly zones and blackouts.
2. **Plan.** Insert the most valuable order into the best drone's schedule until nothing more fits. Compare that with the previous plan and keep the better one. Then remove a few orders and re-insert them, keeping any improvement (large neighbourhood search). Later deliveries count for less.
3. **Check.** Simulate the first planned trip tick by tick, including charging, wind, detours and landing. If it fails, look for a safe single trip.
4. **Act.** Load, fly, deliver or charge. Loaded drones are re-checked every tick and can reorder their drops or divert.

## Safety and reliability

- **Battery:** trips are planned to land with 7 units in reserve. In flight, a drone diverts if the predicted reserve falls below 2.5.
- **Hazards:** routes steer around storms and active no-fly zones, and correct for wind. If every hub is blocked, a drone can hover until one opens.
- **Determinism:** the only randomness is a generator with a fixed seed, so the same map gives the same run.
- **Fallback:** if planning ever raises an error, a simple policy sends drones to the nearest hub to charge.
- **Implementation:** one Python 3.9+ file that uses only the standard library and `skyfleet.helpers`.

## Results

**Official public maps** (`run.py --check --all`, all checks passed):

| pub_01 | pub_02 | pub_03 | pub_04 | Composite |
|---:|---:|---:|---:|---:|
| 663.41 | 648.20 | 680.65 | 610.78 | **638.77** |

**Maps we generated ourselves.** These are not the private maps. Each row compares the final change, which carries the previous plan forward and replans when a drone empties, with the version before it on the same new maps. ± is the standard error.

| Map set | Maps | Average change | Worst map | Worst 20% average |
|---|---:|---:|---:|---:|
| All map types | 42 | +7.7 ± 2.3 | 348 → 351 | 449.3 → 448.5 |
| Extreme settings | 32 | +5.4 ± 2.5 | 249 → 249 | 291.1 → 289.8 |
| Hazards, tight budgets and public-map variants | 40 | +4.8 ± 2.2 | 308 → 306 | 404.2 → 409.5 |

Across these 114 maps it did better on 69, worse on 37 and the same on 8, with no crashes, no-fly-zone hits or invalid actions.

**Known limits:** orders over 7.5 kg are never delivered at budgets of $750 or less and mostly missed on heavy maps, blackouts still cost points, and maps that combine every hazard score far lower than the public ones.

## Run it

```bash
python3 run.py --bot submission/DD-2026-10BEAE7F.py --check --all
python3 run.py --bot submission/DD-2026-10BEAE7F.py --scenario pub_02_gale_corridor --view
```

## Files

| Path | Contents |
|---|---|
| [`submission/DD-2026-10BEAE7F.py`](submission/DD-2026-10BEAE7F.py) | **Final controller** (`commit_crew.py` is an identical copy) |
| [`submission/DD-2026-10BEAE7F_video.mp4`](submission/DD-2026-10BEAE7F_video.mp4) | Captioned video |
| [`submission/DD-2026-10BEAE7F_video_script.docx`](submission/DD-2026-10BEAE7F_video_script.docx) | Bangla-English video script |
| [`experiments/commit_crew_v9_replan.py`](experiments/commit_crew_v9_replan.py) | Previous version, kept for rollback |
| [`experiments/EXPERIMENT_LOG.md`](experiments/EXPERIMENT_LOG.md) | Every experiment, including the rejected ones |
| [`docs/PARTICIPANT_GUIDE.md`](docs/PARTICIPANT_GUIDE.md) | Organisers' original guide |

We built the controller, the tests and the video with Claude Code. The team set the goals, reviewed the results and chose the version to submit.
