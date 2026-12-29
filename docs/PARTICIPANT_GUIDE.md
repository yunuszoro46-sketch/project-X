# Decode the Storm — Participant Guide

**Decode December Final Round** · Engine `2.1.0` · 5 hours · 40 teams · AI & coding agents allowed · Top-3 podium selection

You draft and command a heterogeneous fleet of delivery drones across a `1000 x 1000` disaster zone for `240` simulated ticks. Your controller runs online against unseen, over-subscribed maps (`145–205` orders each) featuring wind shifts, wind-coupled surging storms, dynamic no-fly zones (NFZs), hub power blackouts, perishable cold-chain cargo, hub-to-hub relays, and passive reconnaissance zones.

Do not modify files inside `skyfleet/` or `scenarios/`. Official evaluation runs only your single submitted `.py` file against the organizer's copy of the engine and scenario suite.

## Setup and quickstart

Requirements: Python 3.9 or newer (`numpy` is optional and pre-installed on the judging machine). The starter `bot.py` includes `from __future__ import annotations` so PEP 604 union syntax (`|`) works cleanly on Python 3.9+.

Run commands from inside the `participant/` folder. On Windows use `py`; on macOS or Linux use `python3`.

```bash
# Run the starter controller on the first public scenario and open Viewer v2
py run.py --scenario pub_01_valley_ops --view

# Evaluate your controller across all four public scenarios
py run.py --all

# Run AST security, CPU/wall-clock timing, fleet-draft, and determinism checks
py run.py --check --all
```

Useful flags for `run.py`:
- `--bot path/to/my_bot.py` tests a different controller file instead of `bot.py`.
- `--no-snapshots` hides the periodic tick table and prints only the final breakdown.
- `--save-replay path/to/replay.json` writes the replay JSON directly to disk (useful for Compare Mode without launching `--view`).

## Event format and deliverables

Each team submits **two** deliverables:

1. **Single Python controller file (`<team_code>.py`)** defining `class SkyFleetController` with `__init__(self, config)`, `decide(self, state)`, and optional `select_fleet(self, config)`.
2. **Explanatory Video (3–5 minutes)** walking through your design, replays, and trade-offs (use your own voice or clear written captions — **no AI-generated voiceovers**). Tip: press `V` in Viewer v2 to enter Video Presentation Mode while recording.

> [!NOTE]
> Follow the official event announcement for submission portal upload URL, assigned `<team_code>` prefix, and video file format/size limit.

### Final Round composite score (uncapped above 1000)

```text
Private Final = 0.70 * Avg(7 private scenarios) + 0.30 * Min(7 private scenarios)
Public Final  = 0.70 * Avg(4 public scenarios)  + 0.30 * Min(4 public scenarios)
Video Score   = video_score_100 * 10.0          (weighted at 30%, max 300.0 pts)

Composite     = 0.60 * Private Final + 0.10 * Public Final + 0.30 * (video_score_100 * 10.0)
```

Scenario scores have a `1000` base plus up to `+60.0` uncapped `early_bonus` (no hard `1000` clamp), and pass through uncapped into the Final Round composite.

| Pillar | Weight | Base composite points |
| :--- | :---: | :---: |
| Private hidden scenarios (7 maps) | `60%` | `600.0` (uncapped with `early_bonus`) |
| Public scenarios (4 maps) | `10%` | `100.0` (uncapped with `early_bonus`) |
| Explanatory video (3–5 min) | `30%` | `300.0` |

### Video rubric (`100%` video score = `30%` of Final Round)

| Criterion | Video weight | Final Round weight | What judges evaluate |
| :--- | :---: | :---: | :--- |
| Strategy & Trade-offs | `35%` | `10.5%` | Why you chose your fleet composition, routing, energy, and prioritization design over alternatives |
| Replay Walkthrough | `30%` | `9.0%` | Clear walkthrough of real recorded runs showing key decisions, hazards, and score outcomes |
| Generalization & Edge Cases | `20%` | `6.0%` | How your controller adapts to unseen maps, tight budgets, storms, NFZs, power blackouts, relays, perishables, and hidden orders |
| Clarity & Honest Limitations | `15%` | `4.5%` | Concise presentation, transparent credit/AI workflow summary, and candid failure modes or remaining weaknesses |

**No AI-generated voiceovers:** Narrate your video with your own voice or use clear written captions.

