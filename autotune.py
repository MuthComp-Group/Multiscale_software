#!/usr/bin/env python3
"""Offline CPU rank tuner for the MUI-coupled CPU/GPU workflows.

Launches separate fixed-rank probes and recommends an allocation for a later
run. It does not change MPI rank counts in a running simulation.

Goal: find the CPU-peer rank count that minimizes measured coupled wall time
per MUI exchange for a production workflow, and say why the remaining
per-exchange time exists — arrival imbalance (fixable by allocation) versus
coupling tax (not fixable by allocation).

Per coupled exchange, using each peer's log:

    coupled elapsed = sum of coupled-section Loop times / exchanges
    barrier wait    = cumulative MUI barrier phase / exchanges
    active service  = coupled elapsed - barrier wait

"Active service" deliberately includes solver work, LAMMPS fixes, MUI work,
communication, and synchronization. It is not raw solver compute. This
offline log-based estimate uses rank-0 barrier timing; windowed telemetry
is handled separately by mscouple/monitor.py.

Every probe is the production launcher itself: production geometry, particle
count, physics, and binding, with coupling enabled. Selection uses only the
measured coupled elapsed time. The uncoupled equilibration section each probe
already contains supplies, at no extra cost, a solver-balance diagnostic and
the coupling-tax estimate; there is no separate capacity-probe phase.

Example:

    python autotune.py --case md_dpd_couette
    python autotune.py --case md_dpd_couette --verify

Model mode probes only the seed bracket, fits the coupled cycle as
T(n) = max(a/n + b, G) over active service, and confirms the closed-form
pick with at most one extra rank count — no sweep:

    python autotune.py --case md_dpd_couette --model

Reanalyze retained output (including the old compute_ms schema):

    python autotune.py --from-json PATH/TO/autotune.json

Any launcher knob not owned by the tuner (MODE, DPD_DEVICE, VRELAX, ...)
passes through from the calling environment.
"""

import argparse
import copy
import hashlib
import json
import math
import os
import re
import signal
import statistics
import subprocess
import sys
import time
from pathlib import Path

DEMO_ROOT = Path(__file__).resolve().parent
CASE_MANIFEST_PATH = DEMO_ROOT / "autotune_cases.json"

# Every key the tuner indexes without a default must be validated here so a
# hand-edited manifest fails with a named error, not a KeyError mid-session.
REQUIRED_CASE_KEYS = (
    "directory",
    "launcher",
    "cpu_rank_env",
    "accelerator_rank_env",
    "cpu_log",
    "accelerator_log",
    "pre_coupling_sections",
    "fixed_env",
    "reference_tuning",
)


def load_case_manifest(path=CASE_MANIFEST_PATH):
    """Load and validate the standard-library-readable case manifest."""
    try:
        raw = Path(path).read_bytes()
        document = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"cannot load autotune case manifest: {exc}") from exc
    if document.get("schema_version") != 1:
        raise RuntimeError("unsupported autotune case manifest schema")
    cases = {}
    for name, entry in document.get("cases", {}).items():
        missing = [key for key in REQUIRED_CASE_KEYS if key not in entry]
        if missing:
            raise RuntimeError(
                f"case {name} is missing manifest keys: {', '.join(missing)}"
            )
        case = dict(entry)
        # Internal compatibility aliases keep retained Milestone-0 JSON and
        # the report code readable while the public manifest says accelerator.
        case["dir"] = case["directory"]
        case["gpu_rank_env"] = case["accelerator_rank_env"]
        case["gpu_log"] = case["accelerator_log"]
        cases[name] = case
    if not cases:
        raise RuntimeError("autotune case manifest contains no cases")
    digest = hashlib.sha256(raw).hexdigest()
    return cases, digest


CASES, CASE_MANIFEST_DIGEST = load_case_manifest()

SECTION_RE = re.compile(
    r"Loop time of ([0-9][0-9.eE+-]*) on (\d+) procs for (\d+) steps"
    r"(?: with (\d+) atoms)?"
)
MUI_KV_RE = re.compile(r"(\w+)=([0-9][0-9.eE+-]*)")
DANGEROUS_RE = re.compile(r"Dangerous builds\s*=\s*(\d+)")


class ProbeError(RuntimeError):
    pass


def _is_finite(value):
    return isinstance(value, (int, float)) and math.isfinite(value)


def parse_peer_log(path, pre_coupling_sections):
    """Parse all run sections and cumulative MUI phase times from one log."""
    path = Path(path)
    if not path.is_file():
        raise ProbeError(f"missing log {path}")
    text = path.read_text(errors="replace")

    sections = []
    mui = {}
    dangerous_builds = []
    errors = []
    for line in text.splitlines():
        if "$(" in line:
            continue  # echoed print command, not evaluated output
        match = SECTION_RE.search(line)
        if match:
            index = len(sections)
            sections.append(
                {
                    "index": index,
                    "role": (
                        "pre_coupling"
                        if index < pre_coupling_sections
                        else "coupled"
                    ),
                    "loop_s": float(match.group(1)),
                    "procs": int(match.group(2)),
                    "steps": int(match.group(3)),
                    "atoms": (
                        int(match.group(4))
                        if match.group(4) is not None
                        else None
                    ),
                }
            )
            continue
        if line.lstrip().startswith("MUI_TIMING"):
            for key, value in MUI_KV_RE.findall(line):
                mui[key] = float(value)
        dangerous = DANGEROUS_RE.search(line)
        if dangerous:
            dangerous_builds.append(int(dangerous.group(1)))
        stripped = line.strip()
        if stripped.startswith("ERROR:") or "Lost atoms:" in stripped:
            errors.append(stripped)

    if len(sections) <= pre_coupling_sections:
        raise ProbeError(
            f"{path.name}: found {len(sections)} run sections, "
            f"expected more than {pre_coupling_sections}"
        )

    coupled = [
        section
        for section in sections[pre_coupling_sections:]
        if section["steps"] > 0
    ]
    if not coupled:
        raise ProbeError(f"{path.name}: no positive-length coupled run section")

    for key in ("exchanges", "barrier"):
        if key not in mui:
            raise ProbeError(f"{path.name}: no MUI_TIMING {key} value")
    if not _is_finite(mui["exchanges"]) or mui["exchanges"] <= 0:
        raise ProbeError(f"{path.name}: invalid coupled exchange count")

    for section in sections:
        if not _is_finite(section["loop_s"]) or section["loop_s"] < 0:
            raise ProbeError(f"{path.name}: invalid Loop time")
    for key, value in mui.items():
        if not _is_finite(value) or value < 0:
            raise ProbeError(f"{path.name}: invalid MUI_TIMING {key} value")

    return {
        "source_log": str(path.resolve()),
        "run_sections": sections,
        "coupled_loop_s": sum(section["loop_s"] for section in coupled),
        "coupled_steps": sum(section["steps"] for section in coupled),
        "procs": coupled[-1]["procs"],
        "exchanges": int(mui["exchanges"]),
        "mui": mui,
        "health": {
            "dangerous_builds": dangerous_builds,
            "errors": errors,
            "ok": not errors and not any(dangerous_builds),
        },
    }


def _pre_coupling_interval_ms(parsed, steps_per_exchange):
    """Convert the uncoupled equilibration sections to one shared interval."""
    sections = [
        section
        for section in parsed["run_sections"]
        if section["role"] == "pre_coupling" and section["steps"] > 0
    ]
    if not sections or steps_per_exchange <= 0:
        return None
    loop_s = sum(section["loop_s"] for section in sections)
    steps = sum(section["steps"] for section in sections)
    return 1000.0 * loop_s / steps * steps_per_exchange


def _peer_metrics(parsed, app_coupled_ms):
    exchanges = parsed["exchanges"]
    to_ms = 1000.0 / exchanges
    coupled_ms = parsed["coupled_loop_s"] * to_ms
    wait_ms = parsed["mui"]["barrier"] * to_ms
    active_service_ms = coupled_ms - wait_ms
    if active_service_ms < 0:
        raise ProbeError(
            f"{Path(parsed['source_log']).name}: barrier time exceeds loop time"
        )
    steps_per_exchange = parsed["coupled_steps"] / exchanges
    solver_ms = _pre_coupling_interval_ms(parsed, steps_per_exchange)
    phase_ms = {
        key: value * to_ms
        for key, value in parsed["mui"].items()
        if key != "exchanges"
    }
    mui_work_ms = sum(
        phase_ms.get(key, 0.0)
        for key in ("push", "commit", "fetch", "forget")
    )
    coupling_tax_ms = (
        max(0.0, active_service_ms - solver_ms)
        if solver_ms is not None
        else None
    )
    return {
        "coupled_ms": coupled_ms,
        "wait_ms": wait_ms,
        "wait_fraction": wait_ms / app_coupled_ms,
        "active_service_ms": active_service_ms,
        "co_resident_solver_ms": solver_ms,
        "coupling_tax_estimate_ms": coupling_tax_ms,
        "coupling_tax_fraction": (
            coupling_tax_ms / app_coupled_ms
            if coupling_tax_ms is not None
            else None
        ),
        "mui_work_ms": mui_work_ms,
        "mui_work_fraction": mui_work_ms / app_coupled_ms,
        "steps_per_shared_interval": steps_per_exchange,
        "procs": parsed["procs"],
        "mui": parsed["mui"],
        "mui_phase_ms": phase_ms,
        "run_sections": parsed["run_sections"],
        "source_log": parsed["source_log"],
        "health": parsed["health"],
    }


