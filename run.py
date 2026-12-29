#!/usr/bin/env python3
"""Participant CLI for running, checking, and viewing Decode the Storm bots."""

from __future__ import annotations

import argparse
import contextlib
import functools
import http.server
import io
import json
import socketserver
import sys
import time
import traceback
import types
import webbrowser
from pathlib import Path
from typing import Any

PARTICIPANT_DIR = Path(__file__).resolve().parent
if str(PARTICIPANT_DIR) not in sys.path:
    sys.path.insert(0, str(PARTICIPANT_DIR))

from skyfleet.engine import SimulationEngine
from skyfleet.scoring import aggregate_round_scores
from skyfleet.security import build_safe_builtins, validate_bot_source
from skyfleet.validator import validate_fleet_draft

MAX_INIT_CPU_MS = 5000.0
MAX_TOTAL_CPU_MS = 30000.0
MAX_TICK_WALL_MS = 2000.0


def _resolve_bot_path(raw_bot: str | None) -> Path:
    if raw_bot:
        p = Path(raw_bot)
        if p.exists():
            return p.resolve()
        candidate = PARTICIPANT_DIR / raw_bot
        if candidate.exists():
            return candidate.resolve()
        return p.resolve()
    cwd_bot = Path.cwd() / "bot.py"
    if cwd_bot.exists():
        return cwd_bot.resolve()
    return (PARTICIPANT_DIR / "bot.py").resolve()


def _scenarios_dir() -> Path:
    return PARTICIPANT_DIR / "scenarios"


def _list_all_scenarios() -> list[Path]:
    sdir = _scenarios_dir()
    if not sdir.exists():
        return []
    return sorted(sdir.glob("*.json"))


def _resolve_scenario_path(raw_scenario: str | None) -> Path:
    if raw_scenario:
        p = Path(raw_scenario)
        if p.is_file():
            return p.resolve()
        sdir = _scenarios_dir()
        if not raw_scenario.endswith(".json"):
            candidate = sdir / f"{raw_scenario}.json"
            if candidate.is_file():
                return candidate.resolve()
        candidate_exact = sdir / raw_scenario
        if candidate_exact.is_file():
            return candidate_exact.resolve()
        raise FileNotFoundError(
            f"Scenario '{raw_scenario}' not found (checked path and {sdir})."
        )

    all_scenarios = _list_all_scenarios()
    if not all_scenarios:
        raise FileNotFoundError(f"No scenario JSON files found in {_scenarios_dir()}.")
    for p in all_scenarios:
        if p.stem == "pub_01_valley_ops":
            return p.resolve()
    return all_scenarios[0].resolve()


def _load_controller_class(
    bot_path: Path,
    sandboxed: bool = False,
    suppress_output: bool = False,
) -> tuple[type[Any], str, types.ModuleType, float]:
    if not bot_path.is_file():
        raise FileNotFoundError(f"Bot file not found: {bot_path}")
    source = bot_path.read_text(encoding="utf-8-sig", errors="replace")
    bot_mod = types.ModuleType("skyfleet_bot")
    namespace = bot_mod.__dict__
    namespace["__name__"] = "skyfleet_bot"
    namespace["__file__"] = str(bot_path.name if sandboxed else bot_path)
    if sandboxed:
        namespace["__builtins__"] = build_safe_builtins()

    prev_mod = sys.modules.get("skyfleet_bot")
    sys.modules["skyfleet_bot"] = bot_mod
    t_cpu0 = time.process_time()
    try:
        ctx = (
            contextlib.ExitStack()
        )
        with ctx:
            if suppress_output:
                ctx.enter_context(contextlib.redirect_stdout(io.StringIO()))
                ctx.enter_context(contextlib.redirect_stderr(io.StringIO()))
            code = compile(source, str(bot_path.name if sandboxed else bot_path), "exec")
            exec(code, namespace)
    except BaseException:
        if prev_mod is None:
            sys.modules.pop("skyfleet_bot", None)
        else:
            sys.modules["skyfleet_bot"] = prev_mod
        raise
    load_cpu_ms = (time.process_time() - t_cpu0) * 1000.0
    if prev_mod is None:
        sys.modules.pop("skyfleet_bot", None)
    else:
        sys.modules["skyfleet_bot"] = prev_mod

    cls = namespace.get("SkyFleetController")
    if cls is None or not callable(cls):
        raise AttributeError(f"Class 'SkyFleetController' not found in {bot_path}")
    return cls, source, bot_mod, load_cpu_ms


