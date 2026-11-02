#!/usr/bin/env python3
"""Unit tests for manager.py: stop placement, transition measurement, the
segment loop, and surviving time limits and failures (P0.5).

The loop tests replace mpirun with a fake that plays both drivers: it
advances coupling cycles in window-sized chunks, appends telemetry windows,
writes statuses with the drivers' phase stamps, host counts, box, ghost
cutoff, processors factors and stop state, reads the control file before and
after each chunk as driver.py does, can decline a stop the way two peers that
did not agree on it in time do (they run on and report "declined"), and fails
the segment when a stop request arrives behind it (the overshoot abort). A
fake controller implements the in-process contract (Controller.consult) and a
fake grid module the candidate counts (one variant honours pinned processors
factors); scripts written to a temporary directory give the processors
command the manager reads before launch. A stub SLURM pool whose acquisition
blocks for a set time covers closed-loop growth. The fake drivers can also
hang (at startup or at a cycle, until terminated) or die with an mpirun
error line in coupling.log, a fake job end stands in for squeue, and the
time-limit, watchdog and safety constants are shortened so each case runs
in about a second. No LAMMPS, MPI or scheduler is involved. Standard library
only:

    python -m unittest discover -s mscouple/tests
"""

import contextlib
import inspect
import io
import json
import os
import pathlib
import signal
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from mscouple import allocation, elastic, launch  # noqa: E402
from mscouple import manager as mgr  # noqa: E402

EVERY = 10
NODE = dict(source="node topology", total=9, first_node=9, nodes=1)
SLURM_NODE = dict(source="slurm", total=8, first_node=8, nodes=1)


def peers(md_ranks=4, dpd_ranks=1):
    return [dict(name="md", ranks=md_ranks, malleable=True, args=["-in", "in.md"]),
            dict(name="dpd", ranks=dpd_ranks, args=["-in", "in.dpd"])]


# ----------------------------------------------------------------------------- fakes

class FakeCluster:
    """Settings and observations shared by the fake segments of one run.

    box, cutoff, pinned, dimension and notice go into every status as the
    driver writes them (contract G3); decline is the number of stop requests
    the peers fail to agree on (each is run past and reported "declined");
    periods are the coupling periods the two manifests record. hang maps a
    segment to the cycle past which its drivers stall until terminated
    ("startup": before any status; "tail": inside the uncoupled tail); die
    maps a segment to (cycle or "startup", exit code, text written to
    coupling.log), die_ranks the malleable count to (cycles into the
    segment, exit code, text), for a fault of the count itself. startup
    maps a segment to its own startup time. tail_s is an uncoupled run after
    the coupled one (as after an `unfix`): the drivers write a status with no
    cadence every tail_status_s when launched with --uncoupled-chunk, and
    nothing otherwise. teardown maps a segment to the exit code mpirun
    returns after the drivers checkpointed or finished; terminate_text is
    what mpirun writes when the manager terminates it.
    """

    def __init__(self, total=600, cycle_s=0.002, startup_s=0.05, restart_s=0.03, exit_s=0.03,
                 status_gap_s=0.0, box=None, cutoff=None, pinned=None, dimension=3, notice=None,
                 decline=0, periods=None, hang=None, die=None, die_ranks=None, startup=None,
                 tail_s=0.0, tail_status_s=0.02, teardown=None, terminate_text=""):
        self.total, self.cycle_s = total, cycle_s
        self.startup_s, self.restart_s, self.exit_s = startup_s, restart_s, exit_s
        self.die_ranks, self.startup = dict(die_ranks or {}), dict(startup or {})
        self.tail_s, self.tail_status_s = tail_s, tail_status_s
        self.teardown, self.terminate_text = dict(teardown or {}), terminate_text
        self.status_gap_s = status_gap_s       # window flushed, first status of a new segment not yet written
        self.box, self.cutoff, self.pinned, self.dimension, self.notice = box, cutoff, pinned, dimension, notice
        self.decline = decline
        self.periods = periods or {}
        self.hang, self.die = dict(hang or {}), dict(die or {})
        self.launches, self.overshoots, self.declined, self.terminated = [], [], [], []

    def geometry(self):
        if self.box is None:
            return {}
        return dict(box=dict(lo=[0.0, 0.0, 0.0], hi=list(self.box), periodic=[True, True, False]),
                    dimension=self.dimension, ghost_cutoff=self.cutoff, processors_pinned=self.pinned,
                    processors_notice=self.notice)

    def popen(self, cmd, env, out):
        return FakeDrivers(self, cmd, out)


class FakeDrivers:
    """One segment's MPMD mpirun: both drivers advancing coupling cycles in lockstep."""

    def __init__(self, cluster, cmd, out=None):
        self.cluster, self.out = cluster, out
        blocks, current = [], []
        for token in cmd:
            if token == ":":
                blocks.append(current)
                current = []
            else:
                current.append(token)
        blocks.append(current)
        self.ranks, self.resume, self.chunks = {}, None, {}
        for block in blocks:
            name = block[block.index("--peer") + 1]
            self.ranks[name] = int(block[block.index("-np") + 1])
            if "--resume" in block:
                self.resume = block[block.index("--resume") + 1]
            if "--uncoupled-chunk" in block:
                self.chunks[name] = int(block[block.index("--uncoupled-chunk") + 1])
        first = blocks[0]
        self.segment = int(first[first.index("--segment") + 1])
        self.window = int(first[first.index("--window") + 1])
        self.run_dir = pathlib.Path(first[first.index("--run-dir") + 1])
        self.seg_dir = self.run_dir / f"seg{self.segment:02d}"
        cluster.launches.append(dict(segment=self.segment, ranks=dict(self.ranks), t=time.time(),
                                     opts=cmd[1:cmd.index("-np")], resume=self.resume, chunks=dict(self.chunks)))
        self.returncode = None
        self.stopped = False
        self.thread = threading.Thread(target=self.play, daemon=True)
        self.thread.start()

    # -- Popen interface
    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.thread.join(timeout)
        return self.returncode

    def terminate(self):
        if self.cluster.terminate_text and self.out is not None and not self.stopped:
            self.out.write(self.cluster.terminate_text + "\n")
            self.out.flush()
        self.stopped = True
        self.cluster.terminated.append(self.segment)

    def kill(self):
        self.stopped = True

    def stall(self):
        """A hung segment: nothing moves until the manager terminates it."""
        while not self.stopped:
            time.sleep(0.005)
        return -15

    # -- the two drivers
    def write(self, path, rec):
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(rec) + "\n")
        tmp.replace(path)

    def play(self):
        try:
            self.returncode = self.segment_loop()
        except Exception as exc:   # noqa: BLE001 - a broken fake must fail the segment, not hang it
            self.cluster.overshoots.append(f"fake error: {exc!r}")
            self.returncode = 2

    def segment_loop(self):
        c = self.cluster
        t0 = time.time()
        cycle = json.loads(pathlib.Path(self.resume).read_text())["cycle"] if self.resume else 0
        phases = {p: dict(t_start=t0, t_imports=t0 + 0.001, t_lammps_open=t0 + 0.002, t_replay_done=None,
                          t_first_exchange=None) for p in self.ranks}
        if c.hang.get(self.segment) == "startup":
            return self.stall()
        death = c.die.get(self.segment)
        if death and death[0] == "startup":
            if self.out is not None and death[2]:
                self.out.write(death[2] + "\n")
                self.out.flush()
            return death[1]
        time.sleep(c.startup.get(self.segment, c.startup_s))
        for p in self.ranks:
            phases[p]["t_replay_done"] = time.time()
        stop_at, k, start = None, 0, cycle
        declined = set()

        def requested():
            # driver.py reads the control file before each chunk as well as after it; a
            # stop the peers declined is not requested again
            control = mgr.read_json(self.run_dir / "control.json")
            value = control.get("stop_at_cycle") if control else None
            return None if value in declined else value
        while True:
            if self.stopped:
                return -15
            stop_at = requested()
            chunk = min(self.window, c.total - cycle)
            if stop_at is not None and stop_at > cycle:
                chunk = min(chunk, stop_at - cycle)
            time.sleep(chunk * c.cycle_s)
            cycle += chunk
            now = time.time()
            for p, n in self.ranks.items():
                row = dict(window=k, cycle_start=cycle - chunk + 1, cycle_end=cycle, cycles=chunk, ranks=n,
                           solver_ms_mean=800 * c.cycle_s, solver_ms_max=900 * c.cycle_s, mui_work_ms_max=0.0,
                           barrier_ms_mean=0.0, cycle_ms_mean=1000 * c.cycle_s, atoms_total=1000,
                           solver_by_host={"node0": dict(ranks=n, solver_ms_mean=800 * c.cycle_s,
                                                         solver_ms_max=900 * c.cycle_s, atoms=1000)})
                with open(self.seg_dir / f"{p}_monitor.jsonl", "a") as f:
                    f.write(json.dumps(row) + "\n")
            if k == 0:
                for p in self.ranks:
                    phases[p]["t_first_exchange"] = now
                    if self.segment == 0:
                        self.write(self.seg_dir / f"{p}.manifest.json",
                                   dict(coupling_period=c.periods.get(p, 1.0), cycle=cycle))
                if self.segment > 0 and c.status_gap_s:
                    time.sleep(c.status_gap_s)
            k += 1
            stop_at = requested()
            stop = dict(requested=stop_at, state="pending" if stop_at is not None else "none", cycle=cycle)
            if stop_at is not None and cycle == stop_at and c.decline > 0:
                # the peers did not request this stop in time on both sides: they run on
                c.decline -= 1
                c.declined.append((self.segment, stop_at))
                declined.add(stop_at)
                stop, stop_at = dict(requested=cycle, state="declined", cycle=cycle), None
            for p, n in self.ranks.items():
                self.write(self.seg_dir / f"{p}.status.json",
                           dict(peer=p, segment=self.segment, timestep=cycle * EVERY, wall=time.time(), every=EVERY,
                                run_total_steps=(c.total - start) * EVERY, run_done_steps=(cycle - start) * EVERY,
                                cycle=cycle, stop_at_cycle=stop_at, phases=phases[p], hosts={"node0": n},
                                finished=cycle >= c.total and stop_at != cycle and not c.tail_s, stop=stop,
                                **c.geometry()))
            if stop_at is not None and cycle > stop_at:
                c.overshoots.append((self.segment, stop_at, cycle))
                return 1
            hang = c.hang.get(self.segment)
            if isinstance(hang, int) and cycle >= hang:
                return self.stall()
            death = c.die.get(self.segment)
            count = c.die_ranks.get(self.ranks.get("md"))
            if count is not None and cycle - start >= count[0]:
                death = (cycle,) + tuple(count[1:])
            if death and isinstance(death[0], int) and cycle >= death[0]:
                _, code, text = death
                if self.out is not None and text:
                    self.out.write(text + "\n")
                    self.out.flush()
                return code
            if stop_at is not None and cycle == stop_at:
                return self.checkpoint(cycle)
            if cycle >= c.total:
                return self.tail(cycle, phases) if c.tail_s else c.teardown.get(self.segment, 0)

    def tail(self, cycle, phases):
        """The uncoupled run after the coupled one; statuses only when launched with uncoupled chunks."""
        c = self.cluster
        end = time.time() + c.tail_s
        done = 0
        chunked = len(self.chunks) == len(self.ranks)
        while time.time() < end:
            if self.stopped:
                return -15
            if c.hang.get(self.segment) == "tail":
                return self.stall()
            if not chunked:
                time.sleep(0.005)
                continue
            time.sleep(c.tail_status_s)
            done += 1
            for p in self.ranks:
                self.write(self.seg_dir / f"{p}.status.json",
                           dict(peer=p, segment=self.segment, timestep=cycle * EVERY + done, wall=time.time(),
                                every=None, run_total_steps=10 ** 6, run_done_steps=done, cycle=cycle,
                                phases=phases[p], hosts={"node0": self.ranks[p]}, **c.geometry()))
        for p in self.ranks:
            self.write(self.seg_dir / f"{p}.status.json",
                       dict(peer=p, segment=self.segment, timestep=cycle * EVERY, wall=time.time(), every=None,
                            cycle=cycle, finished=True, phases=phases[p], hosts={"node0": self.ranks[p]}))
        return c.teardown.get(self.segment, 0)

    def checkpoint(self, cycle):
        c = self.cluster
        stamp = time.time()
        recs = {}
        for p in self.ranks:
            restart = self.seg_dir / f"{p}.restart"
            restart.write_text("")
            recs[p] = dict(peer=p, restart=str(restart), timestep=cycle * EVERY, steps_total=cycle * EVERY,
                           cycle=cycle, segment=self.segment,
                           manifest=dict(cycle=cycle, last_exchange_cycle=cycle, exchanges=cycle,
                                         coupling_period=1.0, shared_time=float(cycle)),
                           t_stop_reached=stamp, t_restart_written=stamp + c.restart_s)
            self.write(self.seg_dir / f"{p}.checkpoint.json", recs[p])
        time.sleep(c.restart_s + c.exit_s)
        for p in self.ranks:
            self.write(self.seg_dir / f"{p}.checkpoint.json", dict(recs[p], t_exit=time.time()))
        return c.teardown.get(self.segment, 0)


class StubPool:
    """A SLURM pool whose satellite grants `gain` slots after `delay_s`; records when it was asked.

    `on_acquired`, when set, is called after each acquisition returns (the
    tests read the drivers' cycle there).
    """

    partition, flavor = "work", "openmpi"

    def __init__(self, held, idle, gain, delay_s=0.0, on_acquired=None):
        self.held, self.idle, self.gain, self.satellites = held, idle, gain, []
        self.delay_s, self.on_acquired = delay_s, on_acquired
        self.acquired_at, self.blacklisted = [], []

    def held_slots(self):
        return self.held

    def reachable_slots(self):
        return self.held + self.idle

    def acquire(self, slots, wait_s=None, stop=None, need_s=None):
        self.acquired_at.append(time.time())
        time.sleep(self.delay_s)
        if self.gain:
            self.held += self.gain
            self.idle -= self.gain
            self.satellites.append(dict(job=f"s{len(self.satellites)}", hosts=[("c01", self.gain)]))
        if self.on_acquired:
            self.on_acquired()
        return self.gain

    def launch(self, run_dir, segment, reserve=0):
        self.reserves = getattr(self, "reserves", []) + [reserve]
        return (["--hostfile", f"{run_dir}/hosts.seg{segment:02d}"], {}) if self.satellites else ([], None)

    def launch_hosts(self, reserve=0):
        base = self.held - sum(n for s in self.satellites for _, n in s["hosts"])
        return [("g01", base - reserve)] + [h for s in self.satellites for h in s["hosts"]]

    def release(self, keep):
        freed = 0
        while self.satellites and self.held - sum(n for _, n in self.satellites[-1]["hosts"]) >= keep:
            size = sum(n for _, n in self.satellites.pop()["hosts"])
            self.held -= size
            freed += size
        return freed

    def satellite_hosts(self):
        return [h for s in self.satellites for h, _ in s["hosts"]]

    def blacklist(self, host):
        self.blacklisted.append(host)
        for s in self.satellites:
            if host in (h for h, _ in s["hosts"]):
                self.satellites.remove(s)
                size = sum(n for _, n in s["hosts"])
                self.held -= size
                return size
        return 0

    def close(self):
        pass


class FakeJobEnd:
    """allocation.JobEnd stand-in: a fixed end in epoch seconds (None: no time limit)."""

    source = "fake squeue"

    def __init__(self, end):
        self.value = end

    def end(self):
        return self.value


class FakeController:
    """Contract G1 stand-in: policy(call) returns the result fields to override; every call is kept.

    The default result is a stationary, unconverged hold with an empty
    record (a policy may return one). With strict (the contract), a choice
    outside the candidates offered is replaced by the count running;
    strict=False lets a test hand the manager a stray pick.
    Each call also records `windows`, the CPU peer's monitor lines at that
    moment.
    """

    def __init__(self, policy=None, strict=True):
        self.policy = policy or (lambda call: {})
        self.strict = strict
        self.calls = []
        self.rejected, self.banned = [], set()

    def reject(self, segment_dir, current_ranks, rejected, segment_index=0, planned_ranks=None,
               remaining_cycles=None, held_ceiling=None):
        """Controller.reject: the count is banned exactly (strict mode then never returns it)."""
        self.rejected.append(dict(segment_dir=str(segment_dir), current_ranks=current_ranks, rejected=rejected,
                                  segment_index=segment_index))
        self.banned.add(rejected)
        return dict(choice=current_ranks, action="revert", reason="rejected", stationary=False,
                    converged=False, cpu_bound=False, predicted_ms=None, needs_slots=0, record={})

    def consult(self, segment_dir, current_ranks, applied_ranks, remaining_cycles, held_ceiling,
                reachable_ceiling, candidates=None, transition_cost_s=None, transition_cost_source="prior",
                segment_index=0, geometry=None, node_slots=None, new_nodes=None, launch_path=None,
                acquisition_s=None, grid_counts=None):
        call = dict(segment_dir=segment_dir, current_ranks=current_ranks, applied_ranks=applied_ranks,
                    remaining_cycles=remaining_cycles, held_ceiling=held_ceiling,
                    reachable_ceiling=reachable_ceiling, candidates=candidates,
                    transition_cost_s=transition_cost_s, transition_cost_source=transition_cost_source,
                    segment_index=segment_index, geometry=geometry, node_slots=node_slots,
                    new_nodes=new_nodes, launch_path=launch_path, acquisition_s=acquisition_s,
                    grid_counts=grid_counts)
        path = pathlib.Path(segment_dir) / "md_monitor.jsonl"
        call["windows"] = len(path.read_text().splitlines()) if path.exists() else 0
        self.calls.append(call)
        out = dict(choice=current_ranks, action="hold", reason="hold", stationary=True, converged=False,
                   cpu_bound=False, predicted_ms=None)
        out.update(self.policy(call))
        if self.strict and ((candidates is not None and out["choice"] not in candidates)
                            or out["choice"] in self.banned):
            out["choice"] = current_ranks
        out.update(needs_slots=max(0, out["choice"] - held_ceiling), record=dict(out.get("record") or {}))
        return out


class FakeGrid:
    """grid.py stand-in: counts accepted by `good` are the candidates; fixed procmap and ghost ratio."""

    def __init__(self, good=lambda n: n % 2 == 0):
        self.good = good
        self.calls = []

    def candidates(self, max_ranks, box_lengths, cutoff, pinned=(None, None, None), node_slots=None, min_ranks=1,
                   held_ranks=None, periodic=None, dimension=3):
        self.calls.append(dict(max_ranks=max_ranks, box_lengths=tuple(box_lengths), cutoff=cutoff,
                               pinned=tuple(pinned), node_slots=node_slots, min_ranks=min_ranks,
                               held_ranks=held_ranks, periodic=periodic, dimension=dimension))
        return [n for n in range(min_ranks, max_ranks + 1) if self.good(n)] or [min_ranks]

    @staticmethod
    def snap(n, candidates, direction="down"):
        below = [c for c in candidates if c <= n]
        return max(below) if below else min(candidates)

    @staticmethod
    def procmap(n, box_lengths, pinned=(None, None, None), dimension=3):
        return (1, n, 1)

    @staticmethod
    def ghost_ratio(n, box_lengths, cutoff, pinned=(None, None, None), periodic=None, dimension=3):
        return float(n)


def make_manager(tmp, cluster, slots=NODE, pool=None, cores=(), **kwargs):
    """A Manager on the fakes; cores stands in for allocation.allowed_cores() (none: not pinned)."""
    kwargs.setdefault("controller", FakeController())
    with mock.patch.object(allocation, "detect", return_value=dict(slots)), \
            mock.patch.object(elastic, "pool", return_value=pool), \
            mock.patch.object(allocation, "allowed_cores", return_value=[list(c) for c in cores]), \
            contextlib.redirect_stdout(io.StringIO()):
        m = mgr.Manager(kwargs.pop("peers", None) or peers(), tmp, **kwargs)
    m.start_mpirun = cluster.popen
    return m


