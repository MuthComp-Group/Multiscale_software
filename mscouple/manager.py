#!/usr/bin/env python3
"""Run two coupled LAMMPS peers through driver.py and reallocate the CPU peer's
ranks from the run's own telemetry.

Users do not call this module directly; `python -m mscouple` parses an
mpirun-style command line into two peers and hands them to `Manager`. Each
peer is a dict with its name, rank count (None for the malleable peer when the
user wrote `-np auto`), the LAMMPS shared library the driver should load, the
mpirun options of its app context, and its LAMMPS arguments (which contain
`-in SCRIPT`). Exactly one peer is malleable; the other, normally the
accelerator peer, keeps its rank count.

Nothing is configured by the user. The rank ceiling is the slots of the batch
allocation (SLURM or PBS), or outside a batch system the node's SMT-capable
cores, minus the fixed peer's ranks. The starting count is the user's `-np N`,
or else the first node's share of that ceiling, from which the controller
grows the peer when the model says added ranks pay. The manager pins itself
to one core of the first node while it runs (allocation.manager_core): a core
beyond the node's slots when there is one, else the last core, whose slot a
derived start leaves free (first-node slots - fixed ranks - 1; on a single
node the ceiling too); mpirun is started from a thread with the previous CPU
set, so the ranks keep their own binding. The telemetry window
is re-derived to about one second of wall time from the cycle time the next
segment is expected to run at (the controller's prediction at a new count,
else the measured one), and the cost-model floor is fitted online by the
controller. Segment boundaries are placed only when the controller proposes a
change, plus one same-rank null relaunch, placed once the controller first
reports stationary telemetry, that verifies the script survives
checkpoint/replay before any rank change is made.

Rank counts follow the CPU peer's processor grid. Once its driver reports the
box, the ghost cutoff and the factors its `processors` command pins, the
candidate counts are those grid.py finds grid-good up to the reachable
ceiling (LAMMPS's minimum-surface grid, whole nodes preferred), and the
controller chooses among them. The start is launched before the box is
known, but literal pinned factors (and those from -var values or the
script's index and string variables) are read from the CPU peer's script
text first (driver.script_processors), so a derived start that cannot keep
them starts at the largest count at or below it that can (owner decision 2;
pinned_start); only factors the text cannot tell wait for the driver's
status. A derived start that is not a candidate is left for the best
candidate below it (start_snap) once that is needed or pays (P0.3): at the
first stationary hold after the null relaunch when the start breaks the
pinned factors the status reports, or when the controller's fastest
predicted count is that candidate and its saving over the horizon repays
the boundary; otherwise with the next safety boundary, whose relaunch is
paid for anyway, once the controller predicts the candidate no slower (a
decided change lands on a candidate in any case); never while the controller
wants more ranks, as when it holds at the ceiling for want of slots (a
return to the start, a revert or the controller's return to the count a
probe left, re-arms this). That move is written to
decisions.jsonl as a release of the manager's marked start_snap: a correction
of the manager's own launch count onto the candidate set (pinned processors
factors respected where a compatible count exists), not a change predicted
faster, so the controller measures the new count but neither verifies nor
reverts the move nor bans below it; the user's `-np N` is kept (with a log
note). The controller also receives the geometry (box, ghost cutoff, pinned
factors) for its rollover shape and the node size. A pick the slots held cannot place becomes
the best candidate at or below them, and a scheduled count is moved to a
candidate. Whenever a driver fitted the user's `processors` command to its
rank count, its notice is copied into manager.log.

Mechanics per segment: one MPMD mpirun of both drivers runs the user's
scripts; the manager tails the two peers' telemetry files by offset, consults
the controller in process (controller.Controller) after each new window, and
on a proposed change asks both drivers to stop at a coupling cycle ahead of
them. Once the controller reports converged, stationary telemetry the
consults back off exponentially (the controller still reads every window);
non-stationary telemetry or a new segment re-arms them. A controller error
is taken as a hold and also backs the consults off, so a persistent fault
does not cost a failed consult per window. The stop is
placed from the peers' cycle re-read after the controller (and any slot
acquisition) returned: two windows and one cycle past it (plan_stop), so a
slow decision never lands behind the drivers and costs no extra cycles at the
old count. The two drivers agree on the stop through the coupling itself; a
stop they could not agree on in time is reported "declined" in their status,
they run on, and the manager issues a fresh stop. Both drivers write restart
and checkpoint at that cycle and exit; the manager verifies the pair and
relaunches with `--resume` and the new rank count. A thread waits on mpirun,
so its exit is stamped without poll lag. Once both peers of the new segment
complete an exchange, the boundary's full cost is measured from the drivers'
phase stamps (first peer at the stop cycle to last peer past its first
exchange, less that chunk's compute) and handed to the controller as
measured, the largest per (node count, launch path). Records go to
segments.jsonl (segments with their hosts, node count and per-host solver
time, transitions, grows, null relaunches, watchdog firings, retries, final
boundaries, continuations, removed restarts) and the controller's
decisions.jsonl; the manager's own log is manager.log.

Inside a SLURM job the ceiling is not fixed at the job's own slots. The
controller is offered the slots held plus what the job's partition offers:
whole idle nodes without GPUs, and spare cores of partly used nodes without a
free GPU. When its pick exceeds the slots held, elastic.py adds whole idle
nodes first, then spare cores, through extra jobs that must start promptly
(spare cores for all the slots are asked for alongside whole idle nodes, and
the first to start is kept), and cancels such jobs at a boundary once
released ranks no longer need them (see elastic.py). A job can therefore
reserve only the accelerator node and grow into idle resources of the
cluster.
Each consult also describes a boundary onto new nodes (P1.1): the node count it
would run on and its launch path, which no boundary may have measured yet,
and the acquisition time (the slowest measured in the run, else the pool's
declared bound). The
developer option `--no-grow` (`grow=False`) keeps the run on the job's slots.

Time limits and failures (P0.5). Inside a SLURM job the job's end comes from
squeue (allocation.JobEnd, polled once a minute). The horizon the controller
weighs a change against is the exchanges left in the run in progress or
before the job's end less a reserve (three times the slowest measured
checkpoint, at least the watchdog's floor), and once the job's end comes
within reach a final boundary is placed so that its checkpoint completes
inside that reserve; the run then stops without a relaunch. A satellite
asks for the job's time left, rounded up to whole minutes; one the closed
loop asks for adds a floor of the run's time left at the count held
(satellite_need_s), so Slurm may start it with a shorter limit. One whose
limit ends before the job's is left the same way, at a boundary whose
checkpoint completes inside the reserve before its end, and the run
continues at the best candidate the remaining slots place (a forced release
in the controller's history); a relaunch is not put onto a satellite that
ends before the segment could reach a stop (leave_expiring), and a blocking
wait for a satellite ends before the job's or a satellite's end needs the
poll loop (growth_deadline). A boundary
after which a relaunch could not reach its own final boundary ends the run
the same way. SIGTERM or SIGUSR1 to the manager places that stop at the
earliest safe cycle. A segment that shows no progress (no telemetry window,
no status rewrite) for max(30 s, 20 windows) inside a coupled run, or for
three checkpoints at a stop or outside a coupled run once the drivers write
a status per uncoupled chunk (their cadence known from an earlier segment;
the watchdog is off there before), or whose mpirun fails, is terminated and
relaunched once per boundary from the last verified checkpoint pair. A
relaunch is timed from its launch against the startup measured for its
launch path and node count (a new path or node count is allowed the replay
measured elsewhere plus the prior; before any relaunch is measured, a
launch over satellites is allowed the first segment's time to its first
coupled window plus the prior). The first segment at a new count that
fails is retried at the count that ran up to the pair (stored in run.json
for a continuation), and that count is banned in the controller when the
failure came before its first coupled window or repeats, unless a host
took the blame or the launch path is the suspect. On a launch over
satellites whose mpirun failed, the host the failure names is blacklisted,
or, when none is named or the manager ended a hang, the retry runs on the
job's own nodes. Growth is turned off for the run when a launch over
satellites fails naming no host, or stalls, before its first coupled
window while none has reached one, and at the second launch over
satellites that stalls or fails naming a host before its first coupled
window, so a node class where every launch fails at start-up is not
tried node after node; once a launch over satellites has worked, a second
such failure that names a host keeps the satellites held and only stops
adding more (retry_segment). A growth that stood but missed its predicted
cycle while the rest of the cycle outside the pair compute rose by a
material share of it, or the pair work (ranks x Pair time) rose as slower
cores make it (the controller's comm excess, action "replace"), or any
growth whose added hosts include one whose ranks take at least 7% longer
per atom for the pair interactions than those of every host held before
(slow_core_finding, every consult; the controller weighs it at the
growth's verification, owner 2026-10-30), has
the satellites its boundary added
blamed: the hosts whose ranks' own Pair time per atom or Comm time stands
out, when the fix writes them per host, else a host whose node class the
segment before did not run, marked in the pool with its class (no node of
that kind is offered again), else the hosts alone (lay_blame); the blamed
hosts' slots are acquired anew while the run goes on, and at the
boundary the count is relaunched on the replacement with the blamed
satellites cancelled, or, when one satellite holds other hosts too, with
the blamed hosts alone leaving it (replacement_ready, finish_replacement;
a site that refuses that shrink gets the replacement given up); when the
boundary added none, or no slots come, the measurement stands. The
replacement is then compared with the blamed segment at the same count
(over more of its windows while the comparison is inconclusive, on all of
them once its segment ends): no faster, and the blame is refuted, its
hosts and classes returning to the pool; slower than the count the growth left and than the blamed
hosts with an excess of its own, and its own hosts are blamed while the
controller undoes the growth without a ban (settle_replacement). Blames
last for the run only; nothing is kept between runs. A segment whose
peers reached their stop (or the script's end) before mpirun failed or
hung at teardown keeps its result. While the
count holds, a safety boundary every 30 to 60 minutes (the measured
transition cost at 1% of wall time; longer for a relaunch above 36 s), at
the count held unless the start snap or the probe rides on it, bounds what
a failure can lose, waiting while the controller verifies
a change and skipped once the work since the last boundary plus the run's
remaining work fits within that bound; before the null relaunch the first
one is the null relaunch. A safety boundary's relaunch is paid for anyway,
so two moves that need no boundary of their own ride on it: the start
snap (above) and, otherwise, the controller's probe of the release
direction (fold_probe; owner decision of 2026-10-08): a run that holds a
count no measurement lies below, typically a start at the ceiling, never
predicts a release faster, so the relaunch moves to the largest allowed
count whose pair with the count running spans MIN_RELATIVE_SPREAD (about
0.77 of it, the nearest count that identifies a fit) when the controller
predicts it no slower, and the controller decides the next move from the
count measured there. A converged hold that names a probe predicts no
count below faster, so an unpinned start snap is not folded with it and
the probe, which lands on a candidate, replaces it; a start that breaks
pinned factors snaps first, on a boundary of its own. A
change whose verification segment a final, safety or continued boundary cut
short is written again into the controller's history when the next segment
runs at its count (carry_verification), so it is still verified. Only
the restarts of the last two verified boundaries are kept. run.json holds
the run's identity (a hash of the scripts, the files and environment
variables they read, and the LAMMPS options), its state and its verified
boundaries; launch.py continues an unfinished run from it (continuable,
claim_run_dir: the default directory is named after the identity, and a
start that cannot lock a candidate takes the next), and a lock keeps two
managers out of one run directory.

A fixed schedule (`boundaries`, `ranks_at`) replaces the controller for
mechanism tests. A scheduled count above the slots held is acquired from the
pool while the segment before its boundary runs; a short grant lowers that
boundary's count to the slots held, and no segment is launched with more
ranks than a batch allocation holds. A scheduled stop binds the peers from
its launch on, so a job's end is honoured only while no scheduled stop is
pending, and a fixed schedule places no safety boundaries. Standard library
only.
"""

import hashlib
import inspect
import json
import math
import os
import pathlib
import re
import signal
import socket
import statistics
import subprocess
import sys
import threading
import time

from . import allocation, elastic

HERE = pathlib.Path(__file__).resolve().parent
DRIVER = HERE / "driver.py"

# Internal settings; derived or fixed by design, not exposed to users.
INITIAL_WINDOW = 20        # cycles, until the first segment measures the cycle time
WINDOW_TARGET_S = 1.0      # wall time one telemetry window should span
FIRST_CONSULT_WINDOW = 2   # the first window of a segment is the post-launch transient
# Largest consult interval once the controller reports convergence: a bound on
# the reaction lag to drift (about a minute at the one-second window), not a
# tuning value; the controller reads every window in between, so no data is lost.
BACKOFF_MAX_WINDOWS = 64
POLL_S = 0.5
# Time limits and failures: safety bounds and declared rates, not tuning values.
# The watchdog takes a segment as hung after this much silence (no telemetry
# window, no status rewrite), or WATCHDOG_WINDOWS windows when that is longer;
# a healthy segment writes both once per window, about once a second.
WATCHDOG_MIN_S = 30.0
WATCHDOG_WINDOWS = 20
KILL_WAIT_S = 10.0          # after terminate(), before kill()
# One checkpoint (restart write, flush, exit) may take up to this many times the
# slowest one measured, as on a contended shared filesystem; it sizes the reserve
# before the job's end and the silence allowed while the peers write output.
RESERVE_FACTOR = 3
# Upper bound for a checkpoint or relaunch not yet measured (a few GB of restart
# at the ~0.1 GB/s of a busy NFS server); used only until the first boundary.
CHECKPOINT_PRIOR_S = 60.0
# Safety boundaries while the count holds: their cost stays below this fraction
# of wall time, and at most SAFETY_MAX_S of work (at least SAFETY_MIN_S apart)
# is exposed to a failure.
SAFETY_OVERHEAD = 0.01
SAFETY_MIN_S = 1800.0
SAFETY_MAX_S = 3600.0
RETAINED_BOUNDARIES = 2     # verified restart pairs kept on disk
STATE_VERSION = 1           # run.json layout


SATELLITE_PATH = "hostfile-ssh"     # the launch path of a segment that reaches satellite nodes
# optional consult keywords (P1.1; grid_counts, the balance count, 2026-11-02)
CONSULT_EXTRAS = ("new_nodes", "launch_path", "acquisition_s", "grid_counts")


def duration_text(seconds):
    """'95 s' below ten minutes, else '30 min': wall times for manager.log."""
    return f"{seconds:.0f} s" if seconds < 600 else f"{seconds / 60:.0f} min"


def grid_module():
    """grid.py (candidate rank counts from the processor grid), imported on first use."""
    from . import grid
    return grid


def driver_module():
    """driver.py's text helpers (script scanning); its module level imports the standard library only,
    and the lammps and mpi4py modules are imported only inside a running driver."""
    from . import driver
    return driver


def pins_allow(n, pins, dimension=3):
    """True when some px x py x pz = n grid keeps the pinned processors factors (None: free).

    The box-independent part of procmap: the pinned factors must divide n,
    and equal it when all three are pinned; a 2d box needs Pz = 1.
    """
    pins = [p if p else None for p in (list(pins or []) + [None] * 3)[:3]]
    if dimension == 2:
        if pins[2] not in (None, 1):
            return False
        pins[2] = 1
    product = 1
    for p in pins:
        product *= p or 1
    return n == product if all(pins) else n % product == 0


def pins_text(pins):
    """'2 * *' for the log."""
    return " ".join("*" if p is None else str(p) for p in pins)


def new_controller(run_dir, cpu_peer, acc_peer, accelerated=False):
    """The in-process decision maker (controller.Controller), imported on first use; accelerated for
    GPU-node growth (the malleable peer runs on GPUs)."""
    from .controller import Controller
    if accelerated:
        return Controller(run_dir=run_dir, cpu_peer=cpu_peer, acc_peer=acc_peer, min_ranks=1, accelerated=True)
    return Controller(run_dir=run_dir, cpu_peer=cpu_peer, acc_peer=acc_peer, min_ranks=1)


# mpirun's own mapping directives (Open MPI 4 and 5, Hydra): with a value, and without one
MAPPING_VALUE_OPTIONS = ("--map-by", "-map-by", "--rankfile", "-rankfile", "-rf", "--npernode", "-npernode",
                         "--ppr", "-ppr", "-ppn", "--ppn")
MAPPING_FLAGS = ("--bynode", "-bynode", "--byslot", "-byslot", "--bycore", "-bycore")


def without_mapping(opts):
    """The user's mpirun options without their mapping directives (--map-by X, a rankfile, ...).

    GPU-node growth places every rank itself over several nodes (a hostfile
    of one rank per line, Manager.placement, mapped by --map-by seq); a
    mapping of the user's would contradict it. Binding options stay.
    """
    out, skip = [], False
    for opt in opts:
        if skip:
            skip = False
            continue
        if opt in MAPPING_VALUE_OPTIONS:
            skip = True
            continue
        if opt in MAPPING_FLAGS or any(opt.startswith(o + "=") for o in MAPPING_VALUE_OPTIONS):
            continue
        out.append(opt)
    return out


# ----------------------------------------------------------------------------- derivations

def derive_window(cycle_ms, target_s=1.0, lo=10, hi=200):
    """Telemetry window in coupling cycles spanning about target_s of wall time."""
    if not cycle_ms or cycle_ms <= 0:
        return 20
    return int(min(hi, max(lo, round(1000.0 * target_s / cycle_ms))))


def plan_stop(fresh_cycle, window, latency_s, cycle_s, horizon=None):
    """(stop cycle or None, margin, reason) for a boundary requested now.

    fresh_cycle is the peers' largest cycle read after the controller and any
    slot acquisition returned; latency_s is the wall time since that fresh
    read; cycle_s is the latest window's wall time per coupling cycle. A
    driver reads the control file only between chunks (and before its
    first), at most one window apart, and writes its status right after the
    read that ends a chunk, so at the fresh read every driver is at most one
    window past its status and its first control read after the write comes
    at most two windows past fresh_cycle, plus what it ran during latency_s.
    The stop is therefore placed two windows
    past the fresh cycle plus ceil(latency_s / cycle_s) + 1 cycles (one
    window more when no cycle time is known); the ceiling also absorbs a
    status written up to a cycle after its control read. The consult and
    acquisition time before the fresh read is already inside fresh_cycle and
    is not added again. A stop beyond `horizon`, the exchanges left in the
    run in progress (cut at the job's end, Manager.horizon), is refused.
    """
    if cycle_s and cycle_s > 0:
        margin = math.ceil(max(latency_s, 0.0) / cycle_s) + 1
    else:
        margin = window + 1
    stop = fresh_cycle + 2 * window + margin
    if horizon is not None and stop - fresh_cycle > horizon:
        return None, margin, (f"stop cycle {stop} lies beyond the {horizon} exchanges left in this run "
                              f"(or before the job's end)")
    return stop, margin, ""


def saving_after_acquisition(lcb_ms, assumed_ms, fresh_ms):
    """A growth's saving per exchange at its lower bound, once the windows of its acquisition are read.

    The bound (lcb_ms) rests on the step the decision took for the count
    running (assumed_ms). The run went on while the satellite started; when
    the windows of that time run faster (fresh_ms, their median), the move
    saves that much less, and the bound loses the difference. Slower windows
    leave it as it was (a growth is not made more attractive after the
    fact). E3's twentieth job decided 242 -> 374 on a 21-window regime of a
    slowdown on the GPU node (10.11 ms; bound 1.26 ms) that had passed when
    the satellite started (14 windows at 8.08 ms): the bound falls to
    -0.77 ms and the run holds at 242. Without fresh windows, or without the
    decision's numbers, the bound is returned as it was. cluster/e3_replay.py
    applies this function to the runs it replays (2026-11-05).
    """
    if not _number(lcb_ms) or not _number(assumed_ms) or not fresh_ms:
        return lcb_ms
    return lcb_ms - max(0.0, assumed_ms - statistics.median(fresh_ms))


def latest_cycle_s(rows):
    """Smallest wall time per cycle in the peers' latest telemetry windows, None without one."""
    values = [r[-1].get("cycle_ms_mean") for r in rows.values() if r]
    values = [v / 1000.0 for v in values if v and v > 0]
    return min(values) if values else None


# Driver phase stamps (epoch seconds) of a segment's status and a boundary's checkpoint.
STATUS_PHASES = ("t_start", "t_imports", "t_lammps_open", "t_replay_done", "t_first_exchange")
CHECKPOINT_PHASES = ("t_stop_reached", "t_restart_written", "t_exit")


def status_hosts(statuses):
    """{peer: {host: ranks}} from the drivers' statuses."""
    return {name: dict(st["hosts"]) for name, st in statuses.items() if st and st.get("hosts")}


def node_count(hosts):
    return len({h for per_peer in hosts.values() for h in per_peer})


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


class HostSolverSum:
    """Running form of host_solver: windows are added one at a time, in constant memory per host."""

    def __init__(self):
        self.windows = 0          # windows that carried solver_by_host
        self.first, self.rest = {}, {}

    def add(self, row):
        hosts = row.get("solver_by_host")
        if not isinstance(hosts, dict):
            return
        self.windows += 1
        sums = self.first if self.windows == 1 else self.rest
        weight = row.get("cycles") if _number(row.get("cycles")) and row.get("cycles") > 0 else 1
        for host, value in hosts.items():
            if not isinstance(value, dict) or not (_number(value.get("solver_ms_mean"))
                                                   and _number(value.get("solver_ms_max"))):
                continue
            acc = sums.setdefault(host, {"weight": 0.0, "mean": 0.0, "max": 0.0, "windows": 0,
                                         "timed": 0.0, "timers": dict.fromkeys(HOST_TIMERS, 0.0), "pair_sq": 0.0})
            acc["weight"] += weight
            acc["mean"] += weight * value["solver_ms_mean"]
            acc["max"] += weight * value["solver_ms_max"]
            acc["windows"] += 1
            acc["ranks"], acc["atoms"] = value.get("ranks"), value.get("atoms")
            if all(_number(value.get(key)) for key in HOST_TIMERS):
                acc["timed"] += weight
                for key in HOST_TIMERS:
                    acc["timers"][key] += weight * value[key]
                acc["pair_sq"] += weight * value["pair_ms_mean"] ** 2

    def result(self):
        sums = self.rest if self.windows > 1 else self.first
        out = {}
        for host, acc in sums.items():
            out[host] = {"ranks": acc["ranks"], "solver_ms_mean": round(acc["mean"] / acc["weight"], 4),
                         "solver_ms_max": round(acc["max"] / acc["weight"], 4), "atoms": acc["atoms"],
                         "windows": acc["windows"]}
            if acc["timed"] == acc["weight"]:
                out[host].update({key: round(v / acc["weight"], 4) for key, v in acc["timers"].items()})
                if acc["windows"] > 1:
                    # the error of the mean Pair time from its scatter over the windows (slow_cores)
                    mean = acc["timers"]["pair_ms_mean"] / acc["weight"]
                    scatter = max(acc["pair_sq"] / acc["weight"] - mean * mean, 0.0)
                    out[host]["pair_ms_se"] = round(math.sqrt(scatter / (acc["windows"] - 1)), 4)
        return out


# the per-host Timer means of solver_by_host (fix builds from 2026-10-26 on)
HOST_TIMERS = ("pair_ms_mean", "pair_ms_max", "comm_ms_mean", "comm_ms_max")


def host_solver(rows):
    """{host: {ranks, solver_ms_mean, solver_ms_max, atoms, windows[, HOST_TIMERS]}} of one peer's segment.

    Each monitor window's optional solver_by_host (fix mui) holds,
    per host, the mean and maximum over its ranks of each rank's window
    solver mean, and in builds from 2026-10-26 on the same for the Pair and
    Comm timers. The segment's value is their cycle-weighted mean over the
    steady windows; the first, post-launch window is dropped when others
    exist, as in summarize. ranks and atoms are the last window's; the timer
    means only when every window carried them, with pair_ms_se, the error
    of the mean Pair time from its scatter over two or more windows. {} when
    the fix writes no hosts (an older build). The manager keeps the running
    form (HostSolverSum) in each MonitorTail.
    """
    sums = HostSolverSum()
    for row in rows:
        sums.add(row)
    return sums.result()


def slow_hosts(by_host, suspects, reference, cycle_ms, comm=True):
    """(hosts, test, numbers): the suspects a segment's per-host Timer means name, else ([], None, numbers).

    by_host: host_solver of the CPU peer's segment; suspects: the hosts a
    boundary added; reference: hosts measured before it that the segment
    also ran on (names short or full). The ranks synchronize every step, so
    the hosts' solver times agree and cannot name a slower node, but their
    ranks' Timer means can. The Pair timer holds no waiting: a suspect
    whose Pair time per atom (pair_ms_mean x ranks / atoms) lies at least
    PAIR_WORK_RISE above every reference host's has slower cores (test
    "pair"; E3: an EPYC 7713P node beside Xeon 8358 and EPYC 9654 nodes,
    its cores about a third slower). Otherwise a suspect whose ranks' mean
    Comm time lies at least COMM_EXCESS_SHARE of the cycle above every
    reference host's sits on a slower network path (test "comm"; E3: two
    EPYC 7543 nodes, 2-5 ms more Comm per cycle); the other hosts' ranks
    wait for slower cores in their own Comm time, so slower cores never
    raise their host's Comm above the rest. numbers: per host its Pair time
    per 1,000 atoms, its ranks' mean Comm time and mean Pair time per cycle
    (with that mean's error, when known). None is named without those
    numbers for every suspect and one reference host (a fix build before
    2026-10-26 writes no host timers), or without the cycle. comm False:
    the Pair test alone, which needs no cycle (slow_cores).
    """
    from .controller import COMM_EXCESS_SHARE, PAIR_WORK_RISE
    numbers = {}
    for host, v in (by_host or {}).items():
        if isinstance(v, dict) and all(_number(v.get(k)) for k in ("pair_ms_mean", "comm_ms_mean", "ranks", "atoms")) \
                and v["atoms"] > 0:
            numbers[str(host).split(".", 1)[0]] = {
                "pair_ms_per_katom": round(1000.0 * v["pair_ms_mean"] * v["ranks"] / v["atoms"], 4),
                "comm_ms": round(v["comm_ms_mean"], 4), "pair_ms": round(v["pair_ms_mean"], 4),
                **({"pair_ms_se": v["pair_ms_se"]} if _number(v.get("pair_ms_se")) else {})}
    suspects = [str(h).split(".", 1)[0] for h in suspects]
    reference = [h for h in (str(r).split(".", 1)[0] for r in reference) if h in numbers and h not in suspects]
    if not reference or not suspects or any(h not in numbers for h in suspects) or (comm and not _number(cycle_ms)):
        return [], None, numbers
    bar = (1.0 + PAIR_WORK_RISE) * max(numbers[h]["pair_ms_per_katom"] for h in reference)
    named = [h for h in suspects if numbers[h]["pair_ms_per_katom"] >= bar]
    if named or not comm:
        return named, ("pair" if named else None), numbers
    bar = max(numbers[h]["comm_ms"] for h in reference) + COMM_EXCESS_SHARE * cycle_ms
    named = [h for h in suspects if numbers[h]["comm_ms"] >= bar]
    return named, ("comm" if named else None), numbers