class FleetDraftError(ValueError):
    """Raised when SkyFleetController.select_fleet() returns an invalid draft."""


def _run_single_scenario(
    controller_cls: type[Any],
    scenario_path: Path,
    record_replay: bool = False,
    team_name: str = "Local Bot",
    bot_mod: types.ModuleType | None = None,
    load_cpu_ms: float = 0.0,
    suppress_output: bool = False,
) -> dict[str, Any]:
    scenario = json.loads(scenario_path.read_text(encoding="utf-8-sig"))
    engine_meta = SimulationEngine(scenario, record_replay=False)
    init_config = engine_meta.get_init_config()

    prev_mod = sys.modules.get("skyfleet_bot")
    if bot_mod is not None:
        sys.modules["skyfleet_bot"] = bot_mod

    try:
        with contextlib.ExitStack() as out_ctx:
            if suppress_output:
                out_ctx.enter_context(contextlib.redirect_stdout(io.StringIO()))
                out_ctx.enter_context(contextlib.redirect_stderr(io.StringIO()))

            t_init_cpu = time.process_time()
            t_init_wall = time.perf_counter()
            draft_ctrl = controller_cls(init_config)

            raw_draft: Any = None
            if hasattr(draft_ctrl, "select_fleet") and callable(draft_ctrl.select_fleet):
                raw_draft = draft_ctrl.select_fleet(engine_meta.get_init_config())

            init_cpu_ms = load_cpu_ms + (time.process_time() - t_init_cpu) * 1000.0
            init_ms = (time.perf_counter() - t_init_wall) * 1000.0

        validated_draft: list[dict[str, str]] | None = None
        if raw_draft is not None:
            if type(raw_draft) is not list:
                raise FleetDraftError(
                    f"select_fleet() must return a plain list or None (got {type(raw_draft).__name__})."
                )
            known_hub_ids = {h["id"] for h in engine_meta.hubs}
            norm_draft, draft_errors = validate_fleet_draft(
                raw_draft,
                fleet_budget=engine_meta.fleet_budget,
                max_fleet_size=engine_meta.max_fleet_size,
                known_hub_ids=known_hub_ids,
            )
            if draft_errors:
                raise FleetDraftError(
                    "Invalid fleet draft: " + "; ".join(draft_errors)
                )
            validated_draft = norm_draft

        engine = SimulationEngine(
            scenario,
            record_replay=record_replay,
            fleet_draft=validated_draft,
        )

        if validated_draft is not None:
            with contextlib.ExitStack() as out_ctx:
                if suppress_output:
                    out_ctx.enter_context(contextlib.redirect_stdout(io.StringIO()))
                    out_ctx.enter_context(contextlib.redirect_stderr(io.StringIO()))
                final_init_config = engine.get_init_config()
                t1_cpu = time.process_time()
                t1_wall = time.perf_counter()
                controller = controller_cls(final_init_config)
                init_cpu_ms += (time.process_time() - t1_cpu) * 1000.0
                init_ms += (time.perf_counter() - t1_wall) * 1000.0
        else:
            controller = draft_ctrl

        if not hasattr(controller, "decide") or not callable(controller.decide):
            raise AttributeError("SkyFleetController must define a callable decide(state) method.")

        tick_times_ms: list[float] = []
        cpu_total_ms = 0.0
        snapshots: list[dict[str, Any]] = []
        tick_errors_total: list[str] = []

        for tick_idx in range(engine.max_ticks):
            obs = engine.get_observation()
            with contextlib.ExitStack() as out_ctx:
                if suppress_output:
                    out_ctx.enter_context(contextlib.redirect_stdout(io.StringIO()))
                    out_ctx.enter_context(contextlib.redirect_stderr(io.StringIO()))
                t_cpu0 = time.process_time()
                t0 = time.perf_counter()
                raw_actions = controller.decide(obs)
                dt_ms = (time.perf_counter() - t0) * 1000.0
                dt_cpu_ms = (time.process_time() - t_cpu0) * 1000.0
            tick_times_ms.append(dt_ms)
            cpu_total_ms += dt_cpu_ms

            if type(raw_actions) is not list:
                raise TypeError(
                    f"decide() at tick {tick_idx} must return a plain list (got {type(raw_actions).__name__})."
                )

            errs = engine.step(raw_actions)
            if errs:
                tick_errors_total.extend(errs)

            # Capture periodic snapshot rows for table display
            current_tick = engine.tick - 1
            if current_tick == 0 or current_tick % 40 == 0 or current_tick == engine.max_ticks - 1:
                sc = engine.get_score(as_of_tick=current_tick)
                avg_bat = (
                    sum(d["battery"] / d["max_battery"] * 100.0 for d in engine.drones)
                    / max(1, len(engine.drones))
                )
                crashes = sc["stats"]["crashed_drones"]
                snapshots.append(
                    {
                        "tick": current_tick,
                        "score": sc["total_score"],
                        "delivered": sc["stats"]["delivered_orders"],
                        "total_orders": sc["stats"]["total_orders"],
                        "avg_bat_pct": round(avg_bat, 1),
                        "crashes": crashes,
                        "nfz": sc["stats"]["nfz_violations"],
                        "invalid": sc["stats"]["invalid_actions"],
                        "tick_ms": round(dt_ms, 2),
                    }
                )
    finally:
        if bot_mod is not None:
            if prev_mod is None:
                sys.modules.pop("skyfleet_bot", None)
            else:
                sys.modules["skyfleet_bot"] = prev_mod

    score_data = engine.get_score()
    avg_ms = sum(tick_times_ms) / max(1, len(tick_times_ms))
    max_ms = max(tick_times_ms) if tick_times_ms else 0.0

    result: dict[str, Any] = {
        "scenario_id": engine.scenario_id,
        "scenario_name": engine.scenario_name,
        "scenario_path": str(scenario_path),
        "fleet_summary": dict(engine.fleet_summary),
        "init_ms": round(init_ms, 2),
        "init_cpu_ms": round(init_cpu_ms, 2),
        "cpu_total_ms": round(cpu_total_ms, 2),
        "avg_tick_ms": round(avg_ms, 3),
        "max_tick_ms": round(max_ms, 3),
        "score": score_data,
        "snapshots": snapshots,
        "errors_sample": tick_errors_total[:10],
        "replay": engine.get_replay_data(team_name=team_name) if record_replay else None,
    }
    return result


