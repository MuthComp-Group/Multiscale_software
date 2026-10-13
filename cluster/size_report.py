#!/usr/bin/env python3
"""Summary of an E0 sizing directory written by cluster/size.sh.

    python cluster/size_report.py cluster/results/size_<job id>

Coupled runs w<s>_n<n> (lateral factor s, area factor k = s^2, n md ranks),
each read from the segment the manager marked finished (a retried run is
measured from its retry):

* medians over the monitor windows after the first: the cycle, each peer's
  active service (cycle less barrier wait, monitor.active_service_ms), the
  GPU peer's LAMMPS timer categories and its MUI work, the receive work inside
  the barrier, and the push frame the GPU peer copies to each md rank (atom
  mode sends the whole frame to every md rank). Under Kokkos the timer
  categories are not component costs: kernels run asynchronously, so device
  time lands in whichever category synchronizes next (with newton on, the
  pair kernel mostly in Comm), and the host-device copies that non-Kokkos
  styles force land in Modify; "Modify-other" is Modify less the coupling
  fix's MUI work and barrier wait, which Modify contains;
* each peer's time per step in its log's first run, the uncoupled
  equilibration.

The grid column is md's processor grid. At a fixed count it moves from
z-splits to lateral splits as the width grows, so the work that sits at fixed
heights (the MUI slabs, the reservoir, the wall thermostats) is shared by
different numbers of ranks at each point; the md fit's deviation shows how
far that bends a/n + b.

Per width: md's active service fitted to a/n + b, the GPU peer's to g0 + g1 n
(g1, its growth with md ranks, includes the per-rank frame copies and the
socket placement of --map-by slot; taken as 0 when not positive), and the
balance count, the md ranks at which both peers take equally long: the
positive root of g1 n^2 + (g0 - b) n - a, as monitor._balance_ranks solves it.
Below it md is the slower peer. Between the two widest widths a, b, g0 and g1
are taken as straight lines in k: the report prints the balance count's limit
as k grows and, for the md ceiling of one to four nodes, the width at which it
would be reached, if it is reached within twice the widest width's s.

Lever runs: dpd_w<s>_g<G>_<variant> time the DPD peer alone (the last run of
cluster/size_dpd.in, ms per step), and w<s>_n<n>_mean is a coupled run in mode
mean. From them the report estimates the balance count at the widest width
if the GPU peer lost the reservoir's host-side styles, ran in mode mean, or
ran its solver on two GPUs, assuming the parts add. Values to read, nothing
judged. Standard library only.
"""

import json
import math
import pathlib
import re
import statistics
import sys

RUN = re.compile(r"^w(\d+)_n(\d+)(?:_([a-z]+))?$")
DPD = re.compile(r"^dpd_w(\d+)_g(\d+)_([a-z]+)$")
SEG = re.compile(r"^seg\d\d$")
LOOP = re.compile(r"^Loop time of (\S+) on (\d+) procs for (\d+) steps with (\d+) atoms", re.M)
SECTION = re.compile(r"^(Pair|Neigh|Comm|Output|Modify|Other)\s*\|([^\n]*)$", re.M)


def jsonl(path):
    rows = []
    try:
        for line in pathlib.Path(path).read_text().splitlines():
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return rows


def load_json(path):
    try:
        return json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError):
        return None


def text(path):
    try:
        return pathlib.Path(path).read_text(errors="replace")
    except OSError:
        return ""


def active(record):
    return record["cycle_ms_mean"] - record["barrier_ms_mean"]


def modify_other(record):
    """Modify less the coupling fix's MUI work and barrier wait: other fixes and the syncs they force."""
    return record["timer_modify_ms_mean"] - record["mui_work_ms_mean"] - record["barrier_ms_mean"]


def kb_per_rank(record):
    return record["bytes_sent"] / record["peers_committed"] / 1000.0


def median_of(rows, value):
    vals = []
    for r in rows:
        try:
            v = value(r)
        except (KeyError, TypeError, ZeroDivisionError):
            continue
        if v is not None and math.isfinite(v):
            vals.append(v)
    return statistics.median(vals) if vals else None