def log_text(tmp):
    return (pathlib.Path(tmp) / "manager.log").read_text()


def run_quietly(m):
    with mock.patch.object(mgr, "POLL_S", 0.005), mock.patch.object(mgr, "WINDOW_TARGET_S", 0.02), \
            contextlib.redirect_stdout(io.StringIO()):
        return m.run()


def records(tmp):
    return mgr.read_jsonl(pathlib.Path(tmp) / "segments.jsonl")


# ----------------------------------------------------------------------------- pure functions

class PlanStopTests(unittest.TestCase):
    def test_stop_is_two_windows_and_one_cycle_past_the_fresh_cycle(self):
        stop, margin, why = mgr.plan_stop(fresh_cycle=100, window=20, latency_s=0.0, cycle_s=0.05)
        self.assertEqual((stop, margin, why), (100 + 40 + 1, 1, ""))

    def test_margin_covers_the_time_since_the_fresh_read(self):
        stop, margin, _ = mgr.plan_stop(fresh_cycle=100, window=20, latency_s=0.12, cycle_s=0.05)
        self.assertEqual((stop, margin), (100 + 40 + 4, 4))   # ceil(2.4) + 1

    def test_consult_latency_is_not_added_again(self):
        # the status read before the consult showed cycle 100; the controller and a
        # satellite acquisition then took 3 s = 60 cycles = 3 windows of 20
        pre, window, cycle_s, latency = 100, 20, 0.05, 3.0
        fresh = pre + int(latency / cycle_s)                # the drivers kept running: 160
        self.assertLessEqual(pre + 2 * window, fresh)      # a stop placed from `pre` would lie behind them
        stop, margin, _ = mgr.plan_stop(fresh, window, 0.0, cycle_s)
        self.assertEqual((stop, margin), (160 + 40 + 1, 1))

    def test_no_driver_reads_the_control_file_past_the_stop(self):
        # Drivers end chunks of `window` cycles at offset o, read the control file at
        # each chunk end and write their status status_gap cycles later. The manager
        # reads the status at position p and writes the control file gap cycles later.
        cycle_s = 0.01
        for window in (1, 5, 10, 20):
            for offset in range(window):
                for status_gap in (0.0, 0.4, 0.9):
                    for gap in (0.0, 0.3, 2.7, 25.0):
                        for tenth in range(0, 10 * (offset + 4 * window)):
                            p = offset + tenth / 10.0
                            ends = range(offset, int(p + gap) + 3 * window + 2, window)
                            seen = [e for e in ends if e + status_gap <= p]
                            if not seen:
                                continue
                            stop, _, _ = mgr.plan_stop(max(seen), window, gap * cycle_s, cycle_s)
                            first_read = min(e for e in ends if e >= p + gap)
                            self.assertLess(first_read, stop, (window, offset, status_gap, gap, p))

    def test_stop_beyond_the_run_in_progress_is_refused(self):
        stop, _, why = mgr.plan_stop(fresh_cycle=100, window=20, latency_s=1.0, cycle_s=0.05, horizon=50)
        self.assertIsNone(stop)
        self.assertIn("50 exchanges left", why)
        stop, _, _ = mgr.plan_stop(fresh_cycle=100, window=20, latency_s=0.0, cycle_s=0.05, horizon=41)
        self.assertEqual(stop, 141)                        # the tight stop fits the last 41 exchanges

    def test_without_a_cycle_time_the_margin_is_one_more_window(self):
        stop, margin, _ = mgr.plan_stop(fresh_cycle=10, window=20, latency_s=5.0, cycle_s=None)
        self.assertEqual((stop, margin), (10 + 40 + 21, 21))

    def test_latest_cycle_time_takes_the_faster_peer(self):
        rows = {"md": [dict(cycle_ms_mean=40.0), dict(cycle_ms_mean=30.0)], "dpd": [dict(cycle_ms_mean=31.0)]}
        self.assertAlmostEqual(mgr.latest_cycle_s(rows), 0.030)
        self.assertIsNone(mgr.latest_cycle_s({"md": [], "dpd": []}))


class TransitionEventTests(unittest.TestCase):
    def setUp(self):
        self.checkpoints = {"md": dict(t_stop_reached=100.0, t_restart_written=100.4, t_exit=100.6),
                            "dpd": dict(t_stop_reached=100.1, t_restart_written=100.2, t_exit=100.7)}
        self.statuses = {
            "md": dict(phases=dict(t_start=101.0, t_imports=102.0, t_lammps_open=102.5, t_replay_done=103.0,
                                   t_first_exchange=104.0), hosts={"g01": 63, "c01": 64}),
            "dpd": dict(phases=dict(t_start=101.0, t_imports=102.0, t_lammps_open=102.4, t_replay_done=102.9,
                                    t_first_exchange=104.2), hosts={"g01": 1})}

    def test_cost_runs_from_first_stop_to_last_first_exchange_less_compute(self):
        ev = mgr.transition_event(3, self.checkpoints, self.statuses, dict(cycles=10, cycle_ms_mean=50.0), "batch")
        self.assertEqual((ev["event"], ev["segment"], ev["nodes"], ev["launch_path"]), ("transition", 3, 2, "batch"))
        self.assertAlmostEqual(ev["stop_to_first_exchange_s"], 4.2)
        self.assertAlmostEqual(ev["first_chunk_compute_s"], 0.5)
        self.assertAlmostEqual(ev["cost_s"], 3.7)
        self.assertEqual(ev["phases"]["md"]["t_imports"], 102.0)
        self.assertEqual(ev["phases"]["dpd"]["t_exit"], 100.7)

    def test_cost_is_clamped_at_zero(self):
        ev = mgr.transition_event(1, self.checkpoints, self.statuses, dict(cycles=100, cycle_ms_mean=50.0), "local")
        self.assertEqual(ev["cost_s"], 0.0)

    def test_not_measurable_until_both_peers_exchanged(self):
        self.statuses["dpd"]["phases"]["t_first_exchange"] = None
        self.assertIsNone(mgr.transition_event(1, self.checkpoints, self.statuses, dict(cycles=1, cycle_ms_mean=1.0),
                                               "local"))
        self.statuses["dpd"] = None
        self.assertIsNone(mgr.transition_event(1, self.checkpoints, self.statuses, dict(cycles=1, cycle_ms_mean=1.0),
                                               "local"))

    def test_short_first_chunk_bounds_the_subtracted_compute(self):
        # the stop left 3 exchanges of its run: the first chunk held 3, the first window 10
        ev = mgr.transition_event(2, self.checkpoints, self.statuses, dict(cycles=10, cycle_ms_mean=50.0),
                                  "local", chunk_cycles=3)
        self.assertEqual(ev["first_chunk_cycles"], 3)
        self.assertAlmostEqual(ev["first_chunk_compute_s"], 0.15)
        self.assertAlmostEqual(ev["cost_s"], 4.2 - 0.15)
        ev = mgr.transition_event(2, self.checkpoints, self.statuses, dict(cycles=10, cycle_ms_mean=50.0),
                                  "local", chunk_cycles=None)
        self.assertEqual(ev["first_chunk_cycles"], 10)

    def test_resumed_chunk_from_the_status_at_the_stop(self):
        status = dict(every=10, run_total_steps=1000, run_done_steps=970)
        self.assertEqual(mgr.resumed_chunk_cycles(status, window=20), 3)
        self.assertEqual(mgr.resumed_chunk_cycles(dict(status, run_done_steps=100), window=20), 20)
        self.assertIsNone(mgr.resumed_chunk_cycles(dict(status, run_done_steps=1000), window=20))  # next run
        self.assertIsNone(mgr.resumed_chunk_cycles(dict(status, run_done_steps=995), window=20))   # no exchange
        self.assertIsNone(mgr.resumed_chunk_cycles(None, window=20))
        self.assertIsNone(mgr.resumed_chunk_cycles(dict(every=None, run_total_steps=1, run_done_steps=0), 20))

    def test_manager_subtracts_only_the_short_first_chunk(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), window=20)
            m.say = lambda msg: None
            m.seg_dir(0).mkdir()
            for name in ("md", "dpd"):
                # at the stop, 30 steps = 3 exchanges were left in the run in progress
                (m.seg_dir(0) / f"{name}.status.json").write_text(json.dumps(
                    dict(every=10, run_total_steps=1000, run_done_steps=970, cycle=97)))
                (m.seg_dir(0) / f"{name}.checkpoint.json").write_text(json.dumps(self.checkpoints[name]))
            rows = {"md": [dict(cycles=20, cycle_ms_mean=100.0)], "dpd": [dict(cycles=20, cycle_ms_mean=100.0)]}
            self.assertTrue(m.measure_transition(1, 0, self.statuses, rows, "local", None))
            ev = [r for r in records(tmp) if r.get("event") == "transition"][0]
            self.assertEqual(ev["first_chunk_cycles"], 3)
            self.assertAlmostEqual(ev["cost_s"], 4.2 - 0.3)          # not 4.2 - 2.0, clamped to 2.2
            self.assertEqual(m.resumed_first_chunk(0, self.statuses), 3)
            m.log.close()
            m.records.close()

    def test_loop_window_reads_the_first_run_that_held_an_exchange(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = pathlib.Path(tmp) / "md.log"
            log.write_text("Loop time of 0.01 on 2 procs for 0 steps with 16000 atoms\n"
                           "Loop time of 0.02 on 2 procs for 5 steps with 16000 atoms\n"
                           "Loop time of 0.45 on 2 procs for 100 steps with 16000 atoms\n"
                           "Loop time of 9.0 on 2 procs for 300 steps with 16000 atoms\n")
            win = mgr.loop_window(log, every=10)
            self.assertEqual(win["cycles"], 10)
            self.assertAlmostEqual(win["cycle_ms_mean"], 45.0)
            self.assertIsNone(mgr.loop_window(log, every=None))
            self.assertIsNone(mgr.loop_window(pathlib.Path(tmp) / "absent.log", every=10))

    def test_short_final_segment_is_measured_from_the_loop_time(self):
        # a resumed segment of 10 exchanges with a 30-cycle window writes no telemetry window
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), window=30)
            m.say = lambda msg: None
            for seg in (0, 1):
                m.seg_dir(seg).mkdir()
            for name in ("md", "dpd"):
                (m.seg_dir(0) / f"{name}.status.json").write_text(json.dumps(
                    dict(every=10, run_total_steps=200, run_done_steps=100, cycle=10)))
                (m.seg_dir(0) / f"{name}.checkpoint.json").write_text(json.dumps(self.checkpoints[name]))
                self.statuses[name]["every"] = 10
            (m.seg_dir(1) / "md.log").write_text("Loop time of 0.45 on 2 procs for 100 steps with 16000 atoms\n")
            rows = {"md": [], "dpd": []}
            self.assertFalse(m.measure_transition(1, 0, self.statuses, rows, "local", None))
            self.assertEqual([r for r in records(tmp) if r.get("event") == "transition"], [])
            self.assertTrue(m.measure_transition(1, 0, self.statuses, rows, "local", None, final=True))
            ev = [r for r in records(tmp) if r.get("event") == "transition"][0]
            self.assertEqual((ev["first_chunk_basis"], ev["first_chunk_cycles"]), ("loop-time", 10))
            self.assertAlmostEqual(ev["first_chunk_compute_s"], 0.45)
            self.assertAlmostEqual(ev["cost_s"], 4.2 - 0.45)
            self.assertEqual((m.transition_cost_s, m.transition_cost_source), (ev["cost_s"], "measured"))
            m.log.close()
            m.records.close()

    def test_controller_gets_the_measured_cost_and_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeController()
            m = make_manager(tmp, FakeCluster(), controller=fake)
            with mock.patch.object(mgr.subprocess, "run", side_effect=AssertionError("no subprocess")):
                m.consult_controller(0, 100)
                m.transition_cost_s, m.transition_cost_source = 1.234, "measured"
                m.consult_controller(3, -5)
            first, second = fake.calls
            self.assertEqual((first["transition_cost_s"], first["transition_cost_source"]), (None, "prior"))
            self.assertEqual((first["held_ceiling"], first["reachable_ceiling"]), (m.held_ceiling(), 8))
            self.assertEqual((first["current_ranks"], first["applied_ranks"], first["remaining_cycles"]), (4, 4, 100))
            self.assertEqual((first["segment_dir"], first["segment_index"]), (m.seg_dir(0), 0))
            self.assertEqual((second["transition_cost_s"], second["transition_cost_source"]), (1.234, "measured"))
            self.assertEqual((second["segment_index"], second["remaining_cycles"]), (3, 0))
            m.log.close()
            m.records.close()

    def test_basis_is_the_first_window_with_the_smaller_cycle_time(self):
        # md finished its setup 0.5 s before dpd and waited at the first exchange:
        # its first window of 10 exchanges holds that wait (150 ms instead of 100 ms)
        name, row = mgr.first_window_basis({"md": dict(cycles=10, cycle_ms_mean=150.0),
                                            "dpd": dict(cycles=10, cycle_ms_mean=100.0)})
        self.assertEqual((name, row["cycle_ms_mean"]), ("dpd", 100.0))
        self.assertEqual(mgr.first_window_basis({"md": None, "dpd": {}}), (None, None))
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), window=10)
            m.say = lambda msg: None
            m.seg_dir(0).mkdir()
            for name in ("md", "dpd"):
                (m.seg_dir(0) / f"{name}.checkpoint.json").write_text(json.dumps(self.checkpoints[name]))
            rows = {"md": [dict(cycles=10, cycle_ms_mean=150.0)], "dpd": [dict(cycles=10, cycle_ms_mean=100.0)]}
            self.assertTrue(m.measure_transition(1, 0, self.statuses, rows, "local", None))
            ev = [r for r in records(tmp) if r.get("event") == "transition"][0]
            self.assertEqual(ev["first_chunk_peer"], "dpd")
            self.assertAlmostEqual(ev["first_chunk_compute_s"], 1.0)     # not 1.5: the skew stays in the cost
            self.assertAlmostEqual(ev["cost_s"], 4.2 - 1.0)
            m.log.close()
            m.records.close()

    def test_manager_keeps_the_largest_cost_per_node_count_and_launch_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), window=10)
            m.say = lambda msg: None
            for seg in range(3):
                m.seg_dir(seg).mkdir()
                for name in ("md", "dpd"):
                    (m.seg_dir(seg) / f"{name}.checkpoint.json").write_text(json.dumps(self.checkpoints[name]))
            rows = {"md": [dict(cycles=10, cycle_ms_mean=50.0)], "dpd": [dict(cycles=10, cycle_ms_mean=50.0)]}
            # into seg01 over two nodes by ssh: 3.7 s
            self.assertTrue(m.measure_transition(1, 0, self.statuses, rows, "hostfile-ssh", None))
            self.assertEqual((m.transition_cost_s, m.transition_cost_source), (3.7, "measured"))
            # into seg02 on one node, locally: 4.2 - 0.5 - 3.0 = 0.7 s is passed on, not 3.7 s
            one_node = {name: dict(st, hosts={"g01": st["hosts"].get("g01", 1)}) for name, st in self.statuses.items()}
            for st in one_node.values():
                st["phases"] = dict(st["phases"], t_first_exchange=st["phases"]["t_first_exchange"] - 3.0)
            self.assertTrue(m.measure_transition(2, 1, one_node, rows, "local", None))
            self.assertAlmostEqual(m.transition_cost_s, 0.7)
            self.assertEqual(set(m.transition_costs), {(2, "hostfile-ssh"), (1, "local")})
            self.assertAlmostEqual(m.transition_costs[(2, "hostfile-ssh")], 3.7)
            m.log.close()
            m.records.close()


class HostSolverTests(unittest.TestCase):
    def test_segment_value_is_the_cycle_weighted_mean_of_the_steady_windows(self):
        def row(cycles, fast, slow):
            return dict(cycles=cycles, solver_by_host={
                "c01": dict(ranks=64, solver_ms_mean=fast, solver_ms_max=fast + 1.0, atoms=640000),
                "c02": dict(ranks=64, solver_ms_mean=slow, solver_ms_max=slow + 2.0, atoms=640000)})
        rows = [row(10, 99.0, 99.0),               # post-launch window, dropped
                row(10, 10.0, 12.0), row(30, 14.0, 20.0)]
        hosts = mgr.host_solver(rows)
        self.assertEqual(set(hosts), {"c01", "c02"})
        self.assertAlmostEqual(hosts["c01"]["solver_ms_mean"], 13.0)
        self.assertAlmostEqual(hosts["c02"]["solver_ms_mean"], 18.0)
        self.assertAlmostEqual(hosts["c02"]["solver_ms_max"], 20.0)
        self.assertEqual((hosts["c01"]["ranks"], hosts["c01"]["windows"]), (64, 2))

    def test_older_builds_and_bad_values_give_nothing(self):
        self.assertEqual(mgr.host_solver([dict(cycles=10, solver_ms_max=1.0)]), {})
        self.assertEqual(mgr.host_solver([]), {})
        bad = [dict(cycles=10, solver_by_host={"c01": dict(ranks=1, solver_ms_mean=None, solver_ms_max=1.0),
                                               "c02": "x"})]
        self.assertEqual(mgr.host_solver(bad), {})
        one = [dict(cycles=10, solver_by_host={"c01": dict(ranks=2, solver_ms_mean=3.0, solver_ms_max=4.0)})]
        self.assertAlmostEqual(mgr.host_solver(one)["c01"]["solver_ms_mean"], 3.0)   # a single window is kept

    def test_several_hosts_are_logged(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster())
            lines = []
            m.say = lines.append
            m.seg_dir(0).mkdir()
            for name, hosts in (("md", {"c01": 12.0, "c02": 15.0}), ("dpd", {"g01": 20.0})):
                with open(m.seg_dir(0) / f"{name}_monitor.jsonl", "w") as f:
                    for _ in range(2):
                        f.write(json.dumps(dict(cycles=10, solver_by_host={
                            h: dict(ranks=4, solver_ms_mean=v, solver_ms_max=v, atoms=10) for h, v in hosts.items()}))
                                + "\n")
            by_peer = m.host_solver_times(0)
            self.assertEqual(set(by_peer["md"]), {"c01", "c02"})
            self.assertEqual(len(lines), 1)
            self.assertIn("c02 15.00 ms mean", lines[0])
            m.log.close()
            m.records.close()


class WaitThreadTests(unittest.TestCase):
    def test_exit_is_stamped_when_the_process_ends(self):
        class Proc:
            def wait(self):
                time.sleep(0.05)
                return 3
        start = time.time()
        done, info = mgr.wait_in_thread(Proc())
        self.assertTrue(done.wait(2.0))
        self.assertEqual(info["code"], 3)
        self.assertGreaterEqual(info["wall"] - start, 0.05)


# ----------------------------------------------------------------------------- the segment loop