def _format_fleet(fs: dict[str, Any]) -> str:
    mode = "draft" if fs.get("custom_draft") else "default"
    return (
        f"S:{fs.get('SCOUT', 0)} R:{fs.get('RUNNER', 0)} H:{fs.get('HEAVY', 0)} "
        f"(${fs.get('total_cost', 0)}/${fs.get('budget', 0)}, {mode})"
    )


def _print_single_result(res: dict[str, Any], show_snapshots: bool = True) -> None:
    sc = res["score"]
    comp = sc["components"]
    stats = sc["stats"]

    print(f"\n=== Scenario: {res['scenario_name']} ({res['scenario_id']}) ===")
    print(f"Fleet: {_format_fleet(res['fleet_summary'])}")
    if show_snapshots and res["snapshots"]:
        print(
            f"{'Tick':>5} | {'Score':>7} | {'Deliv':>9} | {'AvgBat%':>7} | {'Crash':>5} | {'NFZ':>3} | {'Invalid':>7} | {'Time(ms)':>8}"
        )
        print("-" * 71)
        for snap in res["snapshots"]:
            deliv_str = f"{snap['delivered']}/{snap['total_orders']}"
            print(
                f"{snap['tick']:>5} | {snap['score']:>7.2f} | {deliv_str:>9} | "
                f"{snap['avg_bat_pct']:>6.1f}% | {snap['crashes']:>5} | "
                f"{snap['nfz']:>3} | {snap['invalid']:>7} | {snap['tick_ms']:>8.2f}"
            )

    print("\n--- Score Breakdown (1000 base + early bonus) ---")
    print(f"  Total Score       : {sc['total_score']:.2f} (1000 base + up to 60.00 bonus)")
    print(f"  delivery_value    : {comp['delivery_value']:.2f} / 450.00")
    print(f"  ontime_sla        : {comp['ontime_sla']:.2f} / 250.00")
    print(f"  energy_efficiency : {comp['energy_efficiency']:.2f} / 175.00")
    print(f"  fleet_safety      : {comp['fleet_safety']:.2f} / 125.00")
    print(f"  early_bonus       : +{comp.get('early_bonus', 0.0):.2f} / 60.00 bonus")
    print("--- Operational Summary ---")
    print(
        f"  Deliveries        : {stats['delivered_orders']}/{stats['total_orders']} "
        f"(on-time: {stats['ontime_orders']}, late: {stats['late_orders']})"
    )
    print(
        f"  Recon Zones       : {stats['recon_scanned']}/{stats['recon_total']}"
    )
    print(f"  Crashes           : {stats['crashed_drones']}")
    print(f"  NFZ Violations    : {stats['nfz_violations']}")
    print(f"  Invalid Actions   : {stats['invalid_actions']}")
    print(
        f"  Work / Battery    : {stats['useful_work']:.1f} / {stats['total_battery_used']:.1f} "
        f"(eff_raw: {stats.get('efficiency_raw', 0.0):.2f}, cov: {stats['coverage_factor']:.2f})"
    )
    print(
        f"  Timing            : init_cpu={res['init_cpu_ms']:.2f} ms, "
        f"decide_cpu={res['cpu_total_ms']:.2f} ms, "
        f"avg_wall={res['avg_tick_ms']:.3f} ms, max_wall={res['max_tick_ms']:.3f} ms"
    )
    if res["errors_sample"]:
        print(f"  Sample Action Errors ({len(res['errors_sample'])} shown):")
        for err in res["errors_sample"][:5]:
            print(f"    - {err}")