def loops(log):
    """[(ms per step, {section: avg ms per step})] of a LAMMPS log's runs of one step or more."""
    raw = text(log)
    out = []
    for m in LOOP.finditer(raw):
        seconds, steps = float(m.group(1)), int(m.group(3))
        if steps <= 0:
            continue
        sections = {}
        for s in SECTION.finditer(raw, m.end()):
            if s.group(1) in sections:
                break
            cells = [c.strip() for c in s.group(2).split("|")]
            try:      # min | avg | max | %varavg | %total; the Other row leaves min and max empty
                sections[s.group(1)] = 1000.0 * float(cells[1]) / steps
            except (ValueError, IndexError):
                pass
            if s.group(1) == "Other":
                break
        out.append((1000.0 * seconds / steps, sections))
    return out


def final_segment(run):
    """(segment dir, notes): the segment the manager marked finished, else the last one with telemetry."""
    records = jsonl(run / "segments.jsonl")
    notes = [f"{r['event']} {r.get('reason') or r.get('error') or ''}".strip()
             for r in records if r.get("event") in ("retry", "watchdog")]
    done = [r for r in records if r.get("finished") and not r.get("event") and r.get("dir")]
    if done:
        seg = run / pathlib.PurePath(done[-1]["dir"]).name     # the recorded path is the cluster's
        if seg.is_dir():
            return seg, notes
    segs = sorted(p for p in run.iterdir() if p.is_dir() and SEG.match(p.name)) if run.is_dir() else []
    with_data = [p for p in segs if (p / "md_monitor.jsonl").exists() and (p / "dpd_monitor.jsonl").exists()]
    return (with_data or segs or [run / "seg00"])[-1], notes


def measure(run):
    """dict of a coupled run's medians and uncoupled per-step times; None without two windows per peer."""
    seg, notes = final_segment(run)
    md, dpd = jsonl(seg / "md_monitor.jsonl"), jsonl(seg / "dpd_monitor.jsonl")
    md, dpd = md[1:], dpd[1:]           # the first window holds the post-start transient
    if not md or not dpd:
        return None
    md_loops, gpu_loops = loops(seg / "md.log"), loops(seg / "dpd.log")
    grid = (load_json(seg / "md.status.json") or {}).get("procgrid")
    return dict(
        seg=seg.name, notes=notes, windows=min(len(md), len(dpd)),
        grid="x".join(str(g) for g in grid) if grid else "-",
        md_atoms=md[-1].get("atoms_total"), dpd_atoms=dpd[-1].get("atoms_total"),
        cycle=median_of(md, lambda r: r["cycle_ms_mean"]),
        md_active=median_of(md, active),
        md_recv=median_of(md, lambda r: r["recv_ms_mean"]),
        gpu_active=median_of(dpd, active),
        gpu_paircomm=median_of(dpd, lambda r: r["timer_pair_ms_mean"] + r["timer_comm_ms_mean"]),
        gpu_modify=median_of(dpd, modify_other),
        gpu_mui=median_of(dpd, lambda r: r["mui_work_ms_mean"]),
        gpu_recv=median_of(dpd, lambda r: r["recv_ms_mean"]),
        kb_rank=median_of(dpd, kb_per_rank),
        md_step=md_loops[0][0] if md_loops else None,
        gpu_step=gpu_loops[0][0] if gpu_loops else None,
        gpu_step_modify=gpu_loops[0][1].get("Modify") if gpu_loops else None,
    )


def fit_inverse(points):
    """(a, b) of y = a/n + b by least squares over [(n, y)]; None with fewer than two counts."""
    pts = [(1.0 / n, y) for n, y in points if y is not None]
    if len({x for x, _ in pts}) < 2:
        return None
    mx = sum(x for x, _ in pts) / len(pts)
    my = sum(y for _, y in pts) / len(pts)
    a = sum((x - mx) * (y - my) for x, y in pts) / sum((x - mx) ** 2 for x, _ in pts)
    return a, my - a * mx