class ManagerLoopTests(unittest.TestCase):
    def test_slow_consult_places_the_stop_from_a_fresh_cycle(self):
        cluster = FakeCluster(total=600)
        with tempfile.TemporaryDirectory() as tmp:
            seen = {}

            def policy(call):
                if call["current_ranks"] == 6:
                    return dict(reason="balanced")
                if call["candidates"] == [4]:
                    return {}                         # watching before the null relaunch
                seen["before"] = m.current_cycle(m.statuses(call["segment_index"]))
                time.sleep(0.2)                       # 100 cycles of 2 ms: ten windows of 10
                seen["after"] = m.current_cycle(m.statuses(call["segment_index"]))
                return dict(choice=6, action="grow", reason="grow")
            m = make_manager(tmp, cluster, window=10, controller=FakeController(policy))
            m.verify_null_relaunch = lambda previous, current: True
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual(cluster.overshoots, [])
            self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [4, 4, 6])
            self.assertLessEqual(seen["before"] + 2 * 10, seen["after"])   # the old stop would have overshot
            segs = [r for r in records(tmp) if "event" not in r]
            self.assertTrue(segs[0]["null_relaunch"])
            self.assertGreater(segs[1]["stop_at_cycle"], seen["after"] + 2 * 10)
            self.assertTrue(segs[2]["finished"])

    def test_first_window_before_first_status_and_measured_transition(self):
        cluster = FakeCluster(total=120, status_gap_s=0.05, startup_s=0.08, restart_s=0.04, exit_s=0.04)
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, cluster, window=10, boundaries=[40])
            self.assertEqual(run_quietly(m), 0)
            recs = records(tmp)
            segs = [r for r in recs if "event" not in r]
            self.assertEqual([s["segment"] for s in segs], [0, 1])
            self.assertEqual(segs[0]["hosts"], {"md": {"node0": 4}, "dpd": {"node0": 1}})
            self.assertEqual((segs[0]["nodes"], segs[0]["launch_path"]), (1, "local"))
            self.assertEqual(set(segs[0]["solver_by_host"]), {"md", "dpd"})
            self.assertEqual(segs[0]["solver_by_host"]["md"]["node0"]["ranks"], 4)
            self.assertAlmostEqual(segs[0]["solver_by_host"]["md"]["node0"]["solver_ms_mean"], 1.6)
            transitions = [r for r in recs if r.get("event") == "transition"]
            self.assertEqual(len(transitions), 1)
            ev = transitions[0]
            self.assertEqual((ev["segment"], ev["nodes"], ev["launch_path"]), (1, 1, "local"))
            # checkpoint write + exit + driver startup of the fake, plus the manager's relaunch
            self.assertGreaterEqual(ev["cost_s"], 0.04 + 0.04 + 0.08 - 0.01)
            self.assertLess(ev["cost_s"], 1.0)
            self.assertAlmostEqual(ev["cost_s"], ev["stop_to_first_exchange_s"] - ev["first_chunk_compute_s"], 3)
            self.assertLessEqual(ev["t_mpirun_exit"], ev["t_launch"])
            self.assertEqual(set(ev["phases"]["md"]),
                             set(mgr.STATUS_PHASES) | set(mgr.CHECKPOINT_PHASES))
            self.assertEqual((m.transition_cost_source, m.transition_cost_s), ("measured", ev["cost_s"]))

    def test_fixed_schedule_acquires_slots_while_the_segment_runs(self):
        cluster = FakeCluster(total=100)
        pool = StubPool(held=8, idle=64, gain=64)
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, cluster, slots=SLURM_NODE, pool=pool, peers=peers(7, 1), window=10,
                             boundaries=[40], ranks_at={40: 40})
            self.assertIs(m.pool, pool)
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [7, 40])
            self.assertEqual(cluster.launches[1]["opts"][0], "--hostfile")
            segs = [r for r in records(tmp) if "event" not in r]
            self.assertEqual(len(pool.acquired_at), 1)
            self.assertTrue(segs[0]["t_launch"] < pool.acquired_at[0] < segs[0]["t_mpirun_exit"])
            grows = [r for r in records(tmp) if r.get("event") == "grow"]
            self.assertEqual((grows[0]["wanted"], grows[0]["held_ranks"]), (40, 71))
            self.assertEqual(segs[1]["launch_path"], "hostfile-ssh")

    def test_short_grant_lowers_the_scheduled_count_to_the_slots_held(self):
        cluster = FakeCluster(total=100)
        pool = StubPool(held=8, idle=16, gain=16)
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, cluster, slots=SLURM_NODE, pool=pool, peers=peers(7, 1), window=10,
                             boundaries=[40], ranks_at={40: 40})
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [7, 23])
            log = (pathlib.Path(tmp) / "manager.log").read_text()
            self.assertIn("slots held place 23; that boundary uses 23", log)

    def test_scheduled_stop_inside_the_first_chunk_of_a_resumed_segment(self):
        # the E1 shape with close boundaries: seg01 resumes at 10 with a derived window
        # of 40 cycles and must stop at 20, inside its first chunk
        cluster = FakeCluster(total=200, cycle_s=0.0005)
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, cluster, window=5, boundaries=[10, 20], ranks_at={10: 2, 20: 5})
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual(cluster.overshoots, [])
            self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [4, 2, 5])
            segs = [r for r in records(tmp) if "event" not in r]
            self.assertEqual([s["stop_at_cycle"] for s in segs], [10, 20, None])
            self.assertEqual(segs[1]["window"], 40)
            self.assertTrue(segs[2]["finished"])

    def test_schedule_must_increase(self):
        for boundaries, ranks_at in (([20, 10], {}), ([10, 10], {}), ([0], {}), ([10], {20: 2})):
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit):
                make_manager(tmp, FakeCluster(), boundaries=boundaries, ranks_at=ranks_at)


class ClosedLoopGrowthTests(unittest.TestCase):
    """Controller pick above the slots held: acquisition blocks the manager, the drivers run on."""

    WINDOW = 10

    def run_growth(self, gain, delay_s, total=600, pick=40):
        cluster = FakeCluster(total=total)
        pool = StubPool(held=8, idle=64, gain=gain, delay_s=delay_s)
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        consults = []

        def policy(call):
            if call["candidates"] == [call["current_ranks"]]:
                return {}                             # before the null relaunch
            consults.append((call["segment_index"], call["reachable_ceiling"]))
            if call["current_ranks"] < pick:
                # the pick, or the largest count offered when the candidates stop below it
                return dict(choice=min(pick, max(call["candidates"] or [pick])), action="grow", reason="grow")
            return dict(reason="balanced")
        fake = FakeController(policy)
        m = make_manager(tmp, cluster, slots=SLURM_NODE, pool=pool, peers=peers(7, 1), window=self.WINDOW,
                         controller=fake)
        m.verify_null_relaunch = lambda previous, current: True
        after = []
        pool.on_acquired = lambda: after.append(m.current_cycle(m.statuses(len(cluster.launches) - 1)))
        self.assertEqual(run_quietly(m), 0)
        self.assertEqual(cluster.overshoots, [])
        self.fake = fake
        return m, cluster, pool, tmp, after, consults

    def test_slow_acquisition_relaunches_at_the_pick_over_a_hostfile(self):
        # acquisition takes 0.3 s = 150 cycles of 2 ms = 15 windows of 10
        m, cluster, pool, tmp, after, consults = self.run_growth(gain=64, delay_s=0.3)
        self.assertEqual(consults[0], (1, 7 + 64))                # the controller was offered the idle node
        self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [7, 7, 40])
        self.assertEqual(cluster.launches[2]["opts"][0], "--hostfile")
        self.assertEqual(len(pool.acquired_at), 1)
        grows = [r for r in records(tmp) if r.get("event") == "grow"]
        self.assertEqual((grows[0]["wanted"], grows[0]["gained_slots"], grows[0]["held_ranks"]), (40, 64, 71))
        segs = [r for r in records(tmp) if "event" not in r]
        self.assertEqual([s["launch_path"] for s in segs], ["batch", "batch", "hostfile-ssh"])
        stop = segs[1]["stop_at_cycle"]
        # placed past where the drivers were once the satellite started ...
        self.assertGreater(stop, after[0] + 2 * self.WINDOW)
        # ... without adding the 150 cycles of acquisition on top of that position
        self.assertLess(stop, after[0] + 2 * self.WINDOW + 100)
        self.assertTrue(segs[2]["finished"])

    def test_partial_grant_relaunches_at_the_slots_held(self):
        m, cluster, pool, tmp, after, consults = self.run_growth(gain=16, delay_s=0.05, total=400)
        self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches][:3], [7, 7, 23])
        self.assertIn("the pool gave 23 of 40 ranks", (pathlib.Path(tmp) / "manager.log").read_text())
        # the segment launched at the partial grant is consulted with the count applied
        seg2 = [c for c in self.fake.calls if c["segment_index"] == 2]
        self.assertTrue(seg2)
        self.assertEqual({(c["current_ranks"], c["applied_ranks"]) for c in seg2}, {(23, 23)})

    def test_empty_grant_holds(self):
        m, cluster, pool, tmp, after, consults = self.run_growth(gain=0, delay_s=0.05, total=200)
        self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [7, 7])
        self.assertGreaterEqual(len(pool.acquired_at), 1)
        log = (pathlib.Path(tmp) / "manager.log").read_text()
        self.assertIn("the pool gave 7 of 40 ranks)", log)
        self.assertIn("hold (grow; the pool gave 7 of 40 ranks)", log)
        segs = [r for r in records(tmp) if "event" not in r]
        self.assertTrue(segs[-1]["finished"])
        self.assertIsNone(segs[-1]["stop_at_cycle"])


class ControllerWiringTests(unittest.TestCase):
    """The manager's keyword call matches controller.Controller.consult (contract G1)."""

    def test_real_controller_is_created_in_process_and_answers(self):
        try:
            from mscouple.controller import Controller
        except ImportError:
            self.skipTest("controller.Controller not available")
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), controller=None)
            lines = []
            m.say = lines.append
            m.seg_dir(0).mkdir()
            with mock.patch.object(mgr.subprocess, "run", side_effect=AssertionError("no subprocess")):
                result = m.consult_controller(0, 100, candidates=[4])
            self.assertEqual([line for line in lines if line.startswith("controller failed")], [])
            params = inspect.signature(Controller.consult).parameters
            if all(k in params for k in mgr.CONSULT_EXTRAS):
                self.assertEqual(lines, [])                        # P1.1's keywords are taken
            self.assertEqual((result["choice"], result["action"]), (4, "hold"))
            self.assertFalse(result["stationary"])
            self.assertTrue((pathlib.Path(tmp) / "decisions.jsonl").exists())
            m.log.close()
            m.records.close()


class MonitorTailTests(unittest.TestCase):
    def row(self, k, cycle_ms=2.0, solver=1.5, mui=0.1, hosts=True):
        r = dict(window=k, cycles=10, cycle_ms_mean=cycle_ms, solver_ms_max=solver, mui_work_ms_max=mui)
        if hosts:
            r["solver_by_host"] = {"c01": dict(ranks=4, solver_ms_mean=solver - 0.2, solver_ms_max=solver, atoms=9)}
        return r

    def test_reads_only_complete_new_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "md_monitor.jsonl"
            tail = mgr.MonitorTail(path)
            self.assertEqual((tail.poll(), tail.count, tail.edges()), (0, 0, []))      # no file yet
            line0, line1 = json.dumps(self.row(0)) + "\n", json.dumps(self.row(1, cycle_ms=3.0)) + "\n"
            path.write_text(line0 + line1[:15])                                       # second line half written
            self.assertEqual((tail.poll(), tail.count, tail.offset), (1, 1, len(line0)))
            self.assertEqual(tail.edges(), [tail.first])
            with open(path, "a") as f:
                f.write(line1[15:] + "not json\n")
            self.assertEqual((tail.poll(), tail.count), (1, 2))                        # the damaged line is skipped
            self.assertEqual([r["window"] for r in tail.edges()], [0, 1])
            self.assertEqual(tail.poll(), 0)
            self.assertEqual(tail.offset, path.stat().st_size)

    def test_running_sums_match_the_whole_file_readers(self):
        rows = [self.row(0, cycle_ms=9.0, solver=8.0), self.row(1, hosts=False), self.row(2, solver=1.0),
                self.row(3, cycle_ms=4.0, solver=3.0, mui=0.5)]
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "md_monitor.jsonl"
            tail = mgr.MonitorTail(path)
            for r in rows:
                with open(path, "a") as f:
                    f.write(json.dumps(r) + "\n")
                tail.poll()
            self.assertEqual(tail.hosts.result(), mgr.host_solver(rows))
            steady = rows[1:]                                                         # summarize drops the first
            self.assertAlmostEqual(tail.cycle_sum, sum(r["cycle_ms_mean"] * r["cycles"] for r in steady))
            self.assertAlmostEqual(tail.busy_sum, sum((r["solver_ms_max"] + r["mui_work_ms_max"]) * r["cycles"]
                                                      for r in steady))
            self.assertEqual((tail.first["window"], tail.last["window"], tail.count), (0, 3, 4))

    def test_manager_windows_follow_the_segment(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster())
            for seg, counts in ((0, (3, 2)), (1, (1, 1))):
                m.seg_dir(seg).mkdir()
                for name, count in zip(("md", "dpd"), counts):
                    with open(m.seg_dir(seg) / f"{name}_monitor.jsonl", "w") as f:
                        f.writelines(json.dumps(self.row(k)) + "\n" for k in range(count))
            self.assertEqual(m.windows(0), 2)
            self.assertEqual(m.windows(1), 1)
            self.assertEqual(m.tails["md"].path.parent.name, "seg01")
            m.log.close()
            m.records.close()


class StationaryNullRelaunchTests(unittest.TestCase):
    def test_null_relaunch_waits_for_the_first_stationary_report(self):
        cluster = FakeCluster(total=300)
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeController(lambda call: dict(stationary=call["windows"] >= 6))
            m = make_manager(tmp, cluster, window=10, controller=fake)
            m.verify_null_relaunch = lambda previous, current: True
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [4, 4])
            seg0 = [c for c in fake.calls if c["segment_index"] == 0]
            self.assertEqual({tuple(c["candidates"]) for c in seg0}, {(4,)})   # the controller only watches
            self.assertGreaterEqual(min(c["windows"] for c in seg0), mgr.FIRST_CONSULT_WINDOW)
            segs = [r for r in records(tmp) if "event" not in r]
            self.assertTrue(segs[0]["null_relaunch"])
            self.assertGreater(segs[0]["stop_at_cycle"], 60 + 2 * 10)          # not at a fixed window 3
            self.assertIn("telemetry not yet stationary; the null relaunch waits", log_text(tmp))
            seg1 = [c for c in fake.calls if c["segment_index"] == 1]
            self.assertTrue(seg1)
            self.assertTrue(all(c["candidates"] is None for c in seg1))       # no box reported: any count

    def test_never_stationary_means_no_relaunch(self):
        cluster = FakeCluster(total=150)
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, cluster, window=10, controller=FakeController(lambda call: dict(stationary=False)))
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual(len(cluster.launches), 1)


class ConsultBackoffTests(unittest.TestCase):
    def test_consults_back_off_after_convergence_and_rearm_on_drift(self):
        cluster = FakeCluster(total=1400, cycle_s=0.001)
        with tempfile.TemporaryDirectory() as tmp:
            state = {"seg1": 0}

            def policy(call):
                if call["segment_index"] == 0:
                    return {}
                state["seg1"] += 1
                drift = state["seg1"] == 5                   # the fifth consult sees a regime change
                return dict(converged=not drift, stationary=not drift, reason="drift" if drift else "converged")
            fake = FakeController(policy)
            m = make_manager(tmp, cluster, window=10, controller=fake)
            m.verify_null_relaunch = lambda previous, current: True
            with mock.patch.object(mgr, "WINDOW_TARGET_S", 0.01):
                self.assertEqual(run_quietly(m), 0)
            windows = [c["windows"] for c in fake.calls if c["segment_index"] == 1]
            gaps = [b - a for a, b in zip(windows, windows[1:])]
            # converged: 2, 4, 8, 16 windows apart; the drift report re-arms consults at every window
            self.assertEqual([g >= need for g, need in zip(gaps[:4], (2, 4, 8, 16))], [True] * 4)
            self.assertLess(gaps[4], gaps[3])
            self.assertLessEqual(gaps[4], 2)
            self.assertLess(len(windows), windows[-1] / 3)
            self.assertIn("next consult in", log_text(tmp))

    def test_controller_errors_hold_and_back_off(self):
        cluster = FakeCluster(total=400)

        class Broken:
            calls = 0

            def consult(self, **kwargs):
                Broken.calls += 1
                raise ValueError("bad telemetry")
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, cluster, window=10, controller=Broken())
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual(len(cluster.launches), 1)
            self.assertIn("controller failed: ValueError: bad telemetry; holding", log_text(tmp))
            self.assertLessEqual(Broken.calls, 7)             # 40 windows, consulted 2, 4, 8, 16, 32 apart


class NextWindowTests(unittest.TestCase):
    def test_window_after_a_change_comes_from_the_predicted_cycle(self):
        cluster = FakeCluster(total=900)
        with tempfile.TemporaryDirectory() as tmp:
            def policy(call):
                if call["candidates"] == [4] or call["current_ranks"] == 6:
                    return {}
                return dict(choice=6, action="grow", reason="grow", predicted_ms=0.125)
            m = make_manager(tmp, cluster, window=10, controller=FakeController(policy))
            m.verify_null_relaunch = lambda previous, current: True
            self.assertEqual(run_quietly(m), 0)
            segs = [r for r in records(tmp) if "event" not in r]
            self.assertEqual([s["ranks"]["md"] for s in segs], [4, 4, 6])
            # the null relaunch keeps the measured 2 ms (20 ms / 2 ms = 10 cycles); the change to
            # 6 ranks uses the predicted 0.125 ms (160 cycles), not the 2 ms measured at 4
            self.assertEqual([s["window"] for s in segs], [10, 10, 160])
            self.assertIn("0.1 ms per exchange predicted at 6 ranks", log_text(tmp))

    def test_partial_grant_falls_back_to_the_measured_cycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), window=10)
            m.seg_dir(0).mkdir()
            (m.seg_dir(0) / "md_monitor.jsonl").write_text(json.dumps(dict(cycles=10, cycle_ms_mean=2.0)) + "\n")
            with mock.patch.object(mgr, "WINDOW_TARGET_S", 0.02):
                planned = dict(choice=40, predicted_ms=0.125)
                self.assertEqual(m.next_window(0, 23, planned), (10, "2.0 ms per exchange"))
                self.assertEqual(m.next_window(0, 40, planned)[0], 160)
                self.assertEqual(m.next_window(0, 4, planned)[0], 10)     # same count: measured
            m.log.close()
            m.records.close()