### Scenario score overview (1000 base + up to +60 bonus, uncapped)

| Component | Max points | Summary |
| :--- | :---: | :--- |
| `delivery_value` | `450` | Priority-weighted reward scaled by perishable freshness |
| `ontime_sla` | `250` | Priority-weighted freshness reward delivered on or before `deadline_tick` |
| `energy_efficiency` | `175` | Asymptotic curve `eff_raw / (eff_raw + 32.0)` scaled by delivery coverage |
| `fleet_safety` | `125` | Penalizes crashes, active NFZ violations, and invalid actions |
| `early_bonus` | `+60` | Uncapped early-turnaround bonus for on-time `CRITICAL` and `URGENT` deliveries |

If your controller raises an exception, returns an invalid fleet draft (`DRAFT_INVALID`), or exceeds a runtime limit on a scenario, it scores `0.0` on that scenario only while keeping valid scores from the remaining scenarios.

## Rules at a glance

| Allowed | Not allowed |
| :--- | :--- |
| Edit `bot.py` and organize helpers inside that single `.py` file | Modify `skyfleet/` or `scenarios/` (ignored during judging) |
| Use AI assistants, coding agents, and local tuning scripts | Import disallowed modules (`os`, `sys`, `subprocess`, `socket`, `requests`, etc.) |
| Import allowed stdlib modules, `numpy`, and `skyfleet.helpers` | Call `open()`, `eval()`, `exec()`, `compile()`, `dir()`, or access dunders/frames |
| Use `getattr(obj, "normal_attr")` with a constant string name | Use dynamic `getattr(obj, var)`, dunder `getattr`, or alias `getattr` |
| Use `random.Random(seed)` with a fixed seed in `__init__` | Submit multiple files or share/copy another team's submission |

## Folder layout

- `bot.py` — starter controller file (`class SkyFleetController`).
- `run.py` — local runner, replay exporter (`--save-replay`), Viewer v2 launcher (`--view`), and pre-submission checker (`--check`).
- `skyfleet/` — deterministic v2.1 engine (`2.1.0`), helpers, scorer, validator, and AST security sandbox.
- `scenarios/` — four public scenarios: `pub_01_valley_ops`, `pub_02_gale_corridor`, `pub_03_cold_chain_surge`, `pub_04_frontier_relay`.
- `viewer/index.html` — offline Viewer v2 replay console with biomes, sprites, fleet roster, layer toggles, Compare Mode, and Video Presentation Mode.
- `docs/` — complete API, physics, scoring, and tooling reference guides.

## Submission checklist

1. Keep all controller code in one file named `<team_code>.py` defining `class SkyFleetController`.
2. Run `py run.py --bot <team_code>.py --check --all` and confirm all checks pass with zero errors and deterministic replays.
3. Verify your runtime stays inside the judging limits:
   - `__init__` + `select_fleet`: `<= 5,000 ms` CPU time
   - Total `decide()` per scenario: `<= 30,000 ms` CPU time (`125 ms/tick` average)
   - Single-tick wall-clock cap: `<= 2,000 ms`
4. Only import from: `__future__`, `math`, `heapq`, `collections`, `itertools`, `statistics`, `random`, `dataclasses`, `typing`, `functools`, `bisect`, `copy`, `enum`, `json`, `numpy` (excluding `ctypeslib`, `f2py`, `distutils`, `testing`, and `npyio`), and `skyfleet.helpers` (via `from skyfleet.helpers import ...` or `import skyfleet.helpers as h`).
5. Prepare and upload your 3–5 minute explanatory video before the submission deadline.

> [!NOTE]
> The markdown guides below are the authoritative reference for Decode the Storm.

## Reference guides

- [API reference](API_REFERENCE.md) — `SkyFleetController` contract, `select_fleet()`, `config`, `state`, all 6 actions, `skyfleet.helpers`, sandbox rules, and invalid-action rules.
- [Rules and scoring](RULES_AND_SCORING.md) — tick order, 3 drone classes, exact physics & hazard rules (blackouts, wind-coupled surging storms), perishable freshness, passive recon, worked score example, and scenario overview.
- [Debugging and tooling](DEBUGGING_AND_TOOLING.md) — `run.py` CLI, Viewer v2 features & keyboard shortcuts, Video Presentation Mode (`V`), Compare Mode, `debug_label` tags, and troubleshooting FAQ.
