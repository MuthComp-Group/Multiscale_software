#!/usr/bin/env python3
"""The static strong-scaling sweep of cluster/sweep.sh: one row per md rank count, and how md scales.

    python cluster/sweep_report.py cluster/results/sweep_<J> [more sweep directories]

Per count (run n<count>, one segment): the median over the aligned telemetry
windows after the first of the coupled step, md's busy time (step less its
wait for the GPU peer), the GPU peer's busy time and their waits, md's Pair
and Comm timers, as audit_tables.segment_stats computes them for the paper;
the processor grid and the atoms and ghost atoms per rank from md.log, the
hosts and their CPU types, and the run's health (errors, lost atoms, NaN,
dangerous builds, the GPU style). Then each count's speed-up over the
smallest and over the count before (with the parallel efficiency, speed-up
over rank ratio), a/n + b through md's busy times with b per md step, and
the count where that line meets the GPU peer's busy time. Several
directories (the one-node and the multi-node job) are read as one sweep;
a count in both is listed from each, and each directory's GPU and CPU
model (env.txt) is printed, with a note when they differ: the speed-ups
and the fit then mix hardware. Values to read, nothing judged.
"""

import pathlib
import re
import statistics
import sys

import size_report as sr   # cluster/, this script's directory

RUN = re.compile(r"^n(\d+)$")
GRID = re.compile(r"^\s*(\d+) by (\d+) by (\d+) MPI processor grid", re.M)
NLOCAL = re.compile(r"^Nlocal:\s+([0-9.eE+-]+) ave", re.M)
NGHOST = re.compile(r"^Nghost:\s+([0-9.eE+-]+) ave", re.M)
DANGEROUS = re.compile(r"Dangerous builds\s*=\s*(\d+)")
ERROR = re.compile(r"^ERROR|\bLost atoms\b|\b-?nan\b", re.M | re.I)
NEVERY = re.compile(r"^variable\s+nevery\s+equal\s+(\d+)", re.M)
NODE = re.compile(r"^NodeName=(\S+)")
CHIP = re.compile(r"\bchip_type_(\w+)")
GPU_NAME = re.compile(r"^([^,\n]+), \d+\.\d+, [0-9.]+\s*$", re.M)   # nvidia-smi name, compute_cap, driver
CPU_NAME = re.compile(r"^Model name:\s+(.+?)\s*$", re.M)


def node_types(sweep):
    """{host: CPU type} from nodes.txt (scontrol show node)."""
    out, name = {}, None
    for line in sr.text(sweep / "nodes.txt").splitlines():
        m = NODE.match(line.strip())
        if m:
            name = m.group(1)
        m = CHIP.search(line)
        if name and m and "ActiveFeatures" in line:
            out[name] = m.group(1)
    return out


def hardware(sweep):
    """'GPU on CPU' of the job's first node, from env.txt (lib_provenance)."""
    env = sr.text(sweep / "env.txt")
    gpu, cpu = GPU_NAME.search(env), CPU_NAME.search(env)
    return f"{gpu.group(1).strip() if gpu else '?'} on {cpu.group(1) if cpu else '?'}"


def run_row(run):
    """The row of one static run, or None when it has fewer than two aligned windows."""
    seg = run / "seg00"
    md = {r["cycle_start"]: r for r in sr.jsonl(seg / "md_monitor.jsonl") if "cycle_start" in r}
    dpd = {r["cycle_start"]: r for r in sr.jsonl(seg / "dpd_monitor.jsonl") if "cycle_start" in r}
    shared = sorted(md.keys() & dpd.keys())[1:]          # the first aligned window is the start-up
    if len(shared) < 2:
        return None
    rows = [md[c] for c in shared]

    def med(values):
        values = [v for v in values if v is not None]
        return statistics.median(values) if values else None
    md_log, dpd_log = sr.text(seg / "md.log"), sr.text(seg / "dpd.log")
    grid = GRID.search(md_log)
    nlocal, nghost = NLOCAL.findall(md_log), NGHOST.findall(md_log)
    hosts = sorted({h for r in rows for h in (r.get("solver_by_host") or {})})
    walls = [r.get("wall_s") for r in sr.jsonl(run / "segments.jsonl") if not r.get("event")]
    return dict(
        ranks=rows[0]["ranks"], windows=len(rows), atoms=rows[0]["atoms_total"],
        step=med(r["cycle_ms_mean"] for r in rows),
        md_busy=med(r["cycle_ms_mean"] - r["barrier_ms_mean"] for r in rows),
        md_wait=med(r["barrier_ms_mean"] for r in rows),
        gpu_busy=med(dpd[c]["cycle_ms_mean"] - dpd[c]["barrier_ms_mean"] for c in shared),
        gpu_wait=med(dpd[c]["barrier_ms_mean"] for c in shared),
        pair=med(r.get("timer_pair_ms_mean") for r in rows), comm=med(r.get("timer_comm_ms_mean") for r in rows),
        grid="x".join(grid.groups()) if grid else "?",
        imbalance=med(r["atoms_rank_max"] * r["ranks"] / r["atoms_total"] for r in rows
                      if r.get("atoms_rank_max") and r.get("atoms_total")),
        ghost=float(nghost[-1]) / float(nlocal[-1]) if nlocal and nghost and float(nlocal[-1]) else None,
        hosts=hosts, wall=sum(w for w in walls if w is not None) if walls else None,
        dangerous=sum(int(x) for x in DANGEROUS.findall(md_log + dpd_log)),
        errors=len(ERROR.findall(md_log)) + len(ERROR.findall(dpd_log)),
        gpu_style="dpd/kk" in dpd_log, rc=sr.text(run.parent / f"{run.name}.rc").strip() or "?")