def slow_cores(by_host, suspects, reference, balanced=False):
    """The suspects with slower cores, and the cycle replacing them saves; None when none is named.

    balanced: the driver gave the hosts' ranks atoms in proportion to their
    speed in this segment (driver.balance_hosts, the status's host_balance),
    so their mean Pair times per cycle agree and no host holds the step back
    alone. Replacing the named hosts then adds the speed they lack to the
    whole: the saving is the Pair time per cycle times the share of the
    peer's speed (ranks / Pair time per atom, summed over hosts) the
    replacement adds, a replacement as fast as the slowest host held.

    The Pair test of slow_hosts alone, for every growth that added hosts
    (Manager.slow_core_finding, owner 2026-10-30): a suspect whose ranks
    take at least PAIR_WORK_RISE longer per atom for the pair interactions
    than those of every reference host. The Pair timer holds no waiting, so
    the test needs no cycle prediction and names slower cores after a step
    of any size, where the cycle cannot show them. The Comm test stays with
    a comm excess: after a growth that met its prediction the faster hosts'
    ranks wait for the slower ones in their own Comm time, and it would name
    the faster. Over E3's jobs 15 and 16 (2026-10-27) clean hosts lay within
    3% of the base node's Pair time per atom and EPYC 9654 nodes 6-8% below
    it, while the EPYC 7713P node lay 34% above. The ranks synchronize every
    step, so every cycle waits for the slowest ranks' Pair time: the saving
    is the named hosts' longest mean Pair time per cycle less the longest
    of the other hosts' (the replacement assumed no slower than those), its
    error from the two means' errors (pair_ms_se). A suspect that ran no
    rank of the CPU peer (a held slot the count leaves unused) slows
    nothing and is left out. Returns dict(hosts, saving_ms, se_saving_ms,
    per_katom, reference_per_katom, pair_rise, host_times), None without a
    named host or a positive saving.
    """
    ran = {str(h).split(".", 1)[0] for h in (by_host or {})}
    named, _, numbers = slow_hosts(by_host, [h for h in suspects if str(h).split(".", 1)[0] in ran], reference,
                                   None, comm=False)
    others = [h for h in numbers if h not in named]
    if not named or not others:
        return None
    slow = max(named, key=lambda h: numbers[h]["pair_ms"])
    fast = max(others, key=lambda h: numbers[h]["pair_ms"])
    held = [h for h in (str(r).split(".", 1)[0] for r in reference) if h in numbers and h not in named]
    per_katom = max(numbers[h]["pair_ms_per_katom"] for h in named)
    ref = max(numbers[h]["pair_ms_per_katom"] for h in held)
    if balanced:
        saving, se_saving = balanced_saving(by_host, numbers, named, ref)
    else:
        saving = numbers[slow]["pair_ms"] - numbers[fast]["pair_ms"]
        se_saving = math.hypot(numbers[slow].get("pair_ms_se") or 0.0, numbers[fast].get("pair_ms_se") or 0.0)
    if saving <= 0.0:
        return None
    return {"hosts": named, "saving_ms": round(saving, 4), "se_saving_ms": round(se_saving, 4),
            "per_katom": per_katom, "reference_per_katom": ref, "pair_rise": round(per_katom / ref - 1.0, 4),
            "host_times": numbers, "balanced": bool(balanced)}


def balanced_saving(by_host, numbers, named, ref_per_katom):
    """(saving, its error) in ms per cycle of replacing the named hosts after a host balance (slow_cores).

    With the ranks' atoms in proportion to their hosts' speed, every rank's
    Pair time per cycle is T = work / speed, speed the sum over hosts of
    ranks / (Pair time per atom). Replacing the named hosts by hosts of the
    reference's Pair time per atom adds `deficit` to the speed, so T falls
    by T x deficit / (speed + deficit), T the longest host mean. The error
    follows from the named and reference hosts' Pair time errors
    (pair_ms_se, relative to pair_ms), to first order.
    """
    ranks = {str(h).split(".", 1)[0]: v.get("ranks") for h, v in (by_host or {}).items() if isinstance(v, dict)}
    if not all(_number(ranks.get(h)) for h in numbers):
        return 0.0, 0.0

    def rel(h):
        return (numbers[h].get("pair_ms_se") or 0.0) / numbers[h]["pair_ms"] if numbers[h]["pair_ms"] else 0.0
    speed = sum(ranks[h] / numbers[h]["pair_ms_per_katom"] for h in numbers)
    deficit = sum(ranks[h] * (1.0 / ref_per_katom - 1.0 / numbers[h]["pair_ms_per_katom"]) for h in named)
    if deficit <= 0.0:
        return 0.0, 0.0
    held = [h for h in numbers if h not in named and numbers[h]["pair_ms_per_katom"] == ref_per_katom]
    rel_ref = rel(held[0]) if held else 0.0
    se_deficit = math.hypot(math.sqrt(sum((ranks[h] / numbers[h]["pair_ms_per_katom"] * rel(h)) ** 2 for h in named)),
                            sum(ranks[h] for h in named) / ref_per_katom * rel_ref)
    t_pair = max(numbers[h]["pair_ms"] for h in numbers)
    return (t_pair * deficit / (speed + deficit),
            t_pair * speed / (speed + deficit) ** 2 * se_deficit)


def nodes_filled(total, slots):
    """Nodes of `slots` (per node, in placement order) that `total` ranks placed by slot occupy."""
    placed = 0
    for k, n in enumerate(slots):
        placed += n
        if placed >= total:
            return k + 1
    return max(1, len(slots))


def box_lengths(box):
    """(Lx, Ly, Lz) from a driver status's box {lo, hi}, None when absent or degenerate."""
    try:
        lengths = tuple(float(hi) - float(lo) for lo, hi in zip(box["lo"], box["hi"]))
    except (KeyError, TypeError, ValueError):
        return None
    return lengths if len(lengths) == 3 and all(math.isfinite(v) and v > 0 for v in lengths) else None


def brief(counts, keep=5):
    """'1, 2, 3, ..., 96, 126 (40 counts)' for a long candidate list."""
    counts = list(counts)
    if len(counts) <= 2 * keep + 2:
        return ", ".join(map(str, counts))
    return (", ".join(map(str, counts[:keep])) + ", ..., " + ", ".join(map(str, counts[-keep:]))
            + f" ({len(counts)} counts)")


def first_chunk_cycles(first_window, chunk_cycles=None):
    """Exchanges the first chunk of a resumed segment computed, as far as known.

    The CPU peer's first telemetry window spans `window` exchanges and may run
    past a short first chunk into the next run command; chunk_cycles, when
    known, is the longest first chunk over the peers and bounds it.
    """
    cycles = first_window["cycles"]
    return min(cycles, chunk_cycles) if chunk_cycles else cycles


def resumed_chunk_cycles(stop_status, window):
    """Exchanges in the first chunk after resuming from a peer's status at the stop, None if unknown.

    The resumed driver finishes the run in progress first, in chunks of one
    window, so its first chunk holds min(window, exchanges left in that run).
    With no exchange left the next run command begins, whose length is not in
    the status.
    """
    st = stop_status or {}
    every, total, done = st.get("every"), st.get("run_total_steps"), st.get("run_done_steps")
    if not every or total is None or done is None:
        return None
    left = (total - done) // every
    return min(window, left) if left >= 1 else None


LOOP_TIME = re.compile(r"^Loop time of ([0-9.eE+-]+) on \d+ procs? for (\d+) steps")


def loop_window(log_path, every):
    """A stand-in first window from a finished segment's LAMMPS log, None without one.

    A resumed segment shorter than its telemetry window writes no window (the
    fix drops a partial one at exit), yet its first chunk is still the first
    run in its log that held an exchange, and LAMMPS's loop time for that run
    is the chunk's compute without setup, as a window measures it.
    """
    path = pathlib.Path(log_path)
    if not every or not path.exists():
        return None
    for line in path.read_text(errors="replace").splitlines():
        m = LOOP_TIME.match(line)
        if m and int(m.group(2)) // every >= 1:
            cycles = int(m.group(2)) // every
            return {"cycles": cycles, "cycle_ms_mean": 1000.0 * float(m.group(1)) / cycles}
    return None


def first_window_basis(first_windows):
    """(peer, window) with the smaller first-window cycle time, (None, None) without one.

    first_windows maps each peer to its first telemetry window of the segment
    (or a loop-time stand-in). A peer that finished its setup first waits for
    the other at the first exchange, and that wait lands in its own cycle
    time; subtracting it as compute would understate the transition by the
    start skew. The later peer's first window holds little of that wait, and
    in lockstep both peers' cycle times are otherwise equal, so the smaller
    one is taken.
    """
    usable = {name: w for name, w in first_windows.items()
              if w and w.get("cycles") and w.get("cycle_ms_mean") is not None}
    if not usable:
        return None, None
    name = min(usable, key=lambda n: usable[n]["cycle_ms_mean"])
    return name, usable[name]


def transition_event(segment, checkpoints, statuses, first_window, launch_path, chunk_cycles=None):
    """The record of the boundary into `segment`, or None while it cannot be measured.

    checkpoints are the previous segment's per-peer checkpoints, statuses this
    segment's; first_window is the first telemetry window of this segment
    that stands for the first chunk's compute (first_window_basis) and
    chunk_cycles the exchanges of the longest first chunk over the peers when
    known. The span runs from the first peer reaching the stop cycle to the
    last peer completing the first chunk that held an exchange; the exchanges
    that chunk computed are not transition cost and are subtracted, clamped
    at zero. None until every peer's t_first_exchange and t_stop_reached
    exist.
    """
    if not first_window or not statuses or not all(statuses.values()):
        return None
    stops, firsts, phases = [], [], {}
    for name, st in statuses.items():
        ck = checkpoints.get(name) or {}
        ph = st.get("phases") or {}
        if ph.get("t_first_exchange") is None or ck.get("t_stop_reached") is None:
            return None
        stops.append(float(ck["t_stop_reached"]))
        firsts.append(float(ph["t_first_exchange"]))
        phases[name] = dict(ph, **{k: ck.get(k) for k in CHECKPOINT_PHASES})
    span = max(firsts) - min(stops)
    cycles = first_chunk_cycles(first_window, chunk_cycles)
    compute = cycles * first_window["cycle_ms_mean"] / 1000.0
    return dict(event="transition", segment=segment, cost_s=round(max(span - compute, 0.0), 4),
                stop_to_first_exchange_s=round(span, 4), first_chunk_compute_s=round(compute, 4),
                first_chunk_cycles=cycles, nodes=node_count(status_hosts(statuses)),
                launch_path=launch_path, phases=phases)


def wait_in_thread(proc):
    """(event, info): a thread waits on proc and stamps its exit code and wall time in info."""
    done, info = threading.Event(), {}

    def wait():
        try:
            info["code"] = proc.wait()
        finally:
            info["wall"] = time.time()
            done.set()
    threading.Thread(target=wait, name="mpirun-wait", daemon=True).start()
    return done, info


# ----------------------------------------------------------------------------- files

def read_json(path):
    path = pathlib.Path(path)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError:
        return None


def read_jsonl(path):
    path = pathlib.Path(path)
    if not path.exists():
        return []
    rows = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                break   # a partially written last line
    return rows