def build_probe_metrics(cpu, gpu):
    """Build one probe record from two parsed peer logs."""
    if cpu["exchanges"] != gpu["exchanges"]:
        raise ProbeError(
            f"exchange mismatch: cpu={cpu['exchanges']} "
            f"gpu={gpu['exchanges']}"
        )
    exchanges = cpu["exchanges"]
    cpu_coupled_ms = cpu["coupled_loop_s"] * 1000.0 / exchanges
    gpu_coupled_ms = gpu["coupled_loop_s"] * 1000.0 / exchanges
    app_coupled_ms = max(cpu_coupled_ms, gpu_coupled_ms)
    return {
        "exchanges": exchanges,
        "coupled_ms": app_coupled_ms,
        "cpu": _peer_metrics(cpu, app_coupled_ms),
        "gpu": _peer_metrics(gpu, app_coupled_ms),
    }


def _kill_process_group(proc):
    """Terminate the launcher and every process in its group."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    if proc.poll() is None:
        proc.wait()


def _launch_workflow(case, args, probe_dir, env):
    """Run the case launcher in its own process group and reap it fully.

    Killing only the launcher shell would leave mpirun and the solver ranks
    behind, and a stray MUI busy-wait spins at 100% CPU and corrupts every
    later probe on the same host. The new session makes the whole tree one
    process group that can be killed on timeout.
    """
    case_dir = DEMO_ROOT / case["dir"]
    probe_dir = Path(probe_dir)
    if probe_dir.exists():
        raise ProbeError(f"refusing to overwrite existing probe {probe_dir}")
    probe_dir.mkdir(parents=True)
    env["OUTPUT_DIR"] = str(probe_dir)
    launcher_log = probe_dir / "launcher.log"
    start = time.time()
    with launcher_log.open("w") as sink:
        proc = subprocess.Popen(
            ["bash", str(case_dir / case["launcher"])],
            cwd=case_dir,
            env=env,
            stdout=sink,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            proc.wait(timeout=args.timeout)
        except subprocess.TimeoutExpired:
            _kill_process_group(proc)
            raise ProbeError(
                f"probe exceeded --timeout {args.timeout}s; "
                "its process group was killed"
            ) from None
    return proc.returncode, round(time.time() - start, 3), launcher_log


def run_probe(case, args, cpu_ranks, probe_dir, cycles=None):
    """Launch the production workflow for one rank count and measure it."""
    env = dict(os.environ)
    env.update(case["fixed_env"])
    env["CYCLES"] = str(args.cycles if cycles is None else cycles)
    env["EQUIL_CYCLES"] = str(args.equil_cycles)
    env[case["cpu_rank_env"]] = str(cpu_ranks)
    env[case["gpu_rank_env"]] = str(args.gpu_ranks)
    if case.get("coupling_env"):
        env[case["coupling_env"]] = "yes"
    if case.get("peer_selector_env"):
        env[case["peer_selector_env"]] = case["both_peers_value"]

    returncode, walltime_s, launcher_log = _launch_workflow(
        case, args, probe_dir, env
    )

    result = {
        "cpu_ranks": cpu_ranks,
        "gpu_ranks": args.gpu_ranks,
        "returncode": returncode,
        "walltime_s": walltime_s,
        "output_dir": str(Path(probe_dir).resolve()),
        "ok": False,
        "warnings": [],
    }
    if returncode != 0:
        result["error"] = f"launcher exit {returncode}, see {launcher_log}"
        return result

    try:
        cpu = parse_peer_log(
            Path(probe_dir) / case["cpu_log"], case["pre_coupling_sections"]
        )
        gpu = parse_peer_log(
            Path(probe_dir) / case["gpu_log"], case["pre_coupling_sections"]
        )
        metrics = build_probe_metrics(cpu, gpu)
    except ProbeError as exc:
        result["error"] = str(exc)
        if returncode != 0:
            result["error"] += f" (launcher exit {returncode})"
        return result

    if not cpu["health"]["ok"] or not gpu["health"]["ok"]:
        result["error"] = (
            "unhealthy peer log (dangerous build, lost atoms, or error)"
        )
        return result

    result.update(metrics)
    try:
        result["run_config"] = read_run_config(
            Path(probe_dir) / "run-config.txt"
        )
    except ProbeError as exc:
        result["warnings"].append(str(exc))
    result["ok"] = True
    return result


def read_run_config(path):
    """Read a workflow run-config.txt without accepting shell syntax."""
    config = {}
    path = Path(path)
    if not path.is_file():
        raise ProbeError(f"missing run configuration {path}")
    for line in path.read_text(errors="replace").splitlines():
        if not line or line.lstrip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        config[key.strip()] = value.strip()
    return config


def parse_rank_list(specification, max_cpu_ranks):
    """Parse a comma-separated positive rank list clipped to the allocation."""
    try:
        ranks = sorted(
            {
                int(value)
                for value in specification.split(",")
                if value.strip()
            }
        )
    except ValueError as exc:
        raise ProbeError("rank lists must contain integers") from exc
    if not ranks or ranks[0] < 1:
        raise ProbeError("rank lists must contain positive integers")
    return [rank for rank in ranks if rank <= max_cpu_ranks]


def initial_rank_bracket(max_cpu_ranks):
    """Small logarithmic seed; the adaptive loop doubles from its top edge."""
    return sorted(
        {min(value, max_cpu_ranks) for value in (1, 2, 4)}
    )


def _successful_repetitions(probes, cpu_ranks):
    return sum(
        1
        for probe in probes
        if probe.get("ok") and int(probe["cpu_ranks"]) == cpu_ranks
    )


def _run_coupled_repetitions(
    case, args, cpu_ranks, target_repetitions, output_dir, probes,
    cycles=None,
):
    existing = sum(
        1 for probe in probes if int(probe["cpu_ranks"]) == cpu_ranks
    )
    while _successful_repetitions(probes, cpu_ranks) < target_repetitions:
        repetition = existing + 1
        existing += 1
        relative = (
            Path("coupled")
            / f"n{cpu_ranks:03d}"
            / f"rep{repetition:03d}"
        )
        print(
            f"  coupled {case['cpu_rank_env']}={cpu_ranks} "
            f"repetition {repetition}",
            flush=True,
        )
        try:
            probe = run_probe(
                case, args, cpu_ranks, output_dir / relative, cycles=cycles
            )
        except ProbeError as exc:
            probe = {
                "cpu_ranks": cpu_ranks,
                "gpu_ranks": args.gpu_ranks,
                "ok": False,
                "error": str(exc),
            }
        probes.append(probe)
        if probe.get("ok"):
            print(
                f"    coupled={probe['coupled_ms']:.3f} ms "
                f"cpu_active={probe['cpu']['active_service_ms']:.3f} ms "
                f"accelerator_active="
                f"{probe['gpu']['active_service_ms']:.3f} ms"
            )
        else:
            print(f"    FAILED: {probe.get('error', 'unknown')}")
            break


def run_allocation_suite(
    case, args, initial_ranks, output_dir, adaptive
):
    """Probe a coupled bracket, expand while improving, then add neighbors."""
    probes = []
    max_cpu_ranks = args.max_total_ranks - args.gpu_ranks
    measured = set()
    for cpu_ranks in initial_ranks:
        _run_coupled_repetitions(
            case,
            args,
            cpu_ranks,
            args.repetitions,
            output_dir,
            probes,
        )
        measured.add(cpu_ranks)

    if adaptive:
        while True:
            rows = aggregate_probes(probes)
            if not rows:
                break
            best = min(rows, key=lambda row: row["coupled_ms"])
            upper = max(measured)
            if best["cpu_ranks"] != upper or upper >= max_cpu_ranks:
                break
            next_rank = min(max_cpu_ranks, max(upper + 1, 2 * upper))
            if next_rank in measured:
                break
            _run_coupled_repetitions(
                case,
                args,
                next_rank,
                args.repetitions,
                output_dir,
                probes,
            )
            measured.add(next_rank)

        rows = aggregate_probes(probes)
        if rows:
            best = min(rows, key=lambda row: row["coupled_ms"])
            for neighbor in (
                best["cpu_ranks"] - 1,
                best["cpu_ranks"] + 1,
            ):
                if (
                    1 <= neighbor <= max_cpu_ranks
                    and neighbor not in measured
                ):
                    _run_coupled_repetitions(
                        case,
                        args,
                        neighbor,
                        args.repetitions,
                        output_dir,
                        probes,
                    )
                    measured.add(neighbor)

    if args.verify:
        rows = sorted(
            aggregate_probes(probes),
            key=lambda row: (row["coupled_ms"], row["cpu_ranks"]),
        )
        for row in rows[:2]:
            _run_coupled_repetitions(
                case,
                args,
                row["cpu_ranks"],
                max(3, args.repetitions),
                output_dir,
                probes,
            )
    return probes


def normalize_probe(probe):
    """Read old compute_ms records while emitting only active_service_ms."""
    normalized = copy.deepcopy(probe)
    for peer_name in ("cpu", "gpu"):
        peer = normalized.get(peer_name)
        if not isinstance(peer, dict):
            continue
        if "active_service_ms" not in peer and "compute_ms" in peer:
            peer["active_service_ms"] = peer["compute_ms"]
        peer.pop("compute_ms", None)
        wait_ms = peer.get("wait_ms")
        app_ms = normalized.get("coupled_ms")
        if (
            "wait_fraction" not in peer
            and _is_finite(wait_ms)
            and _is_finite(app_ms)
            and app_ms > 0
        ):
            peer["wait_fraction"] = wait_ms / app_ms
        if (
            "mui_phase_ms" not in peer
            and isinstance(peer.get("mui"), dict)
        ):
            exchanges = normalized.get("exchanges")
            if _is_finite(exchanges) and exchanges > 0:
                to_ms = 1000.0 / exchanges
                peer["mui_phase_ms"] = {
                    key: value * to_ms
                    for key, value in peer["mui"].items()
                    if key != "exchanges" and _is_finite(value)
                }
        phases = peer.get("mui_phase_ms", {})
        if "mui_work_ms" not in peer and phases:
            peer["mui_work_ms"] = sum(
                phases.get(key, 0.0)
                for key in ("push", "commit", "fetch", "forget")
            )
        if (
            "mui_work_fraction" not in peer
            and _is_finite(peer.get("mui_work_ms"))
            and _is_finite(app_ms)
            and app_ms > 0
        ):
            peer["mui_work_fraction"] = peer["mui_work_ms"] / app_ms
    return normalized


def _probe_log_dir(probe, summary_path):
    candidates = []
    if probe.get("output_dir"):
        candidates.append(Path(probe["output_dir"]))
    candidates.append(
        summary_path.parent
        / "probes"
        / f"n{int(probe['cpu_ranks']):03d}"
    )
    return next((path for path in candidates if path.is_dir()), None)


def load_existing_summary(path, case):
    """Load retained JSON and enrich it from logs when they are available."""
    path = Path(path).resolve()
    try:
        summary = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ProbeError(f"cannot read {path}: {exc}") from exc
    probes = []
    for raw_probe in summary.get("probes", []):
        probe = normalize_probe(raw_probe)
        if probe.get("ok"):
            log_dir = _probe_log_dir(probe, path)
            if log_dir is not None:
                try:
                    cpu = parse_peer_log(
                        log_dir / case["cpu_log"],
                        case["pre_coupling_sections"],
                    )
                    gpu = parse_peer_log(
                        log_dir / case["gpu_log"],
                        case["pre_coupling_sections"],
                    )
                    probe.update(build_probe_metrics(cpu, gpu))
                except ProbeError as exc:
                    probe["enrichment_warning"] = str(exc)
        probes.append(probe)
    summary["probes"] = probes
    summary["source_json"] = str(path)
    return summary


def fit_strong_scaling(points):
    """Least-squares fit t = a/n + b over measured capacity points."""
    clean = [
        (n, value)
        for n, value in points
        if isinstance(n, int)
        and n > 0
        and _is_finite(value)
        and value > 0
    ]
    if len({n for n, _ in clean}) < 2:
        return None
    xs = [1.0 / n for n, _ in clean]
    ys = [value for _, value in clean]
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    sxx = sum((value - mean_x) ** 2 for value in xs)
    if sxx == 0:
        return None
    a_ms = sum(
        (x - mean_x) * (y - mean_y)
        for x, y in zip(xs, ys)
    ) / sxx
    b_ms = mean_y - a_ms * mean_x
    if a_ms <= 0:
        return None
    residuals = [
        value - (a_ms / ranks + b_ms)
        for ranks, value in clean
    ]
    rmse_ms = math.sqrt(
        sum(value * value for value in residuals) / len(residuals)
    )
    return {"a_ms": a_ms, "b_ms": b_ms, "rmse_ms": rmse_ms}


ACCELERATOR_SLOPE_MIN_FRACTION = 0.05
ACCELERATOR_SLOPE_MIN_R2 = 0.95
ACCELERATOR_CONTENTION_RATIO = 1.15


def uncontended_accelerator_points(points):
    """Keep only rank counts where the accelerator kept its cores.

    The accelerator peer's own uncoupled solver interval does not depend
    on how many ranks the CPU peer runs — it is the same physics either
    way — so an inflated one means its host thread lost a core to the CPU
    peer, not that the coupling path grew. Fitting G(n) across that
    boundary reads a step as a slope and invents an optimum below the
    true one: the Couette reference sweep spans the 8-rank P-core knee,
    where the accelerator's solver interval jumps by 1.5x, and keeping
    those points drags the pick from 4 down to 3.

    Points without a solver interval cannot be screened and are kept, so
    a case whose logs lack the uncoupled section behaves as before.
    """
    solvers = [
        solver_ms
        for _, _, solver_ms in points
        if _is_finite(solver_ms) and solver_ms > 0
    ]
    if not solvers:
        return points
    floor = min(solvers)
    return [
        (n, active_ms, solver_ms)
        for n, active_ms, solver_ms in points
        if not (_is_finite(solver_ms) and solver_ms > 0)
        or solver_ms <= floor * ACCELERATOR_CONTENTION_RATIO
    ]


def fit_accelerator_level(points):
    """Fit the accelerator's active service as G(n) = g0 + g1 * n.

    The accelerator peer is flat in the CPU rank count until its MUI
    service starts to feel the peer partition count, so at the rank
    counts a small case probes, the slope is indistinguishable from probe
    noise. A spurious positive slope invents an interior optimum, so the
    slope has to earn belief: three distinct rank counts to draw a line
    through noise at all, a positive sign, a rise across the probed range
    exceeding ACCELERATOR_SLOPE_MIN_FRACTION of the level, and a fit that
    actually explains that rise (R^2 >= ACCELERATOR_SLOPE_MIN_R2).

    The R^2 bar is what separates growth from a single bad measurement.
    A step — two equal values and one jump — is the failure mode that
    matters, because a busy host inflates one probe's MUI service without
    touching its solver interval, and a step at either end of three
    equally spaced counts has R^2 = 0.75 exactly, whatever the step size.
    Any threshold above 0.75 rejects all of them; a genuine trend fits.
    """
    clean = [
        (n, value)
        for n, value, _ in uncontended_accelerator_points(points)
        if isinstance(n, int)
        and n > 0
        and _is_finite(value)
        and value > 0
    ]
    if not clean:
        return None
    level = _median([value for _, value in clean])
    if level is None:
        return None
    flat = {
        "g0_ms": level,
        "g1_ms_per_rank": 0.0,
        "gpu_active_ms": level,
        "sloped": False,
        "rmse_ms": math.sqrt(
            sum((value - level) ** 2 for _, value in clean) / len(clean)
        ),
    }
    distinct = sorted({n for n, _ in clean})
    if len(distinct) < 3:
        return flat
    mean_n = sum(n for n, _ in clean) / len(clean)
    mean_y = sum(value for _, value in clean) / len(clean)
    snn = sum((n - mean_n) ** 2 for n, _ in clean)
    if snn == 0:
        return flat
    g1_ms = sum(
        (n - mean_n) * (value - mean_y) for n, value in clean
    ) / snn
    g0_ms = mean_y - g1_ms * mean_n
    if g1_ms * (distinct[-1] - distinct[0]) < (
        ACCELERATOR_SLOPE_MIN_FRACTION * level
    ):
        return flat
    ss_total = sum((value - mean_y) ** 2 for _, value in clean)
    ss_residual = sum(
        (value - (g0_ms + g1_ms * n)) ** 2 for n, value in clean
    )
    if ss_total <= 0 or 1.0 - ss_residual / ss_total < (
        ACCELERATOR_SLOPE_MIN_R2
    ):
        return flat
    return {
        "g0_ms": g0_ms,
        "g1_ms_per_rank": g1_ms,
        "gpu_active_ms": level,
        "sloped": True,
        "rmse_ms": math.sqrt(
            sum(
                (value - (g0_ms + g1_ms * n)) ** 2
                for n, value in clean
            )
            / len(clean)
        ),
    }


def _as_level(level):
    """Accept either a fitted level dict or a constant accelerator G."""
    if isinstance(level, dict):
        return level
    return {
        "g0_ms": float(level),
        "g1_ms_per_rank": 0.0,
        "gpu_active_ms": float(level),
        "sloped": False,
        "rmse_ms": 0.0,
    }


def _exact_crossing(a_ms, b_ms, g0_ms, g1_ms):
    """Smallest positive n where the two peers' active service meets."""
    if g1_ms <= 0:
        return a_ms / (g0_ms - b_ms) if g0_ms > b_ms else None
    # a/n + b = g0 + g1 n  ->  g1 n^2 + (g0 - b) n - a = 0, and with
    # a > 0 the discriminant is positive, so a crossing always exists.
    offset = g0_ms - b_ms
    root = (
        -offset + math.sqrt(offset * offset + 4.0 * g1_ms * a_ms)
    ) / (2.0 * g1_ms)
    return root if root > 0 else None