class CandidateTests(unittest.TestCase):
    BOX = (40.0, 40.0, 20.0)

    def run_case(self, cluster, policy, strict=True, **kwargs):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        grid = FakeGrid()
        fake = FakeController(policy, strict=strict)
        m = make_manager(tmp, cluster, window=10, controller=fake, **kwargs)
        m.verify_null_relaunch = lambda previous, current: True
        with mock.patch.object(mgr, "grid_module", return_value=grid):
            self.assertEqual(run_quietly(m), 0)
        return m, tmp, grid, fake

    def test_candidates_from_the_status_reach_the_controller_and_stray_picks_are_snapped(self):
        cluster = FakeCluster(total=500, box=self.BOX, cutoff=2.5, pinned=[2, None, None],
                              notice="Px 2 -> * (5 ranks cannot keep it)")

        def policy(call):
            if call["candidates"] == [call["current_ranks"]] or call["current_ranks"] == 6:
                return {}
            return dict(choice=7, action="grow", reason="grow")
        m, tmp, grid, fake = self.run_case(cluster, policy, strict=False, peers=peers(md_ranks=5))
        self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [5, 5, 6])
        self.assertEqual(grid.calls[0], dict(max_ranks=8, box_lengths=self.BOX, cutoff=2.5, pinned=(2, None, None),
                                             node_slots=9, min_ranks=1, held_ranks=8,
                                             periodic=(True, True, False), dimension=3))
        after_null = [c for c in fake.calls if c["segment_index"] >= 1]
        self.assertEqual(after_null[0]["candidates"], [2, 4, 6, 8])
        # the rollover shape's geometry (P1.3) and the node size reach the controller
        self.assertEqual(after_null[0]["geometry"], dict(box=list(self.BOX), ghost_cutoff=2.5,
                                                         processors_pinned=[2, None, None],
                                                         periodic=[True, True, False], dimension=3))
        self.assertEqual(after_null[0]["node_slots"], 9)
        log = log_text(tmp)
        self.assertIn("start: 5 md ranks (-np 5) is not a grid candidate (1x5x1 grid, ghost/owned 5.00); "
                      "kept as asked", log)
        self.assertIn("controller pick: 7 md ranks is not a grid candidate", log)
        self.assertIn("grid candidates for md up to 8 ranks: 2, 4, 6, 8", log)
        self.assertIn("pinned processors factors 2 * *", log)
        # each driver's processors notice appears once per segment (both fake peers report one)
        self.assertEqual(log.count("Px 2 -> * (5 ranks cannot keep it)"), 2 * 3)
        self.assertIn("segment 0 md (5 ranks): Px 2 -> *", log)
        self.assertIn("segment 2 md (6 ranks): Px 2 -> *", log)
        self.assertIsNone(m.start_snap)                      # the user's -np 5 is never moved by the manager

    def test_a_return_to_the_count_a_probe_left_is_launched_off_the_grid(self):
        # G1's exception for the count a probe left: a pick the controller marks probe_return is launched
        # as chosen (5 is not a candidate here); an unmarked stray pick is snapped (test above)
        cluster = FakeCluster(total=600, box=self.BOX, cutoff=2.5, pinned=[2, None, None])

        def policy(call):
            n = call["current_ranks"]
            if call["candidates"] == [n]:
                return {}
            if n == 5 and call["segment_index"] == 1:
                return dict(choice=4, action="release", reason="release")
            if n == 4:
                return dict(choice=5, action="grow", reason="back to 5", record=dict(probe_return=True))
            return {}
        m, tmp, grid, fake = self.run_case(cluster, policy, strict=False, peers=peers(md_ranks=5))
        self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [5, 5, 4, 5])
        self.assertNotIn("controller pick: 5 md ranks is not a grid candidate", log_text(tmp))

    AUTO = [dict(name="md", ranks=None, malleable=True, args=["-in", "in.md"]),
            dict(name="dpd", ranks=2, args=["-in", "in.dpd"])]

    def test_derived_start_off_the_grid_waits_while_the_move_would_not_pay(self):
        # P0.3: 9 slots less 2 fixed ranks, launched before the box was known; a stationary hold that
        # neither labels the run CPU-bound nor predicts fewer ranks faster does not pay for a boundary
        cluster = FakeCluster(total=400, box=self.BOX, cutoff=2.5, dimension=2)
        m, tmp, grid, fake = self.run_case(cluster, lambda call: {}, peers=self.AUTO)
        self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [7, 7])
        self.assertEqual((grid.calls[0]["pinned"], grid.calls[0]["dimension"]), ((None, None, 1), 2))
        log = log_text(tmp)
        self.assertIn("start: the derived 7 md ranks are not a grid candidate", log)
        self.assertIn("the move to 6 (1x6x1 grid, ghost/owned 6.00) waits for a decided change, for a safety "
                      "boundary with 6 predicted no slower, or for 6 predicted faster by more than a boundary costs",
                      log)
        self.assertNotIn("moving to 6", log)
        self.assertEqual((m.start_snap, m.start_snap_from, m.start_snap_pinned), (6, 7, False))
        self.assertFalse([r for r in mgr.read_jsonl(pathlib.Path(tmp) / "decisions.jsonl")
                          if r.get("source") == "manager"])

    # a stationary hold whose fastest predicted count is 6 (the start snap below the derived 7): the
    # saving there over the horizon, 1000 exchanges x 0.5 ms = 0.5 s, against the boundary's cost
    PAYS = dict(pick=6, relative_saving=0.02, saving_ms=0.5, remaining_cycles=1000, required_gain_s=0.2)

    def snap_manager(self, tmp):
        m = make_manager(tmp, FakeCluster(), peers=self.AUTO)
        self.addCleanup(m.records.close)
        self.addCleanup(m.log.close)
        m.say = lambda msg: None
        m.start_snap, m.start_snap_from = 6, 7
        return m

    def test_start_snap_due_only_when_needed_or_paying(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = self.snap_manager(tmp)
            hold = dict(stationary=True, converged=True, cpu_bound=False, needs_slots=0, record={})
            self.assertFalse(m.start_snap_due(hold, 7))                     # accelerator-bound hold: pure cost
            pays = dict(hold, converged=False, record=dict(self.PAYS))     # e.g. the controller's lazy gate
            self.assertTrue(m.start_snap_due(pays, 7))
            self.assertTrue(m.start_snap_due(dict(pays, converged=True), 7))           # its noise gate
            self.assertFalse(m.start_snap_due(dict(pays, stationary=False), 7))
            self.assertFalse(m.start_snap_due(pays, 6))                                # not the derived start
            # predicted faster, but the saving over the horizon does not repay a boundary of its own
            self.assertFalse(m.start_snap_due(dict(hold, record=dict(self.PAYS, required_gain_s=0.6)), 7))
            self.assertFalse(m.start_snap_due(dict(hold, record=dict(self.PAYS, relative_saving=0.0)), 7))
            # a pick below the start snap predicts it no slower, but the record has no saving at 6
            self.assertFalse(m.start_snap_due(dict(hold, record=dict(self.PAYS, pick=4)), 7))
            self.assertFalse(m.start_snap_due(dict(hold, record=dict(self.PAYS, current_ranks=6)), 7))
            # the CPU-bound label is no reason: the CPU service falls with the count, 6 is slower
            self.assertFalse(m.start_snap_due(dict(hold, cpu_bound=True, record=dict(pick=7)), 7))
            # never while the controller wants more ranks: it holds at the ceiling for want of
            # slots (balance point above the count), needs slots, waits to grow, or its converged
            # point pick lies above n (within the noise, or not repaying the transition)
            ceiling = dict(hold, record=dict(pick=7, balance_pick=9))
            self.assertFalse(m.start_snap_due(ceiling, 7))
            self.assertFalse(m.start_snap_due(dict(pays, needs_slots=2), 7))
            self.assertFalse(m.start_snap_due(dict(hold, converged=False, record=dict(pick=8)), 7))
            self.assertFalse(m.start_snap_due(dict(hold, record=dict(pick=9, relative_saving=0.008)), 7))
            # a balance point between the start snap and n: 6 ranks are predicted CPU-bound
            self.assertFalse(m.start_snap_due(dict(hold, record=dict(self.PAYS, balance_pick=7)), 7))
            # a start that breaks the pinned processors factors is moved at any stationary hold
            # unless the controller wants more ranks
            m.start_snap_pinned = True
            self.assertTrue(m.start_snap_due(hold, 7))
            self.assertTrue(m.start_snap_due(dict(hold, record=dict(balance_pick=7)), 7))
            self.assertFalse(m.start_snap_due(ceiling, 7))
            self.assertFalse(m.start_snap_due(dict(hold, record=dict(pick=9, relative_saving=0.008)), 7))

    def test_wants_more_ranks(self):
        wants = mgr.Manager.wants_more_ranks
        self.assertTrue(wants(dict(record=dict(pick=12), converged=False), 7))
        self.assertTrue(wants(dict(record=dict(pick=12), converged=True), 7))
        self.assertTrue(wants(dict(record=dict(pick=7, balance_pick=8)), 7))
        self.assertTrue(wants(dict(record={}, needs_slots=3), 7))
        self.assertFalse(wants(dict(record=dict(pick=6, balance_pick=7), converged=False), 7))
        self.assertFalse(wants(dict(record={}), 7))

    def test_fold_only_when_the_start_snap_is_predicted_no_slower(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = self.snap_manager(tmp)
            m.seg_dir(1).mkdir(parents=True, exist_ok=True)
            m.horizon = lambda statuses, cycle_s: 1000
            hold = dict(choice=7, action="hold", stationary=True, converged=True, cpu_bound=False, needs_slots=0)

            def fold(record, **changes):
                m.last_decision, m.last_decision_segment = dict(hold, record=record, **changes), 1
                return m.fold_start_snap(1, {})
            # the verifier's cases: 6 is predicted slower or its prediction is unknown
            self.assertIsNone(fold(dict(pick=7, balance_pick=7)))            # balance point at n
            self.assertIsNone(fold(dict(pick=9, relative_saving=0.008, floor_source="online-rollover")))
            self.assertIsNone(fold(dict(pick=7, floor_source="online-rollover")))    # no balance point
            self.assertIsNone(fold(dict(pick=7, floor_source="flat")))
            self.assertIsNone(fold(dict(pick=7), cpu_bound=True))            # CPU-bound at the ceiling
            self.assertIsNone(fold({}, stationary=False))                    # no stationary telemetry
            self.assertIsNone(fold(dict(pick=6, relative_saving=0.01, balance_pick=7)))
            m.last_decision = None
            self.assertIsNone(m.fold_start_snap(1, {}))
            self.assertFalse([r for r in mgr.read_jsonl(pathlib.Path(tmp) / "decisions.jsonl")])
            # predicted no slower: the fastest predicted count at or below 6 with a positive saving,
            # whether or not the saving repays a boundary of its own (this one is paid anyway)
            self.assertEqual(fold(dict(pick=6, relative_saving=0.001, saving_ms=0.01, remaining_cycles=10,
                                       required_gain_s=5.0)), 6)
            self.assertEqual(fold(dict(pick=4, relative_saving=0.01, balance_pick=5)), 6)
            with mock.patch.object(m, "verifying", return_value=True):
                self.assertIsNone(fold(dict(pick=6, relative_saving=0.01)))
            # a start that breaks the pinned processors factors folds unless more ranks are wanted
            m.start_snap_pinned = True
            self.assertEqual(fold({}, stationary=False), 6)
            self.assertIsNone(fold(dict(pick=7, balance_pick=9)))
            snaps = mgr.read_jsonl(pathlib.Path(tmp) / "decisions.jsonl")
            self.assertEqual([(r["action"], r["current_ranks"], r["choice"], r["start_snap"]) for r in snaps],
                             [("release", 7, 6, True)] * 3)
            self.assertIn("the controller predicts 6 ranks no slower", snaps[0]["reason"])
            self.assertIn("breaks the pinned processors factors", snaps[2]["reason"])

    def test_paying_hold_moves_the_derived_start_after_the_null_relaunch(self):
        cluster = FakeCluster(total=400, box=self.BOX, cutoff=2.5, dimension=2)

        def paying(call):
            return {} if call["candidates"] == [call["current_ranks"]] else dict(record=dict(self.PAYS))
        m, tmp, grid, fake = self.run_case(cluster, paying, peers=self.AUTO)
        # the null relaunch keeps 7, then the first stationary hold moves to 6
        self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [7, 7, 6])
        self.assertIn("hold; the derived start 7 is not a grid candidate (6 ranks predicted faster by more "
                      "than the boundary costs), moving to 6", log_text(tmp))
        # the snap stays armed for a revert back to 7, and fires only there
        self.assertEqual((m.start_snap, m.start_snap_from), (6, 7))
        snap = [r for r in mgr.read_jsonl(pathlib.Path(tmp) / "decisions.jsonl") if r.get("source") == "manager"]
        self.assertEqual([(r["segment"], r["action"], r["current_ranks"], r["choice"], r["start_snap"])
                          for r in snap], [(1, "release", 7, 6, True)])
        segs = [r for r in records(tmp) if "event" not in r]
        self.assertEqual([s["null_relaunch"] for s in segs], [True, False, False])

    def test_cpu_bound_hold_keeps_the_derived_start(self):
        # stationary CPU-bound holds at the reachable ceiling (pick n): fewer ranks are predicted
        # slower, so neither a hold nor a safety boundary moves to 6
        cluster = FakeCluster(total=900, box=self.BOX, cutoff=2.5, dimension=2)

        def cpu_bound(call):
            return dict(cpu_bound=True, converged=True, record=dict(pick=call["current_ranks"]))
        with fast(SAFETY_MIN_S=0.2, SAFETY_MAX_S=0.2, SAFETY_OVERHEAD=1.0):
            m, tmp, grid, fake = self.run_case(cluster, cpu_bound, peers=self.AUTO)
        self.assertGreaterEqual(len(cluster.launches), 3)
        self.assertEqual({launch["ranks"]["md"] for launch in cluster.launches}, {7})
        segs = segments(tmp)
        self.assertTrue(any(s["safety_boundary"] and not s["null_relaunch"] for s in segs))
        self.assertNotIn("moving to 6", log_text(tmp))
        self.assertNotIn("moves to 6", log_text(tmp))

    def test_safety_boundary_carries_the_start_snap(self):
        # the controller predicts 6 no slower (its fastest predicted count, 0.1% faster), too little
        # to repay a boundary of its own: the first safety boundary after the null relaunch carries it
        cluster = FakeCluster(total=900, box=self.BOX, cutoff=2.5, dimension=2)
        small = dict(self.PAYS, relative_saving=0.001, saving_ms=0.002)

        def slightly_faster(call):
            return {} if call["candidates"] == [call["current_ranks"]] else dict(converged=True, record=small)
        with fast(SAFETY_MIN_S=0.2, SAFETY_MAX_S=0.2, SAFETY_OVERHEAD=1.0):
            m, tmp, grid, fake = self.run_case(cluster, slightly_faster, peers=self.AUTO)
        counts = [launch["ranks"]["md"] for launch in cluster.launches]
        segs = segments(tmp)
        moved = counts.index(6)
        self.assertEqual(set(counts[:moved]), {7})
        self.assertEqual(set(counts[moved:]), {6})
        self.assertTrue(segs[0]["null_relaunch"])
        self.assertTrue(segs[moved - 1]["safety_boundary"] and not segs[moved - 1]["null_relaunch"])
        log = log_text(tmp)
        self.assertIn("safety boundary: the derived start 7 is not a grid candidate (the controller predicts 6 "
                      "ranks no slower); the relaunch it costs anyway moves to 6", log)
        self.assertNotIn("moving to 6", log)
        snap = [r for r in mgr.read_jsonl(pathlib.Path(tmp) / "decisions.jsonl") if r.get("source") == "manager"]
        self.assertEqual([(r["action"], r["current_ranks"], r["choice"], r["start_snap"]) for r in snap],
                         [("release", 7, 6, True)])

    def test_no_snap_while_the_controller_holds_at_the_ceiling_for_want_of_slots(self):
        cluster = FakeCluster(total=900, box=self.BOX, cutoff=2.5, dimension=2)

        def ceiling(call):
            return dict(converged=True, cpu_bound=True, record=dict(pick=7, balance_pick=9))
        with fast(SAFETY_MIN_S=0.2, SAFETY_MAX_S=0.2, SAFETY_OVERHEAD=1.0):
            m, tmp, grid, fake = self.run_case(cluster, ceiling, peers=self.AUTO)
        self.assertGreaterEqual(len(cluster.launches), 3)
        self.assertEqual({launch["ranks"]["md"] for launch in cluster.launches}, {7})
        self.assertNotIn("moves to 6", log_text(tmp))
        self.assertNotIn("moving to 6", log_text(tmp))

    def test_short_grant_takes_the_best_candidate_below_the_slots_held(self):
        with tempfile.TemporaryDirectory() as tmp:
            pool = StubPool(held=8, idle=64, gain=16)
            m = make_manager(tmp, FakeCluster(), slots=SLURM_NODE, pool=pool, peers=peers(7, 1))
            m.say = lambda msg: None
            m.geometry = (self.BOX, 2.5, (None, None, None), None, 3)
            with mock.patch.object(mgr, "grid_module", return_value=FakeGrid()):
                self.assertEqual(m.secure_slots(40), 22)         # 23 held ranks, 22 the best candidate
                self.assertEqual(m.secure_slots(10), 10)
                m.ranks["md"] = 23
                pool.gain = 0
                self.assertEqual(m.secure_slots(40), 23)         # never below the count running
            m.log.close()
            m.records.close()

    def test_scheduled_count_moves_to_a_candidate(self):
        cluster = FakeCluster(total=100, box=self.BOX, cutoff=2.5)
        m, tmp, grid, fake = self.run_case(cluster, lambda call: {}, boundaries=[40], ranks_at={40: 7})
        self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [4, 6])
        self.assertIn("schedule after cycle 40: 7 md ranks is not a grid candidate", log_text(tmp))
        self.assertEqual(fake.calls, [])                        # a fixed schedule never consults

    def test_grid_failure_leaves_counts_unconstrained(self):
        class BadGrid(FakeGrid):
            def candidates(self, *args, **kwargs):
                raise RuntimeError("no procmap")
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster())
            lines = []
            m.say = lines.append
            with mock.patch.object(mgr, "grid_module", return_value=BadGrid()):
                m.observe_geometry(0, {"md": dict(box=dict(lo=[0, 0, 0], hi=list(self.BOX)), ghost_cutoff=2.5),
                                       "dpd": None})
                self.assertIsNone(m.candidates())
                self.assertEqual(m.to_candidate(7, "x"), 7)
            self.assertIn("grid candidates unavailable (RuntimeError: no procmap)", lines[0])
            m.log.close()
            m.records.close()


