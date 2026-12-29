# Commit Crew: autonomous drone fleet for Decode the Storm

**[Play it in your browser](https://yunuszoro46-sketch.github.io/project-X/)** · [Watch the 3-minute video](submission/DD-2026-10BEAE7F_video.mp4) · [Read the controller](submission/DD-2026-10BEAE7F.py)

A drone fleet has 240 ticks to deliver medical and relief orders across a disaster zone, with moving storms, no-fly zones, hub blackouts and more orders than it can serve. Our controller buys the fleet, then decides every drone's action on every tick.

![Replay of our bot on public map 2: a drone scans a recon zone, then the fleet works around a no-fly zone and a growing storm](docs/images/replay.gif)

Built by team `commit_crew` (`DD-2026-10BEAE7F`) for the Decode December Final Round, engine 2.1.0.

**Contents:** [Play](#play-it) · [The challenge](#the-challenge) · [Our approach](#our-approach) · [Architecture](#architecture) · [How a decision is made](#how-a-decision-is-made) · [Design choices](#design-choices) · [Safety](#safety-and-reliability) · [Screenshots](#screenshots) · [Results](#results) · [Run it](#run-it-locally) · [Files](#files)

## Play it

Pick a map, spend the budget on your own mix of drones, and our autopilot flies them. The page then plays your match next to our bot's, with a score breakdown. Tick **Shuffle** to play on a rearranged version of the map.

[![The browser game: map choice, fleet shop and two matches side by side](docs/images/play.png)](https://yunuszoro46-sketch.github.io/project-X/)

The page runs the official engine and our submitted controller, both unmodified, using Python compiled for the browser ([Pyodide](https://pyodide.org)). There is no server. A match takes about 10 seconds on a laptop, and the first one also downloads Python.

## The challenge

| Drone | Cost | Speed | Lifts | Battery | Sensor range |
|---|---:|---:|---:|---:|---:|
| SCOUT | $80 | 42 | 4 kg | 85 | 160 |
| RUNNER | $110 | 32 | 7.5 kg | 115 | 100 |
| HEAVY | $150 | 22 | 16 kg | 155 | 80 |

- **Orders** are standard, urgent (worth 2×) or critical (worth 4×). Late deliveries earn half value and no on-time credit. Perishable cargo loses value every tick after it is first loaded.
- **Storms** cut speed to 55% and drain batteries 2.4 times as fast. They drift with the wind and can surge in size.
- **No-fly zones** cost safety points and battery for every tick spent inside.
- **Blackouts** switch off charging at a hub, with 15 ticks' warning.
- **Recon zones** hide orders until a drone flies close enough to scan them.

A map is scored out of 1000: delivery value (450), on-time delivery (250), energy efficiency (175) and safety (125), plus up to 60 for early critical and urgent deliveries. A set of maps counts 70% for its average and 30% for its worst map, so one bad map is expensive.

## Our approach

The main idea is **plan, check, then fly**. A fast planner schedules the whole fleet with simple estimates. Before a drone takes on a job, a copy of the engine's movement and battery rules flies the full trip, and the drone goes only if it is predicted to land safely.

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

## Design choices

**Which drones to buy.** On heavy and tight-budget maps, a HEAVY earned less than half as much per dollar as a SCOUT, but it is the only drone that can lift more than 7.5 kg. So the bot buys one HEAVY, up to four SCOUTs, then RUNNERs, and spends what is left on more SCOUTs. At $750 or less it buys two SCOUTs and fills up with RUNNERs.

**How far ahead to plan.** Three trips per drone. Later deliveries are discounted, because new orders, weather and blackouts keep changing the plan.

**How much to charge.** Only what the next trip needs plus the reserve. Pads are scarce, so a full battery for one drone means waiting for another.

**What we tried.** We kept a change only if it helped on newly generated maps, compared with the version before it. ± is the standard error.

| Idea | Average change | Decision |
|---|---:|---|
| Let empty drones switch jobs in flight | +12.0 ± 1.7 | Kept |
| Skip the HEAVY on tight budgets | +11.3 ± 4.3 | Kept |
| Charge at a powered hub before a blackout job | +9.2 ± 2.2 | Kept |
| Build on the previous plan | +6.0 ± 1.3 | Kept |
| Leave before a no-fly zone closes | +1.5 ± 1.5 | Dropped: too small to trust |
| Hub-to-hub relays | −0.7 ± 0.9 | Dropped: the flying time rarely pays off |
| Buy a HEAVY even on tight budgets | −11.7 ± 4.2 | Dropped: fewer deliveries overall |

## Safety and reliability

- **Battery:** trips are planned to land with 7 units in reserve. In flight, a drone diverts if the predicted reserve falls below 2.5.
- **Hazards:** routes steer around storms and active no-fly zones, and correct for wind. If every hub is blocked, a drone can hover until one opens.
- **Determinism:** the only randomness is a generator with a fixed seed, so the same map gives the same run.
- **Fallback:** if planning ever raises an error, a simple policy sends drones to the nearest hub to charge.
- **Implementation:** one Python 3.9+ file that uses only the standard library and `skyfleet.helpers`.

## Screenshots

These are frames from the [demo video](submission/DD-2026-10BEAE7F_video.mp4).

**Recon.** A drone crosses a recon zone and reveals six hidden orders. A few ticks later another drone is delivering one.

![Public map 2 just after a recon scan](docs/images/recon.png)

**Storms and no-fly zones.** The upper storm surges while the central no-fly zone is active.

![Public map 2 with a surging storm and an active no-fly zone](docs/images/storm.png)

**Blackout.** Every hub is dark. On the left, an earlier version has all seven drones stuck without power. On the right, the final bot still has two flying. It finished with 470 points against 420. We picked this generated map as a clear example; most gains are smaller.

![An earlier version and the final bot side by side during a full blackout](docs/images/blackout.png)

## Results

**Official public maps** (`run.py --check --all`, all checks passed). There were no crashes, no-fly-zone hits or invalid actions.

| Map | Score | Delivered | Fleet |
|---|---:|---:|---|
| Valley Ops | 663.41 | 98 of 145 | 5 SCOUT, 4 RUNNER, 1 HEAVY |
| Gale Corridor | 648.20 | 108 of 155 | 4 SCOUT, 5 RUNNER, 1 HEAVY |
| Cold Chain Surge | 680.65 | 115 of 160 | 5 SCOUT, 4 RUNNER, 1 HEAVY |
| Frontier Relay | 610.78 | 76 of 145 | 5 SCOUT, 5 RUNNER, 1 HEAVY |
| **Combined** (70% average, 30% worst) | **638.77** | | |

Our first version scored 583.47.

**Maps we generated ourselves.** These are not the private maps. Each row compares the final change, which carries the previous plan forward and replans when a drone empties, with the version before it on the same new maps. ± is the standard error.

| Map set | Maps | Average change | Worst map | Worst 20% average |
|---|---:|---:|---:|---:|
| All map types | 42 | +7.7 ± 2.3 | 348 → 351 | 449.3 → 448.5 |
| Extreme settings | 32 | +5.4 ± 2.5 | 249 → 249 | 291.1 → 289.8 |
| Hazards, tight budgets and public-map variants | 40 | +4.8 ± 2.2 | 308 → 306 | 404.2 → 409.5 |

Across these 114 maps it did better on 69, worse on 37 and the same on 8, with no crashes, no-fly-zone hits or invalid actions.

**Known limits**

- Orders over 7.5 kg are never delivered at budgets of $750 or less, and mostly missed on heavy maps.
- Drones can still get stuck at hubs without power.
- Maps that combine every hazard score far lower than the public ones, about 330 points.
- Our generated maps are our own guess at what unseen maps look like.

## Run it locally

You need Python 3.9 or newer and nothing else.

```bash
git clone https://github.com/yunuszoro46-sketch/project-X.git
cd project-X

# Official check on all four public maps
python3 run.py --bot submission/DD-2026-10BEAE7F.py --check --all

# Fly one map and open the replay viewer
python3 run.py --bot submission/DD-2026-10BEAE7F.py --scenario pub_02_gale_corridor --view

# Run the browser game, then open http://localhost:8000
python3 -m http.server
```

## Files

| Path | Contents |
|---|---|
| [`submission/DD-2026-10BEAE7F.py`](submission/DD-2026-10BEAE7F.py) | **Final controller** (`commit_crew.py` is an identical copy) |
| [`submission/DD-2026-10BEAE7F_video.mp4`](submission/DD-2026-10BEAE7F_video.mp4) | Captioned video, 3:03 |
| [`submission/DD-2026-10BEAE7F_video_script.docx`](submission/DD-2026-10BEAE7F_video_script.docx) | Bangla-English video script |
| [`index.html`](index.html), [`demo/`](demo) | The browser game |
| [`skyfleet/`](skyfleet), [`scenarios/`](scenarios), [`viewer/`](viewer), [`run.py`](run.py) | Organisers' engine, maps, replay viewer and runner, unmodified |
| [`experiments/EXPERIMENT_LOG.md`](experiments/EXPERIMENT_LOG.md) | Every stage of testing, including rejected ideas |
| [`experiments/commit_crew_v9_replan.py`](experiments/commit_crew_v9_replan.py) | Previous version, kept for rollback |
| [`docs/PARTICIPANT_GUIDE.md`](docs/PARTICIPANT_GUIDE.md) | Organisers' original guide, with the full rules linked |

## Credits

The game engine, maps and replay viewer were made by the Decode the Storm organisers. We built the controller, tests, browser game and video with Claude Code. The team set the goals, reviewed the results and chose the version to submit.
