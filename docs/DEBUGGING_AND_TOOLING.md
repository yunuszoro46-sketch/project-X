# Debugging and Tooling (Decode the Storm)

This guide covers the local CLI, Viewer v2 replay console, Video Presentation Mode for your 3–5 minute submission video, Compare Mode, and common troubleshooting checks.

## Local CLI (`run.py`)

Run from inside `participant/` (`py` on Windows, `python3` on macOS/Linux):

```bash
# Run one scenario and launch Viewer v2 in your browser
py run.py --scenario pub_01_valley_ops --view

# Run across all 4 public scenarios and print the 0.70*Avg + 0.30*Min summary
py run.py --all

# Test a specific submission file
py run.py --bot SKY-042.py --all

# Pre-submission validation: AST security, fleet draft, CPU/wall-clock limits, determinism
py run.py --check --all

# Suppress periodic tick snapshot rows for concise output
py run.py --scenario pub_02_gale_corridor --no-snapshots

# Save a replay JSON directly without launching the viewer (great for Compare Mode)
py run.py --scenario pub_01_valley_ops --save-replay viewer/v1.json
```

`py run.py --check --all` verifies:
- AST security rules and allowed imports
- `select_fleet()` draft validity (if implemented)
- CPU limits (`init + select_fleet <= 5,000 ms`, total `decide() <= 30,000 ms`) and single-tick wall-clock cap (`<= 2,000 ms`)
- Exact frame-by-frame and event-log determinism across repeated runs

## Viewer v2 (`viewer/index.html`)

Running with `--view` writes `viewer/replay.json` and serves `viewer/index.html` over localhost. You can also open `viewer/index.html` directly and drag any replay `.json` file onto the canvas.

### Visual features & UI layout

- **Single slim top bar:** `Load` replay JSON, `Sample` replay, `Layers` popover (`Terrain`, `Wind`, `Trails`, `Sensors`, and `Labels`), and **`...`** (`More view options`) popover containing **Compare runs**, **Sound effects (`M`)**, and **Presentation mode (`V`)**.
- **5 procedural biomes:** `valley`, `coastal_gale`, `urban_night`, `mountain_frontier`, and `archipelago`.
- **Distinct class sprites & avatars:** visually separate `SCOUT`, `RUNNER`, and `HEAVY` drones on the canvas and in rosters.
- **Drafted Fleet Roster Strip:** shows each drafted drone's ID, class, battery, status, cargo count, and quick selection.
- **Tabbed right sidebar:**
  - **Summary:** live score breakdown, key stats (including `On time / Late` delivery counts), Fleet class counts + budget usage, and a collapsible Map key.
  - **Inspector:** click any drone, hub, or order to inspect live telemetry, including **perishable freshness bars**, cargo lists, `origin_hub_id`, `first_loaded_tick`, and remaining deadline/expiry ticks (plus quick-select chips and `Follow` / `Clear`). Storms, NFZs, and recon zones are visual overlays only and are not clickable inspector entities.
  - **Log:** event timeline with event filters and click-to-jump navigation to deliveries, `UNLOAD` relay transfers, `RECON_SCAN` unlocks, `NFZ_VIOLATION` events, and crashes.

> [!TIP]
> A mid-run snapshot score can briefly **dip** when new orders spawn because `total_possible_weighted` (the scoring denominator) grows as orders enter the scenario.

### Keyboard shortcuts

| Key | Action |
| :--- | :--- |
| `Space` | Play / pause playback |
| `ArrowLeft` / `ArrowRight` | Step 1 tick back / forward |
| `Home` | Jump to tick `0` |
| `F` | Toggle camera follow on the selected drone |
| `L` | Toggle drone/order `Labels` overlay |
| `M` | Toggle sound effects (SFX) |
| `V` | Toggle **Video Presentation Mode** |

### Recording your 3–5 minute video (`V`)