def fmt(v, digits=2):
    return "-" if v is None else f"{v:.{digits}f}"


def main(argv):
    sweeps = [pathlib.Path(a) for a in argv]
    if not sweeps:
        sys.exit(__doc__)
    rows, every, kinds = [], None, set()
    for sweep in sweeps:
        types, kind = node_types(sweep), hardware(sweep)
        kinds.add(kind)
        m = NEVERY.search(sr.text(sweep / "inputs" / "in.md"))
        every = every or (int(m.group(1)) if m else None)
        settings = sr.load_json(sweep / "settings.json") or {}
        print(f"sweep {sweep.name}: inputs {settings.get('inputs', '?')}, {settings.get('exchanges', '?')} exchanges, "
              f"md every {m.group(1) if m else '?'} steps; {kind}; nodes "
              + (", ".join(f"{h} ({t})" for h, t in sorted(types.items())) or "?"))
        runs = sorted((p for p in sweep.iterdir() if p.is_dir() and RUN.match(p.name)),
                      key=lambda p: int(RUN.match(p.name).group(1)))
        for run in runs:
            row = run_row(run)
            if row is None:
                print(f"  {run.name}: fewer than two aligned windows (rc {sr.text(sweep / f'{run.name}.rc').strip() or '?'})")
                continue
            row["sweep"], row["types"] = sweep.name, sorted({types.get(h, "?") for h in row["hosts"]})
            rows.append(row)
    if not rows:
        return
    rows.sort(key=lambda r: (r["ranks"], r["sweep"]))
    print()
    print(" md  hosts  grid      atoms/rank max/avg ghost/own  step  md busy md wait  GPU busy GPU wait  pair   comm  "
          "windows  wall s  health")
    for r in rows:
        health = "ok" if r["rc"] == "0" and not r["errors"] and not r["dangerous"] and r["gpu_style"] else (
            f"rc {r['rc']}, {r['errors']} error lines, {r['dangerous']} dangerous builds"
            + ("" if r["gpu_style"] else ", no dpd/kk"))
        print(f"{r['ranks']:4d} {len(r['hosts']):4d}  {r['grid']:9s} {r['atoms'] / r['ranks']:9.0f} {fmt(r['imbalance']):>7s} {fmt(r['ghost'], 1):>8s} "
              f"{fmt(r['step']):>6s} {fmt(r['md_busy']):>7s} {fmt(r['md_wait']):>7s} {fmt(r['gpu_busy']):>8s} "
              f"{fmt(r['gpu_wait']):>8s} {fmt(r['pair']):>6s} {fmt(r['comm']):>6s} {r['windows']:7d} "
              f"{fmt(r['wall'], 0):>7s}  {health}  [{r['sweep']}; {', '.join(r['types'])}]")
    print("\n(ms per exchange; md busy = step - md wait; GPU busy = the GPU peer's step - its wait; max/avg: "
          "the most atoms on one rank over the mean)")
    if len(kinds) > 1 or len({t for r in rows for t in r["types"]}) > 1:
        print("\nnote: these runs used different hardware (" + "; ".join(sorted(kinds)) + "): the speed-ups and "
              "the fit below mix it; read each kind's directories on their own")
    first = rows[0]
    print(f"\nspeed-up over {first['ranks']} ranks, and over the count before (rank ratio; md busy, step; efficiency"
          " = md busy speed-up / rank ratio):")
    for prev, r in zip([None] + rows[:-1], rows):
        line = (f"  {r['ranks']:4d}: md busy {first['md_busy'] / r['md_busy']:.2f}x, step {first['step'] / r['step']:.2f}x "
                f"for {r['ranks'] / first['ranks']:.2f}x the ranks")
        if prev is not None and prev["ranks"] != r["ranks"]:
            ratio = r["ranks"] / prev["ranks"]
            md_up = prev["md_busy"] / r["md_busy"]
            line += (f"; from {prev['ranks']}: {ratio:.2f}x the ranks, md busy {md_up:.2f}x, "
                     f"step {prev['step'] / r['step']:.2f}x, efficiency {md_up / ratio:.2f}")
        print(line)
    fit = sr.fit_inverse([(r["ranks"], r["md_busy"]) for r in rows])
    if fit:
        a, b = fit
        gpu = statistics.median(r["gpu_busy"] for r in rows if r["gpu_busy"] is not None)
        errors = ", ".join(f"{r['ranks']}: {100 * ((a / r['ranks'] + b) / r['md_busy'] - 1):+.1f}%" for r in rows)
        print(f"\nmd busy = {a:.1f}/n + {b:.3f} ms per exchange"
              + (f" ({a / every:.1f}/n + {b / every:.3f} per md step)" if every else "")
              + f"; fit error by count {errors}")
        print(f"GPU busy, median over the counts: {gpu:.3f} ms per exchange; the line meets it at "
              + (f"{a / (gpu - b):.0f} md ranks" if gpu > b else "no count (b is above it)"))


if __name__ == "__main__":
    main(sys.argv[1:])