def model_select(fit, level, max_cpu_ranks, tolerance):
    """Closed-form rank pick from the active-service model.

    The coupled cycle is modeled per exchange as

        T(n) = max(cpu_active(n), gpu_active(n))
             = max(a/n + b, g0 + g1 n)

    where a/n + b is the CPU peer's active-service fit and g0 + g1 n the
    accelerator's. With g1 = 0 -- the small-case default, and what the
    Couette and Poiseuille references measure -- T is non-increasing and
    the pick is the smallest count that reaches the accelerator's pace.
    With g1 > 0 the accelerator's MUI service grows with the peer
    partition count, T has a genuine interior minimum, and
    over-allocation is predicted rather than merely warned about after
    the fact. In both cases the pick is the smallest integer count whose
    predicted time is within the tolerance of the predicted minimum over
    the budget -- the same preference rule the measured selection uses.
    """
    level = _as_level(level)
    a_ms, b_ms = fit["a_ms"], fit["b_ms"]
    g0_ms, g1_ms = level["g0_ms"], level["g1_ms_per_rank"]
    exact = _exact_crossing(a_ms, b_ms, g0_ms, g1_ms)
    predicted = {
        n: max(a_ms / n + b_ms, g0_ms + g1_ms * n)
        for n in range(1, max_cpu_ranks + 1)
    }
    best_ms = min(predicted.values())
    pick = min(
        n
        for n, value in predicted.items()
        if value <= best_ms * (1 + tolerance)
    )
    return {
        "a_ms": a_ms,
        "b_ms": b_ms,
        "rmse_ms": fit["rmse_ms"],
        "gpu_active_ms": level["gpu_active_ms"],
        "g0_ms": g0_ms,
        "g1_ms_per_rank": g1_ms,
        "accelerator_sloped": level["sloped"],
        "accelerator_rmse_ms": level["rmse_ms"],
        "exact_balance_ranks": exact,
        "model_cpu_ranks": pick,
        "predicted_coupled_ms": predicted[pick],
        "tolerance_fraction": tolerance,
        "max_cpu_ranks": max_cpu_ranks,
        # The budget truncated the model optimum: either the accelerator
        # never becomes the pacing peer (exact is None) or balance needs
        # more CPU ranks than the allocation offers.
        "budget_limited": exact is None or exact > max_cpu_ranks,
    }


