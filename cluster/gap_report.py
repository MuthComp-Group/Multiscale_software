"""Compare the E3 arms that differ only in how LAMMPS is launched (the 2.9% pair-time gap).

    python cluster/gap_report.py DIR

DIR is an E3 directory whose runs include some of plain (the `lmp`
executables under mpirun), plain_heap (the same with LAMMPS's arrays taken
from the heap), lib (the MD peer run by LAMMPS's Python module,
cluster/lib_md.py), lib_both (both peers so) and static (mscouple at a fixed
count: the driver, its chunks and telemetry). For each run it prints the MD
minimization's mean pair time (the same work in every run, before the coupling
fix exists), the production run's pair, communication and modify time per
exchange (LAMMPS's timer breakdown; the static run's from its telemetry, which
reads the same timers), the MD loop time, the wall time, and the cores' mean
clock and the node's anonymous huge pages while it ran (node_load.jsonl).
It also prints the huge-page setting and the libm bindings the job recorded
(env.txt). Where an arm's MD ranks recorded their array placement
(layout.jsonl: cluster/lib_md.py --layout, cluster/layout_probe.py), it then
prints, per arm and array, how many ranks hold it in the heap or in a mapping
of its own, the median transparent huge pages of that mapping, the offsets
from x modulo 4 KiB, and glibc's chunks served by mmap. Where cluster/proc_probe.py
took a snapshot of a run (RUN/proc/, E3_PROBE=1), it prints the MD
processes' heap and transparent huge pages and, where perf counted, their
4K-aliasing rate (LD_BLOCKS_PARTIAL.ADDRESS_ALIAS per thousand user
instructions), split by the offset of f from x where the run also recorded its
layout. Where the lmp executable ran with cluster/alloc_log.c preloaded
(alloc.<pid>.txt), it prints where its x, v and f arrays lay, as for the
layout records. Standard library only.
"""
import json
import pathlib
import re
import statistics
import sys

ARMS = ("plain", "plain_heap", "lib", "lib_both", "plain_monitor", "plain_chunks", "plain_chunks_monitor",
        "plain_core63", "lib_import", "lib_lines", "driver_md", "driver", "driver_core63", "plain_mmap",
        "lib_mmap", "driver_mmap", "plain_alloc", "static")
COORD_BYTES = 24 * 16384      # LAMMPS grows per-atom arrays by 16,384 atoms; x, v and f take 24 bytes per atom
LAYOUT_ARRAYS = ("x", "f", "v", "type", "image", "neigh")
LOOP = re.compile(r"^Loop time of ([\d.]+) on (\d+) procs for (\d+) steps", re.M)
ROW = re.compile(r"^(Pair|Comm|Modify|Other)\s*\|\s*([\d.]+)?\s*\|?\s*([\d.]+)", re.M)


def text(path):
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""


def jsonl(path):
    return [json.loads(line) for line in text(path).splitlines() if line.strip()]


def breakdowns(log):
    """(loop seconds, steps, {section: mean seconds}) for each LAMMPS run that printed a breakdown."""
    out = []
    for m in LOOP.finditer(log):
        rest = log[m.end():]
        nxt = LOOP.search(rest)
        block = rest[:nxt.start()] if nxt else rest
        rows = {r.group(1): float(r.group(3)) for r in ROW.finditer(block)}     # the mean over processes
        out.append((float(m.group(1)), int(m.group(3)), rows))
    return out


def telemetry(path):
    """Exchange-weighted means of the coupling fix's window records: pair, comm and modify per exchange."""
    windows = [r for r in jsonl(path) if "cycle_start" in r and "timer_pair_ms_mean" in r]
    cycles = sum(r["cycles"] for r in windows)
    if not cycles:
        return None
    return {name: sum(r[key] * r["cycles"] for r in windows) / cycles
            for key, name in (("timer_pair_ms_mean", "pair"), ("timer_comm_ms_mean", "comm"),
                              ("timer_modify_ms_mean", "modify"))}