def _print_all_summary(results: list[dict[str, Any]]) -> None:
    print("\n" + "=" * 123)
    print("ALL SCENARIOS SUMMARY (1000 base + early bonus)")
    print("=" * 123)
    print(
        f"{'Scenario ID':<26} | {'Score':>7} | {'Val':>5} | {'SLA':>5} | {'Eff':>5} | {'Safe':>5} | {'Early':>6} | "
        f"{'Deliv':>7} | {'Rec':>3} | {'Cr':>2} | {'NFZ':>3} | {'Inv':>3} | {'CPU(ms)':>7} | {'Fleet':<10}"
    )
    print("-" * 123)
    scores: list[float] = []
    for res in results:
        sc = res["score"]
        c = sc["components"]
        st = sc["stats"]
        fs = res["fleet_summary"]
        scores.append(sc["total_score"])
        deliv_str = f"{st['delivered_orders']}/{st['total_orders']}"
        rec_str = f"{st['recon_scanned']}/{st['recon_total']}"
        early_str = f"+{c.get('early_bonus', 0.0):.1f}"
        fleet_str = f"{fs.get('SCOUT', 0)}/{fs.get('RUNNER', 0)}/{fs.get('HEAVY', 0)} ${fs.get('total_cost', 0)}"
        print(
            f"{res['scenario_id']:<26} | {sc['total_score']:>7.2f} | "
            f"{c['delivery_value']:>5.1f} | {c['ontime_sla']:>5.1f} | "
            f"{c['energy_efficiency']:>5.1f} | {c['fleet_safety']:>5.1f} | {early_str:>6} | "
            f"{deliv_str:>7} | {rec_str:>3} | {st['crashed_drones']:>2} | "
            f"{st['nfz_violations']:>3} | {st['invalid_actions']:>3} | "
            f"{res['cpu_total_ms']:>7.1f} | {fleet_str:<10}"
        )
    agg = aggregate_round_scores(scores)
    print("-" * 123)
    print(
        f"Aggregate (0.70 * Avg + 0.30 * Min): Final = {agg['final_score']:.2f} "
        f"(Avg = {agg['avg_score']:.2f}, Min = {agg['min_score']:.2f})"
    )


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        super().end_headers()

    def log_message(self, format: str, *args: Any) -> None:
        return


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def _launch_viewer(replay_data: dict[str, Any]) -> None:
    viewer_dir = PARTICIPANT_DIR / "viewer"
    viewer_dir.mkdir(parents=True, exist_ok=True)
    replay_path = viewer_dir / "replay.json"
    replay_path.write_text(json.dumps(replay_data), encoding="utf-8")

    index_path = viewer_dir / "index.html"
    if not index_path.is_file():
        print(f"Warning: {index_path} not found yet. Replay saved to {replay_path}.")

    handler = functools.partial(_QuietHandler, directory=str(viewer_dir))
    server = _ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}/index.html?replay=replay.json"

    print(f"\nReplay written to: {replay_path}")
    print(f"Serving viewer at: {url}")
    print("Press Ctrl+C to stop the viewer server.")

    try:
        webbrowser.open(url)
    except Exception:
        pass

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping viewer server.")
    finally:
        server.server_close()