def compute_model(probes, max_cpu_ranks, tolerance):
    """Fit both peers' active service and select in closed form.

    Unlike the solver-balance diagnostic, this fits **active service**
    (coupled loop minus barrier wait) for both peers: the CPU curve
    a/n + b absorbs the CPU-side coupling tax into b, and the accelerator
    level g0 + g1 n includes its host/MUI service. Fitting solver time
    instead would balance quantities the coupled application never waits
    on. Returns None when fewer than two distinct rank counts are usable.
    """
    rows = aggregate_probes(probes)
    fit = fit_strong_scaling(
        [
            (row["cpu_ranks"], row["cpu"]["active_service_ms"])
            for row in rows
        ]
    )
    level = fit_accelerator_level(
        [
            (
                row["cpu_ranks"],
                row["gpu"]["active_service_ms"],
                row["gpu"]["co_resident_solver_ms"],
            )
            for row in rows
        ]
    )
    if fit is None or level is None:
        return None
    return model_select(fit, level, max_cpu_ranks, tolerance)


def attach_model_measurement(model, probes, deviation_warning=0.05):
    """Compare the model prediction against the measured confirmation.

    Two separate checks: the absolute prediction error is informational
    (the accelerator's active service varies mildly with the rank count,
    so a few percent is expected), while a ranking violation — the pick
    measuring worse than another probed count — means something outside
    the model, such as host-core contention, and invalidates the pick.
    """
    rows = aggregate_probes(probes)
    row = next(
        (
            row
            for row in rows
            if row["cpu_ranks"] == model["model_cpu_ranks"]
        ),
        None,
    )
    measured = row["coupled_ms"] if row else None
    model["measured_coupled_ms"] = measured
    model["confirmed"] = measured is not None
    error = (
        (measured - model["predicted_coupled_ms"])
        / model["predicted_coupled_ms"]
        if measured is not None
        else None
    )
    model["prediction_error_fraction"] = error
    model["prediction_error_notable"] = (
        error is not None and abs(error) > deviation_warning
    )
    best_ms = min(row["coupled_ms"] for row in rows)
    model["measured_best_ms"] = best_ms
    model["model_deviation_warning"] = (
        measured is not None
        and measured > best_ms * (1 + deviation_warning)
    )
    return model


def scout_rank_estimate(probe):
    """Lower-bound balance estimate from a single cheap probe.

    W = cpu_active * n is the CPU peer's whole active work per exchange.
    Dividing by the accelerator's active service gives n_hat, which sits
    below the true balance point a/(G - b) on both counts: W overstates
    the parallel part a by b * n, and G overstates the target G - b. It
    places the bracket and is never the answer, so underestimating is the
    safe direction -- the bracket then straddles the region where b is a
    first-order term and can actually be fitted.
    """
    if not probe.get("ok"):
        return None
    cpu_active = _nested(probe.get("cpu", {}), "active_service_ms")
    gpu_active = _nested(probe.get("gpu", {}), "active_service_ms")
    if not (_is_finite(cpu_active) and _is_finite(gpu_active)):
        return None
    if cpu_active <= 0 or gpu_active <= 0:
        return None
    return cpu_active * int(probe["cpu_ranks"]) / gpu_active


def plan_model_bracket(n_hat, max_cpu_ranks):
    """Two rank counts straddling the estimate, spaced for the 1/n fit.

    Probing {1, 2, 4} to predict a three-digit optimum cannot work. The
    pick is a/(G - b), so at large n it is governed by b -- but b is the
    residue left after subtracting a/n, and at small n that is the
    difference of large numbers with no usable precision left in it. The
    n = 1 probe is also the longest in the plan, since probe wall time
    scales as a/n. The bracket goes at n_hat and half of it instead,
    where a/n and b are the same order and the probes are short.
    """
    upper = min(max_cpu_ranks, max(2, math.ceil(n_hat)))
    lower = max(1, min(upper - 1, math.ceil(n_hat / 2.0)))
    return sorted({lower, upper})


def _describe_model(model):
    level = (
        f"{model['g0_ms']:.2f} + {model['g1_ms_per_rank']:.4f}*n"
        if model["accelerator_sloped"]
        else f"{model['gpu_active_ms']:.2f}"
    )
    return (
        f"cpu_active(n) = {model['a_ms']:.2f}/n + {model['b_ms']:.2f}, "
        f"accelerator active {level} -> pick "
        f"{model['model_cpu_ranks']}"
    )


def _run_scout(case, args, max_cpu_ranks, output_dir):
    """One short probe whose only job is to place the bracket."""
    cpu_ranks = max(1, min(args.scout_ranks, max_cpu_ranks))
    cycles = max(1, args.scout_cycles)
    print(
        f"  scout {case['cpu_rank_env']}={cpu_ranks} "
        f"({cycles} exchanges, planning only)",
        flush=True,
    )
    probe_dir = output_dir / "scout" / f"n{cpu_ranks:03d}"
    try:
        probe = run_probe(case, args, cpu_ranks, probe_dir, cycles=cycles)
    except ProbeError as exc:
        probe = {"cpu_ranks": cpu_ranks, "ok": False, "error": str(exc)}
    estimate = scout_rank_estimate(probe)
    if probe.get("ok"):
        print(
            f"    cpu_active={probe['cpu']['active_service_ms']:.3f} ms "
            "accelerator_active="
            f"{probe['gpu']['active_service_ms']:.3f} ms"
        )
    else:
        print(f"    FAILED: {probe.get('error', 'unknown')}")
    return {
        "cpu_ranks": cpu_ranks,
        "cycles": cycles,
        "ok": bool(probe.get("ok")),
        "error": probe.get("error"),
        "output_dir": str(probe_dir),
        "estimated_balance_ranks": estimate,
        "gpu_active_ms": _nested(probe.get("gpu", {}), "active_service_ms"),
    }, estimate