def arm_record(run, exchanges):
    """Times of one arm; None when it did not run. LAMMPS's own figures sum every production run's
    breakdown (one run, or one per chunk printed with post yes); where the chunks print none (the
    driver's post no), the pair, comm and modify times come from the telemetry. A run whose fix wrote
    telemetry shows it beside. The wall comes from the run's own record (run.json), else from the
    manager's segments."""
    if not run.is_dir():
        return None
    log_path = run / "md.log" if (run / "md.log").is_file() else run / "seg00/md.log"
    log = text(log_path)
    blocks = breakdowns(log)
    rec = {"minimize_pair_s": None, "pair_ms": None, "comm_ms": None, "modify_ms": None, "loop_s": None,
           "wall_s": None, "t0": None, "t1": None, "tele": None, "chunks": 0, "source": "LAMMPS"}
    loops = [(float(m.group(1)), int(m.group(3))) for m in LOOP.finditer(log)]
    if loops:
        rec["loop_s"] = sum(t for t, _ in loops)
        rec["chunks"] = len(loops) - 1
    if blocks:
        rec["minimize_pair_s"] = blocks[0][2].get("Pair")
    production = [b for b in blocks[1:] if "Pair" in b[2]]      # the production runs that printed a breakdown
    tele_path = run / "seg00/md_monitor.jsonl" if (run / "seg00/md_monitor.jsonl").is_file() else run / "md_monitor.jsonl"
    rec["tele"] = telemetry(tele_path)
    if production and exchanges and len(production) == rec["chunks"]:
        for key, name in (("Pair", "pair_ms"), ("Comm", "comm_ms"), ("Modify", "modify_ms")):
            rec[name] = sum(b[2].get(key, 0.0) for b in production) / exchanges * 1000
    elif rec["tele"]:
        rec["pair_ms"], rec["comm_ms"], rec["modify_ms"] = (rec["tele"][k] for k in ("pair", "comm", "modify"))
        rec["source"] = "telemetry"
    state = json.loads(text(run / "run.json") or "{}")
    if state.get("t_launch") and state.get("t_mpirun_exit"):
        rec["t0"], rec["t1"] = state["t_launch"], state["t_mpirun_exit"]
    else:
        segs = jsonl(run / "segments.jsonl")
        if segs:
            rec["t0"], rec["t1"] = segs[0].get("t_launch"), segs[-1].get("t_mpirun_exit")
    if rec["t0"] and rec["t1"]:
        rec["wall_s"] = rec["t1"] - rec["t0"]
    return rec


def layout_summary(name, rows):
    """Lines describing one arm's array placement over its MD ranks."""
    out = [f"{name}: {len(rows)} ranks, nmax median {statistics.median(r.get('nmax') or 0 for r in rows):.0f}"]
    for array in LAYOUT_ARRAYS:
        recs = [r[array] for r in rows if isinstance(r.get(array), dict)]
        if not recs:
            continue
        where = {}
        for rec in recs:
            key = rec["where"] if rec["where"] in ("[heap]", None) else "own" if rec["where"] == "anon" else rec["where"]
            where[key] = where.get(key, 0) + 1
        huge = [rec["huge_kb"] for rec in recs if rec.get("huge_kb") is not None]
        maps = [rec["map_kb"] for rec in recs if rec.get("map_kb") is not None]
        offsets = {}
        if array != "x":
            for r in rows:
                off = (r.get("minus_x_mod4k") or {}).get(array)
                if off is not None:
                    offsets[off] = offsets.get(off, 0) + 1
        top = ", ".join(f"{k}: {v}" for k, v in sorted(offsets.items(), key=lambda kv: -kv[1])[:4])
        out.append(f"  {array:6s} " + " ".join(f"{k} {v}" for k, v in sorted(where.items(), key=str))
                   + (f"; mapping median {statistics.median(maps) / 1024:.1f} MB" if maps else "")
                   + (f", huge {statistics.median(huge) / 1024:.1f} MB" if huge else "")
                   + (f"; minus x mod 4K: {top}" if top else ""))
    hblks = [r["malloc"]["hblks"] for r in rows if r.get("malloc")]
    if hblks:
        out.append(f"  malloc chunks by mmap: median {statistics.median(hblks):.0f} (min {min(hblks)}, max {max(hblks)})")
    return out


def perf_counts(path):
    """{tid: {event: count}} from perf stat -x , --per-thread output; counts perf could not take are left out."""
    out = {}
    for line in text(path).splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split(",")
        if len(fields) < 4 or "-" not in fields[0]:
            continue
        try:
            tid, count = int(fields[0].rsplit("-", 1)[1]), float(fields[1])
        except ValueError:
            continue
        event = fields[3].split(":")[0]
        out.setdefault(tid, {})["ld_alias" if event == "r0107" else event] = count
    return out


