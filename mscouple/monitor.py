#!/usr/bin/env python3
"""Analyze windowed MUI telemetry from two coupled peers.

Reads the JSON-lines monitor files that ``fix mui/multiscale ... monitor``
writes (one per peer), aligns their reporting windows by coupling cycle, and
turns them into per-window allocation signals:

    active service  = cycle_ms_mean - barrier_ms_mean          (per peer)
    peer_delta      = (cpu_active - gpu_active) / max(...)
    parallel work   A = (cpu_active - b) * ranks
    predicted n*(L) = A / (gpu_active - b)        (with --g1, the root of
                                                   g1 n^2 + (g0 - b) n - A)
    rank pick       = smallest n within tol of the predicted best

The prediction inverts the same model the offline ``--model`` fit uses,
T(n) = max(a/n + b, G), from a single window at the allocated rank count:
active service, not solver time, on both sides, so the CPU-side coupling
tax and the accelerator's host/MUI service are balanced the way the
coupled loop actually waits on them. ``peer_delta`` is positive when the
CPU peer is the slower one. The integer ``rank pick`` is the smallest
count whose predicted cycle is within the tolerance of the accelerator's
pace (tolerance 0 by default, the owner's wall-time decision); ceiling
errs toward one spare rank because the cycle time is flat above n* and
rises like a/n below it. One disagreeing window is noise, a persistent
disagreement is load drift. The per-window pick is a diagnostic: the Gate B
controller (controller.py) decides from the regime's operating points,
their noise and a fit across rank counts, and uses this module only for
its incremental readers and ``active_service_ms``.

``--b-ms`` supplies the CPU **active-service** floor b from the offline
model fit (``recommendation.model.b_ms`` in autotune.json, printed by
``autotune.py --model``). The older capacity_fit b_ms is a solver-time
floor and underestimates b. Without any floor (b = 0, ideal scaling) the
prediction underestimates n* for a peer below its balance point, so growth
approaches it from below, and overestimates n* above it.

Newer fix builds append calibration keys to each record (across-rank
minima of barrier, cycle and MUI work, receive time inside the barrier and
its MPI_Recv part, commit fan-out and bytes, LAMMPS Timer category deltas;
see CALIBRATION_KEYS and the fix documentation).
They are optional: records without them still parse, and analyze_window
passes any that are present through as ``cpu_<key>``/``gpu_<key>``
without using them in a decision.

For a long-running caller (the in-process controller) ``MonitorTail``
reads only the lines appended since its previous call, and
``window_signals`` gives one window's signals without building a row; the
rank pick is found in closed form, so its cost does not grow with n*.

Example:

    MONITOR=yes bash md_dpd_couette/run.sh
    python mscouple/monitor.py --cpu md_dpd_couette/md_monitor.jsonl \
        --gpu md_dpd_couette/dpd_monitor.jsonl --b-ms 6.9
"""

import argparse
import json
import math
import statistics
import sys
from pathlib import Path


def _is_finite(value):
    return isinstance(value, (int, float)) and math.isfinite(value)


# Optional per-window keys written after the original ones by newer fix
# builds. A null value (no sample in the window) is kept as None; a key an
# older build or a non-MPI URI does not write is simply absent.
CALIBRATION_KEYS = (
    "barrier_ms_min",
    "cycle_ms_min",
    "mui_work_ms_min",
    "recv_ms_max",
    "recv_ms_mean",
    "peers_committed",
    "bytes_sent",
    "timer_pair_ms_max",
    "timer_pair_ms_mean",
    "timer_neigh_ms_max",
    "timer_neigh_ms_mean",
    "timer_comm_ms_max",
    "timer_comm_ms_mean",
    "timer_modify_ms_max",
    "timer_modify_ms_mean",
    "recv_mpi_ms_max",
    "recv_mpi_ms_mean",
)


REQUIRED_KEYS = (
    "cycle_start",
    "cycle_end",
    "cycles",
    "ranks",
    "solver_ms_mean",
    "barrier_ms_mean",
    "cycle_ms_mean",
    "atoms_total",
)


def check_record(record):
    """Validate one parsed monitor record in place; raises ValueError when unusable.

    Calibration keys are optional; an unusable one is dropped rather than
    failing a record the allocation signals can still use.
    """
    if not isinstance(record, dict):
        raise ValueError("record is not a JSON object")
    for key in REQUIRED_KEYS:
        if not _is_finite(record.get(key)):
            raise ValueError(f"missing or invalid {key}")
    for key in CALIBRATION_KEYS:
        value = record.get(key)
        if key in record and value is not None and (
            isinstance(value, bool) or not _is_finite(value)
        ):
            del record[key]
    return record