def run_model_suite(case, args, initial_ranks, output_dir):
    """Scout the scale, fit on a bracket around it, confirm the pick.

    Cost is one cheap scout plus the two bracket probes plus at most
    ``--model-iterations`` confirmations -- independent of where the
    optimum lies. The doubling search instead costs one probe per octave
    and spends nearly all of its wall time at the small rank counts it
    will not recommend, because probe time scales as a/n.

    The measured selection over everything probed stays the
    recommendation of record; the model contributes the bracket, the pick
    to confirm, and the b handoff for the online monitor. Scout probes
    are deliberately kept out of ``probes``: they are shorter than the
    real probes, and mixing probe lengths inside one median would let
    planning noise into the recommendation.
    """
    probes = []
    max_cpu_ranks = args.max_total_ranks - args.gpu_ranks
    ranks = [n for n in initial_ranks if n <= max_cpu_ranks]
    scout = None
    if args.scout:
        scout, estimate = _run_scout(case, args, max_cpu_ranks, output_dir)
        if estimate is None:
            print("    scout unusable; keeping the default bracket")
        else:
            ranks = plan_model_bracket(estimate, max_cpu_ranks)
            print(
                f"    n_hat={estimate:.1f} -> bracket "
                + ", ".join(str(n) for n in ranks)
            )

    for cpu_ranks in ranks:
        _run_coupled_repetitions(
            case, args, cpu_ranks, args.repetitions, output_dir, probes
        )
    model = compute_model(probes, max_cpu_ranks, args.tolerance)
    if model is None:
        print(
            "  model fit unavailable; keeping the measured selection "
            "over the probed bracket"
        )
        return probes, None

    target = max(3, args.repetitions) if args.verify else args.repetitions
    refits = 0
    for _ in range(max(0, args.model_iterations) + 1):
        print(f"  model: {_describe_model(model)}")
        pick = model["model_cpu_ranks"]
        if _successful_repetitions(probes, pick) >= target:
            break
        _run_coupled_repetitions(
            case, args, pick, target, output_dir, probes
        )
        # The confirmation is a third point in 1/n: refitting on it is a
        # secant correction, which is why one iteration is normally
        # enough even when the bracket was placed badly.
        refit = compute_model(probes, max_cpu_ranks, args.tolerance)
        if refit is None:
            break
        refits += 1
        moved = refit["model_cpu_ranks"] != pick
        model = refit
        if not moved:
            break

    if scout:
        # The scout runs before anything is known about the host, so it
        # can itself land past the contention knee — which inflates its
        # accelerator service and shrinks n_hat. The bracket probes give
        # the first uncontended reading to check it against.
        floor = _median(
            [
                row["gpu"]["active_service_ms"]
                for row in aggregate_probes(probes)
                if row["cpu_ranks"] in ranks
            ]
        )
        scout["contended"] = bool(
            _is_finite(scout.get("gpu_active_ms"))
            and _is_finite(floor)
            and scout["gpu_active_ms"]
            > floor * ACCELERATOR_CONTENTION_RATIO
        )
        if scout["contended"]:
            print(
                f"  note: the {scout['cpu_ranks']}-rank scout measured "
                f"{scout['gpu_active_ms']:.1f} ms accelerator service "
                f"against {floor:.1f} ms in the bracket — it ran past "
                "the host-contention knee, so n_hat was low; lower "
                "--scout-ranks"
            )
    model["scout"] = scout
    model["bracket_cpu_ranks"] = ranks
    model["refits"] = refits
    model["pick_unconfirmed"] = (
        _successful_repetitions(probes, model["model_cpu_ranks"]) < target
    )
    if model["pick_unconfirmed"]:
        print(
            f"  model pick {model['model_cpu_ranks']} still unconfirmed "
            f"after {args.model_iterations} correction(s); the measured "
            "selection stands"
        )
    return probes, model


def _median(values):
    clean = [value for value in values if _is_finite(value)]
    return statistics.median(clean) if clean else None


def _median_absolute_deviation(values):
    clean = [value for value in values if _is_finite(value)]
    if not clean:
        return None
    center = statistics.median(clean)
    return statistics.median(abs(value - center) for value in clean)


def _nested(peer, key):
    value = peer.get(key) if isinstance(peer, dict) else None
    return value if _is_finite(value) else None


def aggregate_probes(probes):
    """Aggregate repetitions by CPU rank without discarding raw records."""
    grouped = {}
    for probe in probes:
        if (
            probe.get("ok")
            and _is_finite(probe.get("coupled_ms"))
            and probe["coupled_ms"] > 0
        ):
            grouped.setdefault(int(probe["cpu_ranks"]), []).append(probe)

    rows = []
    peer_keys = (
        "co_resident_solver_ms",
        "active_service_ms",
        "wait_ms",
        "wait_fraction",
        "coupling_tax_estimate_ms",
        "coupling_tax_fraction",
        "mui_work_ms",
        "mui_work_fraction",
    )
    for ranks, repetitions in sorted(grouped.items()):
        coupled = [probe.get("coupled_ms") for probe in repetitions]
        valid_coupled = [value for value in coupled if _is_finite(value)]
        row = {
            "cpu_ranks": ranks,
            "repetitions": len(repetitions),
            "coupled_ms": _median(coupled),
            "coupled_mad_ms": _median_absolute_deviation(coupled),
            "coupled_min_ms": min(valid_coupled),
            "coupled_max_ms": max(valid_coupled),
            "sources": [],
        }
        for peer_name in ("cpu", "gpu"):
            row[peer_name] = {
                key: _median(
                    [
                        _nested(probe.get(peer_name, {}), key)
                        for probe in repetitions
                    ]
                )
                for key in peer_keys
            }
            row["sources"].extend(
                {
                    "peer": peer_name,
                    "log": probe.get(peer_name, {}).get("source_log"),
                }
                for probe in repetitions
                if probe.get(peer_name, {}).get("source_log")
            )
        rows.append(row)
    return rows


def _interpolated_crossing(capacity_rows):
    for left, right in zip(capacity_rows, capacity_rows[1:]):
        left_delta = left["cpu_solver_ms"] - left["gpu_solver_ms"]
        right_delta = right["cpu_solver_ms"] - right["gpu_solver_ms"]
        if left_delta == 0:
            return float(left["cpu_ranks"])
        if left_delta * right_delta < 0:
            span = right["cpu_ranks"] - left["cpu_ranks"]
            fraction = left_delta / (left_delta - right_delta)
            return left["cpu_ranks"] + fraction * span
    if capacity_rows and (
        capacity_rows[-1]["cpu_solver_ms"]
        == capacity_rows[-1]["gpu_solver_ms"]
    ):
        return float(capacity_rows[-1]["cpu_ranks"])
    return None


def recommend(
    probes, tolerance=0.02, max_total_ranks=None, gpu_ranks=1
):
    """Select the production rank count and the solver-balance diagnostic."""
    measurements = aggregate_probes(probes)
    if not measurements:
        raise ProbeError("no successful probes")

    capacity_rows = []
    for row in measurements:
        cpu_ms = row["cpu"]["co_resident_solver_ms"]
        gpu_ms = row["gpu"]["co_resident_solver_ms"]
        if cpu_ms is None or gpu_ms is None:
            continue
        capacity_rows.append(
            {
                "cpu_ranks": row["cpu_ranks"],
                "cpu_solver_ms": cpu_ms,
                "gpu_solver_ms": gpu_ms,
                "relative_gap": (
                    abs(cpu_ms - gpu_ms) / max(cpu_ms, gpu_ms)
                ),
            }
        )
    solver_choice = (
        min(
            capacity_rows,
            key=lambda row: (row["relative_gap"], row["cpu_ranks"]),
        )
        if capacity_rows
        else None
    )
    capacity_fit = fit_strong_scaling(
        [
            (row["cpu_ranks"], row["cpu_solver_ms"])
            for row in capacity_rows
        ]
    )

    best_ms = min(row["coupled_ms"] for row in measurements)
    eligible = [
        row
        for row in measurements
        if row["coupled_ms"] <= best_ms * (1 + tolerance)
    ]
    production_choice = min(eligible, key=lambda row: row["cpu_ranks"])
    overlap = False
    for index, left in enumerate(eligible):
        for right in eligible[index + 1:]:
            if (
                left["coupled_min_ms"] <= right["coupled_max_ms"]
                and right["coupled_min_ms"] <= left["coupled_max_ms"]
            ):
                overlap = True
    # Any near-optimal candidate below three repetitions marks the decision
    # ambiguous, including a lone winner measured once.
    insufficient_repetitions = any(
        row["repetitions"] < 3 for row in eligible
    )
    ambiguous = overlap or insufficient_repetitions

    rank_budget = None
    if max_total_ranks is not None:
        rank_budget = max_total_ranks - gpu_ranks
    return {
        "solver_balance_ranks": (
            solver_choice["cpu_ranks"]
            if solver_choice is not None
            else None
        ),
        "interpolated_solver_balance_ranks": (
            _interpolated_crossing(capacity_rows)
        ),
        "production_optimal_ranks": production_choice["cpu_ranks"],
        # Compatibility alias: it always means the production choice.
        "recommended_cpu_ranks": production_choice["cpu_ranks"],
        "measured_minimum_coupled_ms": best_ms,
        "selected_coupled_ms": production_choice["coupled_ms"],
        "tolerance_fraction": tolerance,
        "near_optimal_ranks": [
            row["cpu_ranks"] for row in eligible
        ],
        "timing_ranges_overlap": overlap,
        "insufficient_near_optimal_repetitions": (
            insufficient_repetitions
        ),
        "decision_ambiguous": ambiguous,
        "max_cpu_ranks": rank_budget,
        "capacity": {
            "kind": "preliminary_co_resident",
            "candidates": capacity_rows,
            "cpu_fit": capacity_fit,
        },
        "production_candidates": measurements,
    }