def fit_line(points):
    """(intercept, slope) of y = c + d x by least squares; None with fewer than two x values."""
    pts = [(x, y) for x, y in points if y is not None]
    if len({x for x, _ in pts}) < 2:
        return None
    mx = sum(x for x, _ in pts) / len(pts)
    my = sum(y for _, y in pts) / len(pts)
    d = sum((x - mx) * (y - my) for x, y in pts) / sum((x - mx) ** 2 for x, _ in pts)
    return my - d * mx, d


def balance(a, b, g0, g1):
    """md ranks at which a/n + b = g0 + g1 n (monitor._balance_ranks); None when md is never the slower peer."""
    if g1 <= 0:
        return a / (g0 - b) if g0 > b else None
    off = g0 - b
    return (-off + math.sqrt(off * off + 4.0 * g1 * a)) / (2.0 * g1)


def fmt(v, digits=1):
    return "-" if v is None else f"{v:.{digits}f}"


def main(argv):
    if len(argv) != 2 or not pathlib.Path(argv[1]).is_dir():
        print(__doc__.strip().splitlines()[2].strip())
        return 2
    d = pathlib.Path(argv[1])
    runs, dpd_runs = {}, {}
    for run in sorted(p for p in d.iterdir() if p.is_dir()):
        rc = text(d / f"{run.name}.rc").strip() or "?"
        if RUN.match(run.name):
            s, n, variant = RUN.match(run.name).groups()
            state = (load_json(run / "run.json") or {}).get("state")
            runs[(int(s), int(n), variant or "")] = dict(rc=rc, state=state, m=measure(run))
        elif DPD.match(run.name):
            s, g, variant = DPD.match(run.name).groups()
            timed = loops(run / "log.lammps")
            dpd_runs[(int(s), int(g), variant)] = dict(rc=rc, loop=timed[-1] if timed else None)
    if not runs and not dpd_runs:
        print(f"no runs w<s>_n<n> or dpd_w<s>_g<G>_<variant> in {d}")
        return 1
    alloc = load_json(d / "alloc_nogrow.json") or {}
    node_slots = alloc.get("node_slots") or 64
    fixed = alloc.get("fixed_ranks", 1)
    reserve = (alloc.get("manager_core") or {}).get("reserve", 1)
    env = text(d / "env.txt")
    host = re.search(r"^host:\s*(\S+)", env, re.M)
    gpu = re.search(r"^(NVIDIA[^\n]*)", env, re.M)
    cpu = re.search(r"^Model name:\s*(.+)$", env, re.M)
    print(f"host {host.group(1) if host else '?'}; {cpu.group(1).strip() if cpu else '?'}; "
          f"{gpu.group(1) if gpu else 'no GPU line'}; node slots {node_slots}")
    for line in re.findall(r"^flags:.*$", env, re.M):
        print(line)

    print()
    print("Coupled, ms per exchange (10 steps); medians over windows 2..")
    print("  GPU act = Pair+Comm + Modify-other + MUI + rest (LAMMPS timer categories, see the docstring);")
    print("  recv = receive work inside the barrier (not in act); KB/rank = push frame copied to each md rank")
    print(f"{'run':>14} {'grid':>7} {'md atoms':>9} {'dpd atoms':>9} {'win':>4} {'cycle':>8} {'md act':>8} "
          f"{'GPU act':>8} {'Pair+Comm':>9} {'Mod-oth':>8} {'MUI':>7} {'recv md/GPU':>12} {'KB/rank':>8}  state")
    for (s, n, v), r in sorted(runs.items(), key=lambda x: (x[0][2], -x[0][0], -x[0][1])):
        name = f"w{s}_n{n}" + (f"_{v}" if v else "")
        m = r["m"]
        if m is None:
            print(f"{name:>14}  no telemetry after the first window (rc {r['rc']}, state {r['state']})")
            continue
        note = f"{r['state']}, rc {r['rc']}" + (f", {m['seg']}" if m["seg"] != "seg00" else "") \
            + "".join(f"; {x}" for x in m["notes"])
        print(f"{name:>14} {m['grid']:>7} {m['md_atoms'] or 0:>9} {m['dpd_atoms'] or 0:>9} {m['windows']:>4} "
              f"{fmt(m['cycle']):>8} {fmt(m['md_active']):>8} {fmt(m['gpu_active']):>8} "
              f"{fmt(m['gpu_paircomm']):>9} {fmt(m['gpu_modify']):>8} {fmt(m['gpu_mui']):>7} "
              f"{fmt(m['md_recv'], 2) + '/' + fmt(m['gpu_recv'], 2):>12} {fmt(m['kb_rank'], 0):>8}  {note}")

    print()
    print("Uncoupled equilibration (each coupled run's logs, first run), ms per step")
    print(f"{'run':>14} {'md step':>8} {'GPU step':>9} {'GPU Modify':>11}")
    for (s, n, v), r in sorted(runs.items(), key=lambda x: (x[0][2], -x[0][0], -x[0][1])):
        m = r["m"]
        if m is not None:
            name = f"w{s}_n{n}" + (f"_{v}" if v else "")
            print(f"{name:>14} {fmt(m['md_step'], 2):>8} {fmt(m['gpu_step'], 3):>9} {fmt(m['gpu_step_modify'], 3):>11}")

    print()
    print("Per width: md act = a/n + b (a in ms x ranks), GPU act = g0 + g1 n, balance = md ranks where they meet")
    print(f"{'s':>3} {'k':>4} {'counts':>10} {'a':>9} {'b':>6} {'md fit dev':>10} {'g0':>8} {'g1':>7} {'balance':>8}")
    widths = []
    for s in sorted({s for s, _, v in runs if not v}):
        ms = [(n, runs[(s2, n, v)]["m"]) for (s2, n, v) in sorted(runs) if s2 == s and not v and runs[(s2, n, v)]["m"]]
        fit = fit_inverse([(n, m["md_active"]) for n, m in ms])
        gpts = [(n, m["gpu_active"]) for n, m in ms if m["gpu_active"] is not None]
        if fit is None or not gpts:
            print(f"{s:>3} {s * s:>4}  fewer than two md counts measured")
            continue
        a, b = fit
        dev = max(abs(m["md_active"] - (a / n + b)) / m["md_active"] for n, m in ms)
        gfit = fit_line(gpts)
        if gfit is None or gfit[1] <= 0:
            g0, g1 = statistics.median(y for _, y in gpts), 0.0
        else:
            g0, g1 = gfit
        n_bal = balance(a, b, g0, g1)
        widths.append(dict(s=s, k=s * s, a=a, b=b, g0=g0, g1=g1, balance=n_bal, ms=dict(ms)))
        counts = ",".join(str(n) for n, _ in ms)
        flag = "  b < 0: check the fit" if b < 0 else ""
        print(f"{s:>3} {s * s:>4} {counts:>10} {a:>9.0f} {b:>6.2f} {100 * dev:>9.1f}% {g0:>8.2f} {g1:>7.4f} "
              f"{fmt(n_bal):>8}{flag}")

    targets = [(nodes, nodes * node_slots - fixed - (reserve if nodes == 1 else 0)) for nodes in (1, 2, 3, 4)]
    if len(widths) >= 2:
        w0, w1 = widths[-2], widths[-1]
        dk = w1["k"] - w0["k"]
        sl = {q: (w1[q] - w0[q]) / dk for q in ("a", "b", "g0", "g1")}
        sl["g1"] = max(sl["g1"], 0.0)       # the frame copied per md rank grows with the area
        print()
        print(f"Between k {w0['k']} and {w1['k']}, per unit of k: a {sl['a']:.1f}, b {sl['b']:.3f}, "
              f"g0 {sl['g0']:.2f}, g1 {sl['g1']:.5f} ms (straight lines in k through the two widest widths)")
        limit = balance(sl["a"], sl["b"], sl["g0"], sl["g1"])
        print("balance count as the width grows: "
              + ("grows without a limit at these rates" if limit is None else f"tends to about {limit:.0f} md ranks"))
        for nodes, T in targets:
            reached = [w for w in widths if w["balance"] is not None and w["balance"] >= T]
            label = f"  md ceiling of {nodes} node{'s' if nodes > 1 else ''} ({T} md ranks): "
            if reached:
                print(label + f"reached at the measured width s = {reached[0]['s']}")
                continue
            c1 = w1["a"] / T + w1["b"] - w1["g0"] - w1["g1"] * T
            slope = sl["a"] / T + sl["b"] - sl["g0"] - sl["g1"] * T
            if slope <= 0:
                print(label + "not reached by widening")
            else:
                k = w1["k"] - c1 / slope
                print(label + (f"k about {k:.0f} (s about {math.sqrt(k):.1f}), extrapolated" if k <= 4 * w1["k"]
                               else f"not reached up to s = {2 * w1['s']} at these rates"))

    if dpd_runs:
        print()
        print("DPD peer alone (cluster/size_dpd.in, timed run), ms per step: full = as coupled; nobuffer = without")
        print("  the reservoir's dynamic group and atom-style addforce; bare = without those and the profile fix;")
        print("  profiles = the example's own profile sampling")
        print(f"{'run':>20} {'ms/step':>8} {'Pair':>7} {'Comm':>7} {'Neigh':>7} {'Modify':>7} {'Other':>7}  rc")
        for (s, g, v), r in sorted(dpd_runs.items(), key=lambda x: (-x[0][0], x[0][1], x[0][2])):
            name = f"dpd_w{s}_g{g}_{v}"
            if r["loop"] is None:
                print(f"{name:>20}  no timed run in log.lammps (rc {r['rc']})")
                continue
            step, sec = r["loop"]
            print(f"{name:>20} {step:>8.3f} " + " ".join(f"{fmt(sec.get(c), 3):>7}" for c in
                                                       ("Pair", "Comm", "Neigh", "Modify", "Other")) + f"  {r['rc']}")

    if dpd_runs and widths:
        w1 = widths[-1]
        s = w1["s"]

        def step(g, v):
            r = dpd_runs.get((s, g, v))
            return r["loop"][0] if r and r["loop"] else None
        full, nobuf, bare = step(1, "full"), step(1, "nobuffer"), step(1, "bare")
        full2 = step(2, "full")
        n_ref = max(w1["ms"])
        g_ref = w1["g0"] + w1["g1"] * n_ref
        mean = runs.get((s, n_ref, "mean"))
        g_mean = mean["m"]["gpu_active"] if mean and mean["m"] else None
        print()
        print(f"At the widest width (s = {s}), GPU act at {n_ref} md ranks: {g_ref:.1f} ms per exchange"
              + (f"; alone, as coupled: {10 * full:.1f} ms per 10 steps" if full else ""))
        if full and nobuf:
            print(f"  the reservoir's host-side styles cost {10 * (full - nobuf):.1f} ms per exchange alone")
        if nobuf and bare:
            print(f"  the profile fix as timed (one sample) costs {10 * (nobuf - bare):.1f} ms; the device floor"
                  f" (bare) is {10 * bare:.1f} ms")
        if g_mean is not None:
            print(f"  mode mean: GPU act {g_mean:.1f} ms at {n_ref} md ranks (atom: {g_ref:.1f})")
        print("Balance count at s = %d if (estimates: the parts are assumed to add; g1 kept unless noted):" % s)
        cases = [("as measured", w1["g0"], w1["g1"])]
        if full and nobuf:
            cases.append(("without the reservoir's host-side styles", w1["g0"] - 10 * (full - nobuf), w1["g1"]))
        if g_mean is not None:
            cases.append(("mode mean (g1 0)", g_mean, 0.0))
            if full and nobuf:
                cases.append(("mode mean, without those styles (g1 0)", g_mean - 10 * (full - nobuf), 0.0))
        if full and full2:
            cases.append(("solver on 2 GPUs (not yet in mscouple)", w1["g0"] - 10 * (full - full2), w1["g1"]))
        for label, g0, g1 in cases:
            print(f"  {label:>44}: {fmt(balance(w1['a'], w1['b'], g0, g1))} md ranks")
        print("  md ceilings: " + ", ".join(f"{T} ({nodes} node{'s' if nodes > 1 else ''})" for nodes, T in targets))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