def read_monitor_records(path):
    """Read one peer's monitor JSONL, keyed by window start cycle."""
    path = Path(path)
    if not path.is_file():
        raise SystemExit(f"missing monitor file {path}")
    records = {}
    for number, line in enumerate(
        path.read_text(errors="replace").splitlines(), 1
    ):
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"{path}:{number}: invalid JSON: {exc}")
        try:
            check_record(record)
        except ValueError as exc:
            raise SystemExit(f"{path}:{number}: {exc}")
        records[int(record["cycle_start"])] = record
    if not records:
        raise SystemExit(f"{path} contains no monitor records")
    return records


class JsonlTail:
    """Incremental reader of a JSON-lines file another process appends to.

    ``read()`` returns the records appended since its previous call. It
    keeps its byte offset, so every line is parsed once however long the
    run, and holds back a last line that is still being written (no
    newline yet and not a complete JSON object). A missing file reads as
    empty; a file that shrank (replaced) is read again from the start.
    ``check`` validates each record (raising ValueError); lines that fail
    to parse or validate are counted in ``skipped`` instead of raising, so
    one damaged line cannot stop a long-running caller.
    """

    def __init__(self, path, check=None):
        self.path = Path(path)
        self.check = check
        self.offset = 0
        self.partial = b""
        self.skipped = 0

    def read(self):
        try:
            size = self.path.stat().st_size
        except OSError:
            return []
        if size < self.offset:
            self.offset, self.partial = 0, b""
        if size == self.offset and not self.partial:
            return []
        data = b""
        if size > self.offset:
            with open(self.path, "rb") as handle:
                handle.seek(self.offset)
                data = handle.read(size - self.offset)
            self.offset += len(data)
        lines = (self.partial + data).split(b"\n")
        self.partial = lines.pop()
        records = []
        for line in lines:
            self._parse(line, records)
        if self.partial.strip():
            # a complete object without its newline is final: no proper prefix
            # of a JSON object parses as one
            try:
                complete = isinstance(json.loads(self.partial), dict)
            except ValueError:
                complete = False
            if complete:
                self._parse(self.partial, records)
                self.partial = b""
        return records

    def _parse(self, line, records):
        line = line.strip()
        if not line:
            return
        try:
            record = json.loads(line)
            if self.check is not None:
                self.check(record)
        except ValueError:
            self.skipped += 1
            return
        records.append(record)


class MonitorTail(JsonlTail):
    """JsonlTail over one peer's monitor file, validating each window record."""

    def __init__(self, path):
        super().__init__(path, check=check_record)


def active_service_ms(record):
    """Per-exchange time the peer spent working rather than waiting in the barrier."""
    return record["cycle_ms_mean"] - record["barrier_ms_mean"]


_active_ms = active_service_ms


def _accelerator_at(gpu_active, g1_ms, allocated, ranks):
    """The accelerator's active service if the CPU peer ran `ranks`.

    g1 is the growth of the accelerator's MUI service per CPU rank, from
    the offline fit. It is zero for every case measured so far, which
    makes this the constant-G model; it becomes non-zero only when the
    peer partition count is large enough for fetch cost to track it.
    """
    return gpu_active + g1_ms * (ranks - allocated)


def _balance_ranks(parallel_ms, b_ms, gpu_active, g1_ms, allocated):
    """Positive root of cpu_active(n) = accelerator(n).

    Mirrors autotune.model_select: with g1 = 0 this is A/(G - b), and
    with g1 > 0 it is the positive root of g1 n^2 + (g0 - b) n - A.
    """
    g0_ms = gpu_active - g1_ms * allocated
    if g1_ms <= 0:
        return parallel_ms / (g0_ms - b_ms) if g0_ms > b_ms else None
    offset = g0_ms - b_ms
    return (
        -offset + math.sqrt(offset * offset + 4.0 * g1_ms * parallel_ms)
    ) / (2.0 * g1_ms)


def predicted_cycle_ms(parallel_ms, b_ms, gpu_active, g1_ms, allocated, ranks):
    """Model cycle time at `ranks`: the slower of CPU A/n + b and the accelerator."""
    return max(
        parallel_ms / ranks + b_ms,
        _accelerator_at(gpu_active, g1_ms, allocated, ranks),
    )