def classify_bottleneck(recommendation):
    """Classify residual idle at the measured production allocation."""
    chosen_ranks = recommendation["production_optimal_ranks"]
    rows = recommendation["production_candidates"]
    chosen = next(
        row for row in rows if row["cpu_ranks"] == chosen_ranks
    )
    cpu = chosen["cpu"]
    gpu = chosen["gpu"]
    cpu_wait = cpu["wait_fraction"]
    gpu_wait = gpu["wait_fraction"]
    gpu_tax = gpu["coupling_tax_fraction"]
    gpu_mui = gpu["mui_work_fraction"]
    cpu_solver = cpu["co_resident_solver_ms"]
    gpu_solver = gpu["co_resident_solver_ms"]

    if (
        gpu_tax is not None
        and gpu_tax >= 0.25
        and (
            (gpu_mui is not None and gpu_mui >= 0.15)
            or (
                gpu_solver is not None
                and gpu["active_service_ms"] >= 1.5 * gpu_solver
            )
        )
    ):
        primary = "gpu_host_mui"
    elif (
        cpu_wait is not None
        and gpu_wait is not None
        and max(cpu_wait, gpu_wait) <= 0.05
    ):
        primary = "balanced"
    elif cpu_solver is not None and gpu_solver is not None:
        primary = (
            "cpu_solver" if cpu_solver > gpu_solver else "gpu_solver"
        )
    else:
        primary = "uncertain"

    warnings = []
    for row in rows:
        if row["cpu_ranks"] <= chosen_ranks:
            continue
        row_cpu_solver = row["cpu"]["co_resident_solver_ms"]
        if (
            cpu_solver is not None
            and row_cpu_solver is not None
            and row_cpu_solver < cpu_solver
            and row["coupled_ms"] > chosen["coupled_ms"] * 1.05
        ):
            warnings.append("communication_growth")
            break

    waits = [
        value for value in (cpu_wait, gpu_wait) if value is not None
    ]
    return {
        "bottleneck": primary,
        "warnings": warnings,
        "chosen_cpu_ranks": chosen_ranks,
        "cpu_wait_fraction": cpu_wait,
        "gpu_wait_fraction": gpu_wait,
        "arrival_imbalance_fraction": max(waits) if waits else None,
        "gpu_coupling_tax_fraction": gpu_tax,
        "gpu_coupling_tax_estimate_ms": (
            gpu["coupling_tax_estimate_ms"]
        ),
        "gpu_mui_work_fraction": gpu_mui,
        "gpu_mui_work_ms": gpu["mui_work_ms"],
        "gpu_fetch_ms": None,
        "note": (
            "Coupling tax is estimated as accelerator active service minus "
            "its preliminary co-resident uncoupled solver interval."
        ),
    }


def _attach_phase_diagnostics(diagnosis, probes):
    chosen = diagnosis["chosen_cpu_ranks"]
    fetch_values = []
    for probe in probes:
        if probe.get("ok") and int(probe["cpu_ranks"]) == chosen:
            fetch = (
                probe.get("gpu", {})
                .get("mui_phase_ms", {})
                .get("fetch")
            )
            if _is_finite(fetch):
                fetch_values.append(fetch)
    diagnosis["gpu_fetch_ms"] = _median(fetch_values)


def fmt_ms(value):
    return "-" if value is None else f"{value:.3f}"


def fmt_fraction(value):
    return "-" if value is None else f"{100.0 * value:.1f}%"


def _report_link(path, report_dir, label):
    if not path:
        return "-"
    try:
        target = os.path.relpath(path, report_dir)
    except ValueError:
        target = path
    return f"[{label}]({Path(target).as_posix()})"


