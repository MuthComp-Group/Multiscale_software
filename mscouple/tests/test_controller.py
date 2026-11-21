#!/usr/bin/env python3
"""Unit tests for controller.py.

Synthetic monitor telemetry drives the controller through its decision paths
(grow, hold, revert, rejection ban, online floor fit, transition-cost source
and its per-path maximum), through the command line the Couette harness uses
and through the in-process Controller the manager holds (contract G1: result
keys, incremental tailing by offset, compact records, reload from
decisions.jsonl, candidates, applied counts, the bounded statistics span),
plus the closed-form rank pick against the exhaustive search it replaced,
and the Gate B decision rule (P0.2): trust region at 63, 126 and 252 ranks,
revert of a revert, partial grants, a floor at or above the accelerator's
pace, region bans and their expiry, stationarity, derived thresholds, the
constant measured-over-model gap, lazy capacity provisioning, the
between-segment noise and the accelerator slope; and the review's C-GB
findings: short segments are not observations, flat CPU service never
falls back to the prior, verifications wait through short segments, a
release must not be slower, whole-node steps (several per boundary since
2026-10-20) and the trust edge's
credit, a forced release below the reachable ceiling, and the harness's
segment length; and the Gate B repair round: lazy regret across
relaunches, closed regimes in the between-segment term, the accelerator
anchored at the current measurement and floored, g1 conditioning, ban
expiry against measured drift, the relaunch variance of a verification,
inconclusive growth verifications, the smooth rollover shape and compact
records. Standard library only:

    python -m unittest discover mscouple/tests
"""

import contextlib
import json
import math
import pathlib
import random
import statistics
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from mscouple import controller, monitor  # noqa: E402

# These tests were written against the lazy gate as it stood until 2026-11-19, when a growth
# beyond the slots held waited for it as a move back to a measured count does, and they exercise
# the gate's bookkeeping through such growths. Policy.lazy_requests keeps that rule for them;
# the default since then (a request does not wait) is checked by replaying E3 job 19401733
# (cluster/e3_replay.py), not here.
controller.Policy.lazy_requests = True

CONTROLLER = pathlib.Path(__file__).resolve().parent.parent / "controller.py"

A_MS, B_MS, G_MS = 74.0, 5.0, 27.0   # cpu_active(n) = A/n + B, accelerator G


def monitor_lines(ranks, windows=10, cycles=20, cpu_active=None, gpu_active=G_MS, atoms=14800,
                  jitter=0.0, seed=1, first=0):
    """{peer: [JSON line]} of windows first .. first + windows - 1 at the given MD rank count."""
    rng = random.Random(seed)
    cpu_active = A_MS / ranks + B_MS if cpu_active is None else cpu_active
    out = {}
    for peer, active, nranks in (("md", cpu_active, ranks), ("dpd", gpu_active, 1)):
        lines = []
        for w in range(first, first + windows):
            cycle = max(cpu_active, gpu_active) * (1.0 + jitter * rng.uniform(-1, 1))
            barrier = cycle - active
            lines.append(json.dumps({
                "interface": f"mpi://{peer}/interface", "window": w,
                "cycle_start": 1 + w * cycles, "cycle_end": (w + 1) * cycles, "cycles": cycles,
                "ranks": nranks, "solver_ms_max": active, "solver_ms_mean": active,
                "solver_ms_min": active, "mui_work_ms_max": 0.5, "mui_work_ms_mean": 0.5,
                "barrier_ms_max": barrier, "barrier_ms_mean": barrier,
                "cycle_ms_max": cycle, "cycle_ms_mean": cycle, "rank_imbalance": 1.0,
                "atoms_total": atoms, "atoms_rank_max": atoms / nranks,
                "atoms_rank_min": atoms / nranks, "monitor_overhead_ms": 0.01,
            }))
        out[peer] = lines
    return out