class ProbeTests(unittest.TestCase):
    """The probe of the release direction rides on a safety boundary (design limit O1; owner decision
    of 2026-10-08): a run that holds a count no measurement lies below relaunches at the controller's
    probe_pick, a count predicted no slower, and the move is recorded as a probe."""

    BOX = (40.0, 40.0, 20.0)
    AUTO = CandidateTests.AUTO

    def manager(self, tmp):
        m = make_manager(tmp, FakeCluster(), peers=self.AUTO)
        self.addCleanup(m.records.close)
        self.addCleanup(m.log.close)
        m.say = lambda msg: None
        return m

    def test_probe_target_takes_a_stationary_probe_below_the_count_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = self.manager(tmp)
            hold = dict(stationary=True, converged=True, cpu_bound=False, needs_slots=0)
            self.assertEqual(m.probe_target(dict(hold, record=dict(pick=7, probe_pick=4)), 7), 4)
            self.assertIsNone(m.probe_target(dict(hold, record=dict(pick=7)), 7))
            self.assertIsNone(m.probe_target(dict(hold, stationary=False, record=dict(probe_pick=4)), 7))
            self.assertIsNone(m.probe_target(dict(hold, record=dict(probe_pick=4, current_ranks=6)), 7))
            self.assertIsNone(m.probe_target(dict(hold, record=dict(probe_pick=7)), 7))
            self.assertIsNone(m.probe_target(dict(hold, record=dict(probe_pick=9)), 7))
            # never while the controller wants more ranks
            self.assertIsNone(m.probe_target(dict(hold, record=dict(pick=7, balance_pick=9, probe_pick=4)), 7))
            self.assertIsNone(m.probe_target(dict(hold, needs_slots=2, record=dict(probe_pick=4)), 7))
            # a probe off the candidate set is not taken once the candidates are known
            m.geometry = (self.BOX, 2.5, (None, None, None), None, 3)
            with mock.patch.object(mgr, "grid_module", return_value=FakeGrid()):
                self.assertIsNone(m.probe_target(dict(hold, record=dict(probe_pick=3)), 7))
                self.assertEqual(m.probe_target(dict(hold, record=dict(probe_pick=4)), 7), 4)

    def test_fold_probe_records_a_probe_the_controller_does_not_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = self.manager(tmp)
            m.seg_dir(1).mkdir(parents=True, exist_ok=True)
            m.horizon = lambda statuses, cycle_s: 1000
            hold = dict(choice=7, action="hold", stationary=True, converged=True, cpu_bound=False, needs_slots=0)
            m.last_decision, m.last_decision_segment = dict(hold, record=dict(pick=7)), 1
            self.assertIsNone(m.fold_probe(1, {}))
            m.last_decision = dict(hold, record=dict(pick=7, probe_pick=4))
            with mock.patch.object(m, "verifying", return_value=True):
                self.assertIsNone(m.fold_probe(1, {}))
            # only on the controller's latest successful result for this segment
            m.consult_failed = True
            self.assertIsNone(m.fold_probe(1, {}))
            m.consult_failed = False
            self.assertIsNone(m.fold_probe(2, {}))
            self.assertEqual(m.fold_probe(1, {}), 4)
            rec = mgr.read_jsonl(pathlib.Path(tmp) / "decisions.jsonl")
            self.assertEqual([(r["action"], r["current_ranks"], r["choice"], r.get("probe"), r.get("start_snap"))
                              for r in rec], [("release", 7, 4, True, None)])
            self.assertIn("probes 4 (the release direction)", rec[0]["reason"])

    def test_safety_boundary_carries_the_probe(self):
        # every count a candidate (no start snap): after the null relaunch the controller's converged
        # hold at 7 names 4 as its probe; the first safety boundary relaunches there, and the
        # controller, which holds at 4 afterwards, is not asked to verify anything
        cluster = FakeCluster(total=900, box=self.BOX, cutoff=2.5, dimension=2)

        def probing(call):
            if call["candidates"] == [call["current_ranks"]]:
                return {}
            if call["current_ranks"] == 7:
                return dict(converged=True, record=dict(pick=7, probe_pick=4))
            return dict(converged=True, record=dict(pick=call["current_ranks"]))
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        fake = FakeController(probing)
        m = make_manager(tmp, cluster, window=10, controller=fake, peers=self.AUTO)
        m.verify_null_relaunch = lambda previous, current: True
        with fast(SAFETY_MIN_S=0.2, SAFETY_MAX_S=0.2, SAFETY_OVERHEAD=1.0), \
                mock.patch.object(mgr, "grid_module", return_value=FakeGrid(good=lambda n: True)):
            self.assertEqual(run_quietly(m), 0)
        counts = [launch["ranks"]["md"] for launch in cluster.launches]
        moved = counts.index(4)
        self.assertEqual(set(counts[:moved]), {7})
        self.assertEqual(set(counts[moved:]), {4})
        segs = segments(tmp)
        self.assertTrue(segs[0]["null_relaunch"])
        self.assertTrue(segs[moved - 1]["safety_boundary"] and not segs[moved - 1]["null_relaunch"])
        self.assertIn("safety boundary: no count below 7 md ranks was measured and the controller predicts 4 no "
                      "slower; the relaunch it costs anyway probes 4 (the release direction)", log_text(tmp))
        probes = [r for r in mgr.read_jsonl(pathlib.Path(tmp) / "decisions.jsonl") if r.get("source") == "manager"]
        self.assertEqual([(r["action"], r["current_ranks"], r["choice"], r["probe"]) for r in probes],
                         [("release", 7, 4, True)])

    def run_probe_case(self, policy, pinned=False):
        # the derived 7 is not a candidate (even counts only), so the start snap to 6 is armed
        cluster = FakeCluster(total=900, box=self.BOX, cutoff=2.5, dimension=2)
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        m = make_manager(tmp, cluster, window=10, controller=FakeController(policy), peers=self.AUTO)
        m.verify_null_relaunch = lambda previous, current: True
        with fast(SAFETY_MIN_S=0.2, SAFETY_MAX_S=0.2, SAFETY_OVERHEAD=1.0), \
                mock.patch.object(mgr, "grid_module", return_value=FakeGrid()), \
                mock.patch.object(mgr.Manager, "breaks_pins", lambda self, count: pinned and count == 7):
            self.assertEqual(run_quietly(m), 0)
        managed = [r for r in mgr.read_jsonl(pathlib.Path(tmp) / "decisions.jsonl") if r.get("source") == "manager"]
        return [launch["ranks"]["md"] for launch in cluster.launches], managed, m

    def test_a_probe_replaces_an_unpinned_start_snap(self):
        # the controller's converged hold at 7 names probe 4 (its pick is the count running, so 6 is
        # not predicted no slower by this record): the safety boundary probes 4, a candidate, and no
        # start snap is written
        def probing(call):
            if call["candidates"] == [call["current_ranks"]]:
                return {}
            if call["current_ranks"] == 7:
                return dict(converged=True, record=dict(pick=7, probe_pick=4))
            return dict(converged=True, record=dict(pick=call["current_ranks"]))
        counts, managed, m = self.run_probe_case(probing)
        self.assertEqual(counts[counts.index(4) - 1], 7)
        self.assertNotIn(6, counts)
        self.assertEqual([(r["choice"], r.get("probe"), r.get("start_snap")) for r in managed], [(4, True, None)])

    def test_a_pinned_start_snaps_first(self):
        # a derived start that breaks pinned processors factors snaps 7 -> 6 at the first stationary
        # hold after the null relaunch, on a boundary of its own, before any safety boundary
        def probing(call):
            if call["candidates"] == [call["current_ranks"]]:
                return {}
            if call["current_ranks"] == 7:
                return dict(converged=True, record=dict(pick=7, probe_pick=4))
            return dict(converged=True, record=dict(pick=call["current_ranks"]))
        counts, managed, m = self.run_probe_case(probing, pinned=True)
        self.assertEqual(counts[:3], [7, 7, 6])
        self.assertEqual(managed[0].get("start_snap"), True)
        self.assertEqual(managed[0]["choice"], 6)

    def test_the_developer_safety_interval_replaces_the_derived_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), peers=self.AUTO, safety_s=120.0)
            self.addCleanup(m.records.close)
            self.addCleanup(m.log.close)
            self.assertEqual(m.safety_interval(), 120.0)
            m.transition_cost_s, m.transition_cost_source = 50.0, "measured"
            self.assertEqual(m.safety_interval(), 120.0)
            # its exposure bound is the interval itself: a short run still gets its safety boundary,
            # where the derived bound (an hour) would skip it as within reach of the run's end
            m.last_boundary_wall = mgr.time.time() - 130.0
            self.assertTrue(m.safety_due())
            m.cycle_s, m.horizon = 0.03, (lambda statuses, cycle_s: 10000)
            self.assertTrue(m.safety_due({"md": {}}))
            m.safety_s = None
            m.transition_cost_s = 1.0
            m.last_boundary_wall = mgr.time.time() - mgr.SAFETY_MIN_S - 10.0
            self.assertFalse(m.safety_due({"md": {}}))
            m.safety_s = 120.0
            m.last_boundary_wall = mgr.time.time() - 130.0
            # a pending verification still holds the boundary off up to the derived bound
            with mock.patch.object(m, "verifying", return_value=True):
                self.assertFalse(m.safety_due())
                m.last_boundary_wall = mgr.time.time() - mgr.SAFETY_MAX_S - 10.0
                self.assertTrue(m.safety_due())
            # logged at start (in seconds) and recorded in run.json's job entry
            self.assertIn("safety boundaries every 120 s (developer option --safety-interval)", log_text(tmp))
            self.assertIn("still holds a boundary off", log_text(tmp))
            self.assertNotIn("at most that much work exposed", log_text(tmp))
            self.assertEqual(m.run_state["jobs"][-1]["safety_s"], 120.0)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                make_manager(tmp, FakeCluster(), peers=self.AUTO, safety_s=0.0)
        options, _, _ = launch.parse(["--safety-interval", "90", "-np", "auto", sys.executable, "-in", "in.md",
                                      ":", "-np", "1", sys.executable, "-in", "in.dpd"])
        self.assertEqual(options["safety_s"], 90.0)



class ReviewTwoManagerTests(unittest.TestCase):
    """The second review of the 2026-10-08 change: folds only on the latest successful consult of the
    segment, driven through consult_controller; a retry restarts the safety clock; the override with a
    fixed schedule; the safety-boundary log line."""

    AUTO = CandidateTests.AUTO
    BOX = ProbeTests.BOX
    run_probe_case = ProbeTests.run_probe_case

    def test_folds_need_the_latest_successful_consult_of_the_segment(self):
        calls = {"n": 0}

        def policy(call):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("telemetry parse fault")
            return dict(converged=True, record=dict(pick=7, probe_pick=4, relative_saving=0.001, saving_ms=0.002,
                                                    remaining_cycles=10, required_gain_s=5.0))
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), peers=self.AUTO, controller=FakeController(policy, strict=False))
            self.addCleanup(m.records.close)
            self.addCleanup(m.log.close)
            m.say = lambda msg: None
            m.seg_dir(1).mkdir(parents=True, exist_ok=True)
            m.horizon = lambda statuses, cycle_s: 1000
            m.start_snap, m.start_snap_from = 6, 7
            self.assertFalse(m.consult_controller(1, 1000).get("error"))
            self.assertIsNone(m.fold_probe(2, {}))                    # a result of another segment
            self.assertTrue(m.consult_controller(1, 1000).get("error"))
            self.assertIsNone(m.fold_probe(1, {}))                    # the latest consult failed
            self.assertFalse(m.consult_controller(1, 1000).get("error"))
            self.assertEqual(m.fold_probe(1, {}), 4)

    def test_the_start_snap_fold_needs_the_latest_successful_consult_of_the_segment(self):
        # the record predicts the snap 7 -> 6 no slower, so only the freshness check holds the fold back
        # (the test above covers the probe's fold only: its pick 7 keeps snap_not_slower false); the
        # last fold is the control
        calls = {"n": 0}

        def policy(call):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("telemetry parse fault")
            return dict(record=dict(current_ranks=7, pick=6, relative_saving=0.01, saving_ms=0.3,
                                    remaining_cycles=10, required_gain_s=5.0))
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), peers=self.AUTO, controller=FakeController(policy, strict=False))
            self.addCleanup(m.records.close)
            self.addCleanup(m.log.close)
            m.say = lambda msg: None
            m.seg_dir(1).mkdir(parents=True, exist_ok=True)
            m.horizon = lambda statuses, cycle_s: 1000
            m.start_snap, m.start_snap_from = 6, 7
            self.assertEqual(m.ranks[m.cpu], 7)
            self.assertFalse(m.consult_controller(1, 1000).get("error"))
            self.assertIsNone(m.fold_start_snap(2, {}))               # a result of another segment
            self.assertTrue(m.consult_controller(1, 1000).get("error"))
            self.assertIsNone(m.fold_start_snap(1, {}))               # the latest consult failed
            self.assertFalse(m.consult_controller(1, 1000).get("error"))
            self.assertEqual(m.fold_start_snap(1, {}), 6)

    def test_a_retry_restarts_the_safety_clock(self):
        # segment 1 dies at cycle 300; the retry's first safety check counts the work held from the
        # retry's launch, not from the boundary before the failed segment
        cluster = FakeCluster(total=600, die={1: (300, 1, "MPI_ABORT was invoked")})
        seen = []
        real = mgr.Manager.safety_due

        def spy(self, statuses=None):
            now = mgr.time.time()
            seen.append((self.t_launch, now, now - self.last_boundary_wall))
            return real(self, statuses)
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        m = make_manager(tmp, cluster, window=10, controller=FakeController())
        m.verify_null_relaunch = lambda previous, current: True
        with fast(), mock.patch.object(mgr.Manager, "safety_due", spy):
            self.assertEqual(run_quietly(m), 0)
        self.assertTrue(events(tmp, "retry"))
        retry_launch = max(t for t, _, _ in seen)
        first = next((now, held) for t, now, held in seen if t == retry_launch)
        self.assertLess(first[1], first[0] - retry_launch + 0.1)

    def test_the_override_with_a_fixed_schedule_says_it_has_no_effect(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), peers=self.AUTO, safety_s=120.0, boundaries=[40])
            self.addCleanup(m.records.close)
            self.addCleanup(m.log.close)
            self.assertIn("--safety-interval has no effect with a fixed schedule", log_text(tmp))
            self.assertNotIn("safety boundaries every", log_text(tmp))
            self.assertNotIn("safety_s", m.run_state["jobs"][-1])

    def test_the_safety_boundary_line_names_no_same_count(self):
        counts, managed, m = self.run_probe_case(lambda call: (
            {} if call["candidates"] == [call["current_ranks"]] else
            dict(converged=True, record=dict(pick=call["current_ranks"], probe_pick=4)
                 if call["current_ranks"] == 7 else dict(pick=call["current_ranks"]))))
        log = log_text(m.run_dir)
        self.assertRegex(log, r"safety boundary: the count held [^\n]*\); stop at cycle \d+")
        self.assertNotIn("same-count", log)


class ReviewThreeManagerTests(unittest.TestCase):
    """The final review of the v5 change: a retry tells the controller to match nothing across the
    failure (forget_segment)."""

    def test_a_retry_tells_the_controller_to_match_nothing_across_the_failure(self):
        cluster = FakeCluster(total=300, die={1: (60, 1, "some rank failed")})
        fake = FakeController()
        fake.forgotten = []
        fake.forget_segment = lambda segment_dir: fake.forgotten.append(pathlib.Path(segment_dir).name)
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        m = make_manager(tmp, cluster, window=10, controller=fake)
        m.verify_null_relaunch = lambda previous, current: True
        with fast():
            self.assertEqual(run_quietly(m), 0)
        self.assertTrue(events(tmp, "retry"))
        self.assertEqual(fake.forgotten, ["seg01"])


class StopAgreementTests(unittest.TestCase):
    def test_declined_stop_is_reissued_from_a_fresh_cycle(self):
        cluster = FakeCluster(total=600, decline=1)

        def policy(call):
            if call["candidates"] == [4] or call["current_ranks"] == 6:
                return {}
            return dict(choice=6, action="grow", reason="grow")
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, cluster, window=10, controller=FakeController(policy))
            m.verify_null_relaunch = lambda previous, current: True
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual(cluster.overshoots, [])
            self.assertEqual(len(cluster.declined), 1)
            declined_seg, declined_stop = cluster.declined[0]
            self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [4, 4, 6])
            segs = [r for r in records(tmp) if "event" not in r]
            self.assertGreater(segs[declined_seg]["stop_at_cycle"], declined_stop)
            self.assertIn(f"did not agree on the stop at cycle {declined_stop} in time and ran on; "
                          f"stop re-issued at cycle {segs[declined_seg]['stop_at_cycle']}", log_text(tmp))

    def test_declined_stop_without_room_drops_the_boundary(self):
        cluster = FakeCluster(total=60, decline=1)
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, cluster, window=10)
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual(len(cluster.launches), 1)
            self.assertIn("no fresh stop fits", log_text(tmp))
            self.assertFalse((pathlib.Path(tmp) / "control.json").exists())
            segs = [r for r in records(tmp) if "event" not in r]
            self.assertTrue(segs[0]["finished"])
            self.assertIsNone(segs[0]["stop_at_cycle"])

    def test_decline_detection(self):
        declined = dict(cycle=41, stop=dict(requested=41, state="declined", cycle=41))
        self.assertTrue(mgr.Manager.stop_declined({"md": declined, "dpd": None}, 41))
        self.assertFalse(mgr.Manager.stop_declined({"md": declined}, 70))       # an older stop, re-issued since
        self.assertTrue(mgr.Manager.stop_declined({"md": dict(cycle=50)}, 41))  # past the stop, no stop state
        self.assertFalse(mgr.Manager.stop_declined({"md": dict(cycle=41, checkpoint="x")}, 41))
        pending = dict(cycle=30, stop=dict(requested=41, state="pending", cycle=30))
        self.assertFalse(mgr.Manager.stop_declined({"md": pending, "dpd": dict(pending, cycle=31)}, 41))
        cleared = dict(cycle=45, stop=dict(requested=None, state="declined", cycle=41))
        self.assertTrue(mgr.Manager.stop_declined({"md": cleared}, 41))

    def test_manifest_without_the_agreed_stop_is_logged(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster())
            lines = []
            m.say = lines.append
            m.seg_dir(0).mkdir()
            for name in ("md", "dpd"):
                restart = m.seg_dir(0) / f"{name}.restart"
                restart.write_text("")
                manifest = dict(cycle=40, last_exchange_cycle=40, exchanges=40, coupling_period=1.0,
                                shared_time=40.0, stop_agreed=40 if name == "md" else 0)
                (m.seg_dir(0) / f"{name}.checkpoint.json").write_text(json.dumps(
                    dict(cycle=40, restart=str(restart), timestep=400, manifest=manifest)))
            m.verify_boundary(0, 40)
            self.assertEqual(lines, ["segment 0: dpd manifest records stop_agreed 0, "
                                     "but the peers stopped at cycle 40"])
            m.log.close()
            m.records.close()


class BoundaryConsistencyTests(unittest.TestCase):
    """A segment shorter than one poll is still checked for a shared cadence, at its boundary."""

    def run_short(self, periods):
        cluster = FakeCluster(total=40, cycle_s=0.001, startup_s=0.0, periods=periods)
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        m = make_manager(tmp, cluster, window=10, boundaries=[20])
        self.addCleanup(m.records.close)
        self.addCleanup(m.log.close)
        with mock.patch.object(mgr, "POLL_S", 30.0), mock.patch.object(mgr, "WINDOW_TARGET_S", 0.02), \
                contextlib.redirect_stdout(io.StringIO()):
            return m.run(), tmp

    def test_mismatched_cadence_stops_at_the_boundary(self):
        with self.assertRaises(SystemExit) as ctx:
            self.run_short({"md": 1.0, "dpd": 2.0})
        self.assertIn("disagree on the shared coupling period", str(ctx.exception))

    def test_matching_cadence_is_logged_at_the_boundary(self):
        code, tmp = self.run_short({})
        self.assertEqual(code, 0)
        self.assertIn("peers consistent: coupling period 1.0", log_text(tmp))


# ----------------------------------------------------------------------------- time limits and failures (P0.5)

FAST = dict(WATCHDOG_MIN_S=0.3, KILL_WAIT_S=1.0, CHECKPOINT_PRIOR_S=0.01)


def fast(**overrides):
    """The P0.5 constants shortened for the fakes (a 2 ms cycle): an ExitStack of patches."""
    stack = contextlib.ExitStack()
    for name, value in dict(FAST, **overrides).items():
        stack.enter_context(mock.patch.object(mgr, name, value))
    return stack


def events(tmp, name):
    return [r for r in records(tmp) if r.get("event") == name]


def segments(tmp):
    return [r for r in records(tmp) if "event" not in r]


def state(tmp):
    return mgr.read_json(pathlib.Path(tmp) / "run.json")


def watching(call):
    """A controller that never reports stationary telemetry: no null relaunch, no change."""
    return dict(stationary=False)