def _rank_pick(parallel_ms, b_ms, gpu_active, g1_ms, allocated, n_star, tolerance):
    """Smallest rank count within the tolerance of the predicted best.

    Closed form rather than enumeration: the predicted cycle max(A/n + b,
    G(n)) does not rise while the CPU term dominates and does not fall
    after the crossing n* (it is flat for g1 = 0), so its integer minimum
    lies at floor(n*) or ceil(n*), the counts within the tolerance form one
    interval, and the interval's lower end is found by bisection on the
    falling side. The result is the one the exhaustive search over
    1 .. ceil(n*) + 1 gave, at O(log n*) cost, so a balance point in the
    thousands costs no more than one at 4.
    """

    def cycle(n):
        return predicted_cycle_ms(parallel_ms, b_ms, gpu_active, g1_ms, allocated, n)

    top = max(1, math.ceil(n_star)) + 1
    near = range(max(1, math.floor(n_star) - 1), top + 1)
    best_n = min(near, key=cycle)
    threshold = cycle(best_n) * (1.0 + tolerance)
    lo, hi = 1, best_n
    while lo < hi:
        mid = (lo + hi) // 2
        if cycle(mid) <= threshold:
            hi = mid
        else:
            lo = mid + 1
    return lo


def window_signals(cpu_active, gpu_active, ranks, b_ms, tolerance=0.0, g1_ms=0.0):
    """(parallel work A, balance count n*, integer rank pick) of one window.

    Each is None where the model gives none: A when the CPU active service
    is at or below the floor b, n* and the pick when the accelerator's pace
    is at or below b.
    """
    parallel_ms = (cpu_active - b_ms) * ranks if cpu_active > b_ms else None
    n_star = None
    pick = None
    if parallel_ms is not None:
        n_star = _balance_ranks(parallel_ms, b_ms, gpu_active, g1_ms, ranks)
        if n_star is not None and n_star > 0:
            pick = _rank_pick(
                parallel_ms, b_ms, gpu_active, g1_ms, ranks, n_star, tolerance
            )
    return parallel_ms, n_star, pick


def analyze_window(cpu, gpu, b_ms, tolerance=0.0, g1_ms=0.0):
    """Compute the allocation signals for one aligned window pair."""
    cpu_active = _active_ms(cpu)
    gpu_active = _active_ms(gpu)
    reference = max(cpu_active, gpu_active)
    load_c = (
        cpu["solver_ms_mean"] * cpu["ranks"] / cpu["atoms_total"]
        if cpu["atoms_total"] > 0
        else None
    )
    parallel_ms, n_star, pick = window_signals(
        cpu_active, gpu_active, cpu["ranks"], b_ms, tolerance=tolerance, g1_ms=g1_ms
    )
    row = {
        "cycle_start": cpu["cycle_start"],
        "cycle_end": cpu["cycle_end"],
        "cycles": cpu["cycles"],
        "cpu_ranks": cpu["ranks"],
        "cpu_active_ms": cpu_active,
        "gpu_active_ms": gpu_active,
        "peer_delta": (
            (cpu_active - gpu_active) / reference if reference > 0 else 0.0
        ),
        "cpu_wait_fraction": (
            cpu["barrier_ms_mean"] / cpu["cycle_ms_mean"]
            if cpu["cycle_ms_mean"] > 0
            else None
        ),
        "gpu_wait_fraction": (
            gpu["barrier_ms_mean"] / gpu["cycle_ms_mean"]
            if gpu["cycle_ms_mean"] > 0
            else None
        ),
        "cpu_rank_imbalance": cpu.get("rank_imbalance"),
        "atoms_total": cpu["atoms_total"],
        "load_c_ms_per_atom_rank": load_c,
        "cpu_parallel_ms": parallel_ms,
        "predicted_balance_ranks": n_star,
        "predicted_rank_pick": pick,
        "monitor_overhead_ms": max(
            cpu.get("monitor_overhead_ms", 0.0) or 0.0,
            gpu.get("monitor_overhead_ms", 0.0) or 0.0,
        ),
    }
    for peer, record in (("cpu", cpu), ("gpu", gpu)):
        for key in CALIBRATION_KEYS:
            if key in record:
                row[f"{peer}_{key}"] = record[key]
    return row


def align_windows(cpu_records, gpu_records):
    shared = sorted(set(cpu_records) & set(gpu_records))
    if not shared:
        raise SystemExit(
            "no aligned windows: the two peers report different cycle "
            "ranges (were both run with the same window length?)"
        )
    return shared