def proc_summary(name, run, layout_rows):
    """Lines describing one run's proc_probe snapshot: mappings, heap and, where perf counted, 4K aliasing."""
    info = json.loads(text(run / "proc" / "info.json") or "{}")
    pids = info.get("pids") or []
    out = [f"{name}: {len(pids)} MD processes at {info.get('delay_s', '?')} s; perf "
           + (f"rc {info.get('perf_rc')}" if info.get("perf_command") else f"not run ({info.get('perf') or 'not installed'}, "
              f"perf_event_paranoid {info.get('perf_event_paranoid')})")]
    heap_mb, huge_mb = [], []
    for pid in pids:
        for line in text(run / "proc" / f"{pid}.maps").splitlines():
            parts = line.split()
            if len(parts) > 5 and parts[5] == "[heap]":
                lo, hi = (int(v, 16) for v in parts[0].split("-"))
                heap_mb.append((hi - lo) / 2**20)
        for line in text(run / "proc" / f"{pid}.smaps_rollup").splitlines():
            if line.startswith("AnonHugePages:"):
                huge_mb.append(int(line.split()[1]) / 1024)
    if heap_mb or huge_mb:
        out.append("  per process: heap median " + (f"{statistics.median(heap_mb):.1f} MB" if heap_mb else "-")
                   + ", anonymous huge pages median " + (f"{statistics.median(huge_mb):.1f} MB" if huge_mb else "-"))
    counts = perf_counts(run / "proc" / "perf.csv")
    mains = {pid: counts[pid] for pid in pids if pid in counts and "ld_alias" in counts[pid]
             and counts[pid].get("instructions")}
    if mains:
        rate = {pid: 1000 * c["ld_alias"] / c["instructions"] for pid, c in mains.items()}
        ipc = [c["instructions"] / c["cycles"] for c in mains.values() if c.get("cycles")]
        out.append(f"  4K aliasing per 1000 user instructions: median {statistics.median(rate.values()):.3f} "
                   f"(min {min(rate.values()):.3f}, max {max(rate.values()):.3f}) over {len(rate)} processes"
                   + (f"; user IPC median {statistics.median(ipc):.2f}" if ipc else ""))
        by_offset = {}
        for row in layout_rows:
            off = (row.get("minus_x_mod4k") or {}).get("f")
            if row.get("pid") in rate and off is not None:
                by_offset.setdefault("f-x = 64" if off == 64 else "f-x = 0" if off == 0 else "f-x other", []).append(rate[row["pid"]])
        for key, values in sorted(by_offset.items()):
            out.append(f"    {key}: {len(values)} ranks, median {statistics.median(values):.3f}")
    return out


def alloc_summary(name, run):
    """Lines describing where the lmp executable's x, v and f lay (cluster/alloc_log.c's alloc.<pid>.txt):
    the first three reallocs of a 16,384-atom coordinate array's size, in AtomVec::grow's order."""
    offsets, places, n = {}, {}, 0
    for path in sorted(run.glob("alloc.*.txt")):
        rows = [line.split() for line in text(path).splitlines() if len(line.split()) == 2]
        coords = [int(a) for size, a in rows if int(size) == COORD_BYTES][:3]
        small = [int(a) for size, a in rows if int(size) < COORD_BYTES]
        if len(coords) < 3:
            continue
        n += 1
        x, v, f = coords
        key = (f"f-x {(f - x) % 4096}", f"v-x {(v - x) % 4096}")
        offsets[key] = offsets.get(key, 0) + 1
        # in the heap when within 1 GiB of the smaller arrays grown just before them (tag, type, mask, image)
        where = "heap" if small and abs(x - small[0]) < 2**30 else "own mapping"
        places[where] = places.get(where, 0) + 1
    if not n:
        return []
    return [f"{name}: {n} processes; x in {', '.join(f'{k} {v}' for k, v in sorted(places.items()))}; "
            + ", ".join(f"{a}, {b}: {c}" for (a, b), c in sorted(offsets.items(), key=lambda kv: -kv[1])[:4])]