def _compare_determinism(run_a: dict[str, Any], run_b: dict[str, Any]) -> tuple[bool, str]:
    if run_a["score"] != run_b["score"]:
        return False, f"Score mismatch: {run_a['score']} != {run_b['score']}"
    rep_a = run_a.get("replay")
    rep_b = run_b.get("replay")
    if rep_a is None or rep_b is None:
        return True, ""
    frames_a = rep_a.get("frames", [])
    frames_b = rep_b.get("frames", [])
    if len(frames_a) != len(frames_b):
        return False, f"Frame count mismatch: {len(frames_a)} != {len(frames_b)}"
    for fa, fb in zip(frames_a, frames_b):
        if fa != fb:
            return False, f"State diverged at tick {fa.get('tick')}"
    if rep_a.get("events") != rep_b.get("events"):
        return False, "Event log diverged between deterministic runs"
    return True, ""


def _run_check(bot_path: Path, scenario_paths: list[Path]) -> int:
    print(f"Running pre-submission self-check on: {bot_path}")
    if not bot_path.is_file():
        print(f"[FAIL] Bot file does not exist: {bot_path}")
        return 1

    source = bot_path.read_text(encoding="utf-8-sig", errors="replace")
    is_valid, sec_errors = validate_bot_source(source)
    if not is_valid:
        print("[FAIL] AST security validation failed:")
        for err in sec_errors:
            print(f"  - {err}")
        return 1
    print("[PASS] AST security & import check passed.")

    try:
        _load_controller_class(bot_path, sandboxed=True, suppress_output=True)
    except BaseException as exc:
        print(f"[FAIL] Could not load SkyFleetController ({type(exc).__name__}): {exc}")
        traceback.print_exc()
        return 1
    print("[PASS] SkyFleetController loaded in sandbox successfully.")

    failed = False
    for spath in scenario_paths:
        print(f"\nChecking scenario: {spath.name}")
        try:
            cls_1, _, mod_1, load_ms_1 = _load_controller_class(bot_path, sandboxed=True, suppress_output=True)
            run_1 = _run_single_scenario(
                cls_1, spath, record_replay=True, bot_mod=mod_1, load_cpu_ms=load_ms_1, suppress_output=True
            )
            cls_2, _, mod_2, load_ms_2 = _load_controller_class(bot_path, sandboxed=True, suppress_output=True)
            run_2 = _run_single_scenario(
                cls_2, spath, record_replay=True, bot_mod=mod_2, load_cpu_ms=load_ms_2, suppress_output=True
            )
        except FleetDraftError as exc:
            print(f"[FAIL] DRAFT_INVALID in {spath.name}: {exc}")
            failed = True
            continue
        except BaseException as exc:
            print(f"[FAIL] Runtime exception in {spath.name} ({type(exc).__name__}): {exc}")
            traceback.print_exc()
            failed = True
            continue

        timing_ok = True
        if run_1["init_cpu_ms"] > MAX_INIT_CPU_MS:
            print(
                f"[FAIL] Init CPU time {run_1['init_cpu_ms']:.2f} ms exceeds {MAX_INIT_CPU_MS:.0f} ms limit."
            )
            timing_ok = False
        if run_1["cpu_total_ms"] > MAX_TOTAL_CPU_MS:
            print(
                f"[FAIL] Total decide() CPU time {run_1['cpu_total_ms']:.2f} ms exceeds {MAX_TOTAL_CPU_MS:.0f} ms limit."
            )
            timing_ok = False
        if run_1["max_tick_ms"] > MAX_TICK_WALL_MS:
            print(
                f"[FAIL] Max tick wall time {run_1['max_tick_ms']:.2f} ms exceeds {MAX_TICK_WALL_MS:.0f} ms limit."
            )
            timing_ok = False

        if timing_ok:
            print(
                f"[PASS] Timing OK (init_cpu: {run_1['init_cpu_ms']:.2f} ms, "
                f"total_cpu: {run_1['cpu_total_ms']:.2f} ms, "
                f"avg_wall: {run_1['avg_tick_ms']:.3f} ms, max_wall: {run_1['max_tick_ms']:.3f} ms)."
            )
        else:
            failed = True

        det_ok, det_msg = _compare_determinism(run_1, run_2)
        if not det_ok:
            print(f"[FAIL] Determinism check failed: {det_msg}")
            failed = True
        else:
            print("[PASS] 100% deterministic across repeated runs.")

        sc = run_1["score"]
        st = sc["stats"]
        c = sc["components"]
        print(
            f"       Fleet: {_format_fleet(run_1['fleet_summary'])}"
        )
        print(
            f"       Score: {sc['total_score']:.2f} (1000 base + early bonus) "
            f"(val={c['delivery_value']:.1f}, sla={c['ontime_sla']:.1f}, "
            f"eff={c['energy_efficiency']:.1f}, safe={c['fleet_safety']:.1f}, "
            f"early=+{c.get('early_bonus', 0.0):.1f})"
        )
        print(
            f"       Ops: deliv={st['delivered_orders']}/{st['total_orders']}, "
            f"recon={st['recon_scanned']}/{st['recon_total']}, "
            f"crashes={st['crashed_drones']}, nfz={st['nfz_violations']}, "
            f"invalid={st['invalid_actions']}"
        )

    if failed:
        print("\n[RESULT] Self-check FAILED. Fix issues above before submitting.")
        return 1

    print("\n[RESULT] All pre-submission checks PASSED.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Decode the Storm Participant CLI: run, evaluate, check, and view your bot."
    )
    parser.add_argument(
        "--bot",
        default=None,
        help="Path to participant bot Python file (default: bot.py).",
    )
    parser.add_argument(
        "--scenario",
        default=None,
        help="Scenario name or path to JSON (default: pub_01_valley_ops).",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Run across all scenarios in participant/scenarios/.",
    )
    parser.add_argument(
        "--view",
        action="store_true",
        help="Write viewer/replay.json and open the interactive replay viewer.",
    )
    parser.add_argument(
        "--save-replay",
        default=None,
        help="Save replay JSON to the given path without starting the viewer server.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Run AST security, fleet draft, CPU/wall timing, and determinism checks.",
    )
    parser.add_argument(
        "--no-snapshots",
        action="store_true",
        help="Hide periodic tick snapshot table and show summary only.",
    )
    args = parser.parse_args(argv)

    if args.all and args.scenario:
        print(
            f"Warning: --all overrides --scenario '{args.scenario}'. Running all scenarios in {_scenarios_dir()}.",
            file=sys.stderr,
        )
    if args.check and args.view:
        print(
            "Warning: --view is ignored when running with --check.",
            file=sys.stderr,
        )

    bot_path = _resolve_bot_path(args.bot)

    try:
        if args.all:
            scenario_paths = _list_all_scenarios()
            if not scenario_paths:
                raise FileNotFoundError(f"No scenario files found in {_scenarios_dir()}.")
        else:
            scenario_paths = [_resolve_scenario_path(args.scenario)]
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.check:
        return _run_check(bot_path, scenario_paths)

    if not bot_path.is_file():
        print(f"Error: Bot file not found: {bot_path}", file=sys.stderr)
        return 1

    source = bot_path.read_text(encoding="utf-8-sig", errors="replace")
    sec_ok, sec_errs = validate_bot_source(source)
    if not sec_ok:
        print("Error: bot failed AST security check before execution (run with --check for details):", file=sys.stderr)
        for err in sec_errs:
            print(f"  - {err}", file=sys.stderr)
        return 1

    try:
        controller_cls, _, bot_mod, load_cpu_ms = _load_controller_class(bot_path)
    except BaseException as exc:
        print(f"Error loading bot '{bot_path}' ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1

    results: list[dict[str, Any]] = []
    for idx, spath in enumerate(scenario_paths):
        want_replay = (args.view or bool(args.save_replay)) and (idx == 0)
        try:
            res = _run_single_scenario(
                controller_cls,
                spath,
                record_replay=want_replay,
                team_name=bot_path.stem,
                bot_mod=bot_mod,
                load_cpu_ms=load_cpu_ms,
            )
        except FleetDraftError as exc:
            print(f"Error (DRAFT_INVALID) on {spath.name}: {exc}", file=sys.stderr)
            return 1
        except BaseException as exc:
            print(f"Error on {spath.name} ({type(exc).__name__}): {exc}", file=sys.stderr)
            return 1
        results.append(res)
        if not args.all:
            _print_single_result(res, show_snapshots=not args.no_snapshots)

    if args.all:
        _print_all_summary(results)

    if args.save_replay and results:
        replay = results[0].get("replay")
        if replay is not None:
            out_path = Path(args.save_replay).resolve()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(replay), encoding="utf-8")
            print(f"\nReplay saved to: {out_path}")
            if args.all:
                print(
                    f"Note: --save-replay saves the first scenario ({results[0]['scenario_id']})."
                )

    if args.view and results:
        replay = results[0].get("replay")
        if replay is not None:
            if args.all:
                print(
                    f"\nNote: --view displays the first scenario ({results[0]['scenario_id']})."
                )
            _launch_viewer(replay)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