def write_report(
    case_name, case, args, probes, rec, diagnosis, output_dir
):
    report = output_dir / "report.md"
    lines = [
        f"# Autotune report: {case_name}",
        "",
        f"Generated {time.strftime('%Y-%m-%d %H:%M:%S')} on "
        f"{os.uname().nodename} ({os.cpu_count()} logical CPUs).",
        "",
        "Per-exchange times are milliseconds. Active service is coupled "
        "loop time minus MUI barrier wait; it includes solver work, fixes, "
        "MUI, communication, and synchronization and is not raw compute. "
        "All coupled exchanges after equilibration are measured.",
        "",
        "The uncoupled columns come from the pre-coupling equilibration "
        "sections of the two co-launched peers. They are co-resident solver "
        "capacity measured at no extra probe cost.",
        "",
        f"| {case['cpu_rank_env']} | reps | coupled median | "
        "CPU uncoupled | CPU active | CPU wait | accelerator uncoupled | "
        "accelerator active | accelerator wait | sources |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | "
        "---: | :-- |",
    ]
    aggregate = aggregate_probes(probes)
    by_rank = {row["cpu_ranks"]: row for row in aggregate}
    ranks = sorted(
        {
            int(probe["cpu_ranks"])
            for probe in probes
            if "cpu_ranks" in probe
        }
    )
    for rank in ranks:
        row = by_rank.get(rank)
        if row is None:
            failed = [
                probe
                for probe in probes
                if int(probe["cpu_ranks"]) == rank
            ]
            error = "; ".join(
                probe.get("error", "unknown") for probe in failed
            )
            lines.append(
                f"| {rank} | - | - | - | - | - | - | - | - | "
                f"FAILED: {error} |"
            )
            continue
        links = []
        for index, source in enumerate(row["sources"], 1):
            label = f"{source['peer']}{index}"
            links.append(
                _report_link(source["log"], output_dir, label)
            )
        lines.append(
            f"| {rank} | {row['repetitions']} | "
            f"{fmt_ms(row['coupled_ms'])} | "
            f"{fmt_ms(row['cpu']['co_resident_solver_ms'])} | "
            f"{fmt_ms(row['cpu']['active_service_ms'])} | "
            f"{fmt_fraction(row['cpu']['wait_fraction'])} | "
            f"{fmt_ms(row['gpu']['co_resident_solver_ms'])} | "
            f"{fmt_ms(row['gpu']['active_service_ms'])} | "
            f"{fmt_fraction(row['gpu']['wait_fraction'])} | "
            f"{' '.join(links)} |"
        )
    lines += ["", "## Recommendation", ""]

    lines += [
        "Measured production-optimal ranks: "
        f"**{rec['production_optimal_ranks']}** at "
        f"{rec['selected_coupled_ms']:.3f} ms/exchange. The selection "
        "uses the smallest measured rank count within "
        f"{100 * rec['tolerance_fraction']:.1f}% of the measured minimum. "
        "This is the production allocation; every other number in this "
        "report is diagnosis.",
        "",
        "| CPU ranks | coupled median | MAD | min | max | selected |",
        "| ---: | ---: | ---: | ---: | ---: | :-- |",
    ]
    for row in rec["production_candidates"]:
        selected = (
            "production optimum"
            if row["cpu_ranks"] == rec["production_optimal_ranks"]
            else ""
        )
        lines.append(
            f"| {row['cpu_ranks']} | {fmt_ms(row['coupled_ms'])} | "
            f"{fmt_ms(row['coupled_mad_ms'])} | "
            f"{fmt_ms(row['coupled_min_ms'])} | "
            f"{fmt_ms(row['coupled_max_ms'])} | {selected} |"
        )
    if rec["decision_ambiguous"]:
        lines += [
            "",
            "Warning: near-optimal candidates are not statistically "
            "separated by the available repetitions. Use --verify or a "
            "longer probe before treating this as a reference-quality "
            "allocation.",
        ]

    model = rec.get("model")
    if model is not None:
        lines += [
            "",
            "## Model-based selection",
            "",
            "The coupled cycle is modeled as "
            "T(n) = max(a/n + b, g0 + g1*n) over **active service** — "
            "the CPU fit absorbs the CPU-side coupling tax into b, and "
            "the accelerator level includes its host/MUI work. Fitting "
            "solver time instead would balance quantities the coupled "
            "loop never waits on.",
            "",
            f"- CPU active-service fit: {model['a_ms']:.3f}/n + "
            f"{model['b_ms']:.3f} ms (RMSE {model['rmse_ms']:.3f})",
            "- Accelerator active service: "
            + (
                f"{model['g0_ms']:.3f} + "
                f"{model['g1_ms_per_rank']:.4f}*n ms/exchange — it grows "
                "with the CPU rank count, so the model has an interior "
                "optimum and over-allocation is predicted, not just "
                "warned about"
                if model.get("accelerator_sloped")
                else f"{model['gpu_active_ms']:.3f} ms/exchange, flat in "
                "n over the probed range"
            )
            + f" (RMSE {model.get('accelerator_rmse_ms', 0.0):.3f})",
            "- Exact balance n*: "
            + (
                f"{model['exact_balance_ranks']:.2f}"
                if model["exact_balance_ranks"] is not None
                else "unreachable within this budget"
            ),
            f"- Model pick: **{model['model_cpu_ranks']}** CPU ranks, "
            f"predicted {model['predicted_coupled_ms']:.3f} ms/exchange, "
            + (
                f"measured {model['measured_coupled_ms']:.3f} "
                f"({100 * model['prediction_error_fraction']:+.1f}%)"
                if model["confirmed"]
                else "not measured"
            ),
        ]
        scout = model.get("scout")
        if scout:
            lines.append(
                f"- Scouted from one {scout['cpu_ranks']}-rank, "
                f"{scout['cycles']}-exchange probe: "
                + (
                    "n_hat = "
                    f"{scout['estimated_balance_ranks']:.1f}"
                    if scout.get("estimated_balance_ranks") is not None
                    else "unusable, default bracket kept"
                )
                + (
                    " (scout was host-contended, so n_hat reads low — "
                    "lower --scout-ranks)"
                    if scout.get("contended")
                    else ""
                )
                + "; bracket "
                + ", ".join(
                    str(n) for n in model.get("bracket_cpu_ranks", [])
                )
                + f"; {model.get('refits', 0)} secant refit(s)."
            )
        if model.get("pick_unconfirmed"):
            lines.append(
                "- Warning: the model pick was never measured at full "
                "probe length (the correction budget ran out). Raise "
                "--model-iterations or probe it explicitly with --ranks "
                "before trusting it."
            )
        if model["budget_limited"]:
            lines.append(
                "- The rank budget truncates the model optimum; the "
                "coupled time is still CPU-paced at the largest "
                "affordable count."
            )
        if model["model_deviation_warning"]:
            lines.append(
                "- Warning: the pick measures worse than another probed "
                "count. Something outside the a/n + b model (for example "
                "host-core contention above the physical core count) is "
                "active at this rank count; rerun without --model for a "
                "full measured sweep."
            )
        elif model["prediction_error_notable"]:
            lines.append(
                "- Note: the absolute prediction misses the measurement "
                f"by {100 * model['prediction_error_fraction']:+.1f}% "
                "(accelerator active service varies mildly with the rank "
                "count), but the pick is still the measured best."
            )
        handoff = f"`--b-ms {model['b_ms']:.2f}`"
        if model.get("accelerator_sloped"):
            handoff += (
                " `--g1-ms-per-rank "
                f"{model['g1_ms_per_rank']:.4f}`"
            )
        lines.append(
            "- Online monitoring handoff: pass "
            + handoff
            + " to mscouple/monitor.py and mscouple/controller.py so the "
            "live n*(L) inverts this same fit."
        )

    lines += ["", "## Solver-balance diagnostic", ""]
    solver_ranks = rec["solver_balance_ranks"]
    if solver_ranks is None:
        lines.append(
            "A solver-balance rank count is unavailable because these "
            "probes contain no uncoupled co-resident section."
        )
    else:
        lines.append(
            f"Co-resident solver-balance ranks: **{solver_ranks}**. This "
            "is capacity information only — the coupled selection above "
            "never uses it, and the two must not be conflated."
        )
        crossing = rec["interpolated_solver_balance_ranks"]
        if crossing is not None:
            lines.append(
                "The measured CPU and accelerator curves cross at about "
                f"{crossing:.2f} CPU ranks by linear interpolation."
            )
    fit = rec["capacity"]["cpu_fit"]
    if fit is not None:
        lines.append(
            "CPU uncoupled strong-scaling fit: solver_ms(n) = "
            f"{fit['a_ms']:.3f}/n + {fit['b_ms']:.3f} "
            f"(RMSE {fit['rmse_ms']:.3f} ms)."
        )

    lines += ["", "## Residual idle and bottleneck", ""]
    lines.extend(
        [
            "- CPU barrier-wait fraction: "
            f"{fmt_fraction(diagnosis['cpu_wait_fraction'])}",
            "- Accelerator barrier-wait fraction: "
            f"{fmt_fraction(diagnosis['gpu_wait_fraction'])}",
            "- Accelerator coupling-tax estimate: "
            f"{fmt_ms(diagnosis['gpu_coupling_tax_estimate_ms'])} "
            "ms/exchange "
            f"({fmt_fraction(diagnosis['gpu_coupling_tax_fraction'])} "
            "of coupled time)",
            "- Timed accelerator MUI work: "
            f"{fmt_ms(diagnosis['gpu_mui_work_ms'])} ms/exchange "
            f"({fmt_fraction(diagnosis['gpu_mui_work_fraction'])})",
            "- Accelerator MUI fetch: "
            f"{fmt_ms(diagnosis['gpu_fetch_ms'])} ms/exchange",
            f"- Primary bottleneck: **{diagnosis['bottleneck']}**",
        ]
    )
    if diagnosis["warnings"]:
        lines.append(
            f"- Secondary warnings: {', '.join(diagnosis['warnings'])}"
        )
    lines += [
        "",
        diagnosis["note"],
        "This estimate includes added host/fix/communication cost beyond "
        "the uncoupled solver interval. It is not a direct device-"
        "utilization measurement. Rank allocation can reduce arrival "
        "imbalance, but it cannot remove a tax-dominated host/MUI service "
        "path.",
        "",
        "## Production command",
        "",
        "~~~bash",
        f"{case['cpu_rank_env']}={rec['production_optimal_ranks']} "
        f"{case['gpu_rank_env']}={args.gpu_ranks} "
        f"bash {case['dir']}/{case['launcher']}",
        "~~~",
        "",
    ]
    report.write_text("\n".join(lines))
    return report


def runtime_metadata(case):
    try:
        cpuset = sorted(os.sched_getaffinity(0))
    except AttributeError:
        cpuset = None
    return {
        "hostname": os.uname().nodename,
        "logical_cpus": os.cpu_count(),
        "cpuset": cpuset,
        "launcher": str(
            (DEMO_ROOT / case["dir"] / case["launcher"]).resolve()
        ),
        "case_manifest": str(CASE_MANIFEST_PATH.resolve()),
        "case_manifest_sha256": CASE_MANIFEST_DIGEST,
    }


def write_events(output_dir, probes):
    """Write one compact JSON-lines event per probe repetition."""
    events = [
        {
            "phase": "allocate",
            "kind": "coupled",
            "cpu_ranks": probe.get("cpu_ranks"),
            "gpu_ranks": probe.get("gpu_ranks"),
            "ok": probe.get("ok", False),
            "output_dir": probe.get("output_dir"),
            "coupled_ms": probe.get("coupled_ms"),
            "error": probe.get("error"),
        }
        for probe in probes
    ]
    (output_dir / "events.jsonl").write_text(
        "".join(json.dumps(event, default=str) + "\n" for event in events)
    )


def _resolve_output(args, case):
    if args.output:
        output_dir = Path(args.output)
        if not output_dir.is_absolute():
            output_dir = DEMO_ROOT / case["dir"] / output_dir
        return output_dir
    stamp = time.strftime("%Y%m%d_%H%M%S")
    return (
        DEMO_ROOT
        / case["dir"]
        / "results"
        / f"autotune_{stamp}"
    )


def _write_outputs(case_name, case, args, probes, source_json=None, model=None):
    output_dir = _resolve_output(args, case)
    if source_json and (
        (output_dir / "autotune.json").resolve()
        == Path(source_json).resolve()
    ):
        raise ProbeError("refusing to overwrite the retained input JSON")
    output_dir.mkdir(parents=True, exist_ok=True)

    rec = recommend(
        probes,
        tolerance=args.tolerance,
        max_total_ranks=args.max_total_ranks,
        gpu_ranks=args.gpu_ranks,
    )
    if model is not None:
        rec["model"] = attach_model_measurement(model, probes)
    diagnosis = classify_bottleneck(rec)
    _attach_phase_diagnostics(diagnosis, probes)
    summary = {
        "schema_version": 4,
        "case": case_name,
        "phase": "allocate",
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "metadata": runtime_metadata(case),
        "source_json": str(source_json) if source_json else None,
        "args": {
            key: value
            for key, value in vars(args).items()
            if not callable(value)
        },
        "probes": probes,
        "capacity_fit": rec["capacity"]["cpu_fit"],
        "recommendation": rec,
        "diagnosis": diagnosis,
    }
    (output_dir / "autotune.json").write_text(
        json.dumps(summary, indent=2, default=str) + "\n"
    )
    write_events(output_dir, probes)
    report = write_report(
        case_name, case, args, probes, rec, diagnosis, output_dir
    )
    return rec, diagnosis, report