def last_jsonl_record(path, span=1 << 16):
    """The last complete JSON object of a JSONL file, read from its end; None without one."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - span))
            data = f.read()
    except OSError:
        return None
    for line in reversed(data.splitlines()):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            return row
    return None


class MonitorTail:
    """One peer's telemetry file of one segment, read by offset.

    The fix appends one JSON line per window. A poll reads only the bytes
    appended since the previous poll and consumes complete lines; a partly
    written last line waits for the next poll. The manager keeps what it
    uses (window count, first and latest windows, the running per-host
    solver sums and the busy/cycle sums of the steady windows), so time and
    memory per poll do not grow with the length of the run.
    """

    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.offset = 0
        self.count = 0
        self.first = self.last = None
        self.hosts = HostSolverSum()
        self.cycle_sum = self.busy_sum = 0.0   # cycle-weighted, windows after the post-launch one

    def poll(self):
        """Read what was appended; returns the number of new windows."""
        try:
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                data = f.read()
        except OSError:
            return 0
        end = data.rfind(b"\n") + 1
        if not end:
            return 0
        self.offset += end
        new = 0
        for line in data[:end].splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue       # a damaged complete line is skipped, the rest is read
            if isinstance(row, dict):
                self.add(row)
                new += 1
        return new

    def add(self, row):
        self.count += 1
        if self.first is None:
            self.first = row
        self.last = row
        self.hosts.add(row)
        cycles, cycle_ms = row.get("cycles"), row.get("cycle_ms_mean")
        busy = [row.get("solver_ms_max"), row.get("mui_work_ms_max", 0.0)]
        if self.count > 1 and _number(cycles) and _number(cycle_ms) and all(_number(v) for v in busy):
            self.cycle_sum += cycle_ms * cycles
            self.busy_sum += sum(busy) * cycles

    def edges(self):
        """[first window, latest window] (one entry for one window, none before the first)."""
        if self.first is None:
            return []
        return [self.first] if self.count == 1 else [self.first, self.last]


def write_json_atomic(path, rec):
    """Replace a JSON file in one step, so a reader sees the old or the new record, never part."""
    path = pathlib.Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(rec) + "\n")
    os.replace(tmp, path)


def write_control(run_dir, stop_at):
    write_json_atomic(run_dir / "control.json", {"stop_at_cycle": stop_at})


# ----------------------------------------------------------------------------- failures

class Progress:
    """When a segment last moved, for the watchdog: a new window of either peer or a rewritten status.

    `coupled` turns on at the first status that carries a coupling cycle.
    Before it (launch, replay, and uncoupled runs, which the driver runs as
    one chunk until the peer's cadence is known) a segment may show no
    progress at all. Where the segment is afterwards (inside a coupled run,
    at the stop, outside a coupled run) is read from each poll's statuses
    (Manager.watchdog_timeout).
    """

    def __init__(self, now):
        self.t, self.key, self.coupled = now, (0,), False

    def update(self, windows, statuses, now):
        """Seconds since the last progress, after taking in this poll's window count and statuses."""
        key = (windows,) + tuple((name, st.get("cycle"), st.get("wall"), st.get("finished"),
                                  bool(st.get("checkpoint")))
                                 for name, st in sorted(statuses.items()) if st)
        if key != self.key:
            self.key, self.t = key, now
        self.coupled = self.coupled or any(st and st.get("cycle") is not None for st in statuses.values())
        return now - self.t


FAILURE_WORDS = re.compile(r"error|exit|kill|signal|lost|abort|fail|terminat|unreachable|timed? ?out|"
                           r"refused|unable", re.IGNORECASE)
# Lines of Open MPI's daemon messages that name the node on a line of their own, without a
# failure word: '  Remote daemon: [[x,0],1] on node c02' ([node-died]), '  target node:  c02'
# ([no-connect]).
DAEMON_NODE = re.compile(r"^\s*(?:Remote daemon\s*:|target node\s*:)", re.IGNORECASE)


def failing_hosts(text, hosts):
    """Hosts among `hosts` that the error lines of an mpirun log name, in order of first mention.

    mpirun names the node of a failed rank or a lost daemon (Open MPI:
    '... on node c02 exited on signal 9', 'lost communication with a remote
    daemon', then '  Remote daemon: ... on node c02'; Hydra: 'c02: ...
    terminated'). Only the log's last 400 lines are read, without Open MPI's
    notices of components it skipped, which name every rank's node and end
    in '(ignored)' (on a node without a GPU, four per rank: 'unable to open
    mca_accelerator_cuda: libcuda.so.1 ...').
    """
    found = []
    for line in [line for line in text.splitlines() if not line.rstrip().endswith("(ignored)")][-400:]:
        if not FAILURE_WORDS.search(line) and not DAEMON_NODE.search(line):
            continue
        for host in hosts:
            if host not in found and re.search(rf"(?<![\w.-]){re.escape(host)}(?![\w-])", line):
                found.append(host)
    return found


# ----------------------------------------------------------------------------- continuation

def script_index(args):
    return args.index("-in") if "-in" in args else args.index("-i")


def script_path(peer, workdir):
    """The peer's input script, resolved against the working directory."""
    return (pathlib.Path(workdir) / peer["args"][script_index(peer["args"]) + 1]).resolve()


# Larger input files enter the run identity by size and modification time instead of
# content: a bound on the time hashing adds to every start (256 MiB is about a second).
IDENTITY_CONTENT_MAX_BYTES = 256 * 2 ** 20
IDENTITY_MAX_FILES = 256     # bound on the scripts and inputs followed (include cycles, huge inputs)


def lammps_vars(args):
    """{name: first value} of the -var / -v options of a LAMMPS command line."""
    out, k = {}, 0
    while k < len(args):
        if args[k] in ("-var", "-v") and k + 2 < len(args):
            out.setdefault(args[k + 1], args[k + 2])
            k += 3
            continue
        k += 1
    return out


def file_digest(path):
    """sha256 of a file's content, or its size and modification time when it is large."""
    st = path.stat()
    if st.st_size > IDENTITY_CONTENT_MAX_BYTES:
        return f"size {st.st_size} mtime_ns {st.st_mtime_ns}"
    return hashlib.sha256(path.read_bytes()).hexdigest()


def script_inputs(script, workdir, variables):
    """[(label, digest)] of what a script reads besides its own text, as far as resolvable.

    Files named by the commands driver.py resolves as inputs (read_data,
    molecule, pair_coeff potentials, file-style variables, ...) and by
    `include` (followed recursively), found beside the script or in the
    working directory as the driver finds them, and the values of
    environment variables read by `variable NAME getenv VAR`. A token is
    expanded with -var values and the script's index/string variables; one
    that still holds a `$` is skipped. Labels are the tokens as written, so
    moving the whole directory keeps the identity.
    """
    try:
        from . import driver as drv
        readers = set(drv.FILE_READERS) | {"include"}
        file_styles = set(drv.VARIABLE_FILE_STYLES)
        lines, tokenize = drv.logical_lines, drv.tokenize
    except (ImportError, AttributeError):
        return []
    variables = dict(variables)
    found, seen = {}, set()

    def expand(text):
        return re.sub(r"\$\{(\w+)\}|\$(\w)",
                      lambda m: variables.get(m.group(1) or m.group(2), m.group(0)), text)

    def visit(path):
        if path in seen or len(seen) >= IDENTITY_MAX_FILES:
            return
        seen.add(path)
        try:
            commands = list(lines(path))
        except (OSError, ValueError, UnicodeDecodeError):
            return
        for line in commands:
            try:
                toks = tokenize(line)
            except ValueError:
                continue
            if not toks:
                continue
            word, names = toks[0][0], []
            if word == "variable" and len(toks) >= 4:
                name, style = toks[1][0], toks[2][0]
                if style == "getenv":
                    value = os.environ.get(toks[3][0], "")
                    found[f"getenv {toks[3][0]}"] = value
                    variables.setdefault(name, value)
                elif style in ("index", "string", "world", "universe", "uloop"):
                    variables.setdefault(name, toks[3][0])
                elif style in file_styles:
                    names = [toks[3][0]]
            elif word in readers:
                names = [text for text, _ in toks[1:]]
            for text in names:
                text = expand(text)
                if "$" in text or not text:
                    continue
                for base in (path.parent, pathlib.Path(workdir)):
                    candidate = pathlib.Path(text) if os.path.isabs(text) else base / text
                    try:
                        if not candidate.is_file():
                            continue
                        found[f"{word} {text}"] = file_digest(candidate)
                    except OSError:
                        continue
                    if word == "include":
                        visit(candidate.resolve())
                    break

    visit(pathlib.Path(script).resolve())
    return sorted(found.items())


def run_identity(peers, workdir):
    """sha256 of what a continuation must share with the run it continues.

    Per peer: its name, its script's text, its LAMMPS options (-var values
    included; the script path is replaced by the text's hash), what the
    script reads (script_inputs: data, molecule, potential and included
    files, and environment variables read with getenv) and, for the fixed
    peer, its rank count. The malleable peer's -np, the mpirun options and
    the executables' paths may change between jobs.
    """
    items = []
    for peer in sorted(peers, key=lambda p: p["name"]):
        path = script_path(peer, workdir)
        try:
            text = path.read_bytes()
        except OSError:
            text = b""
        args = list(peer["args"])
        args[script_index(args) + 1] = "<script>"
        item = dict(name=peer["name"], malleable=bool(peer.get("malleable")),
                    ranks=None if peer.get("malleable") else peer.get("ranks"), args=args,
                    script_sha256=hashlib.sha256(text).hexdigest())
        inputs = script_inputs(path, workdir, lammps_vars(peer["args"])) if text else []
        if inputs:
            item["inputs"] = inputs
        items.append(item)
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()


def restart_files(restart):
    """Files of one peer's restart: the file itself, or those of a multi-file (%) restart."""
    if not restart:
        return []
    path = pathlib.Path(restart)
    if "%" in path.name:
        return sorted(path.parent.glob(path.name.replace("%", "*")))
    return [path] if path.is_file() else []


def checkpoint_pair(entry):
    """{peer: checkpoint} of a verified boundary when both checkpoints and their restarts exist, else None."""
    pair = {}
    for name, path in (entry.get("checkpoints") or {}).items():
        ck = read_json(path)
        if not ck or not restart_files(ck.get("restart")):
            return None
        pair[name] = ck
    return pair if len(pair) == 2 else None


def latest_pair(state):
    """The newest verified boundary in a run.json whose checkpoint pair is complete on disk, or None."""
    for entry in reversed((state or {}).get("verified") or []):
        if checkpoint_pair(entry):
            return entry
    return None


def try_lock(run_dir):
    """(descriptor, held elsewhere) for an exclusive lock on run_dir/manager.lock.

    The descriptor holds the lock while it stays open; it is None where the
    filesystem offers no locks (a Lustre mount without flock, for example),
    and held elsewhere is True when another process holds the lock.
    """
    try:
        import fcntl
    except ImportError:
        return None, False
    fd = os.open(pathlib.Path(run_dir) / "manager.lock", os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None, True
    except OSError:
        os.close(fd)
        return None, False
    return fd, False


def lock_run_dir(run_dir):
    """The descriptor holding run_dir's lock while the manager lives; SystemExit when another holds it."""
    fd, elsewhere = try_lock(run_dir)
    if elsewhere:
        raise SystemExit(f"another mscouple manager is running in {run_dir}")
    return fd


def run_dir_locked(run_dir):
    """True while a manager holds run_dir's lock."""
    path = pathlib.Path(run_dir) / "manager.lock"
    if not path.exists():
        return False
    try:
        import fcntl
        with open(path, "a+") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(handle, fcntl.LOCK_UN)
    except BlockingIOError:
        return True
    except (ImportError, OSError):
        return False
    return False


def continuable(run_dir, identity, check_lock=True):
    """(True, '') when run_dir holds an unfinished run to continue, else (False, the reason).

    Continuable: run.json records a run that did not finish and was not
    invalidated (a failed null relaunch, disagreeing coupling cadences), of
    the same run identity (scripts, their inputs and LAMMPS options), with a
    verified checkpoint pair whose restarts are still on disk, and (with
    check_lock) no manager holds the directory.
    """
    run_dir = pathlib.Path(run_dir)
    state = read_json(run_dir / "run.json")
    if not state:
        return False, "it holds no run state (run.json)"
    if state.get("state") == "finished":
        return False, "the run there finished"
    if state.get("state") == "invalid":
        return False, f"the run there cannot continue ({state.get('reason')})"
    if state.get("identity") != identity:
        return False, "it ran other scripts, inputs or LAMMPS options (the run identity differs)"
    if latest_pair(state) is None:
        return False, "it holds no verified checkpoint pair"
    if check_lock and run_dir_locked(run_dir):
        return False, "another mscouple manager is running there"
    return True, ""


def unused_dir(path):
    """True for a directory that does not exist or holds nothing but a stale manager.lock."""
    if not path.exists():
        return True
    return path.is_dir() and all(child.name == "manager.lock" for child in path.iterdir())


def run_dir_base(peers, identity):
    """mscouple-<peer>-<peer>-<first 8 hex digits of the run identity>."""
    return "mscouple-" + "-".join(p["name"] for p in peers) + "-" + identity[:8]


def numbered_dirs(workdir, base):
    """[(N, path)] of the directories base (N = 1) and base-N (N >= 2) in workdir."""
    found = []
    for path in pathlib.Path(workdir).glob(glob_escape(base) + "*"):
        suffix = path.name[len(base):]
        if not path.is_dir():
            continue
        if not suffix:
            found.append((1, path))
        elif suffix[0] == "-" and suffix[1:].isdigit() and int(suffix[1:]) >= 2:
            found.append((int(suffix[1:]), path))
    return sorted(found)


def glob_escape(text):
    return re.sub(r"([*?\[])", r"[\1]", text)


def default_run_dirs(workdir, peers, identity):
    """Candidate (run directory, continue it) pairs for a run started without --run-dir, best first.

    The name carries the run identity (run_dir_base), so runs of other
    scripts, inputs or options, such as the members of a sweep, never share
    one. First every directory of this identity that holds a continuable run
    (continuable), newest run.json first, including one of the name used
    before the identity entered it (mscouple-<peer>-<peer>[-N]); then the
    first unused directory of the name or its -N suffixes, and the suffixes
    after it. The generator does not end: a caller that cannot lock a
    candidate (another manager took it first) moves on to the next.
    """
    workdir = pathlib.Path(workdir)
    base = run_dir_base(peers, identity)
    legacy = "mscouple-" + "-".join(p["name"] for p in peers)
    runs = []
    for _, path in numbered_dirs(workdir, base) + numbered_dirs(workdir, legacy):
        if continuable(path, identity)[0]:
            runs.append(((read_json(path / "run.json") or {}).get("updated") or 0.0, str(path), path))
    for _, _, path in sorted(runs, key=lambda r: (-r[0], r[1])):
        yield path, True
    number = 1
    while True:
        path = workdir / (base if number == 1 else f"{base}-{number}")
        if unused_dir(path):
            yield path, False
        number += 1


def default_run_dir(workdir, peers, identity):
    """(run directory, continue it): the first candidate of default_run_dirs, without taking its lock."""
    return next(default_run_dirs(workdir, peers, identity))


def claim_run_dir(workdir, peers, identity):
    """(run directory, continue it, lock descriptor) for a run started without --run-dir.

    Walks default_run_dirs and takes the first candidate whose lock it gets
    and that is still what it was when listed (another manager may have
    started or finished there in between). Two jobs starting at once with
    the same identity therefore end up in two directories.
    """
    for path, continuing in default_run_dirs(workdir, peers, identity):
        if not continuing:
            try:
                path.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise SystemExit(f"cannot create the run directory {path}: {exc}")
        fd, elsewhere = try_lock(path)
        if elsewhere:
            continue
        still = (continuable(path, identity, check_lock=False)[0] if continuing else unused_dir(path))
        if still:
            return path, continuing, fd
        if fd is not None:
            os.close(fd)


# Thermo columns that include the virial. Stochastic pair styles (dpd,
# dpd/tstat) redraw their random forces after a restart, so these columns can
# differ at the restored step even when positions, velocities and energies
# are restored exactly; they are reported, not required to match.
VIRIAL_COLUMNS = {"Press", "Pxx", "Pyy", "Pzz", "Pxy", "Pxz", "Pyz", "Enthalpy"}


def thermo_columns(log_path):
    """Names of the thermo columns after Step, from the first header of a LAMMPS log."""
    for line in pathlib.Path(log_path).read_text(errors="replace").splitlines():
        if re.match(r"^\s*Step\b", line):
            return line.split()[1:]
    return []


def compare_thermo(columns, before, after):
    """(state columns that differ, virial columns that differ) between two thermo rows."""
    names = columns if len(columns) == len(before) else [f"col{k + 1}" for k in range(len(before))]
    state, virial = [], []
    for name, a, b in zip(names, before, after):
        if a != b:
            (virial if name in VIRIAL_COLUMNS else state).append(f"{name} {a} vs {b}")
    if len(before) != len(after):
        state.append(f"{len(before)} vs {len(after)} columns")
    return state, virial


TIME_TOLERANCE = 1.0e-8     # coupling periods; the fix's time_tolerance for a cycle's alignment


def manifest_values_agree(key, a, b):
    """Whether two peers' manifests agree on `key`: counts exactly, times within TIME_TOLERANCE periods.

    Each peer derives its shared time and coupling period from its own
    timestep, dt and time scale (step * dt * tscale), so equal physical times
    can differ in the last bits: 3333 * 0.0002 * 5000 is 3333.0000000000005.
    """
    x, y = a.get(key), b.get(key)
    if key not in ("shared_time", "coupling_period") or x is None or y is None:
        return x == y
    period = max(abs(a.get("coupling_period") or 0.0), abs(b.get("coupling_period") or 0.0)) or 1.0
    return abs(x - y) <= TIME_TOLERANCE * period


def thermo_rows(log_path, last=False):
    """{step: [fields]} from a LAMMPS log; the first occurrence of a step wins unless last=True.

    A script that resets the timestep after equilibration prints the same step
    numbers twice, so the segment that stops at a boundary is read with
    last=True and the relaunched one with the default.
    """
    rows = {}
    active = False
    for line in pathlib.Path(log_path).read_text(errors="replace").splitlines():
        if re.match(r"^\s*Step\b", line):
            active = True
            continue
        if line.startswith("Loop time"):
            active = False
            continue
        if active and re.match(r"^\s*\d+\s", line):
            f = line.split()
            if last:
                rows[int(f[0])] = f[1:]
            else:
                rows.setdefault(int(f[0]), f[1:])
    return rows


# ----------------------------------------------------------------------------- manager

class Manager:
    # State added after Gate B, as class defaults so that an emulator building a Manager
    # without __init__ (the review's simulator) keeps working.
    start_snap_pinned = False    # the start snap keeps pinned processors factors the start breaks (P0.3)
    acquisition_s = None         # slowest satellite acquisition granted in this run, seconds (P1.1)
    _consult_keys = None         # (consult function, the CONSULT_EXTRAS it takes)
    _slow_hosts_key = None       # (consult function, whether it takes slow_hosts)
    safety_s = None              # developer override of the safety interval (--safety-interval), seconds
    last_decision_segment = None  # segment of the latest successful consult (fresh_decision)
    consult_failed = False        # the latest consult raised
    # GPU-node growth (a GPU peer written -np auto): the malleable peer runs on GPUs, one rank per GPU,
    # and grows by whole GPU nodes; the other peer runs on CPU ranks (setup_gpu_growth)
    gpu_growth = False
    gpus_per_node = 0             # GPUs the job holds on each node, one GPU rank each
    partner_auto = False          # the CPU peer was written -np auto: up to the cores of the nodes in use
    partner_fixed = None          # its -np N otherwise
    partner_at = None             # GPU count -> the CPU peer's count launched with it (partner_count)
    partner_keep = None           # a decision's {at, ranks, why}: the CPU peer's count kept (partner_kept)
    partner_geometry = None       # the CPU peer's (box lengths, cutoff, pins, periodicity, dimension)
    launch_placement = None       # the host of every rank of the latest launch (placement)

    def __init__(self, peers, run_dir, mpirun_opts=(), workdir=None, python=None,
                 window=None, boundaries=(), ranks_at=None, grow=True, controller=None,
                 continuation=False, job_end=None, lock=None, safety_s=None):
        """continuation: resume the unfinished run recorded in run_dir/run.json (launch.py decides);
        lock: the descriptor of run_dir's lock when launch.py already took it; controller and
        job_end replace controller.Controller and allocation.JobEnd in tests; safety_s, the
        developer option --safety-interval, replaces the derived safety interval and the work
        exposed at the run's and the job's end (mechanism tests of what rides on a safety
        boundary, in minutes rather than half hours); a verification still waits up to the
        derived bound (safety_due). Logged at start and recorded in run.json's job entry."""
        if len(peers) != 2:
            raise SystemExit("mscouple couples exactly two peers")
        malleable = [p for p in peers if p.get("malleable")]
        if len(malleable) != 1:
            raise SystemExit("exactly one peer must be malleable")
        self.peers = sorted(peers, key=lambda p: not p.get("malleable"))   # malleable first
        for peer in self.peers:
            if "-in" not in peer["args"] and "-i" not in peer["args"]:
                raise SystemExit(f"peer {peer['name']}: LAMMPS arguments must contain -in SCRIPT")
        self.cpu, self.acc = self.peers[0]["name"], self.peers[1]["name"]
        self.mpirun_opts = list(mpirun_opts)
        self.workdir = pathlib.Path(workdir or os.getcwd()).resolve()
        self.python = python or sys.executable
        self.boundaries = list(boundaries)
        self.ranks_at = dict(ranks_at or {})
        if any(b <= 0 for b in self.boundaries) or any(
                later <= earlier for earlier, later in zip(self.boundaries, self.boundaries[1:])):
            # a segment resumed at or past its scheduled stop would overshoot it and abort the job
            raise SystemExit(f"--boundaries must be increasing positive coupling cycles, got {self.boundaries}")
        if set(self.ranks_at) - set(self.boundaries):
            raise SystemExit(f"--ranks-at names cycles that are not boundaries: "
                             f"{sorted(set(self.ranks_at) - set(self.boundaries))}")
        if safety_s is not None and not safety_s > 0:
            raise SystemExit(f"--safety-interval must be a positive number of seconds, got {safety_s}")
        self.run_dir = pathlib.Path(run_dir).resolve()
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.lock = lock if lock is not None else lock_run_dir(self.run_dir)
        self.log = open(self.run_dir / "manager.log", "a")
        self.records = open(self.run_dir / "segments.jsonl", "a")
        # GPU-node growth (launch.parse): the malleable peer requests GPUs and grows by GPU nodes,
        # the other runs on their cores (setup_gpu_growth); else the malleable peer is a CPU peer
        self.gpu_growth = bool(self.peers[0].get("gpu"))
        if self.gpu_growth:
            self.partner_auto = bool(self.peers[1].get("follows"))
            self.partner_fixed = None if self.partner_auto else int(self.peers[1]["ranks"])
            self.acc_ranks = self.partner_fixed or 0      # until setup_gpu_growth derives the start
        else:
            self.acc_ranks = int(self.peers[1]["ranks"])
        slots = allocation.detect()
        self.slots = slots
        self.batch = slots["source"] in ("slurm", "pbs")     # mpirun cannot place more than the job holds
        self.batch_nodes = allocation.batch_nodes() if self.batch else []   # slots per node, fill order
        if sum(self.batch_nodes) != slots["total"]:
            self.batch_nodes = []
        if self.gpu_growth:
            self.gpus_per_node = allocation.gpus_per_node()
            if self.gpus_per_node < 1:
                raise SystemExit(f"peer {self.cpu} is written -np auto and asks for GPUs (-k on ... g N), but no "
                                 f"GPU is found here (SLURM_GPUS_ON_NODE, SLURM_JOB_GPUS, CUDA_VISIBLE_DEVICES, "
                                 f"nvidia-smi)")
            self.pool = (elastic.pool(say=self.say, run_dir=self.run_dir, gpus=self.gpus_per_node)
                         if grow and slots["source"] == "slurm" else None)
            opts = [p.get("app_opts", []) for p in self.peers]
            if self.pool and opts[0] != opts[1]:
                # a launch over several nodes runs both peers as one app context (command)
                self.say(f"elastic: growth off: a launch over several nodes runs both peers as one app context, "
                         f"and their app-context options differ ({' '.join(opts[0]) or 'none'} against "
                         f"{' '.join(opts[1]) or 'none'}); move them before the first -np to grow")
                self.pool = None
        else:
            self.pool = (elastic.pool(say=self.say, run_dir=self.run_dir)
                         if grow and slots["source"] == "slurm" else None)
        self.pinned_from = None               # the CPU set the manager thread had before pinning
        if self.gpu_growth:
            self.setup_gpu_growth(slots)
        else:
            # The manager's own core (P0.3): a core of the first node beyond its slots, else one
            # first-node slot the derived start leaves free; pinned while run() lives.
            self.reserve, self.manager_cpus = allocation.manager_core(slots, self.acc_ranks,
                                                                       allocation.allowed_cores())
            self.ceiling_reserve = allocation.ceiling_reserve(slots, self.reserve)
            derived = allocation.derive(slots, self.acc_ranks, self.peers[0].get("ranks"), self.reserve)
            self.max_ranks = derived["ceiling"]
            self.ranks = {self.cpu: derived["start"], self.acc: self.acc_ranks}
            self.explicit_start = self.peers[0].get("ranks") is not None    # the user's -np N
            self.node_slots = allocation.node_slots(slots)
        self.window = window or INITIAL_WINDOW
        if safety_s is not None:
            self.safety_s = float(safety_s)
        self.transition_cost_s = None
        self.transition_cost_source = None    # "measured" once a boundary's phases were stamped
        self.transition_costs = {}            # (nodes, launch path) -> largest measured cost_s
        self.t_launch = None
        self.decider = controller             # controller.Controller, created at the first consult
        self.owns_decider = controller is None
        self.last_decision = None
        self.tails, self.tail_segment = {}, None
        # The CPU peer's (box lengths, ghost cutoff, pinned factors, periodicity, dimension),
        # taken once per segment from its status, and the candidate counts derived from it.
        self.geometry, self.geometry_segment = None, None
        self._candidates, self._candidates_key = None, None
        self._grid_counts, self._grid_counts_key = None, None
        self.start_checked = False
        self.start_snap = None                # candidate replacing a derived start that is not one
        self.start_snap_from = None           # that derived start
        self.notices = set()                  # processors notices already logged this segment
        # Time limits, failures and continuation (P0.5).
        self.job_end = job_end if job_end is not None else (
            allocation.JobEnd() if slots["source"] == "slurm" else None)
        if self.pool is not None:
            self.pool.job_end = self.job_end  # the satellites' time limit, without a second squeue
        self.checkpoint_s = None              # slowest measured checkpoint (stop reached to exit)
        self.cycle_s = None                   # latest measured wall time per coupling cycle
        self.final_reason = None              # why the stop being placed ends the run
        self.expiring = None                  # satellites the stop being placed leaves behind (their limit)
        self.forced_launch = False            # the count launched was lowered by a satellite's end, not chosen
        self.launched_on = set()              # the satellites the running segment was launched over
        self.previous_launched_on = set()     # those of the segment before it (the boundary's additions)
        self.blamed = {}                      # satellite -> the hosts it gives up for a blame (replacement_ready):
                                              # all of them, or the blamed ones alone (Pool.can_release)
        self.blamed_hosts = []                # the hosts it blamed (a spared host leaves with a whole satellite)
        self.replacement_keep = None          # slots held before a replacement's acquisition (abandon_replacement)
        self.blame = None                     # dict(hosts, classes) the pool marked for that comm excess
        self.refutable = None                 # the blame a replacement was launched for, until the controller
                                              # compares it with the blamed segment (settle_replacement)
        self.replacing = False                # the stop placed relaunches the count on replacement hosts
        self.signal_name = None               # SIGTERM or SIGUSR1, once received
        self.failure_state = None             # "invalid" for a failure a continuation would repeat
        self.retried = set()                  # boundaries (resume_from, -1 for the start) retried once
        self.startup_basis = {}               # launch key -> largest transition cost this manager measured
        self.first_start_s = None             # launch to first coupled status of this manager's first segment
        self.satellite_path_worked = False    # a launch over satellites reached a coupled window
        self.path_strikes = 0                 # launches over satellites that stalled or failed before coupling
        self.failed_counts = {}               # count -> failures of the first segment launched at it
        self.resume_ranks = None              # the count that ran the segment whose pair is resumed from
        self.every = {}                       # peer -> coupling cadence in steps, from its statuses
        self.last_boundary_wall = None        # when the last boundary (or this manager's first launch) was
        self.verified = []                    # the last RETAINED_BOUNDARIES verified boundaries
        self.null_state = "unused" if self.boundaries else "pending"   # then "unchecked", "passed"
        self.first_segment, self.resume_from, self.resume_cycle = 0, None, 0
        self.verify_null_from = None
        self.state_path = self.run_dir / "run.json"
        self.identity = run_identity(self.peers, self.workdir)
        self.run_state = dict(version=STATE_VERSION, identity=self.identity, created=time.time(),
                              scripts={p["name"]: str(script_path(p, self.workdir)) for p in self.peers}, jobs=[])
        if self.gpu_growth:
            # the CPU peer's count of each GPU count launched is added by save_state (partner_count)
            self.run_state["gpu_growth"] = dict(gpus_per_node=self.gpus_per_node, gpu_peer=self.cpu,
                                                cpu_peer=self.acc,
                                                partner="auto" if self.partner_auto else self.partner_fixed)
        start_note = None if continuation else self.pinned_start()
        where = (f"{slots['total']} slots on {slots['nodes']} node(s) from {slots['source']}"
                 if slots["source"] != "node topology" else f"{slots['total']} SMT-capable cores on this node")
        if self.gpu_growth:
            self.say(f"allocation: {where}; GPU-node growth: {self.gpus_per_node} GPU(s) per node, one {self.cpu} "
                     f"rank each; {self.cpu} rank ceiling {self.max_ranks}; starting {self.cpu} ranks "
                     f"{self.ranks[self.cpu]}; {self.acc} ranks {self.ranks[self.acc]} ("
                     + (f"the cores of the nodes in use; kept while {self.cpu} stays the slower"
                        if self.partner_auto else "fixed")
                     + f"); window {self.window} cycles; run directory {self.run_dir}")
        else:
            self.say(f"allocation: {where}; {self.acc} ranks {self.acc_ranks} (fixed); "
                     f"{self.cpu} rank ceiling {self.max_ranks}; starting {self.cpu} ranks {self.ranks[self.cpu]}; "
                     f"window {self.window} cycles; run directory {self.run_dir}")
        self.say(self.core_text(slots))
        if start_note:
            self.say(start_note)
        if self.pool and self.gpu_growth:
            self.say(f"elastic: may grow into whole idle GPU nodes like the base node ({self.gpus_per_node} free "
                     f"GPU(s) of its type, every core), of partition {self.pool.partition or '(default)'} "
                     f"({self.pool.flavor} launch over ssh once nodes are added, one rank per hostfile line)")
        elif self.pool:
            self.say(f"elastic: may grow into whole idle nodes, else spare cores of partly used nodes without "
                     f"a free GPU, of partition {self.pool.partition or '(default)'} "
                     f"({self.pool.flavor} launch over ssh once nodes are added)")
        elif not grow and slots["source"] == "slurm":
            self.say("elastic: growth off (--no-grow); the run keeps the job's slots")
        if self.safety_s is not None and self.boundaries:
            self.say("--safety-interval has no effect with a fixed schedule (--boundaries): it places no "
                     "safety boundaries")
        elif self.safety_s is not None:
            self.say(f"safety boundaries every {duration_text(self.safety_s)} (developer option --safety-interval); "
                     f"the interval also bounds the work exposed near the run's or the job's end, while a change "
                     f"being verified still holds a boundary off up to {duration_text(SAFETY_MAX_S)}")
        if continuation:
            self.load_continuation()
        job = dict(job=os.environ.get("SLURM_JOB_ID") or os.environ.get("PBS_JOBID"),
                   host=socket.gethostname(), pid=os.getpid(), started=time.time(),
                   first_segment=self.first_segment)
        if self.safety_s is not None and not self.boundaries:
            job["safety_s"] = self.safety_s
        self.run_state["jobs"].append(job)

    def setup_gpu_growth(self, slots):
        """Start, ceiling and the manager's core of GPU-node growth (the malleable peer runs on GPUs).

        The GPU peer starts on every GPU the job holds, one rank per GPU
        (several base nodes need the SLURM pool, which names them), and its
        ceiling is the GPUs held; the pool adds the GPUs of every idle node
        like the base node it offers. The manager keeps the last core of the
        first node when that node has a core to spare after the GPU ranks
        (and a fixed CPU peer's ranks). The CPU peer's count follows from the
        nodes the GPU count runs on (partner_count); its unit, the node size
        and every ceiling the controller sees are GPUs.
        """
        if slots.get("nodes", 1) > 1 and not self.pool:
            raise SystemExit("GPU-node growth over a job of several nodes needs the SLURM pool, which names "
                             "them (no --no-grow); or ask the job for one node and let the run grow")
        on_first = self.gpus_per_node + (self.partner_fixed or 0)
        self.reserve, self.manager_cpus = allocation.manager_core(slots, on_first, allocation.allowed_cores())
        self.ceiling_reserve = allocation.ceiling_reserve(slots, self.reserve)
        self.max_ranks = self.gpus_per_node * (int(slots.get("nodes") or 1) if self.pool else 1)
        self.partner_at = {}
        self.ranks = {self.cpu: self.max_ranks, self.acc: 0}
        self.ranks[self.acc] = self.acc_ranks = self.partner_count(self.max_ranks)
        if not self.partner_auto:
            fits = sum(cores for _, _, cores in self.gpu_layout(self.max_ranks)) + sum(
                n for _, n, _ in self.gpu_hosts()[len(self.gpu_layout(self.max_ranks)):])
            if self.partner_fixed > fits:
                raise SystemExit(f"peer {self.acc}: -np {self.partner_fixed} does not fit the {fits} cores the "
                                 f"job's nodes leave beside {self.max_ranks} GPU rank(s) and the manager's core; "
                                 f"write -np auto to take them all")
        self.explicit_start = False
        self.node_slots = self.gpus_per_node

    def gpu_hosts(self):
        """[(host, slots, GPUs)] of the nodes held, in placement order (base nodes, then satellites), the
        first one less the manager's reserved core (GPU-node growth)."""
        if self.pool and callable(getattr(self.pool, "gpu_hosts", None)):
            hosts = list(self.pool.gpu_hosts())
        else:
            hosts = [(socket.gethostname(), int(self.slots["total"]), self.gpus_per_node)]
        if hosts and self.reserve:
            host, n, gpus = hosts[0]
            hosts[0] = (host, max(1, n - self.reserve), gpus)
        return hosts

    def gpu_layout(self, count, hosts=None):
        """[(host, GPU ranks, cores left)] of the nodes `count` GPU ranks run on: every GPU of each node held,
        in placement order, until the count is placed (GPU-node growth)."""
        hosts = self.gpu_hosts() if hosts is None else hosts
        layout, left = [], int(count)
        for host, slots, gpus in hosts:
            if left <= 0:
                break
            ranks = min(gpus, left)
            if ranks <= 0:
                continue
            layout.append((host, ranks, max(0, slots - ranks)))
            left -= ranks
        return layout

    def partner_count(self, count):
        """The CPU peer's ranks beside `count` GPU ranks (GPU-node growth).

        Written -np N: N. Written -np auto: every core of the nodes the GPU
        count runs on but the GPU ranks' and the manager's, lowered to the
        best count its processor grid allows once its box is known
        (partner_geometry: from its first segment's status, so the first
        segment and the null relaunch keep the cores' count). A change of
        the GPU count whose decision has the GPU peer still the slower at the
        new count keeps the CPU peer's count instead, when it fits
        (partner_kept, owner 2026-12-03): cores it does not need buy nothing
        and spread its collectives and halo over more nodes. A GPU count
        launched before keeps the count it ran with while the nodes still
        hold it, so one GPU count stands for one allocation throughout the
        run, as the controller's model takes it.
        """
        if not self.partner_auto:
            return int(self.partner_fixed)
        capacity = max(1, sum(cores for _, _, cores in self.gpu_layout(count)))
        known = (self.partner_at or {}).get(int(count))
        if known is not None and known <= capacity:
            return known
        keep = self.partner_keep
        if keep is not None and keep["at"] == int(count) and keep["ranks"] <= capacity:
            value = keep["ranks"]
            self.say(f"{self.acc} keeps its {value} ranks at {count} {self.cpu} ranks ({keep['why']}); "
                     f"{capacity - value} of the cores beside the GPU ranks stay free")
        else:
            value = self.partner_grid_count(capacity) if self.partner_geometry is not None else capacity
        if self.partner_at is not None:
            self.partner_at[int(count)] = value
        return value

    def partner_kept(self, result, choice):
        """{at, ranks, why}: the CPU peer keeps the count it runs at when the GPU count changes to `choice`,
        else None (GPU-node growth, the CPU peer written -np auto).

        Kept when the decision's own model has the GPU peer still the slower
        at `choice`: the slower at any allocation (cpu_bound); else `choice`
        below the balance count (balance_pick: the first count at which the
        GPU peer's predicted service reaches the CPU peer's measured one);
        else, for a fit that gives no balance count (three counts showing a
        rollover), a predicted cycle at its pick (at or above `choice`) longer
        than the CPU peer's measured service. That service is measured at the
        CPU peer's current count, and the model credits a growth's cores to
        it nowhere, so the decision is the same whichever count it gets. At or
        past the balance the CPU peer takes the cores (partner_count).
        """
        if not (self.gpu_growth and self.partner_auto) or choice == self.ranks[self.cpu]:
            return None
        rec = result.get("record") or {}
        balance, pick = rec.get("balance_pick"), rec.get("pick")
        t_pick, service = rec.get("t_pick_ms"), rec.get("gpu_active_ms")
        if result.get("cpu_bound"):
            why = f"the model has {self.cpu} the slower at any count"
        elif _number(balance):
            if choice >= balance:
                return None
            why = f"the model has {self.cpu} the slower below the balance point {balance}"
        elif (_number(pick) and _number(t_pick) and _number(service) and choice <= pick
              and t_pick > service):
            why = (f"the model predicts {t_pick:.2f} ms per exchange at {pick}, against {service:.2f} ms "
                   f"of {self.acc}'s service")
        else:
            return None
        return dict(at=int(choice), ranks=int(self.acc_ranks), why=why)

    def partner_grid_count(self, capacity):
        """The largest count up to capacity whose processor grid suits the CPU peer's box (grid.candidates)."""
        lengths, cutoff, pinned, periodic, dimension = self.partner_geometry
        try:
            counts = [int(c) for c in grid_module().candidates(
                capacity, lengths, cutoff, pinned=pinned, node_slots=None, min_ranks=1, periodic=periodic,
                dimension=dimension) if int(c) <= capacity]
        except Exception as exc:   # noqa: BLE001 - the cores' count stands
            self.say(f"grid counts for {self.acc} unavailable ({type(exc).__name__}: {str(exc)[-200:]}); "
                     f"it takes all {capacity} cores")
            return capacity
        return max(counts) if counts else capacity

    def observe_partner_geometry(self, statuses):
        """The CPU peer's box, ghost cutoff and pinned factors, from its status, once (GPU-node growth)."""
        if self.partner_geometry is not None:
            return
        st = statuses.get(self.acc) or {}
        box = st.get("box") or {}
        lengths, cutoff = box_lengths(box), st.get("ghost_cutoff")
        if lengths is None or not _number(cutoff) or cutoff <= 0:
            return
        pinned = list(st.get("processors_pinned") or [])[:3]
        pinned = [p if isinstance(p, int) and not isinstance(p, bool) and p > 0 else None for p in pinned]
        pinned += [None] * (3 - len(pinned))
        dimension = 2 if st.get("dimension") == 2 else 3
        if dimension == 2 and pinned[2] is None:
            pinned[2] = 1
        periodic = box.get("periodic")
        periodic = tuple(bool(p) for p in periodic) if isinstance(periodic, list) and len(periodic) == 3 else None
        self.partner_geometry = (lengths, float(cutoff), tuple(pinned), periodic, dimension)

    def placement(self):
        """The host of every rank of the next launch, in world-rank order (GPU-node growth).

        The GPU peer's app context comes first: one rank per GPU of each node,
        node by node in placement order (gpu_layout); then the CPU peer's
        ranks on the cores left, node by node, the nodes without GPU ranks
        last, so each peer's ranks on a node are consecutive in its own rank
        order. The driver gives each GPU rank the GPU of its ordinal among the
        GPU peer's ranks on its node (--device-per-host), whatever the
        node-local numbering of the two app contexts."""
        count, partner = self.ranks[self.cpu], self.ranks[self.acc]
        hosts = self.gpu_hosts()
        layout = self.gpu_layout(count, hosts)
        if sum(ranks for _, ranks, _ in layout) < count:
            raise SystemExit(f"{count} {self.cpu} ranks need {count} GPUs; the nodes held have "
                             f"{sum(g for _, _, g in hosts)}")
        lines = [host for host, ranks, _ in layout for _ in range(ranks)]
        left = partner
        for host, cores in [(h, c) for h, _, c in layout] + [(h, n) for h, n, _ in hosts[len(layout):]]:
            take = min(cores, left)
            lines += [host] * take
            left -= take
        if left > 0:
            raise SystemExit(f"{partner} {self.acc} ranks do not fit the cores the nodes held leave beside "
                             f"{count} {self.cpu} ranks")
        return lines

    def core_text(self, slots):
        """The manager's core for manager.log."""
        if self.gpu_growth:
            if self.manager_cpus is None:
                return ("manager: not pinned (the CPU topology is unknown or the first node has no core to "
                        "spare)")
            cpus = ",".join(map(str, self.manager_cpus))
            if not self.reserve:
                return (f"manager: pinned to CPU {cpus}, the last of this node's cores, beyond the "
                        f"{slots['first_node']} slots ranks are placed on")
            return (f"manager: pinned to CPU {cpus}, the last core of the first node, which the {self.acc} "
                    f"ranks leave free (each node: its GPU ranks, then {self.acc} ranks on the cores left)")
        if self.manager_cpus is None:
            return ("manager: not pinned (the CPU topology is unknown or the first node has too few slots "
                    "to keep one)")
        cpus = ",".join(map(str, self.manager_cpus))
        if not self.reserve:
            return (f"manager: pinned to CPU {cpus}, the last of this node's cores, beyond the "
                    f"{slots['first_node']} slots ranks are placed on")
        text = (f"manager: pinned to CPU {cpus}, the last core of the first node, whose slot the malleable "
                f"peer leaves free: a derived start is first-node slots - {self.acc_ranks} fixed - 1")
        if self.ceiling_reserve:
            text += ", and the rank ceiling stays one below the slots"
        else:
            text += ("; a count spilling past the first node fills it (mpirun places by slot), and the "
                     "manager then shares its core")
        if self.ranks[self.cpu] + self.acc_ranks >= slots["first_node"]:
            text += f"; the -np {self.ranks[self.cpu]} start places a rank on it too"
        return text

    def say(self, msg):
        line = f"[manager {time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        self.log.write(line + "\n")
        self.log.flush()

    def record(self, **rec):
        self.records.write(json.dumps(rec) + "\n")
        self.records.flush()

    def seg_dir(self, segment):
        return self.run_dir / f"seg{segment:02d}"

    # -- launching ---------------------------------------------------------------

    def held_ceiling(self):
        """Malleable-peer ranks the slots held now can place (GPU-node growth: the GPUs held)."""
        if not self.pool:
            return self.max_ranks
        if self.gpu_growth:
            return max(self.ranks[self.cpu], self.pool.held_gpus())
        return allocation.held_ceiling(self.ranks[self.cpu], self.pool.held_slots(), self.acc_ranks,
                                       self.ceiling_reserve)

    def command(self, segment, resume_from, launch_opts=()):
        seg_dir = self.seg_dir(segment)
        seg_dir.mkdir(parents=True, exist_ok=True)
        # The fixed (accelerator) peer goes first, so it takes the first slot of
        # the first node, which holds the GPU of a single-GPU batch job. In
        # GPU-node growth the GPU peer is the malleable one and goes first.
        order = self.peers if self.gpu_growth else list(reversed(self.peers))
        if self.gpu_growth and "seq" in launch_opts:
            # GPU-node growth over several nodes: the hostfile places every rank (placement), so the
            # user's own mapping directives go, and both peers run as ONE app context. Open MPI 5's
            # PRRTE aborts an MPMD launch under --map-by seq ("free(): double free detected in
            # tcache 2", job 22045171, 5.0.1; 5.0.10 on the desktop alike) and segfaults under
            # --map-by rankfile; one app context maps correctly under either. Every rank runs the
            # driver with --mpmd: it takes the arguments of its peer from the table by its world
            # rank and splits the world by the table's row instead of MPI_APPNUM (MUI pairs the
            # peers by the hash of the interface's domain, not by app). World ranks keep the order
            # of the two app contexts, the order the placement lists.
            table = [dict(peer=peer["name"], ranks=self.ranks[peer["name"]],
                          argv=self.driver_argv(peer, segment, resume_from, seg_dir)) for peer in order]
            path = seg_dir / "mpmd.json"
            write_json_atomic(path, table)
            return ["mpirun", *launch_opts, *without_mapping(self.mpirun_opts), "-np",
                    str(sum(row["ranks"] for row in table)), *order[0].get("app_opts", []),
                    self.python, str(DRIVER), "--mpmd", str(path)]
        cmd = ["mpirun", *launch_opts, *self.mpirun_opts]
        for k, peer in enumerate(order):
            if k:
                cmd.append(":")
            cmd += ["-np", str(self.ranks[peer["name"]]), *peer.get("app_opts", []), self.python, str(DRIVER),
                    *self.driver_argv(peer, segment, resume_from, seg_dir)]
        return cmd

    def driver_argv(self, peer, segment, resume_from, seg_dir):
        """The driver's arguments for one peer of a segment: its options, `--`, the LAMMPS options."""
        name = peer["name"]
        cmd = ["--peer", name, "--run-dir", str(self.run_dir), "--segment", str(segment),
               "--window", str(self.window)]
        if self.gpu_growth and name == self.cpu:
            cmd += ["--device-per-host"]      # each GPU rank takes the GPU of its ordinal on its node
        chunk = self.uncoupled_chunk(name)
        if chunk:
            cmd += ["--uncoupled-chunk", str(chunk)]
        if peer.get("lib"):
            cmd += ["--lib", peer["lib"]]
        if resume_from is not None:
            cmd += ["--resume", str(self.seg_dir(resume_from) / f"{name}.checkpoint.json")]
        cmd += ["--workdir", str(seg_dir), "--"]
        lammps_args = list(peer["args"])
        lammps_args[script_index(lammps_args) + 1] = str(script_path(peer, self.workdir))
        if "-log" not in lammps_args and "-l" not in lammps_args:
            lammps_args = ["-log", f"{name}.log"] + lammps_args
        return cmd + lammps_args

    def uncoupled_chunk(self, name):
        """Steps per chunk of a peer's uncoupled runs: one telemetry window at its coupling cadence.

        With it the driver writes a status after every chunk of an uncoupled
        run too (after an `unfix` of the coupling fix), so the watchdog sees
        progress there. None until the peer's cadence is known from a status
        (a first segment runs its uncoupled equilibration as one chunk).
        """
        every = self.every.get(name)
        return self.window * every if every else None

    def chunked(self):
        """True when every peer is launched with an uncoupled chunk (uncoupled_chunk)."""
        return all(self.uncoupled_chunk(name) for name in (self.cpu, self.acc))

    def start_mpirun(self, cmd, env, out):
        """Popen of the segment's mpirun, with the CPU set the manager had before it pinned itself.

        A child inherits the affinity of the thread that starts it, so while
        the manager's thread is pinned to its core, mpirun is started from a
        short-lived thread that first takes the previous set back.
        """
        def popen():
            return subprocess.Popen(cmd, cwd=self.workdir, env=env, stdout=out, stderr=subprocess.STDOUT)
        if self.pinned_from is None:
            return popen()
        box = {}

        def spawn():
            allocation.pin_thread(self.pinned_from)
            try:
                box["proc"] = popen()
            except BaseException as exc:   # noqa: BLE001 - re-raised in the manager's thread
                box["error"] = exc
        thread = threading.Thread(target=spawn, name="mpirun-spawn")
        thread.start()
        thread.join()
        if "error" in box:
            raise box["error"]
        return box["proc"]

    def launch_path(self, launch_opts):
        """How a segment reaches its nodes: the job's own startup, a hostfile over ssh, or this node."""
        return SATELLITE_PATH if launch_opts else ("batch" if self.batch else "local")

    def launch_key(self, launch_opts):
        """(launch path, nodes the placement fills): the key of the startup watchdog's basis.

        The nodes are those mpirun's by-slot placement fills with both peers'
        ranks in the order it is given them: the hostfile's hosts for a launch
        over satellites, the allocation's nodes for the job's own startup,
        this node outside a batch system. A launch reaching new nodes, or
        reaching them another way, has no measured startup yet. In GPU-node
        growth the nodes are those the launch's placement names.
        """
        if self.gpu_growth:
            return self.launch_path(launch_opts), max(1, len(set(self.launch_placement or [])))
        total = self.ranks[self.cpu] + self.acc_ranks
        if launch_opts and self.pool and hasattr(self.pool, "launch_hosts"):
            slots = [n for _, n in self.pool.launch_hosts(self.ceiling_reserve)]
        elif self.batch:
            slots = self.batch_nodes or [self.slots["total"]]
        else:
            slots = [total]
        return self.launch_path(launch_opts), nodes_filled(total, slots)

    def statuses(self, segment):
        return {name: read_json(self.seg_dir(segment) / f"{name}.status.json") for name in (self.cpu, self.acc)}

    def tails_of(self, segment):
        """{peer: MonitorTail} of a segment's telemetry files, polled for new windows."""
        if self.tail_segment != segment:
            self.tails = {name: MonitorTail(self.seg_dir(segment) / f"{name}_monitor.jsonl")
                          for name in (self.cpu, self.acc)}
            self.tail_segment = segment
        for tail in self.tails.values():
            tail.poll()
        return self.tails

    def steps_since(self, segment, offset, cycle):
        """The CPU peer's window means (ms) of the segment written after byte offset of its telemetry
        file and begun after cycle: the windows of an acquisition (saving_after_acquisition)."""
        try:
            with open(self.seg_dir(segment) / f"{self.cpu}_monitor.jsonl", "rb") as f:
                f.seek(offset)
                data = f.read()
        except OSError:
            return []
        steps = []
        for line in data[:data.rfind(b"\n") + 1].splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if (isinstance(row, dict) and _number(row.get("cycle_ms_mean")) and _number(row.get("cycle_start"))
                    and row["cycle_start"] > cycle):
                steps.append(float(row["cycle_ms_mean"]))
        return steps

    def windows(self, segment):
        """Windows both peers have written in the segment (read by offset)."""
        return min(tail.count for tail in self.tails_of(segment).values())

    def edge_rows(self, segment):
        """{peer: [first window, latest window]} of the segment, as far as written."""
        return {name: tail.edges() for name, tail in self.tails_of(segment).items()}

    def remaining_cycles(self, statuses):
        """Exchanges left in the run command in progress, the conservative horizon."""
        values = []
        for st in statuses.values():
            if st and st.get("every") and st.get("run_total_steps"):
                values.append((st["run_total_steps"] - st["run_done_steps"]) // st["every"])
        return min(values) if values else 0

    def current_cycle(self, statuses):
        cycles = [st.get("cycle") for st in statuses.values() if st and st.get("cycle") is not None]
        return max(cycles) if cycles else None

    # -- decisions ---------------------------------------------------------------

    def controller(self):
        if self.decider is None:
            self.decider = (new_controller(self.run_dir, self.cpu, self.acc, accelerated=True) if self.gpu_growth
                            else new_controller(self.run_dir, self.cpu, self.acc))
        return self.decider

    def consult_controller(self, segment, horizon, candidates=None, held=None, boundary=None):
        """The controller's result for the telemetry so far (contract G1), a hold on error.

        The controller runs in this process and reads only the windows
        appended since its previous call. A failure is logged and taken as
        a hold (with "error" set, so the consults back off), because a
        decision fault must not end a run whose simulation is healthy.

        A boundary onto nodes beyond the slots held is described by the
        optional keywords of P1.1 (growth_boundary): new_nodes, the node count
        it would run on (with the candidates, the node count of each, which
        also sizes the held nodes); launch_path, how it reaches them; acquisition_s,
        the wall time acquiring them takes (the slowest acquisition this run
        measured, else the pool's declared bound; acquisition_estimate). All
        three are None without a pool, and the last two when no node can be
        added. A controller whose consult
        does not take them is called without them (logged once). slow_hosts,
        slower cores among the hosts this segment's launch added
        (slow_core_finding), is passed when it names a host and the consult
        takes it (takes_slow_hosts). held and
        boundary replace held_ceiling() and growth_boundary() (the consult
        after a partial grant prices its counts as a launch onto the nodes
        held now, the new satellite's included, with nothing left to acquire).
        """
        n = self.ranks[self.cpu]
        hold = dict(choice=n, action="hold", stationary=False, converged=False, cpu_bound=False,
                    predicted_ms=None, needs_slots=0, record={})
        try:
            consult = self.controller().consult
            new_nodes, path, acquisition = boundary if boundary is not None else self.growth_boundary(candidates)
            extras = dict(new_nodes=new_nodes, launch_path=path, acquisition_s=acquisition,
                          grid_counts=self.grid_counts())
            taken = self.consult_keywords(consult)
            slow = self.slow_core_finding(segment)
            if slow is not None and self.takes_slow_hosts(consult):
                extras["slow_hosts"] = slow
                taken = set(taken) | {"slow_hosts"}
            result = consult(
                segment_dir=self.seg_dir(segment), current_ranks=n, applied_ranks=n,
                remaining_cycles=max(horizon, 0), held_ceiling=self.held_ceiling() if held is None else held,
                reachable_ceiling=self.reachable_ceiling(), candidates=candidates,
                transition_cost_s=self.transition_cost_s,
                transition_cost_source=self.transition_cost_source or "prior", segment_index=segment,
                geometry=self.geometry_for_controller(), node_slots=self.node_slots,
                **{k: v for k, v in extras.items() if k in taken})
            result = dict(hold, **result)
            result["choice"] = int(result["choice"])
            result["needs_slots"] = int(result.get("needs_slots") or 0)
            for key in ("stationary", "converged", "cpu_bound"):
                result[key] = bool(result.get(key))
        except Exception as exc:   # noqa: BLE001 - see the docstring
            self.say(f"controller failed: {type(exc).__name__}: {str(exc)[-300:]}; holding")
            self.consult_failed = True
            return dict(hold, reason="controller error", error=True)
        result["reason"] = str(result.get("reason") or result["action"])
        ceiling = self.reachable_ceiling()
        if not 1 <= result["choice"] <= ceiling:
            self.say(f"controller chose {result['choice']} {self.cpu} ranks, outside 1..{ceiling}; clipped")
            result["choice"] = max(1, min(result["choice"], ceiling))
        self.last_decision = result
        self.last_decision_segment, self.consult_failed = segment, False
        self.settle_replacement(segment, result)
        return result

    def fresh_decision(self, segment):
        """The controller's latest result when it is a successful consult of segment, else None.

        A move folded into a safety boundary (the start snap, the probe) rests
        on it: not on a result left from before a controller failure (a fault
        is taken as a hold), nor on one from another segment (a retry's first
        windows, before its first consult)."""
        if self.consult_failed or self.last_decision_segment != segment:
            return None
        return self.last_decision

    def takes_slow_hosts(self, consult):
        """Whether the controller's consult takes slow_hosts (a controller from 2026-10-30 on, or **kwargs)."""
        func = getattr(consult, "__func__", consult)
        if self._slow_hosts_key is None or self._slow_hosts_key[0] is not func:
            try:
                params = inspect.signature(consult).parameters
                taken = "slow_hosts" in params or any(p.kind is p.VAR_KEYWORD for p in params.values())
            except (TypeError, ValueError):
                taken = False
            self._slow_hosts_key = (func, taken)
        return self._slow_hosts_key[1]

    def consult_keywords(self, consult):
        """The CONSULT_EXTRAS the controller's consult takes (all of them with **kwargs); logged once
        when it takes fewer, as an older controller does."""
        func = getattr(consult, "__func__", consult)
        if self._consult_keys is not None and self._consult_keys[0] is func:
            return self._consult_keys[1]
        try:
            params = inspect.signature(consult).parameters.values()
            if any(p.kind is p.VAR_KEYWORD for p in params):
                taken = set(CONSULT_EXTRAS)
            else:
                taken = {p.name for p in params if p.name in CONSULT_EXTRAS}
        except (TypeError, ValueError):
            taken = set(CONSULT_EXTRAS)
        if taken != set(CONSULT_EXTRAS):
            self.say(f"controller: consult takes no {', '.join(k for k in CONSULT_EXTRAS if k not in taken)}; "
                     f"called without")
        self._consult_keys = (func, taken)
        return taken

    def growth_boundary(self, candidates=None):
        """(new_nodes, launch_path, acquisition_s) of a boundary onto nodes beyond the slots held (P1.1).

        new_nodes: with the candidates, the node count a segment at each
        would run on (nodes_for), which also sizes the held nodes for the
        counts they place; without them, the nodes held (the job's own and its
        satellites') plus those an acquisition of one more node's slots would
        add now (the pool's plan: one whole idle node, or several partly used
        ones for spare cores); launch_path:
        SATELLITE_PATH, the hostfile launch over ssh such a segment takes;
        acquisition_s: acquisition_estimate(). A transition onto a (node
        count, launch path) no boundary has measured yet costs more than the
        local ones measured (a cold start over ssh, imports from a shared
        filesystem), and the controller weighs that and the acquisition
        against the gain. Without a pool (None, None, None); with nothing
        offered beyond the slots held, the node counts alone.
        """
        if not self.pool:
            return None, None, None
        beyond = self.reachable_ceiling() > self.held_ceiling()
        if candidates:
            nodes = self.nodes_for(candidates)
            return (nodes, SATELLITE_PATH, self.acquisition_estimate()[0]) if beyond else (nodes, None, None)
        if not beyond:
            return None, None, None
        hosts = self.pool.launch_hosts(self.ceiling_reserve) if hasattr(self.pool, "launch_hosts") else []
        held = len(hosts) or int(self.slots.get("nodes") or 1)
        planned = getattr(self.pool, "planned_hosts", None)
        added = planned(self.node_slots) if callable(planned) else 1
        return held + max(1, added), SATELLITE_PATH, self.acquisition_estimate()[0]

    def nodes_for(self, counts):
        """{count: the node count a segment at that count runs on} for the pool's nodes.

        A count the slots held place runs on the first held nodes it fills,
        in the hostfile's order (base nodes, then satellites, each at its own
        size; the accelerator's ranks and the manager's slot on the first):
        a 192-core satellite places 286 md ranks on the three nodes 190 runs
        on. A count beyond them adds the hosts the pool's plan for the rest
        of the slots would take now (whole idle nodes by best fit, else
        spare cores), else one node per node_slots. None without a pool.
        In GPU-node growth a count runs on the nodes whose GPUs it needs
        (gpu_layout), and a count beyond the GPUs held adds a node per
        node_slots (the GPUs of a node).
        """
        if not self.pool:
            return None
        if self.gpu_growth:
            hosts = self.gpu_hosts()
            held_gpus = sum(gpus for _, _, gpus in hosts)
            return {m: (max(1, len(self.gpu_layout(m, hosts))) if m <= held_gpus else
                        len(hosts) + -(-(m - held_gpus) // max(1, self.node_slots)))
                    for m in sorted({int(c) for c in counts})}
        hosts = self.pool.launch_hosts(self.ceiling_reserve) if hasattr(self.pool, "launch_hosts") else []
        caps = [int(slots) for _, slots in hosts]
        if caps:
            caps[0] -= self.acc_ranks
        held = self.held_ceiling()
        planned = getattr(self.pool, "planned_hosts", None)
        nodes = {}
        for m in sorted({int(c) for c in counts}):
            if m <= held or not caps:
                filled, placed = 0, 0
                for cap in caps:
                    filled, placed = filled + 1, placed + cap
                    if placed >= m:
                        break
                nodes[m] = max(filled, 1)
            else:
                rest = m - held
                added = planned(rest) if callable(planned) else -(-rest // (self.node_slots or rest))
                nodes[m] = len(caps) + max(1, added)
        return nodes

    def acquisition_estimate(self):
        """(seconds, source) a satellite acquisition blocks the manager for, (None, None) without a pool.

        "measured": the slowest acquisition that granted slots in this run
        (secure_slots, reloaded on a continuation); else "bound": the pool's
        declared bound (elastic.acquisition_bound_s: its grace period, the
        wait for a late start file, and the ssh check of a first satellite).
        """
        if not self.pool:
            return None, None
        if self.acquisition_s is not None:
            return self.acquisition_s, "measured"
        bound = getattr(self.pool, "acquisition_bound_s", None)
        return (bound() if callable(bound) else elastic.acquisition_bound_s()), "bound"

    def geometry_for_controller(self):
        """The CPU peer's box, ghost cutoff and pinned factors for the rollover shape (P1.3), or None.

        The controller's h(n) is then the ghost ratio of a cube of the box's
        per-rank volume with this cutoff (grid.cube_ghost_ratio) instead of
        its large-n form n^(1/3).
        """
        if self.geometry is None:
            return None
        lengths, cutoff, pinned, periodic, dimension = self.geometry
        return {"box": list(lengths), "ghost_cutoff": cutoff, "processors_pinned": list(pinned),
                "periodic": list(periodic) if periodic is not None else None, "dimension": dimension}

    def reachable_ceiling(self):
        """Ceiling offered to the controller: slots held, plus what the pool offers when elastic (GPU-node
        growth: the GPUs held and those of the GPU nodes offered)."""
        if not self.pool:
            return self.max_ranks
        if self.gpu_growth:
            return max(self.held_ceiling(), self.pool.reachable_gpus())
        return allocation.reachable_ceiling(self.held_ceiling(), self.pool.reachable_slots(), self.acc_ranks,
                                            self.ceiling_reserve)

    # -- candidate counts --------------------------------------------------------------

    def observe_geometry(self, segment, statuses):
        """Take the CPU peer's box, ghost cutoff and pinned factors from its status, once per segment.

        A 2d box pins Pz = 1, as LAMMPS requires. The first time the
        geometry is known the start count is checked against the candidates.
        """
        if self.geometry_segment == segment:
            return
        st = statuses.get(self.cpu) or {}
        box = st.get("box") or {}
        lengths, cutoff = box_lengths(box), st.get("ghost_cutoff")
        if lengths is None or not _number(cutoff) or cutoff <= 0:
            return
        pinned = list(st.get("processors_pinned") or [])[:3]
        pinned = [p if isinstance(p, int) and not isinstance(p, bool) and p > 0 else None for p in pinned]
        pinned += [None] * (3 - len(pinned))
        dimension = 2 if st.get("dimension") == 2 else 3
        if dimension == 2 and pinned[2] is None:
            pinned[2] = 1
        periodic = box.get("periodic")
        periodic = tuple(bool(p) for p in periodic) if isinstance(periodic, list) and len(periodic) == 3 else None
        self.geometry = (lengths, float(cutoff), tuple(pinned), periodic, dimension)
        self.geometry_segment = segment
        if not self.start_checked:
            self.start_checked = True
            self.check_start()

    def candidates(self):
        """Grid-good malleable-peer counts up to the reachable ceiling, None before the box is known.

        grid.candidates on the CPU peer's geometry: every good count up to
        the slots held, whole nodes of the allocation's node size above them
        (outside a batch system the node is the one node). Recomputed when
        the geometry or a ceiling changes, and logged when the list changes.
        """
        if self.geometry is None:
            return None
        ceiling, held = self.reachable_ceiling(), self.held_ceiling()
        key = (self.geometry, ceiling, held, self.node_slots)
        if key != self._candidates_key:
            lengths, cutoff, pinned, periodic, dimension = self.geometry
            try:
                counts = sorted(set(int(c) for c in grid_module().candidates(
                    ceiling, lengths, cutoff, pinned=pinned, node_slots=self.node_slots, min_ranks=1,
                    held_ranks=held, periodic=periodic, dimension=dimension)))
            except Exception as exc:   # noqa: BLE001 - counts stay unconstrained, the run goes on
                self.say(f"grid candidates unavailable ({type(exc).__name__}: {str(exc)[-200:]}); "
                         f"any count is a candidate")
                self.geometry = None
                return None
            if counts != self._candidates:
                pins = "none" if pinned == (None, None, None) else \
                    " ".join("*" if p is None else str(p) for p in pinned)
                self.say(f"grid candidates for {self.cpu} up to {ceiling} ranks: {brief(counts)} "
                         f"(box {' x '.join(f'{v:g}' for v in lengths)}, ghost cutoff {cutoff:g}, "
                         f"pinned processors factors {pins}, {held} held, node {self.node_slots} slots)")
            self._candidates, self._candidates_key = counts, key
        return self._candidates

    def grid_counts(self):
        """Every grid-good count up to the reachable ceiling, without candidates' node bands, else None.

        The controller's growth stops at the first of them at or above the
        balance (consult's grid_counts, owner 2026-11-02), so the pick may lie
        between two whole nodes' candidates beyond the slots held; a satellite
        of spare cores asks for just the slots it needs. None before the box
        is known or when candidates() is unavailable.
        """
        if self.candidates() is None:
            return None
        ceiling = self.reachable_ceiling()
        key = (self.geometry, ceiling)
        if key != self._grid_counts_key:
            lengths, cutoff, pinned, periodic, dimension = self.geometry
            try:
                self._grid_counts = sorted(set(int(c) for c in grid_module().candidates(
                    ceiling, lengths, cutoff, pinned=pinned, node_slots=None, min_ranks=1,
                    periodic=periodic, dimension=dimension)))
            except Exception as exc:   # noqa: BLE001 - growth then stops at a whole node's candidate
                self.say(f"grid counts unavailable ({type(exc).__name__}: {str(exc)[-200:]}); "
                         f"growth stops at whole nodes' candidates")
                self._grid_counts = None
            self._grid_counts_key = key
        return self._grid_counts

    def grid_text(self, count):
        """'4x5x3 grid, ghost/owned 0.93' for the log, from grid.py."""
        lengths, cutoff, pinned, periodic, dimension = self.geometry
        g = grid_module()
        try:
            dims = g.procmap(count, lengths, pinned, dimension=dimension)
            if dims is None:
                return "no grid keeps the pinned processors factors"
            ratio = g.ghost_ratio(count, lengths, cutoff, pinned, periodic=periodic, dimension=dimension)
            return f"{'x'.join(map(str, dims))} grid, ghost/owned {ratio:.2f}"
        except Exception as exc:   # noqa: BLE001 - log text only
            return f"grid not evaluated: {type(exc).__name__}"

    def pinned_start(self):
        """Start at a count that keeps the pinned processors factors the CPU peer's script shows (P0.6b).

        Owner decision 2: candidate counts respect a user's pinned factors
        where possible. Literal factors, and those from -var values or the
        script's index and string variables, are known from the script text
        before any launch (driver.script_processors), so a derived start
        that cannot keep them is moved, before seg00, to the largest count
        at or below it that can, else to the smallest one the slots held
        place; with none, the driver substitutes '*' (the fallback, logged).
        The box is not known yet, so this settles the factors only; whether
        the count is also grid-good is checked once the driver reports the
        box (check_start). The user's -np N is kept, with a note. Factors
        the text cannot tell (an equal-style variable, a command inside an
        `if` branch) are left to the driver's status and the late snap.
        Returns the line for manager.log, or None.
        """
        peer = self.peers[0]
        script = script_path(peer, self.workdir)
        if not script.is_file():
            return None
        try:
            info = driver_module().script_processors(script, lammps_vars(peer["args"]), self.workdir)
        except Exception as exc:   # noqa: BLE001 - the status still carries the factors
            return f"start: the processors command of {script.name} was not read ({type(exc).__name__}); " \
                   f"its factors are checked once the driver reports them"
        if info.get("unknown"):
            return (f"start: the pinned processors factors of {script.name} are not known from its text "
                    f"({info['unknown']}); they are checked once its driver reports them")
        pins, dimension = info.get("pins"), info.get("dimension") or 3
        if not pins or not any(pins):
            return None
        n = self.ranks[self.cpu]
        what = f"the pinned processors factors {pins_text(pins)} of {script.name}"
        if pins_allow(n, pins, dimension):
            return f"start: {n} {self.cpu} ranks keep {what}"
        if self.explicit_start:
            return (f"start: -np {n} cannot keep {what}; kept as asked (the driver issues '*' for a factor "
                    f"the count cannot keep, and its notice follows)")
        held = max(n, self.held_ceiling())
        below = next((c for c in range(n, 0, -1) if pins_allow(c, pins, dimension)), None)
        count = below or next((c for c in range(n + 1, held + 1) if pins_allow(c, pins, dimension)), None)
        if count is None:
            return (f"start: no count up to {held} keeps {what}; the derived {n} {self.cpu} ranks start and "
                    f"the driver issues '*' for the factors they cannot keep")
        self.ranks[self.cpu] = count
        self.record(event="start", derived=n, ranks=count, processors_pinned=list(pins), dimension=dimension,
                    source="script")
        return (f"start: the derived {n} {self.cpu} ranks cannot keep {what}; starting at {count}, the "
                f"{'largest count at or below' if below else 'smallest count above'} {n} that keeps them "
                f"(read from the script before launch)")

    def check_start(self):
        """Log whether the start count is a grid candidate; the user's -np N is kept either way.

        The start is launched before any driver has reported the box, and
        the null relaunch keeps it. A derived start that is not a candidate
        is the manager's own poor choice, to be left for the best candidate
        at or below it (start_snap) once that is worth a boundary (P0.3): at
        the first stationary hold after the null relaunch when the start
        breaks the pinned processors factors the driver reports (the text
        did not tell them before launch) or when the controller predicts the
        candidate faster by more than the boundary costs (start_snap_due);
        else at the next safety boundary once it predicts the candidate no
        slower (fold_start_snap), or with the next decided change, which
        lands on a candidate anyway. Never while the controller wants more
        ranks (wants_more_ranks). A revert back to the start re-arms it. The
        user's -np N is kept unless the controller moves.
        """
        n, counts = self.ranks[self.cpu], self.candidates()
        if not counts or n in counts:
            return
        below = self.best_at_or_below(n, floor=1)
        if self.explicit_start:
            self.say(f"start: {n} {self.cpu} ranks (-np {n}) is not a grid candidate ({self.grid_text(n)}); "
                     f"kept as asked; a change chooses among candidates "
                     f"(best at or below: {below}, {self.grid_text(below)})")
            return
        self.start_snap, self.start_snap_from = below, n
        self.start_snap_pinned = self.breaks_pins(n) and not self.breaks_pins(below)
        if self.start_snap_pinned:
            self.say(f"start: the derived {n} {self.cpu} ranks cannot keep the pinned processors factors "
                     f"{pins_text(self.geometry[2])} ({self.grid_text(n)}; the driver issued '*' for them); the "
                     f"first stationary hold after the null relaunch moves to {below} ({self.grid_text(below)}) "
                     f"unless the controller wants more ranks")
        else:
            self.say(f"start: the derived {n} {self.cpu} ranks are not a grid candidate ({self.grid_text(n)}); "
                     f"the box was not known at launch; the move to {below} ({self.grid_text(below)}) waits for "
                     f"a decided change, for a safety boundary with {below} predicted no slower, or for {below} "
                     f"predicted faster by more than a boundary costs, and never comes while the controller "
                     f"wants more ranks")

    def breaks_pins(self, count):
        """True when count cannot keep the pinned processors factors of the known geometry."""
        lengths, _, pinned, _, dimension = self.geometry
        try:
            return grid_module().procmap(count, lengths, pinned, dimension=dimension) is None
        except Exception:   # noqa: BLE001 - log and snap reason only
            return False

    def best_at_or_below(self, limit, floor=None):
        """The largest candidate at or below limit (grid.snap), never below floor (default: the count running).

        Without candidates, or without one in [floor, limit], it is limit
        itself when no candidates are known and floor otherwise.
        """
        floor = self.ranks[self.cpu] if floor is None else floor
        counts = self.candidates()
        if not counts:
            return limit
        best = grid_module().snap(limit, counts, direction="down")
        return best if floor <= best <= limit else min(floor, limit)

    def to_candidate(self, count, what):
        """count, or the best candidate at or below it with a log line when it is not one."""
        counts = self.candidates()
        if not counts or count in counts:
            return count
        snapped = self.best_at_or_below(count, floor=1)
        if snapped != count:
            self.say(f"{what}: {count} {self.cpu} ranks is not a grid candidate ({self.grid_text(count)}); "
                     f"using {snapped} ({self.grid_text(snapped)})")
        return snapped

    def note_cadence(self, statuses):
        """Keep each peer's coupling cadence (steps per exchange) from its statuses (uncoupled_chunk)."""
        for name, st in statuses.items():
            every = (st or {}).get("every")
            if isinstance(every, int) and not isinstance(every, bool) and every > 0:
                self.every[name] = every

    def start_snap_armed(self, n):
        """True while n is a derived start that is not a candidate and start_snap is left for it.

        The snap stays armed for the run: a return to the derived start (a
        revert after a growth from it failed, or the controller's return to
        the count a probe left, probe_return) leaves it again later rather
        than keeping the run on a count off the candidate set.
        """
        return self.start_snap is not None and n == self.start_snap_from and self.start_snap != n

    def start_snap_due(self, result, n):
        """True when a stationary hold at the derived start moves to start_snap by a boundary of its own (P0.3).

        The move is a release the controller does not verify, so it is made
        only when it is needed or pays on the controller's own prediction:
        the start breaks the pinned processors factors the driver reports
        (start_snap_pinned: owner decision 2, the '*' substitution is the
        fallback only where no compatible count exists), or the controller's
        fastest predicted count is start_snap itself and its saving there
        over the horizon repays the boundary (snap_pays; owner decision 1:
        wall time, and inside the slots held no predicted speed is given
        up). Never while the controller wants more ranks (wants_more_ranks),
        in particular while it holds at the ceiling for want of slots. The
        controller's CPU-bound label is no reason: it means the CPU service
        falls with the count at every allocation, so fewer ranks are
        predicted slower. A move start_snap is predicted no slower for but
        that does not repay a boundary of its own waits for a boundary placed
        anyway (fold_start_snap, or a decided change, which lands on a
        candidate).
        """
        if not self.start_snap_armed(n) or not result["stationary"] or self.wants_more_ranks(result, n):
            return False
        return bool(self.start_snap_pinned or self.snap_pays(result, n))

    @staticmethod
    def wants_more_ranks(result, n):
        """True when the controller's result asks for more ranks than n, so no start snap goes below n.

        Its choice needs slots; the fastest count it predicts (its record's
        pick) lies above n, whether it holds for its gates (within the
        noise, not repaying the transition), waits to grow (lazy capacity
        provisioning) or has converged there; or the balance point it
        reports lies above n (the CPU peer sets the cycle, so fewer ranks
        are predicted slower), which at the ceiling is its hold for want of
        slots.
        """
        rec = result.get("record") or {}
        pick, balance = rec.get("pick"), rec.get("balance_pick")
        return bool(result.get("needs_slots") or (_number(pick) and pick > n)
                    or (_number(balance) and balance > n))

    def snap_not_slower(self, result, n):
        """True when the controller's result predicts start_snap no slower than n (tolerance 0).

        Its record describes the fastest predicted count the consult
        evaluated (pick: the best eligible, else the point pick) with its
        saving against n. The model cycle is unimodal in the count (the
        expected maximum of a CPU service that falls, then rises, with the
        count and an accelerator service rising with it), so a pick at or below
        start_snap (the largest candidate below n) with a positive saving
        puts start_snap between it and n and predicts it no slower than n.
        Nothing else in the record tells the prediction at start_snap, so
        every other result counts as not established: a pick equal to n
        (the current count is among the fastest, start_snap tied or slower),
        a pick above n, a balance point above start_snap (C(start_snap)
        above G: slower), a flat or rollover fit (no balance point, pick n),
        a result without stationary telemetry, or one of another count.
        """
        rec = result.get("record") or {}
        if not result.get("stationary") or rec.get("current_ranks", n) != n:
            return False
        pick, saving, balance = rec.get("pick"), rec.get("relative_saving"), rec.get("balance_pick")
        if _number(balance) and balance > self.start_snap:
            return False
        return bool(_number(pick) and _number(saving) and saving > 0 and pick <= self.start_snap < n)

    def snap_pays(self, result, n):
        """True when the controller predicts start_snap faster than n by more than a boundary costs.

        Its fastest predicted count is start_snap itself (snap_not_slower
        with pick == start_snap, so the record carries the saving there),
        and that saving over the horizon, remaining_cycles x saving_ms,
        exceeds what the controller charges the boundary (required_gain_s:
        the transition, plus the saving an acquisition beyond the slots held
        defers). The
        point estimate, not the lower bound: the move corrects the manager's
        own launch count, and under the wall-time objective a boundary of its
        own pays when the saving it is predicted to bring repays it; the
        controller's gates may still hold the change (its lower bound
        within the noise, or its lazy gate).
        """
        rec = result.get("record") or {}
        if not self.snap_not_slower(result, n) or rec.get("pick") != self.start_snap:
            return False
        saving, required = rec.get("saving_ms"), rec.get("required_gain_s")
        remaining = rec.get("remaining_cycles")
        if not (_number(saving) and _number(required) and _number(remaining)):
            return False
        return remaining * saving / 1000.0 > required

    def fold_start_snap(self, segment, statuses):
        """The count a safety boundary relaunches at when the start snap is armed (P0.3), else None.

        The same-count relaunch is paid for anyway, so the move to start_snap
        costs no boundary of its own there; it is made when needed (the start
        breaks the pinned processors factors: start_snap_pinned) or when the
        controller's latest result predicts start_snap no slower than n
        (snap_not_slower: owner decision 1, inside the slots held no
        predicted speed is given up). Not while the controller verifies a
        change (the segment it compares against the count left must stay at
        that count) or wants more ranks (wants_more_ranks), and only on the
        controller's latest successful result for this segment
        (fresh_decision). Recorded like the snap at a hold
        (record_manager_change).
        """
        n, result = self.ranks[self.cpu], self.fresh_decision(segment)
        if (not self.start_snap_armed(n) or result is None or self.verifying()
                or self.wants_more_ranks(result, n)):
            return None
        if not (self.start_snap_pinned or self.snap_not_slower(result, n)):
            return None
        choice = self.start_snap
        why = ("the derived start breaks the pinned processors factors" if self.start_snap_pinned
               else f"the controller predicts {choice} ranks no slower")
        reason = (f"safety boundary: the derived start {n} is not a grid candidate ({why}); the relaunch it "
                  f"costs anyway moves to {choice}")
        self.say(f"segment {segment}: {reason}")
        self.record_manager_change(segment, n, choice, reason, result, self.horizon(statuses, self.cycle_s))
        return choice

    def probe_target(self, result, n):
        """The probe count the controller's result names for n (its record's probe_pick), else None.

        Only a stationary result of the count running, whose probe lies below
        it and is a grid candidate when the candidates are known, and never
        while the controller wants more ranks (wants_more_ranks).
        """
        rec = result.get("record") or {}
        pick = rec.get("probe_pick")
        if (not result.get("stationary") or rec.get("current_ranks", n) != n or not _number(pick)
                or not 1 <= pick < n or self.wants_more_ranks(result, n)):
            return None
        counts = self.candidates()
        if counts and pick not in counts:
            return None
        return int(pick)

    def fold_probe(self, segment, statuses):
        """The count a safety boundary relaunches at to probe the release direction (O1), else None.

        A run that holds a count no measurement lies below predicts no release
        faster (controller.py, Probe): its converged hold names probe_pick,
        the largest allowed count whose pair with the count running spans
        MIN_RELATIVE_SPREAD, when the controller predicts it no slower. The
        same-count relaunch is paid for anyway, so the move costs no boundary
        of its own (owner decision of 2026-10-08). The start snap is tried
        first, but a hold that names a probe predicts no count below faster,
        so an unpinned snap does not fold with it and the probe, which lands
        on a candidate, replaces it. Not while the controller verifies a
        change (the segment it compares against must stay at its count) or
        wants more ranks, and only on the controller's latest successful
        result for this segment (fresh_decision). Recorded like the start
        snap (record_manager_change), marked probe: the controller neither
        verifies nor reverts it, and its next consults decide from the count
        measured there.
        """
        n, result = self.ranks[self.cpu], self.fresh_decision(segment)
        if result is None or self.verifying():
            return None
        choice = self.probe_target(result, n)
        if choice is None:
            return None
        reason = (f"safety boundary: no count below {n} {self.cpu} ranks was measured and the controller "
                  f"predicts {choice} no slower; the relaunch it costs anyway probes {choice} (the release "
                  f"direction)")
        self.say(f"segment {segment}: {reason}")
        self.record_manager_change(segment, n, choice, reason, result, self.horizon(statuses, self.cycle_s),
                                   kind="probe")
        return choice

    def record_manager_change(self, segment, n, choice, reason, result, horizon, kind="start_snap"):
        """Put the manager's start snap (M-8), probe or forced release into the controller's history, by kind.

        kind "forced" is a release to the count the slots place once a
        satellite ends (expiry_count, leave_expiring): the controller neither
        verifies nor reverts it, as for a ceiling that falls below the count.

        The move off a derived start that is not a candidate is the manager's
        correction of its own launch count, made before the box and the
        processors command were known (owner decision 2: candidates respect
        the pinned factors where possible; the driver's '*' substitution is
        the fallback only when no compatible count exists). It is not a
        change predicted faster, so the controller does not verify it, revert
        it or ban below it: a coin-flip release test on a zero-effect move
        would otherwise send the run back to a substituted or poor grid and
        ban every compatible count below it. The controller measures the
        snapped count like any other and does not return to the count left,
        which is not a candidate, unless that count is also the one a probe
        left (probe_home): a return there re-arms the snap
        (start_snap_armed). The probe (kind "probe", fold_probe) is a
        move predicted no slower made to measure the release direction:
        neither verified nor reverted for the same reason, the count measured
        there decides the next move. Written to decisions.jsonl as a grow or
        release record of this segment; the controller the manager created
        takes it in process (append_decision).
        """
        last = result.get("record") or {}
        rec = dict(segment=segment, next_index=segment + 1, segment_dir=str(self.seg_dir(segment)),
                   current_ranks=n, planned_ranks=n, remaining_cycles=max(int(horizon), 0), choice=choice,
                   action="release" if choice < n else "grow", reason=reason, source="manager",
                   stationary=True)
        rec[kind] = True
        for key in ("t_current_ms", "operating_point"):
            if key in last:
                rec[key] = last[key]
        self.append_decision(rec)

    def append_decision(self, rec):
        """Append a record of the manager's own to the controller's history. The controller the
        manager created takes it in process (Controller.absorb, the update a reload applies), so
        its telemetry offsets and the regime a verification compares with survive; one without
        absorb() is re-created from the history before its next consult (an injected one, in
        tests, is left as it is). False when the file cannot be written."""
        try:
            with open(self.run_dir / "decisions.jsonl", "a") as handle:
                handle.write(json.dumps(rec) + "\n")
        except OSError as exc:
            self.say(f"decisions.jsonl not written: {exc}")
            return False
        if self.owns_decider and self.decider is not None:
            absorb = getattr(self.decider, "absorb", None)
            if callable(absorb):
                absorb(rec)
            else:
                self.decider = None
        return True

    def carry_verification(self, segment):
        """Carry a change the controller has not verified yet into a segment that replaces the one
        it was being verified in (M-4).

        The controller verifies a change at the first segment after it; a
        final boundary, a continuation or a safety boundary can end that
        segment before the telemetry was stationary, and the controller
        forgets a verification whose segment ended. When the history's latest
        record still carries one whose new count is the count this segment
        is launched at, the change is written again as a grow or release
        record of the segment before it, so the controller verifies it here.
        """
        last = last_jsonl_record(self.run_dir / "decisions.jsonl")
        pending = (last or {}).get("pending_verification")
        if not isinstance(pending, dict) or pending.get("to") != self.ranks[self.cpu]:
            return
        if last.get("segment_dir") == str(self.seg_dir(segment)) or not pending.get("from"):
            return
        back, to = int(pending["from"]), int(pending["to"])
        wanted = int(pending.get("wanted") or to)
        rec = dict(segment=last.get("segment"), next_index=segment,
                   segment_dir=pending.get("previous_dir") or last.get("segment_dir"), current_ranks=back,
                   planned_ranks=back, choice=wanted, action="grow" if wanted > back else "release",
                   relative_saving=pending.get("predicted_saving"),
                   t_current_ms=(pending.get("before") or {}).get("cycle"), source="manager",
                   reason=f"verification of {back} -> {to} carried from {last.get('segment_dir')} "
                          f"into seg{segment:02d}")
        if self.append_decision(rec):
            self.say(f"segment {segment}: the controller's verification of {back} -> {to} continues here")

    def note_processors(self, segment, statuses):
        """Copy each driver's notice about fitting the user's processors command into manager.log."""
        for name, st in statuses.items():
            notice = (st or {}).get("processors_notice")
            if notice and (segment, name, notice) not in self.notices:
                self.notices.add((segment, name, notice))
                self.say(f"segment {segment} {name} ({self.ranks[name]} ranks): {notice}")

    # -- slots -------------------------------------------------------------------------

    def secure_slots(self, choice, wait_s=None, stop=None, need_s=None):
        """Acquire slots from the pool for a pick above those held; returns the count the slots held allow.

        Short of the pick, the count is the best grid candidate at or below
        the slots held (a held count can be a slab grid), and never below
        the count running. The time the acquisition blocked goes into the
        grow record: as acquisition_s when it granted slots, the measured
        acquisition latency (the slowest one is passed to the controller,
        acquisition_estimate, and the controller labels its source
        "measured" from these records), and as blocked_s when it granted
        none, a wait that measures no acquisition (a satellite cancelled
        after the pool's grace period would otherwise read as a measured
        latency of that bound). wait_s lets a satellite take longer than the
        pool's grace period (a scheduled count, fixed_growth); stop ends the
        wait early (the segment's mpirun exited); need_s is the satellite
        time the run can use at most (satellite_need_s), the floor of its
        time limit. Every grow record also holds the pool's account of the
        acquisition (the wait allowed, the time limit and floor asked, each
        satellite's start after sbatch, a pending one's reason and expected
        start, the ssh check's time and the remote locked-memory limit, or
        its error).
        """
        held = self.held_ceiling()
        if choice > held and self.pool:
            # The scheduler is called at most once a minute (Pool.acquire), and a growth decided
            # within a minute of the last acquisition began (a replacement's, E3's fifteenth job)
            # would be answered with no slots at every consult until the minute passed: the
            # acquisition waits out the rest of it, as a replacement does (replacement_ready)
            spacing = getattr(self.pool, "spacing_left", None)
            left = spacing() if callable(spacing) else 0.0
            if left > 0.0:
                self.say(f"grow: the acquisition for {choice} {self.cpu} ranks waits {left:.0f} s, until a minute "
                         f"has passed since the last one began (scheduler calls at most once a minute)")
                while left > 0.0:
                    if stop is not None and stop():
                        return self.best_at_or_below(held)
                    self.pool.sleep(min(left, 1.0))
                    left = spacing()
            t_asked = time.time()
            gained = self.pool.acquire(choice - held, wait_s=wait_s, stop=stop, need_s=need_s)
            spent = time.time() - t_asked
            if gained:
                self.acquisition_s = max(self.acquisition_s or 0.0, spent)
            held = self.held_ceiling()
            timing = {"acquisition_s" if gained else "blocked_s": round(spent, 3)}
            if self.gpu_growth:
                timing["unit"] = "gpus"       # GPU-node growth: wanted, gained_slots and held_ranks count GPUs
            self.record(event="grow", wanted=choice, gained_slots=gained, held_ranks=held,
                        satellites=[s["job"] for s in self.pool.satellites],
                        satellite_kinds=[s.get("kind") for s in self.pool.satellites], **timing,
                        **(getattr(self.pool, "last_acquisition", None) or {}))
        return choice if choice <= held else self.best_at_or_below(held)

    def trim_pool(self, count):
        """Cancel the satellites, newest first, that a launch at `count` malleable ranks does not need: the
        slots of both peers and the manager's; in GPU-node growth the GPUs of `count` (the CPU peer then
        takes the cores of the nodes kept), and a satellite of several nodes gives up those the count
        does not run on (Pool.release_hosts, offered again later), so no GPU node idles while held."""
        if not self.gpu_growth:
            return self.pool.release(keep=count + self.acc_ranks + self.ceiling_reserve)
        freed = self.pool.release(keep=0, keep_gpus=count)
        shrink = getattr(self.pool, "release_hosts", None)
        if callable(shrink):
            needed = {host for host, _, _ in self.gpu_layout(count)}
            for satellite in list(self.pool.satellites):
                extra = [host for host, _ in satellite["hosts"] if host not in needed]
                if extra and len(extra) < len(satellite["hosts"]) and \
                        self.pool.can_release(satellite["job"], extra):
                    size = sum(n for host, n in satellite["hosts"] if host in set(extra))
                    if not shrink(satellite["job"], extra, offer_again=True):
                        freed += size
        return freed

    def slow_core_finding(self, segment):
        """Slower cores among the hosts this segment's launch added (slow_cores), for the controller.

        The suspects are the hosts of the satellites the segment was launched
        over and the one before was not, the reference the hosts held before
        them (the base job's and the satellites kept), as lay_blame takes
        them; the numbers are the CPU peer's per-host Timer means of the
        windows read so far. Every consult passes it (slow_hosts); the
        controller weighs it at the verification of the growth that added
        the hosts (Controller._slow_core_excess), so any growth, of any size,
        can release a slow node and ask for another. None without a pool or
        an added satellite, while a blame is in progress, or when no host is
        named; and in GPU-node growth, where the malleable peer's Timer
        means are no split of its work (Controller's accelerated).
        """
        if not self.pool or self.blamed or self.replacing or self.gpu_growth:
            return None
        satellites = getattr(self.pool, "satellites", [])
        added = [h for s in satellites if s["job"] in self.launched_on - self.previous_launched_on
                 for h, _ in s["hosts"]]
        if not added:
            return None
        before = [h for h, _ in getattr(self.pool, "base", [])] + \
            [h for s in satellites if s["job"] in self.previous_launched_on for h, _ in s["hosts"]]
        tail = self.tails_of(segment).get(self.cpu)
        by_host = tail.hosts.result() if tail is not None and getattr(tail, "hosts", None) is not None else {}
        status = self.statuses(segment).get(self.cpu) or {}
        balanced = bool((status.get("host_balance") or {}).get("applied"))
        return slow_cores(by_host, added, before, balanced=balanced)

    def replacement_ready(self, segment, windows, cycle, result, horizon, stop=None):
        """A comm excess or slower cores the controller lays on this segment's new hosts: blame them,
        acquire their replacement; True once the relaunch on the replacement can be placed.

        The controller found the growth into this segment no slower than the
        count left but far off its prediction, with the rest of the cycle
        outside the pair compute risen by a material share of it
        (COMM_EXCESS_SHARE) or the pair work risen as slower cores make it
        (PAIR_WORK_RISE; Controller._comm_excess), or, at any growth, the
        hosts it added named by their ranks' Pair time per atom
        (slow_core_finding, Controller._slow_core_excess), and asks for the
        same count on other hosts (action "replace") while that repays the
        transition. The suspects are the hosts of the satellites this
        boundary added (the hosts held before were measured in the segment
        before), and lay_blame blames among them: by their ranks' own Pair
        and Comm times when the fix writes them, else by node class. Blamed
        hosts are marked in the pool at once (never offered again), and every
        satellite holding one is released at the boundary
        (finish_replacement: Pool.blacklist), a spared host with it, unmarked;
        a single such satellite that holds other hosts too gives up the
        blamed ones alone and keeps the rest (Pool.can_release,
        Pool.release_hosts), so only their slots are acquired anew.
        Their slots are acquired anew first, as a growth's are (whole idle
        nodes by best fit, else spare cores; the excluded hosts and classes
        are not offered), once the scheduler's once-a-minute spacing after
        the boundary's own acquisition has passed, and the run goes on
        meanwhile. When the boundary added no satellite, or the pool grants
        fewer slots than the blamed satellites held, the measurement stands
        (Controller.replacement_refused) and the marks stay. Once the
        replacement has run, the controller compares it with the blamed
        segment at the same count, and a refuted blame returns the marks
        (settle_replacement). Recorded as a comm_excess event and a grow
        event (replacement True) of segments.jsonl.
        """
        n = self.ranks[self.cpu]
        excess = (result.get("record") or {}).get("comm_excess") or {}
        refuse = getattr(self.controller(), "replacement_refused", None)
        added = ([s for s in getattr(self.pool, "satellites", []) if s["job"] in self.launched_on - self.previous_launched_on]
                 if self.pool else [])
        hosts = [h for s in added for h, _ in s["hosts"]]
        if not added:
            self.say(f"window {windows}, cycle {cycle}: hold (the controller finds a comm excess, but this boundary "
                     f"added no satellite, so no host is blamed; the measurement stands)")
            if callable(refuse):
                refuse(str(self.seg_dir(segment)))
            return False
        if not self.blamed:
            before = [h for h, _ in getattr(self.pool, "base", [])] + \
                [h for s in getattr(self.pool, "satellites", []) if s["job"] in self.previous_launched_on
                 for h, _ in s["hosts"]]
            blame = self.lay_blame(segment, windows, cycle, added, before, excess)
            self.blamed_hosts = blame["hosts"]
            holding = [s for s in added if any(h in self.blamed_hosts for h, _ in s["hosts"])]
            # one satellite that holds other hosts too lets the blamed ones go alone (Pool.can_release: its
            # batch host stays and the site has not refused a shrink); otherwise each satellite goes whole
            can_release = getattr(self.pool, "can_release", None)
            alone = (len(holding) == 1 and callable(can_release) and
                     can_release(holding[0]["job"], [h for h, _ in holding[0]["hosts"] if h in self.blamed_hosts]))
            self.blamed = {s["job"]: [(h, k) for h, k in s["hosts"] if not alone or h in self.blamed_hosts]
                           for s in holding}
            released = [h for hs in self.blamed.values() for h, _ in hs]
            self.blame = dict(hosts=list(self.blamed_hosts), classes=list(blame["classes"]),
                              signal=excess.get("signal"))
            what = (f"{', '.join(released)} {'leaves' if len(released) == 1 else 'leave'} satellite "
                    f"{', '.join(self.blamed)} at the boundary, which keeps its other hosts, once the slots are "
                    f"acquired elsewhere" if alone else
                    f"satellite {', '.join(self.blamed)} ({', '.join(released)}) is released at the boundary once its "
                    f"slots are acquired elsewhere")
            self.say(f"window {windows}, cycle {cycle}: {result['reason']}; {blame['text']}; {what}")
            hosts = released
        else:
            hosts = [h for hs in self.blamed.values() for h, _ in hs]
        slots = sum(size for hs in self.blamed.values() for _, size in hs)
        # The scheduler is called at most once a minute (Pool.acquire), and an excess is often found
        # within a minute of the boundary's own acquisition: the replacement waits out the rest of it
        # (the run goes on meanwhile), which acquire would answer with no slots and the measurement
        # would stand (E3's thirteenth job: blamed 33 s after the growth's acquisition, the EPYC 7713P
        # node ran the rest of the run)
        spacing = getattr(self.pool, "spacing_left", None)
        left = spacing() if callable(spacing) else 0.0
        if left > 0.0:
            self.say(f"grow: the replacement of {', '.join(hosts)} waits {left:.0f} s, until a minute has passed "
                     f"since the last acquisition began (scheduler calls at most once a minute)")
            while left > 0.0:
                if stop is not None and stop():
                    return False
                self.pool.sleep(min(left, 1.0))
                left = spacing()
        due = self.growth_deadline()
        if due is not None and time.time() >= due:
            self.say(f"window {windows}, cycle {cycle}: hold (the replacement of {', '.join(hosts)} waits: the job's "
                     f"end or a satellite's comes within reach before slots could be acquired)")
            return False
        held_before = self.replacement_keep = self.pool.held_slots()
        t_asked = time.time()
        gained = self.pool.acquire(slots, stop=stop, need_s=self.satellite_need_s(horizon))
        spent = time.time() - t_asked
        if gained:
            self.acquisition_s = max(self.acquisition_s or 0.0, spent)
        timing = {"acquisition_s" if gained else "blocked_s": round(spent, 3)}
        self.record(event="grow", wanted=n, gained_slots=gained, held_ranks=self.held_ceiling(), replacement=True,
                    replaced_slots=slots, replaced_hosts=hosts,
                    satellites=[s["job"] for s in self.pool.satellites],
                    satellite_kinds=[s.get("kind") for s in self.pool.satellites], **timing,
                    **(getattr(self.pool, "last_acquisition", None) or {}))
        if gained < slots:
            if gained:
                self.pool.release(keep=held_before)
            self.say(f"window {windows}, cycle {cycle}: hold (the pool gave {gained} of the {slots} slots a "
                     f"replacement of {', '.join(hosts)} needs; the run goes on with them and the measurement stands)")
            if callable(refuse):
                refuse(str(self.seg_dir(segment)))
            return False
        return True

    def lay_blame(self, segment, windows, cycle, added, before, excess, replacement=False):
        """Blame hosts of the satellites `added` for an excess; returns dict(hosts, classes, text).

        The suspects are the added satellites' hosts; `before` are the hosts
        measured before them (the base job's and the satellites kept). With
        per-host Timer means (a fix build from 2026-10-26 on), the suspects
        whose ranks' own Pair time per atom or Comm time stands out against
        the hosts before are blamed and the others spared (slow_hosts); for
        slower cores the controller weighed (excess signal "slow cores"), the
        hosts it named. Otherwise a suspect whose class (Pool.host_class: core
        layout and features) no host before carries is blamed, a suspect of a
        class that ran before is spared, and every suspect is blamed when none
        brings a new class. A blamed host's class is blamed with it when no
        host before carries it: no node of the class is offered again
        (Pool.mark_class), since a replacement of the same kind shows the same
        excess (E3's eighth job: node0612 for node0611, two EPYC 7543 nodes of
        one purchase). Blamed hosts are marked at once (Pool.mark).
        replacement True: the blame of a replacement slower than the hosts it
        replaced. Recorded as a comm_excess event of segments.jsonl.
        """
        hosts = [h for s in added for h, _ in s["hosts"]]
        host_class = getattr(self.pool, "host_class", None)
        mark_class = getattr(self.pool, "mark_class", None)
        classes = ({h: host_class(h) for h in hosts} if callable(host_class) and callable(mark_class)
                   else {})
        measured = {host_class(h) for h in before} - {None} if classes else set()
        tail = self.tails_of(segment).get(self.cpu)
        by_host = tail.hosts.result() if tail is not None and getattr(tail, "hosts", None) is not None else {}
        if excess.get("signal") == "slow cores":
            # the hosts the controller weighed (slow_core_finding at its consult), not a test repeated
            # over a window more, which a host near the bar could pass
            weighed = {str(h).split(".", 1)[0] for h in excess.get("hosts") or []}
            named = [h for h in hosts if str(h).split(".", 1)[0] in weighed]
            test, numbers = ("pair" if named else None), dict(excess.get("host_times") or {})
        else:
            named, test, numbers = slow_hosts(by_host, hosts, before, excess.get("t_measured_ms"))
        new = [h for h in hosts if classes.get(h) and classes[h] not in measured]
        blamed_hosts = named or new or list(hosts)
        spared = [h for h in hosts if h not in blamed_hosts]
        mark = getattr(self.pool, "mark", None)
        for host in blamed_hosts:
            if callable(mark):
                mark(host)
        blamed_classes, siblings = [], []
        for host in blamed_hosts:
            cls = classes.get(host)
            if cls and cls not in measured and cls not in blamed_classes:
                blamed_classes.append(cls)
                siblings += mark_class(cls)
        why = {"pair": "its ranks' Pair time per atom", "comm": "its ranks' Comm time"}.get(test)
        holding = [s for s in added if any(h in blamed_hosts for h, _ in s["hosts"])]
        extra = dict(attribution=test or "class")
        if numbers:
            extra["host_times"] = numbers
        if replacement:
            extra["replacement"] = True
        if excess.get("signal") == "slow cores":
            extra.update(saving_ms=excess.get("saving_ms"), se_saving_ms=excess.get("se_saving_ms"))
        self.record(event="comm_excess", segment=segment, window=windows, cycle=cycle,
                    satellites=[s["job"] for s in holding], hosts=[h for s in holding for h, _ in s["hosts"]],
                    blamed_hosts=blamed_hosts, spared_hosts=spared, classes=blamed_classes, class_nodes=siblings,
                    **extra,
                    **{k: excess.get(k) for k in ("t_predicted_ms", "t_measured_ms", "miss_ms", "se_miss_ms",
                                                  "rest_before_ms", "rest_after_ms", "rise_ms", "se_rise_ms",
                                                  "comm_before_ms", "comm_after_ms", "pair_before_ms",
                                                  "pair_after_ms", "pair_work_rise", "se_pair_work", "signal",
                                                  "windows")})
        what = "; ".join(self.pool.class_text(c, [host_class(h) for h in before]) for c in blamed_classes)
        if test:
            shown = ", ".join(f"{h} {numbers[h]['pair_ms_per_katom']:.1f}" if test == "pair" else
                              f"{h} {numbers[h]['comm_ms']:.2f}" for h in hosts + [b for b in before if b in numbers])
            text = (f"blamed: {', '.join(blamed_hosts)}, by {why} against the hosts before "
                    + (f"(ms per 1,000 atoms: {shown})" if test == "pair" else f"(ms: {shown})")
                    + (f", with the class the segment before did not run ({what}), whose nodes are not offered "
                       f"again" + (f" ({', '.join(siblings)} among them)" if siblings else "") if blamed_classes else "")
                    + (f"; spared: {', '.join(spared)}" if spared else ""))
        elif blamed_classes:
            text = (f"blamed: {', '.join(blamed_hosts)} and the class the segment before did not run "
                    f"({what}), whose nodes are not offered again"
                    + (f" ({', '.join(siblings)} among them)" if siblings else "")
                    + (f"; spared: {', '.join(spared)} (its class ran in the segment before)" if spared else ""))
        else:
            text = (f"blamed: {', '.join(blamed_hosts)}, the hosts this boundary added (their classes ran "
                    f"in the segment before), which are not offered again")
        return dict(hosts=blamed_hosts, classes=blamed_classes, text=text)

    def finish_replacement(self, segment):
        """At the boundary a replace decision placed: release the blamed hosts and tell the controller.

        A satellite whose hosts all go is cancelled (Pool.blacklist); one that
        replacement_ready planned to keep its other hosts lets the blamed ones
        go alone (Pool.release_hosts), and when the site refuses that the
        replacement is given up (abandon_replacement).
        """
        hosts = [h for hs in self.blamed.values() for h, _ in hs]
        shrink = getattr(self.pool, "release_hosts", None)
        kept = []
        for job, gone in self.blamed.items():
            held = next((s for s in getattr(self.pool, "satellites", []) if s["job"] == job), None)
            if held is not None and len(gone) < len(held["hosts"]) and callable(shrink):
                error = shrink(job, [h for h, _ in gone])
                if error:
                    self.abandon_replacement(segment, job, [h for h, _ in gone], error)
                    return
                kept.append(job)
        for host in self.blamed_hosts or hosts:
            self.pool.blacklist(host)     # cancels a satellite whose hosts all go, a spared one unmarked
        self.record(event="replaced", segment=segment, satellites=list(self.blamed), hosts=hosts,
                    ranks=self.ranks[self.cpu], **({"kept_satellites": kept} if kept else {}))
        replace = getattr(self.controller(), "replace_hosts", None)
        if callable(replace):
            replace(str(self.seg_dir(segment)))
        cause = "slower cores" if (self.blame or {}).get("signal") == "slow cores" else "comm excess"
        what = (f"{', '.join(hosts)} left satellite {', '.join(kept)} at this boundary for the {cause} "
                f"{'they' if len(hosts) > 1 else 'it'} showed" if kept else
                f"satellite {', '.join(self.blamed)} ({', '.join(hosts)}) released at this boundary for the "
                f"{cause} it showed")
        self.say(f"segment {segment}: {what}; the next segment runs {self.ranks[self.cpu]} "
                 f"{self.cpu} ranks on the replacement slots, and the controller sets this segment's "
                 f"measurement aside")
        self.refutable, self.blame = dict(self.blame or dict(hosts=hosts, classes=[]), segment=segment), None
        self.blamed, self.blamed_hosts, self.replacing = {}, [], False

    def abandon_replacement(self, segment, job, hosts, error):
        """The site refused to let `hosts` leave satellite `job` alone (Pool.release_hosts, which then tries
        no shrink again this run): the slots acquired for the replacement go back, the blamed hosts stay,
        and the measurement stands (Controller.replacement_refused); the boundary relaunches the count on
        the hosts held."""
        if self.replacement_keep is not None:
            self.pool.release(keep=self.replacement_keep)
        refuse = getattr(self.controller(), "replacement_refused", None)
        if callable(refuse):
            refuse(str(self.seg_dir(segment)))
        self.record(event="replacement_abandoned", segment=segment, satellite=job, hosts=hosts, error=error)
        self.say(f"segment {segment}: satellite {job} could not give up {', '.join(hosts)} alone ({error}); the "
                 f"replacement's slots go back, {', '.join(hosts)} {'stay' if len(hosts) > 1 else 'stays'}, and "
                 f"the measurement stands")
        self.blamed, self.blamed_hosts, self.replacing, self.blame = {}, [], False, None

    def settle_replacement(self, segment, result):
        """The controller's verdict on a replacement, at the replacement's verification.

        The verdict may come at a later consult than the replacement's
        verification, or at the next segment's first one, when the
        comparison was inconclusive at first (Controller._replacement_due_check).
        A blame the replacement refuted (no faster than the blamed hosts at
        the same count) returns the hosts and classes it marked to the pool
        (Pool.unmark), so a false alarm costs one relaunch rather than a
        node class; a confirmed one keeps them out for the rest of the run.
        A replacement slower than the count the growth left and than the
        blamed hosts, with an excess of its own (the controller's
        replacement_excess, which undoes the growth without a ban), has its
        own added hosts blamed (lay_blame, replacement True), and the first
        blame stands. Recorded as a replacement_check event of
        segments.jsonl.
        """
        rec = result.get("record") or {}
        own = rec.get("replacement_excess") or {}
        if self.refutable and own.get("excess"):
            blame, self.refutable = self.refutable, None
            added = [s for s in getattr(self.pool, "satellites", []) if s["job"] in self.launched_on - self.previous_launched_on]
            before = [h for h, _ in getattr(self.pool, "base", [])] + \
                [h for s in getattr(self.pool, "satellites", []) if s["job"] in self.previous_launched_on
                 for h, _ in s["hosts"]]
            self.record(event="replacement_check", segment=segment, blamed_segment=blame.get("segment"),
                        refuted=False, own_excess=True, hosts=blame.get("hosts") or [],
                        classes=blame.get("classes") or [], blamed_ms=own.get("blamed_ms"),
                        replacement_ms=own.get("t_measured_ms"), gain_ms=-own.get("slower_ms", 0.0),
                        se_gain_ms=own.get("se_slower_ms"))
            if not added:
                self.say(f"segment {segment}: the replacement ran slower than the blamed hosts with an excess of its "
                         f"own, but added no satellite to blame; the first blame stands")
                return
            excess = {"t_measured_ms": own.get("t_measured_ms"), "rest_before_ms": own.get("rest_blamed_ms"),
                      "rest_after_ms": own.get("rest_ms"), "rise_ms": own.get("rise_ms"),
                      "se_rise_ms": own.get("se_rise_ms"), "pair_before_ms": own.get("pair_blamed_ms"),
                      "pair_after_ms": own.get("pair_ms"), "pair_work_rise": own.get("pair_work_rise"),
                      "se_pair_work": own.get("se_pair_work"), "signal": own.get("signal"),
                      "windows": own.get("windows")}
            laid = self.lay_blame(segment, rec.get("windows"), None, added, before, excess, replacement=True)
            self.say(f"segment {segment}: the replacement ran {own['t_measured_ms']:.2f} ms against "
                     f"{own['blamed_ms']:.2f} ms on the hosts it replaced, with an excess of its own; the first blame "
                     f"stands, and {laid['text']}")
            return
        if not self.refutable or not (rec.get("comm_excess_again") or rec.get("replacement_clean")):
            return
        blame, self.refutable = self.refutable, None
        check = rec.get("replacement_check") or {}
        refuted = bool(rec.get("comm_excess_again"))
        hosts, classes = blame.get("hosts") or [], blame.get("classes") or []
        if refuted:
            unmark = getattr(self.pool, "unmark", None)
            if callable(unmark):
                unmark(hosts, classes)
        self.record(event="replacement_check", segment=segment, blamed_segment=blame.get("segment"),
                    refuted=refuted, hosts=hosts, classes=classes,
                    **{k: check.get(k) for k in ("blamed_ms", "replacement_ms", "gain_ms", "se_gain_ms")})
        numbers = (f"{check['replacement_ms']:.2f} ms on the replacement against {check['blamed_ms']:.2f} ms on "
                   f"the blamed hosts" if check.get("blamed_ms") is not None and check.get("replacement_ms") is not None
                   else "no comparison with the blamed segment")
        if refuted:
            self.say(f"segment {segment}: the replacement is no faster than the blamed hosts ({numbers}); the "
                     f"blame is refuted, {', '.join(hosts) or 'its hosts'}"
                     + (f" and {len(classes)} node class(es)" if classes else "")
                     + " return to the pool, and no further host is blamed this run")
        else:
            self.say(f"segment {segment}: the replacement is faster than the blamed hosts ({numbers}); the blame "
                     f"stands")

    def satellite_need_s(self, horizon):
        """Seconds of a satellite the run in progress can use at most, else None (no cycle time yet).

        The exchanges a change can still pay over (horizon) at the cycle of
        the count held, which a growth only shortens, plus the transition
        measured on the current launch path (a stand-in for the one onto the
        satellite) and the reserve a stop keeps before an end. The
        pool asks it as the floor of the satellite's time limit (--time-min),
        so the backfill scheduler may start the satellite on nodes it holds
        for a later job; a satellite that ends before the run anyway is left
        at a boundary of its own (satellite_deadline).
        """
        if not self.cycle_s or horizon is None:
            return None
        return horizon * self.cycle_s + (self.transition_cost_s or 0.0) + self.reserve_s()

    def plan_fixed_count(self, stop_at, wanted):
        """(count to launch after a scheduled boundary, count still needing slots or None).

        With a pool, a count above the slots held is launched at the held
        ceiling unless the segment before the boundary acquires more
        (fixed_growth). A batch allocation without a pool cannot place more
        than it holds, so the count is lowered now. Outside a batch system
        nothing is held; the node ceiling is derived, and a developer's
        explicit count above it is launched as asked. At the boundary a
        count that is not a grid candidate is moved to one (scheduled_count).
        """
        held = self.held_ceiling()
        if wanted <= held:
            return wanted, None
        if self.pool:
            return held, wanted
        if self.batch:
            self.say(f"schedule: {wanted} {self.cpu} ranks after cycle {stop_at} exceed the {held} the "
                     f"allocation places; that boundary uses {held}")
            return held, None
        self.say(f"schedule: {wanted} {self.cpu} ranks after cycle {stop_at} exceed the node's derived "
                 f"ceiling {held}; launched as asked")
        return wanted, None

    def fixed_growth(self, stop_at, wanted, wait_s=None, stop=None):
        """Acquire slots for a scheduled count above those held; returns the count to launch.

        wait_s: how long a satellite may take to start, when longer than the
        pool's grace period (the time left before the scheduled stop); stop:
        ends the wait when it returns True (the segment's mpirun exited).
        """
        secured = self.secure_slots(wanted, wait_s=wait_s, stop=stop)
        if secured < wanted:
            self.say(f"schedule: {wanted} {self.cpu} ranks after cycle {stop_at}, but the slots held place "
                     f"{secured}; that boundary uses {secured}")
        return secured

    def scheduled_count(self, stop_at, count):
        """A scheduled count moved to the best grid candidate at or below it, when the box is known.

        A developer's count above the derived ceiling outside a batch
        system lies beyond the candidates and is launched as asked.
        """
        if count > self.reachable_ceiling():
            return count
        return self.to_candidate(count, f"schedule after cycle {stop_at}")

    # -- boundary placement and measurement ------------------------------------------

    def fresh_stop(self, segment, t_read):
        """(stop cycle or None, text for the log): plan_stop on statuses re-read now.

        t_read is the status read before the consult; the time since then
        (consult, acquisition) is reported in the log only, since the fresh
        cycle already includes it. The margin covers the time from the start
        of the fresh read, which the caller ends by writing the control file.
        """
        t_fresh = time.time()
        fresh = self.statuses(segment)
        fresh_cycle = self.current_cycle(fresh)
        if fresh_cycle is None:
            return None, "no peer status to place the stop from"
        cycle_s = latest_cycle_s(self.edge_rows(segment))
        stop, margin, why = plan_stop(fresh_cycle, self.window, time.time() - t_fresh, cycle_s,
                                      horizon=self.horizon(fresh, cycle_s))
        if stop is None:
            return None, why
        return stop, f"cycle {fresh_cycle} read {t_fresh - t_read:.2f} s after the decision's status, margin {margin}"

    @staticmethod
    def stop_declined(statuses, stop_at):
        """True when a driver reports that the stop at stop_at was not agreed and it runs on.

        The drivers agree on a stop through the coupling (contract G4): a
        driver whose peer did not request the same stop in time continues at
        that cycle and reports stop.state "declined". A status past the stop
        without a checkpoint means the same, for drivers that write no stop
        state.
        """
        for st in statuses.values():
            if not st:
                continue
            stop = st.get("stop") or {}
            if stop.get("state") == "declined" and (
                    stop.get("requested") == stop_at
                    or (stop.get("requested") is None and (stop.get("cycle") or 0) >= stop_at)):
                return True
            if st.get("cycle") is not None and st["cycle"] > stop_at and not st.get("checkpoint"):
                return True
        return False

    def reissue_stop(self, segment, stop_at, t_read):
        """A fresh stop after the drivers declined stop_at (the Gate A fresh-stop rule), or None."""
        stop, detail = self.fresh_stop(segment, t_read)
        if stop is not None and stop > stop_at:
            write_control(self.run_dir, stop)
            self.say(f"segment {segment}: the peers did not agree on the stop at cycle {stop_at} in time and ran "
                     f"on; stop re-issued at cycle {stop} ({detail})")
            return stop
        control = self.run_dir / "control.json"
        if control.exists():
            control.unlink()
        self.say(f"segment {segment}: the peers did not agree on the stop at cycle {stop_at} in time and ran "
                 f"on; no fresh stop fits ({detail}); the boundary is dropped")
        return None

    def resumed_first_chunk(self, previous, statuses):
        """Longest first chunk, in exchanges, over the peers resumed from `previous`; None if unknown.

        It follows from each peer's status at the previous stop
        (resumed_chunk_cycles) and the window this segment was launched with.
        A scheduled stop inside that chunk shortens it further, but then the
        segment ends with the chunk, writes no telemetry window, and the
        loop-time stand-in (loop_window) already holds the exact count.
        """
        counts = []
        for name in statuses:
            count = resumed_chunk_cycles(read_json(self.seg_dir(previous) / f"{name}.status.json"), self.window)
            if count is None:
                return None
            counts.append(count)
        return max(counts) if counts else None

    def measure_transition(self, segment, previous, statuses, rows, launch_path, previous_exit_wall,
                           final=False, launch_key=None):
        """Record the boundary into `segment` once it can be measured; True when done.

        The drivers stamp their phases (contract in driver.py), and the cost
        runs from the previous segment's stop to this one's first exchange
        (transition_event), less the exchanges of the first chunk: the first
        window's, or fewer when the stop left a shorter piece of its run
        command (resumed_first_chunk). A driver without phase stamps gets the
        older lower bound: previous mpirun exit to this segment's first
        status, less the same exchanges. With `final` (the segment has
        exited) and no telemetry window, each peer's first loop time in its
        log stands in for its first window (loop_window). The compute
        subtracted is the first window of the peer with the smaller cycle
        time (first_window_basis), which keeps the start skew between the
        peers in the cost. The cost is also the startup basis of the
        segment's launch key (launch_key) for the watchdog.
        """
        firsts = {name: r[0] for name, r in rows.items() if r}
        basis = "window"
        if not firsts.get(self.cpu) and final and all(statuses.values()):
            stand_ins = {name: loop_window(self.seg_dir(segment) / f"{name}.log", st.get("every"))
                         for name, st in statuses.items()}
            if stand_ins.get(self.cpu):
                firsts, basis = {n: w for n, w in stand_ins.items() if w}, "loop-time"
        if not firsts.get(self.cpu) or not all(statuses.values()):
            return False
        basis_peer, row = first_window_basis(firsts)
        if row is None:
            return False
        phases = [st.get("phases") for st in statuses.values()]
        chunk = self.resumed_first_chunk(previous, statuses)
        if not any(phases):
            if previous_exit_wall is not None:
                cost = min(st["wall"] for st in statuses.values()) - previous_exit_wall \
                    - first_chunk_cycles(row, chunk) * row["cycle_ms_mean"] / 1000.0
                self.transition_cost_s = max(cost, 0.0)
                self.note_startup(launch_key, self.transition_cost_s)
                self.say(f"transition cost {self.transition_cost_s:.2f} s (mpirun exit to first status; "
                         f"the drivers stamp no phases)")
            return True
        if any((ph or {}).get("t_first_exchange") is None for ph in phases):
            return False
        checkpoints = {name: read_json(self.seg_dir(previous) / f"{name}.checkpoint.json") or {}
                       for name in statuses}
        event = transition_event(segment, checkpoints, statuses, row, launch_path, chunk)
        if event is None:
            self.say(f"transition into segment {segment}: the checkpoints of seg{previous:02d} carry "
                     f"no stop stamps; not measured")
            return True
        event.update(first_chunk_basis=basis, first_chunk_peer=basis_peer, t_mpirun_exit=previous_exit_wall,
                     t_launch=self.t_launch)
        self.record(**event)
        # The largest cost per (node count, launch path); the value passed on is
        # the one of the path the run is on now, as the controller ranks events.
        key = (event["nodes"], launch_path)
        self.transition_costs[key] = max(self.transition_costs.get(key, 0.0), event["cost_s"])
        self.transition_cost_s, self.transition_cost_source = self.transition_costs[key], "measured"
        self.note_startup(launch_key or key, event["cost_s"])
        self.say(f"measured transition cost {event['cost_s']:.2f} s (stop to first exchange "
                 f"{event['stop_to_first_exchange_s']:.2f} s, less {event['first_chunk_compute_s']:.2f} s "
                 f"of {basis_peer}'s exchanges" + (", from the LAMMPS loop time" if basis == "loop-time" else "")
                 + f"; {event['nodes']} node(s), {launch_path} launch)")
        return True

    def note_startup(self, key, cost_s):
        """Keep the largest measured relaunch per launch key, the startup watchdog's basis."""
        if key is not None:
            self.startup_basis[key] = max(self.startup_basis.get(key, 0.0), cost_s)

    # -- verification --------------------------------------------------------------

    def verify_boundary(self, segment, expected_cycle):
        seg_dir = self.seg_dir(segment)
        checkpoints = {}
        for name in (self.cpu, self.acc):
            ck = read_json(seg_dir / f"{name}.checkpoint.json")
            if ck is None:
                raise SystemExit(f"segment {segment}: {name} left no checkpoint")
            if ck["cycle"] != expected_cycle:
                raise SystemExit(f"segment {segment}: {name} stopped at cycle {ck['cycle']}, expected {expected_cycle}")
            if not pathlib.Path(ck["restart"]).exists():
                raise SystemExit(f"segment {segment}: missing restart {ck['restart']}")
            m = ck.get("manifest") or {}
            if m and m.get("cycle") != m.get("last_exchange_cycle"):
                raise SystemExit(f"segment {segment}: {name} manifest cycle {m.get('cycle')} != last exchange")
            checkpoints[name] = ck
        a, b = (checkpoints[n].get("manifest") or {} for n in (self.cpu, self.acc))
        for key in ("cycle", "exchanges", "coupling_period", "shared_time"):
            if a and b and not manifest_values_agree(key, a, b):
                raise SystemExit(f"segment {segment}: manifests disagree on {key}: {a.get(key)} vs {b.get(key)}")
        for name in (self.cpu, self.acc):
            # the stop both fixes agreed on through the coupling (0: none), when the build records it
            agreed = (checkpoints[name].get("manifest") or {}).get("stop_agreed")
            if agreed is not None and agreed != expected_cycle:
                self.say(f"segment {segment}: {name} manifest records stop_agreed {agreed}, "
                         f"but the peers stopped at cycle {expected_cycle}")
        return checkpoints

    def check_peer_consistency(self, segment):
        """Both coupling fixes must describe the same shared cadence; checked at the first window.

        The manifests carry each peer's derived coupling period and shared
        time. A pair whose periods differ exchanges at mismatched physical
        intervals and could never pass a boundary, so the run is stopped as
        soon as both manifests exist instead of after a whole segment.
        """
        manifests = {name: read_json(self.seg_dir(segment) / f"{name}.manifest.json") for name in (self.cpu, self.acc)}
        if not all(manifests.values()):
            return False
        a, b = manifests[self.cpu], manifests[self.acc]
        if abs(a["coupling_period"] - b["coupling_period"]) > 1e-9 * max(1.0, abs(a["coupling_period"])):
            raise SystemExit(f"the two coupling fixes disagree on the shared coupling period: "
                             f"{self.cpu} {a['coupling_period']} vs {self.acc} {b['coupling_period']} "
                             f"(every*dt*tscale must match); fix the scripts' cadence or time scale")
        self.say(f"peers consistent: coupling period {a['coupling_period']}, cycle {a['cycle']} / {b['cycle']}")
        return True

    def verify_null_relaunch(self, previous, current):
        """The relaunched segment must start from the exact thermodynamic state the previous one left.

        Called once both drivers have written a status in `current`: a peer's first run chunk
        has then returned, and LAMMPS flushed the log that holds its first thermo row."""
        ok = True
        for name in (self.cpu, self.acc):
            ck = read_json(self.seg_dir(previous) / f"{name}.checkpoint.json") or {}
            before = thermo_rows(self.seg_dir(previous) / f"{name}.log", last=True)
            after = thermo_rows(self.seg_dir(current) / f"{name}.log")
            if not before or not after or "timestep" not in ck:
                self.say(f"null relaunch: no thermo rows to compare for {name}")
                ok = False
                continue
            step = int(ck["timestep"])
            if step not in before:
                self.say(f"null relaunch: {name} log before relaunch has no row at step {step}")
                ok = False
            elif step not in after:
                self.say(f"null relaunch: {name} log after relaunch has no row at step {step}")
                ok = False
            else:
                state, virial = compare_thermo(thermo_columns(self.seg_dir(previous) / f"{name}.log"),
                                               before[step], after[step])
                if state:
                    self.say(f"null relaunch: {name} state differs at step {step}: {'; '.join(state)}")
                    ok = False
                elif virial:
                    self.say(f"null relaunch: {name} state identical at step {step}; virial columns differ "
                             f"({'; '.join(virial)}), as expected when stochastic pair forces are redrawn")
                else:
                    self.say(f"null relaunch: {name} thermodynamic row at step {step} identical across the boundary")
        return ok

    def summarize(self, segment):
        """Where each peer's time went in the last segment, and the controller's last word."""
        for name, tail in self.tails_of(segment).items():
            if tail.cycle_sum <= 0:
                continue
            # the slowest rank's solver plus the slowest rank's MUI work, which may be two ranks: at most
            # the whole cycle (E4: the two GPU ranks of the bottleneck peer summed to 101%)
            busy = min(tail.busy_sum / tail.cycle_sum, 1.0)
            self.say(f"{name} ({self.ranks[name]} ranks): busy {100 * busy:.0f}% of the cycle, "
                     f"waiting {100 * (1 - busy):.0f}% for its peer")
        if self.last_decision:
            self.say(f"last decision: {self.last_decision.get('reason', '')}")

    def host_solver_times(self, segment):
        """{peer: host_solver(...)} for the segment record; logged when a peer spans several hosts."""
        by_peer = {name: tail.hosts.result() for name, tail in self.tails_of(segment).items()}
        by_peer = {name: hosts for name, hosts in by_peer.items() if hosts}
        for name, hosts in by_peer.items():
            if len(hosts) > 1:
                self.say(f"segment {segment} {name} solver time by host: " + "; ".join(
                    f"{h} {v['solver_ms_mean']:.2f} ms mean, {v['solver_ms_max']:.2f} ms max ({v['ranks']} ranks"
                    + (f"; Pair {v['pair_ms_mean']:.2f}, Comm {v['comm_ms_mean']:.2f} ms" if "pair_ms_mean" in v else "")
                    + ")" for h, v in hosts.items()))
        return by_peer

    def next_window(self, segment, next_count, planned):
        """(window for the next segment, basis) from the cycle time it is expected to run at (m4).

        After a change the controller's predicted cycle at the new count is
        used when that count was launched as decided; otherwise, or when
        there is no prediction, the latest measured window of the CPU peer.
        """
        if (planned and next_count != self.ranks[self.cpu] and planned.get("choice") == next_count
                and _number(planned.get("predicted_ms")) and planned["predicted_ms"] > 0):
            return derive_window(planned["predicted_ms"], WINDOW_TARGET_S), \
                f"{planned['predicted_ms']:.1f} ms per exchange predicted at {next_count} ranks"
        last = self.tails_of(segment)[self.cpu].last
        if last and _number(last.get("cycle_ms_mean")) and last["cycle_ms_mean"] > 0:
            return derive_window(last["cycle_ms_mean"], WINDOW_TARGET_S), \
                f"{last['cycle_ms_mean']:.1f} ms per exchange"
        return self.window, None

    # -- run state and continuation ----------------------------------------------------

    def save_state(self, state, reason=None):
        """Write run.json: identity, state (running, checkpointed, finished, failed, interrupted,
        invalid), the retained verified boundaries and what a continuation needs besides them."""
        self.run_state.update(version=STATE_VERSION, identity=self.identity, state=state, reason=reason,
                              verified=self.verified, null_relaunch=self.null_state,
                              checkpoint_s=self.checkpoint_s, updated=time.time(),
                              failed_counts={str(k): v for k, v in sorted(self.failed_counts.items())})
        if self.gpu_growth:
            self.run_state.setdefault("gpu_growth", {})["partner_at"] = {
                str(k): v for k, v in sorted((self.partner_at or {}).items())}
        try:
            write_json_atomic(self.state_path, self.run_state)
        except OSError as exc:
            self.say(f"run.json not written: {exc}")

    def placeable(self):
        """Malleable-peer ranks the slots held now place: the pool's held slots, else the derived ceiling
        (GPU-node growth: the GPUs held)."""
        if self.pool and self.gpu_growth:
            return max(1, self.pool.held_gpus())
        if self.pool:
            return max(1, self.pool.held_slots() - self.acc_ranks - self.ceiling_reserve)
        return self.max_ranks

    def load_continuation(self):
        """Resume the unfinished run of run.json from its newest verified checkpoint pair on disk.

        The next segment gets the next free index, resumes from that pair at
        the count its boundary launched (lowered to the best grid candidate
        this allocation places, the box being known from that segment's
        status) and with its window. A null relaunch that passed is not
        repeated. Measured transition costs and the slowest satellite
        acquisition are reloaded for the controller, not for the startup
        watchdog, since a new job starts cold. The peers'
        coupling cadences come from that segment's statuses (uncoupled
        chunks), and the counts whose first segment failed come back with
        the count that ran the pair (a failure right after the continuation
        returns there).
        """
        state = read_json(self.state_path) or {}
        if state.get("identity") != self.identity:
            raise SystemExit(f"{self.run_dir}: run.json belongs to other scripts or LAMMPS options; not continued")
        entry = latest_pair(state)
        if entry is None:
            raise SystemExit(f"{self.run_dir}: no verified checkpoint pair to continue from")
        self.run_state = dict(state, jobs=list(state.get("jobs") or []))
        self.verified = [e for e in state.get("verified") or [] if e["segment"] <= entry["segment"]]
        existing = [int(p.name[3:]) for p in self.run_dir.glob("seg*") if p.name[3:].isdigit()]
        self.first_segment = max(existing + [entry["segment"]]) + 1
        self.resume_from, self.resume_cycle = entry["segment"], int(entry["cycle"])
        self.window = int(entry.get("window") or self.window)
        self.checkpoint_s = state.get("checkpoint_s")
        self.resume_ranks = entry.get("ranks")
        self.failed_counts = {int(k): int(v) for k, v in (state.get("failed_counts") or {}).items()}
        if self.gpu_growth:
            # the CPU peer's count of each GPU count the run launched, so a count keeps its allocation
            self.partner_at = {int(k): int(v) for k, v in
                               ((state.get("gpu_growth") or {}).get("partner_at") or {}).items()}
        self.note_cadence(self.statuses(entry["segment"]))
        null = state.get("null_relaunch")
        if self.boundaries:
            self.null_state = "unused"
        elif null == "passed":
            self.null_state = "passed"
        elif null == "unchecked" and entry.get("null"):
            self.null_state, self.verify_null_from = "unchecked", entry["segment"]
        else:
            self.null_state = "pending"
        for rec in read_jsonl(self.run_dir / "segments.jsonl"):
            if rec.get("event") == "transition" and _number(rec.get("cost_s")):
                key = (rec.get("nodes"), rec.get("launch_path"))
                self.transition_costs[key] = max(self.transition_costs.get(key, 0.0), rec["cost_s"])
            elif rec.get("event") == "grow" and rec.get("gained_slots") and _number(rec.get("acquisition_s")):
                self.acquisition_s = max(self.acquisition_s or 0.0, rec["acquisition_s"])
        if self.transition_costs:
            self.transition_cost_s, self.transition_cost_source = max(self.transition_costs.values()), "measured"
        wanted = int(entry.get("next_ranks") or self.ranks[self.cpu])
        self.start_checked = True             # the run chose this count; no start snap
        self.observe_geometry(entry["segment"],
                              {self.cpu: read_json(self.seg_dir(entry["segment"]) / f"{self.cpu}.status.json")})
        if self.gpu_growth and self.partner_auto:
            self.observe_partner_geometry(
                {self.acc: read_json(self.seg_dir(entry["segment"]) / f"{self.acc}.status.json")})
        count, limit = wanted, self.placeable()
        if count > limit and (self.pool or self.batch):
            count = self.best_at_or_below(limit, floor=1)
        if self.explicit_start and self.peers[0]["ranks"] != count:
            self.say(f"continuation: -np {self.peers[0]['ranks']} on the command line is ignored; the run "
                     f"continues at its own count")
        self.explicit_start = True
        self.ranks[self.cpu] = count
        self.say(f"continuing the run in {self.run_dir} from seg{entry['segment']:02d} (cycle {self.resume_cycle}): "
                 f"{self.cpu} ranks {count}"
                 + (f" (the run was at {wanted}; this allocation places {limit})" if count != wanted else "")
                 + f", window {self.window}, next segment {self.first_segment}; null relaunch {self.null_state}")
        self.record(event="continuation", from_segment=entry["segment"], cycle=self.resume_cycle,
                    segment=self.first_segment, ranks=count, wanted=wanted,
                    job=os.environ.get("SLURM_JOB_ID") or os.environ.get("PBS_JOBID"))

    def unlock(self):
        if self.lock is not None:
            os.close(self.lock)
            self.lock = None

    def add_verified(self, segment, cycle, checkpoints, next_ranks, null):
        """Keep a verified boundary for continuation and retries; delete older restart pairs.

        Only the restarts of the last RETAINED_BOUNDARIES verified boundaries
        stay on disk (checkpoint records, logs and telemetry are kept); the
        boundary just verified is always among them.
        """
        self.verified.append(dict(segment=segment, cycle=cycle, ranks=self.ranks[self.cpu], next_ranks=next_ranks,
                                  window=self.window, null=bool(null), t_verified=time.time(),
                                  checkpoints={name: str(self.seg_dir(segment) / f"{name}.checkpoint.json")
                                               for name in checkpoints}))
        removed = []
        while len(self.verified) > RETAINED_BOUNDARIES:
            old = self.verified.pop(0)
            for path in old["checkpoints"].values():
                for f in restart_files((read_json(path) or {}).get("restart")):
                    if self.run_dir in f.resolve().parents:
                        f.unlink()
            removed.append(old["segment"])
        if removed:
            kept = [e["segment"] for e in self.verified]
            self.record(event="restarts_removed", segments=removed, kept=kept)
            self.say(f"restarts of seg{', seg'.join(f'{s:02d}' for s in removed)} removed; kept those of "
                     f"seg{', seg'.join(f'{s:02d}' for s in kept)}")

    # -- time limits ----------------------------------------------------------------------

    def announce_job_end(self):
        if not self.job_end:
            return
        end = self.job_end.end()
        if end is None:
            self.say(f"job end: none known ({self.job_end.source or 'squeue did not answer'}); "
                     f"no final boundary is planned")
        else:
            self.say(f"job end: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(end))}, in "
                     f"{(end - time.time()) / 60:.0f} min ({self.job_end.source}); the run checkpoints at "
                     f"least {self.reserve_s():.0f} s before it")

    def checkpoint_estimate(self):
        return self.checkpoint_s if self.checkpoint_s is not None else CHECKPOINT_PRIOR_S

    def note_checkpoint_time(self, checkpoints):
        """Keep the slowest checkpoint measured: stop reached to process exit, over the peers."""
        for ck in checkpoints.values():
            start = ck.get("t_stop_reached")
            end = ck.get("t_exit") if _number(ck.get("t_exit")) else ck.get("t_restart_written")
            if _number(start) and _number(end) and end >= start:
                self.checkpoint_s = max(self.checkpoint_s or 0.0, end - start)

    def reserve_s(self):
        """Wall time kept before the job's end once the final stop is reached: RESERVE_FACTOR
        checkpoints, at least the watchdog's floor."""
        return max(WATCHDOG_MIN_S, RESERVE_FACTOR * self.checkpoint_estimate())

    def deadline_cycle(self, statuses, cycle_s, end=None):
        """The last coupling cycle a stop may lie at for its checkpoint to end within the reserve.

        Extrapolated from the latest status (its cycle at its wall time) at
        cycle_s; None without an end (the job's, unless one is given), a
        cycle time or a coupled status.
        """
        if end is None:
            end = self.job_end.end() if self.job_end else None
        coupled = [st for st in statuses.values() if st and st.get("cycle") is not None]
        if end is None or not cycle_s or cycle_s <= 0 or not coupled:
            return None
        latest = max(coupled, key=lambda st: st["cycle"])
        wall = latest["wall"] if _number(latest.get("wall")) else time.time()
        return latest["cycle"] + math.floor((end - self.reserve_s() - wall) / cycle_s)

    def horizon(self, statuses, cycle_s):
        """Exchanges a change can still pay over: those left in the run in progress, cut at the deadline."""
        left = self.remaining_cycles(statuses)
        limit, cycle = self.deadline_cycle(statuses, cycle_s), self.current_cycle(statuses)
        if limit is None or cycle is None:
            return left
        return max(0, min(left, limit - cycle))

    def final_stop_due(self, statuses, cycle_s, end=None):
        """True when the final boundary before the job's end (or the end given) must be placed now.

        Due when the run in progress would still be running at the deadline
        cycle and one more poll could push the earliest safe stop past it (a
        status lags up to one window, a poll adds POLL_S).
        """
        limit, cycle = self.deadline_cycle(statuses, cycle_s, end), self.current_cycle(statuses)
        if limit is None or cycle is None or cycle + self.remaining_cycles(statuses) <= limit:
            return False
        earliest = cycle + 2 * self.window + 1
        return limit - earliest <= self.window + math.ceil(POLL_S / cycle_s) + 1

    def place_final_stop(self, segment, deadline, end=None):
        """(stop or None, detail): write the stop of a boundary no relaunch follows.

        With `deadline` (the job's end, or `end`, a satellite's) the stop is
        the deadline cycle, or the earliest safe cycle (plan_stop) when that
        lies past it; otherwise (a signal) the earliest safe cycle. None when
        the run in progress ends before the earliest safe cycle.
        """
        t_fresh = time.time()
        fresh = self.statuses(segment)
        cycle = self.current_cycle(fresh)
        if cycle is None:
            return None, "no peer status"
        cycle_s = latest_cycle_s(self.edge_rows(segment))
        left = self.remaining_cycles(fresh)
        earliest, margin, why = plan_stop(cycle, self.window, time.time() - t_fresh, cycle_s, horizon=left)
        if earliest is None:
            return None, why
        stop, detail = earliest, f"earliest safe cycle from cycle {cycle}"
        if deadline:
            limit = self.deadline_cycle(fresh, cycle_s, end)
            if limit is not None and limit >= earliest:
                stop, detail = (min(limit, cycle + left), f"deadline cycle, {self.reserve_s():.0f} s before the "
                                f"{'job' if end is None else 'satellite'}'s end")
            elif limit is not None:
                detail += f", {earliest - limit} cycles past the deadline cycle {limit}"
        write_control(self.run_dir, stop)
        return stop, detail

    def satellite_deadline(self):
        """(end, [jobs]) of the satellites the segment runs over that end before the job's, else (None, []).

        A satellite asks for the parent's time left, rounded up to whole
        minutes, with a floor (satellite_need_s), and the backfill scheduler
        may start it with a limit down to that floor. One that ends before
        the job does is left at a boundary whose checkpoint completes inside
        the reserve before its end, with those ending within one reserve
        after it; a boundary with no room for a relaunch after it is the
        final one (no_room_for_relaunch).
        """
        if not self.pool or not callable(getattr(self.pool, "ending", None)):
            return None, []
        job_end = self.job_end.end() if self.job_end else None
        # one the running segment was not launched over needs no boundary (leave_expiring drops it
        # before the next launch)
        ending = [item for item in self.pool.ending(float("inf") if job_end is None else job_end)
                  if item[0] in self.launched_on]
        if not ending:
            return None, []
        end = ending[0][1]
        return end, [job for job, when, _ in ending if when <= end + self.reserve_s()]

    def expiry_due(self, statuses):
        """True when the boundary before a satellite's end (satellite_deadline) must be placed now."""
        end = self.satellite_deadline()[0]
        return end is not None and self.final_stop_due(statuses, self.cycle_s, end=end)

    def count_without(self, n, jobs):
        """The best candidate at or below n that the slots held place once the satellites `jobs` are gone
        (GPU-node growth: the GPUs held)."""
        if self.gpu_growth:
            gone = sum(self.pool.satellite_gpus(s) for s in self.pool.satellites if s["job"] in set(jobs))
            return min(n, self.best_at_or_below(max(self.pool.held_gpus() - gone, 1), floor=1))
        gone = sum(slots for job, _, slots in self.pool.ending(float("inf")) if job in set(jobs))
        limit = self.pool.held_slots() - gone - self.acc_ranks - self.ceiling_reserve
        return min(n, self.best_at_or_below(max(limit, 1), floor=1))

    def expiry_count(self, segment, statuses, jobs):
        """The count the run continues at once the satellites `jobs` are gone, recorded as a forced release.

        The best candidate the remaining slots place, never above the count
        running. The controller takes it as a forced release (the count left
        cannot be launched): neither verified nor reverted, and it may grow
        again through a new satellite.
        """
        n = self.ranks[self.cpu]
        count = self.count_without(n, jobs)
        if count != n:
            reason = (f"satellite {', '.join(jobs)} ends before the run: its slots go at this boundary, "
                      f"releasing {n} -> {count}")
            self.record_manager_change(segment, n, count, reason, self.fresh_decision(segment) or {},
                                       self.horizon(statuses, self.cycle_s), kind="forced")
        return count

    def leave_expiring(self, segment):
        """Before a launch: drop the satellites that end before the segment could reach a stop of its own.

        The expiry boundary (owed_stop) is placed from the poll loop, which
        neither a decided stop already written nor a retry consults: a
        relaunch is not put onto a satellite that ends within the transition
        (measured, else the checkpoint prior), two windows and two cycles and
        the reserve. The count is lowered as at an expiry boundary (count_without)
        and recorded as a forced release of the boundary into this segment;
        returns the lowered count, None when the count stays.
        """
        if not self.pool or not callable(getattr(self.pool, "ending", None)):
            return None
        lead = ((self.transition_cost_s or CHECKPOINT_PRIOR_S) + (2 * self.window + 2) * (self.cycle_s or 0.0)
                + self.reserve_s())
        jobs = [job for job, _, _ in self.pool.ending(time.time() + lead)]
        if not jobs:
            return None
        n = self.ranks[self.cpu]
        count = self.count_without(n, jobs)
        self.say(f"segment {segment}: satellite {', '.join(jobs)} ends within {lead:.0f} s, before this segment "
                 f"could reach a stop; it is left now and the segment runs {count} {self.cpu} ranks")
        if count != n and segment > 0:
            left = self.horizon(self.statuses(segment - 1), self.cycle_s) if self.cycle_s else 0
            # no operating point: segment-1 ran another count than n, the one its boundary chose
            self.record_manager_change(segment - 1, n, count,
                                       f"satellite {', '.join(jobs)} ends before the next segment could reach a "
                                       f"stop: releasing {n} -> {count} at the launch", {}, left or 0,
                                       kind="forced")
        self.pool.drop(jobs)
        self.ranks[self.cpu] = count
        return count if count != n else None

    def growth_deadline(self):
        """When a blocking satellite acquisition must hand the poll loop back, as wall time; None without an end.

        The job's final boundary and a satellite's expiry boundary are placed
        from the poll loop (owed_stop, final_stop_due: a lead of three windows
        and two cycles and a poll), and a signal is acted on there: the wait
        for a satellite ends before either end, less that lead, the reserve
        and a first ssh check.
        The run goes on during the wait, so the wait itself costs no wall time
        only while none of these can fall due in it.
        """
        ends = [end for end in ((self.job_end.end() if self.job_end else None), self.satellite_deadline()[0])
                if end is not None]
        if not ends:
            return None
        return (min(ends) - self.reserve_s() - (3 * self.window + 2) * (self.cycle_s or 0.0) - POLL_S
                - elastic.SSH_CHECK_S)

    def no_room_for_relaunch(self):
        """Why no segment should follow a boundary before the job's end, or None.

        A relaunch needs its transition (measured, else the prior), a stop
        lead of two windows and the reserve before the job's end.
        """
        end = self.job_end.end() if self.job_end else None
        if end is None:
            return None
        measured = self.transition_cost_source == "measured" and self.transition_cost_s is not None
        cost = self.transition_cost_s if measured else CHECKPOINT_PRIOR_S
        lead = (2 * self.window + 2) * (self.cycle_s or 0.0)
        left = end - time.time()
        if left >= cost + lead + self.reserve_s():
            return None
        return (f"{left:.0f} s left before the job's end, less than a relaunch ({cost:.1f} s), a stop lead "
                f"({lead:.1f} s) and the reserve ({self.reserve_s():.0f} s)")

    def safety_interval(self):
        """Wall time between safety boundaries: the measured transition cost at SAFETY_OVERHEAD of wall
        time, at least SAFETY_MIN_S. Up to a relaunch of SAFETY_OVERHEAD x SAFETY_MAX_S (36 s) that is at
        most SAFETY_MAX_S; a costlier relaunch stretches it, so the overhead bound holds and the work
        exposed to a failure grows instead. Until a relaunch is measured, the prior's interval capped at
        SAFETY_MAX_S (a prior is an upper bound, not a reason to expose more work). The developer
        option --safety-interval (safety_s) replaces it in mechanism tests."""
        if self.safety_s is not None:
            return self.safety_s
        measured = self.transition_cost_source == "measured" and self.transition_cost_s is not None
        if not measured:
            return min(SAFETY_MAX_S, max(SAFETY_MIN_S, CHECKPOINT_PRIOR_S / SAFETY_OVERHEAD))
        return max(SAFETY_MIN_S, self.transition_cost_s / SAFETY_OVERHEAD)

    def verifying(self):
        """True while the controller's latest record carries a change it has not verified yet."""
        record = (self.last_decision or {}).get("record") or {}
        return bool(record.get("pending_verification"))

    def safety_due(self, statuses=None):
        """True when the count has held for safety_interval() and neither the run's end, the job's
        final boundary nor the controller's verification of the last change comes first within the
        exposure bound (SAFETY_MAX_S, or the interval when that is longer; the developer override
        --safety-interval, safety_s, for the run's end and the job's end). The run's end is its
        horizon (the exchanges left, cut at the job's deadline) at the latest cycle time, known
        once statuses are passed: when the work since the last boundary plus the work left stays
        within the bound, a failure cannot lose more than the bound, so the relaunch would only
        cost wall time. A same-count relaunch would cut the segment the verification compares
        against the count left, so it waits for the verification while the derived bound allows,
        under the override too: a test interval shorter than a verification's windows would
        otherwise cut and carry it at every boundary."""
        held = time.time() - self.last_boundary_wall
        interval = self.safety_interval()
        if held < interval:
            return False
        # the developer override of the interval (safety_s) is the exposure bound of the run's
        # and the job's end too; a verification waits up to the derived bound either way
        bound = interval if self.safety_s is not None else max(SAFETY_MAX_S, interval)
        if self.verifying() and held < max(SAFETY_MAX_S, interval):
            return False
        if statuses and self.cycle_s:
            left = self.horizon(statuses, self.cycle_s)
            if left is not None and held + left * self.cycle_s <= bound:
                return False
        end = self.job_end.end() if self.job_end else None
        return end is None or held + (end - self.reserve_s() - time.time()) > bound

    def owed_stop(self, segment, statuses, t_read, fixed):
        """(stop, kind) for a boundary the run is owed now, with its stop written; else None.

        'final' (no relaunch follows) after SIGTERM or SIGUSR1, or when the
        job's end comes within reach (final_stop_due); 'expiry' when a
        satellite's time limit does (satellite_deadline: the run continues
        without it, self.expiring); 'safety' (at the count
        held unless the start snap or the probe rides on it; the normal
        verified path) once a closed-loop run has held its count
        for safety_interval() and the run's end is not within the exposure
        bound (safety_due).
        """
        if self.signal_name:
            reason = f"{self.signal_name} received"
            stop, detail = self.place_final_stop(segment, deadline=False)
        elif self.final_stop_due(statuses, self.cycle_s):
            reason = "job time limit"
            stop, detail = self.place_final_stop(segment, deadline=True)
        elif self.expiry_due(statuses):
            end, jobs = self.satellite_deadline()
            stop, detail = self.place_final_stop(segment, deadline=True, end=end)
            if stop is None:
                return None
            self.expiring = jobs
            self.say(f"satellite boundary: satellite {', '.join(jobs)} ends at "
                     f"{time.strftime('%H:%M:%S', time.localtime(end))}, before the run; stop at cycle {stop} "
                     f"({detail}); the run continues without it")
            return stop, "expiry"
        elif not fixed and self.safety_due(statuses):
            stop, detail = self.fresh_stop(segment, t_read)
            if stop is None:
                return None
            write_control(self.run_dir, stop)
            self.say(f"safety boundary: the count held {duration_text(time.time() - self.last_boundary_wall)} "
                     f"(interval {duration_text(self.safety_interval())}); stop at cycle {stop} ({detail})")
            return stop, "safety"
        else:
            return None
        if stop is None:
            return None
        self.final_reason = reason
        self.say(f"final boundary ({reason}): stop at cycle {stop} ({detail}); no relaunch follows")
        return stop, "final"

    # -- failures -------------------------------------------------------------------------

    def window_total(self):
        """Windows either peer wrote in the segment tailed (progress, not alignment)."""
        return sum(tail.count for tail in self.tails.values())

    @staticmethod
    def at_stop(statuses, stop_at):
        """True when the peers are at the stop (writing the checkpoint) or past the script's end."""
        for st in statuses.values():
            if not st:
                continue
            if st.get("finished") or st.get("checkpoint"):
                return True
            if stop_at is not None and st.get("cycle") is not None and st["cycle"] >= stop_at:
                return True
        return False

    @staticmethod
    def outside_coupled_run(statuses):
        """True when a driver is not inside a coupled run: its status comes from an uncoupled chunk
        (no coupling cadence, as after an `unfix` of the coupling fix) or its run command is done."""
        for st in statuses.values():
            if not st:
                continue
            if not st.get("every"):
                return True
            total, done = st.get("run_total_steps"), st.get("run_done_steps")
            if total and done is not None and done >= total:
                return True
        return False

    def watchdog_timeout(self, progress, statuses, stop_at, resumed, launch_key=None, chunked=False):
        """Seconds of silence after which a segment is taken as hung; None while the watchdog is off.

        Inside a coupled run: max(WATCHDOG_MIN_S, WATCHDOG_WINDOWS windows).
        At the stop or past the script's end: RESERVE_FACTOR checkpoints when
        that is longer. Outside a coupled run (between run commands, or in an
        uncoupled run after coupling) the next status comes after commands of
        unknown length; with `chunked` (every driver writes a status per
        uncoupled chunk of one window, uncoupled_chunk) the checkpoint-sized
        allowance holds there too, without it the watchdog is off. Before the
        segment's first coupled status only a relaunch is timed
        (startup_timeout); the first segment (and its uncoupled
        equilibration) is not.
        """
        window_s = self.window * self.cycle_s if self.cycle_s else 0.0
        timeout = max(WATCHDOG_MIN_S, WATCHDOG_WINDOWS * window_s)
        output = max(timeout, RESERVE_FACTOR * self.checkpoint_estimate())
        if not progress.coupled:
            return self.startup_timeout(timeout, launch_key) if resumed else None
        if self.at_stop(statuses, stop_at):
            return output
        if self.outside_coupled_run(statuses):
            return output if chunked else None
        return timeout

    def startup_timeout(self, timeout, key):
        """Silence allowed to a relaunch before its first coupled status; None while untimed.

        RESERVE_FACTOR times the largest startup measured for the same launch
        key (launch path and nodes filled). A key not yet measured, such as
        the first launch onto a satellite, is allowed the replay measured on
        another key plus CHECKPOINT_PRIOR_S for its unmeasured part (ssh
        startup, cold imports on a new node), RESERVE_FACTOR times over.
        Before any relaunch is measured (a fixed schedule has no null
        relaunch) a launch over satellites, the path most likely to stall, is
        allowed the same with the start of this manager's first segment in
        place of the replay; any other relaunch is then not timed.
        """
        if key in self.startup_basis:
            return max(timeout, RESERVE_FACTOR * self.startup_basis[key])
        if self.startup_basis:
            return max(timeout, RESERVE_FACTOR * (max(self.startup_basis.values()) + CHECKPOINT_PRIOR_S))
        if self.first_start_s is not None and key is not None and key[0] == SATELLITE_PATH:
            return max(timeout, RESERVE_FACTOR * (self.first_start_s + CHECKPOINT_PRIOR_S))
        return None

    @staticmethod
    def halt(proc, exited):
        """Terminate a hung segment's mpirun, and kill it if it has not exited KILL_WAIT_S later."""
        for action in (proc.terminate, proc.kill):
            try:
                action()
            except OSError:
                pass
            if exited.wait(KILL_WAIT_S):
                return

    def retry_segment(self, segment, resume_from, reason, launch_opts, hung=False, coupled=True):
        """Prepare the one relaunch a boundary allows after a failed segment; SystemExit otherwise.

        The relaunch resumes from the same verified checkpoint pair (or the
        start of the run). Its count:

        - The first segment after a count change fails at the new count, the
          count left ran up to that pair: the retry returns to it, and run.json
          stores it for a continuation. The failed count is banned in the
          controller when the failure came before the segment's first
          coupled window (a decomposition, memory or launch fault) or is that
          count's second (ban_count), unless a host took the blame or the
          launch path is the suspect: the manager ended a hang of a launch
          over satellites, or such a launch failed before its first coupled
          window, naming no host, while none had reached one (below).
        - Otherwise the same count.

        On a launch over satellites whose mpirun failed, the satellite hosts
        its log names are blacklisted; when it names none, or when the
        manager itself terminated the segment as hung (mpirun then names the
        nodes of the ranks the manager's signal ended), every satellite is
        released without blame and the retry runs on the job's own nodes.
        The launch path itself (remote daemons, their libraries, the network
        between the nodes) is the suspect, and growth is disabled for the
        run with nothing banned, so the same broken path is not tried at
        every decision, when such a launch failed before its first coupled
        window naming no host while no launch over satellites had reached
        one in the run, or at the second strike: a launch over satellites
        that stalled or failed naming a host before its first coupled
        window, whether or not an earlier launch had reached one (the first
        such host is only blacklisted; without the strike, growth would try
        a node class whose launches fail at start-up node after node). When
        a launch over satellites has reached a coupled window in the run and
        the second strike names a host, the satellites held stay (they ran)
        and only growth stops. The count is then lowered to the best
        candidate the slots held place.
        A failure after SIGTERM or SIGUSR1, or one too close to the job's end
        for a relaunch (no_room_for_relaunch), is not retried. The controller
        is told of a retry (forget_segment), so it matches no window of the
        failed segment across the failure.
        """
        origin = "the start of the run" if resume_from is None else f"the checkpoint pair of seg{resume_from:02d}"
        if self.signal_name:
            raise SystemExit(f"segment {segment} ended after {self.signal_name} ({reason}); not relaunched; "
                             f"a new start of the same command continues from {origin}")
        key = -1 if resume_from is None else resume_from
        if key in self.retried:
            raise SystemExit(f"segment {segment} failed ({reason}) and the one relaunch from {origin} was "
                             f"already used; the run stops; a new start of the same command continues from there")
        late = self.no_room_for_relaunch()
        if late:
            raise SystemExit(f"segment {segment} failed ({reason}); not relaunched: {late}; a new start of the "
                             f"same command continues from {origin}")
        self.retried.add(key)
        failed = self.ranks[self.cpu]
        dropped, notes, blamed, named = [], [], False, []
        unproven = not coupled and not self.satellite_path_worked
        if launch_opts and self.pool:
            hosts = self.pool.satellite_hosts()
            if not hung:
                try:
                    text = (self.seg_dir(segment) / "coupling.log").read_text(errors="replace")
                except OSError:
                    text = ""
                named = failing_hosts(text, hosts)
            if not coupled and (hung or named):
                self.path_strikes += 1
            if named:
                for host in named:
                    self.pool.blacklist(host)
                # a blacklisted host's satellite is cancelled with every host it held
                held_now = set(self.pool.satellite_hosts())
                dropped, blamed = [h for h in hosts if h not in held_now], True
                notes.append(f"blacklisted {', '.join(named)}" + (
                    f" (its satellite also held {', '.join(h for h in dropped if h not in named)})"
                    if any(h not in named for h in dropped) else ""))
            else:
                self.pool.release(keep=0)
                dropped = hosts
                notes.append("terminated as hung, so no host is blamed; the retry runs on the job's own nodes"
                             if hung else "the log names no host; the retry runs on the job's own nodes")
            if (unproven and not named) or self.path_strikes >= 2:
                self.pool.active = False
                if named and self.satellite_path_worked:
                    # the path has worked: the satellites that ran keep running, nothing more is added
                    notes.append(f"{self.path_strikes} launches over satellites stalled or failed before their "
                                 f"first coupled window, so growth beyond the slots held is disabled")
                else:
                    self.pool.release(keep=0)
                    dropped = hosts
                    notes.append(("no launch over satellites has reached a coupled window in this run"
                                  if unproven and not named else
                                  f"{self.path_strikes} launches over satellites stalled or failed before their "
                                  f"first coupled window") + ", so the launch path is the suspect and growth beyond "
                                 "this job is disabled")
        count = failed
        previous = self.resume_ranks
        if self.forced_launch:
            # the count launched was lowered by a satellite's end, not chosen: the count before it
            # cannot be placed again, and the failure is no sign against this count
            notes.append(f"{failed} ranks were forced by a satellite's end, so the retry keeps them")
        elif resume_from is not None and previous is not None and previous != failed:
            count = previous
            self.failed_counts[failed] = self.failed_counts.get(failed, 0) + 1
            notes.append(f"the first segment at {failed} ranks failed; back to the {previous} that ran up to "
                         f"seg{resume_from:02d}'s pair")
            # a hang on a launch over satellites, or a failure of a launch path that has never
            # worked, points at the path, not at the count
            path_suspect = bool(launch_opts and self.pool and not named and (hung or unproven))
            if not blamed and not path_suspect and (not coupled or self.failed_counts[failed] >= 2):
                notes.append(self.ban_count(segment, failed, previous))
        if count > self.placeable() and (self.pool or self.batch):
            count = self.best_at_or_below(self.placeable(), floor=1)
            notes.append(f"the slots still held place {count}")
        self.ranks[self.cpu] = count
        if count != failed:
            for entry in self.verified:
                if entry["segment"] == resume_from:
                    entry["next_ranks"] = count
                    entry["failed_ranks"] = sorted(set(entry.get("failed_ranks") or []) | {failed})
            self.save_state("running", reason=f"retrying segment {segment} at {count} ranks")
        forget = getattr(self.decider, "forget_segment", None)
        if callable(forget):
            # the retry re-runs the failed segment's cycles: nothing is matched across the failure
            forget(self.seg_dir(segment))
        self.forced_launch = False
        self.record(event="retry", failed_segment=segment, segment=segment + 1, resume_from=resume_from,
                    reason=reason, ranks=count, failed_ranks=failed, dropped_hosts=dropped, blamed_hosts=named,
                    hung=bool(hung))
        self.say(f"segment {segment} failed ({reason}); relaunching once from {origin} as segment {segment + 1} "
                 f"with {self.cpu} ranks {count}" + "".join(f"; {note}" for note in notes if note))

    def complete_despite_exit(self, segment, stop_at, finished, code, hung):
        """What a failed segment finished before mpirun failed or hung at teardown, or None.

        The checkpoints of the stop both peers reached (verify_boundary
        passes) when there is a stop; {} when both drivers finished the
        scripts. Non-zero exits at teardown (UCX or Open MPI warnings, a
        Kokkos or CUDA finalize) and a hang in MPI_Finalize are common, and
        the result is complete by then, so it is kept and the exit logged.
        """
        how = "hung at teardown" if hung else f"exited with code {code}"
        if finished:
            self.say(f"segment {segment}: mpirun {how} after both drivers finished the scripts; "
                     f"the run is complete")
            return {}
        if stop_at is None:
            return None
        for name in (self.cpu, self.acc):
            ck = read_json(self.seg_dir(segment) / f"{name}.checkpoint.json")
            if not ck or ck.get("cycle") != stop_at:
                return None
        try:
            checkpoints = self.verify_boundary(segment, stop_at)
        except SystemExit as exc:
            self.say(f"segment {segment}: mpirun {how}; its checkpoints at cycle {stop_at} do not verify "
                     f"({exc.code})")
            return None
        self.say(f"segment {segment}: mpirun {how} after both peers checkpointed at the stop at cycle "
                 f"{stop_at}; the verified pair is kept")
        self.record(event="teardown_failure", segment=segment, cycle=stop_at, exit_code=code,
                    hung=bool(hung))
        return checkpoints

    def ban_count(self, segment, failed, fallback):
        """Tell the controller that `failed` ranks failed: Controller.reject bans the count exactly.

        A fixed schedule has no controller. A controller without reject(), or
        one that fails, only costs the ban (logged), never the run.
        """
        if self.boundaries:
            return ""
        try:
            reject = getattr(self.controller(), "reject", None)
            if reject is None:
                return f"{failed} ranks not banned (the controller has no reject)"
            reject(self.seg_dir(segment), fallback, failed, segment_index=segment,
                   held_ceiling=self.held_ceiling())
        except Exception as exc:   # noqa: BLE001 - see the docstring
            return f"{failed} ranks not banned ({type(exc).__name__}: {str(exc)[-200:]})"
        return f"{failed} ranks banned in the controller"

    def install_signal_handlers(self):
        """SIGTERM and SIGUSR1 ask for a prompt final checkpoint; returns the handlers to restore."""
        if threading.current_thread() is not threading.main_thread():
            return {}
        previous = {}
        for sig in (signal.SIGTERM, signal.SIGUSR1):
            try:
                previous[sig] = signal.signal(sig, self.on_signal)
            except (OSError, ValueError):
                pass
        return previous

    def on_signal(self, signum, frame):
        if self.signal_name is None:
            self.signal_name = signal.Signals(signum).name

    # -- main loop -----------------------------------------------------------------

    def run(self):
        """Run the segments; run.json records how the run ended (see save_state)."""
        handlers = self.install_signal_handlers()
        if self.manager_cpus:
            self.pinned_from = allocation.pin_thread(self.manager_cpus)
            if self.pinned_from is None:
                self.say(f"manager: could not pin to CPU {','.join(map(str, self.manager_cpus))}; running unbound")
        try:
            return self._run()
        except SystemExit as exc:
            self.save_state(self.failure_state or ("interrupted" if self.signal_name else "failed"),
                            reason=str(exc.code))
            raise
        except KeyboardInterrupt:
            self.save_state("interrupted", reason="KeyboardInterrupt")
            raise
        except Exception as exc:
            self.save_state("failed", reason=f"{type(exc).__name__}: {exc}")
            raise
        finally:
            for sig, handler in handlers.items():
                signal.signal(sig, handler)
            if self.pinned_from is not None:
                allocation.pin_thread(self.pinned_from)
                self.pinned_from = None
            if self.pool:
                self.pool.close()
            self.unlock()

    def _run(self):
        fixed = bool(self.boundaries)
        queue = list(self.boundaries)     # scheduled stops not yet reached
        fixed_changes = self.ranks_at
        control = self.run_dir / "control.json"

        segment = self.first_segment      # a continuation starts at a verified checkpoint pair
        resume_from = self.resume_from
        resume_cycle = self.resume_cycle  # coupling cycle the segment resumes at
        null_pending = self.null_state == "pending"
        verify_null_from = self.verify_null_from   # previous segment index whose boundary state must match
        previous_exit_wall = None         # mpirun exit of the previous segment
        unmeasured = resume_from is not None       # a continuation's first boundary spans two jobs
        signal_noted = False
        self.announce_job_end()
        self.save_state("running")
        self.last_boundary_wall = time.time()
        while True:
            # before anything reads the count (a retry's relaunch included): a satellite that ends before
            # this segment could reach a stop is left now, and the count lowered (leave_expiring)
            lowered = self.leave_expiring(segment)
            if lowered is not None:
                self.forced_launch = True
                for entry in self.verified:
                    if entry["segment"] == resume_from:
                        entry["next_ranks"] = lowered
            if self.gpu_growth:
                # the CPU peer runs on the cores of the nodes this GPU count runs on, or keeps its count
                # when the decision has the GPU peer still the slower (partner_count, partner_kept)
                self.ranks[self.acc] = self.acc_ranks = self.partner_count(self.ranks[self.cpu])
                self.partner_keep = None
            stop_at = None
            next_ranks = dict(self.ranks)
            is_null = safety = False
            pending_grow = None       # scheduled count whose slots this segment acquires
            planned = None            # the decision that placed this segment's stop
            self.notices = set()
            self.expiring = None
            if control.exists():
                control.unlink()
            if fixed:
                while queue and queue[0] <= resume_cycle:
                    # after a declined, re-issued stop moved a boundary past the next one, or a
                    # continuation resumed past it
                    self.say(f"schedule: boundary {queue[0]} lies at or before the resume cycle "
                             f"{resume_cycle}; skipped")
                    queue.pop(0)
                if queue:
                    stop_at = queue[0]
                    write_control(self.run_dir, stop_at)
                    if stop_at in fixed_changes:
                        next_ranks[self.cpu], pending_grow = self.plan_fixed_count(stop_at, fixed_changes[stop_at])
            scheduled_stop = stop_at

            if resume_from is not None and not fixed:
                self.carry_verification(segment)
            if self.gpu_growth:
                # every rank's host: one GPU rank per GPU of each node in use, the CPU ranks on the rest
                self.launch_placement = self.placement()
                launch_opts, env = (self.pool.launch(self.run_dir, segment, reserve=self.ceiling_reserve,
                                                     placement=self.launch_placement)
                                    if self.pool else ([], None))
            else:
                launch_opts, env = (self.pool.launch(self.run_dir, segment, reserve=self.ceiling_reserve)
                                    if self.pool else ([], None))
            self.previous_launched_on, self.blamed, self.blamed_hosts, self.replacing = self.launched_on, {}, [], False
            self.blame = None
            self.launched_on = {sat["job"] for sat in self.pool.satellites} if launch_opts and self.pool else set()
            launch_path = self.launch_path(launch_opts)
            launch_key = self.launch_key(launch_opts)
            chunked = self.chunked()
            cmd = self.command(segment, resume_from, launch_opts)
            self.say(f"segment {segment}: {self.cpu} ranks {self.ranks[self.cpu]}, window {self.window}"
                     + (f", resume from seg{resume_from:02d}" if resume_from is not None else "")
                     + (f"; {self.acc} ranks {self.ranks[self.acc]}, "
                        f"{len(set(self.launch_placement or [])) or 1} node(s)" if self.gpu_growth else ""))
            self.log.write("  " + " ".join(cmd) + "\n")
            # a retry's or a continuation's first boundary is not a transition to measure
            transition_measured = resume_from is None or unmeasured
            unmeasured = False
            null_checked = verify_null_from is None
            consistent = resume_from is not None     # checked on a start from the scripts' top
            consult_at, interval = FIRST_CONSULT_WINDOW, 1
            progress = Progress(time.time())
            hung = None               # (silence, limit, cycle) when the watchdog ended the segment
            with open(self.seg_dir(segment) / "coupling.log", "w") as out:
                start = self.t_launch = time.time()
                proc = self.start_mpirun(cmd, env, out)
                exited, exit_info = wait_in_thread(proc)
                while not exited.wait(POLL_S):
                    # windows before statuses: the fix flushes a window inside the chunk's
                    # last exchange, before the driver writes its status
                    windows = self.windows(segment)
                    statuses = self.statuses(segment)
                    t_read = time.time()
                    self.cycle_s = latest_cycle_s(self.edge_rows(segment)) or self.cycle_s
                    self.note_cadence(statuses)
                    silent = progress.update(self.window_total(), statuses, t_read)
                    if progress.coupled:
                        if self.first_start_s is None:
                            # a launch over satellites' startup basis until a relaunch is measured
                            self.first_start_s = t_read - start
                        if launch_opts:
                            self.satellite_path_worked = True
                    limit = self.watchdog_timeout(progress, statuses, stop_at, resume_from is not None,
                                                  launch_key=launch_key, chunked=chunked)
                    if limit is not None and silent > limit:
                        hung = (silent, limit, self.current_cycle(statuses))
                        self.say(f"segment {segment}: no progress for {silent:.1f} s (watchdog limit {limit:.1f} s); "
                                 f"terminating it")
                        self.halt(proc, exited)
                        break
                    if pending_grow is not None and self.signal_name:
                        pending_grow = None   # the pending stop ends the run: no relaunch needs the slots
                    if pending_grow is not None and self.cycle_s and self.current_cycle(statuses) is not None:
                        # Blocking here is safe: the scheduled stop cycle is already written. The
                        # boundary cannot use the slots before its stop, so a satellite may take
                        # until then, less a first ssh check, unless mpirun exits first; the next
                        # poll reads afresh.
                        left_s = (stop_at - self.current_cycle(statuses)) * self.cycle_s
                        ssh_s = 0.0 if getattr(self.pool, "ssh_checked", False) else elastic.SSH_CHECK_S
                        next_ranks[self.cpu] = self.fixed_growth(stop_at, pending_grow, wait_s=left_s - ssh_s,
                                                                 stop=exited.is_set)
                        pending_grow = None
                        continue
                    if self.signal_name and not signal_noted:
                        signal_noted = True
                        self.say(f"{self.signal_name} received: checkpointing at the earliest safe cycle; "
                                 f"no relaunch follows")
                    if windows < 1 or not any(statuses.values()):
                        continue
                    self.note_processors(segment, statuses)
                    self.observe_geometry(segment, statuses)
                    if self.gpu_growth and self.partner_auto:
                        self.observe_partner_geometry(statuses)
                    if not consistent:
                        try:
                            consistent = self.check_peer_consistency(segment)
                        except SystemExit:
                            self.failure_state = "invalid"
                            proc.terminate()
                            proc.wait()
                            raise
                    if not transition_measured:
                        transition_measured = self.measure_transition(segment, resume_from, statuses,
                                                                      self.edge_rows(segment), launch_path,
                                                                      previous_exit_wall, launch_key=launch_key)
                    if not null_checked:
                        if not all(statuses.values()):
                            # LAMMPS flushes a peer's log when a run returns, and its driver writes the
                            # status after that: until both statuses exist, a log may lack the first
                            # thermo row of the relaunch (E4 22092456: 1.275 M atoms on two GPUs return
                            # from the chunk 0.18 s after its last exchange, and the check read the log
                            # in between)
                            continue
                        ok = self.verify_null_relaunch(verify_null_from, segment)
                        self.record(event="null_relaunch", previous=verify_null_from, segment=segment, passed=ok)
                        if not ok:
                            self.failure_state = "invalid"
                            proc.terminate()
                            raise SystemExit("null relaunch check failed: the script does not survive "
                                             "checkpoint/replay; see manager.log")
                        null_checked = True
                        self.null_state = "passed"
                    if stop_at is not None:
                        if self.stop_declined(statuses, stop_at):
                            stop_at = self.reissue_stop(segment, stop_at, t_read)
                            if stop_at is None:
                                # the boundary is dropped; the controller may propose again, and
                                # a final or safety boundary is placed again when still owed
                                next_ranks, is_null, safety, planned = dict(self.ranks), False, False, None
                                pending_grow = None
                                self.replacing = False
                                self.final_reason = None
                                self.expiring = None
                        if stop_at is not None and self.signal_name and self.final_reason is None:
                            self.final_reason = f"{self.signal_name} received"
                            self.say(f"segment {segment}: the pending stop at cycle {stop_at} ends the run "
                                     f"({self.final_reason})")
                        continue
                    owed = self.owed_stop(segment, statuses, t_read, fixed)
                    if owed is not None:
                        stop_at, kind = owed
                        safety = kind == "safety"
                        is_null = safety and null_pending     # a same-count relaunch serves as the null one
                        if safety and not is_null:
                            # the derived start's move onto the candidates (P0.3), else the probe of
                            # the release direction (O1), rides on this relaunch
                            next_ranks[self.cpu] = (self.fold_start_snap(segment, statuses)
                                                    or self.fold_probe(segment, statuses) or next_ranks[self.cpu])
                        if kind == "expiry":
                            next_ranks[self.cpu] = self.expiry_count(segment, statuses, self.expiring)
                        continue
                    if fixed or windows < consult_at:
                        continue
                    cycle = self.current_cycle(statuses)
                    if cycle is None:
                        continue
                    horizon = self.horizon(statuses, self.cycle_s)
                    n = self.ranks[self.cpu]
                    manager_change = False
                    # Before the null relaunch the controller only watches (its sole candidate
                    # is the count running), so its history never holds a change not made.
                    result = self.consult_controller(segment, horizon,
                                                     candidates=[n] if null_pending else self.candidates())
                    backoff = result.get("error") or (not null_pending and result["converged"]
                                                      and result["stationary"])
                    interval = min(2 * interval, BACKOFF_MAX_WINDOWS) if backoff else 1
                    consult_at = windows + interval
                    later = f"; next consult in {interval} windows" if interval > 1 else ""
                    choice, reason = result["choice"], result["reason"]
                    replacing = False
                    if null_pending:
                        if not result["stationary"]:
                            self.say(f"window {windows}, cycle {cycle}: telemetry not yet stationary; "
                                     f"the null relaunch waits ({reason})")
                            continue
                        choice, reason, is_null = n, "null relaunch at the same rank count (telemetry stationary)", True
                    elif result["action"] == "replace":
                        # the same count on other hosts: the boundary's satellites are blamed and
                        # their replacement acquired first (replacement_ready)
                        if not self.replacement_ready(segment, windows, cycle, result, horizon,
                                                      stop=lambda: exited.is_set() or self.signal_name is not None):
                            continue
                        replacing = True
                    elif (choice != n and result["action"] != "revert"
                          and not (result.get("record") or {}).get("probe_return")):
                        # a revert returns to the count left, and a probe_return to the count a
                        # probe left, grid-good or not: the controller's documented exceptions to
                        # G1's candidate rule (the count running, the count a failed change left
                        # and the count a probe left are always allowed; any other choice is a
                        # candidate), and the start snap moves a derived start off the grid later;
                        # the balance count is grid-good off the node bands (owner, 2026-11-02)
                        exact = (result.get("record") or {}).get("balance_count")
                        if not (choice == exact and choice in (self.grid_counts() or ())):
                            choice = self.to_candidate(choice, "controller pick")
                    elif self.start_snap_due(result, n):
                        choice = self.start_snap
                        why = ("it breaks the pinned processors factors" if self.start_snap_pinned
                               else f"{self.start_snap} ranks predicted faster by more than the boundary costs")
                        reason = (f"{reason}; the derived start {n} is not a grid candidate ({why}), "
                                  f"moving to {choice}")
                        manager_change = True
                    if choice == n and not is_null and not replacing:
                        self.say(f"window {windows}, cycle {cycle}: hold ({reason}){later}")
                        continue
                    if horizon < 2 * self.window + 1:
                        self.say(f"window {windows}: {reason}; only {horizon} cycles remain, hold")
                        is_null = False
                        continue
                    if not replacing and (result["needs_slots"] > 0 or choice > self.held_ceiling()):
                        # The simulation keeps running while the satellite job starts; the manager
                        # blocks here, until the job's or a satellite's end or a signal needs the
                        # poll loop back (growth_deadline).
                        due = self.growth_deadline()
                        if due is not None and time.time() >= due:
                            self.say(f"window {windows}, cycle {cycle}: hold ({reason}; the job's end or a "
                                     f"satellite's comes within reach before slots could be acquired)")
                            continue
                        t_asked, held_before = time.time(), self.held_ceiling()
                        mark = self.tails_of(segment)[self.cpu].offset      # the windows read so far
                        secured = self.secure_slots(
                            choice, need_s=self.satellite_need_s(horizon),
                            stop=lambda: (exited.is_set() or self.signal_name is not None
                                          or (due is not None and time.time() >= due)))
                        if secured != choice:
                            reason += f"; the pool gave {secured} of {choice} ranks"
                            choice = secured
                        if choice == n:
                            self.say(f"window {windows}, cycle {cycle}: hold ({reason})")
                            continue
                        if choice < result["choice"]:
                            # A partial grant: the controller priced the pick, not this count. It decides
                            # again among the counts the slots now place, over the exchanges left now,
                            # each priced as a launch onto the new satellite (the held slots as before
                            # the grant, the nodes each count runs on now, the satellite path) with
                            # nothing to acquire.
                            counts = [c for c in (self.candidates() or []) if c <= choice] or [n, choice]
                            again = self.consult_controller(
                                segment, self.horizon(self.statuses(segment), self.cycle_s), candidates=counts,
                                held=held_before, boundary=(self.nodes_for(counts), SATELLITE_PATH, 0.0))
                            if again.get("error") or not n < again["choice"] <= choice:
                                # the new slots go back and the pool rests (a later pick of the whole
                                # count asks again, not every minute)
                                self.say(f"window {windows}, cycle {cycle}: hold ({reason}; with the slots "
                                         f"granted the controller holds: {again['reason']})")
                                self.trim_pool(n)
                                self.pool.backoff_until = time.time() + elastic.BACKOFF_S
                                continue
                            result, choice = again, again["choice"]
                            reason += f"; with the slots granted: {again['reason']}"
                        # The gate charged the acquisition the run measured before, which this one
                        # may have outlasted: the saving over the exchanges left now, at its lower
                        # bound, must still repay the transition. The bound loses what the windows
                        # of the acquisition ran faster than the step the decision took for the
                        # count running (saving_after_acquisition: a decision taken in a slowdown
                        # that has passed). Else the run holds and the new slots go back at once
                        # (fewer exchanges are left at any later consult).
                        rec = result.get("record") or {}
                        fresh = self.steps_since(segment, mark, cycle)
                        lcb_ms = saving_after_acquisition(rec.get("lcb_saving_ms"), rec.get("t_current_ms"), fresh)
                        cost = rec.get("transition_cost_s")
                        if _number(lcb_ms) and _number(cost):
                            left_now = self.horizon(self.statuses(segment), self.cycle_s)
                            if left_now * lcb_ms / 1000.0 <= cost:
                                ran = (f"the {len(fresh)} windows meanwhile ran at {statistics.median(fresh):.2f} ms "
                                       f"against the {rec['t_current_ms']:.2f} ms taken, and "
                                       if lcb_ms != rec.get("lcb_saving_ms") else "")
                                self.say(f"window {windows}, cycle {cycle}: hold ({reason}; after the "
                                         f"{time.time() - t_asked:.0f} s acquisition {ran}the saving over the "
                                         f"{left_now} exchanges left, {left_now * lcb_ms / 1000.0:.1f} s at its "
                                         f"lower bound, no longer repays the {cost:.1f} s transition)")
                                self.trim_pool(n)
                                continue
                    # the consult and any acquisition took time: place the stop from a fresh cycle,
                    # written right after the placement so the margin covers the gap
                    stop, detail = self.fresh_stop(segment, t_read)
                    if stop is None:
                        self.say(f"window {windows}, cycle {cycle}: {reason}; {detail}; no boundary this window")
                        is_null = False
                        continue
                    stop_at = stop
                    next_ranks[self.cpu] = choice
                    self.replacing = replacing
                    self.partner_keep = self.partner_kept(result, choice)
                    planned = dict(choice=result["choice"], predicted_ms=result.get("predicted_ms"))
                    write_control(self.run_dir, stop_at)
                    self.say(f"window {windows}, cycle {cycle}: {reason}; stop at cycle {stop_at} ({detail}), "
                             f"next ranks {choice}")
                    if manager_change:
                        self.record_manager_change(segment, n, choice, reason, result, horizon)
            code = exit_info.get("code")
            exit_wall = exit_info.get("wall", time.time())
            statuses = self.statuses(segment)
            self.note_processors(segment, statuses)
            # a segment the poll loop never read with a window (a short one, or one that ended
            # while a scheduled acquisition blocked) still gives the box for snapping counts
            self.observe_geometry(segment, statuses)
            if self.gpu_growth and self.partner_auto:
                self.observe_partner_geometry(statuses)
            self.note_cadence(statuses)
            failed = hung is not None or code != 0
            finished = all(st and st.get("finished") for st in statuses.values())
            checkpoints = None
            if failed:
                # peers that reached their agreed stop, or the script's end, before mpirun failed or
                # hung at teardown left a complete result: keep it instead of recomputing (M-9)
                checkpoints = self.complete_despite_exit(segment, stop_at, finished, code, hung)
                failed = checkpoints is None
            if not failed and not consistent and not self.check_peer_consistency(segment):
                # a segment shorter than one poll is checked here, from its final manifests
                self.say(f"segment {segment}: no coupling manifests; the shared cadence was not checked")
            if not transition_measured and not failed:
                # a segment shorter than one poll or one window: measure from its final files
                self.measure_transition(segment, resume_from, statuses, self.edge_rows(segment),
                                        launch_path, previous_exit_wall, final=True, launch_key=launch_key)
            hosts = status_hosts(statuses)
            rec = dict(segment=segment, ranks=dict(self.ranks), window=self.window, stop_at_cycle=stop_at,
                       null_relaunch=is_null, safety_boundary=safety, expired_satellites=self.expiring,
                       final_boundary=self.final_reason if stop_at is not None else None,
                       exit_code=code, wall_s=round(exit_wall - start, 3),
                       transition_cost_s=self.transition_cost_s, dir=str(self.seg_dir(segment)),
                       hosts=hosts, nodes=node_count(hosts), launch_path=launch_path,
                       solver_by_host=self.host_solver_times(segment), t_launch=start, t_mpirun_exit=exit_wall)
            if failed:
                reason = (f"no progress for {hung[0]:.1f} s, watchdog limit {hung[1]:.1f} s" if hung
                          else f"mpirun exited with code {code}; see {rec['dir']}/coupling.log")
                self.record(**rec, error=reason)
                if hung:
                    self.record(event="watchdog", segment=segment, silent_s=round(hung[0], 1),
                                limit_s=round(hung[1], 1), cycle=hung[2])
                coupled = min(tail.count for tail in self.tails_of(segment).values()) >= 1
                # SystemExit when the boundary's one relaunch is used up
                self.retry_segment(segment, resume_from, reason, launch_opts, hung=hung is not None,
                                   coupled=coupled)
                # the work a failure can lose restarts with the retry, which the controller is
                # consulted on before any safety boundary cuts it
                self.last_boundary_wall = time.time()
                self.final_reason = None
                previous_exit_wall = None
                unmeasured = True
                segment += 1
                continue
            if stop_at is None or finished:
                self.record(**rec, finished=True)
                self.say(f"run complete after {segment + 1} segment(s)")
                self.save_state("finished")
                break
            if checkpoints is None:
                checkpoints = self.verify_boundary(segment, stop_at)
            rec["timesteps"] = {n: ck["timestep"] for n, ck in checkpoints.items()}
            rec["exchanges"] = (checkpoints[self.cpu].get("manifest") or {}).get("exchanges")
            self.record(**rec)
            self.note_checkpoint_time(checkpoints)
            if pending_grow is not None:
                # the segment ended before the poll loop acquired the scheduled slots
                next_ranks[self.cpu] = self.fixed_growth(stop_at, pending_grow)
            if fixed and scheduled_stop is not None:
                queue.pop(0)
                if next_ranks[self.cpu] != self.ranks[self.cpu]:
                    next_ranks[self.cpu] = self.scheduled_count(scheduled_stop, next_ranks[self.cpu])
            new_window, basis = self.next_window(segment, next_ranks[self.cpu], planned)
            if new_window != self.window:
                self.say(f"window {self.window} -> {new_window} cycles ({basis})")
                self.window = new_window
            if is_null:
                self.null_state = "unchecked"
            final = (self.final_reason or (self.signal_name and f"{self.signal_name} received")
                     or self.no_room_for_relaunch())
            self.add_verified(segment, stop_at, checkpoints, next_ranks[self.cpu], is_null)
            if final:
                end = self.job_end.end() if self.job_end else None
                self.record(event="final_boundary", segment=segment, cycle=stop_at, reason=final,
                            job_end=end, left_s=None if end is None else round(end - exit_wall, 1),
                            reserve_s=round(self.reserve_s(), 1), checkpoint_s=self.checkpoint_s)
                self.say(f"final boundary at cycle {stop_at} ({final}): the checkpoint pair of seg{segment:02d} "
                         f"is verified and the run stops; the same command started again continues it")
                self.save_state("checkpointed", reason=final)
                break
            verify_null_from = segment if is_null else None
            if is_null:
                null_pending = False
            previous_exit_wall = exit_wall
            resume_from, resume_cycle = segment, stop_at
            self.resume_ranks = self.ranks[self.cpu]
            self.ranks = next_ranks
            self.forced_launch = bool(self.expiring)  # an expiry boundary's count is the slots', not chosen
            if self.pool:
                if self.replacing:
                    self.finish_replacement(segment)   # the blamed satellites go; the count stays
                if self.expiring:
                    self.pool.drop(self.expiring)      # their time limit ends before the next boundary
                # those ending before the next segment could reach a stop go before the trim, so the
                # trim keeps a newer satellite that can still place the count
                lowered = self.leave_expiring(segment + 1)
                if lowered is not None:
                    # the next segment runs the lowered count: its window and the verified entry follow
                    self.forced_launch = True
                    new_window, basis = self.next_window(segment, lowered, None)
                    if new_window != self.window:
                        self.say(f"window {self.window} -> {new_window} cycles ({basis})")
                        self.window = new_window
                    if self.verified and self.verified[-1]["segment"] == segment:
                        self.verified[-1]["next_ranks"] = lowered
                # the next launch's slots: both peers' ranks and the manager's slot on the first node
                self.trim_pool(self.ranks[self.cpu])
            self.last_boundary_wall = exit_wall
            self.save_state("running")
            segment += 1
        self.summarize(segment)
        self.log.write("run complete\n")
        self.log.close()
        self.records.close()
        return 0