Press **`V`** to enter **Video Presentation Mode**. It hides peripheral debugging chrome and keeps the map, live score HUD, timeline, and key telemetry cleanly framed for screen recording your Replay Walkthrough (`30%` of the video score / `9.0%` of the Final Round).

**No AI-generated voiceovers:** Narrate your video with your own voice or use clear written captions.

Tip: use `debug_label` tags in your actions (up to 32 characters, zero scoring impact) to make decision states legible during walkthroughs:

```python
{"type": "MOVE", "drone_id": "D01_S", "x": 610.0, "y": 420.0, "debug_label": "rz1_scan"}
```

### Synced Compare Mode (`A` vs `B`)

Compare two versions of your controller side-by-side on the exact same tick timeline:

1. Save your baseline replay with `--save-replay`:
   `py run.py --scenario pub_01_valley_ops --save-replay v1.json`
2. Save or run your updated controller (`--save-replay v2.json` or `--view`).
3. Open Viewer v2, open the **`...`** (`More view options`) popover, and select **Compare runs**.
4. Load `v1.json` into Slot **A** and `v2.json` into Slot **B**.
5. Both canvases scrub in sync and display live `B vs A` score differences.

## Troubleshooting FAQ

**`python` opens the Microsoft Store on Windows.**
Use `py` instead (`py run.py --all`), or `python3` on macOS/Linux.

**`--check` fails with `SECURITY_FAIL` or `disallowed import`.**
- Only import from the allowed list in [API reference](API_REFERENCE.md#allowed-imports-and-sandbox-rules).
- Do not write `import skyfleet` or bare `import skyfleet.helpers`; use `from skyfleet.helpers import ...` or `import skyfleet.helpers as h`.
- Remove blocked builtins and alias names (`open`, `eval`, `exec`, `compile`, `__import__`, `breakpoint`, `input`, `globals`, `locals`, `vars`, `dir`, `memoryview`, `help`, `exit`, `quit`, `setattr`, `delattr`, `SystemExit`, `KeyboardInterrupt`, `BaseException`). Blocked builtin names in `BLOCKED_ALIAS_NAMES` are rejected whenever referenced/loaded (`ast.Load`) — for example, referencing an A* frontier named `open` in `while open:` or `open.append(...)`.
- If using `getattr`, pass a literal non-dunder string (`getattr(obj, "attr")`) and do not assign `getattr` to a variable.

**`--check` reports a fleet draft error.**
Check that `select_fleet(self, config)` returns either `None` or `1..14` dicts with valid `"drone_class"` (`"SCOUT"`, `"RUNNER"`, `"HEAVY"`) and `"home_hub"` values whose total cost is `<= config["fleet_budget"]`.

**`--check` fails timing limits (`5,000 ms` init, `30,000 ms` CPU total, or `2,000 ms` single tick).**
Profile where time is spent per tick using `time.perf_counter()` locally (remove `import time` before running `--check`). Precompute static hub distances in `__init__` and avoid unbounded combinatorial search inside `decide()`. Note that on Windows, `time.process_time()` has a `15.625 ms` clock quantization step, so very fast bots commonly report `0.0 ms` or `15.6 ms` — that is normal.

**`--check` fails the determinism check.**
Avoid unseeded randomness, iteration order over unsorted `set`s when breaking ties, or object-identity comparisons. Instantiate `self.rng = random.Random(seed)` with a fixed seed inside `__init__` and include explicit deterministic tie-breakers (such as `order["id"]` or `drone["id"]`).

**`SyntaxError` or `UnicodeDecodeError` after editing on Windows.**
Save your controller file as UTF-8 (with or without BOM) and remove smart quotes or stray non-Python characters.

**Drones unexpectedly crash when reaching a hub.**
Battery checks are strict: full `drain` is applied before docking, and if `battery + 1e-6 < drain`, the drone crashes even when its destination lies inside a hub's `25.0` dock radius. Inspect the tick right before the `CRASH` event in Viewer v2 to verify exact storm, NFZ, payload, and wind-drift drain.