def write_monitor(seg_dir, ranks, **kwargs):
    """Two peers' monitor JSONL for a segment at the given MD rank count."""
    for peer, lines in monitor_lines(ranks, **kwargs).items():
        (pathlib.Path(seg_dir) / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")


def append_monitor(seg_dir, ranks, **kwargs):
    for peer, lines in monitor_lines(ranks, **kwargs).items():
        with open(pathlib.Path(seg_dir) / f"{peer}_monitor.jsonl", "a") as handle:
            handle.write("".join(line + "\n" for line in lines))


def run_controller(run_dir, seg_dir, current, remaining=400, next_index=1, extra=(),
                   b_ms=B_MS):
    cmd = [sys.executable, str(CONTROLLER), "--run-dir", str(run_dir), "--segment-dir",
           str(seg_dir), "--current-ranks", str(current), "--planned-ranks", str(current),
           "--remaining-cycles", str(remaining), "--next-index", str(next_index),
           "--max-ranks", "7", "--b-ms", str(b_ms), *extra]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    decision = json.loads((pathlib.Path(run_dir) / "decisions.jsonl").read_text().splitlines()[-1])
    return int(result.stdout.strip()), decision


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def segment(self, name, ranks, **kwargs):
        seg = self.run_dir / name
        seg.mkdir()
        write_monitor(seg, ranks, **kwargs)
        return seg

    def test_grows_from_underallocation(self):
        seg = self.segment("seg00", 2)
        choice, decision = run_controller(self.run_dir, seg, 2)
        self.assertEqual(choice, 4)
        self.assertEqual(decision["pick"], 4)
        self.assertGreater(decision["predicted_gain_s"], decision["required_gain_s"])

    def test_holds_at_balance(self):
        seg = self.segment("seg00", 4)
        choice, decision = run_controller(self.run_dir, seg, 4)
        self.assertEqual(choice, 4)
        self.assertIn("pick equals", decision["reason"])

    def test_capped_pick_is_reported_as_the_ceiling(self):
        # a heavy CPU peer whose balance point lies far above the ceiling of 7
        seg = self.segment("seg00", 7, cpu_active=2000.0 / 7 + B_MS, gpu_active=13.0)
        choice, decision = run_controller(self.run_dir, seg, 7)
        self.assertEqual(choice, 7)
        self.assertGreater(decision["balance_pick"], 7)
        self.assertIn("exceeds the ceiling 7", decision["reason"])

    def test_does_not_release_without_a_predicted_speed_up(self):
        # wall time: fewer ranks at the same predicted cycle save nothing
        seg = self.segment("seg00", 6)
        choice, decision = run_controller(self.run_dir, seg, 6)
        self.assertEqual(choice, 6)
        self.assertIn("pick equals", decision["reason"])

    def test_removed_tuning_options_are_refused(self):
        # tolerance, cost factor, scatter k, minimum improvement and windows, the
        # resource objective and its release step are derived or obsolete (P1.4)
        seg = self.segment("seg00", 6)
        for option in ("--tolerance", "--cost-factor", "--objective", "--min-windows", "--release-step"):
            with self.assertRaises(subprocess.CalledProcessError):
                run_controller(self.run_dir, seg, 6, extra=(option, "1"))

    def test_rejection_returns_last_accepted_and_bans(self):
        seg = self.segment("seg00", 2)
        choice, decision = run_controller(self.run_dir, seg, 2, extra=("--rejected", "4"))
        self.assertEqual(choice, 2)
        self.assertEqual(decision["banned"], [4])
        self.assertEqual((decision["action"], decision["reverted_from"]), ("revert", 4))
        # the next-best feasible count instead of holding at a banned pick
        choice, decision = run_controller(self.run_dir, seg, 2, next_index=2)
        self.assertEqual(choice, 3)
        self.assertIn("change 2 -> 3", decision["reason"])

    def test_revert_after_growth_that_slowed_the_run(self):
        seg0 = self.segment("seg00", 2)
        choice, _ = run_controller(self.run_dir, seg0, 2)
        self.assertEqual(choice, 4)
        # the run at 4 is much slower than at 2 (the accelerator's host service grew
        # far beyond the CPU peer's former pace, so no count between is predicted
        # faster either): revert, and ban 4 and above
        seg1 = self.segment("seg01", 4, gpu_active=60.0)
        choice, decision = run_controller(self.run_dir, seg1, 4, remaining=380, next_index=2)
        self.assertEqual((choice, decision["action"]), (2, "revert"))
        self.assertIn("reverting", decision["reason"])
        self.assertEqual((decision["ban_above"], decision["reverted_from"]), (4, 4))
        self.assertGreater(decision["verification"]["change"], 0.0)
        # back at 2 the revert is not verified and no count at or above 4 is chosen
        seg2 = self.segment("seg02", 2)
        choice, decision = run_controller(self.run_dir, seg2, 2, remaining=360, next_index=3)
        self.assertNotIn("verification", decision)
        self.assertLess(choice, 4)

    def test_floor_is_fitted_online_after_two_rank_counts(self):
        # No prior at all: the first decision runs with b = 0, the conservative
        # direction, and still grows toward the balance point.
        seg0 = self.segment("seg00", 2)
        choice, decision = run_controller(self.run_dir, seg0, 2, b_ms=0.0)
        self.assertEqual(decision["floor_source"], "prior")
        self.assertEqual(decision["floor_ms"], 0.0)
        self.assertAlmostEqual(decision["cpu_active_ms"], A_MS / 2 + B_MS, places=6)
        self.assertEqual(choice, 4)
        # The second segment observes a second rank count; two points on
        # T = a/n + b determine the floor exactly on noise-free telemetry.
        seg1 = self.segment("seg01", 4)
        choice, decision = run_controller(self.run_dir, seg1, 4, next_index=2, b_ms=0.0)
        self.assertEqual(decision["floor_source"], "online")
        self.assertAlmostEqual(decision["floor_ms"], B_MS, places=6)
        self.assertAlmostEqual(decision["floor_fit"]["a_ms"], A_MS, places=6)
        self.assertEqual(decision["floor_fit"]["points"], [[2, A_MS / 2 + B_MS], [4, A_MS / 4 + B_MS]])
        self.assertEqual(choice, 4)
        self.assertIn("pick equals", decision["reason"])

    def test_floor_fit_rejects_cpu_service_that_rises_with_ranks(self):
        # CPU active service that grows with rank count cannot come from
        # a/n + b with a > 0: no floor is fitted (the prior stays) and no gain
        # is predicted at a count not yet run.
        seg0 = self.segment("seg00", 2, cpu_active=42.0)
        run_controller(self.run_dir, seg0, 2)
        seg1 = self.segment("seg01", 4, cpu_active=45.0)
        _, decision = run_controller(self.run_dir, seg1, 4, next_index=2)
        self.assertEqual(decision["floor_source"], "flat")
        self.assertEqual(decision["floor_ms"], B_MS)
        self.assertIn("rejected", decision["floor_fit"])

    def segment_log(self, *records, tail=""):
        (self.run_dir / "segments.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in records) + tail)

    def harness_record(self, seg, ranks, overhead_s):
        """The Couette harness's record of a finished segment: 200 exchanges plus overhead."""
        cycle_ms = max(A_MS / ranks + B_MS, G_MS)
        return {"segment": 1, "attempt": 0, "dir": str(seg), "md_ranks": ranks, "dpd_ranks": 1,
                "production_cycles": 200, "wall_s": 200 * cycle_ms / 1000.0 + overhead_s}

    def test_segment_estimate_is_used_after_a_boundary(self):
        seg = self.segment("seg01", 4)
        self.segment_log(self.harness_record(seg, 4, 0.7))
        choice, decision = run_controller(self.run_dir, seg, 4, next_index=2)
        self.assertEqual(decision["cost_source"], "segment-estimate")
        self.assertAlmostEqual(decision["transition_cost_s"], 0.7, places=2)

    def test_default_prior_without_any_measurement(self):
        seg = self.segment("seg00", 2)
        _, decision = run_controller(self.run_dir, seg, 2)
        self.assertEqual((decision["cost_source"], decision["transition_cost_s"]), ("prior", 1.0))
        self.assertEqual(decision["cost_samples"], 0)

    def test_transition_events_are_the_measured_cost(self):
        # The manager's transition events win over the harness estimate and
        # over a passed value; the largest one is used. A half-written last
        # line (the manager appending) is ignored.
        seg = self.segment("seg01", 2)
        self.segment_log(
            self.harness_record(seg, 2, 0.7),
            {"event": "transition", "segment": 1, "cost_s": 0.8, "nodes": 1, "launch_path": "local"},
            {"event": "null_relaunch", "segment": 1, "passed": True},
            {"event": "transition", "segment": 2, "cost_s": 1.4, "nodes": 1, "launch_path": "local"},
            tail='{"event": "transition", "cost_s": 9')
        choice, decision = run_controller(self.run_dir, seg, 2, next_index=2,
                                          extra=("--transition-cost-s", "0.3",
                                                 "--transition-cost-source", "measured"))
        self.assertEqual(decision["cost_source"], "measured")
        self.assertAlmostEqual(decision["transition_cost_s"], 1.4)
        self.assertEqual(decision["cost_samples"], 2)
        # 400 exchanges x 15 ms saving = 6 s > 1.4 s: the decision is unchanged
        self.assertEqual(choice, 4)

    def test_passed_measured_cost_is_labelled_measured(self):
        # The review found a measured value recorded as "prior". A value the
        # manager passes as measured also ranks above the harness estimate.
        seg = self.segment("seg01", 2)
        self.segment_log(self.harness_record(seg, 2, 0.7))
        choice, decision = run_controller(self.run_dir, seg, 2, next_index=2,
                                          extra=("--transition-cost-s", "6.5",
                                                 "--transition-cost-source", "measured"))
        self.assertEqual((decision["cost_source"], decision["transition_cost_s"]), ("measured", 6.5))
        # 400 exchanges x 15 ms = 6 s predicted gain does not repay 6.5 s: the cost is the one applied
        self.assertEqual(choice, 2)
        self.assertIn("does not exceed", decision["reason"])

    def test_passed_cost_without_a_source_stays_the_prior(self):
        seg = self.segment("seg01", 2)
        _, decision = run_controller(self.run_dir, seg, 2, next_index=2,
                                     extra=("--transition-cost-s", "2.5"))
        self.assertEqual((decision["cost_source"], decision["transition_cost_s"]), ("prior", 2.5))
        # contract D: a passed value, with its label, ranks above the segment estimate
        self.segment_log(self.harness_record(seg, 2, 0.7))
        _, decision = run_controller(self.run_dir, seg, 2, next_index=2,
                                     extra=("--transition-cost-s", "2.5"))
        self.assertEqual((decision["cost_source"], decision["transition_cost_s"]), ("prior", 2.5))
        # without a passed value the estimate is used, as before
        _, decision = run_controller(self.run_dir, seg, 2, next_index=2)
        self.assertEqual(decision["cost_source"], "segment-estimate")
        self.assertAlmostEqual(decision["transition_cost_s"], 0.7, places=2)

    def cost_paths_log(self):
        # a satellite boundary over ssh cost 20 s; the boundary into the current
        # segment (seg02, one node, local) cost 0.8 s
        self.segment_log(
            {"event": "transition", "segment": 1, "cost_s": 20.0, "nodes": 2, "launch_path": "hostfile-ssh"},
            {"event": "transition", "segment": 2, "cost_s": 0.8, "nodes": 1, "launch_path": "local"},
            {"event": "transition", "segment": 2, "cost_s": 0.6, "nodes": 1, "launch_path": "local"})

    def test_measured_cost_is_the_largest_of_the_current_path(self):
        seg = self.segment("seg02", 2)
        self.cost_paths_log()
        choice, decision = run_controller(self.run_dir, seg, 2, next_index=3,
                                          extra=("--held-ranks", "7"))
        self.assertEqual((decision["cost_source"], decision["transition_cost_s"]), ("measured", 0.8))
        self.assertEqual((decision["cost_key"], decision["cost_samples"]), ([1, "local"], 2))
        # 400 exchanges x 15 ms = 6 s > 0.8 s: the cheap path does not block the growth
        self.assertEqual(choice, 4)

    def test_pick_beyond_the_slots_held_takes_the_path_onto_new_nodes(self):
        seg = self.segment("seg02", 2)
        self.cost_paths_log()
        # nothing held beyond the current count: the pick 4 lands on a second node, whose
        # boundary was measured (20 s over ssh); the satellite acquisition is not yet
        # measured, so the saving its bound defers is added to the gain required
        choice, decision = run_controller(self.run_dir, seg, 2, next_index=3,
                                          extra=("--held-ranks", "2"))
        self.assertEqual((decision["cost_source"], decision["transition_cost_s"]), ("measured", 20.0))
        self.assertEqual((decision["cost_key"], decision["cost_samples"], decision["held_ranks"]),
                         ([2, "hostfile-ssh"], 1, 2))
        self.assertEqual((decision["acquisition_s"], decision["acquisition_source"]),
                         (controller.ACQUISITION_BOUND_S, "bound"))
        self.assertAlmostEqual(decision["required_gain_s"], 20.0 + controller.ACQUISITION_BOUND_S
                               * decision["lcb_saving_ms"] / decision["t_current_ms"], places=4)
        self.assertEqual(choice, 2)
        self.assertIn("does not exceed", decision["reason"])
        # 3 is held: the best count whose gain repays its cheaper transition
        choice, decision = run_controller(self.run_dir, seg, 2, next_index=3,
                                          extra=("--held-ranks", "3"))
        self.assertEqual((choice, decision["point_pick"]), (3, 4))
        self.assertEqual((decision["transition_cost_s"], decision["cost_key"]), (0.8, [1, "local"]))

    def test_unknown_current_path_takes_every_path(self):
        # the boundary into the segment decided on was not measured: no key to match
        seg = self.segment("seg03", 2)
        self.cost_paths_log()
        choice, decision = run_controller(self.run_dir, seg, 2, next_index=4)
        self.assertEqual((decision["transition_cost_s"], decision["cost_key"]), (20.0, None))

    def test_transition_cost_source_is_hidden(self):
        result = subprocess.run([sys.executable, str(CONTROLLER), "--help"],
                                capture_output=True, text=True, check=True)
        # neither the option list, the usage line nor the description shows them
        for hidden in ("transition-cost-source", "TRANSITION_COST_SOURCE", "--held-ranks", "HELD_RANKS"):
            self.assertNotIn(hidden, result.stdout)


def exhaustive_pick(parallel_ms, b_ms, gpu_active, g1_ms, allocated, n_star, tolerance):
    """The enumeration monitor._rank_pick ran before Gate B, kept as the reference."""
    predicted = {
        n: max(parallel_ms / n + b_ms, gpu_active + g1_ms * (n - allocated))
        for n in range(1, max(1, math.ceil(n_star)) + 2)
    }
    best_ms = min(predicted.values())
    return min(n for n, value in predicted.items() if value <= best_ms * (1.0 + tolerance))


class ClosedFormPickTests(unittest.TestCase):
    def test_matches_the_exhaustive_search(self):
        rng = random.Random(7)
        cases = 0
        for _ in range(3000):
            allocated = rng.randint(1, 300)
            b_ms = rng.choice([0.0, rng.uniform(0.0, 10.0)])
            gpu = b_ms + rng.uniform(0.05, 40.0)
            cpu = rng.uniform(b_ms + 0.01, b_ms + 400.0)
            g1 = rng.choice([0.0, 0.0, rng.uniform(0.0, 0.2)])
            tol = rng.choice([0.0, 0.02, 0.1])
            parallel, n_star, pick = monitor.window_signals(cpu, gpu, allocated, b_ms, tol, g1)
            if n_star is None or n_star > 20000:
                continue
            cases += 1
            self.assertEqual(pick, exhaustive_pick(parallel, b_ms, gpu, g1, allocated, n_star, tol),
                             (cpu, gpu, allocated, b_ms, g1, tol))
        self.assertGreater(cases, 2000)

    def test_tolerance_zero_is_the_smallest_count_at_the_accelerator_pace(self):
        # A/n + b <= G first holds at n = ceil(A / (G - b)): 74 / (27 - 5) = 3.36 -> 4
        _, n_star, pick = monitor.window_signals(A_MS / 2 + B_MS, G_MS, 2, B_MS, 0.0)
        self.assertAlmostEqual(n_star, A_MS / (G_MS - B_MS))
        self.assertEqual(pick, 4)

    def test_balance_point_in_the_millions_is_cheap(self):
        # the enumeration would build a million-entry dict per window
        _, n_star, pick = monitor.window_signals(1.0e6 + 1.0, 1.0, 1, 0.0, 0.0)
        self.assertGreater(n_star, 1.0e6)
        self.assertEqual(pick, 1000001)


class InProcessTests(unittest.TestCase):
    """The Controller the manager holds for the run (contract G1)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def segment(self, name, ranks, **kwargs):
        seg = self.run_dir / name
        seg.mkdir()
        write_monitor(seg, ranks, **kwargs)
        return seg

    def consult(self, ctl, seg, n, applied=None, remaining=400, held=7, reachable=7, **kwargs):
        return ctl.consult(seg, n, n if applied is None else applied, remaining, held, reachable,
                           **kwargs)

    def records(self):
        return [json.loads(line) for line in (self.run_dir / "decisions.jsonl").read_text().splitlines()]

    def test_result_keys_and_the_command_line_agree(self):
        seg = self.segment("seg00", 2)
        result = self.consult(controller.Controller(self.run_dir, "md", "dpd"), seg, 2, segment_index=0)
        self.assertEqual(set(result), {"choice", "action", "reason", "stationary", "converged",
                                       "cpu_bound", "predicted_ms", "needs_slots", "record"})
        self.assertEqual((result["choice"], result["action"]), (4, "grow"))
        self.assertTrue(result["stationary"])
        self.assertFalse(result["converged"])
        self.assertFalse(result["cpu_bound"])
        self.assertEqual(result["needs_slots"], 0)
        # predicted cycle at the new count: the accelerator's pace
        self.assertAlmostEqual(result["predicted_ms"], G_MS)
        self.assertEqual(result["record"], self.records()[-1])
        # the command line is a thin wrapper around the same decision
        other = pathlib.Path(self.tmp.name) / "cli"
        other.mkdir()
        choice, decision = run_controller(other, seg, 2)
        self.assertEqual(choice, result["choice"])
        self.assertEqual(decision["reason"], result["reason"])

    def test_hold_at_balance_is_converged(self):
        seg = self.segment("seg00", 4)
        result = self.consult(controller.Controller(self.run_dir, "md", "dpd"), seg, 4)
        self.assertEqual((result["choice"], result["action"]), (4, "hold"))
        self.assertTrue(result["converged"])
        self.assertAlmostEqual(result["predicted_ms"], G_MS)

    def test_too_few_windows_is_not_stationary(self):
        seg = self.segment("seg00", 2, windows=2)
        result = self.consult(controller.Controller(self.run_dir, "md", "dpd"), seg, 2)
        self.assertEqual((result["choice"], result["action"]), (2, "hold"))
        self.assertFalse(result["stationary"])
        self.assertFalse(result["converged"])

    def test_missing_or_unaligned_telemetry_holds_without_raising(self):
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        seg = self.run_dir / "seg00"
        seg.mkdir()
        self.assertIn("no monitor telemetry", self.consult(ctl, seg, 2)["reason"])
        (seg / "md_monitor.jsonl").write_text("")
        (seg / "dpd_monitor.jsonl").write_text("")
        self.assertIn("no aligned", self.consult(ctl, seg, 2)["reason"])
        # the peers report different windows: nothing aligns, nothing piles up
        lines = monitor_lines(2, windows=5)
        (seg / "md_monitor.jsonl").write_text("\n".join(lines["md"]) + "\n")
        (seg / "dpd_monitor.jsonl").write_text("\n".join(monitor_lines(2, windows=5, cycles=7)["dpd"]) + "\n")
        result = self.consult(ctl, seg, 2)
        self.assertEqual(result["choice"], 2)
        self.assertLessEqual(len(ctl.telemetry.pending[0]) + len(ctl.telemetry.pending[1]), 10)

    def test_consult_reads_only_new_lines(self):
        seg = self.segment("seg00", 4, windows=3)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.assertEqual(self.consult(ctl, seg, 4)["record"]["windows"], 3)
        offsets = [tail.offset for tail in ctl.telemetry.tails]
        append_monitor(seg, 4, windows=2, first=3)
        check = mock.Mock(wraps=monitor.check_record)
        ctl.telemetry.tails[0].check = check
        record = self.consult(ctl, seg, 4)["record"]
        self.assertEqual(record["windows"], 5)
        self.assertEqual(check.call_count, 2)      # only the two new CPU-peer lines
        self.assertGreater(ctl.telemetry.tails[0].offset, offsets[0])
        # a line still being written is held back, then read once complete
        line = monitor_lines(4, windows=1, first=5)
        for peer in ("md", "dpd"):
            with open(seg / f"{peer}_monitor.jsonl", "a") as handle:
                handle.write(line[peer][0][:40])
        self.assertEqual(self.consult(ctl, seg, 4)["record"]["windows"], 5)
        for peer in ("md", "dpd"):
            with open(seg / f"{peer}_monitor.jsonl", "a") as handle:
                handle.write(line[peer][0][40:] + "\n")
        self.assertEqual(self.consult(ctl, seg, 4)["record"]["windows"], 6)

    def test_a_damaged_line_is_skipped_not_fatal(self):
        seg = self.segment("seg00", 4, windows=4)
        for peer in ("md", "dpd"):
            with open(seg / f"{peer}_monitor.jsonl", "a") as handle:
                handle.write('{"cycle_start": 81, "cycles": "twenty"}\nnot json\n')
        result = self.consult(controller.Controller(self.run_dir, "md", "dpd"), seg, 4)
        self.assertEqual(result["record"]["windows"], 4)
        self.assertEqual(result["record"]["skipped_lines"], 4)

    def test_records_stay_compact(self):
        seg = self.segment("seg00", 6, windows=3)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        sizes = []
        for k in range(40):
            append_monitor(seg, 6, windows=5, first=3 + 5 * k, jitter=0.01, seed=k)
            sizes.append(len(json.dumps(self.consult(ctl, seg, 6)["record"])))
        record = self.consult(ctl, seg, 6)["record"]
        self.assertEqual(record["windows"], 203)
        self.assertTrue(record["stationary"])
        self.assertNotIn("picks", record)
        lists = [v for v in record.values() if isinstance(v, list)]
        self.assertTrue(all(len(v) <= 2 for v in lists))
        self.assertLess(max(sizes[5:]) - min(sizes[5:]), 128)    # no per-window growth once stationary
        self.assertLess(max(sizes), 4000)

    def test_statistics_use_the_recent_span(self):
        # the accelerator slows after 12 windows; with a span of 8 the operating
        # point follows the recent windows only
        seg = self.segment("seg00", 4, windows=12)
        append_monitor(seg, 4, windows=12, first=12, gpu_active=40.0)
        with mock.patch.object(controller, "STATS_SPAN", 8):
            result = self.consult(controller.Controller(self.run_dir, "md", "dpd"), seg, 4)
        record = result["record"]
        self.assertEqual((record["windows"], record["steady_windows"], record["stats_span"]), (24, 23, 8))
        self.assertAlmostEqual(record["gpu_active_ms"], 40.0)

    def test_history_is_reloaded_by_a_new_controller(self):
        # seg00 at 2 by one Controller, seg01 at 4 by a fresh one (a continued run):
        # the floor fit still sees both rank counts, and a ban survives
        seg0 = self.segment("seg00", 2)
        first = controller.Controller(self.run_dir, "md", "dpd", policy=controller.Policy(b_ms=0.0))
        self.assertEqual(self.consult(first, seg0, 2)["choice"], 4)
        first.reject(seg0, 2, 6, segment_index=0)
        seg1 = self.segment("seg01", 4)
        second = controller.Controller(self.run_dir, "md", "dpd", policy=controller.Policy(b_ms=0.0))
        self.assertEqual(second.banned, {6})
        record = self.consult(second, seg1, 4, segment_index=1)["record"]
        self.assertEqual(record["floor_source"], "online")
        self.assertAlmostEqual(record["floor_ms"], B_MS, places=6)
        self.assertEqual(record["banned"], [6])

    def test_older_records_with_pick_arrays_reload(self):
        old = {"next_index": 2, "segment_dir": str(self.run_dir / "seg01"), "current_ranks": 7,
               "planned_ranks": 7, "remaining_cycles": 7808, "picks": [4] * 500, "banned": [5],
               "cpu_active_ms": 15.5, "t_current_ms": 32.4, "choice": 7, "reason": "holding"}
        (self.run_dir / "decisions.jsonl").write_text(json.dumps(old) + "\n" + '{"half": ')
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.assertEqual(ctl.banned, {5})
        self.assertEqual(list(ctl.observations), [(str(self.run_dir / "seg01"), 7)])
        op = ctl.observations[(str(self.run_dir / "seg01"), 7)]
        self.assertEqual((op["cpu"], op["cycle"]), (15.5, 32.4))
        self.assertEqual((ctl.last["choice"], ctl.last["current_ranks"]), (7, 7))

    def test_candidates_bound_the_choice(self):
        # balance point 4 from 2 ranks; the trust region ends at 2 x 2 = 4
        seg = self.segment("seg00", 2)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        # 4 is not a candidate: the fastest candidate inside the trust region
        result = self.consult(ctl, seg, 2, candidates=[1, 2, 3, 6, 8], reachable=7)
        self.assertEqual(result["choice"], 3)
        # no candidate between 2 and the bound: the trust region snaps to the next
        # candidate beyond it (credited at the edge 4, where the accelerator's pace
        # is already reached), never above the reachable ceiling
        result = self.consult(ctl, seg, 2, candidates=[1, 2, 6, 8], reachable=7)
        self.assertEqual(result["choice"], 6)
        result = self.consult(ctl, seg, 2, candidates=[1, 2, 3, 12])
        self.assertEqual(result["choice"], 3)
        # nothing above the current count: hold
        result = self.consult(ctl, seg, 2, candidates=[1, 2])
        self.assertEqual((result["choice"], result["action"]), (2, "hold"))

    def test_banned_candidates_are_skipped(self):
        seg = self.segment("seg00", 2)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        ctl.reject(seg, 2, 4)
        result = self.consult(ctl, seg, 2, candidates=[1, 2, 3, 4, 5, 6])
        self.assertEqual(result["choice"], 3)
        self.assertNotIn(result["choice"], ctl.banned)

    def test_needs_slots_beyond_the_held_ceiling(self):
        seg = self.segment("seg00", 2)
        # a growth onto unmeasured nodes must repay the path's bound and the acquisition;
        # over a long horizon it does, and the lazy gate is switched off here
        ctl = controller.Controller(self.run_dir, "md", "dpd", policy=controller.Policy(lazy=False))
        result = self.consult(ctl, seg, 2, held=3, reachable=7, remaining=100000)
        self.assertEqual((result["choice"], result["needs_slots"]), (4, 1))
        self.assertEqual(result["record"]["held_ranks"], 3)
        self.assertEqual(result["record"]["cost_source"], "bound")

    def test_partial_grant_is_verified_against_the_applied_count(self):
        # 2 -> 6 decided; the satellite gave 5; the run at 5 is slower than at 2
        # (the accelerator slowed): the growth is reverted and 5 and above banned
        seg0 = self.segment("seg00", 2)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        first = self.consult(ctl, seg0, 2, candidates=[1, 2, 6], reachable=8)
        self.assertEqual(first["choice"], 6)
        seg1 = self.segment("seg01", 5, cpu_active=A_MS / 5 + B_MS, gpu_active=75.0)
        result = self.consult(ctl, seg1, 5, applied=5, reachable=8, segment_index=1)
        self.assertEqual((result["choice"], result["action"]), (2, "revert"))
        self.assertEqual(result["record"]["verification"]["partial_of"], 6)
        self.assertEqual(result["record"]["ban_above"], 5)
        self.assertIn("growth 2 -> 5", result["reason"])
        # a partial grant that is faster stands
        other = pathlib.Path(self.tmp.name) / "other"
        other.mkdir()
        ctl = controller.Controller(other, "md", "dpd")
        (other / "seg00").mkdir()
        write_monitor(other / "seg00", 2)
        self.assertEqual(self.consult(ctl, other / "seg00", 2, candidates=[1, 2, 6], reachable=8)["choice"], 6)
        (other / "seg01").mkdir()
        write_monitor(other / "seg01", 5)
        result = self.consult(ctl, other / "seg01", 5, applied=5, reachable=8, segment_index=1)
        self.assertEqual(result["record"]["verification"]["partial_of"], 6)
        self.assertLess(result["record"]["verification"]["change"], 0.0)
        self.assertNotEqual(result["action"], "revert")

    def test_policy_rejects_unknown_constants(self):
        with self.assertRaises(TypeError):
            controller.Policy(tolerence=0.0)


def noisy_lines(ranks, windows, cpu, gpu, sigma=0.005, seed=1, first=0, cycles=50, drift=0.0, rho=0.0,
                gap=0.0, step_at=None, step=0.0):
    """{peer: [JSON line]} with per-window noise on both peers' active services.

    cpu, gpu: mean active services (ms); sigma: relative window scatter, AR(1)
    with coefficient rho; drift: relative change of the CPU service per
    window; step: relative CPU change from window step_at on; gap: the cycle's
    constant excess over max(active).
    """
    rng = random.Random(seed)
    state = [0.0, 0.0]
    out = {"md": [], "dpd": []}
    for w in range(first, first + windows):
        for k in range(2):
            z = rng.gauss(0.0, 1.0)
            state[k] = rho * state[k] + math.sqrt(1.0 - rho * rho) * z
        scale = 1.0 + drift * (w - first) + (step if step_at is not None and w >= step_at else 0.0)
        c = cpu * scale * (1.0 + sigma * state[0])
        g = gpu * (1.0 + sigma * state[1])
        cycle = max(c, g) * (1.0 + gap)
        for peer, active, nranks in (("md", c, ranks), ("dpd", g, 1)):
            out[peer].append(json.dumps({
                "window": w, "cycle_start": 1 + w * cycles, "cycle_end": (w + 1) * cycles,
                "cycles": cycles, "ranks": nranks, "solver_ms_mean": active,
                "barrier_ms_mean": cycle - active, "cycle_ms_mean": cycle, "atoms_total": 10000}))
    return out


def scaling(a_ms, b_ms, c_lin=0.0):
    """CPU active service of a/n + b + c n."""
    return lambda n: a_ms / n + b_ms + c_lin * n


class DecisionRuleTests(unittest.TestCase):
    """Gate B decision rule (P0.2, P1.3, P1.4) on noisy synthetic telemetry."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def segment(self, name, ranks, windows=40, append=False, **kwargs):
        seg = self.run_dir / name
        seg.mkdir(exist_ok=True)
        for peer, lines in noisy_lines(ranks, windows, **kwargs).items():
            with open(seg / f"{peer}_monitor.jsonl", "a" if append else "w") as handle:
                handle.write("".join(line + "\n" for line in lines))
        return seg

    def consult(self, ctl, seg, n, index, held=255, reachable=255, remaining=500000, cost=2.0, **kwargs):
        return ctl.consult(seg, n, n, remaining, held, reachable, transition_cost_s=cost,
                           transition_cost_source="measured", segment_index=index, **kwargs)

    def onto_new_node(self, run_dir=None, cost=5.0):
        """Consult keywords for a growth beyond the slots held whose boundary onto a second node
        was measured at `cost` (segments.jsonl) and whose acquisition is immediate: the lazy and
        lower-bound gates apply there, at the same cost as inside the slots held."""
        path = pathlib.Path(run_dir or self.run_dir) / "segments.jsonl"
        with open(path, "a") as handle:
            handle.write(json.dumps({"event": "transition", "segment": 0, "cost_s": cost, "nodes": 2,
                                     "launch_path": "hostfile-ssh"}) + "\n")
        return dict(new_nodes=2, launch_path="hostfile-ssh", acquisition_s=0.0)

    def test_thresholds_are_derived_from_the_declared_rate(self):
        normal = statistics.NormalDist()
        self.assertAlmostEqual(controller.Z, normal.inv_cdf(1.0 - controller.FALSE_DECISION_RATE))
        self.assertAlmostEqual(controller.Z_TWO_SIDED, normal.inv_cdf(1.0 - controller.FALSE_DECISION_RATE / 2))
        # the conditioning bound follows from the trust region and the rate (the review's 0.25)
        self.assertAlmostEqual(controller.CONDITIONING, (1.0 - 1.0 / controller.TRUST_FACTOR) / controller.Z)
        self.assertAlmostEqual(controller.CONDITIONING, 0.255, places=3)
        # 26 effective windows put the CUSUM reference within K/2 standard deviations
        self.assertEqual(controller.ARM_EFFECTIVE, 26)
        # Siegmund's two-sided in-control run length at the derived interval is the declared one
        k, h = controller.CUSUM_K, controller.CUSUM_H
        b = h + 1.166
        arl = (math.exp(2 * k * b) - 2 * k * b - 1) / (2 * k * k) / 2
        self.assertAlmostEqual(arl, controller.CUSUM_ARL0, delta=1.0)
        self.assertAlmostEqual(h, 7.03, places=2)

    def test_trust_region_and_online_fit_at_63_and_126_ranks(self):
        # example_couette-like scaling on 64-core nodes: A = 1470 ms*rank, b = 3, G = 13
        cpu = scaling(1470.0, 3.0)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        seg0 = self.segment("seg00", 63, cpu=cpu(63), gpu=13.0)
        first = self.consult(ctl, seg0, 63, 0)
        # one count, the prior floor b = 0: the step reaches the zero-floor balance estimate
        # 63 C / G = 127, beyond 2 x 63 (owner, 2026-10-25)
        self.assertEqual((first["choice"], first["action"]), (127, "grow"))
        self.assertEqual(first["record"]["floor_source"], "prior")
        seg1 = self.segment("seg01", 126, cpu=cpu(126), gpu=13.0, seed=2)
        second = self.consult(ctl, seg1, 126, 1)
        record = second["record"]
        self.assertLess(record["verification"]["change"], 0.0)          # the growth stands
        self.assertEqual(record["floor_source"], "online")                # 63/126: spread 0.33
        self.assertAlmostEqual(record["floor_ms"], 3.0, delta=0.5)
        # growth stops at the balance (owner, 2026-10-29): to the first count at or above the
        # balance point 147, where the accelerator no longer waits, not on toward 2 x 126
        self.assertEqual(second["action"], "grow")
        self.assertGreaterEqual(second["choice"], record["balance_pick"])
        self.assertEqual(second["choice"], record["balance_cap"])
        m = second["choice"]
        seg2 = self.segment("seg02", m, cpu=cpu(m), gpu=13.0, seed=3)
        third = self.consult(ctl, seg2, m, 2)
        # the balance the count measured places one rank higher (a 0.2% saving): no farther
        self.assertEqual((third["choice"], third["action"]), (third["record"]["balance_cap"], "grow"))
        m = third["choice"]
        fourth = self.consult(ctl, self.segment("seg03", m, cpu=cpu(m), gpu=13.0, seed=4), m, 3)
        self.assertEqual(fourth["action"], "hold")
        self.assertTrue(fourth["converged"])

    def test_floor_at_or_above_the_accelerator_is_cpu_bound_and_still_grows(self):
        # b = 15 > G = 13: no count reaches the accelerator's pace (M15); the run is
        # labelled and the count chosen by wall time, not frozen
        cpu = scaling(1470.0, 15.0)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        # the zero-floor balance estimate 63 C / G = 185 (126 launched: a partial grant)
        self.assertEqual(self.consult(ctl, self.segment("seg00", 63, cpu=cpu(63), gpu=13.0), 63, 0)["choice"], 185)
        result = self.consult(ctl, self.segment("seg01", 126, cpu=cpu(126), gpu=13.0, seed=2), 126, 1)
        self.assertTrue(result["cpu_bound"])
        self.assertTrue(result["reason"].startswith("CPU-bound at any allocation"))
        self.assertGreaterEqual(result["record"]["floor_ms"],
                                13.0 - controller.Z * result["record"]["floor_fit"]["se_b_ms"])
        # the balance estimate 126 C / G = 258 lies beyond 2 x 126: the reachable 255
        self.assertEqual((result["choice"], result["action"]), (255, "grow"))

    def test_an_accelerator_bound_run_is_never_labelled_cpu_bound(self):
        # integration round 3 (procs_auto): a null pair at 7 ranks that drifted under load
        # (CPU 26 then 15.5 ms) and the start snap to 6 leave two close counts with
        # SE(b) ~ 50 ms, so b >= G - Z SE(b) held trivially for the old unpooled fit; the
        # close counts now pool into one observation (no fit, no label), and the CPU
        # service (18 ms) lies far below the accelerator's (34 ms) at both counts
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.consult(ctl, self.segment("seg00", 7, cpu=26.2, gpu=47.4), 7, 0, held=7, reachable=7,
                     candidates=[7])
        self.consult(ctl, self.segment("seg01", 7, cpu=15.5, gpu=32.0, seed=2), 7, 1, held=7, reachable=7,
                     candidates=[2, 4, 6])
        result = self.consult(ctl, self.segment("seg02", 6, cpu=18.4, gpu=34.1, seed=3), 6, 2, held=7,
                              reachable=7, candidates=[2, 4, 6])
        fit = result["record"]["floor_fit"]
        self.assertEqual(fit["pooled"], [[6, 7]])
        self.assertEqual(result["record"]["floor_source"], "prior")
        self.assertFalse(result["cpu_bound"])
        self.assertFalse(result["reason"].startswith("CPU-bound"))
        self.assertEqual((result["choice"], result["action"]), (6, "hold"))

    def test_rollover_is_predicted_after_a_growth_that_slowed_the_run(self):
        # T = A/n + b + 0.05 n: the optimum is 171; a/n + b cannot see it from 63 and 126
        cpu = scaling(1470.0, 3.0, 0.05)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        # the zero-floor balance estimate 63 C / G = 143 (126 launched: a partial grant)
        self.assertEqual(self.consult(ctl, self.segment("seg00", 63, cpu=cpu(63), gpu=13.0), 63, 0)["choice"], 143)
        grow = self.consult(ctl, self.segment("seg01", 126, cpu=cpu(126), gpu=13.0, seed=2), 126, 1)
        self.assertEqual((grow["choice"], grow["action"]), (252, "grow"))
        result = self.consult(ctl, self.segment("seg02", 252, cpu=cpu(252), gpu=13.0, seed=3), 252, 2)
        record = result["record"]
        # slower than 126: 252 and above are banned; with three counts the rollover
        # term places the optimum between them instead of returning to 126
        self.assertGreater(record["verification"]["change"], 0.0)
        self.assertEqual((record["ban_above"], record["reverted_from"]), (252, 252))
        self.assertEqual(record["floor_source"], "online-rollover")
        self.assertEqual(result["action"], "release")
        self.assertTrue(126 < result["choice"] < 252, result["choice"])
        self.assertLess(abs(result["choice"] - 171), 30)

    def test_a_revert_is_never_verified_and_never_returns_a_banned_count(self):
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.assertEqual(self.consult(ctl, self.segment("seg00", 2, cpu=42.0, gpu=27.0), 2, 0,
                                      reachable=7, held=7)["choice"], 4)
        revert = self.consult(ctl, self.segment("seg01", 4, cpu=23.5, gpu=60.0, seed=2), 4, 1, reachable=7, held=7)
        self.assertEqual((revert["choice"], revert["action"]), (2, "revert"))
        self.assertEqual(revert["record"]["reverted_from"], 4)
        # back at 2 the run happens to be slower than it was at 4: the revert is not
        # verified (no revert of the revert) and 4 stays banned
        again = self.consult(ctl, self.segment("seg02", 2, cpu=65.0, gpu=27.0, seed=3), 2, 2, reachable=7, held=7)
        self.assertNotIn("verification", again["record"])
        self.assertNotEqual(again["action"], "revert")
        self.assertLess(again["choice"], 4)
        self.assertFalse(ctl.is_banned(again["choice"]))

    def test_region_ban_expires_on_a_regime_change(self):
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.consult(ctl, self.segment("seg00", 2, cpu=42.0, gpu=27.0), 2, 0, reachable=7, held=7)
        self.consult(ctl, self.segment("seg01", 4, cpu=23.5, gpu=60.0, seed=2), 4, 1, reachable=7, held=7)
        self.assertEqual(ctl.ban_above, 4)
        # long enough to arm the CUSUM (ARM_EFFECTIVE effective windows)
        seg2 = self.segment("seg02", 2, windows=80, cpu=42.0, gpu=27.0, seed=3)
        self.assertEqual(self.consult(ctl, seg2, 2, 2, reachable=7, held=7)["record"]["ban_above"], 4)
        self.assertIsNotNone(ctl.telemetry.reference)
        # the CPU peer's service drops by a third: a new regime ...
        self.segment("seg02", 2, windows=12, first=80, append=True, cpu=28.0, gpu=27.0, seed=4)
        result = self.consult(ctl, seg2, 2, 2, reachable=7, held=7)
        self.assertEqual(result["record"]["regime_change"]["direction"], "down")
        self.assertFalse(result["stationary"])
        self.assertEqual(ctl.ban_above, 4)          # decided once the new level is stationary
        # ... whose stationary level lies far beyond the drift the same-count pair
        # seg00/seg02 shows: the ban expires
        self.segment("seg02", 2, windows=40, first=92, append=True, cpu=28.0, gpu=27.0, seed=5)
        result = self.consult(ctl, seg2, 2, 2, reachable=7, held=7)
        self.assertTrue(result["stationary"])
        expiry = result["record"]["ban_expiry"]
        self.assertEqual(expiry["expired"]["ban_above"], 4)
        self.assertLess(expiry["shift"], -expiry["bound"])
        self.assertNotIn("ban_above", result["record"])
        self.assertIsNone(ctl.ban_above)

    def test_a_shift_within_the_measured_drift_keeps_the_bans(self):
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.consult(ctl, self.segment("seg00", 2, cpu=42.0, gpu=27.0), 2, 0, reachable=7, held=7)
        self.consult(ctl, self.segment("seg01", 4, cpu=23.5, gpu=60.0, seed=2), 4, 1, reachable=7, held=7)
        self.assertEqual(ctl.ban_above, 4)
        # back at 2 the load has drifted by 5% (a same-count pair that measures drift)
        self.consult(ctl, self.segment("seg02", 2, cpu=44.1, gpu=27.0, seed=3), 2, 2, reachable=7, held=7)
        seg3 = self.segment("seg03", 2, windows=80, cpu=44.1, gpu=27.0, seed=4)
        self.consult(ctl, seg3, 2, 3, reachable=7, held=7)
        self.assertIsNotNone(ctl.telemetry.reference)
        # a 3% level shift: a regime change for the CUSUM, drift for the bans
        self.segment("seg03", 2, windows=50, first=80, append=True, cpu=42.8, gpu=27.0, seed=5)
        self.consult(ctl, seg3, 2, 3, reachable=7, held=7)
        self.assertGreaterEqual(ctl.regime_changes, 1)
        self.segment("seg03", 2, windows=40, first=130, append=True, cpu=42.8, gpu=27.0, seed=6)
        result = self.consult(ctl, seg3, 2, 3, reachable=7, held=7)
        self.assertTrue(result["stationary"])
        self.assertEqual(ctl.ban_above, 4)
        records = [json.loads(line) for line in (self.run_dir / "decisions.jsonl").read_text().splitlines()]
        expiry = [r["ban_expiry"] for r in records if "ban_expiry" in r]
        self.assertTrue(expiry and all("expired" not in e for e in expiry), expiry)

    def test_stationarity_needs_steady_halves_and_a_span_from_the_autocorrelation(self):
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        drift = self.consult(ctl, self.segment("drift", 4, cpu=40.0, gpu=27.0, drift=0.004), 4, 0)
        self.assertFalse(drift["stationary"])
        # a warm-up (the first 10 windows 8% slow) is shed by the half test, and the
        # operating point is the steady level's
        seg = self.segment("warm", 4, windows=10, cpu=43.2, gpu=27.0)
        self.segment("warm", 4, windows=30, first=10, append=True, cpu=40.0, gpu=27.0, seed=2)
        warm = self.consult(ctl, seg, 4, 0)
        self.assertFalse(warm["stationary"])
        self.assertIn("halves differ", warm["reason"])
        for _ in range(8):
            warm = self.consult(ctl, seg, 4, 0)
        self.assertTrue(warm["stationary"])
        self.assertAlmostEqual(warm["record"]["cpu_active_ms"], 40.0, delta=0.3)
        iid = self.consult(ctl, self.segment("iid", 4, windows=24, cpu=40.0, gpu=27.0), 4, 0)
        self.assertTrue(iid["stationary"])
        # the same length of strongly autocorrelated windows is too short
        ar = self.consult(ctl, self.segment("ar", 4, windows=24, cpu=40.0, gpu=27.0, rho=0.95), 4, 0)
        self.assertFalse(ar["stationary"])
        self.assertIn("autocorrelation needs", ar["reason"])
        self.assertGreater(ar["record"]["windows_needed"], 24)

    def test_constant_measured_over_model_gap_changes_nothing(self):
        # gateA_auto_gpu at 7 ranks: CPU 15.5 ms, accelerator 31.9 ms, cycle 1.6% above
        # both; every smaller count down to the balance point 4 is predicted equal
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        result = self.consult(ctl, self.segment("seg00", 7, cpu=15.5, gpu=31.9, gap=0.016), 7, 0,
                              held=7, reachable=7, remaining=7808, cost=0.749, candidates=list(range(1, 8)))
        self.assertEqual((result["choice"], result["action"]), (7, "hold"))
        self.assertTrue(result["converged"])
        self.assertAlmostEqual(result["predicted_ms"], 31.9 * 1.016, delta=0.3)

    def test_lazy_provisioning_waits_until_the_regret_repays_the_transition(self):
        # beyond the slots held (2 held): 2 -> 4 saves 15 ms per exchange; the boundary onto
        # the new node costs 5 s
        beyond = self.onto_new_node()
        seg = self.segment("seg00", 2, windows=10, cycles=20, cpu=42.0, gpu=27.0)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        wait = self.consult(ctl, seg, 2, 0, reachable=7, held=2, remaining=10000, cost=5.0, **beyond)
        self.assertEqual(wait["action"], "hold")
        self.assertIn("lazy capacity provisioning", wait["reason"])
        self.assertFalse(wait["converged"])
        self.assertLess(wait["record"]["regret_s"], 5.0)
        self.segment("seg00", 2, windows=10, first=10, cycles=20, append=True, cpu=42.0, gpu=27.0, seed=5)
        go = self.consult(ctl, seg, 2, 0, reachable=7, held=2, remaining=10000, cost=5.0, **beyond)
        self.assertEqual((go["choice"], go["action"]), (4, "grow"))
        self.assertGreaterEqual(go["record"]["regret_s"], 5.0)
        # the ablation switch moves at once
        other = pathlib.Path(self.tmp.name) / "eager"
        other.mkdir()
        (other / "seg00").mkdir()
        for peer, lines in noisy_lines(2, 10, cycles=20, cpu=42.0, gpu=27.0).items():
            (other / "seg00" / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
        eager = controller.Controller(other, "md", "dpd", policy=controller.Policy(lazy=False))
        self.assertEqual(self.consult(eager, other / "seg00", 2, 0, reachable=7, held=2, remaining=10000,
                                      cost=5.0, **self.onto_new_node(other))["choice"], 4)
        # inside the slots held the same change does not wait (owner decision of 2026-10-08)
        inside = pathlib.Path(self.tmp.name) / "inside"
        inside.mkdir()
        (inside / "seg00").mkdir()
        for peer, lines in noisy_lines(2, 10, cycles=20, cpu=42.0, gpu=27.0).items():
            (inside / "seg00" / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
        held = controller.Controller(inside, "md", "dpd")
        now = self.consult(held, inside / "seg00", 2, 0, reachable=7, held=7, remaining=10000, cost=5.0)
        self.assertEqual((now["choice"], now["action"]), (4, "grow"))
        self.assertIn("lower bound", now["reason"])
        self.assertLess(now["record"]["regret_s"], 5.0)

    def test_a_change_inside_the_slots_held_does_not_wait_for_one_beyond_them(self):
        # 4 running, 6 held, 8 reachable on a further node: 8 (beyond the slots held) is
        # predicted fastest but waits for its lazy gate; 6, inside them, is taken now
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        seg = self.segment("seg00", 4, windows=10, cycles=20, cpu=40.0, gpu=10.0)
        result = self.consult(ctl, seg, 4, 0, held=6, reachable=8, remaining=10000, cost=5.0, node_slots=6,
                              **self.onto_new_node(cost=5.0))
        self.assertEqual((result["choice"], result["action"]), (6, "grow"))
        self.assertGreater(result["record"]["lcb_saving_ms"], 0.0)

    def test_saving_within_the_noise_is_not_taken(self):
        # CPU-bound (accelerator 5 ms): 21 ranks were measured, the run now holds 20;
        # 21 is 2% faster. Taken on quiet telemetry, not on 5% window scatter, inside the slots
        # held as beyond them (a point-estimate gate there chased the model's error in the
        # simulator of 2026-10-08)
        cpu = scaling(74.0, 5.0)
        for label, sigma, expect in (("quiet", 0.001, (21, "grow")), ("noisy", 0.05, (20, "hold"))):
            run = pathlib.Path(self.tmp.name) / label
            run.mkdir()
            ctl = controller.Controller(run, "md", "dpd")
            for index, n in enumerate((21, 20)):
                seg = run / f"seg{index:02d}"
                seg.mkdir()
                for peer, lines in noisy_lines(n, 40, cpu=cpu(n), gpu=5.0, sigma=sigma, seed=40 + index).items():
                    (seg / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
                result = self.consult(ctl, seg, n, index, reachable=21, held=21, cost=0.1,
                                      candidates=[n] if index == 0 else None)
            self.assertEqual((result["choice"], result["action"]), expect, label)
            if label == "noisy":
                self.assertIn("within the noise", result["reason"])
                self.assertTrue(result["converged"])
                self.assertLess(result["record"]["lcb_saving_ms"], 0.0)
                self.assertGreater(result["record"]["saving_ms"], 0.0)

    def test_between_segment_variance_comes_from_same_count_segments(self):
        # the null relaunch: two segments at 4 whose CPU services differ by 3%
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        first = self.consult(ctl, self.segment("seg00", 4, cpu=40.0, gpu=27.0), 4, 0, candidates=[4])
        self.assertEqual(first["record"]["between"]["dof"], 0)
        second = self.consult(ctl, self.segment("seg01", 4, cpu=41.2, gpu=27.0, seed=2), 4, 1, candidates=[4])
        between = second["record"]["between"]
        self.assertEqual(between["dof"], 1)
        self.assertAlmostEqual(between["cpu"], 0.03 / math.sqrt(2), delta=0.006)
        self.assertLess(between["gpu"], 0.005)

    def test_accelerator_growth_is_fitted_and_a_release_taken(self):
        # G = 10 + 0.08 n (the review's scenario c): past 99 ranks more CPU ranks
        # slow the accelerator; once two counts show it, the release is predicted
        cpu = scaling(1470.0, 3.0)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        grow = self.consult(ctl, self.segment("seg00", 63, cpu=cpu(63), gpu=10 + 0.08 * 63), 63, 0)
        self.assertEqual(grow["action"], "grow")
        m = grow["choice"]
        result = self.consult(ctl, self.segment("seg01", m, cpu=cpu(m), gpu=10 + 0.08 * m, seed=2), m, 1)
        fit = result["record"]["accelerator_fit"]
        self.assertEqual(fit["source"], "online")
        self.assertAlmostEqual(fit["g1"], 0.08, delta=0.01)
        self.assertEqual(result["action"], "release")
        self.assertLess(abs(result["choice"] - 99), 12)

    def test_growth_beyond_the_slots_held_spans_several_nodes(self):
        # 32-slot nodes, 126 held; 63 and 126 measured, so the trust region (the zero-floor
        # balance estimate 2336, beyond 2 x 126) admits four further nodes (158, 190, 222,
        # 254) and the model, far below the balance point, predicts the largest fastest:
        # one boundary takes all four
        # (owner, 2026-10-20; the one-node rule limited the step to 158 before)
        cpu = scaling(30000.0, 3.0)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.consult(ctl, self.segment("seg00", 63, cpu=cpu(63), gpu=13.0), 63, 0, held=126, reachable=255,
                     candidates=[63])
        candidates = list(range(1, 127)) + [158, 190, 222, 254]
        result = self.consult(ctl, self.segment("seg01", 126, cpu=cpu(126), gpu=13.0, seed=2), 126, 1,
                              held=126, reachable=255, candidates=candidates)
        self.assertEqual((result["choice"], result["action"], result["needs_slots"]), (254, "grow", 128))
        self.assertEqual(result["record"]["held_ranks"], 126)
        self.assertEqual(result["record"]["floor_source"], "online")
        # without the candidates node_slots prices the step but no longer bounds it: the trust region does
        other = pathlib.Path(self.tmp.name) / "no-candidates"
        other.mkdir()
        ctl = controller.Controller(other, "md", "dpd")
        for index, n in enumerate((63, 126)):
            seg = other / f"seg{index:02d}"
            seg.mkdir()
            for peer, lines in noisy_lines(n, 40, cpu=cpu(n), gpu=13.0, seed=index + 1).items():
                (seg / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
            last = self.consult(ctl, seg, n, index, held=126, reachable=1023, node_slots=32,
                                candidates=[63] if index == 0 else None)
        self.assertEqual((last["choice"], last["action"]), (1023, "grow"))
        # and without either, only the trust region: the balance estimate 2336, so the reachable 1023
        ctl = controller.Controller(pathlib.Path(self.tmp.name) / "no-candidates", "md", "dpd")
        free = self.consult(ctl, other / "seg01", 126, 1, held=126, reachable=1023)
        self.assertEqual(free["choice"], 1023)

    def test_a_count_beyond_the_trust_region_is_credited_at_its_edge(self):
        # one count (7 ranks, 70 ms CPU, accelerator 13 ms, prior b = 0) and one
        # whole node above the 7 held: the candidate 70 lies 10x away. It is
        # credited with the saving the model predicts at the trust edge, the zero-floor
        # balance estimate 7 C / G = 37 (70 -> 13.2 ms; 2 x 7 before 2026-10-25).
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        seg = self.segment("seg00", 7, cpu=70.0, gpu=13.0, sigma=0.001)
        candidates = list(range(1, 8)) + [70]
        result = self.consult(ctl, seg, 7, 0, held=7, reachable=70, remaining=100000, cost=10.0,
                              candidates=candidates)
        record = result["record"]
        self.assertEqual((result["choice"], result["action"], record["credited_at"]), (70, "grow", 37))
        self.assertAlmostEqual(record["saving_ms"], 56.8, delta=0.5)
        # a transition (with the acquisition's deferral) the credited gain does not repay
        (pathlib.Path(self.tmp.name) / "costly").mkdir()
        ctl = controller.Controller(pathlib.Path(self.tmp.name) / "costly", "md", "dpd")
        result = self.consult(ctl, seg, 7, 0, held=7, reachable=70, remaining=1000, cost=45.0,
                              candidates=candidates)
        self.assertEqual((result["choice"], result["action"]), (7, "hold"))
        self.assertIn("does not exceed the transition cost", result["reason"])

    def test_flat_cpu_service_never_buys_a_node(self):
        # The CPU peer at its floor: 20 ms at 63 and at 126 ranks, accelerator 13 ms,
        # 63-slot nodes, 126 held, idle nodes up to 1023. Whatever the sign of the
        # noisy slope a, no growth is predicted (C-GB-2: never the b = 0 prior).
        signs = set()
        candidates = list(range(1, 127)) + [189, 252, 315, 378]
        for seed in range(12):
            run = pathlib.Path(self.tmp.name) / f"flat{seed}"
            run.mkdir()
            ctl = controller.Controller(run, "md", "dpd")
            for index, n in enumerate((63, 126, 126)):
                seg = run / f"seg{index:02d}"
                seg.mkdir()
                for peer, lines in noisy_lines(n, 60, cpu=20.0, gpu=13.0, sigma=0.01,
                                               seed=100 * seed + index).items():
                    (seg / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
                for _ in range(4):
                    # consulted again, as the manager does, until the half test sheds a
                    # false alarm (no new windows: the regime only loses its oldest quarter)
                    result = self.consult(ctl, seg, n, index, held=126, reachable=1023, cost=10.0,
                                          candidates=[n] if index == 0 else candidates)
                    if result["stationary"]:
                        break
                self.assertTrue(result["stationary"], (seed, index))
                if index:
                    self.assertLessEqual(result["choice"], 126, (seed, index, result["reason"]))
                    self.assertNotEqual(result["record"]["floor_source"], "prior", seed)
                    signs.add(result["record"]["floor_fit"]["a_ms"] > 0.0)
        self.assertEqual(signs, {True, False})     # seeds on both sides of a = 0

    def test_a_short_segment_is_not_an_observation(self):
        # seg00 at 2 is stationary and grows to 4; seg01 at 4 ends after three slow
        # windows (a crash, a job end): neither its count nor the between-segment
        # noise may take it as measured (C-GB-1)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.assertEqual(self.consult(ctl, self.segment("seg00", 2, cpu=42.0, gpu=27.0), 2, 0,
                                      held=7, reachable=7)["choice"], 4)
        short = self.consult(ctl, self.segment("seg01", 4, windows=3, cpu=90.0, gpu=27.0, seed=2), 4, 1,
                             held=7, reachable=7)
        self.assertFalse(short["stationary"])
        self.assertEqual(sorted(n for _, n in ctl.observations), [2])
        reloaded = controller.Controller(self.run_dir, "md", "dpd")
        self.assertEqual(sorted(n for _, n in reloaded.observations), [2])
        # a two-window fragment at the same count leaves the between-segment noise alone
        self.consult(ctl, self.segment("seg02", 2, windows=3, cpu=46.2, gpu=27.0, seed=9), 2, 2,
                     held=7, reachable=7)
        again = self.consult(ctl, self.segment("seg03", 2, cpu=42.0, gpu=27.0, seed=3), 2, 3,
                             held=7, reachable=7)
        self.assertEqual(again["record"]["between"]["dof"], 1)
        self.assertLess(again["record"]["between"]["cycle"], 0.01)
        self.assertEqual(again["record"]["floor_fit"]["points"], [[2, again["record"]["cpu_active_ms"]]])
        self.assertEqual((again["choice"], again["action"]), (4, "grow"))

    def test_a_verification_waits_through_a_short_segment(self):
        # 2 -> 4 decided; seg01 at 4 (much slower) ends before it is stationary; the
        # continuation seg02 at 4 completes the verification (C-GB-4)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.consult(ctl, self.segment("seg00", 2, cpu=42.0, gpu=27.0), 2, 0, held=7, reachable=7)
        short = self.consult(ctl, self.segment("seg01", 4, windows=4, cpu=23.5, gpu=60.0, seed=2), 4, 1,
                             held=7, reachable=7)
        self.assertEqual(short["action"], "hold")
        self.assertEqual(short["record"]["pending_verification"]["to"], 4)
        result = self.consult(ctl, self.segment("seg02", 4, cpu=23.5, gpu=60.0, seed=3), 4, 2,
                              held=7, reachable=7)
        record = result["record"]
        self.assertEqual((result["choice"], result["action"], record["ban_above"]), (2, "revert", 4))
        self.assertGreater(record["verification"]["change"], 0.0)
        self.assertEqual(record["verification"]["windows"][0], record["verification"]["windows"][1])
        # a fresh Controller (a continued job) carries it from decisions.jsonl too
        other = pathlib.Path(self.tmp.name) / "continued"
        other.mkdir()
        for name, ranks, windows, gpu, seed in (("seg00", 2, 40, 27.0, 1), ("seg01", 4, 4, 60.0, 2),
                                                ("seg02", 4, 40, 60.0, 3)):
            seg = other / name
            seg.mkdir()
            cpu = 42.0 if ranks == 2 else 23.5
            for peer, lines in noisy_lines(ranks, windows, cpu=cpu, gpu=gpu, seed=seed).items():
                (seg / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
            result = self.consult(controller.Controller(other, "md", "dpd"), seg, ranks, int(name[-1]),
                                  held=7, reachable=7)
        self.assertEqual((result["action"], result["record"]["verification"]["to"]), ("revert", 4))
        # the count moved again before the verification: it is dropped
        moved = pathlib.Path(self.tmp.name) / "moved"
        moved.mkdir()
        ctl = controller.Controller(moved, "md", "dpd")
        for name, ranks, windows, gpu in (("seg00", 2, 40, 27.0), ("seg01", 4, 4, 60.0), ("seg02", 3, 40, 27.0)):
            seg = moved / name
            seg.mkdir()
            for peer, lines in noisy_lines(ranks, windows, cpu=84.0 / ranks, gpu=gpu).items():
                (seg / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
            result = self.consult(ctl, seg, ranks, int(name[-1]), held=7, reachable=7)
        self.assertNotIn("verification", result["record"])

    def test_a_release_stands_only_if_it_is_not_slower(self):
        # G = 10 + 0.08 n: 63 -> m -> a release near 99 (as in the accelerator test);
        # at the released count the cycle is 0.3% slower than before, within the
        # growth rule's bound, yet the release is reverted: held slots are free
        cpu = scaling(1470.0, 3.0)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        m = self.consult(ctl, self.segment("seg00", 63, cpu=cpu(63), gpu=10 + 0.08 * 63, sigma=0.01),
                         63, 0)["choice"]
        release = self.consult(ctl, self.segment("seg01", m, cpu=cpu(m), gpu=10 + 0.08 * m, sigma=0.01, seed=2),
                               m, 1)
        self.assertEqual(release["action"], "release")
        r = release["choice"]
        before = release["record"]["t_current_ms"]
        result = self.consult(ctl, self.segment("seg02", r, cpu=cpu(r), gpu=before * 1.003, sigma=0.01, seed=5),
                              r, 2)
        verification = result["record"]["verification"]
        self.assertGreater(verification["change"], 0.0)
        self.assertLess(verification["change"], controller.Z * verification["se_change"])
        self.assertEqual(verification["bound"], 0.0)
        # the release failed: counts at or below it are banned and the run leaves it
        # (to the count left, or to one between that the model, with the released
        # count measured, now predicts faster)
        self.assertEqual((result["record"]["ban_below"], result["record"]["reverted_from"]), (r, r))
        self.assertTrue(r < result["choice"] <= m, result["choice"])
        self.assertIn("did not make the cycle faster", result["reason"])

    def test_a_ceiling_below_the_running_count_forces_a_release(self):
        # an elastic node expired: 8 ranks run, the slots now place 6 (C-GB-8)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        seg = self.segment("seg00", 8, windows=3, cpu=84.0 / 8, gpu=27.0)
        early = self.consult(ctl, seg, 8, 0, held=6, reachable=6)
        self.assertFalse(early["stationary"])
        self.assertEqual((early["choice"], early["action"], early["needs_slots"]), (6, "release", 0))
        self.assertTrue(early["record"]["forced"])
        self.assertIn("reachable ceiling 6", early["reason"])
        # with candidates and a ban, the largest allowed candidate at or below the ceiling
        ctl.banned.add(4)
        capped = self.consult(ctl, seg, 8, 0, held=6, reachable=6, candidates=[1, 2, 3, 4, 8])
        self.assertEqual((capped["choice"], capped["action"]), (3, "release"))
        ctl.banned.clear()
        # stationary: the fastest predicted count the slots place
        self.segment("seg00", 8, windows=37, first=3, append=True, cpu=84.0 / 8, gpu=27.0, seed=2)
        late = self.consult(ctl, seg, 8, 0, held=6, reachable=6)
        self.assertTrue(late["stationary"])
        self.assertEqual((late["choice"], late["action"]), (6, "release"))
        self.assertTrue(late["record"]["forced"])
        self.assertLessEqual(late["choice"], 6)
        # the next segment does not verify the forced release
        after = self.consult(ctl, self.segment("seg01", 6, cpu=14.0, gpu=27.0, seed=3), 6, 1, held=6, reachable=6)
        self.assertNotIn("verification", after["record"])
        self.assertNotIn("pending_verification", after["record"])
        # the accelerator slows with CPU ranks (4: 18 ms, 8: 26 ms): the fastest count the
        # slots place is not the largest, and the move is made whatever it costs
        other = pathlib.Path(self.tmp.name) / "slope"
        other.mkdir()
        ctl = controller.Controller(other, "md", "dpd")
        for index, (n, gpu) in enumerate(((4, 18.0), (8, 26.0))):
            seg = other / f"seg{index:02d}"
            seg.mkdir()
            for peer, lines in noisy_lines(n, 40, cpu=40.0 / n, gpu=gpu, seed=index + 7).items():
                (seg / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
            reachable = 8 if index == 0 else 6
            result = self.consult(ctl, seg, n, index, held=reachable, reachable=reachable, cost=1.0e6)
        self.assertEqual(result["record"]["accelerator_fit"]["source"], "online")
        self.assertEqual((result["action"], result["record"]["forced"]), ("release", True))
        self.assertLess(result["choice"], 6)
        self.assertIn("fastest predicted count", result["reason"])


class RepairRoundTests(unittest.TestCase):
    """Gate B repair round: lazy regret across relaunches, drift in the between-segment term,
    the accelerator anchored at the current measurement and floored, g1 conditioning, the
    relaunch variance of a verification, inconclusive growth verifications, the smooth
    rollover shape and compact records."""

    setUp = DecisionRuleTests.setUp
    tearDown = DecisionRuleTests.tearDown
    segment = DecisionRuleTests.segment
    consult = DecisionRuleTests.consult
    onto_new_node = DecisionRuleTests.onto_new_node

    def test_lazy_regret_carries_across_a_same_count_relaunch(self):
        # beyond the slots held: 2 -> 4 saves 15 ms per exchange; the boundary onto the new
        # node costs 5 s; 200 exchanges a segment
        beyond = self.onto_new_node()
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        seg0 = self.segment("seg00", 2, windows=10, cycles=20, cpu=42.0, gpu=27.0)
        wait = self.consult(ctl, seg0, 2, 0, reachable=7, held=2, remaining=10000, cost=5.0, **beyond)
        self.assertIn("lazy capacity provisioning", wait["reason"])
        self.assertLess(wait["record"]["regret_s"], 5.0)
        # a safety or null relaunch at the same count: the regret is not lost
        seg1 = self.segment("seg01", 2, windows=10, cycles=20, cpu=42.0, gpu=27.0, seed=5)
        go = self.consult(ctl, seg1, 2, 1, reachable=7, held=2, remaining=10000, cost=5.0, **beyond)
        self.assertEqual((go["choice"], go["action"]), (4, "grow"))
        self.assertEqual(go["record"]["exchanges_before"], 200)
        self.assertGreaterEqual(go["record"]["regret_s"], 5.0)
        # a controller re-created from the history carries it too
        fresh = controller.Controller(self.run_dir, "md", "dpd")
        self.assertEqual(fresh._count_run[1:], (2, 200, 400))

    def test_a_count_not_eligible_keeps_its_regret_while_it_is_predicted_faster(self):
        # beyond the slots held, where the lazy gate applies
        beyond = self.onto_new_node()
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        seg = self.segment("seg00", 2, windows=10, cycles=20, cpu=42.0, gpu=27.0)
        first = self.consult(ctl, seg, 2, 0, reachable=7, held=2, remaining=10000, cost=5.0, **beyond)
        self.assertAlmostEqual(first["record"]["regret_s"], 200 * 15.0 / 1000.0, delta=0.5)
        # 100 exchanges left: the gain cannot repay the transition, 4 is not eligible, but it
        # is still predicted faster, so the regret measured so far is kept (not accrued)
        self.segment("seg00", 2, windows=10, first=10, cycles=20, append=True, cpu=42.0, gpu=27.0, seed=5)
        short = self.consult(ctl, seg, 2, 0, reachable=7, held=2, remaining=100, cost=5.0, **beyond)
        self.assertIn("does not exceed the transition cost", short["reason"])
        self.assertAlmostEqual(short["record"]["regret_s"], first["record"]["regret_s"], delta=1e-6)
        # eligible again: the exchanges since the previous consult add to it (not the 600 run),
        # and together they repay the transition
        self.segment("seg00", 2, windows=10, first=20, cycles=20, append=True, cpu=42.0, gpu=27.0, seed=6)
        again = self.consult(ctl, seg, 2, 0, reachable=7, held=2, remaining=10000, cost=5.0, **beyond)
        self.assertEqual((again["choice"], again["action"]), (4, "grow"))
        self.assertAlmostEqual(again["record"]["regret_s"], 2 * 200 * 15.0 / 1000.0, delta=1.0)
        # the move's regret starts again from zero once no count is predicted faster: at the
        # balance point 4 (CPU 23.5 ms, accelerator 27 ms) the pick is the current count
        other = pathlib.Path(self.tmp.name) / "reset"
        other.mkdir()
        ctl = controller.Controller(other, "md", "dpd")
        seg = other / "seg00"
        seg.mkdir()
        for peer, lines in noisy_lines(4, 10, cpu=23.5, gpu=27.0, cycles=20).items():
            (seg / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
        ctl._regret = 4.0
        result = self.consult(ctl, seg, 4, 0, reachable=7, held=7, remaining=10000, cost=5.0)
        self.assertIn("pick equals", result["reason"])
        self.assertEqual(ctl._regret, 0.0)
        self.assertNotIn("lazy_regret", result["record"])

    def test_closed_regimes_measure_drift(self):
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        seg = self.segment("seg00", 4, windows=80, cpu=40.0, gpu=27.0)
        first = self.consult(ctl, seg, 4, 0, candidates=[4])
        self.assertEqual(first["record"]["between"]["dof"], 0)
        # the CPU service drifts up by 5%: the CUSUM closes the regime, whose level
        # becomes a measurement of the same count at another time
        self.segment("seg00", 4, windows=60, first=80, append=True, cpu=42.0, gpu=27.0, seed=2)
        self.consult(ctl, seg, 4, 0, candidates=[4])
        self.segment("seg00", 4, windows=40, first=140, append=True, cpu=42.0, gpu=27.0, seed=3)
        last = self.consult(ctl, seg, 4, 0, candidates=[4])
        self.assertTrue(last["stationary"])
        records = [json.loads(line) for line in (self.run_dir / "decisions.jsonl").read_text().splitlines()]
        closed = [op for r in records for op in r.get("closed_regimes", [])]
        self.assertEqual(len(closed), 1)
        self.assertAlmostEqual(closed[0]["cpu"], 40.0, delta=0.2)
        between = last["record"]["between"]
        self.assertEqual(between["dof"], 1)
        self.assertAlmostEqual(between["cpu"], 0.05 / math.sqrt(2.0), delta=0.01)
        # a reloaded history keeps the closed regime as an observation
        fresh = controller.Controller(self.run_dir, "md", "dpd")
        self.assertIn((str(seg) + "#regime0", 4), fresh.observations)

    def test_accelerator_service_comes_from_the_current_measurement(self):
        # accelerator-bound (CPU 6 ms, accelerator 13 ms); 62 was measured with the
        # accelerator at 13.0 ms, the run now at 60 measures 13.8 (the load drifted):
        # no count is faster, since the accelerator paces every count alike
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.consult(ctl, self.segment("seg00", 62, cpu=200 / 62 + 3, gpu=13.0), 62, 0, candidates=[62])
        result = self.consult(ctl, self.segment("seg01", 60, cpu=200 / 60 + 3, gpu=13.8, seed=2), 60, 1,
                              candidates=[30, 40, 48, 60, 62, 64, 72, 120])
        self.assertEqual((result["choice"], result["action"]), (60, "hold"))
        self.assertLess(result["record"].get("relative_saving", 0.0), 0.005)

    def test_neighbouring_counts_do_not_fit_an_accelerator_slope(self):
        # 60 and 62 (spread 0.016), the accelerator 0.2 ms apart with a 0.04 ms error
        # each: g1 = 0.1 is 3.5 standard errors, significant but not conditioned
        # (CONDITIONING asks for 3.9), so the prior (0) stays
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        observed = {60: dict(cpu=6.3, var_cpu=1e-4, gpu=13.0, var_gpu=0.04 ** 2),
                    62: dict(cpu=6.2, var_cpu=1e-4, gpu=13.2, var_gpu=0.04 ** 2)}
        fit = ctl._fit_accelerator(observed)
        self.assertEqual((fit["source"], fit["g1"]), ("prior", 0.0))
        self.assertAlmostEqual(fit["fitted_g1"], 0.1)
        self.assertGreater(fit["fitted_g1"], controller.Z * fit["se_g1"])
        self.assertIn("rejected", fit)
        # well separated counts (60 and 120) with the same relative error are accepted
        wide = ctl._fit_accelerator({60: dict(observed[60]), 120: dict(observed[62], gpu=19.0)})
        self.assertEqual(wide["source"], "online")
        # end to end, 60 -> 62 -> never a release to half the count on the slope
        self.consult(ctl, self.segment("seg00", 62, cpu=6.2, gpu=13.2, sigma=0.02), 62, 0, candidates=[62])
        result = self.consult(ctl, self.segment("seg01", 60, cpu=6.3, gpu=13.0, sigma=0.02, seed=2), 60, 1,
                              candidates=[30, 60, 62])
        self.assertNotEqual(result["choice"], 30)

    def test_the_accelerator_is_never_predicted_below_its_smallest_measurement(self):
        observed = {6: dict(cpu=30.0, var_cpu=0.01, gpu=30.0, var_gpu=0.01),
                    7: dict(cpu=26.0, var_cpu=0.01, gpu=44.0, var_gpu=0.01)}
        acc = {"g1": 14.0, "var_g1": 0.04, "source": "online"}
        model = controller._Model(7, observed, {"kind": "flat", "b": 0.0, "cpu_bound": False}, acc, 0.01, 0.01,
                                  controller.ghost_shape)
        self.assertEqual(model._gpu_at(4), 30.0)             # 44 - 3 x 14 = 2 ms, floored at 30
        self.assertEqual(model._gpu_at(6), 30.0)
        model_4, saving, se, cpu, gpu = model.evaluate(4)
        self.assertEqual(gpu, 30.0)
        self.assertGreaterEqual(model_4, 30.0)

    def test_a_same_count_relaunch_measures_the_verification_noise(self):
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.consult(ctl, self.segment("seg00", 4, cpu=40.0, gpu=27.0), 4, 0, candidates=[4])
        null = self.consult(ctl, self.segment("seg01", 4, cpu=40.4, gpu=27.0, seed=2), 4, 1, candidates=[4])
        pair = null["record"]["relaunch_pair"]
        self.assertEqual(pair["previous_dir"], str(self.run_dir / "seg00"))
        self.assertAlmostEqual(pair["change"], 0.01, delta=0.004)
        self.assertEqual(pair["windows"][0], pair["windows"][1])
        self.assertAlmostEqual(ctl._relaunch_variance(), max(0.0, pair["change"] ** 2 - pair["within_var"]))
        # different counts form no relaunch pair
        other = self.consult(ctl, self.segment("seg02", 7, cpu=23.0, gpu=27.0, seed=3), 7, 2)
        self.assertNotIn("relaunch_pair", other["record"])

    def test_an_inconclusive_growth_verification_waits_for_more_windows(self):
        # 2 -> 4 decided; at 4 the cycle is 3% slower than at 2. Over the first
        # stationary 9 windows (3% window scatter) that is within the bound; the
        # verification stays pending and fails once 40 windows resolve it
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        grow = self.consult(ctl, self.segment("seg00", 2, windows=160, cpu=42.0, gpu=27.0, sigma=0.03), 2, 0,
                            held=7, reachable=7)
        self.assertEqual((grow["choice"], grow["action"]), (4, "grow"))
        seg1 = self.segment("seg01", 4, windows=10, cpu=43.26, gpu=27.0, sigma=0.03, seed=2)
        wait = self.consult(ctl, seg1, 4, 1, held=7, reachable=7)
        self.assertTrue(wait["stationary"])
        self.assertTrue(wait["record"]["verification"]["inconclusive"])
        self.assertIn("inconclusive", wait["reason"])
        self.assertEqual(wait["record"]["pending_verification"]["to"], 4)
        self.segment("seg01", 4, windows=150, first=10, append=True, cpu=43.26, gpu=27.0, sigma=0.03, seed=3)
        result = self.consult(ctl, seg1, 4, 1, held=7, reachable=7)
        self.assertEqual((result["choice"], result["action"]), (2, "revert"))
        self.assertEqual(result["record"]["ban_above"], 4)
        self.assertGreater(result["record"]["verification"]["windows"][1], 100)

    def test_rollover_shape_is_the_smooth_ghost_ratio_of_the_box(self):
        from mscouple import grid
        box, cutoff = (100.56, 100.56, 51.0), 12.0
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        shape = ctl._shape({"box": list(box), "ghost_cutoff": cutoff, "processors_pinned": [None, None, None],
                            "periodic": [True, True, False], "dimension": 3})
        self.assertIs(shape, ctl._shape({"box": list(box), "ghost_cutoff": cutoff,
                                         "processors_pinned": [None, None, None],
                                         "periodic": [True, True, False], "dimension": 3}))
        values = [shape(n) for n in (60, 88, 100, 121, 190, 242)]
        self.assertEqual(values, [grid.cube_ghost_ratio(n, box, cutoff) for n in (60, 88, 100, 121, 190, 242)])
        self.assertEqual(values, sorted(values))            # no jumps between factorizations
        self.assertIs(ctl._shape(None), controller.ghost_shape)

    def test_records_round_floats(self):
        self.assertEqual(controller._compact({"a": [1.0 / 3.0, 2], "b": {"c": 2.0 / 3.0}, "d": "x"}),
                         {"a": [0.3333333, 2], "b": {"c": 0.6666667}, "d": "x"})
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        result = self.consult(ctl, self.segment("seg00", 4, cpu=40.0, gpu=27.0), 4, 0, candidates=[4])
        written = json.loads((self.run_dir / "decisions.jsonl").read_text().splitlines()[-1])
        self.assertEqual(written, result["record"])
        self.assertLessEqual(len(repr(written["operating_point"]["se_cycle"]).replace("e-", "")), 12)


class RepairRoundTwoTests(unittest.TestCase):
    """Gate B second repair round: quantiles for drift estimated from few pairs, the lower bound
    through max(C, G), the current measurement's own error, the accelerator slope from
    boundary pairs, the flat model's anchor, the rollover's spread and the revert alternative."""

    setUp = DecisionRuleTests.setUp
    tearDown = DecisionRuleTests.tearDown
    segment = DecisionRuleTests.segment
    consult = DecisionRuleTests.consult
    onto_new_node = DecisionRuleTests.onto_new_node

    def test_student_t_quantiles(self):
        for dof, value in ((1, 12.7062), (2, 4.3027), (4, 2.7764), (10, 2.2281), (30, 2.0423)):
            self.assertAlmostEqual(controller.t_quantile(0.975, dof), value, places=3)
        self.assertAlmostEqual(controller.t_quantile(0.975, 2e6), controller.Z)
        # drift estimated from pairs: Welch's degrees of freedom, Z without drift
        self.assertEqual(controller.drift_quantile(0, 1e-4, 1e-6), controller.Z)
        self.assertEqual(controller.drift_quantile(3, 0.0, 1e-6), controller.Z)
        self.assertAlmostEqual(controller.drift_quantile(4, 1e-4, 0.0), 2.7764, places=3)
        self.assertLess(controller.drift_quantile(4, 1e-6, 1e-3), controller.Z + 0.01)

    def test_a_ban_does_not_expire_on_drift_measured_from_two_pairs(self):
        # three measurements of 62 spread by 0.5% (two degrees of freedom): a 2.2% shift is
        # beyond the normal bound on that variance but within the t bound (b3 light seed 1)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        for name, cycle in (("a", 14.00), ("b", 14.10), ("c", 13.98)):
            ctl.observations[(name, 62)] = {"cycle": cycle, "se_cycle": 0.001, "cpu": cycle, "gpu": 13.0}
        change = {"segment_dir": "d", "ranks": 62, "reference_ms": 14.0}
        op = {"cycle": 14.0 * 1.022, "se_cycle": 0.001}
        current = list(ctl.observations.items()) + [(("d", 62), op)]
        shift = ctl._regime_shift(change, "d", 62, op, current)
        self.assertEqual(shift["drift_dof"], 2)
        self.assertAlmostEqual(shift["quantile"], controller.t_quantile(1 - controller.FALSE_DECISION_RATE / 2, 2))
        self.assertFalse(shift["expire"])
        self.assertGreater(shift["shift"], controller.Z_TWO_SIDED * shift["bound"] / shift["quantile"])

    def test_an_insignificant_slope_gives_no_significant_saving_through_the_max(self):
        # b3 light seed 1: two counts, 72 measured long before, a = 287 +- 206 ms, CPU-bound;
        # at 110 the predicted CPU service lies just below the accelerator's, where a
        # one-deviation step under max(C, G) hides most of the increment's error
        observed = {62: dict(cpu=14.51, var_cpu=0.33 ** 2, var_cpu_now=0.02 ** 2, gpu=13.35, var_gpu=0.3 ** 2,
                             var_gpu_now=0.015 ** 2),
                    72: dict(cpu=13.87, var_cpu=0.32 ** 2, gpu=13.0, var_gpu=0.3 ** 2)}
        fit = {"kind": "fit", "a": 287.0, "b": 9.88, "cov": [[206.0 ** 2]], "cpu_bound": True, "misfit": 0.0}
        acc = {"g1": 0.0, "var_g1": 0.0, "source": "prior"}
        model = controller._Model(62, observed, fit, acc, 0.01, 0.008, controller.ghost_shape)
        _, saving, se, _, _ = model.evaluate(110)
        self.assertGreater(saving, 0.0)
        self.assertLessEqual(saving - controller.Z * se, 0.0)

    def test_a_prediction_anchored_on_the_current_count_carries_its_own_error(self):
        # the current CPU service's drift-inclusive error (1.3%) does not enter a saving
        # anchored on it; the segment's own 0.1% does
        observed = {147: dict(cpu=12.92, var_cpu=(0.013 * 12.92) ** 2, var_cpu_now=(0.001 * 12.92) ** 2,
                              gpu=12.74, var_gpu=(0.017 * 12.74) ** 2, var_gpu_now=(0.0012 * 12.74) ** 2),
                    121: dict(cpu=14.81, var_cpu=(0.013 * 14.81) ** 2, gpu=12.9, var_gpu=0.04)}
        fit = {"kind": "fit", "a": 1380.0, "b": 3.45, "cov": [[30.0 ** 2]], "cpu_bound": False, "misfit": 0.0}
        acc = {"g1": 0.0, "var_g1": 0.0, "source": "prior"}
        model = controller._Model(147, observed, fit, acc, 0.0085, 0.011, controller.ghost_shape)
        _, saving, se, _, _ = model.evaluate(168)
        self.assertGreater(saving - controller.Z * se, 0.0)
        self.assertLess(se, 0.06)

    def test_the_accelerator_slope_comes_from_boundary_pairs(self):
        # the accelerator ran at 12.0 ms in an older segment at 62 (drift) and at 13.0 ms since;
        # the operating points would read a slope, the matched windows across 62 -> 121 none
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        cpu = scaling(1470.0, 3.0)
        self.consult(ctl, self.segment("seg00", 62, cpu=cpu(62), gpu=12.0), 62, 0, candidates=[62])
        self.consult(ctl, self.segment("seg01", 62, cpu=cpu(62), gpu=13.0, seed=2), 62, 1, candidates=[62])
        result = self.consult(ctl, self.segment("seg02", 121, cpu=cpu(121), gpu=13.0, seed=3), 121, 2,
                              candidates=[62, 121])
        record = result["record"]
        self.assertEqual((record["accelerator_pair"]["from"], record["accelerator_pair"]["to"]), (62, 121))
        self.assertAlmostEqual(record["accelerator_pair"]["change"], 0.0, delta=0.01)
        fit = record["accelerator_fit"]
        self.assertEqual(fit["basis"], "1 boundary pairs")
        self.assertLess(abs(fit["fitted_g1"]), 0.002)       # the operating points: about 0.008
        self.assertEqual(fit["source"], "prior")
        # the relaunch pair measured the accelerator too, and a reloaded history keeps both
        fresh = controller.Controller(self.run_dir, "md", "dpd")
        self.assertEqual(len(fresh._accelerator_pairs), 1)
        self.assertEqual(len(fresh._relaunch_gpu), 1)

    def test_a_flat_model_is_anchored_on_the_current_count(self):
        # 60 now at 14.2 ms, 62 measured earlier at 13.6 ms (drift), 75 at 14.0: a flat model
        # predicts no gain at 63, not 62's older level
        observed = {60: dict(cpu=14.2, var_cpu=0.2 ** 2, var_cpu_now=0.02 ** 2, gpu=13.1, var_gpu=0.04,
                             var_gpu_now=0.02 ** 2),
                    62: dict(cpu=13.6, var_cpu=0.2 ** 2, gpu=13.0, var_gpu=0.04),
                    75: dict(cpu=14.0, var_cpu=0.2 ** 2, gpu=13.0, var_gpu=0.04)}
        flat = {"kind": "flat", "b": 0.0, "cpu_bound": False}
        acc = {"g1": 0.0, "var_g1": 0.0, "source": "prior"}
        model = controller._Model(60, observed, flat, acc, 0.006, 0.011, controller.ghost_shape)
        self.assertEqual(model.anchor(63), 60)
        _, saving, _, cpu, _ = model.evaluate(63)
        self.assertAlmostEqual(cpu, 14.2)
        self.assertAlmostEqual(saving, 0.0, places=9)

    def test_no_rollover_over_a_narrow_range_of_counts(self):
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        observed = {k: dict(cpu=300.0 / k + 3.0 + 0.1 * k, var_cpu=1e-4) for k in (60, 62, 72)}
        detail = {}
        self.assertIsNone(ctl._rollover(observed, [60, 62, 72], controller.ghost_shape, detail))
        self.assertIn("rollover_rejected", detail)

    def test_a_revert_is_replaced_only_by_a_count_significantly_faster_than_the_one_left(self):
        # T = 1470/n + 3 + 0.1 n has its optimum at 121: 126 -> 252 slows the run, and the
        # rollover model's counts near 126 are faster than 252 but not than 126
        cpu = scaling(1470.0, 3.0, 0.1)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        # the zero-floor balance estimate 63 C / G = 158 (126 launched: a partial grant)
        self.assertEqual(self.consult(ctl, self.segment("seg00", 63, cpu=cpu(63), gpu=13.0), 63, 0)["choice"], 158)
        grow = self.consult(ctl, self.segment("seg01", 126, cpu=cpu(126), gpu=13.0, seed=2), 126, 1)
        # the balance estimate 126 C / G = 264 lies beyond 2 x 126: the reachable 255 (252 launched)
        self.assertEqual(grow["choice"], 255)
        result = self.consult(ctl, self.segment("seg02", 252, cpu=cpu(252), gpu=13.0, seed=3), 252, 2)
        self.assertEqual(result["record"]["floor_source"], "online-rollover")
        self.assertEqual((result["choice"], result["action"]), (126, "revert"))


class RepairRoundThreeTests(unittest.TestCase):
    """Gate B repair after simulator round 3 and the final verifier: floor-fit identification
    (D1), the calibrated imbalance scatter (D4), lazy regret for the move (D5), an inconclusive
    growth measured slower (D6), the unmeasured-path bound and acquisition (D7) and the
    rate of hold records (D9)."""

    setUp = DecisionRuleTests.setUp
    tearDown = DecisionRuleTests.tearDown
    segment = DecisionRuleTests.segment
    consult = DecisionRuleTests.consult
    onto_new_node = DecisionRuleTests.onto_new_node

    # -- D1 --------------------------------------------------------------------------

    def test_a_close_pair_after_a_start_snap_falls_back_to_the_prior(self):
        # The verifier's case: 62 ranks twice (a null relaunch that measures 3% drift),
        # then 60 after the start snap, measured 4% below its true service by drift. The
        # pair spans 0.016: it identifies neither a floor nor "flat", so the prior's
        # one-count path applies and growth continues (simulator h_slow_sat seed 4).
        cpu = scaling(1470.0, 3.0)
        candidates = [60, 62, 64, 120, 124, 126]
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.consult(ctl, self.segment("seg00", 62, cpu=cpu(62), gpu=13.0), 62, 0, candidates=[62])
        self.consult(ctl, self.segment("seg01", 62, cpu=cpu(62) * 1.03, gpu=13.0, seed=2), 62, 1, candidates=[62])
        result = self.consult(ctl, self.segment("seg02", 60, cpu=cpu(60) * 0.96, gpu=13.0, seed=3), 60, 2,
                              candidates=candidates)
        fit = result["record"]["floor_fit"]
        self.assertNotIn("a_ms", fit)             # one pooled observation: no line is fitted
        self.assertEqual(fit["pooled"], [[60, 62]])
        self.assertIn("pool into one observation", fit["rejected"])
        self.assertEqual(result["record"]["floor_source"], "prior")
        self.assertFalse(result["cpu_bound"])
        self.assertGreater(result["record"]["pick"], 100)
        self.assertGreater(result["record"]["relative_saving"], 0.3)

    def test_close_counts_are_pooled_into_one_observation(self):
        observed = {60: dict(cpu=26.9, var_cpu=0.3 ** 2), 62: dict(cpu=26.7, var_cpu=0.3 ** 2),
                    121: dict(cpu=15.2, var_cpu=0.3 ** 2)}
        pooled = controller.pool_counts(observed)
        self.assertEqual([p["members"] for p in pooled.values()], [[60, 62], [121]])
        count, first = next(iter(pooled.items()))
        self.assertAlmostEqual(1.0 / count, (1.0 / 60 + 1.0 / 62) / 2.0)
        self.assertAlmostEqual(first["cpu"], 26.8)
        self.assertAlmostEqual(first["var_cpu"], 0.3 ** 2 / 2.0)
        # the fit on the pooled observations is identified by their spread
        # a floor near the accelerator's 5 ms leaves the three-count fit unconditioned, so
        # it is taken on the pooled observations, identified by their spread
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        fit, detail = ctl._fit_cpu(observed, 5.0, controller.ghost_shape)
        self.assertEqual(fit["kind"], "fit")
        self.assertEqual(detail["pooled"], [[60, 62]])
        self.assertGreaterEqual(detail["spread"], controller.MIN_RELATIVE_SPREAD)
        self.assertAlmostEqual(fit["b"], 3.0, delta=1.5)

    def test_the_prior_extrapolates_a_close_cluster_from_its_pooled_observation(self):
        # 62 measured faster than 75 (a growth that slowed the run), not significantly
        # by the operating points: the prior's anchor for 64 is the pair's pooled
        # observation, near 68 ranks, not 62 alone, and it predicts no gain there
        observed = {62: dict(cpu=14.04, var_cpu=0.3 ** 2, gpu=13.0, var_gpu=0.01, cycle=14.2),
                    75: dict(cpu=14.40, var_cpu=0.3 ** 2, gpu=13.0, var_gpu=0.01, cycle=14.6)}
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        fit, detail = ctl._fit_cpu(observed, 13.0, controller.ghost_shape)
        self.assertEqual(fit["kind"], "prior")
        self.assertEqual(set(fit["anchors"]), {62, 75})
        acc = {"g1": 0.0, "var_g1": 0.0, "source": "prior"}
        model = controller._Model(62, observed, fit, acc, 0.01, 0.01, controller.ghost_shape)
        _, saving, _, cpu64, _ = model.evaluate(64)
        pooled_count, pooled_cpu = fit["anchors"][62]
        self.assertEqual(fit["anchors"][75], (pooled_count, pooled_cpu))
        self.assertAlmostEqual(cpu64, pooled_cpu * pooled_count / 64.0)
        self.assertLess(saving, 0.0)          # 62 alone would predict 64 about 3% faster

    def test_a_rise_over_close_counts_is_not_identified_until_a_growth_is_measured_slower(self):
        # 62 and 72 span 0.075 < MIN_RELATIVE_SPREAD; the service rises by 2.3% at 0.3%
        # errors, which operating points minutes apart show under drift as well: not
        # identified, so neither "flat" nor a floor, but the prior's one-count path
        observed = {62: dict(cpu=14.04, var_cpu=0.04 ** 2), 72: dict(cpu=14.37, var_cpu=0.04 ** 2)}
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        fit, detail = ctl._fit_cpu(observed, 13.0, controller.ghost_shape)
        self.assertEqual(fit["kind"], "prior")
        self.assertIn("pool into one observation", detail["rejected"])
        # a region ban alone (a release, an expired growth ban) refutes nothing
        ctl.ban_above = 72
        self.assertEqual(ctl._fit_cpu(observed, 13.0, controller.ghost_shape)[0]["kind"], "prior")
        # a growth measured significantly slower over matched windows refutes the prior,
        # and the refutation outlives the ban's expiry (simulator b3 light seed 3)
        ctl.refuted_above = 72
        ctl._expire_bans()
        fit, detail = ctl._fit_cpu(observed, 13.0, controller.ghost_shape)
        self.assertEqual(fit["kind"], "flat")
        self.assertIn("refuting the prior", detail["rejected"])

    def test_a_failed_growth_from_one_count_is_not_replaced_by_the_prior(self):
        # past the strong-scaling optimum (b3): the one-count prior predicts 62 -> 72
        # faster, 72 runs 2.3% slower; the revert is not replaced by a count between
        # (66), which the refuted prior would still predict faster
        cpu = scaling(300.0, 3.0, 0.1)
        candidates = [60, 62, 66, 72]
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        grow = self.consult(ctl, self.segment("seg00", 62, cpu=cpu(62), gpu=13.0), 62, 0, candidates=candidates)
        self.assertEqual((grow["choice"], grow["action"]), (72, "grow"))
        result = self.consult(ctl, self.segment("seg01", 72, cpu=cpu(72), gpu=13.0, seed=2), 72, 1,
                              candidates=candidates)
        self.assertEqual((result["choice"], result["action"]), (62, "revert"))
        self.assertEqual(result["record"]["ban_above"], 72)
        self.assertEqual(result["record"]["floor_source"], "flat")

    # -- D4 --------------------------------------------------------------------------

    def test_head_room_past_balance_is_predicted_from_the_measured_excess(self):
        # gateB_auto_gpu_from2: 2 ranks at 43.2 ms CPU (accelerator 31.0 ms) with a 0.06%
        # cycle excess, then 3 ranks at 30.0 ms CPU with a 3.19% excess. Inverting Clark's
        # E[max] at 3 gives a per-cycle scatter of several percent, which predicts the
        # head room of 4 or more ranks worth about 2%; the kappa model predicted 0.0%.
        candidates = list(range(1, 8))
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        grow = self.consult(ctl, self.segment("seg00", 2, cpu=43.24, gpu=31.0, gap=0.0006), 2, 0,
                            held=7, reachable=7, remaining=9718, cost=0.7, candidates=candidates)
        self.assertEqual((grow["choice"], grow["action"]), (3, "grow"))
        self.assertNotIn("imbalance", grow["record"])                 # one count: the kappa model
        result = self.consult(ctl, self.segment("seg01", 3, cpu=30.0, gpu=31.0, gap=0.0319, seed=2), 3, 1,
                              held=7, reachable=7, remaining=9463, cost=0.7, candidates=candidates)
        record = result["record"]
        self.assertLess(record["verification"]["change"], 0.0)
        imbalance = record["imbalance"]
        self.assertEqual(imbalance["status"], "used")
        self.assertAlmostEqual(imbalance["floor_excess"], 0.0006, delta=0.002)
        self.assertTrue(0.04 < imbalance["scatter"] < 0.10, imbalance)
        self.assertEqual(sorted(imbalance["excess"]), ["2", "3"])
        self.assertEqual(imbalance["calibrated_at"], 3)    # the count nearest balance
        # one inversion: the scatter's error is the model-form bound, CONDITIONING of it
        self.assertTrue(imbalance["model_form"])
        self.assertAlmostEqual(imbalance["se_scatter"], controller.CONDITIONING * imbalance["scatter"],
                               delta=1e-6)
        # the head room is predicted, but growth stops at the balance (owner, 2026-10-29),
        # which lies at 3
        self.assertEqual((result["choice"], result["action"]), (3, "hold"))
        self.assertIn("growth stops there", result["reason"])
        # the same counts without the excess at 3: nothing past balance is predicted
        other = pathlib.Path(self.tmp.name) / "no-excess"
        other.mkdir()
        ctl = controller.Controller(other, "md", "dpd")
        for index, (n, cpu, gap) in enumerate(((2, 43.24, 0.0006), (3, 30.0, 0.0006))):
            seg = other / f"seg{index:02d}"
            seg.mkdir()
            for peer, lines in noisy_lines(n, 40, cpu=cpu, gpu=31.0, gap=gap, seed=index + 1).items():
                (seg / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
            last = self.consult(ctl, seg, n, index, held=7, reachable=7, remaining=9718 - 255 * index, cost=0.7,
                                candidates=candidates)
        self.assertEqual((last["choice"], last["action"]), (3, "hold"))
        self.assertNotIn("imbalance", last["record"])

    def test_an_excess_far_from_balance_calibrates_no_scatter(self):
        # 62 and 121 ranks far above the accelerator's pace: a constant 1.2% excess, and
        # at 121 a further 0.02% measured to 0.001%. Only the tail of a large per-cycle
        # scatter could make it, where the peers' services never swap order: no scatter.
        acc = {"g1": 0.0, "var_g1": 0.0, "source": "prior"}
        flat = {"kind": "prior", "b": 0.0, "cpu_bound": False}
        observed = {62: dict(cycle=26.71 * 1.012, cpu=26.71, var_cpu=0.01, gpu=13.0, var_gpu=0.01,
                             var_excess=1e-5 ** 2),
                    121: dict(cycle=15.15 * 1.0122, cpu=15.15, var_cpu=0.01, gpu=13.0, var_gpu=0.01,
                              var_excess=1e-5 ** 2)}
        model = controller._Model(121, observed, flat, acc, 0.01, 0.01, controller.ghost_shape)
        self.assertEqual(model.calibration["status"], "refuted")
        self.assertIn("tail", model.calibration["rejected"])
        self.assertEqual((model.s, model.sd_s), (0.0, 0.0))
        self.assertAlmostEqual(model.floor_excess, 0.012, delta=0.0005)
        # the same extra excess near balance identifies a scatter
        observed[121] = dict(cycle=13.2 * 1.02, cpu=13.2, var_cpu=0.01, gpu=13.0, var_gpu=0.01,
                             var_excess=1e-5 ** 2)
        model = controller._Model(121, observed, flat, acc, 0.01, 0.01, controller.ghost_shape)
        self.assertEqual(model.calibration["status"], "used")
        self.assertGreater(model.s, 0.0)

    # -- D5 --------------------------------------------------------------------------

    def test_the_regret_accrues_to_the_move_when_the_pick_wanders(self):
        # A flat optimum: 3 and 4 both save 15 ms per exchange, but at each consult one of
        # them is predicted a hair slower than the current count (noise), so a regret
        # kept per count restarts every other consult and never repays the 5 s transition
        # (b1 heavy seed 3). The move's regret gains 3 s per consult and moves at the second.
        # Beyond the slots held (2 held), where the lazy gate applies; 3 and 4 both lie in a
        # node's reach (no candidates, so no one-candidate-per-node rule).
        beyond = self.onto_new_node()
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        seg = self.segment("seg00", 2, windows=10, cycles=20, cpu=42.0, gpu=27.0)
        turn = [0]
        real = controller._Model.evaluate

        def evaluate(model, m):
            out = list(real(model, m))
            if m in (3, 4):
                saving = 15.0 if (m == 3) == (turn[0] % 2 == 0) else -0.01
                out[0], out[1], out[2] = model.model_n - saving, saving, 0.1
            return tuple(out)

        results = []
        with mock.patch.object(controller._Model, "evaluate", evaluate):
            for k in range(2):
                turn[0] = k
                if k:
                    self.segment("seg00", 2, windows=10, first=10 * k, cycles=20, append=True, cpu=42.0,
                                 gpu=27.0, seed=5 + k)
                results.append(self.consult(ctl, seg, 2, 0, reachable=7, held=2, remaining=10000, cost=5.0,
                                            **beyond))
        first, second = results
        self.assertIn("lazy capacity provisioning", first["reason"])
        self.assertEqual(first["record"]["pick"], 3)
        self.assertAlmostEqual(first["record"]["lazy_regret"], 3.0, delta=0.01)
        self.assertEqual((second["choice"], second["action"]), (4, "grow"))
        self.assertAlmostEqual(second["record"]["regret_s"], 6.0, delta=0.01)

    # -- D6 --------------------------------------------------------------------------

    def test_an_inconclusive_growth_measured_slower_is_reverted(self):
        # 2 -> 4, and 4 runs 0.8% slower than 2 at 3% window scatter: within the bound
        # over every window the segment before offers. Wall time with free held slots:
        # the count left was measured faster, so the growth is reverted, as a release
        # would be; 4 alone is banned, no region, and the prior is not refuted.
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        grow = self.consult(ctl, self.segment("seg00", 2, windows=20, cpu=42.0, gpu=27.0, sigma=0.03), 2, 0,
                            held=7, reachable=7)
        self.assertEqual((grow["choice"], grow["action"]), (4, "grow"))
        result = self.consult(ctl, self.segment("seg01", 4, windows=60, cpu=42.34, gpu=27.0, sigma=0.03, seed=2),
                              4, 1, held=7, reachable=7)
        verification = result["record"]["verification"]
        self.assertTrue(0.0 < verification["change"] <= verification["bound"], verification)
        self.assertTrue(verification["inconclusive"])
        self.assertEqual((result["choice"], result["action"]), (2, "revert"))
        self.assertEqual((result["record"]["ban_counts"], result["record"]["reverted_from"]), ([4], 4))
        self.assertNotIn("ban_above", result["record"])
        self.assertNotIn("refuted_above", result["record"])
        self.assertIn("within the bound", result["reason"])
        self.assertTrue(ctl.is_banned(4))
        self.assertFalse(ctl.is_banned(5))
        # the exact ban expires with the region bans and survives a reload until then
        self.assertEqual(controller.Controller(self.run_dir, "md", "dpd").ban_counts, {4})
        self.assertEqual(ctl._expire_bans()["ban_counts"], [4])
        self.assertFalse(ctl.is_banned(4))

    # -- D7 --------------------------------------------------------------------------

    def test_an_unmeasured_multi_node_path_takes_the_bound_and_the_acquisition(self):
        # one 64-slot node held (63 ranks after the accelerator), idle nodes up to 252;
        # the boundaries so far ran on that node only (0.7 s)
        cpu = scaling(1470.0, 3.0)
        candidates = [60, 62, 63, 126, 189, 252]

        def run(name, log):
            run_dir = pathlib.Path(self.tmp.name) / name
            run_dir.mkdir()
            (run_dir / "segments.jsonl").write_text("".join(json.dumps(r) + "\n" for r in log))
            ctl = controller.Controller(run_dir, "md", "dpd")
            for index in range(2):
                seg = run_dir / f"seg{index:02d}"
                seg.mkdir()
                for peer, lines in noisy_lines(63, 40, cpu=cpu(63), gpu=13.0, cycles=10, seed=index + 1).items():
                    (seg / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
                result = self.consult(ctl, seg, 63, index, held=63, reachable=252, node_slots=64, remaining=500000,
                                      candidates=[63] if index == 0 else candidates)
            return result

        log = [{"event": "transition", "segment": 1, "cost_s": 0.7, "nodes": 1, "launch_path": "batch"}]
        result = run("unmeasured", log)
        record = result["record"]
        self.assertEqual(record["pick"], 126)
        self.assertEqual(record["cost_source"], "bound")
        self.assertAlmostEqual(record["transition_cost_s"],
                               0.7 + controller.UNMEASURED_PATH_S + controller.UNMEASURED_PATH_PER_RANK_S * 126)
        self.assertEqual((record["acquisition_s"], record["acquisition_source"]),
                         (controller.ACQUISITION_BOUND_S, "bound"))
        # a growth: the saving the acquisition defers at its expected value, and the transition back
        # at the chance the step is not faster (owner, 2026-10-25)
        expected = controller.expected_positive(record["saving_ms"], record["se_saving_ms"])
        self.assertAlmostEqual(record["required_gain_s"], record["transition_cost_s"] + record["acquisition_s"]
                               * expected / record["t_current_ms"] + record["undo_s"], places=3)
        # the lazy gate waits for the transition bound (800 exchanges x 12 ms so far), not the acquisition
        self.assertIn(f"of the {record['transition_cost_s']:.2f} s transition", result["reason"])
        # once a boundary onto two nodes and a satellite acquisition are measured, they are used
        log += [{"event": "transition", "segment": 0, "cost_s": 4.5, "nodes": 2, "launch_path": "hostfile-ssh"},
                {"event": "grow", "wanted": 126, "gained_slots": 64, "acquisition_s": 6.0}]
        record = run("measured", log)["record"]
        self.assertEqual((record["cost_source"], record["transition_cost_s"], record["cost_key"]),
                         ("measured", 4.5, [2, "hostfile-ssh"]))
        self.assertEqual((record["acquisition_s"], record["acquisition_source"]), (6.0, "measured"))

    def test_the_managers_boundary_description_selects_the_path(self):
        # the manager passes the node count and launch path of a boundary beyond the slots
        # held and its acquisition estimate (elastic.acquisition_bound_s until measured);
        # a transition onto two nodes measured on another launch path does not count
        cpu = scaling(1470.0, 3.0)
        log = [{"event": "transition", "segment": 1, "cost_s": 0.7, "nodes": 1, "launch_path": "batch"},
               {"event": "transition", "segment": 0, "cost_s": 1.5, "nodes": 2, "launch_path": "batch"}]
        (self.run_dir / "segments.jsonl").write_text("".join(json.dumps(r) + "\n" for r in log))
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        extras = dict(new_nodes=2, launch_path="hostfile-ssh", acquisition_s=40.0, node_slots=64,
                      held=63, reachable=252, remaining=500000)
        self.consult(ctl, self.segment("seg00", 63, cpu=cpu(63), gpu=13.0, cycles=10), 63, 0, candidates=[63],
                     **extras)
        record = self.consult(ctl, self.segment("seg01", 63, cpu=cpu(63), gpu=13.0, cycles=10, seed=2), 63, 1,
                              candidates=[63, 126], **extras)["record"]
        self.assertEqual(record["pick"], 126)
        self.assertEqual((record["cost_source"], record["cost_key"]), ("bound", None))
        self.assertAlmostEqual(record["transition_cost_s"],
                               1.5 + controller.UNMEASURED_PATH_S + controller.UNMEASURED_PATH_PER_RANK_S * 126)
        # the manager's estimate, no acquisition measured: the pool's declared bound
        self.assertEqual((record["acquisition_s"], record["acquisition_source"]), (40.0, "bound"))
        # the consult takes the keywords the manager offers (manager.CONSULT_EXTRAS)
        import inspect
        params = inspect.signature(controller.Controller.consult).parameters
        self.assertTrue({"new_nodes", "launch_path", "acquisition_s"} <= set(params))

    def test_the_acquisition_bound_is_the_pools_declared_bound(self):
        # the fallback when the manager passes no estimate: the pool's declared bound, its
        # grace period plus a first satellite's ssh check, which the manager passes as well
        from mscouple import elastic
        self.assertEqual(controller.ACQUISITION_BOUND_S, elastic.acquisition_bound_s())
        records = [{"event": "transition", "segment": 1, "cost_s": 0.7, "nodes": 1, "launch_path": "local"}]
        cost, source, samples, key = controller.transition_cost_from(records, 1, 0, 30.0, new_nodes=True,
                                                                     target_nodes=None, ranks=10)
        self.assertEqual((source, key), ("bound", None))
        self.assertAlmostEqual(cost, 0.7 + controller.UNMEASURED_PATH_S + 10 * controller.UNMEASURED_PATH_PER_RANK_S)
        # nothing measured at all: the current path's prior under the bound
        cost, source, _, _ = controller.transition_cost_from([], 0, 0, 30.0, new_nodes=True, ranks=0)
        self.assertEqual((cost, source), (controller.PRIOR_TRANSITION_COST_S + controller.UNMEASURED_PATH_S, "bound"))

    # -- D9 --------------------------------------------------------------------------

    def test_unchanged_holds_are_written_at_a_geometric_rate(self):
        seg = self.segment("seg00", 4, windows=20, cpu=23.5, gpu=27.0)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        results = [self.consult(ctl, seg, 4, 0, held=7, reachable=7, candidates=[4])]
        for k in range(63):
            self.segment("seg00", 4, windows=1, first=20 + k, append=True, cpu=23.5, gpu=27.0, seed=100 + k)
            results.append(self.consult(ctl, seg, 4, 0, held=7, reachable=7, candidates=[4]))
        records = [json.loads(line) for line in (self.run_dir / "decisions.jsonl").read_text().splitlines()]
        self.assertTrue(all(r["action"] == "hold" for r in records))
        self.assertTrue(all(r["choice"] == 4 for r in results))
        # 64 consults in 8 records: the first stationary one, then after 1, 2, 4, ... unchanged
        # holds, each carrying the consults it stands for
        written = [r.get("consults", 1) for r in records]
        stationary = next(i for i, r in enumerate(records) if r.get("stationary"))
        self.assertEqual(written[stationary + 1:stationary + 5], [1, 2, 4, 8])
        self.assertLessEqual(len(records), stationary + 8)
        self.assertLessEqual(sum(written), len(results))
        # a reload still has the segment's operating point
        fresh = controller.Controller(self.run_dir, "md", "dpd")
        self.assertIn((str(seg), 4), fresh.observations)
        # a change of state (here a ban) is written at once
        result = ctl.reject(seg, 4, 6, segment_index=0)
        last = json.loads((self.run_dir / "decisions.jsonl").read_text().splitlines()[-1])
        self.assertEqual(last, result["record"])
        self.assertEqual(last.get("consults", 1), len(results) - sum(written) + 1)


class RepairRoundFourTests(unittest.TestCase):
    """Gate B repair after the verifier of the round-three repair: the scatter's error moves the
    model at both counts (F1), a count past balance that keeps the excess caps the scatter
    instead of raising it (F2), identification on the counts' raw span (F3), holds unwritten
    before a reload and waiting verifications (F4), and failed acquisitions (F5)."""

    setUp = DecisionRuleTests.setUp
    tearDown = DecisionRuleTests.tearDown
    segment = DecisionRuleTests.segment
    consult = DecisionRuleTests.consult
    onto_new_node = DecisionRuleTests.onto_new_node

    ACC = {"g1": 0.0, "var_g1": 0.0, "source": "prior"}
    PRIOR = {"kind": "prior", "b": 0.0, "cpu_bound": False}

    @staticmethod
    def from2(se_excess):
        # gateB_auto_gpu_from2: 2 ranks CPU-bound with 0.06% excess, 3 ranks at balance with 3.19%
        rel = 0.004
        return {2: dict(cycle=43.24 * 1.0006, cpu=43.24, var_cpu=(rel * 43.24) ** 2, gpu=31.0,
                        var_gpu=(rel * 31.0) ** 2, var_excess=0.0005 ** 2),
                3: dict(cycle=31.0 * 1.0319, cpu=30.0, var_cpu=(rel * 30.0) ** 2, gpu=31.0,
                        var_gpu=(rel * 31.0) ** 2, var_excess=se_excess ** 2,
                        var_cpu_now=(rel * 30.0) ** 2, var_gpu_now=(rel * 31.0) ** 2)}

    # -- F1 --------------------------------------------------------------------------

    def test_the_scatter_error_moves_the_model_at_both_counts(self):
        # n = 3 at balance, m = 6 far past it: the head-room saving is the excess the scatter
        # adds at 3, so the scatter's error enters through the model at 3, not at 6
        observed = self.from2(0.01)
        model = controller._Model(3, observed, self.PRIOR, self.ACC, 0.01, 0.01, controller.ghost_shape)
        self.assertEqual(model.calibration["status"], "used")
        _, saving, se, cpu, gpu = model.evaluate(6)
        s, sd, z = model.s, model.sd_s, model.z

        def saving_at(v):
            return model.cycle(30.0, 31.0, v) - model.cycle(cpu, gpu, v)

        joint = max(saving - saving_at(s + z * sd), saving - saving_at(max(0.0, s - z * sd))) / z
        only_m = max(saving - (model.model_n - model.cycle(cpu, gpu, s + z * sd)),
                     saving - (model.model_n - model.cycle(cpu, gpu, max(0.0, s - z * sd)))) / z
        self.assertGreater(joint, 10.0 * only_m)
        model.sd_s = 0.0
        _, _, se_without, _, _ = model.evaluate(6)
        self.assertAlmostEqual(se * se, se_without * se_without + joint * joint, delta=1e-9 * se * se)
        # the lower bound shrinks with a noisier excess once its error exceeds the model-form
        # bound (one inversion: at least CONDITIONING of the scatter)
        bounds, forms = [], []
        for se_excess in (0.002, 0.015):
            model = controller._Model(3, self.from2(se_excess), self.PRIOR, self.ACC, 0.01, 0.01,
                                      controller.ghost_shape)
            _, saving, se, _, _ = model.evaluate(6)
            bounds.append((saving - model.z * se) / model.model_n)
            forms.append(bool(model.calibration.get("model_form")))
        self.assertEqual(forms, [True, False])
        self.assertGreater(bounds[0] - bounds[1], 0.005)

    # -- F2 --------------------------------------------------------------------------

    def test_a_count_past_balance_that_keeps_the_excess_refutes_the_scatter(self):
        # The excess is a constant of the accelerator-bound regime, not per-cycle scatter:
        # every count whose CPU service is below the accelerator's shows 3.19%. The scatter
        # from 2 and 3 predicts head room past balance, but growth stops at the balance
        # (owner, 2026-10-29): no count past it is taken, so the run holds at 3 (a count
        # measured past it refutes the scatter: test_an_unexplained_excess_past_balance_
        # caps_the_scatter and the model test before it).
        def cpu(n):
            return 76.0 / n + 5.2

        def gap(n):
            return 0.0319 if cpu(n) <= 31.0 else 0.0006

        for seed in range(3):
            run = pathlib.Path(self.tmp.name) / f"const{seed}"
            run.mkdir()
            ctl = controller.Controller(run, "md", "dpd")
            n, path, remaining = 2, [], 9718
            for index in range(6):
                seg = run / f"seg{index:02d}"
                seg.mkdir()
                for peer, lines in noisy_lines(n, 60, cpu=cpu(n), gpu=31.0, gap=gap(n),
                                               seed=100 * seed + index + 1).items():
                    (seg / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
                result = ctl.consult(seg, n, n, remaining, 7, 7, candidates=list(range(1, 8)),
                                     transition_cost_s=0.7, transition_cost_source="measured", segment_index=index)
                path.append((n, result["action"], result["choice"], result["record"].get("imbalance")))
                n, remaining = result["choice"], remaining - 300
            self.assertEqual(path[0][1:3], ("grow", 3))
            for count, action, choice, imbalance in path[1:]:
                self.assertEqual((count, action, choice), (3, "hold", 3), path)    # no head-room move

    def test_an_unexplained_excess_past_balance_caps_the_scatter(self):
        # 5 ranks far past balance (20.4 ms against 31 ms) keeps a 1.0% excess, where the
        # scatter calibrated at 3 predicts about the 0.06% constant: the constant past balance
        # is raised by the unexplained 0.94% and s re-inverted over it, so the head room
        # predicted from 3 shrinks by about that much instead of the scatter growing
        observed = self.from2(0.002)
        plain = controller._Model(3, observed, self.PRIOR, self.ACC, 0.01, 0.01, controller.ghost_shape)
        rel = 0.004
        observed[5] = dict(cycle=31.0 * 1.010, cpu=20.4, var_cpu=(rel * 20.4) ** 2, gpu=31.0,
                           var_gpu=(rel * 31.0) ** 2, var_excess=0.0005 ** 2)
        capped = controller._Model(3, observed, self.PRIOR, self.ACC, 0.01, 0.01, controller.ghost_shape)
        self.assertEqual(capped.calibration["status"], "used")
        self.assertEqual(capped.calibration["capped"]["by"], 5)
        self.assertAlmostEqual(capped.calibration["capped"]["constant"], 0.010, delta=0.001)
        self.assertTrue(0.0 < capped.s < plain.s)
        before = plain.evaluate(6)[1] / plain.model_n
        after = capped.evaluate(6)[1] / capped.model_n
        self.assertAlmostEqual(before - after, 0.0094, delta=0.002)

    def test_a_large_excess_far_from_balance_is_no_calibration(self):
        # 12 ranks far past balance (5 ms against 31 ms) with a 25% excess (an output dump):
        # against 4 ranks at balance with a small excess it contradicts the scatter model
        # instead of calibrating s at its bound, and 4 is not predicted faster than 12
        rel = 0.004
        observed = {2: dict(cycle=43.0 * 1.0006, cpu=43.0, var_cpu=(rel * 43.0) ** 2, gpu=31.0,
                            var_gpu=(rel * 31.0) ** 2, var_excess=0.0005 ** 2),
                    4: dict(cycle=31.0 * 1.005, cpu=31.0, var_cpu=(rel * 31.0) ** 2, gpu=31.0,
                            var_gpu=(rel * 31.0) ** 2, var_excess=0.0005 ** 2),
                    12: dict(cycle=31.0 * 1.25, cpu=5.0, var_cpu=(rel * 5.0) ** 2, gpu=31.0,
                             var_gpu=(rel * 31.0) ** 2, var_excess=0.0005 ** 2)}
        for counts in ((2, 4, 12), (4, 12)):
            sub = {k: observed[k] for k in counts}
            model = controller._Model(12, sub, self.PRIOR, self.ACC, 0.01, 0.01, controller.ghost_shape)
            self.assertNotEqual(model.calibration["status"], "used", model.calibration)
            self.assertEqual((model.s, model.sd_s), (0.0, 0.0))
            _, saving, _, _, _ = model.evaluate(4)
            self.assertLess(saving / model.model_n, 0.005)

    # -- F3 --------------------------------------------------------------------------

    def test_counts_spanning_the_spread_are_identified_without_pooling(self):
        # 60, 70 and 80 span 0.143: identified, although 60 and 70 lie within
        # MIN_RELATIVE_SPREAD of each other; a service flat at 20 ms is "flat", not the prior
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        flat = {k: dict(cpu=20.0, var_cpu=0.2 ** 2) for k in (60, 70, 80)}
        fit, detail = ctl._fit_cpu(flat, 12.0, controller.ghost_shape)
        self.assertEqual(fit["kind"], "flat")
        self.assertNotIn("anchors", fit)
        self.assertGreaterEqual(detail["spread"], controller.MIN_RELATIVE_SPREAD)
        cpu = scaling(1200.0, 6.0)
        scaled = {k: dict(cpu=cpu(k), var_cpu=(0.01 * cpu(k)) ** 2) for k in (60, 66, 72, 79)}
        fit, detail = ctl._fit_cpu(scaled, 12.0, controller.ghost_shape)
        self.assertEqual(fit["kind"], "fit")
        self.assertAlmostEqual(fit["b"], 6.0, delta=0.5)
        # a close pair alone is still no identification
        close = {k: dict(cpu=cpu(k), var_cpu=(0.01 * cpu(k)) ** 2) for k in (60, 62)}
        fit, detail = ctl._fit_cpu(close, 12.0, controller.ghost_shape)
        self.assertEqual(fit["kind"], "prior")
        self.assertIn("pool into one observation", detail["rejected"])

    # -- F4 --------------------------------------------------------------------------

    def test_a_continuation_recovers_the_holds_left_unwritten(self):
        # a lazy wait at 63 (126, beyond the 63 slots held, would save 13 ms per exchange, the
        # boundary onto its node costs 80 s): most holds are not written; a controller created
        # by a continuation job reads the segment's exchanges from its monitor files and
        # credits the regret they accrued
        cpu = scaling(1470.0, 3.0)
        seg0 = self.segment("seg00", 63, windows=40, cpu=cpu(63), gpu=13.0, cycles=10)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        args = dict(held=63, reachable=126, remaining=10_000_000, cost=80.0, candidates=[63, 126],
                    **self.onto_new_node(cost=80.0))
        for k in range(100):
            if k:
                self.segment("seg00", 63, windows=1, first=39 + k, append=True, cpu=cpu(63), gpu=13.0, cycles=10,
                             seed=100 + k)
            result = self.consult(ctl, seg0, 63, 0, **args)
        self.assertIn("lazy capacity provisioning", result["reason"])
        records = (self.run_dir / "decisions.jsonl").read_text().splitlines()
        self.assertLess(len(records), 20)
        ran, regret = ctl._count_base + ctl.telemetry.exchanges, ctl._regret
        seg1 = self.segment("seg01", 63, windows=40, cpu=cpu(63), gpu=13.0, cycles=10, seed=7)
        fresh = controller.Controller(self.run_dir, "md", "dpd")
        self.assertLess(fresh._count_run[3], ran)               # the latest record lags
        first = self.consult(fresh, seg1, 63, 1, **args)
        self.assertEqual(first["record"]["exchanges_before"], ran)
        self.assertEqual(first["record"]["exchanges_at_count"], ran + 400)
        self.assertGreater(first["record"]["lazy_regret"], regret)

    def test_a_waiting_verification_is_written_at_the_geometric_rate(self):
        # 2 -> 4, and 4 runs 1% slower at 3% window scatter: the verification waits over
        # many consults (one window each); the waits repeat the pending state and are
        # written at the geometric rate, the concluding record at once
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        grow = self.consult(ctl, self.segment("seg00", 2, windows=600, cpu=42.0, gpu=27.0, sigma=0.03), 2, 0,
                            held=7, reachable=7)
        self.assertEqual((grow["choice"], grow["action"]), (4, "grow"))
        before = len((self.run_dir / "decisions.jsonl").read_text().splitlines())
        seg1 = self.segment("seg01", 4, windows=10, cpu=42.42, gpu=27.0, sigma=0.03, seed=3)
        waits = 0
        for k in range(80):
            if k:
                self.segment("seg01", 4, windows=1, first=9 + k, append=True, cpu=42.42, gpu=27.0, sigma=0.03,
                             seed=50 + k)
            result = self.consult(ctl, seg1, 4, 1, held=7, reachable=7)
            if "holding for more windows" in result["reason"]:
                waits += 1
            elif result["stationary"]:
                break
        self.assertGreaterEqual(waits, 10)
        self.assertIn("verification", result["record"])       # concluded
        written = [json.loads(line) for line in
                   (self.run_dir / "decisions.jsonl").read_text().splitlines()[before:]]
        self.assertEqual(written[-1], result["record"])        # the conclusion is written at once
        waiting = [r for r in written if (r.get("verification") or {}).get("inconclusive")
                   and r.get("pending_verification")]
        self.assertTrue(waiting)
        self.assertLessEqual(len(waiting), 2 + math.ceil(math.log2(waits + 1)))

    # -- F5 --------------------------------------------------------------------------

    def test_failed_acquisitions_are_not_measurements(self):
        failed = [{"event": "grow", "wanted": 126, "gained_slots": 0, "acquisition_s": 20.0}]
        self.assertEqual(controller.acquisition_cost(failed), (controller.ACQUISITION_BOUND_S, "bound"))
        self.assertEqual(controller.acquisition_cost(failed, passed_s=40.0), (40.0, "bound"))
        granted = failed + [{"event": "grow", "wanted": 126, "gained_slots": 64, "acquisition_s": 6.0}]
        self.assertEqual(controller.acquisition_cost(granted), (6.0, "measured"))
        self.assertEqual(controller.acquisition_cost(granted, passed_s=6.0004), (6.0004, "measured"))
        self.assertEqual(controller.acquisition_cost(granted, passed_s=40.0), (40.0, "bound"))


class RepairRoundFiveTests(unittest.TestCase):
    """Gate B repair after the repair round's integration run, simulator and verifier: a count
    measured faster is revisited when the accelerator's own measurement refutes the anchored line
    (D6), close counts identify no "flat" (D1), an inconclusive growth bans no region (D6), node
    counts extrapolated on a measured launch path (D7), the acquisition bound, the regret kept at
    the ceiling, and bans that expired stay expired on a reload."""

    setUp = DecisionRuleTests.setUp
    tearDown = DecisionRuleTests.tearDown
    segment = DecisionRuleTests.segment
    consult = DecisionRuleTests.consult
    onto_new_node = DecisionRuleTests.onto_new_node

    ACC = {"g1": 0.0, "var_g1": 0.0, "source": "prior"}
    FIT = {"kind": "fit", "a": 74.0, "b": 6.0, "cov": [[1.0]], "cpu_bound": False, "misfit": 0.0}

    @staticmethod
    def points(now):
        # gateB_auto_gpu_from2 of the repair round: 4 ranks at 31.7 ms (accelerator-bound), 7 at
        # 35.1 ms after the host's service stepped some windows into the 7-rank load
        points = {4: dict(cpu=24.5, var_cpu=0.1 ** 2, gpu=31.7, var_gpu=0.1 ** 2),
                  7: dict(cpu=17.0, var_cpu=0.1 ** 2, gpu=35.1, var_gpu=0.1 ** 2)}
        points[now].update(var_cpu_now=0.05 ** 2, var_gpu_now=0.05 ** 2)
        return points

    def model(self, now, observed=None, quantile=controller.Z):
        return controller._Model(now, observed or self.points(now), self.FIT, self.ACC, 0.005, 0.005,
                                 controller.ghost_shape, gpu_quantile=quantile)

    # -- D6: revisit a count measured faster ---------------------------------------------

    def test_a_measurement_off_the_line_replaces_it_at_that_count(self):
        # no drift measured (no same-count pair): the line anchored at 7 stands everywhere
        line = self.model(7, quantile=None)
        self.assertEqual(line.gpu_refuted, {})
        self.assertAlmostEqual(line._gpu_at(4), 35.1)
        # measured drift: 4's own 31.7 ms lies 24 standard deviations off the line
        model = self.model(7)
        self.assertEqual(set(model.gpu_refuted), {4})
        self.assertAlmostEqual(model._gpu_at(4), 31.7)
        _, saving, se, _, gpu = model.evaluate(4)
        self.assertAlmostEqual(gpu, 31.7)
        self.assertGreater(saving - controller.Z * se, 0.0)
        # a count measured faster lends an unobserved count between nothing
        self.assertAlmostEqual(model._gpu_at(5), 35.1)
        self.assertAlmostEqual(model._gpu_at(6), 35.1)
        # within the drift the run measured, the line stands
        wide = self.points(7)
        wide[4]["var_gpu"] = 2.0 ** 2
        self.assertEqual(self.model(7, wide).gpu_refuted, {})

    def test_a_count_measured_slower_raises_the_counts_toward_it(self):
        # back at 4 (31.7 ms): 7's measurement of 35.1 ms refutes the line from 4, so 7 is not
        # retried on the line's optimism, and 5 and 6 are raised toward it (linearly in the
        # count), as is every count beyond 7
        model = self.model(4)
        self.assertEqual(set(model.gpu_refuted), {7})
        self.assertAlmostEqual(model._gpu_at(7), 35.1)
        self.assertAlmostEqual(model._gpu_at(5), 31.7 + 3.4 / 3.0)
        self.assertAlmostEqual(model._gpu_at(6), 31.7 + 2.0 * 3.4 / 3.0)
        self.assertAlmostEqual(model._gpu_at(8), 35.1)
        self.assertAlmostEqual(model._gpu_at(3), 31.7)
        for m in (5, 6, 7):
            self.assertLess(model.evaluate(m)[1], 0.0)

    def test_a_count_measured_faster_is_revisited_after_the_accelerator_steps(self):
        # the integration run: 2 ranks twice (the null pair), 4, then 7, where the host's
        # service steps from 31.8 to 35.1 ms twelve windows in, after the boundary's matched
        # windows and before the CUSUM arms. The line anchored at 7 predicted 4 at 35.1 ms and
        # held; 4's own measurement (31.7 ms) now brings the run back there.
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        kw = dict(held=7, reachable=7, remaining=4000, cost=0.7)
        self.consult(ctl, self.segment("seg00", 2, cpu=43.2, gpu=31.0), 2, 0, candidates=[2], **kw)
        self.consult(ctl, self.segment("seg01", 2, cpu=43.2, gpu=31.0, seed=2), 2, 1, candidates=[2], **kw)
        self.consult(ctl, self.segment("seg02", 4, windows=80, cpu=24.5, gpu=31.7, seed=3), 4, 2, candidates=[4],
                     **kw)
        candidates = list(range(1, 8))
        seg = self.segment("seg03", 7, windows=12, cpu=17.0, gpu=31.8, seed=4)
        first = self.consult(ctl, seg, 7, 3, candidates=candidates, **kw)
        self.assertEqual((first["choice"], first["action"]), (7, "hold"))
        self.assertIn("accelerator_pair", first["record"])
        result = None
        for window in range(12, 160):
            self.segment("seg03", 7, windows=1, first=window, append=True, cpu=17.0, gpu=35.1, seed=100 + window)
            result = self.consult(ctl, seg, 7, 3, candidates=candidates, **kw)
            if result["action"] != "hold":
                break
        self.assertEqual((result["choice"], result["action"]), (4, "release"), result["reason"])
        self.assertAlmostEqual(result["record"]["accelerator_measured"]["4"], 31.7, delta=0.2)
        self.assertGreater(result["record"]["relative_saving"], 0.07)

    # -- D1: close counts identify no "flat" ------------------------------------------

    def test_a_consistent_null_pair_and_a_fast_close_count_keep_growing(self):
        # the verifier's case: T = 1470/n + 3, G = 13; 62 twice at its true service, then 60
        # measured 5% fast. The close pair's slope is negative and significant against the
        # null pair's drift, but it identifies nothing: growth continues on the prior.
        cpu = scaling(1470.0, 3.0)
        candidates = [60, 62, 64, 120, 124, 126]
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.consult(ctl, self.segment("seg00", 62, cpu=cpu(62), gpu=13.0), 62, 0, candidates=[62])
        self.consult(ctl, self.segment("seg01", 62, cpu=cpu(62), gpu=13.0, seed=2), 62, 1, candidates=[62])
        result = self.consult(ctl, self.segment("seg02", 60, cpu=cpu(60) * 0.95, gpu=13.0, seed=3), 60, 2,
                              candidates=candidates)
        fit = result["record"]["floor_fit"]
        self.assertNotIn("a_ms", fit)             # one pooled observation: no line is fitted
        self.assertIn("pool into one observation", fit["rejected"])
        self.assertEqual(result["record"]["floor_source"], "prior")
        self.assertGreater(result["record"]["pick"], 100)

    def test_a_significant_growth_failure_refutes_the_prior_and_survives_a_reload(self):
        # past the strong-scaling optimum: 62 -> 72 runs slower beyond the bound. The region
        # ban and the refutation are recorded; after the ban expires the refutation stands,
        # and a reload restores it (the pooled prior would otherwise predict 112 faster).
        cpu = scaling(300.0, 3.0, 0.1)
        candidates = [60, 62, 66, 72, 112]
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.consult(ctl, self.segment("seg00", 62, cpu=cpu(62), gpu=13.0), 62, 0, candidates=candidates)
        result = self.consult(ctl, self.segment("seg01", 72, cpu=cpu(72), gpu=13.0, seed=2), 72, 1,
                              candidates=candidates)
        self.assertEqual((result["choice"], result["action"]), (62, "revert"))
        self.assertEqual((result["record"]["ban_above"], result["record"]["refuted_above"]), (72, 72))
        ctl._expire_bans()
        fresh = controller.Controller(self.run_dir, "md", "dpd")
        self.assertEqual(fresh.refuted_above, 72)
        observed = {62: dict(cpu=cpu(62), var_cpu=0.05 ** 2), 72: dict(cpu=cpu(72), var_cpu=0.05 ** 2)}
        self.assertEqual(ctl._fit_cpu(observed, 13.0, controller.ghost_shape)[0]["kind"], "flat")

    def test_a_reload_after_a_ban_expiry_keeps_the_bans_expired(self):
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        ctl._absorb({"banned": [], "ban_above": 80, "ban_counts": [66], "refuted_above": 80})
        self.assertEqual((ctl.ban_above, ctl.ban_counts, ctl.refuted_above), (80, {66}, 80))
        # a record of the manager's own states no bans and leaves them
        ctl._absorb({"current_ranks": 62, "choice": 60, "action": "release", "start_snap": True})
        self.assertEqual((ctl.ban_above, ctl.ban_counts), (80, {66}))
        # a controller record without them: expired
        ctl._absorb({"banned": [], "refuted_above": 80, "ban_expiry": {"expired": {"ban_above": 80}}})
        self.assertEqual((ctl.ban_above, ctl.ban_counts, ctl.refuted_above), (None, set(), 80))

    # -- D7 ------------------------------------------------------------------------------

    def test_an_unmeasured_node_count_extrapolates_the_same_launch_path(self):
        records = [{"event": "transition", "segment": 1, "cost_s": 0.7, "nodes": 1, "launch_path": "batch"},
                   {"event": "transition", "segment": 2, "cost_s": 4.0, "nodes": 2, "launch_path": "hostfile-ssh"}]
        # onto three nodes over ssh, measured onto two: the bound the measurement implies for a
        # cost affine in the ranks (at most 0.1 s per rank added, the fixed part not negative),
        # not the unmeasured-path bound
        self.assertEqual(controller.transition_cost_from(records, 3, 0, 30.0, new_nodes=True, target_nodes=3,
                                                         ranks=190, target_path="hostfile-ssh"),
                         (6.0, "extrapolated", 1, (2, "hostfile-ssh")))            # 4.0 x 3 / 2
        heavy = [dict(records[1], cost_s=22.6)]
        cost, source, _, _ = controller.transition_cost_from(heavy, 3, 0, 30.0, new_nodes=True, target_nodes=3,
                                                             ranks=190, target_path="hostfile-ssh")
        self.assertEqual(source, "extrapolated")
        self.assertAlmostEqual(cost, 22.6 + controller.UNMEASURED_PATH_PER_RANK_S * 190 / 3.0)
        # onto the node count measured: the measurement
        self.assertEqual(controller.transition_cost_from(records, 3, 0, 30.0, new_nodes=True, target_nodes=2,
                                                         ranks=126, target_path="hostfile-ssh")[:2],
                         (4.0, "measured"))
        # a launch path never measured (the batch path is not the ssh one): the bound
        cost, source, _, key = controller.transition_cost_from(records[:1], 1, 0, 30.0, new_nodes=True,
                                                               target_nodes=2, ranks=126,
                                                               target_path="hostfile-ssh")
        self.assertEqual((source, key), ("bound", None))
        self.assertAlmostEqual(cost, 0.7 + controller.UNMEASURED_PATH_S + 126 * controller.UNMEASURED_PATH_PER_RANK_S)

    # -- the regret at the ceiling ----------------------------------------------------------

    def test_the_regret_survives_a_hold_at_the_ceiling(self):
        # 62 ranks held, idle nodes offered: 126 predicted much faster but the lazy gate waits
        # (a large transition). The satellite is cancelled (reachable back to 62): the hold at
        # the ceiling keeps the regret, which the next offer of idle nodes continues from.
        cpu = scaling(1470.0, 3.0)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        kw = dict(held=62, node_slots=64, cost=500.0)
        seg = self.segment("seg00", 62, cpu=cpu(62), gpu=13.0)
        first = self.consult(ctl, seg, 62, 0, candidates=[62, 126], reachable=252, **kw)
        self.assertIn("lazy capacity provisioning", first["reason"])
        regret = first["record"]["lazy_regret"]
        self.assertGreater(regret, 0.0)
        self.segment("seg00", 62, windows=10, first=40, append=True, cpu=cpu(62), gpu=13.0, seed=2)
        held = self.consult(ctl, seg, 62, 0, candidates=[48, 60, 62], reachable=62, **kw)
        self.assertIn("exceeds the ceiling", held["reason"])
        self.assertAlmostEqual(held["record"]["lazy_regret"], regret)
        self.segment("seg00", 62, windows=10, first=50, append=True, cpu=cpu(62), gpu=13.0, seed=3)
        again = self.consult(ctl, seg, 62, 0, candidates=[62, 126], reachable=252, **kw)
        self.assertGreater(again["record"]["lazy_regret"], regret)


class RepairRoundSixTests(unittest.TestCase):
    """Gate B repair after the final verifier of the repair round: close counts are pooled before
    the floor fit is identified, also through the conditioning test (D1), the model-form bound of a
    scatter from one inversion (D4), the regret pooled on one side of the count running (D5), a
    boundary onto more of the nodes held priced as a new node count (D7), and the next whole node
    reached past a candidate below the slots held (trust region)."""

    setUp = DecisionRuleTests.setUp
    tearDown = DecisionRuleTests.tearDown
    segment = DecisionRuleTests.segment
    consult = DecisionRuleTests.consult
    onto_new_node = DecisionRuleTests.onto_new_node

    # -- D1 --------------------------------------------------------------------------

    def test_a_slow_close_count_passes_no_conditioning_test(self):
        # the verifier's closed loop: 62 twice at its true service, then 60 measured 8% slow. The
        # unpooled fit puts b far below zero, so SE(b) <= CONDITIONING (G - b) passed at SE(b)
        # of about 12 ms and the extrapolation stalled growth at 60; pooled first, the pair is
        # one observation and the prior's one-count path grows
        cpu = scaling(1470.0, 3.0)
        candidates = [60, 62, 64, 120, 124, 126]
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.consult(ctl, self.segment("seg00", 62, cpu=cpu(62), gpu=13.0), 62, 0, candidates=[62])
        self.consult(ctl, self.segment("seg01", 62, cpu=cpu(62) * 1.005, gpu=13.0, seed=2), 62, 1,
                     candidates=[62])
        result = self.consult(ctl, self.segment("seg02", 60, cpu=cpu(60) * 1.08, gpu=13.0, seed=3), 60, 2,
                              candidates=candidates)
        self.assertEqual(result["record"]["floor_source"], "prior")
        self.assertIn("pool into one observation", result["record"]["floor_fit"]["rejected"])
        self.assertGreater(result["record"]["pick"], 100)
        self.assertGreater(result["record"]["lcb_saving_ms"], 0.0)
        # the same observations directly: the unpooled line passes the old test trivially
        observed = {60: dict(cpu=cpu(60) * 1.08, var_cpu=(0.004 * cpu(60)) ** 2),
                    62: dict(cpu=cpu(62), var_cpu=(0.004 * cpu(62)) ** 2)}
        a, b, _, _, se_b, _, _ = ctl._line(observed)
        self.assertLess(b, 0.0)
        self.assertLessEqual(se_b, controller.CONDITIONING * (13.0 - b))
        fit, detail = ctl._fit_cpu(observed, 13.0, controller.ghost_shape)
        self.assertEqual(fit["kind"], "prior")
        self.assertNotIn("b_ms", detail)

    def test_a_close_pair_enters_the_line_as_its_pooled_observation(self):
        # 60 measured 5% slow (drift) next to 62, then 126: the line is fitted on the pair's
        # pooled observation and 126, so the pair's disagreement is no misfit, and 189, 11%
        # faster in truth, is predicted faster beyond the noise (the verifier's runs that
        # stopped at 126 on a 2.6% misfit)
        cpu = scaling(1470.0, 3.0)
        observed = {60: dict(cpu=cpu(60) * 1.05, var_cpu=(0.003 * cpu(60)) ** 2, gpu=13.0, var_gpu=0.01),
                    62: dict(cpu=cpu(62), var_cpu=(0.003 * cpu(62)) ** 2, gpu=13.0, var_gpu=0.01),
                    126: dict(cpu=cpu(126), var_cpu=(0.003 * cpu(126)) ** 2, gpu=13.0, var_gpu=0.01,
                              var_cpu_now=(0.003 * cpu(126)) ** 2, var_gpu_now=0.01)}
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.assertGreater(ctl._line(observed)[5], 0.02)          # the unpooled line's misfit
        fit, detail = ctl._fit_cpu(observed, 13.0, controller.ghost_shape)
        self.assertEqual((fit["kind"], fit["misfit"]), ("fit", 0.0))
        self.assertNotIn("misfit", detail)
        self.assertEqual(detail["pooled"], [[60, 62]])
        acc = {"g1": 0.0, "var_g1": 0.0, "source": "prior"}
        model = controller._Model(126, observed, fit, acc, 0.005, 0.005, controller.ghost_shape)
        _, saving, se, _, _ = model.evaluate(189)
        self.assertGreater(saving - controller.Z * se, 0.0)

    # -- D5 --------------------------------------------------------------------------

    def release_case(self, side):
        # 4 ranks measured at 24 ms, 6 at 30 ms (past the optimum, CPU-bound): 4 is predicted
        # faster from 6. A move back to a measured count waits for its regret inside the slots
        # held too. After the first consult the regret is set as if accrued for a move of the
        # given side, enough for the transition, and the count consulted again.
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        kw = dict(held=7, reachable=7, cost=1000.0)
        self.consult(ctl, self.segment("seg00", 4, cpu=24.0, gpu=20.0), 4, 0, candidates=[4], **kw)
        seg = self.segment("seg01", 6, cpu=30.0, gpu=20.0, seed=2)
        first = self.consult(ctl, seg, 6, 1, candidates=[4, 6, 7], **kw)
        self.assertEqual(first["record"]["pick"], 4)
        self.assertIn("lazy capacity provisioning", first["reason"])
        self.assertEqual(first["record"]["lazy_side"], -1)
        ctl._regret, ctl._regret_side = 2000.0, side
        self.segment("seg01", 6, windows=10, first=40, append=True, cpu=30.0, gpu=20.0, seed=3)
        return ctl, self.consult(ctl, seg, 6, 1, candidates=[4, 6, 7], **kw)

    def test_the_regret_of_a_growth_does_not_pay_for_a_release(self):
        ctl, result = self.release_case(+1)
        self.assertEqual((result["choice"], result["action"]), (6, "hold"))
        self.assertIn("lazy capacity provisioning", result["reason"])
        self.assertLess(result["record"]["lazy_regret"], 1000.0)
        # a reload restores the side with the regret
        fresh = controller.Controller(self.run_dir, "md", "dpd")
        self.assertEqual((fresh._regret_side, fresh._regret), (-1, result["record"]["lazy_regret"]))

    def test_the_regret_of_releases_pays_for_a_release(self):
        _, result = self.release_case(-1)
        self.assertEqual((result["choice"], result["action"]), (4, "release"))

    def test_the_regret_of_a_release_does_not_pay_for_a_growth(self):
        # a regret kept for a release (an older controller's record) does not pay for a growth
        # beyond the slots held: it restarts from zero, and the growth waits; a reload restores
        # the growth's side with its regret
        beyond = self.onto_new_node()
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        seg = self.segment("seg00", 2, windows=10, cycles=20, cpu=42.0, gpu=27.0)
        first = self.consult(ctl, seg, 2, 0, reachable=7, held=2, remaining=10000, cost=5.0, **beyond)
        self.assertIn("lazy capacity provisioning", first["reason"])
        self.assertEqual(first["record"]["lazy_side"], 1)
        # the same count consulted again, its regret set as if accrued for a release
        ctl._regret, ctl._regret_side = 2000.0, -1
        self.segment("seg00", 2, windows=10, first=10, cycles=20, append=True, cpu=42.0, gpu=27.0, seed=5)
        result = self.consult(ctl, seg, 2, 0, reachable=7, held=2, remaining=10000, cost=5.0, **beyond)
        self.assertEqual((result["choice"], result["action"]), (2, "hold"))
        self.assertIn("lazy capacity provisioning", result["reason"])
        self.assertLess(result["record"]["lazy_regret"], 5.0)
        self.assertEqual(result["record"]["lazy_side"], 1)
        fresh = controller.Controller(self.run_dir, "md", "dpd")
        self.assertEqual((fresh._regret_side, fresh._regret), (1, result["record"]["lazy_regret"]))

    # -- D7 --------------------------------------------------------------------------

    def test_a_boundary_onto_more_of_the_nodes_held_is_priced_as_a_new_node_count(self):
        # a three-node job (64 slots each, one accelerator rank): 62 ranks run on the first node,
        # its launch measured at 16.2 s. 126 and 190 fit in the slots held but reach a second and
        # third node, which the batch path has not launched onto: the bound the one-node
        # measurement implies, not 16.2 s
        cpu = scaling(1470.0, 3.0)
        (self.run_dir / "segments.jsonl").write_text(json.dumps(
            {"event": "transition", "segment": 1, "cost_s": 16.2, "nodes": 1, "launch_path": "batch"}) + "\n")
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        seg = self.segment("seg01", 62, cpu=cpu(62), gpu=13.0)
        result = ctl.consult(seg, 62, 62, 500000, 191, 191, candidates=[62, 126, 190], segment_index=1,
                             node_slots=64)
        record = result["record"]
        self.assertEqual(record["pick"], 126)
        self.assertEqual((record["cost_source"], record["target_nodes"]), ("extrapolated", 2))
        self.assertAlmostEqual(record["transition_cost_s"],
                               16.2 + controller.UNMEASURED_PATH_PER_RANK_S * 126 / 2.0, places=3)
        self.assertNotIn("acquisition_s", record)
        # once that node count was measured, its measurement
        with open(self.run_dir / "segments.jsonl", "a") as handle:
            handle.write(json.dumps({"event": "transition", "segment": 2, "cost_s": 18.0, "nodes": 2,
                                     "launch_path": "batch"}) + "\n")
        other = controller.Controller(self.run_dir, "md", "dpd")
        record = other.consult(seg, 62, 62, 500000, 191, 191, candidates=[62, 126, 190], segment_index=1,
                               node_slots=64)["record"]
        self.assertEqual((record["pick"], record["cost_source"], record["transition_cost_s"]),
                         (126, "measured", 18.0))

    def test_a_count_on_the_nodes_the_segment_runs_on_keeps_the_measured_cost(self):
        # one node (the desktop): every count the slots held place runs on it
        (self.run_dir / "segments.jsonl").write_text(json.dumps(
            {"event": "transition", "segment": 1, "cost_s": 0.7, "nodes": 1, "launch_path": "local"}) + "\n")
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        seg = self.segment("seg01", 2, cpu=43.0, gpu=31.0)
        record = ctl.consult(seg, 2, 2, 10000, 22, 22, candidates=list(range(1, 23)), segment_index=1,
                             node_slots=24)["record"]
        self.assertEqual(record["pick"], 3)
        self.assertEqual((record["cost_source"], record["transition_cost_s"]), ("measured", 0.7))
        self.assertNotIn("target_nodes", record)

    # -- revert replacement ------------------------------------------------------------------

    def test_the_prior_does_not_replace_the_revert_of_a_growth_it_predicted(self):
        # past the optimum (b3): the one-count prior predicts 62 -> 72, 72 runs 1.5% slower
        # within the bound. 62 and 72 pool into one observation, so the model is still the
        # prior, which would predict 98 faster than 62 (the simulator's b3 run that then held
        # at 98, 10% slower): the revert to 62 stands
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        grow = self.consult(ctl, self.segment("seg00", 62, windows=20, cpu=14.04, gpu=13.0, sigma=0.03), 62, 0,
                            candidates=[60, 62, 72], cost=0.5)
        self.assertEqual((grow["choice"], grow["action"]), (72, "grow"), grow["reason"])
        result = self.consult(ctl, self.segment("seg01", 72, windows=60, cpu=14.25, gpu=13.0, sigma=0.03, seed=2),
                              72, 1, candidates=[60, 62, 72, 98], cost=0.5)
        verification = result["record"]["verification"]
        self.assertTrue(0.0 < verification["change"] <= verification["bound"], verification)
        self.assertEqual(result["record"]["floor_source"], "prior")
        self.assertEqual((result["choice"], result["action"]), (62, "revert"))
        self.assertNotIn("revert_home", result["record"])

    def test_a_failed_replacement_returns_home_when_the_count_it_left_is_banned(self):
        # 62 -> 72 failed within the bound (72 banned alone), the model replaced the revert
        # with 98, and 98 runs 10% slower than 72: 72 cannot be returned to, so the run goes
        # back to 62, which the first change left, instead of holding at 98
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        ctl.ban_counts = {72}
        rng = random.Random(3)
        ctl.previous_regime = ("seg02", [14.5 * (1 + 0.005 * rng.gauss(0, 1)) for _ in range(20)],
                               [13.0] * 20, 72)
        ctl.pending = {"from": 72, "to": 98, "wanted": 98, "previous_dir": "seg02", "home": 62,
                       "before": {"cycle": 14.5}}

        class Segment:
            regime = [(16.0 * (1 + 0.005 * rng.gauss(0, 1)), 0.0, 13.0) for _ in range(12)]

            @staticmethod
            def steady_count():
                return 12
        outcome, verification = ctl._verify(Segment, 0.0, 255)
        self.assertEqual(outcome[0], 62)
        self.assertIn("cannot return to 72; returning to 62", outcome[1])
        self.assertEqual(ctl.ban_above, 98)
        # without a home the run holds, as before
        ctl.pending = {"from": 72, "to": 98, "wanted": 98, "previous_dir": "seg02", "before": {"cycle": 14.5}}
        outcome, _ = ctl._verify(Segment, 0.0, 255)
        self.assertIsNone(outcome[0])

    # -- trust region ------------------------------------------------------------------------

    def test_the_next_node_is_reached_past_a_candidate_below_the_slots_held(self):
        # 60 and 62 measured, 62 held on the first node and a candidate: the region reaches 124,
        # past the slots held, and the next node's candidate 126 joins, credited at the edge
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        observed = {60: {}, 62: {}}
        self.assertEqual(ctl._pool(60, 62, 254, [30, 48, 60, 62, 126, 190], observed), [30, 48, 62, 126])
        # a region that ends below the slots held adds nothing beyond it (2 ranks of 22 held)
        self.assertEqual(ctl._pool(2, 22, 46, list(range(1, 23)) + [46], {2: {}}), [1, 3, 4])


class HarnessSegmentTests(unittest.TestCase):
    """The Couette harness's one consult per finished segment (C-GB-3), through the command line."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def segment(self, name, ranks, windows, cycles, seed, cpu):
        seg = self.run_dir / name
        seg.mkdir()
        for peer, lines in noisy_lines(ranks, windows, cpu=cpu, gpu=27.0, sigma=0.01, rho=0.3,
                                       seed=seed, cycles=cycles).items():
            (seg / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
        return seg

    def test_short_segments_hold_and_keep_the_verification_waiting(self):
        # 200-cycle segments with mildly autocorrelated windows (rho 0.3). With
        # MONITOR_WINDOW=5 (40 windows) a segment decides; with MONITOR_WINDOW=20
        # (10 windows) it may be too short, and then holds with the growth's
        # verification waiting for the next segment at the same count.
        seg0 = self.segment("seg00", 2, 40, 5, 11, 42.0)
        choice, decision = run_controller(self.run_dir, seg0, 2, remaining=600, next_index=1, b_ms=0.0)
        self.assertTrue(decision["stationary"])
        self.assertEqual((choice, decision["action"]), (4, "grow"))
        verified = False
        for index, windows in enumerate((10, 10, 40), start=1):
            seg = self.segment(f"seg{index:02d}", 4, windows, 200 // windows, 20 + index, 23.5)
            choice, decision = run_controller(self.run_dir, seg, 4, remaining=600 - 200 * index,
                                              next_index=index + 1, b_ms=0.0)
            self.assertEqual(choice, 4)
            if "verification" in decision:
                self.assertFalse(verified)
                verified = True
                self.assertLess(decision["verification"]["change"], 0.0)     # the growth stands
            elif not verified:
                self.assertFalse(decision["stationary"])
                self.assertEqual(decision["pending_verification"]["to"], 4)
        self.assertTrue(verified)

    def test_forty_window_segments_reach_stationarity(self):
        refused = 0
        for seed in range(20):
            run = self.run_dir / f"run{seed}"
            run.mkdir()
            seg = run / "seg00"
            seg.mkdir()
            for peer, lines in noisy_lines(2, 40, cpu=42.0, gpu=27.0, sigma=0.01, rho=0.3, seed=seed,
                                           cycles=5).items():
                (seg / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
            _, decision = run_controller(run, seg, 2, remaining=600, b_ms=0.0)
            refused += not decision["stationary"]
        self.assertLessEqual(refused, 2)

class ProbeTests(unittest.TestCase):
    """Design limit O1 (owner decision of 2026-10-08): a run holding a count no measurement lies
    below names the largest allowed count whose pair with the count running spans
    MIN_RELATIVE_SPREAD, when it predicts that count no slower (probe_pick), for a safety boundary
    to relaunch at; the manager's probe record is measured, not verified, and the ordinary rule
    decides from the count measured there."""

    setUp = DecisionRuleTests.setUp
    tearDown = DecisionRuleTests.tearDown
    segment = DecisionRuleTests.segment
    consult = DecisionRuleTests.consult
    KW = dict(held=7, reachable=7, remaining=100000, cost=0.7, candidates=list(range(1, 8)))

    def test_a_hold_at_the_ceiling_names_the_nearest_count_that_identifies_a_fit(self):
        # 7 ranks at 12 ms of CPU service against the accelerator's 35 ms: every count down to 4
        # (21 ms on the prior's ideal scaling) is predicted equal; the probe is 5, the largest
        # count whose pair with 7 spans MIN_RELATIVE_SPREAD ((7 - 5) / 12 = 0.17)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        result = self.consult(ctl, self.segment("seg00", 7, cpu=12.0, gpu=35.0), 7, 0, **self.KW)
        self.assertEqual((result["choice"], result["action"]), (7, "hold"))
        self.assertTrue(result["converged"])
        self.assertEqual(result["record"]["probe_pick"], 5)
        self.assertAlmostEqual(result["record"]["t_probe_ms"], result["record"]["t_current_ms"], delta=0.05)
        self.assertIn("a safety boundary may probe 5 ranks", result["reason"])
        # 5 ranks predicted at 30.8 ms of CPU service against the accelerator's 31: not predicted
        # no slower (the peers' scatters overlap), so no probe
        other = pathlib.Path(self.tmp.name) / "near"
        other.mkdir()
        (other / "seg00").mkdir()
        for peer, lines in noisy_lines(7, 40, cpu=22.0, gpu=31.0).items():
            (other / "seg00" / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
        near = self.consult(controller.Controller(other, "md", "dpd"), other / "seg00", 7, 0, **self.KW)
        self.assertEqual(near["action"], "hold")
        self.assertNotIn("probe_pick", near["record"])

    def test_no_probe_when_a_release_is_predicted_slower_or_already_measured(self):
        # CPU-bound at the ceiling: every release is predicted slower
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        bound = self.consult(ctl, self.segment("seg00", 7, cpu=40.0, gpu=31.0), 7, 0, **self.KW)
        self.assertNotIn("probe_pick", bound["record"])
        # a count below was measured (the run grew from 4): the release direction is known
        other = pathlib.Path(self.tmp.name) / "grown"
        other.mkdir()
        ctl = controller.Controller(other, "md", "dpd")
        for index, (n, cpu) in enumerate(((4, 21.0), (7, 12.0))):
            seg = other / f"seg{index:02d}"
            seg.mkdir()
            for peer, lines in noisy_lines(n, 40, cpu=cpu, gpu=35.0, seed=10 + index).items():
                (seg / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
            result = self.consult(ctl, seg, n, index, **dict(self.KW, candidates=[n] if index == 0 else
                                                             list(range(1, 8))))
        self.assertEqual((result["record"]["current_ranks"], result["action"]), (7, "hold"))
        self.assertNotIn("probe_pick", result["record"])
        # each exclusion alone, on the start-at-the-ceiling case that otherwise probes 5: a flat CPU
        # model (no measurement predicts any count slower), a boundary pair that spans
        # MIN_RELATIVE_SPREAD (the accelerator's dependence is measured), observed counts above n
        # that span it (they identify a fit)
        def flat(ctl):
            return mock.patch.object(controller.Controller, "_fit_cpu", return_value=(
                {"kind": "flat", "b": 0.0, "source": "flat", "cpu_bound": False}, {}))

        def spanning_pair(ctl):
            ctl._accelerator_pairs.append((10, 7, 35.0, 0.0, 1e-6))    # spread 0.18, no slope
            return contextlib.nullcontext()

        def counts_above(ctl):
            ctl.observations[("earlier", 10)] = dict(cycle=35.0, cpu=8.4, gpu=35.0, se_cycle=0.001, se_cpu=0.001,
                                                     se_gpu=0.001)
            return contextlib.nullcontext()
        for exclusion in (flat, spanning_pair, counts_above):
            run = pathlib.Path(tempfile.mkdtemp(dir=self.tmp.name))
            (run / "seg00").mkdir()
            for peer, lines in noisy_lines(7, 40, cpu=12.0, gpu=35.0).items():
                (run / "seg00" / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
            ctl = controller.Controller(run, "md", "dpd")
            with exclusion(ctl):
                result = self.consult(ctl, run / "seg00", 7, 0, **dict(self.KW, held=10, reachable=10,
                                                                         candidates=list(range(1, 11))))
            self.assertEqual(result["record"]["current_ranks"], 7, exclusion.__name__)
            self.assertNotIn("probe_pick", result["record"], exclusion.__name__)
        # a closer pair does not exclude it (a start snap 7 -> 6 identifies nothing)
        run = pathlib.Path(tempfile.mkdtemp(dir=self.tmp.name))
        (run / "seg00").mkdir()
        for peer, lines in noisy_lines(7, 40, cpu=12.0, gpu=35.0).items():
            (run / "seg00" / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
        ctl = controller.Controller(run, "md", "dpd")
        ctl._accelerator_pairs.append((8, 7, 35.2, -0.005, 1e-6))
        result = self.consult(ctl, run / "seg00", 7, 0, **self.KW)
        self.assertEqual(result["record"]["probe_pick"], 5)

    def test_a_probe_is_measured_not_verified_and_the_rule_moves_on(self):
        # 7 at 35 ms (CPU 12): the probe to 5 measures the accelerator at 33 ms over matched windows
        # across the boundary, so g1 = 1 ms per rank is accepted (counts 5 and 7 span 0.17), drift-
        # free, and extrapolated below 33 ms: 3, at 31 ms with the CPU at 28 ms, is predicted
        # faster still, and the ordinary rule moves on (inside the slots held, at once)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        hold = self.consult(ctl, self.segment("seg00", 7, cpu=12.0, gpu=35.0), 7, 0, **self.KW)
        self.assertEqual(hold["record"]["probe_pick"], 5)
        # the manager's safety boundary carries the probe (manager.record_manager_change)
        probe = dict(segment=0, next_index=1, segment_dir=str(self.run_dir / "seg00"), current_ranks=7,
                     planned_ranks=7, remaining_cycles=100000, choice=5, action="release", reason="probe",
                     source="manager", stationary=True, probe=True)
        with open(self.run_dir / "decisions.jsonl", "a") as handle:
            handle.write(json.dumps(probe) + "\n")
        ctl.absorb(probe)
        result = self.consult(ctl, self.segment("seg01", 5, cpu=16.8, gpu=33.0, seed=2), 5, 1, **self.KW)
        record = result["record"]
        self.assertNotIn("verification", record)
        self.assertNotIn("pending_verification", record)
        self.assertIn("accelerator_pair", record)
        self.assertEqual(record["accelerator_fit"]["source"], "online")
        self.assertTrue(record["accelerator_fit"]["separated"])
        self.assertAlmostEqual(record["accelerator_fit"]["g1"], 1.0, delta=0.1)
        self.assertEqual((result["choice"], result["action"]), (3, "release"))
        self.assertTrue(record["lazy_waived"])            # 3 not measured, no gated alternative
        self.assertNotIn("lazy_pick", record)
        self.assertNotIn("probe_pick", record)          # a count below 7 was measured
        # the same pair with g1 from operating points only (the harness) keeps the floor: no release
        model = controller._Model(5, {7: dict(cpu=12.0, var_cpu=0.01, gpu=35.0, var_gpu=0.01),
                                      5: dict(cpu=16.8, var_cpu=0.01, gpu=33.0, var_gpu=0.01)},
                                  {"kind": "fit", "a": 84.0, "b": 0.0, "cov": [[1.0]], "cpu_bound": False,
                                   "misfit": 0.0},
                                  {"g1": 1.0, "var_g1": 0.0, "source": "online", "basis": "operating points"},
                                  0.005, 0.005, controller.ghost_shape)
        self.assertAlmostEqual(model._gpu_at(3), 33.0)



class ReviewRoundTests(unittest.TestCase):
    """The adversarial review of the 2026-10-08 change: the accelerator line extrapolated only one
    identification step below the smallest count measured and only for a conditioned g1 from pairs,
    ties to a measured count, the record of a change the lazy gate waived, the command line's
    records without a probe."""

    setUp = DecisionRuleTests.setUp
    tearDown = DecisionRuleTests.tearDown
    segment = DecisionRuleTests.segment
    consult = DecisionRuleTests.consult
    onto_new_node = DecisionRuleTests.onto_new_node
    FIT = {"kind": "fit", "a": 200.0, "b": 3.0, "cov": [[1.0, 0.0], [0.0, 0.01]], "cpu_bound": False,
           "misfit": 0.0}

    def model(self, acc, now=47):
        observed = {62: dict(cpu=200 / 62 + 3, var_cpu=0.01, gpu=15.0, var_gpu=0.01),
                    47: dict(cpu=200 / 47 + 3, var_cpu=0.01, gpu=12.0, var_gpu=0.01)}
        observed[now].update(var_cpu_now=0.0025, var_gpu_now=0.0025)
        return controller._Model(now, observed, dict(self.FIT, cov=[[1.0]]), acc, 0.005, 0.005,
                                 controller.ghost_shape)

    def test_the_line_is_extrapolated_one_identification_step_below_the_counts_measured(self):
        # a knee: 15 ms at 62 and 12 ms at 47 read as g1 = 0.2 ms/rank from one pair. Below 47 the line
        # is credited down to 47 x 0.87 / 1.13 = 36.2 and held there, so a release past 36 gains no
        # accelerator speed the line alone predicts
        acc = {"g1": 0.2, "var_g1": 0.001 ** 2, "source": "online", "separated": True}
        model = self.model(acc)
        low = 47 * (1 - controller.MIN_RELATIVE_SPREAD) / (1 + controller.MIN_RELATIVE_SPREAD)
        self.assertAlmostEqual(model.acc_low, low)
        self.assertAlmostEqual(model._gpu_at(40), 12.0 - 0.2 * 7)
        self.assertAlmostEqual(model._gpu_at(30), 12.0 - 0.2 * (47 - low))
        self.assertAlmostEqual(model._gpu_at(24), model._gpu_at(30))
        # not separated (operating points, or a g1 not conditioned): the floor at the smallest
        # measurement, as before
        for kept in ({"g1": 0.2, "var_g1": 0.0, "source": "online"},
                     {"g1": 0.2, "var_g1": 0.0, "source": "online", "basis": "operating points"}):
            self.assertAlmostEqual(self.model(kept)._gpu_at(30), 12.0)

    def test_separated_needs_conditioned_pairs_that_span_the_spread(self):
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        observed = {62: dict(cpu=6.2, var_cpu=1e-4, gpu=15.0, var_gpu=0.04 ** 2),
                    47: dict(cpu=7.3, var_cpu=1e-4, gpu=12.0, var_gpu=0.04 ** 2)}
        # operating points over counts that span the spread: accepted, never separated
        fit = ctl._fit_accelerator(observed)
        self.assertEqual(fit["source"], "online")
        self.assertNotIn("separated", fit)
        # one pair 62 -> 47 measured to 0.1%: conditioned and separated
        ctl._accelerator_pairs.append((62, 47, 15.0, -0.2, 0.001 ** 2))
        fit = ctl._fit_accelerator(observed)
        self.assertTrue(fit.get("separated"))
        # the same pair measured to 8%: significant, accepted on the spread, but not conditioned
        ctl._accelerator_pairs.clear()
        ctl._accelerator_pairs.append((62, 47, 15.0, -0.2, 0.08 ** 2))
        fit = ctl._fit_accelerator(observed)
        self.assertEqual(fit["source"], "online")
        self.assertGreater(fit["se_g1"], controller.CONDITIONING * fit["g1"])
        self.assertNotIn("separated", fit)

    def test_a_tie_goes_to_a_measured_count_that_passed_its_gate(self):
        # the reviewer's case: 7 measured (CPU 12 ms, accelerator 20 ms), the run at 5 (CPU 22 ms);
        # 6 and 7 are predicted bit-identical at the accelerator's pace; 7 has passed its lazy gate.
        # Since growth stops at the balance (owner, 2026-10-29) 7, past it, is no candidate: 6, the
        # first count at or above the balance, not measured and inside the slots held, is taken
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        kw = dict(held=7, reachable=7, remaining=100000, cost=0.01, candidates=list(range(1, 8)))
        self.consult(ctl, self.segment("seg00", 7, cpu=12.0, gpu=20.0), 7, 0, **dict(kw, candidates=[7]))
        result = self.consult(ctl, self.segment("seg01", 5, cpu=22.0, gpu=20.0, seed=2), 5, 1, **kw)
        self.assertEqual((result["choice"], result["action"]), (6, "grow"))
        self.assertEqual(result["record"]["balance_cap"], 6)
        self.assertTrue(result["record"]["lazy_waived"])

    def test_a_change_the_lazy_gate_waived_says_so(self):
        # 6 measured (accelerator-bound at 20 ms), the run at 4 (CPU 26 ms, so the balance lies at
        # 6: at 24 ms it lies at 5, where growth stops), a 50 s transition: 6 waits for its regret,
        # 5 (not measured) is taken at once; the record says the gate was waived and names the
        # gated count the regret belongs to
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        kw = dict(held=7, reachable=7, remaining=100000, cost=50.0, candidates=list(range(1, 8)))
        self.consult(ctl, self.segment("seg00", 6, cpu=16.0, gpu=20.0), 6, 0, **dict(kw, candidates=[6]))
        result = self.consult(ctl, self.segment("seg01", 4, cpu=26.0, gpu=20.0, seed=2), 4, 1, **kw)
        self.assertEqual((result["choice"], result["action"]), (5, "grow"))
        self.assertEqual(result["record"]["point_pick"], 6)
        self.assertTrue(result["record"]["lazy_waived"])
        self.assertEqual(result["record"]["lazy_pick"], 6)
        self.assertLess(result["record"]["lazy_regret"], 50.0)

    def test_the_command_line_names_no_probe(self):
        # the Couette harness has no safety boundary to act on a probe
        seg = self.run_dir / "seg00"
        seg.mkdir()
        for peer, lines in noisy_lines(7, 40, cpu=12.0, gpu=35.0).items():
            (seg / f"{peer}_monitor.jsonl").write_text("\n".join(lines) + "\n")
        choice, decision = run_controller(self.run_dir, seg, 7, remaining=100000, b_ms=0.0)
        self.assertEqual(choice, 7)
        self.assertNotIn("probe_pick", decision)
        self.assertNotIn("probe", decision["reason"])



class ReviewTwoTests(unittest.TestCase):
    """The second review of the 2026-10-08 change: a tie never buys a node, each probe exclusion alone,
    the accelerator line one step below the counts measured from another count, a failed probe
    segment that feeds nothing, the return to the count a probe left, the wording of a replacement."""

    setUp = DecisionRuleTests.setUp
    tearDown = DecisionRuleTests.tearDown
    segment = DecisionRuleTests.segment
    consult = DecisionRuleTests.consult
    onto_new_node = DecisionRuleTests.onto_new_node
    KW = dict(held=7, reachable=7, remaining=100000, cost=0.7, candidates=list(range(1, 8)))
    FIT = ReviewRoundTests.FIT
    model = ReviewRoundTests.model

    def test_a_tie_beyond_the_slots_held_goes_to_the_count_inside_them(self):
        # 6 (inside the slots held, not measured) and 8 (beyond them, past its lazy gate) are predicted
        # bit-identical at the accelerator's pace: no node is bought for zero predicted gain, and since
        # growth stops at the balance (owner, 2026-10-29) 8, past it, is no candidate at all
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        result = self.consult(ctl, self.segment("seg00", 5, cpu=22.0, gpu=20.0), 5, 0, held=7, reachable=14,
                              remaining=100000, cost=1.0, candidates=list(range(1, 15)),
                              **self.onto_new_node(cost=1.0))
        self.assertEqual((result["choice"], result["action"]), (6, "grow"))
        self.assertEqual(result["needs_slots"], 0)
        self.assertEqual(result["record"]["balance_cap"], 6)

    def test_a_close_count_measured_below_excludes_the_probe_alone(self):
        # 6 measured (pooled with 7: no cluster pair, no spanning boundary pair): the release direction
        # below 7 is no longer unmeasured, so no probe
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        ctl.observations[("earlier", 6)] = dict(cycle=35.0, cpu=14.0, gpu=35.0, se_cycle=0.001, se_cpu=0.001,
                                                se_gpu=0.001)
        result = self.consult(ctl, self.segment("seg00", 7, cpu=12.0, gpu=35.0), 7, 0, **self.KW)
        self.assertEqual((result["record"]["current_ranks"], result["action"]), (7, "hold"))
        self.assertEqual(len(controller.pool_counts({6: dict(cpu=14.0, var_cpu=1e-6), 7: dict(cpu=12.0, var_cpu=1e-6)})), 1)
        self.assertNotIn("probe_pick", result["record"])

    def test_the_line_is_held_one_step_below_the_smallest_count_from_another_count(self):
        acc = {"g1": 0.2, "var_g1": 0.001 ** 2, "source": "online", "separated": True}
        model = self.model(acc, now=62)
        low = 47 * (1 - controller.MIN_RELATIVE_SPREAD) / (1 + controller.MIN_RELATIVE_SPREAD)
        self.assertAlmostEqual(model.acc_low, low)             # from the smallest count measured, not n
        self.assertAlmostEqual(model._gpu_at(40), 15.0 - 0.2 * 22)
        self.assertAlmostEqual(model._gpu_at(30), 15.0 - 0.2 * (62 - low))
        self.assertEqual((model._acc_count(30), model._acc_count(40)), (low, 40))

    def test_a_failed_probe_segment_feeds_nothing_and_the_probe_is_named_again(self):
        # the probe segment at 5 crashes after 4 windows (consulted once, never stationary); the retry
        # runs at 7: no accelerator pair across the failure, and the probe is named again
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        hold = self.consult(ctl, self.segment("seg00", 7, cpu=12.0, gpu=35.0), 7, 0, **self.KW)
        self.assertEqual(hold["record"]["probe_pick"], 5)
        probe = dict(segment=0, next_index=1, segment_dir=str(self.run_dir / "seg00"), current_ranks=7,
                     planned_ranks=7, remaining_cycles=100000, choice=5, action="release", reason="probe",
                     source="manager", stationary=True, probe=True)
        ctl.absorb(probe)
        short = self.consult(ctl, self.segment("seg01", 5, windows=4, cpu=16.8, gpu=33.0, seed=2), 5, 1, **self.KW)
        self.assertFalse(short["stationary"])
        retry = self.consult(ctl, self.segment("seg02", 7, cpu=12.0, gpu=35.0, seed=3), 7, 2, **self.KW)
        self.assertNotIn("accelerator_pair", retry["record"])
        self.assertEqual(retry["record"]["probe_pick"], 5)

    def test_the_count_a_probe_left_stays_a_return_target(self):
        # 7 is not a candidate (candidates 1-4): the probe 7 -> 4 measures 4 slower (a near-balance excess
        # the one-count model could not predict), and the run returns to 7, which the pool keeps
        kw = dict(held=7, reachable=7, remaining=100000, cost=0.01, candidates=[1, 2, 3, 4])
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        hold = self.consult(ctl, self.segment("seg00", 7, cpu=18.0, gpu=35.0), 7, 0, **kw)
        self.assertEqual(hold["record"]["probe_pick"], 4)
        probe = dict(segment=0, next_index=1, segment_dir=str(self.run_dir / "seg00"), current_ranks=7,
                     planned_ranks=7, remaining_cycles=100000, choice=4, action="release", reason="probe",
                     source="manager", stationary=True, probe=True)
        with open(self.run_dir / "decisions.jsonl", "a") as handle:      # as the manager appends it
            handle.write(json.dumps(probe) + "\n")
        ctl.absorb(probe)
        self.assertEqual(ctl.probe_home, 7)
        back = self.consult(ctl, self.segment("seg01", 4, cpu=31.5, gpu=35.0, gap=0.04, seed=2), 4, 1, **kw)
        self.assertEqual((back["choice"], back["action"]), (7, "grow"))
        self.assertTrue(back["record"]["probe_return"])          # the manager launches it off the grid (G1)
        # a reload keeps the return target
        self.assertEqual(controller.Controller(self.run_dir, "md", "dpd").probe_home, 7)

    def test_a_replacement_names_the_count_running_when_the_count_left_is_gone(self):
        # 7 measured; a release 7 -> 5 recorded; 5 runs 20% slower and the slots shrink to 6, so the
        # count left cannot be returned to: the replacement names the count running, never 'None'
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        self.consult(ctl, self.segment("seg00", 7, cpu=12.0, gpu=20.0), 7, 0, held=7, reachable=7, cost=0.01,
                     candidates=[7])
        change = dict(segment=0, next_index=1, segment_dir=str(self.run_dir / "seg00"), current_ranks=7,
                      planned_ranks=7, remaining_cycles=500000, choice=5, action="release", reason="release",
                      t_current_ms=20.0, relative_saving=0.01)
        ctl.absorb(change)
        result = self.consult(ctl, self.segment("seg01", 5, cpu=24.0, gpu=20.0, seed=2), 5, 1, held=6,
                              reachable=6, cost=0.01, candidates=list(range(1, 7)))
        self.assertNotIn("None", result["reason"])
        self.assertIn("cannot return to 7", result["reason"])


class ReviewThreeTests(unittest.TestCase):
    """The final review of the v5 change: a failed segment the manager retries is matched across no
    boundary, stationary or not; a same-count retry forms no relaunch pair with the failed segment;
    the count a probe left is no return target when banned or out of reach; the first hold naming a
    probe is written without rewriting every hold; the line's error is held below acc_low."""

    setUp = DecisionRuleTests.setUp
    tearDown = DecisionRuleTests.tearDown
    segment = DecisionRuleTests.segment
    consult = DecisionRuleTests.consult
    KW = ReviewTwoTests.KW
    FIT = ReviewRoundTests.FIT
    model = ReviewRoundTests.model

    def fresh_dir(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_dir = pathlib.Path(tmp.name)

    def probed(self, ctl, choice, **kw):
        """The manager's probe record 7 -> choice, appended and absorbed as the manager does."""
        probe = dict(segment=0, next_index=1, segment_dir=str(self.run_dir / "seg00"), current_ranks=7,
                     planned_ranks=7, remaining_cycles=100000, choice=choice, action="release", reason="probe",
                     source="manager", stationary=True, probe=True)
        with open(self.run_dir / "decisions.jsonl", "a") as handle:
            handle.write(json.dumps(probe) + "\n")
        ctl.absorb(probe)

    def test_a_probe_segment_that_failed_after_it_was_stationary_is_matched_across_nothing(self):
        # the probe segment at 5 is stationary, then crashes; the manager retries at 7 and tells the
        # controller (forget_segment): no accelerator pair across the failure (without the call one
        # forms, the control), the operating point at 5 stays, and a count below 7 is now measured,
        # so no probe is named again
        for forget in (False, True):
            with self.subTest(forget=forget):
                self.fresh_dir()
                ctl = controller.Controller(self.run_dir, "md", "dpd")
                hold = self.consult(ctl, self.segment("seg00", 7, cpu=12.0, gpu=35.0), 7, 0, **self.KW)
                self.assertEqual(hold["record"]["probe_pick"], 5)
                self.probed(ctl, 5)
                probe = self.consult(ctl, self.segment("seg01", 5, cpu=16.8, gpu=33.0, seed=2), 5, 1, **self.KW)
                self.assertTrue(probe["stationary"])
                if forget:
                    ctl.forget_segment(self.run_dir / "seg01")
                retry = self.consult(ctl, self.segment("seg02", 7, cpu=12.0, gpu=35.0, seed=3), 7, 2, **self.KW)
                self.assertTrue(retry["stationary"])
                self.assertEqual("accelerator_pair" in retry["record"], not forget)
                self.assertIn((str(self.run_dir / "seg01"), 5), ctl.observations)
                self.assertNotIn("probe_pick", retry["record"])

    def test_a_same_count_retry_forms_no_relaunch_pair_with_the_failed_segment(self):
        # seg01 at 7 dies after 4 windows (consulted, never stationary), or after it was stationary
        # (the manager then calls forget_segment): the retry at 7 forms no relaunch pair with it; a
        # stationary seg01 not forgotten does (the control)
        for windows, forget in ((4, False), (40, False), (40, True)):
            with self.subTest(windows=windows, forget=forget):
                self.fresh_dir()
                ctl = controller.Controller(self.run_dir, "md", "dpd")
                self.consult(ctl, self.segment("seg00", 7, cpu=12.0, gpu=35.0), 7, 0, **self.KW)
                failed = self.consult(ctl, self.segment("seg01", 7, windows=windows, cpu=12.0, gpu=36.0, seed=2),
                                      7, 1, **self.KW)
                self.assertEqual(failed["stationary"], windows == 40)
                before = len(ctl._relaunch)
                if forget:
                    ctl.forget_segment(self.run_dir / "seg01")
                retry = self.consult(ctl, self.segment("seg02", 7, cpu=12.0, gpu=35.0, seed=3), 7, 2, **self.KW)
                formed = windows == 40 and not forget
                self.assertEqual("relaunch_pair" in retry["record"], formed)
                self.assertEqual(len(ctl._relaunch), before + formed)

    def test_the_count_a_probe_left_is_no_return_target_when_banned_or_out_of_reach(self):
        # as in ReviewTwoTests: 7 is no candidate (1-4), the probe 7 -> 4 measures 4 slower; banned (an
        # acceptance rejection) or above the reachable ceiling, 7 is not chosen, and nothing is forced
        for case in ("banned", "out of reach"):
            with self.subTest(case=case):
                self.fresh_dir()
                kw = dict(held=7, reachable=7, remaining=100000, cost=0.01, candidates=[1, 2, 3, 4])
                ctl = controller.Controller(self.run_dir, "md", "dpd")
                hold = self.consult(ctl, self.segment("seg00", 7, cpu=18.0, gpu=35.0), 7, 0, **kw)
                self.assertEqual(hold["record"]["probe_pick"], 4)
                self.probed(ctl, 4)
                if case == "banned":
                    ctl.reject(self.run_dir / "seg01", 4, 7, segment_index=1)
                else:
                    kw.update(reachable=6)            # 7 still inside the slots held, so only the guard acts
                back = self.consult(ctl, self.segment("seg01", 4, cpu=31.5, gpu=35.0, gap=0.04, seed=2), 4, 1, **kw)
                self.assertNotEqual(back["choice"], 7)
                self.assertNotIn("forced", back["record"])
                self.assertNotIn("probe_return", back["record"])

    def test_the_first_hold_naming_a_probe_is_written_and_alternation_keeps_the_rate(self):
        # ten holds slow the geometric rate; then holds naming a probe (stationary, converged)
        # alternate with non-stationary ones in the same segment: the first naming it is written at
        # once, as an event, and the alternation does not write a record per hold (probe_pick is no
        # key of the state)
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        base = dict(segment_dir=str(self.run_dir / "seg01"), current_ranks=7, applied_ranks=7, choice=7,
                    action="hold", banned=[], reason="hold")
        records = [dict(base, stationary=True) for _ in range(11)]
        records += [dict(base, stationary=True, converged=True, probe_pick=5) if k % 2 == 0
                    else dict(base, stationary=False) for k in range(40)]
        for record in records:
            ctl._write(record)
        lines = [json.loads(line) for line in (self.run_dir / "decisions.jsonl").read_text().splitlines()]
        consults = 0
        for line in lines:
            consults += line.get("consults", 1)
            if line.get("probe_pick") is not None:
                break
        self.assertEqual(consults, 12)                         # the 12th consult names the probe
        self.assertLessEqual(len(lines), 10)
        self.assertEqual(sum(line.get("consults", 1) for line in lines) + ctl._skipped, len(records))

    def test_the_line_error_is_held_below_acc_low_as_the_line_is(self):
        # below acc_low (36.2 here) the line is held, and so is the error its slope carries: the
        # saving's standard error is the same at 33 and 30 ranks
        model = self.model({"g1": 0.2, "var_g1": 0.05 ** 2, "source": "online", "separated": True})
        self.assertLess(33, model.acc_low)
        self.assertAlmostEqual(model.evaluate(30)[2], model.evaluate(33)[2], places=3)

    def test_a_change_the_failed_segment_decided_is_not_verified_at_the_retry(self):
        # seg01 (the first at 4 after the probe 7 -> 4) decides the return 4 -> 7, then fails before that
        # stop is verified; the manager retries at 7 from seg00's checkpoint: the retry is no change of
        # the controller's, so nothing is verified against seg01 (the control, without the manager's
        # call, verifies 4 -> 7 against it), in process and after a reload that reads the retry event
        kw = dict(held=7, reachable=7, remaining=100000, cost=0.01, candidates=[1, 2, 3, 4])
        for how in ("none", "in process", "reload"):
            with self.subTest(how=how):
                self.fresh_dir()
                ctl = controller.Controller(self.run_dir, "md", "dpd")
                self.consult(ctl, self.segment("seg00", 7, cpu=18.0, gpu=35.0), 7, 0, **kw)
                self.probed(ctl, 4)
                back = self.consult(ctl, self.segment("seg01", 4, cpu=31.5, gpu=35.0, gap=0.04, seed=2), 4, 1, **kw)
                self.assertEqual((back["choice"], back["action"]), (7, "grow"))
                if how == "in process":
                    ctl.forget_segment(self.run_dir / "seg01")
                elif how == "reload":
                    with open(self.run_dir / "segments.jsonl", "a") as handle:
                        handle.write(json.dumps(dict(event="retry", failed_segment=1, segment=2)) + "\n")
                    ctl = controller.Controller(self.run_dir, "md", "dpd")
                retry = self.consult(ctl, self.segment("seg02", 7, cpu=18.0, gpu=35.0, seed=3), 7, 2, **kw)
                verified = how == "none"
                self.assertEqual(ctl.pending is not None or "verification" in retry["record"], verified)

    def test_a_failed_segment_never_read_leaves_the_retry_unpaired(self):
        # seg01 at 7 dies before its first consult; the retry at 7 forms no relaunch pair with seg00,
        # the segment the controller read last (the control, without the call, does)
        for forget in (False, True):
            with self.subTest(forget=forget):
                self.fresh_dir()
                ctl = controller.Controller(self.run_dir, "md", "dpd")
                self.consult(ctl, self.segment("seg00", 7, cpu=12.0, gpu=35.0), 7, 0, **self.KW)
                if forget:
                    ctl.forget_segment(self.run_dir / "seg01")
                retry = self.consult(ctl, self.segment("seg02", 7, cpu=12.0, gpu=35.0, seed=3), 7, 2, **self.KW)
                self.assertEqual("relaunch_pair" in retry["record"], not forget)

    def test_a_hold_naming_the_probe_after_a_regime_change_is_written(self):
        # holds name the probe, the rate grows, a regime change (an event that names none) is written:
        # the next hold naming the probe is written at once, the decision a safety boundary rests on
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        base = dict(segment_dir=str(self.run_dir / "seg01"), current_ranks=7, applied_ranks=7, choice=7,
                    action="hold", banned=[], reason="hold")
        records = [dict(base, stationary=True, converged=True, probe_pick=5) for _ in range(11)]
        records.append(dict(base, stationary=False, regime_change={"direction": "up", "window": 40}))
        records.append(dict(base, stationary=True, converged=True, probe_pick=5))
        for record in records:
            ctl._write(record)
        lines = [json.loads(line) for line in (self.run_dir / "decisions.jsonl").read_text().splitlines()]
        self.assertIn("regime_change", lines[-2])
        self.assertEqual((lines[-1].get("probe_pick"), lines[-1].get("consults", 1)), (5, 1))

    def test_a_forced_release_onto_a_banned_count_says_no_allowed_count_is_left(self):
        ctl = controller.Controller(self.run_dir, "md", "dpd")
        ctl.banned.update(range(1, 7))
        result = ctl.consult(self.run_dir / "seg00", 7, 7, 100000, 6, 6, candidates=list(range(1, 8)),
                             transition_cost_s=1.0, transition_cost_source="measured", segment_index=0)
        self.assertEqual((result["choice"], result["action"], result["record"].get("forced")), (6, "release", True))
        self.assertIn("the largest count the slots place, since no allowed count is left", result["reason"])


if __name__ == "__main__":
    unittest.main()