class DeadlineTests(unittest.TestCase):
    """Deadline cycle, horizon and final-stop timing from a job end, without the loop."""

    def manager(self, tmp, end):
        m = make_manager(tmp, FakeCluster(), window=20, job_end=FakeJobEnd(end))
        m.say = lambda msg: None
        m.checkpoint_s = 1.0                     # reserve = max(30 s floor, 3 x 1 s) = 30 s
        self.addCleanup(m.records.close)
        self.addCleanup(m.log.close)
        return m

    def status(self, cycle=500, wall=1000.0, done=5000, total=100000):
        return {"md": dict(cycle=cycle, wall=wall, every=10, run_total_steps=total, run_done_steps=done),
                "dpd": None}

    def test_horizon_is_cut_at_the_job_end_less_the_reserve(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = self.manager(tmp, end=1000.0 + 100.0)
            self.assertEqual(m.reserve_s(), 30.0)
            st = self.status()
            self.assertEqual(m.deadline_cycle(st, 0.1), 500 + 700)          # (100 - 30) s / 0.1 s
            self.assertEqual(m.horizon(st, 0.1), 700)                        # not the 9500 left in the run
            self.assertEqual(m.horizon(st, None), 9500)                      # no cycle time: the run
            m.job_end = FakeJobEnd(None)
            self.assertEqual(m.horizon(st, 0.1), 9500)                       # no time limit
            m.job_end = FakeJobEnd(1000.0 + 10.0)
            self.assertEqual(m.horizon(st, 0.1), 0)                          # past the deadline

    def test_final_stop_is_due_only_near_the_deadline_and_before_the_run_ends(self):
        with tempfile.TemporaryDirectory() as tmp:
            # earliest safe stop 541 = 500 + 2 x 20 + 1; slack 20 + ceil(0.5 / 0.1) + 1 = 26
            m = self.manager(tmp, end=1000.0 + 30.0 + 6.6)                  # deadline cycle 566
            self.assertTrue(m.final_stop_due(self.status(), 0.1))
            m.job_end = FakeJobEnd(1000.0 + 30.0 + 7.0)                      # deadline cycle 570
            self.assertFalse(m.final_stop_due(self.status(), 0.1))
            m.job_end = FakeJobEnd(1000.0 + 30.0 + 6.6)
            self.assertFalse(m.final_stop_due(self.status(done=99500), 0.1))  # the run ends at 550 first

    def test_no_room_for_a_relaunch_close_to_the_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = self.manager(tmp, end=time.time() + 40.0)
            m.transition_cost_s, m.transition_cost_source, m.cycle_s = 5.0, "measured", 0.01
            # a relaunch needs 5 s + a stop lead of (2 x 20 + 2) x 0.01 s + the 30 s reserve = 35.42 s
            m.job_end = FakeJobEnd(time.time() + 34.0)
            self.assertIn("34 s left before the job's end, less than a relaunch (5.0 s)", m.no_room_for_relaunch())
            m.job_end = FakeJobEnd(time.time() + 36.0)
            self.assertIsNone(m.no_room_for_relaunch())
            m.transition_cost_source = "prior"                                       # the 60 s prior
            self.assertIsNotNone(m.no_room_for_relaunch())

    def test_safety_interval_follows_the_measured_transition_cost(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = self.manager(tmp, end=None)
            self.assertEqual(m.safety_interval(), 3600.0)            # prior 60 s / 1% = 6000 s, capped
            m.transition_cost_s, m.transition_cost_source = 0.7, "measured"
            self.assertEqual(m.safety_interval(), 1800.0)            # 70 s, raised to the 30 min floor
            m.transition_cost_s = 24.0
            self.assertEqual(m.safety_interval(), 2400.0)            # 24 s at 1% of wall time
            m.transition_cost_s = 90.0
            self.assertEqual(m.safety_interval(), 9000.0)            # past 36 s the 1% bound stretches it

    def test_safety_boundary_yields_to_a_final_boundary_within_the_exposure_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = self.manager(tmp, end=None)
            m.transition_cost_s, m.transition_cost_source = 0.7, "measured"     # every 30 min
            m.last_boundary_wall = time.time() - 1700.0
            self.assertFalse(m.safety_due())
            m.last_boundary_wall = time.time() - 1900.0
            self.assertTrue(m.safety_due())                                     # no job end
            m.job_end = FakeJobEnd(time.time() + 30.0 + 1600.0)                 # final in 1600 s: 3500 s exposed
            self.assertFalse(m.safety_due())
            m.job_end = FakeJobEnd(time.time() + 30.0 + 1800.0)                 # 3700 s exposed
            self.assertTrue(m.safety_due())

    def test_safety_boundary_is_skipped_when_the_run_ends_within_the_exposure_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = self.manager(tmp, end=None)
            m.transition_cost_s, m.transition_cost_source = 0.7, "measured"     # every 30 min
            m.last_boundary_wall = time.time() - 1900.0
            m.cycle_s = 0.01
            status = {"md": {"cycle": 1000, "run_total_steps": 200000, "run_done_steps": 1000, "every": 1},
                      "dpd": {"cycle": 1000, "run_total_steps": 200000, "run_done_steps": 1000, "every": 1}}
            left = m.remaining_cycles(status)
            self.assertEqual(left, 199000)                                      # 1990 s of work left
            self.assertTrue(m.safety_due(status))                               # 1900 + 1990 s > 3600 s
            done = {name: dict(st, run_done_steps=100000, cycle=100000) for name, st in status.items()}
            self.assertEqual(m.remaining_cycles(done), 100000)                  # 1000 s left
            self.assertFalse(m.safety_due(done))                                # 2900 s: a failure loses less
            self.assertTrue(m.safety_due())                                     # the horizon unknown


class WatchdogUnitTests(unittest.TestCase):
    def test_progress_is_a_new_window_or_a_rewritten_status(self):
        progress = mgr.Progress(0.0)
        self.assertEqual(progress.update(0, {"md": None}, 5.0), 5.0)         # nothing yet: silence counts
        self.assertFalse(progress.coupled)
        st = {"md": dict(cycle=None, wall=6.0)}
        self.assertEqual(progress.update(0, st, 6.0), 0.0)                   # an uncoupled status
        self.assertFalse(progress.coupled)
        st = {"md": dict(cycle=10, wall=7.0)}
        self.assertEqual(progress.update(1, st, 7.0), 0.0)
        self.assertTrue(progress.coupled)
        self.assertEqual(progress.update(1, st, 9.5), 2.5)                   # unchanged: silence
        self.assertEqual(progress.update(2, st, 10.0), 0.0)                  # one more window

    def test_timeout_by_phase(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), window=10)
            self.addCleanup(m.records.close)
            self.addCleanup(m.log.close)
            m.cycle_s = 0.1                                                  # 20 windows = 20 s
            quiet = mgr.Progress(0.0)
            local, satellite = ("local", 1), ("hostfile-ssh", 2)
            self.assertIsNone(m.watchdog_timeout(quiet, {}, None, resumed=False))    # first segment starting
            self.assertIsNone(m.watchdog_timeout(quiet, {}, None, resumed=True, launch_key=local))  # none measured
            m.startup_basis = {local: 25.0}
            self.assertEqual(m.watchdog_timeout(quiet, {}, None, resumed=True, launch_key=local), 75.0)
            # a launch key not measured yet: the measured replay plus the 60 s prior, three times over
            self.assertEqual(m.watchdog_timeout(quiet, {}, None, resumed=True, launch_key=satellite), 255.0)
            running = mgr.Progress(0.0)
            st = {"md": dict(cycle=40, wall=1.0, every=10, run_total_steps=1000, run_done_steps=400)}
            running.update(4, st, 1.0)
            self.assertEqual(m.watchdog_timeout(running, st, None, resumed=False), 30.0)
            m.cycle_s = 0.2
            self.assertEqual(m.watchdog_timeout(running, st, None, resumed=False), 40.0)
            # at the stop (the checkpoint) and past the script's end
            self.assertEqual(m.watchdog_timeout(running, st, 40, resumed=False), 180.0)   # 3 x the 60 s prior
            m.checkpoint_s = 20.0
            self.assertEqual(m.watchdog_timeout(running, {"md": dict(finished=True)}, None, False), 60.0)
            # outside a coupled run (a run command done, or an uncoupled chunk's status after an
            # unfix): off unless the drivers write a status per uncoupled chunk
            done = {"md": dict(st["md"], run_done_steps=1000)}
            uncoupled = {"md": dict(st["md"], every=None, run_total_steps=10 ** 6, run_done_steps=50)}
            for statuses in (done, uncoupled):
                self.assertIsNone(m.watchdog_timeout(running, statuses, None, resumed=True))
                self.assertEqual(m.watchdog_timeout(running, statuses, None, resumed=True, chunked=True), 60.0)

    def test_failing_hosts_from_mpirun_messages(self):
        log = ("[g01] step 100\n"
               "mpirun noticed that process rank 70 with PID 0 on node c02 exited on signal 9 (Killed).\n"
               "ORTE has lost communication with a remote daemon.\n"
               "  Remote daemon: [[1,0],2] on node c03.cluster.org\n"
               "c01 is mentioned without trouble\n")
        # Open MPI's [node-died] names the lost daemon's node on a line of its own
        self.assertEqual(mgr.failing_hosts(log, ["c01", "c02", "c03"]), ["c02", "c03"])
        self.assertEqual(mgr.failing_hosts(log + "error: c03 unreachable\n", ["c01", "c03"]), ["c03"])
        self.assertEqual(mgr.failing_hosts("c010 failed\n", ["c01"]), [])
        self.assertEqual(mgr.failing_hosts("", ["c01"]), [])


class TimeLimitTests(unittest.TestCase):
    def test_final_boundary_lands_before_the_job_end(self):
        cluster = FakeCluster(total=5000)
        with tempfile.TemporaryDirectory() as tmp, fast(WATCHDOG_MIN_S=0.05):
            end = time.time() + 1.2
            fake = FakeController(watching)
            m = make_manager(tmp, cluster, window=10, controller=fake, job_end=FakeJobEnd(end))
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual(len(cluster.launches), 1)                      # no relaunch after the final stop
            seg = segments(tmp)[0]
            self.assertEqual(seg["final_boundary"], "job time limit")
            ck = mgr.read_json(m.seg_dir(0) / "md.checkpoint.json")
            self.assertLess(ck["t_stop_reached"], end)                      # the checkpoint beat the job end
            self.assertGreater(ck["t_stop_reached"], end - 0.6)             # and used the time
            final = events(tmp, "final_boundary")[0]
            self.assertEqual((final["segment"], final["cycle"], final["reason"]),
                             (0, seg["stop_at_cycle"], "job time limit"))
            run = state(tmp)
            self.assertEqual((run["state"], run["reason"]), ("checkpointed", "job time limit"))
            self.assertEqual([e["segment"] for e in run["verified"]], [0])
            # the controller weighed changes against the time left, not the 5000-cycle run
            self.assertTrue(fake.calls)
            self.assertTrue(all(c["remaining_cycles"] <= 1.2 / 0.002 for c in fake.calls))
            self.assertIn("final boundary (job time limit): stop at cycle", log_text(tmp))

    def test_boundary_without_room_for_a_relaunch_ends_the_run(self):
        cluster = FakeCluster(total=400)
        with tempfile.TemporaryDirectory() as tmp, fast(CHECKPOINT_PRIOR_S=1.0, WATCHDOG_MIN_S=0.05):
            m = make_manager(tmp, cluster, window=10, boundaries=[40], job_end=FakeJobEnd(time.time() + 0.4))
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual(len(cluster.launches), 1)
            reason = events(tmp, "final_boundary")[0]["reason"]
            self.assertIn("left before the job's end, less than a relaunch (1.0 s)", reason)
            self.assertEqual(state(tmp)["state"], "checkpointed")


class SignalTests(unittest.TestCase):
    def setUp(self):
        # a stray signal must not end the test process when no manager handles it
        for sig in (signal.SIGUSR1, signal.SIGTERM):
            self.addCleanup(signal.signal, sig, signal.signal(sig, lambda *a: None))

    def prompt_checkpoint(self, sig):
        cluster = FakeCluster(total=5000)
        with tempfile.TemporaryDirectory() as tmp, fast():
            m = make_manager(tmp, cluster, window=10, controller=FakeController(watching))
            before = signal.getsignal(sig)
            timer = threading.Timer(0.3, os.kill, (os.getpid(), sig))
            timer.start()
            self.addCleanup(timer.cancel)
            self.assertEqual(run_quietly(m), 0)
            self.assertIs(signal.getsignal(sig), before)                   # the handler is restored
            self.assertEqual(len(cluster.launches), 1)
            seg = segments(tmp)[0]
            name = signal.Signals(sig).name
            self.assertEqual(seg["final_boundary"], f"{name} received")
            self.assertLess(seg["stop_at_cycle"], 0.3 / 0.002 + 150)        # a few windows after the signal
            self.assertEqual(state(tmp)["state"], "checkpointed")
            self.assertIn(f"{name} received: checkpointing at the earliest safe cycle", log_text(tmp))

    def test_sigusr1_checkpoints_promptly_without_a_relaunch(self):
        self.prompt_checkpoint(signal.SIGUSR1)

    def test_sigterm_checkpoints_promptly_without_a_relaunch(self):
        self.prompt_checkpoint(signal.SIGTERM)

    def test_failure_after_a_signal_is_not_retried(self):
        # the drivers die (as at a time limit) before the prompt stop at cycle 10 + 2 x 10 + 1 or later
        cluster = FakeCluster(total=500, die={0: (30, 143, "")})
        with tempfile.TemporaryDirectory() as tmp, fast():
            m = make_manager(tmp, cluster, window=10, controller=FakeController(watching))
            m.signal_name = "SIGTERM"
            with self.assertRaises(SystemExit) as ctx:
                run_quietly(m)
            m.log.close()
            m.records.close()
            self.assertIn("ended after SIGTERM (mpirun exited with code 143", str(ctx.exception))
            self.assertIn("not relaunched", str(ctx.exception))
            self.assertEqual(len(cluster.launches), 1)
            self.assertEqual(state(tmp)["state"], "interrupted")


class WatchdogRetryTests(unittest.TestCase):
    def run_case(self, cluster, policy=None, expect_exit=False, **kwargs):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        m = make_manager(tmp, cluster, window=10, controller=FakeController(policy), **kwargs)
        m.verify_null_relaunch = lambda previous, current: True
        with fast():
            if expect_exit:
                with self.assertRaises(SystemExit) as ctx:
                    run_quietly(m)
                m.log.close()
                m.records.close()
                return m, tmp, str(ctx.exception)
            self.assertEqual(run_quietly(m), 0)
        return m, tmp, None

    def test_hung_segment_is_relaunched_from_the_last_verified_pair(self):
        cluster = FakeCluster(total=300, hang={1: 60})
        m, tmp, _ = self.run_case(cluster)
        self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [4, 4, 4])
        self.assertEqual(cluster.terminated, [1])
        self.assertTrue(cluster.launches[1]["resume"].endswith("seg00/md.checkpoint.json"))
        self.assertTrue(cluster.launches[2]["resume"].endswith("seg00/md.checkpoint.json"))
        watchdog = events(tmp, "watchdog")[0]
        self.assertEqual(watchdog["segment"], 1)
        self.assertGreaterEqual(watchdog["silent_s"], 0.3)
        self.assertEqual({k: events(tmp, "retry")[0][k] for k in ("failed_segment", "segment", "resume_from")},
                         dict(failed_segment=1, segment=2, resume_from=0))
        segs = segments(tmp)
        self.assertTrue(segs[1]["error"].startswith("no progress for"))
        self.assertTrue(segs[2]["finished"])
        self.assertEqual(state(tmp)["state"], "finished")
        self.assertIn("relaunching once from the checkpoint pair of seg00 as segment 2", log_text(tmp))
        self.assertEqual(events(tmp, "transition"), [events(tmp, "transition")[0]])   # the retry is not one

    def test_second_failure_from_the_same_pair_stops_the_run_continuable(self):
        cluster = FakeCluster(total=300, hang={1: 60, 2: 60})
        m, tmp, message = self.run_case(cluster, expect_exit=True)
        self.assertIn("the one relaunch from the checkpoint pair of seg00 was already used", message)
        self.assertEqual(len(cluster.launches), 3)
        self.assertEqual(state(tmp)["state"], "failed")
        self.assertEqual(mgr.continuable(tmp, m.identity), (True, ""))     # the lock is released

    def test_dying_mpirun_is_retried(self):
        cluster = FakeCluster(total=300, die={1: (60, 1, "some rank failed")})
        m, tmp, _ = self.run_case(cluster)
        self.assertEqual(len(cluster.launches), 3)
        self.assertEqual(segments(tmp)[1]["error"][:27], "mpirun exited with code 1; ")
        self.assertTrue(segments(tmp)[2]["finished"])

    def test_first_segment_failure_restarts_the_run_once(self):
        cluster = FakeCluster(total=200, die={0: (30, 1, "")})
        m, tmp, _ = self.run_case(cluster)
        self.assertIsNone(cluster.launches[1]["resume"])
        self.assertEqual(cluster.launches[1]["segment"], 1)
        self.assertIn("relaunching once from the start of the run as segment 1", log_text(tmp))
        self.assertTrue(segments(tmp)[-1]["finished"])

    def test_relaunch_hung_at_startup_is_caught_once_a_relaunch_was_measured(self):
        cluster = FakeCluster(total=400, hang={2: "startup"})

        def policy(call):
            if call["candidates"] == [4] or call["current_ranks"] == 6:
                return {}
            return dict(choice=6, action="grow", reason="grow")
        m, tmp, _ = self.run_case(cluster, policy)
        # the first segment at 6 hung before any window: the retry returns to 4, which ran up to
        # seg01's pair, and 6 is banned, so the controller's later picks of 6 are held
        self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [4, 4, 6, 4])
        self.assertTrue(cluster.launches[3]["resume"].endswith("seg01/md.checkpoint.json"))
        self.assertEqual(set(m.startup_basis), {("local", 1)})
        self.assertEqual(events(tmp, "watchdog")[0]["cycle"], None)       # no status was ever written
        self.assertEqual([r["rejected"] for r in m.decider.rejected], [6])
        retry = events(tmp, "retry")[0]
        self.assertEqual((retry["ranks"], retry["failed_ranks"], retry["hung"]), (4, 6, True))
        self.assertIn("6 ranks banned in the controller", log_text(tmp))

    def test_multi_host_failure_blacklists_the_named_host(self):
        cluster = FakeCluster(total=500, die={2: (1, 137, "mpirun noticed that process rank 12 with PID 0 on "
                                                       "node c01 exited on signal 9 (Killed).")})
        pool = StubPool(held=8, idle=64, gain=64)
        picked = []

        def policy(call):
            if call["candidates"] == [call["current_ranks"]] or picked:
                return {}
            picked.append(call["segment_index"])
            return dict(choice=40, action="grow", reason="grow")
        m, tmp, _ = self.run_case(cluster, policy, slots=SLURM_NODE, pool=pool, peers=peers(7, 1))
        self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [7, 7, 40, 7])
        self.assertEqual(cluster.launches[2]["opts"][0], "--hostfile")
        self.assertEqual(pool.blacklisted, ["c01"])
        self.assertEqual(cluster.launches[3]["opts"], [])                  # back on the job's own node
        self.assertEqual(events(tmp, "retry")[0]["dropped_hosts"], ["c01"])
        self.assertIn("blacklisted c01", log_text(tmp))

    def test_multi_host_failure_without_a_named_host_retries_on_the_base_nodes(self):
        cluster = FakeCluster(total=500, die={2: (1, 1, "something went wrong")})
        pool = StubPool(held=8, idle=64, gain=64)
        picked = []

        def policy(call):
            if call["candidates"] == [call["current_ranks"]] or picked:
                return {}
            picked.append(1)
            return dict(choice=40, action="grow", reason="grow")
        m, tmp, _ = self.run_case(cluster, policy, slots=SLURM_NODE, pool=pool, peers=peers(7, 1))
        self.assertEqual(pool.blacklisted, [])
        self.assertEqual((pool.satellites, pool.held), ([], 8))
        self.assertEqual(cluster.launches[3]["ranks"]["md"], 7)
        self.assertIn("the log names no host; the retry runs on the job's own nodes", log_text(tmp))


class UncoupledPhaseTests(unittest.TestCase):
    """M-1: an uncoupled run after the coupled one (as after an `unfix`) is not taken as a hang."""

    def test_silent_uncoupled_tail_of_a_first_segment_is_not_killed(self):
        # launched before any cadence was known, the drivers run the tail as one silent chunk
        cluster = FakeCluster(total=100, tail_s=1.0)
        with tempfile.TemporaryDirectory() as tmp, fast():
            m = make_manager(tmp, cluster, window=10, controller=FakeController(watching))
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual((len(cluster.launches), cluster.terminated), (1, []))
            self.assertEqual(cluster.launches[0]["chunks"], {})
            self.assertEqual(events(tmp, "watchdog"), [])
            self.assertTrue(segments(tmp)[0]["finished"])

    def test_resumed_segment_writes_statuses_in_its_uncoupled_run(self):
        cluster = FakeCluster(total=100, tail_s=1.0)
        with tempfile.TemporaryDirectory() as tmp, fast():
            m = make_manager(tmp, cluster, window=10, boundaries=[40])
            self.assertEqual(run_quietly(m), 0)
            # one window of each peer's cadence per uncoupled chunk once the cadence is known
            self.assertEqual([launch["chunks"] for launch in cluster.launches],
                             [{}, {"md": 10 * EVERY, "dpd": 10 * EVERY}])
            self.assertEqual((cluster.terminated, events(tmp, "watchdog")), ([], []))
            self.assertTrue(segments(tmp)[-1]["finished"])

    def test_a_hang_inside_a_chunked_uncoupled_run_is_still_caught(self):
        cluster = FakeCluster(total=100, tail_s=5.0, hang={1: "tail"})
        with tempfile.TemporaryDirectory() as tmp, fast():
            m = make_manager(tmp, cluster, window=10, boundaries=[40])
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual(cluster.terminated, [1])
            self.assertEqual(len(cluster.launches), 3)