def predicted_pick(row):
    """The integer rank count a controller would compare, per window.

    Rows from this module carry predicted_rank_pick; rows replayed from
    older JSON fall back to rounding the raw prediction.
    """
    pick = row.get("predicted_rank_pick")
    if pick is not None:
        return pick
    predicted = row.get("predicted_balance_ranks")
    return round(predicted) if predicted is not None else None


def drift_advisory(rows, threshold_windows=3):
    """Persistent disagreement between predicted and allocated ranks."""
    streak = 0
    longest = 0
    for row in rows:
        pick = predicted_pick(row)
        if pick is not None and pick != row["cpu_ranks"]:
            streak += 1
            longest = max(longest, streak)
        else:
            streak = 0
    return {
        "longest_disagreement_windows": longest,
        "persistent": longest >= threshold_windows,
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--cpu", required=True, help="CPU-peer monitor JSONL")
    parser.add_argument(
        "--gpu", required=True, help="accelerator-peer monitor JSONL"
    )
    parser.add_argument(
        "--b-ms",
        type=float,
        default=0.0,
        help=(
            "CPU active-service floor b from the offline model fit "
            "(recommendation.model.b_ms)"
        ),
    )
    parser.add_argument(
        "--g1-ms-per-rank",
        type=float,
        default=0.0,
        help=(
            "accelerator active-service growth per CPU rank from the "
            "offline model fit (recommendation.model.g1_ms_per_rank); "
            "zero unless --model measured genuine coupling-path growth"
        ),
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=0.0,
        help="report the smallest count within this fraction of the model optimum",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit one JSON line per aligned window instead of a table",
    )
    args = parser.parse_args()

    cpu_records = read_monitor_records(args.cpu)
    gpu_records = read_monitor_records(args.gpu)
    rows = [
        analyze_window(
            cpu_records[start], gpu_records[start], args.b_ms,
            tolerance=args.tolerance,
            g1_ms=args.g1_ms_per_rank,
        )
        for start in align_windows(cpu_records, gpu_records)
    ]

    if args.json:
        for row in rows:
            print(json.dumps(row))
        return 0

    print(
        f"{'cycles':>13} | {'cpu act':>8} | {'gpu act':>8} | "
        f"{'delta':>6} | {'cpu wait':>8} | {'gpu wait':>8} | "
        f"{'n*':>5} | {'pick':>4}"
    )
    for row in rows:
        n_star = row["predicted_balance_ranks"]
        pick = row["predicted_rank_pick"]
        print(
            f"{row['cycle_start']:>6}-{row['cycle_end']:<6} | "
            f"{row['cpu_active_ms']:>8.3f} | {row['gpu_active_ms']:>8.3f} | "
            f"{row['peer_delta']:>+5.0%} | "
            f"{row['cpu_wait_fraction']:>8.1%} | "
            f"{row['gpu_wait_fraction']:>8.1%} | "
            + (f"{n_star:>5.2f}" if n_star is not None else "    -")
            + " | "
            + (f"{pick:>4d}" if pick is not None else "   -")
        )

    deltas = [row["peer_delta"] for row in rows]
    predictions = [
        row["predicted_balance_ranks"]
        for row in rows
        if row["predicted_balance_ranks"] is not None
    ]
    picks = [
        row["predicted_rank_pick"]
        for row in rows
        if row["predicted_rank_pick"] is not None
    ]
    drift = drift_advisory(rows)
    allocated = rows[-1]["cpu_ranks"]
    print()
    print(
        f"windows={len(rows)} allocated_cpu_ranks={allocated} "
        f"median_peer_delta={statistics.median(deltas):+.0%}"
    )
    if predictions:
        print(
            f"predicted balance ranks: n* median="
            f"{statistics.median(predictions):.2f}, pick median="
            f"{statistics.median(picks):.0f} (allocated {allocated}); "
            "persistent disagreement: "
            f"{drift['persistent']} "
            f"(longest streak {drift['longest_disagreement_windows']} windows)"
        )
        if not drift["persistent"]:
            print("no persistent load drift; the allocation matches the load")
    overhead = max(row["monitor_overhead_ms"] for row in rows)
    cycle_ms = max(
        row["cpu_active_ms"] + row["gpu_active_ms"] for row in rows
    )
    print(
        f"max monitor overhead {overhead:.3f} ms/window "
        f"({overhead / (rows[0]['cycles'] * max(cycle_ms, 1e-9)):.4%} "
        "of coupled time)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