def load_during(samples, t0, t1):
    inside = [s for s in samples if t0 and t1 and t0 + 30 <= s["t"] <= t1]
    mhz = [s["mhz_inside"] for s in inside if s.get("mhz_inside")]
    huge = [s["anon_huge_kb"] for s in inside if s.get("anon_huge_kb") is not None]
    return (statistics.median(mhz) if mhz else None, statistics.median(huge) if huge else None, len(inside))


def main(argv):
    if len(argv) != 2 or not pathlib.Path(argv[1]).is_dir():
        print(__doc__.strip().splitlines()[2].strip())
        return 2
    d = pathlib.Path(argv[1])
    settings = json.loads(text(d / "settings.json") or "{}")
    exchanges = settings.get("exchanges")
    env = text(d / "env.txt")
    for line in env.splitlines():
        if line.startswith(("host:", "thp:", "glibc:", "python:")):
            print(line)
    for title in ("bindings, lmp:", "bindings, python:"):
        if title in env:
            block = env.split(title, 1)[1].split("\n")
            lines = [b.strip() for b in block[1:] if b.startswith(("\t", " ")) and "binding file" in b]
            print(title)
            for b in lines:
                print("  " + re.sub(r"binding file \S*/", "", b))
    samples = jsonl(d / "node_load.jsonl")
    print(f"\n{exchanges} exchanges per run; per exchange in ms; minimization pair in s (the same work in every run)")
    print(f"{'run':21s} {'min pair':>9s} {'pair':>8s} {'comm':>7s} {'modify':>7s} {'tele pair':>9s} {'MD loops':>9s} "
          f"{'wall':>8s} {'MHz':>7s} {'huge MB':>8s}")
    base = None
    for name in ARMS:
        rec = arm_record(d / name, exchanges)
        if rec is None:
            continue
        mhz, huge, n = load_during(samples, rec["t0"], rec["t1"])
        fmt = lambda v, spec: format(v, spec) if v is not None else format("-", ">" + spec.split(".")[0])
        tele = rec["tele"]["pair"] if rec["tele"] else None
        label = name + (f" ({rec['chunks']})" if rec["chunks"] > 1 else "")
        print(f"{label:21s} {fmt(rec['minimize_pair_s'], '9.4f')} {fmt(rec['pair_ms'], '8.3f')} {fmt(rec['comm_ms'], '7.3f')} "
              f"{fmt(rec['modify_ms'], '7.3f')} {fmt(tele, '9.3f')} {fmt(rec['loop_s'], '9.1f')} {fmt(rec['wall_s'], '8.1f')} "
              f"{fmt(mhz, '7.0f')} {fmt(huge / 1024 if huge is not None else None, '8.0f')}")
        if name == "plain":
            base = rec
        elif base and base["pair_ms"] and rec["pair_ms"]:
            print(f"{'':21s} pair {100 * (rec['pair_ms'] / base['pair_ms'] - 1):+.1f}% against plain"
                  + (f", minimization pair {100 * (rec['minimize_pair_s'] / base['minimize_pair_s'] - 1):+.1f}%"
                     if rec["minimize_pair_s"] and base["minimize_pair_s"] else "")
                  + (f"; telemetry against its own LAMMPS pair {100 * (tele / rec['pair_ms'] - 1):+.1f}%"
                     if tele and rec["source"] == "LAMMPS" else ""))
    print("pair, comm, modify: LAMMPS's timer breakdown summed over the production runs (where the chunks print none, the telemetry); "
          "tele pair: the coupling fix's telemetry where the run wrote it; (n): chunks")
    probes = [name for name in ARMS if (d / name / "proc" / "info.json").is_file()]
    if probes:
        print("\nprocess snapshots (cluster/proc_probe.py)")
        for name in probes:
            for line in proc_summary(name, d / name, jsonl(d / name / "layout.jsonl")):
                print(line)
    allocs = [line for name in ARMS if (d / name).is_dir() for line in alloc_summary(name, d / name)]
    if allocs:
        print("\nthe lmp executable's x, v and f (cluster/alloc_log.c; offsets modulo 4 KiB: ranks)")
        for line in allocs:
            print(line)
    layouts = [(name, jsonl(d / name / "layout.jsonl")) for name in ARMS if (d / name / "layout.jsonl").is_file()]
    if layouts:
        print("\narray placement at the end of the script (MD ranks): heap, own mapping (own); minus x mod 4K: offset from x: ranks")
        for name, rows in layouts:
            for line in layout_summary(name, rows):
                print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