class StartupBasisTests(unittest.TestCase):
    """M-2: the startup watchdog keeps its basis per (launch path, nodes filled)."""

    def test_launch_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            pool = StubPool(held=8, idle=64, gain=64)
            m = make_manager(tmp, FakeCluster(), slots=SLURM_NODE, pool=pool, peers=peers(7, 1))
            self.addCleanup(m.records.close)
            self.addCleanup(m.log.close)
            self.assertEqual(m.launch_key([]), ("batch", 1))
            pool.acquire(64)
            m.ranks["md"] = 40
            self.assertEqual(m.launch_key(["--hostfile", "x"]), ("hostfile-ssh", 2))
            self.assertEqual((mgr.nodes_filled(65, [64, 64]), mgr.nodes_filled(64, [64, 64]),
                              mgr.nodes_filled(500, [64, 64])), (2, 1, 2))

    def test_first_launch_onto_a_satellite_is_not_timed_against_the_local_basis(self):
        # the null relaunch measures about 0.1 s on the job's node; the first launch over a hostfile
        # takes 0.8 s to start, beyond 3 x that and the 0.3 s floor, but inside the allowance of an
        # unmeasured key, 3 x (0.1 s + the 0.5 s prior)
        cluster = FakeCluster(total=500, startup={2: 0.8})
        pool = StubPool(held=8, idle=64, gain=64)

        def policy(call):
            if call["candidates"] == [call["current_ranks"]] or call["current_ranks"] == 40:
                return {}
            return dict(choice=40, action="grow", reason="grow")
        with tempfile.TemporaryDirectory() as tmp, fast(CHECKPOINT_PRIOR_S=0.5):
            m = make_manager(tmp, cluster, slots=SLURM_NODE, pool=pool, peers=peers(7, 1), window=10,
                             controller=FakeController(policy))
            m.verify_null_relaunch = lambda previous, current: True
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [7, 7, 40])
            self.assertEqual((cluster.terminated, events(tmp, "watchdog")), ([], []))
            self.assertEqual(set(m.startup_basis), {("batch", 1), ("hostfile-ssh", 2)})
            self.assertLess(m.startup_basis[("batch", 1)] * 3, 0.8)


class CountFailureTests(unittest.TestCase):
    """M-3: a failure at a new count returns to the count that ran up to the pair."""

    def grow_once(self, call):
        if call["candidates"] == [call["current_ranks"]]:
            return {}
        return dict(choice=6, action="grow", reason="grow") if call["current_ranks"] == 4 else {}

    def run_case(self, cluster, expect_exit=False):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        fake = FakeController(self.grow_once)
        m = make_manager(tmp, cluster, window=10, controller=fake)
        m.verify_null_relaunch = lambda previous, current: True
        with fast():
            if expect_exit:
                with self.assertRaises(SystemExit):
                    run_quietly(m)
                m.log.close()
                m.records.close()
            else:
                self.assertEqual(run_quietly(m), 0)
        return m, tmp, fake

    def test_deterministic_failure_at_launch_returns_and_bans(self):
        cluster = FakeCluster(total=500, die={2: ("startup", 1, "Kokkos ERROR: out of memory")})
        m, tmp, fake = self.run_case(cluster)
        self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [4, 4, 6, 4])
        self.assertTrue(cluster.launches[3]["resume"].endswith("seg01/md.checkpoint.json"))
        self.assertEqual([(r["rejected"], r["current_ranks"]) for r in fake.rejected], [(6, 4)])
        entry = [e for e in state(tmp)["verified"] if e["segment"] == 1][0]
        self.assertEqual((entry["ranks"], entry["next_ranks"], entry["failed_ranks"]), (4, 4, [6]))
        self.assertEqual(state(tmp)["failed_counts"], {"6": 1})
        self.assertTrue(segments(tmp)[-1]["finished"])

    def test_a_later_failure_returns_without_a_ban_until_it_repeats(self):
        # the count itself fails 30 cycles into each segment launched at 6
        cluster = FakeCluster(total=900, die_ranks={6: (30, 1, "ERROR: Out of range atoms")})
        m, tmp, fake = self.run_case(cluster)
        self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [4, 4, 6, 4, 6, 4])
        self.assertEqual([r["rejected"] for r in fake.rejected], [6])      # banned at the second failure
        self.assertEqual([r["segment_index"] for r in fake.rejected], [4])
        self.assertEqual([e["ranks"] for e in events(tmp, "retry")], [4, 4])

    def test_continuation_after_the_retry_failed_too_resumes_at_the_count_left(self):
        cluster = FakeCluster(total=500, die={2: ("startup", 1, ""), 3: (60, 1, "node failure")})
        m, tmp, fake = self.run_case(cluster, expect_exit=True)
        run = state(tmp)
        self.assertEqual(run["state"], "failed")
        self.assertEqual(mgr.latest_pair(run)["next_ranks"], 4)
        with fast():
            again = make_manager(tmp, FakeCluster(total=500), window=10, continuation=True)
        self.assertEqual(again.ranks["md"], 4)
        self.assertEqual((again.resume_ranks, again.failed_counts), (4, {6: 1}))
        again.unlock()
        again.log.close()
        again.records.close()


class HungSatelliteTests(unittest.TestCase):
    """M-7: a hang the manager ends blames no satellite, whatever mpirun writes after its signal."""

    def test_hang_releases_satellites_without_blacklisting(self):
        cluster = FakeCluster(total=500, hang={2: 20},
                              terminate_text="mpirun noticed that process rank 12 with PID 0 on node c01 "
                                             "exited on signal 15 (Terminated).")
        pool = StubPool(held=8, idle=64, gain=64)
        picked = []

        def policy(call):
            if call["candidates"] == [call["current_ranks"]] or picked:
                return {}
            picked.append(1)
            return dict(choice=40, action="grow", reason="grow")
        with tempfile.TemporaryDirectory() as tmp, fast():
            m = make_manager(tmp, cluster, slots=SLURM_NODE, pool=pool, peers=peers(7, 1), window=10,
                             controller=FakeController(policy))
            m.verify_null_relaunch = lambda previous, current: True
            self.assertEqual(run_quietly(m), 0)
            self.assertIn("on node c01 exited on signal 15", (m.seg_dir(2) / "coupling.log").read_text())
            self.assertEqual(pool.blacklisted, [])
            self.assertEqual((pool.satellites, cluster.launches[3]["opts"]), ([], []))
            self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches][:4], [7, 7, 40, 7])
            self.assertIn("terminated as hung, so no host is blamed", log_text(tmp))


class TeardownTests(unittest.TestCase):
    """M-9: peers that finished their work before mpirun failed at teardown keep it."""

    def test_nonzero_exit_after_both_checkpoints_keeps_the_pair(self):
        cluster = FakeCluster(total=100, teardown={0: 1})
        with tempfile.TemporaryDirectory() as tmp, fast():
            m = make_manager(tmp, cluster, window=10, boundaries=[40])
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual(len(cluster.launches), 2)                      # no retry
            self.assertTrue(cluster.launches[1]["resume"].endswith("seg00/md.checkpoint.json"))
            self.assertEqual(events(tmp, "retry"), [])
            self.assertEqual([(e["segment"], e["exit_code"]) for e in events(tmp, "teardown_failure")], [(0, 1)])
            self.assertIn("exited with code 1 after both peers checkpointed at the stop at cycle 40",
                          log_text(tmp))
            self.assertEqual([e["segment"] for e in state(tmp)["verified"]], [0])

    def test_nonzero_exit_after_the_scripts_finished_completes_the_run(self):
        cluster = FakeCluster(total=100, teardown={0: 139})
        with tempfile.TemporaryDirectory() as tmp, fast():
            m = make_manager(tmp, cluster, window=10, controller=FakeController(watching))
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual(len(cluster.launches), 1)
            self.assertEqual(state(tmp)["state"], "finished")
            self.assertIn("exited with code 139 after both drivers finished the scripts", log_text(tmp))


class VerificationGuardTests(unittest.TestCase):
    """M-4: a safety boundary waits while the controller verifies a change, within the exposure bound."""

    def test_safety_boundary_waits_for_a_pending_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), window=20, job_end=FakeJobEnd(None))
            self.addCleanup(m.records.close)
            self.addCleanup(m.log.close)
            m.transition_cost_s, m.transition_cost_source = 0.7, "measured"     # every 30 min
            m.last_boundary_wall = time.time() - 1900.0
            m.last_decision = dict(record=dict(pending_verification={"from": 8, "to": 12}))
            self.assertTrue(m.verifying())
            self.assertFalse(m.safety_due())                                    # 1900 s < the 3600 s bound
            m.last_boundary_wall = time.time() - 3700.0
            self.assertTrue(m.safety_due())                                     # not past the bound
            m.last_decision = dict(record={})
            m.last_boundary_wall = time.time() - 1900.0
            self.assertTrue(m.safety_due())


class CarriedVerificationTests(unittest.TestCase):
    """M-4: a change whose verification segment was cut short is verified in the segment replacing it."""

    def test_pending_verification_continues_in_a_same_count_replacement_segment(self):
        try:
            from mscouple.controller import Controller
        except ImportError:
            self.skipTest("controller.Controller not available")
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), controller=None)
            lines = []
            m.say = lines.append
            self.addCleanup(m.records.close)
            self.addCleanup(m.log.close)
            for seg in (1, 2, 3):
                m.seg_dir(seg).mkdir()
            # the controller's decision in seg01: grow 4 -> 6
            (pathlib.Path(tmp) / "decisions.jsonl").write_text(json.dumps(dict(
                segment=1, segment_dir=str(m.seg_dir(1)), current_ranks=4, choice=6, action="grow",
                t_current_ms=2.0, relative_saving=0.2)) + "\n")
            m.ranks["md"] = 6
            first = m.consult_controller(2, 100, candidates=[6])        # seg02 starts verifying 4 -> 6 ...
            self.assertEqual(first["record"]["pending_verification"]["to"], 6)
            m.carry_verification(2)                                     # ... the same segment: nothing to carry
            self.assertIsInstance(m.decider, Controller)
            # ... and a final boundary ends seg02 before its telemetry is stationary; seg03 replaces it
            m.carry_verification(3)
            self.assertIsInstance(m.decider, Controller)                # the record is absorbed in process
            carried = mgr.read_jsonl(pathlib.Path(tmp) / "decisions.jsonl")[-1]
            self.assertEqual({k: carried[k] for k in ("segment_dir", "current_ranks", "choice", "action", "source")},
                             dict(segment_dir=str(m.seg_dir(1)), current_ranks=4, choice=6, action="grow",
                                  source="manager"))
            after = m.consult_controller(3, 100, candidates=[6])
            pending = after["record"].get("pending_verification")
            self.assertEqual((pending["from"], pending["to"], pending["before"]["cycle"]), (4, 6, 2.0))
            self.assertIn("segment 3: the controller's verification of 4 -> 6 continues here", lines)
            m.ranks["md"] = 4                                           # a retry that went back to 4
            size = (pathlib.Path(tmp) / "decisions.jsonl").stat().st_size
            m.carry_verification(4)
            self.assertEqual((pathlib.Path(tmp) / "decisions.jsonl").stat().st_size, size)


class ReservedCoreTests(unittest.TestCase):
    """M-6: the derived start leaves the manager's core free; the manager pins itself while it runs."""

    def test_derived_start_and_ceiling_leave_the_last_core(self):
        auto = [dict(name="md", ranks=None, malleable=True, args=["-in", "in.md"]),
                dict(name="dpd", ranks=1, args=["-in", "in.dpd"])]
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), peers=auto, cores=[[k] for k in range(9)])
            self.addCleanup(m.records.close)
            self.addCleanup(m.log.close)
            self.assertEqual((m.reserve, m.manager_cpus, m.ranks["md"], m.max_ranks), (1, [8], 7, 7))
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), peers=auto, cores=[[k] for k in range(12)])
            self.addCleanup(m.records.close)
            self.addCleanup(m.log.close)
            self.assertEqual((m.reserve, m.manager_cpus, m.ranks["md"], m.max_ranks), (0, [11], 8, 8))
            self.assertIn("beyond the 9 slots ranks are placed on", log_text(tmp))

    def test_manager_pins_while_running_and_mpirun_starts_unpinned(self):
        calls = []

        def pin(cpus):
            calls.append((threading.current_thread().name, sorted(cpus)))
            return {0, 1, 2, 3} if len(calls) == 1 else set(cpus)
        cluster = FakeCluster(total=60)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(allocation, "pin_thread", pin):
            m = make_manager(tmp, cluster, window=10, controller=FakeController(watching),
                             cores=[[k] for k in range(9)])
            spawned = []

            def popen(*args, **kwargs):
                spawned.append(threading.current_thread().name)
                return cluster.popen(args[0], kwargs.get("env"), kwargs.get("stdout"))
            del m.start_mpirun                              # the real one, with Popen replaced
            with mock.patch.object(mgr.subprocess, "Popen", popen):
                self.assertEqual(run_quietly(m), 0)
            main = threading.main_thread().name
            self.assertEqual(calls[0], (main, [8]))                          # pinned at the start of run()
            self.assertEqual(calls[1], ("mpirun-spawn", [0, 1, 2, 3]))       # mpirun's thread takes it back
            self.assertEqual(spawned, ["mpirun-spawn"])
            self.assertEqual(calls[-1], (main, [0, 1, 2, 3]))                # restored when run() ends
            self.assertIsNone(m.pinned_from)


class PinGrid(FakeGrid):
    """FakeGrid whose procmap honours pinned factors (no grid when they do not divide the count)."""

    @staticmethod
    def procmap(n, box_lengths, pinned=(None, None, None), dimension=3):
        return (1, n, 1) if mgr.pins_allow(n, pinned, dimension) else None


class PinnedStartTests(unittest.TestCase):
    """P0.6b (owner decision 2 at the start): literal pinned processors factors are read from the script
    before launch, so a derived start keeps them from seg00 on; the late snap only for the rest."""

    BOX = (20.0, 20.0, 40.0)
    SYSTEM = "units lj\nregion box block 0 20 0 20 0 40\ncreate_box 1 box\n"

    def setUp(self):
        self.work = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.work, ignore_errors=True))
        (self.work / "in.dpd").write_text("# dpd script\n")

    def manager(self, script, cluster=None, md_ranks=None, md_args=(), **kwargs):
        (self.work / "in.md").write_text(script)
        auto = [dict(name="md", ranks=md_ranks, malleable=True, args=["-in", "in.md", *md_args]),
                dict(name="dpd", ranks=2, args=["-in", "in.dpd"])]
        m = make_manager(self.work / "run", cluster or FakeCluster(), window=10, workdir=self.work,
                         peers=auto, **kwargs)
        m.verify_null_relaunch = lambda previous, current: True
        return m

    def closed(self, m):
        m.log.close()
        m.records.close()
        m.unlock()

    def test_pins_allow_matches_the_driver_feasibility(self):
        from mscouple import driver as drv
        pins_set = [(None, None, None), (2, None, None), (None, 3, None), (2, 2, None), (2, 3, 4), (1, 1, None),
                    (4, None, 1), (None, None, 2)]
        for pins in pins_set:
            for dimension in (2, 3):
                for n in range(1, 49):
                    self.assertEqual(mgr.pins_allow(n, pins, dimension),
                                     drv.grid_feasible(list(pins), n, dimension), (pins, dimension, n))

    def test_literal_pin_moves_the_derived_start_before_launch(self):
        cluster = FakeCluster(total=300, box=self.BOX, cutoff=2.5, pinned=[2, None, None])
        m = self.manager("processors 2 * *\n" + self.SYSTEM, cluster)
        self.assertEqual(m.ranks["md"], 6)            # 9 slots less 2 fixed ranks is 7; 7 cannot keep Px = 2
        with mock.patch.object(mgr, "grid_module", return_value=PinGrid()):
            self.assertEqual(run_quietly(m), 0)
        # seg00 and the null relaunch already run at a count that keeps the pin: no late snap
        self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [6, 6])
        self.assertIsNone(m.start_snap)
        log = log_text(self.work / "run")
        self.assertIn("start: the derived 7 md ranks cannot keep the pinned processors factors 2 * * of in.md; "
                      "starting at 6, the largest count at or below 7 that keeps them", log)
        self.assertIn("starting md ranks 6", log)
        self.assertEqual(events(self.work / "run", "start"),
                         [dict(event="start", derived=7, ranks=6, processors_pinned=[2, None, None], dimension=3,
                               source="script")])

    def test_factors_from_command_line_and_index_variables_are_known(self):
        m = self.manager("processors ${px} * *\n" + self.SYSTEM, md_args=["-var", "px", "4"])
        self.assertEqual(m.ranks["md"], 4)
        self.closed(m)
        m = self.manager("variable px index 3\nprocessors ${px} * *\n" + self.SYSTEM)
        self.assertEqual(m.ranks["md"], 6)
        self.closed(m)
        m = self.manager("dimension 2\nprocessors * * 2\n" + self.SYSTEM)   # no 2d grid has Pz = 2
        self.assertEqual(m.ranks["md"], 7)
        self.assertIn("no count up to 7 keeps the pinned processors factors * * 2", log_text(self.work / "run"))
        self.closed(m)

    def test_compatible_start_and_explicit_np_are_kept(self):
        m = self.manager("processors 7 * *\n" + self.SYSTEM)
        self.assertEqual(m.ranks["md"], 7)
        self.assertIn("start: 7 md ranks keep the pinned processors factors 7 * * of in.md", log_text(self.work / "run"))
        self.closed(m)
        m = self.manager("processors 2 * *\n" + self.SYSTEM, md_ranks=5)
        self.assertEqual(m.ranks["md"], 5)
        self.assertIn("start: -np 5 cannot keep the pinned processors factors 2 * * of in.md; kept as asked",
                      log_text(self.work / "run"))
        self.closed(m)

    def test_variable_valued_factor_waits_for_the_status_and_snaps_late(self):
        cluster = FakeCluster(total=400, box=self.BOX, cutoff=2.5, pinned=[2, None, None],
                              notice="Px 2 -> * (7 ranks cannot keep it)")
        m = self.manager("variable px equal 2\nprocessors ${px} * *\n" + self.SYSTEM, cluster)
        self.assertEqual(m.ranks["md"], 7)
        with mock.patch.object(mgr, "grid_module", return_value=PinGrid()):
            self.assertEqual(run_quietly(m), 0)
        # the late snap is needed (the driver substituted '*'): the first stationary hold after the
        # null relaunch moves to 6, although the controller neither labels the run CPU-bound nor
        # predicts fewer ranks faster
        self.assertEqual([launch["ranks"]["md"] for launch in cluster.launches], [7, 7, 6])
        self.assertTrue(m.start_snap_pinned)
        log = log_text(self.work / "run")
        self.assertIn("start: the pinned processors factors of in.md are not known from its text (a processors "
                      "token comes from a variable the text does not give)", log)
        self.assertIn("start: the derived 7 md ranks cannot keep the pinned processors factors 2 * *", log)
        self.assertIn("the derived start 7 is not a grid candidate (it breaks the pinned processors factors), "
                      "moving to 6", log)

    def test_continuation_keeps_the_count_it_continues_at(self):
        with mock.patch.object(mgr.Manager, "load_continuation", lambda self: None):
            m = self.manager("processors 2 * *\n" + self.SYSTEM, continuation=True)
        self.assertEqual(m.ranks["md"], 7)            # not read before launch: the run chose its count
        self.assertEqual(events(self.work / "run", "start"), [])
        self.closed(m)