def _parse_args():
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--case", default="md_dpd_couette", choices=sorted(CASES)
    )
    parser.add_argument(
        "--ranks",
        default="auto",
        help="coupled CPU rank list, or auto for the adaptive search",
    )
    parser.add_argument(
        "--cycles",
        type=int,
        default=300,
        help="measured coupled exchanges per probe",
    )
    parser.add_argument(
        "--equil-cycles",
        type=int,
        default=200,
        help="uncoupled equilibration cycles per probe",
    )
    parser.add_argument(
        "--repetitions",
        type=int,
        default=1,
        help="initial repetitions of each coupled candidate",
    )
    parser.add_argument("--gpu-ranks", type=int, default=1)
    parser.add_argument(
        "--max-total-ranks",
        type=int,
        default=os.cpu_count(),
        help="rank budget for CPU peer plus accelerator peer",
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=0.02,
        help="prefer fewer measured ranks within this fraction of optimum",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=1800,
        help="seconds per probe; the probe's process group is killed on expiry",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="output directory (default results/autotune_<timestamp>)",
    )
    parser.add_argument(
        "--model",
        action="store_true",
        help=(
            "fit T(n) = max(a/n + b, G) over the probed bracket and "
            "confirm the closed-form pick instead of sweeping"
        ),
    )
    parser.add_argument(
        "--scout-ranks",
        type=int,
        default=4,
        help=(
            "rank count for the --model scouting probe; it must stay "
            "below the host-contention knee (CPU ranks + accelerator "
            "host ranks <= performance cores), so raise it only for a "
            "system large enough that a 4-rank probe is too slow"
        ),
    )
    parser.add_argument(
        "--scout-cycles",
        type=int,
        default=50,
        help="exchanges in the --model scouting probe (planning only)",
    )
    parser.add_argument(
        "--no-scout",
        dest="scout",
        action="store_false",
        help=(
            "skip scouting and fit --model on the default {1,2,4} "
            "bracket; only sensible when the optimum is known to be small"
        ),
    )
    parser.add_argument(
        "--model-iterations",
        type=int,
        default=1,
        help=(
            "secant corrections allowed after the first --model "
            "confirmation probe"
        ),
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="repeat the best two coupled candidates at least three times",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the probe plan only",
    )
    parser.add_argument(
        "--from-json",
        type=Path,
        default=None,
        help="reanalyze retained autotune JSON without simulations",
    )
    return parser, parser.parse_args()


def main():
    parser, args = _parse_args()

    if args.from_json:
        try:
            initial = json.loads(args.from_json.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            parser.error(f"cannot read --from-json: {exc}")
        case_name = initial.get("case", args.case)
        if case_name not in CASES:
            parser.error(
                f"unsupported case in --from-json: {case_name}"
            )
        case = CASES[case_name]
        try:
            retained = load_existing_summary(args.from_json, case)
            model = (
                compute_model(
                    retained["probes"],
                    args.max_total_ranks - args.gpu_ranks,
                    args.tolerance,
                )
                if args.model
                else None
            )
            rec, diagnosis, report = _write_outputs(
                case_name,
                case,
                args,
                retained["probes"],
                source_json=args.from_json,
                model=model,
            )
        except ProbeError as exc:
            print(f"Reanalysis failed: {exc}", file=sys.stderr)
            return 1
        if args.model and rec.get("model"):
            model = rec["model"]
            print(
                f"Model pick: {model['model_cpu_ranks']} CPU ranks "
                f"(n* = "
                + (
                    f"{model['exact_balance_ranks']:.2f}"
                    if model["exact_balance_ranks"] is not None
                    else "budget-limited"
                )
                + f", predicted {model['predicted_coupled_ms']:.3f} "
                "ms/exchange)"
            )
        print(
            "Production optimum: "
            f"{rec['production_optimal_ranks']} CPU ranks; "
            "solver-balance diagnostic: "
            f"{rec['solver_balance_ranks']} CPU ranks"
        )
        print(f"Bottleneck: {diagnosis['bottleneck']}")
        print(f"Report: {report}")
        return 0

    case_name = args.case
    case = CASES[case_name]
    if not case["reference_tuning"]:
        reason = case.get(
            "disabled_reason", "reference tuning is disabled"
        )
        if args.dry_run:
            print(f"Case {case_name}: DISABLED - {reason}")
            return 0
        parser.error(f"{case_name} is disabled: {reason}")

    if args.tolerance < 0:
        parser.error("--tolerance must be non-negative")
    if (
        args.gpu_ranks < 1
        or args.max_total_ranks <= args.gpu_ranks
    ):
        parser.error(
            "rank budget must leave at least one CPU-peer rank"
        )
    if args.cycles < 1 or args.equil_cycles < 0:
        parser.error(
            "cycle counts must be positive, with non-negative equilibration"
        )
    if args.repetitions < 1:
        parser.error("repetition counts must be positive")

    max_cpu_ranks = args.max_total_ranks - args.gpu_ranks
    if args.ranks == "auto":
        coupled_ranks = initial_rank_bracket(max_cpu_ranks)
        adaptive = not args.model
    else:
        try:
            coupled_ranks = parse_rank_list(args.ranks, max_cpu_ranks)
        except ProbeError as exc:
            parser.error(str(exc))
        adaptive = False
        if not coupled_ranks:
            parser.error("no coupled rank count fits --max-total-ranks")
    if args.model and len(coupled_ranks) < 2:
        parser.error(
            "--model needs at least two distinct rank counts to fit"
        )

    output_dir = _resolve_output(args, case)
    print(
        f"Case {case_name}: "
        f"{case['gpu_rank_env']}={args.gpu_ranks}; coupled candidates "
        + (
            f"{coupled_ranks} with adaptive expansion"
            if adaptive
            else str(coupled_ranks)
            + (
                (
                    " (replaced by a scouted bracket)"
                    if args.scout
                    else ""
                )
                + " with model fit and confirmation"
                if args.model
                else ""
            )
        )
    )
    print(
        f"Probe length: equil={args.equil_cycles} uncoupled cycles, "
        f"measure={args.cycles} coupled exchanges"
    )
    print(f"Output: {output_dir}")
    if args.dry_run:
        for cpu_ranks in coupled_ranks:
            print(
                f"  coupled {case['cpu_rank_env']}={cpu_ranks} "
                f"x {args.repetitions}"
            )
        if args.model:
            if args.scout:
                print(
                    "  (scouted first: one "
                    f"{case['cpu_rank_env']}={args.scout_ranks} probe of "
                    f"{args.scout_cycles} exchanges places the bracket, "
                    "replacing the candidates listed above)"
                )
            print(
                "  then fit T(n) = max(a/n + b, g0 + g1*n) over active "
                "service, confirm the closed-form pick, and allow "
                f"{args.model_iterations} secant correction(s)"
            )
        elif adaptive:
            print(
                "  then double from the fastest edge, probe integer "
                "neighbors of the best count"
                + (", and verify the best two" if args.verify else "")
            )
        return 0

    model = None
    if args.model:
        probes, model = run_model_suite(
            case, args, coupled_ranks, output_dir
        )
    else:
        probes = run_allocation_suite(
            case, args, coupled_ranks, output_dir, adaptive
        )
    if not any(probe.get("ok") for probe in probes):
        print("All coupled probes failed; no recommendation.", file=sys.stderr)
        return 1
    try:
        rec, diagnosis, report = _write_outputs(
            case_name, case, args, probes, model=model
        )
    except ProbeError as exc:
        print(
            f"Unable to write recommendation: {exc}",
            file=sys.stderr,
        )
        return 1

    print()
    print(
        "Production optimum: "
        f"{rec['production_optimal_ranks']} CPU ranks "
        f"({rec['selected_coupled_ms']:.3f} ms/exchange); "
        "solver-balance diagnostic: "
        f"{rec['solver_balance_ranks']} CPU ranks"
    )
    if rec.get("model"):
        attached = rec["model"]
        print(
            f"Model pick: {attached['model_cpu_ranks']} CPU ranks, "
            f"predicted {attached['predicted_coupled_ms']:.3f} "
            "ms/exchange"
            + (
                f", measured {attached['measured_coupled_ms']:.3f} "
                f"({100 * attached['prediction_error_fraction']:+.1f}%)"
                if attached["confirmed"]
                else ""
            )
            + f"; online monitor --b-ms {attached['b_ms']:.2f}"
        )
        if attached["model_deviation_warning"]:
            print(
                "Warning: the pick measures worse than another probed "
                "count; rerun without --model for a full sweep."
            )
    print(f"Bottleneck: {diagnosis['bottleneck']}")
    print(f"Report: {report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