class ConsultExtrasTests(unittest.TestCase):
    """P1.1 (manager part): a consult describes a boundary onto new nodes and the acquisition time."""

    def test_a_failed_acquisition_leaves_the_bound_labelled_as_one(self):
        # a satellite cancelled after the grace period granted nothing: its wait is blocked_s, so the
        # controller, which labels an acquisition "measured" once a grow event carries acquisition_s,
        # still labels the pool's bound the manager passes as a bound
        try:
            from mscouple import controller
        except ImportError:
            self.skipTest("controller not available")
        with tempfile.TemporaryDirectory() as tmp:
            pool = StubPool(held=8, idle=64, gain=0, delay_s=0.02)
            m = make_manager(tmp, FakeCluster(), slots=SLURM_NODE, pool=pool, peers=peers(4, 1))
            self.addCleanup(m.records.close)
            self.addCleanup(m.log.close)
            m.say = lambda msg: None
            self.assertEqual(m.secure_slots(20), m.held_ceiling())    # nothing granted
            self.assertIsNone(m.acquisition_s)
            m.records.flush()
            estimate = m.acquisition_estimate()
            self.assertEqual(estimate, (elastic.acquisition_bound_s(), "bound"))
            records = controller.segment_records(tmp)
            self.assertEqual(controller.acquisition_cost(records, estimate[0]), estimate)
            # a grant then measures it, for the manager and the controller alike
            pool.gain = 16
            m.secure_slots(20)
            m.records.flush()
            estimate = m.acquisition_estimate()
            self.assertEqual(estimate[1], "measured")
            records = controller.segment_records(tmp)
            self.assertEqual(controller.acquisition_cost(records, estimate[0]), estimate)

    def test_no_pool_passes_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeController()
            m = make_manager(tmp, FakeCluster(), controller=fake)
            m.say = lambda msg: None
            m.seg_dir(0).mkdir()
            m.consult_controller(0, 100)
            self.assertEqual({k: fake.calls[-1][k] for k in ("new_nodes", "launch_path", "acquisition_s")},
                             dict(new_nodes=None, launch_path=None, acquisition_s=None))
            m.log.close()
            m.records.close()

    def test_pool_passes_the_next_node_path_and_acquisition(self):
        with tempfile.TemporaryDirectory() as tmp:
            pool = StubPool(held=8, idle=64, gain=16, delay_s=0.05)
            fake = FakeController()
            m = make_manager(tmp, FakeCluster(), slots=SLURM_NODE, pool=pool, controller=fake, peers=peers(4, 1))
            m.say = lambda msg: None
            m.seg_dir(0).mkdir()
            m.consult_controller(0, 100)
            # one base node held: a boundary beyond it runs on 2 nodes over the hostfile launch, and until
            # an acquisition is measured it waits the pool's declared bound
            self.assertEqual({k: fake.calls[-1][k] for k in ("new_nodes", "launch_path", "acquisition_s")},
                             dict(new_nodes=2, launch_path="hostfile-ssh",
                                  acquisition_s=elastic.acquisition_bound_s()))
            self.assertEqual(m.acquisition_estimate(), (elastic.acquisition_bound_s(), "bound"))
            self.assertEqual(m.secure_slots(20), 20)
            grow = events(tmp, "grow")[-1]
            self.assertGreaterEqual(grow["acquisition_s"], 0.05)
            self.assertAlmostEqual(m.acquisition_s, grow["acquisition_s"], places=3)
            m.consult_controller(0, 100)
            call = fake.calls[-1]
            self.assertEqual((call["new_nodes"], call["launch_path"]), (3, "hostfile-ssh"))
            self.assertAlmostEqual(call["acquisition_s"], m.acquisition_s)
            self.assertEqual(m.acquisition_estimate()[1], "measured")
            # an acquisition that gained nothing is recorded but measures no latency
            pool.gain, before = 0, m.acquisition_s
            with mock.patch.object(pool, "delay_s", 0.1):
                m.secure_slots(60)
            self.assertEqual(m.acquisition_s, before)
            failed = events(tmp, "grow")[-1]
            self.assertGreaterEqual(failed["blocked_s"], 0.1)
            self.assertNotIn("acquisition_s", failed)    # a wait that granted nothing measures no latency
            # no idle node left: nothing beyond the slots held
            pool.idle = 0
            m.consult_controller(0, 100)
            self.assertEqual({k: fake.calls[-1][k] for k in ("new_nodes", "launch_path", "acquisition_s")},
                             dict(new_nodes=None, launch_path=None, acquisition_s=None))
            m.log.close()
            m.records.close()

    def test_a_controller_without_the_keywords_is_called_without_them(self):
        class OlderController(FakeController):
            def consult(self, segment_dir, current_ranks, applied_ranks, remaining_cycles, held_ceiling,
                        reachable_ceiling, candidates=None, transition_cost_s=None, transition_cost_source="prior",
                        segment_index=0, geometry=None, node_slots=None):
                return FakeController.consult(self, segment_dir, current_ranks, applied_ranks, remaining_cycles,
                                              held_ceiling, reachable_ceiling, candidates, transition_cost_s,
                                              transition_cost_source, segment_index, geometry, node_slots)
        with tempfile.TemporaryDirectory() as tmp:
            pool = StubPool(held=8, idle=64, gain=16)
            fake = OlderController()
            m = make_manager(tmp, FakeCluster(), slots=SLURM_NODE, pool=pool, controller=fake, peers=peers(4, 1))
            lines = []
            m.say = lines.append
            m.seg_dir(0).mkdir()
            for _ in range(3):
                result = m.consult_controller(0, 100)
                self.assertNotIn("error", result)
            self.assertEqual(lines, ["controller: consult takes no new_nodes, launch_path, acquisition_s, "
                                     "grid_counts; called without"])
            self.assertEqual(len(fake.calls), 3)
            m.log.close()
            m.records.close()


class StartSnapRecordTests(unittest.TestCase):
    """M-8 with owner decision 2: the manager's move off a derived start that is not a candidate is
    recorded in the controller's history but never verified, reverted or banned below."""

    def test_snap_is_recorded_and_not_verified(self):
        try:
            from mscouple.controller import Controller
        except ImportError:
            self.skipTest("controller.Controller not available")
        with tempfile.TemporaryDirectory() as tmp:
            m = make_manager(tmp, FakeCluster(), controller=None)
            m.say = lambda msg: None
            self.addCleanup(m.records.close)
            self.addCleanup(m.log.close)
            for seg in (0, 1):
                m.seg_dir(seg).mkdir()
            result = m.consult_controller(0, 100, candidates=[4])
            decider = m.decider
            m.record_manager_change(0, 7, 6, "the derived start 7 is not a grid candidate", result, 100)
            self.assertIs(m.decider, decider)                               # absorbed in process
            rows = mgr.read_jsonl(pathlib.Path(tmp) / "decisions.jsonl")
            self.assertEqual({k: rows[-1][k] for k in ("action", "current_ranks", "choice", "source",
                                                       "start_snap")},
                             dict(action="release", current_ranks=7, choice=6, source="manager",
                                  start_snap=True))
            m.ranks["md"] = 6
            after = m.consult_controller(1, 100, candidates=[6])
            self.assertIsInstance(m.decider, Controller)
            self.assertIsNone(after["record"].get("pending_verification"))
            self.assertFalse(m.decider.is_banned(6) or m.decider.is_banned(4))
            # a controller re-created from the history agrees
            fresh = Controller(tmp, "md", "dpd")
            self.assertIsNone(fresh.pending)
            self.assertTrue(fresh.last.get("start_snap") is None or fresh.last["segment_dir"].endswith("seg01"))


class SafetyBoundaryTests(unittest.TestCase):
    def test_safety_boundaries_while_holding_and_restart_retention(self):
        cluster = FakeCluster(total=900)
        with tempfile.TemporaryDirectory() as tmp, fast(SAFETY_MIN_S=0.2, SAFETY_MAX_S=0.2, SAFETY_OVERHEAD=1.0):
            m = make_manager(tmp, cluster, window=10, controller=FakeController(watching))
            m.verify_null_relaunch = lambda previous, current: True
            self.assertEqual(run_quietly(m), 0)
            segs = segments(tmp)
            self.assertGreaterEqual(len(segs), 4)
            self.assertEqual({launch["ranks"]["md"] for launch in cluster.launches}, {4})
            self.assertEqual([(s["safety_boundary"], s["null_relaunch"]) for s in segs[:2]],
                             [(True, True), (True, False)])              # the first serves as the null relaunch
            self.assertTrue(all(s["safety_boundary"] for s in segs[:-1]))
            self.assertIn("safety boundary: the count held", log_text(tmp))
            # restart retention: only the last two verified boundaries keep their restarts
            verified = [s["segment"] for s in segs if s.get("stop_at_cycle") and not s.get("finished")]
            kept = [e["segment"] for e in state(tmp)["verified"]]
            self.assertEqual(kept, verified[-2:])
            for seg in verified:
                self.assertEqual((m.seg_dir(seg) / "md.restart").exists(), seg in kept, seg)
                self.assertTrue((m.seg_dir(seg) / "md.checkpoint.json").exists())
            removed = [s for e in events(tmp, "restarts_removed") for s in e["segments"]]
            self.assertEqual(removed, verified[:-2])

    def test_a_fixed_schedule_places_no_safety_boundaries(self):
        cluster = FakeCluster(total=300)
        with tempfile.TemporaryDirectory() as tmp, fast(SAFETY_MIN_S=0.05, SAFETY_MAX_S=0.05):
            m = make_manager(tmp, cluster, window=10, boundaries=[40])
            self.assertEqual(run_quietly(m), 0)
            self.assertEqual(len(cluster.launches), 2)


class ContinuationTests(unittest.TestCase):
    """A run stopped at a job's end continues in its directory; other runs get their own."""

    def setUp(self):
        self.work = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.work, ignore_errors=True))
        (self.work / "in.md").write_text("# md script\nread_data cell.data\n")
        (self.work / "in.dpd").write_text("# dpd script\n")
        (self.work / "cell.data").write_text("atoms 10\n")
        self.peers = peers()
        self.identity = mgr.run_identity(self.peers, self.work)
        self.base = self.work / mgr.run_dir_base(self.peers, self.identity)

    def manager(self, cluster, run_dir, **kwargs):
        m = make_manager(run_dir, cluster, window=10, workdir=self.work, peers=peers(), **kwargs)
        m.verify_null_relaunch = lambda previous, current: True
        return m

    def stopped_run(self):
        """A run stopped by its job's end after the null relaunch, in its default directory."""
        run_dir, continuing = mgr.default_run_dir(self.work, self.peers, self.identity)
        self.assertEqual((run_dir, continuing), (self.base, False))
        self.assertRegex(run_dir.name, r"^mscouple-md-dpd-[0-9a-f]{8}$")
        cluster = FakeCluster(total=1200)
        with fast(WATCHDOG_MIN_S=0.05):
            m = self.manager(cluster, run_dir, job_end=FakeJobEnd(time.time() + 1.0))
            self.assertEqual(run_quietly(m), 0)
        self.assertEqual(state(run_dir)["state"], "checkpointed")
        return run_dir, cluster

    def test_identity_follows_scripts_inputs_and_options(self):
        other = [dict(p, args=p["args"] + ["-var", "seed", "2"]) if p["name"] == "md" else p for p in peers()]
        self.assertNotEqual(mgr.run_identity(other, self.work), self.identity)
        auto = [dict(p, ranks=None) if p.get("malleable") else p for p in peers()]
        self.assertEqual(mgr.run_identity(auto, self.work), self.identity)   # the malleable -np may change
        (self.work / "cell.data").write_text("atoms 11\n")                  # a regenerated data file
        changed_data = mgr.run_identity(self.peers, self.work)
        self.assertNotEqual(changed_data, self.identity)
        (self.work / "in.dpd").write_text("# changed\n")
        self.assertNotEqual(mgr.run_identity(self.peers, self.work), changed_data)

    def test_identity_follows_included_files_expanded_names_and_environment(self):
        (self.work / "setup.lmp").write_text("molecule water ${mol}\n")
        (self.work / "water.mol").write_text("3 atoms\n")
        (self.work / "in.md").write_text("variable task getenv MSC_TASK\ninclude setup.lmp\n")
        md = [dict(p, args=p["args"] + ["-var", "mol", "water.mol"]) if p["name"] == "md" else p
              for p in peers()]
        with mock.patch.dict(os.environ, {"MSC_TASK": "1"}):
            first = mgr.run_identity(md, self.work)
            inputs = dict(mgr.script_inputs(self.work / "in.md", self.work, {"mol": "water.mol"}))
        self.assertEqual(set(inputs), {"getenv MSC_TASK", "include setup.lmp", "molecule water.mol"})
        with mock.patch.dict(os.environ, {"MSC_TASK": "2"}):
            self.assertNotEqual(mgr.run_identity(md, self.work), first)     # another array task
        with mock.patch.dict(os.environ, {"MSC_TASK": "1"}):
            (self.work / "water.mol").write_text("4 atoms\n")
            self.assertNotEqual(mgr.run_identity(md, self.work), first)     # an included file's input
        with mock.patch.object(mgr, "IDENTITY_CONTENT_MAX_BYTES", 2):
            self.assertIn("mtime_ns", mgr.file_digest(self.work / "water.mol"))   # large: size and time

    def test_stopped_run_continues_from_its_verified_pair_and_then_a_new_directory_starts(self):
        run_dir, first = self.stopped_run()
        last = state(run_dir)["verified"][-1]
        self.assertEqual(mgr.continuable(run_dir, self.identity), (True, ""))
        self.assertEqual(mgr.default_run_dir(self.work, self.peers, self.identity), (run_dir, True))
        cluster = FakeCluster(total=1200)
        with fast():
            m = self.manager(cluster, run_dir, continuation=True)
            first_segment = m.first_segment
            self.assertEqual(run_quietly(m), 0)
        self.assertEqual(first_segment, max(launch["segment"] for launch in first.launches) + 1)
        self.assertEqual(cluster.launches[0]["segment"], first_segment)
        self.assertTrue(cluster.launches[0]["resume"].endswith(f"seg{last['segment']:02d}/md.checkpoint.json"))
        self.assertEqual(cluster.launches[0]["chunks"], {"md": 10 * EVERY, "dpd": 10 * EVERY})
        self.assertEqual(len(cluster.launches), 1)                         # the null relaunch is not repeated
        self.assertEqual(events(run_dir, "continuation")[0]["from_segment"], last["segment"])
        run = state(run_dir)
        self.assertEqual(run["state"], "finished")
        self.assertEqual(len(run["jobs"]), 2)
        self.assertEqual(mgr.continuable(run_dir, self.identity), (False, "the run there finished"))
        self.assertEqual(mgr.default_run_dir(self.work, self.peers, self.identity),
                         (self.work / f"{self.base.name}-2", False))

    def test_continuation_reloads_the_measured_acquisition(self):
        run_dir, _ = self.stopped_run()
        with open(run_dir / "segments.jsonl", "a") as handle:
            handle.write(json.dumps(dict(event="grow", wanted=20, gained_slots=16, acquisition_s=12.5)) + "\n")
            handle.write(json.dumps(dict(event="grow", wanted=40, gained_slots=0, acquisition_s=20.0)) + "\n")
            handle.write(json.dumps(dict(event="grow", wanted=40, gained_slots=0, blocked_s=21.0)) + "\n")
        m = self.manager(FakeCluster(), run_dir, continuation=True)
        self.addCleanup(m.unlock)
        self.addCleanup(m.records.close)
        self.addCleanup(m.log.close)
        self.assertEqual(m.acquisition_s, 12.5)       # a grant measures the latency; a failed attempt does not

    def test_changed_scripts_start_in_a_directory_of_their_own(self):
        run_dir, _ = self.stopped_run()
        (self.work / "in.md").write_text("# md script, edited\n")
        identity = mgr.run_identity(self.peers, self.work)
        ok, why = mgr.continuable(run_dir, identity)
        self.assertFalse(ok)
        self.assertIn("run identity differs", why)
        self.assertEqual(mgr.default_run_dir(self.work, self.peers, identity),
                         (self.work / mgr.run_dir_base(self.peers, identity), False))
        self.assertEqual(mgr.default_run_dir(self.work, self.peers, self.identity), (run_dir, True))

    def test_a_run_without_a_verified_pair_or_with_a_running_manager_is_not_continued(self):
        run_dir, _ = self.stopped_run()
        m = self.manager(FakeCluster(), run_dir, continuation=True)        # holds the lock
        self.assertEqual(mgr.continuable(run_dir, self.identity),
                         (False, "another mscouple manager is running there"))
        with self.assertRaises(SystemExit) as ctx:
            self.manager(FakeCluster(), run_dir)
        self.assertIn("another mscouple manager is running", str(ctx.exception))
        self.assertEqual(mgr.default_run_dir(self.work, self.peers, self.identity),
                         (self.work / f"{self.base.name}-2", False))
        m.unlock()
        m.log.close()
        m.records.close()
        for path in run_dir.glob("seg*/*.restart"):
            path.unlink()
        self.assertEqual(mgr.continuable(run_dir, self.identity),
                         (False, "it holds no verified checkpoint pair"))

    def test_concurrent_starts_claim_separate_directories(self):
        # two array tasks of one identity starting at once: both see no directory, the second
        # to lock moves on instead of dying
        first = mgr.claim_run_dir(self.work, self.peers, self.identity)
        second = mgr.claim_run_dir(self.work, self.peers, self.identity)
        self.assertEqual((first[0], first[1]), (self.base, False))
        self.assertEqual((second[0], second[1]), (self.work / f"{self.base.name}-2", False))
        managers = [make_manager(path, FakeCluster(), workdir=self.work, peers=peers(), lock=fd)
                    for path, _, fd in (first, second)]
        for m in managers:
            self.assertTrue(mgr.run_dir_locked(m.run_dir))
            m.unlock()
            m.log.close()
            m.records.close()

    def test_interleaved_sweep_members_continue_their_own_runs(self):
        other = [dict(p, args=p["args"] + ["-var", "seed", "2"]) if p["name"] == "md" else p for p in peers()]
        run_dir, _ = self.stopped_run()                                    # member A checkpointed
        identity_b = mgr.run_identity(other, self.work)
        dir_b, continuing = mgr.default_run_dir(self.work, other, identity_b)
        self.assertEqual(continuing, False)
        self.assertNotEqual(dir_b.name, run_dir.name)                     # member B has its own name
        dir_b.mkdir()
        (dir_b / "run.json").write_text(json.dumps(dict(identity=identity_b, state="finished")))
        self.assertEqual(mgr.default_run_dir(self.work, self.peers, self.identity), (run_dir, True))

    def test_a_run_in_the_name_before_the_identity_entered_it_is_continued(self):
        run_dir, _ = self.stopped_run()
        legacy = self.work / "mscouple-md-dpd"
        run_dir.rename(legacy)
        run = state(legacy)
        for entry in run["verified"]:
            entry["checkpoints"] = {k: v.replace(run_dir.name, legacy.name) for k, v in entry["checkpoints"].items()}
        (legacy / "run.json").write_text(json.dumps(run))
        for path in legacy.glob("seg*/*.checkpoint.json"):
            ck = json.loads(path.read_text())
            ck["restart"] = ck["restart"].replace(run_dir.name, legacy.name)
            path.write_text(json.dumps(ck))
        self.assertEqual(mgr.default_run_dir(self.work, self.peers, self.identity), (legacy, True))

    def test_named_run_directory(self):
        from mscouple import launch
        fresh, continuing, fd = launch.choose_run_dir("results_x", self.peers, workdir=self.work)
        self.assertEqual((fresh, continuing), (self.work / "results_x", False))
        self.assertTrue(mgr.run_dir_locked(fresh))
        os.close(fd)
        run_dir, _ = self.stopped_run()
        path, continuing, fd = launch.choose_run_dir(run_dir.name, self.peers, workdir=self.work)
        self.assertEqual((path, continuing), (run_dir, True))
        os.close(fd)
        (self.work / "other").mkdir()
        (self.work / "other" / "notes.txt").write_text("x")
        with self.assertRaises(SystemExit) as ctx:
            launch.choose_run_dir("other", self.peers, workdir=self.work)
        self.assertIn("cannot be continued: it holds no run state", str(ctx.exception))
        path, continuing, fd = launch.choose_run_dir(None, self.peers, workdir=self.work)
        self.assertEqual((path, continuing), (run_dir, True))
        with self.assertRaises(SystemExit):                                  # held: a second start is refused
            launch.choose_run_dir(run_dir.name, self.peers, workdir=self.work)
        os.close(fd)


if __name__ == "__main__":
    unittest.main()
