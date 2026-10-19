#!/usr/bin/env python3
"""Summary of the E0 static calibration sweep written by cluster/e0.sh.

    python cluster/e0_report.py DIR [DIR ...]

Each DIR is an E0 parent directory (cluster/results/e0_<job id>, holding
seed<k>/) or one seed directory; the runs n<n> of every seed are pooled by md
rank count, and each seed's repeat of its first count, n<n>_repeat, gives the
drift over its task.

Each segment's steady telemetry windows (all but the segment's first, the
post-start transient, as the controller takes them) are summarized with the
controller's own functions (mscouple/controller.py: summarize,
summarize_windows): the median cycle and active services, the relative
scatter kappa of the cycle (the MAD scaled to a standard deviation, over the
median), its lag-1 autocorrelation rho and integrated time tau, and the
relative standard error of the median. From them, per md rank count:

* noise: the median kappa, rho and tau over the segments; 8 tau, the steady
  windows MIN_EFFECTIVE (8) effective windows take at the segment's tau; and
  the controller's own wait: each segment's windows replayed through
  controller.SegmentTelemetry, with assess() after every window as the
  manager consults until a segment is stationary, gives the steady window at
  which it first reports stationary (its tau comes from the regime's recent
  half, so it is usually well below 8 tau), and the CUSUM alarms over the
  windows the CUSUM watched: it arms only after ARM_EFFECTIVE (26) tau steady
  windows, so a segment of about 49 is watched briefly or not at all
  ('unarmed'), and the whole sweep can show only a gross excess over the
  design rate of one false alarm per CUSUM_ARL0 (3600) watched windows. On a
  static run an alarm is a false one unless the node's speed changed;
* between segments: the controller's _between, per quantity: over groups of
  same-count segments (here the segments of one run, a few minutes apart),
  the summed squared relative deviations of the segment medians from their
  group mean over the degrees of freedom, less the mean squared standard
  error of a segment median, floored at zero; pooled over the seeds per count
  and over every count;
* between seeds: the relative standard deviation of the seeds' run medians
  (each the median of its segment medians): different jobs, nodes and
  realizations;
* drift: each seed's repeat of its first count, at the end of its task,
  against the first run of that count, with the standard error of the change
  from the two runs' segment medians, per hour between the two; a pair whose
  runs come from different jobs (a resubmission) is marked and has no rate;
* trend: per run, the least-squares slope of its segment medians against
  time, relative to the run median, per hour;
* transition cost: the manager's transition records (cost_s) of the
  same-count boundaries;
* operating points pooled over the seeds (medians of the run medians):
  cycle, each peer's active service, the GPU peer's MUI work, the receive
  work inside the barrier and the push frame per md rank; each count's md
  processor grid (md.log) and its shape factor (ghost over owned volume of a
  sub-domain, over that of a cube of the same volume; mscouple/grid.py). md's
  active service is fitted to a/n + b and the GPU peer's to g0 + g1 n
  (cluster/size_report.py's fits) over the counts e0.sh chose by shape,
  leaving out the baseline-only counts (settings.json "baseline": the
  ceiling's 2x31x1 slab and the controller's first release probe from it,
  2x23x1); the balance count; each count's residual from the md fit; and the
  controller's view, the same fits over the start and its probe alone, the
  first pair the controller would identify a fit from;
* static baselines: seconds per 1000 exchanges (numerically the cycle in
  ms) at each count; the oracle static count (the fastest pooled count, so
  chosen on the same data), use-all (the md ceiling) and static-at-start
  (mscouple's derived start, the ceiling here), each against the oracle as
  the mean of the per-seed ratios over the seeds that ran both counts, with
  its standard error (with the number of pairs whose runs ran on different
  hosts), and as the ratio of the pooled medians;
* health: exit codes, run states, segments run, retried segments (failed
  and run again from the last checkpoint), watchdog and teardown events,
  dangerous builds and error lines in the peers' logs, the node type, git
  revision and build flags of each job (env.txt, and earlier<k>/env.txt of a
  resubmitted seed, with a warning when a seed's jobs ran different code),
  and the load on the node's cores outside the job (node_load.jsonl) during
  each run.

Values to read, nothing judged. Needs the repository's mscouple package;
standard library only. e0.sh also takes its md rank counts from
pick_counts() here.
"""

import json
import math
import pathlib
import random
import re
import statistics
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(1, str(REPO))
from mscouple import controller, grid   # noqa: E402  the controller's statistics, the grid rules
import size_report as sr                # noqa: E402  cluster/, this script's directory

RUN = re.compile(r"^n(\d+)(_repeat)?$")
SEED = re.compile(r"^seed(\d+)$")
SEG = re.compile(r"^seg(\d\d)$")
DANGEROUS = re.compile(r"^Dangerous builds\s*=\s*(\d+)", re.M)
# the end of a run's loop, or a run command echoed after it: a neighbor summary before the last of
# these belongs to an earlier run (a minimize, an uncoupled run) than the one the segment ended in
RUN_MARK = re.compile(r"^(?:Loop time of |run\s)", re.M)
ERROR_LINE = re.compile(r"^ERROR|Lost atoms|\b-?nan\b", re.M | re.I)
PROCGRID = re.compile(r"^\s*(\d+) by (\d+) by (\d+) MPI processor grid", re.M)
BOX = re.compile(r"^Created orthogonal box = \((\S+) (\S+) (\S+)\) to \((\S+) (\S+) (\S+)\)", re.M)
GHOST = re.compile(r"ghost atom cutoff = ([0-9.eE+-]+)")
BOUNDARY = re.compile(r"^\s*boundary\s+(\S+)\s+(\S+)\s+(\S+)", re.M)

# Count targets as fractions of the md ceiling: geometric-like steps from the
# ceiling down to a sixth of it, plus 9/20 between 1/2 and 3/8, where the
# sizing jobs put the example's balance count (about 25-28 of 62 md ranks).
FRACTIONS = (1.0, 0.75, 0.5, 0.45, 0.375, 0.25, 1.0 / 6.0)


def shape_factor(n, box, cutoff, periodic, procgrid=None):
    """Ghost over owned volume of n's sub-domain (procgrid, else LAMMPS's grid as mscouple
    predicts it) over that of a cube of the same volume; None when n has no grid."""
    lengths = grid.box_lengths(box) if isinstance(box, dict) else tuple(float(v) for v in box)
    if procgrid is None:
        described = grid.describe(n, lengths, cutoff, periodic=periodic)
        if described is None:
            return None
        ratio = described["ghost_ratio"]
    else:
        ratio = grid._ratio_of_grid(tuple(procgrid), lengths, float(cutoff), tuple(periodic), 3)
    cube = grid.cube_ghost_ratio(n, lengths, cutoff)
    return ratio / cube if cube > 0 else None


def probe_count(start, good):
    """The controller's first release probe from the start (controller._probe_pick): the largest
    grid candidate whose pair with the start spans MIN_RELATIVE_SPREAD, else None."""
    top = start * (1.0 - controller.MIN_RELATIVE_SPREAD) / (1.0 + controller.MIN_RELATIVE_SPREAD)
    below = [c for c in good if c <= top]
    return max(below) if below else None


def pick_counts(ceiling, start, box, cutoff, periodic, fractions=FRACTIONS):
    """(counts, baseline, probe) for E0 on a md box with this ceiling and derived start.

    For each target fraction of the ceiling, among the grid candidates within
    grid.NEARBY_FRACTION of the target, those whose shape factor is within
    grid.GRID_TOLERANCE of the best there, the one nearest the target (ties
    downward). grid.candidates also admits counts whose grid needs one ghost
    swap per dimension whatever its shape, such as 62 = 2x31x1 on the E0 box;
    the shape test here keeps them out of the fitted counts. The ceiling and
    the start, when not picked, are the baseline: run as use-all and
    static-at-start, left out of the fits; so is the controller's first
    release probe from the start (probe_count), the count a run from the
    start measures next, slab or not.
    """
    good = grid.candidates(ceiling, box, cutoff, node_slots=ceiling + 2, periodic=periodic)
    shape = {c: shape_factor(c, box, cutoff, periodic) for c in good}
    picks = []
    for fraction in fractions:
        target = fraction * ceiling
        reach = max(1.0, target * grid.NEARBY_FRACTION)   # at least one count away, as grid's window
        near = [c for c in good if abs(c - target) <= reach and shape[c] is not None]
        if not near:
            continue
        best = min(shape[c] for c in near)
        fit = [c for c in near if shape[c] <= (1.0 + grid.GRID_TOLERANCE) * best]
        pick = min(fit, key=lambda c: (abs(c - target), c))
        if pick not in picks:
            picks.append(pick)
    probe = probe_count(start, good)
    baseline = sorted({ceiling, start, probe} - set(picks) - {None})
    return sorted(picks, reverse=True), baseline, probe


def run_order(seed, counts):
    """Descending for seeds 0, 3, ..., ascending for 1, 4, ..., shuffled by the seed for 2, 5, ...:
    a drift over the task enters the count differences of the first two with opposite signs."""
    order = sorted(counts)
    if seed % 3 == 0:
        order.reverse()
    elif seed % 3 == 2:
        random.Random(seed).shuffle(order)
    return order


def median(values):
    vals = [v for v in values if v is not None and math.isfinite(v)]
    return statistics.median(vals) if vals else None


def rel_sd(values):
    vals = [v for v in values if v is not None]
    if len(vals) < 2 or not statistics.fmean(vals):
        return None
    return statistics.stdev(vals) / statistics.fmean(vals)


def pct(v, digits=2):
    return "-" if v is None else f"{100.0 * v:.{digits}f}"


def seed_dirs(paths):
    out, seen = [], set()
    for p in map(pathlib.Path, paths):
        if not p.is_dir():
            print(f"not a directory: {p}")
            continue
        children = sorted((q for q in p.iterdir() if q.is_dir() and SEED.match(q.name)),
                          key=lambda q: int(SEED.match(q.name).group(1)))
        if not children and ((p / "settings.json").exists()
                             or any(RUN.match(q.name) for q in p.iterdir() if q.is_dir())):
            children = [p]
        for d in children:
            if d.resolve() not in seen:      # a parent and one of its seeds name that seed once
                seen.add(d.resolve())
                out.append(d)
    return out


def aligned(seg):
    """[(md record, dpd record)] of a segment's windows, aligned by cycle_start as the controller does."""
    md = {int(r["cycle_start"]): r for r in sr.jsonl(seg / "md_monitor.jsonl") if "cycle_start" in r}
    gpu = {int(r["cycle_start"]): r for r in sr.jsonl(seg / "dpd_monitor.jsonl") if "cycle_start" in r}
    return [(md[s], gpu[s]) for s in sorted(md.keys() & gpu.keys())]


def controller_wait(seg, pairs):
    """(steady window of the first stationary verdict or None, CUSUM alarms, windows the CUSUM
    watched): the segment's aligned windows replayed through the controller's SegmentTelemetry,
    assess() after every window. The CUSUM watches a window only once assess() has armed it."""
    tel = controller.SegmentTelemetry(seg, "md", "dpd")
    first, watched = None, 0
    for m, g in pairs:
        watched += tel.reference is not None
        tel._add(m, g)
        if tel.steady_seen:
            stationary, _, _ = tel.assess()
            if stationary and first is None:
                first = tel.steady_seen
    return first, tel.changes, watched


def segment_stats(seg):
    """The steady windows' statistics of one segment; None with fewer than three steady windows."""
    every = aligned(seg)
    pairs = every[1:]                 # the first aligned window is the post-start transient
    if len(pairs) < 3:
        return None
    rows = [(m["cycle_ms_mean"], sr.active(m), sr.active(g)) for m, g in pairs]
    op = controller.summarize_windows(rows)
    _, _, rho, tau = controller.summarize([r[0] for r in rows])
    first, alarms, watched = controller_wait(seg, every)

    def med(peer, value):
        return sr.median_of([m if peer == "md" else g for m, g in pairs], value)
    return dict(op=op, rho=rho, tau=tau, windows=len(rows), ctl_first=first, ctl_alarms=alarms,
                ctl_watched=watched, window_cycles=statistics.median(m["cycles"] for m, _ in pairs),
                recv_md=med("md", lambda r: r["recv_ms_mean"]), recv_gpu=med("dpd", lambda r: r["recv_ms_mean"]),
                gpu_mui=med("dpd", lambda r: r["mui_work_ms_mean"]), kb_rank=med("dpd", sr.kb_per_rank),
                gpu_paircomm=med("dpd", lambda r: r["timer_pair_ms_mean"] + r["timer_comm_ms_mean"]),
                gpu_modify=med("dpd", sr.modify_other))


def md_geometry(run):
    """(processor grid, box lengths, ghost cutoff, periodic flags) from the first segment's md.log."""
    raw = sr.text(run / "seg00" / "md.log")
    procgrid = PROCGRID.search(raw)
    box = BOX.search(raw)
    ghost = GHOST.search(raw)
    bound = BOUNDARY.search(raw)
    lengths = (tuple(float(box.group(k + 4)) - float(box.group(k + 1)) for k in range(3)) if box else None)
    return (tuple(int(v) for v in procgrid.groups()) if procgrid else None, lengths,
            float(ghost.group(1)) if ghost else None,
            tuple(t == "p" for t in bound.groups()) if bound else (True, True, True))


def run_stats(run):
    """Segments, transitions, events and health of one run directory n<n> or n<n>_repeat."""
    records = sr.jsonl(run / "segments.jsonl")
    by_index = {r["segment"]: r for r in records if not r.get("event") and "segment" in r}
    segs = []
    for seg in sorted(p for p in run.iterdir() if p.is_dir() and SEG.match(p.name)) if run.is_dir() else []:
        stats = segment_stats(seg)
        rec = by_index.get(int(SEG.match(seg.name).group(1)), {})
        t0, wall = rec.get("t_launch"), rec.get("wall_s")
        segs.append(dict(name=seg.name, stats=stats, t_launch=t0, wall_s=wall, error=rec.get("error"),
                         window=rec.get("window"),
                         t_mid=(t0 + wall / 2.0) if t0 is not None and wall is not None else None,
                         exit_code=rec.get("exit_code"), finished=bool(rec.get("finished"))))
    steady = [s for s in segs if s["stats"]]
    transitions = [r["cost_s"] for r in records if r.get("event") == "transition" and r.get("cost_s") is not None]
    events = [r["event"] for r in records if r.get("event") in ("retry", "watchdog", "teardown_failure")]
    dangerous, errors, unchecked = 0, 0, []
    for seg in segs:
        for log in ("md.log", "dpd.log"):
            raw = sr.text(run / seg["name"] / log)
            dangerous += sum(int(x) for x in DANGEROUS.findall(raw))
            errors += len(ERROR_LINE.findall(raw))
            # LAMMPS prints the neighbor summary at the end of a run (post yes): the run a segment
            # ended in has none when it stopped at a boundary (post no), crashed, or checked nothing
            summaries = [m.start() for m in DANGEROUS.finditer(raw)]
            marks = [m.start() for m in RUN_MARK.finditer(raw)]
            if raw and (not summaries or (marks and marks[-1] > summaries[-1])) and seg["name"] not in unchecked:
                unchecked.append(seg["name"])
    state = sr.load_json(run / "run.json") or {}
    hosts = sorted({str(j.get("host", "?")).split(".")[0] for j in state.get("jobs", [])}) or ["?"]
    jobs = sorted({str(j.get("job")) for j in state.get("jobs", []) if j.get("job")})
    out = dict(segments=segs, steady=steady, transitions=transitions, dangerous=dangerous, errors=errors,
               unchecked=unchecked, events=events, failed_segments=sum(1 for s in segs if s["error"]),
               windows_used=sorted({s["window"] for s in segs if s["window"] is not None}),
               state=state.get("state"), hosts=hosts, jobs=jobs, geometry=md_geometry(run),
               rc=sr.text(run.parent / f"{run.name}.rc").strip() or "?")
    if steady:
        for key in ("cycle", "cpu", "gpu"):
            out[key] = median(s["stats"]["op"][key] for s in steady)
        for key in ("recv_md", "recv_gpu", "gpu_mui", "kb_rank", "gpu_paircomm", "gpu_modify"):
            out[key] = median(s["stats"][key] for s in steady)
        # a failed segment's wall time includes the failure (a watchdog's silence), so it is no time point
        timed = [(s["t_mid"], s["stats"]["op"]["cycle"]) for s in steady if s["t_mid"] is not None and not s["error"]]
        line = sr.fit_line(timed) if len(timed) >= 2 else None
        out["trend"] = line[1] * 3600.0 / out["cycle"] if line and out["cycle"] else None
        t_first = min((s["t_launch"] for s in segs if s["t_launch"] is not None), default=None)
        ends = [s["t_launch"] + s["wall_s"] for s in segs if s["t_launch"] is not None and s["wall_s"] is not None]
        out["span"] = (t_first, max(ends)) if t_first is not None and ends else None
    return out


def between(groups, key):
    """(relative variance, degrees of freedom): controller._between for one quantity over groups of
    same-count operating points."""
    ss, dof, within = 0.0, 0, []
    for ops in groups:
        values = [op[key] for op in ops if op.get(key)]
        if len(values) < 2:
            continue
        mean = statistics.fmean(values)
        ss += sum(((v - mean) / mean) ** 2 for v in values)
        dof += len(values) - 1
        within.extend((op.get(f"se_{key}") or 0.0) ** 2 for op in ops if op.get(key))
    return (max(0.0, ss / dof - statistics.fmean(within)) if dof else None), dof


def node_load(seed_dir, span):
    """(mean, max) busy cores outside the job's cpuset during span, from node_load.jsonl."""
    if not span:
        return None, None
    rows = [r for r in sr.jsonl(seed_dir / "node_load.jsonl")
            if span[0] <= r.get("t", -1) <= span[1] and r.get("busy_outside") is not None]
    if not rows:
        return None, None
    vals = [r["busy_outside"] for r in rows]
    return statistics.fmean(vals), max(vals)


REPORT_ONLY = {"cluster/e0_report.py", "cluster/size_report.py"}


def code_sums(env_path):
    """{path: md5} of the job's code_md5.txt beside its env.txt, without the report-only files."""
    sums = {}
    for line in sr.text(env_path.parent / "code_md5.txt").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] not in REPORT_ONLY:
            sums[parts[1]] = parts[0]
    return sums


def env_line(path):
    env = sr.text(path)
    job = re.search(r"^job:\s*(.+)$", env, re.M)
    host = re.search(r"^host:\s*(\S+)", env, re.M)
    cpu = re.search(r"^Model name:\s*(.+)$", env, re.M)
    gpu = re.search(r"^(NVIDIA[^,\n]*)", env, re.M)
    cpus = re.search(r"^Cpus_allowed_list:\s*(\S+)", env, re.M)
    return (job.group(1).strip() if job else "?", host.group(1) if host else "?",
            cpu.group(1).strip() if cpu else "?", gpu.group(1).strip() if gpu else "?",
            cpus.group(1) if cpus else "?")


def env_files(seed_dir):
    """The seed's job provenance, oldest first: earlier<k>/env.txt of resubmitted jobs, then env.txt."""
    earlier = sorted((p for p in seed_dir.glob("earlier*/env.txt")),
                     key=lambda p: int(re.sub(r"\D", "", p.parent.name) or 0))
    return earlier + ([seed_dir / "env.txt"] if (seed_dir / "env.txt").exists() else [])


def mid(r):
    span = r.get("span")
    return (span[0] + span[1]) / 2.0 if span else None


def main(argv):
    if len(argv) < 2:
        print(__doc__.strip().splitlines()[2].strip())
        return 2
    seeds = seed_dirs(argv[1:])
    if not seeds:
        print("no E0 seed directories (seed<k>/ with runs n<n>) in " + " ".join(argv[1:]))
        return 1
    runs, repeats = {}, {}   # (seed label, n) -> run stats
    settings = {}
    print("E0 static calibration sweep")
    types = set()
    parents = {d.parent.resolve() for d in seeds}
    seed_numbers = {}
    for d in seeds:
        st = sr.load_json(d / "settings.json") or {}
        label = f"seed{st['seed']}" if "seed" in st else d.name
        if "seed" in st:
            seed_numbers.setdefault(st["seed"], []).append(str(d))
        if len(parents) > 1 or label in settings:
            label = f"{d.parent.name}/{d.name}"
        k = 2
        while label in settings:
            label = f"{d.parent.name}/{d.name}#{k}"
            k += 1
        settings[label] = st
        print(f"  {label}: {d}; width {st.get('width', '?')}, {st.get('exchanges', '?')} exchanges in "
              f"{st.get('segments', '?')} segment(s), first window {st.get('first_window', st.get('window', '?'))}; "
              f"ceiling {st.get('ceiling', '?')}, start {st.get('start', '?')}; counts "
              f"{' '.join(map(str, st.get('counts', []))) or '?'} (baseline only: "
              f"{' '.join(map(str, st.get('baseline', []))) or 'none'}); run order "
              f"{' '.join(map(str, st.get('order', []))) or '?'}")
        sums = []
        for env in env_files(d):
            job, host, cpu, gpu, cpus = env_line(env)
            types.add((cpu, gpu))
            print(f"    job {job}: host {host}; {cpu}; {gpu}; cores {cpus}")
            for line in re.findall(r"^(?:git|dirty|flags):.*$", sr.text(env), re.M):
                print("      " + line)
            sums.append((job, code_sums(env)))
        known = [(job, c) for job, c in sums if c]
        if any(c != known[0][1] for _, c in known[1:]):
            changed = sorted({f for _, c in known for f in c if any(o.get(f) != c.get(f) for _, o in known)})
            print(f"    WARNING: this seed's jobs ran different code ({', '.join(changed[:6])}"
                  f"{', ...' if len(changed) > 6 else ''}); its runs pool across that change")
        for run in sorted((p for p in d.iterdir() if p.is_dir() and RUN.match(p.name)),
                          key=lambda p: (int(RUN.match(p.name).group(1)), p.name)):
            match = RUN.match(run.name)
            r = run_stats(run)
            r["load"] = node_load(d, r.get("span"))
            (repeats if match.group(2) else runs)[(label, int(match.group(1)))] = r
        windows = sorted({w for (s, _), r in list(runs.items()) + list(repeats.items()) if s == label
                          for w in r["windows_used"]})
        if windows:
            print(f"    windows used: {' '.join(map(str, windows))} exchanges")
    for number, dirs in sorted(seed_numbers.items()):
        if len(dirs) > 1:
            print(f"  note: seed {number} appears in {len(dirs)} directories ({', '.join(dirs)}); "
                  "they are distinct realizations only if their jobs were")
    if len(types) > 1:
        print("  WARNING: the jobs ran on different node types; pool them with care")
    if not runs:
        print("no runs n<n>")
        return 1
    counts = sorted({n for _, n in runs})
    labels = sorted({s for s, _ in runs})
    baseline_only = {n for st in settings.values() for n in st.get("baseline", [])}

    print()
    print("Runs: segment medians over the steady windows, ms per exchange; kappa = relative window scatter of")
    print("  the cycle; rho, tau = its lag-1 autocorrelation and integrated time; outside = busy cores outside")
    print("  the job's cpuset during the run (mean/max); transitions = same-count boundary costs, s")
    print(f"{'run':>18} {'host':>9} {'seg':>3} {'cycle':>8} {'md act':>8} {'GPU act':>8} {'kappa%':>7} {'rho':>5} "
          f"{'tau':>5} {'trend%/h':>8} {'transitions':>15} {'outside':>9} {'dang':>4} {'err':>3}  state")
    every = sorted([((s, n), r, "") for (s, n), r in runs.items()]
                   + [((s, n), r, "_repeat") for (s, n), r in repeats.items()],
                   key=lambda x: (x[0][1], x[2], x[0][0]))
    for (label, n), r, suffix in every:
        name = f"{label}/n{n}{suffix}"
        steady = r["steady"]
        kappa = median(s["stats"]["op"]["kappa_cycle"] for s in steady)
        rho = median(s["stats"]["rho"] for s in steady)
        tau = median(s["stats"]["tau"] for s in steady)
        tr = r["transitions"]
        trans = f"{statistics.median(tr):.1f} ({len(tr)}, max {max(tr):.1f})" if tr else "-"
        mean_out, max_out = r["load"]
        outside = "-" if mean_out is None else f"{mean_out:.1f}/{max_out:.1f}"
        state = f"{r['state']}, rc {r['rc']}, {len(r['segments'])} seg"
        if r["failed_segments"] or r["events"]:
            state += (f", {r['failed_segments']} failed seg, events: "
                      + (", ".join(f"{r['events'].count(e)} {e}" for e in sorted(set(r["events"]))) or "none"))
        host = ",".join(r["hosts"])
        if not steady:
            print(f"{name:>18} {host:>9} {len(r['segments']):>3}  no segment with three steady windows ({state})")
            continue
        print(f"{name:>18} {host:>9} {len(steady):>3} {sr.fmt(r['cycle']):>8} {sr.fmt(r['cpu']):>8} "
              f"{sr.fmt(r['gpu']):>8} {pct(kappa):>7} {sr.fmt(rho, 2):>5} {sr.fmt(tau, 2):>5} "
              f"{pct(r.get('trend'), 1):>8} {trans:>15} {outside:>9} {r['dangerous']:>4} {r['errors']:>3}  {state}")

    print()
    print("Per count, pooled over the seeds (medians of the run medians), ms per exchange; grid = md's")
    print("  processor grid, shape = its shape factor (1 = a cube; * = baseline only, left out of the fits)")
    print(f"{'n':>4} {'grid':>8} {'shape':>6} {'seeds':>5} {'cycle':>8} {'md act':>8} {'GPU act':>8} {'GPU MUI':>8} "
          f"{'recv md/GPU':>12} {'KB/rank':>8} {'Pair+Comm':>9} {'Mod-oth':>8}")
    pooled = {}
    for n in counts:
        rs = [runs[(s, n)] for s in labels if (s, n) in runs and runs[(s, n)]["steady"]]
        if not rs:
            continue
        p = {key: median(r.get(key) for r in rs) for key in
             ("cycle", "cpu", "gpu", "gpu_mui", "recv_md", "recv_gpu", "kb_rank", "gpu_paircomm", "gpu_modify")}
        p["runs"] = rs
        grids = {r["geometry"][0] for r in rs if r["geometry"][0]}
        procgrid, lengths, cutoff, periodic = next((r["geometry"] for r in rs if r["geometry"][0]), rs[0]["geometry"])
        p["grid"] = "x".join(map(str, procgrid)) + ("" if len(grids) <= 1 else "+") if procgrid else "?"
        p["shape"] = (shape_factor(n, lengths, cutoff, periodic, procgrid)
                      if procgrid and lengths and cutoff else None)
        pooled[n] = p
        mark = "*" if n in baseline_only else " "
        print(f"{n:>4} {p['grid']:>8} {sr.fmt(p['shape'], 2):>5}{mark} {len(rs):>5} {sr.fmt(p['cycle']):>8} "
              f"{sr.fmt(p['cpu']):>8} {sr.fmt(p['gpu']):>8} {sr.fmt(p['gpu_mui']):>8} "
              f"{sr.fmt(p['recv_md'], 2) + '/' + sr.fmt(p['recv_gpu'], 2):>12} {sr.fmt(p['kb_rank'], 0):>8} "
              f"{sr.fmt(p['gpu_paircomm']):>9} {sr.fmt(p['gpu_modify']):>8}")

    print()
    print("Noise per count, relative (%): kappa, rho, tau = medians over all segments; se = a segment median's")
    print("  standard error; 8 tau = the steady windows 8 effective windows take at the segment's tau; ctl wait =")
    print("  the steady window at which the controller's stationarity test first passes (median over the")
    print("  segments; 'n/m' when it passed in n of m), with its seconds; alarms = its CUSUM alarms over the")
    print("  windows the CUSUM watched (it arms after 26 tau steady windows; 'unarmed' when it never did);")
    print("  between-seg = sqrt of the controller's between-segment variance (dof); between-seed = sd of the")
    print("  run medians; trend = median over the seeds")
    print(f"{'n':>4} {'kappa':>6} {'rho':>5} {'tau':>5} {'se':>6} {'8 tau':>6} {'ctl wait':>14} {'alarms':>9} "
          f"{'between-seg':>14} {'between-seed':>12} {'trend%/h':>8}")
    all_alarms = all_watched = 0
    for n, p in pooled.items():
        segs = [s["stats"] for r in p["runs"] for s in r["steady"]]
        tau = median(s["tau"] for s in segs)
        need = math.ceil(controller.MIN_EFFECTIVE * tau) if tau else None
        wcyc = median(s["window_cycles"] for s in segs)
        firsts = [s["ctl_first"] for s in segs if s["ctl_first"] is not None]
        if firsts:
            first = statistics.median(firsts)
            wait = f"{first:.0f} ({first * wcyc * p['cycle'] / 1000.0:.0f} s)"
            if len(firsts) < len(segs):
                wait = f"{first:.0f} ({len(firsts)}/{len(segs)})"
        else:
            wait = f"never (0/{len(segs)})"
        watched = sum(s["ctl_watched"] for s in segs)
        alarms = sum(s["ctl_alarms"] for s in segs)
        all_alarms, all_watched = all_alarms + alarms, all_watched + watched
        rate = "unarmed" if watched <= 0 else f"{alarms}/{watched}"
        var, dof = between([[s["stats"]["op"] for s in r["steady"]] for r in p["runs"]], "cycle")
        bseg = "-" if var is None else f"{pct(math.sqrt(var))} ({dof})"
        print(f"{n:>4} {pct(median(s['op']['kappa_cycle'] for s in segs)):>6} "
              f"{sr.fmt(median(s['rho'] for s in segs), 2):>5} {sr.fmt(tau, 2):>5} "
              f"{pct(median(s['op']['se_cycle'] for s in segs), 3):>6} {'-' if need is None else need:>6} "
              f"{wait:>14} {rate:>9} {bseg:>14} {pct(rel_sd([r['cycle'] for r in p['runs']])):>12} "
              f"{pct(median(r.get('trend') for r in p['runs']), 1):>8}")
    print(f"CUSUM over every count: {all_alarms} alarm(s) in {all_watched} watched windows; by design one false "
          f"alarm per {controller.CUSUM_ARL0:.0f} watched windows")
    groups = [[s["stats"]["op"] for s in r["steady"]] for p in pooled.values() for r in p["runs"]]
    print("Between-segment relative sd pooled over every count and seed (the controller's _between):")
    for key, label in (("cycle", "cycle"), ("cpu", "md active service"), ("gpu", "GPU active service")):
        var, dof = between(groups, key)
        print(f"  {label:>18}: " + ("-" if var is None else f"{pct(math.sqrt(var))}% ({dof} dof)"))
    costs = [c for r in list(runs.values()) + list(repeats.values()) for c in r["transitions"]]
    if costs:
        print(f"Same-count transitions: {len(costs)}, median {statistics.median(costs):.2f} s, "
              f"max {max(costs):.2f} s")

    if repeats:
        print()
        print("Drift over each task: the repeat of the task's first count at its end against the first run; se =")
        print("  the change's standard error from the two runs' segment medians")
        print(f"{'run':>12} {'first':>8} {'repeat':>8} {'change%':>8} {'se%':>6} {'hours':>6} {'%/h':>7} "
              f"{'md act%':>8} {'GPU act%':>8}")
        for (label, n), again in sorted(repeats.items()):
            first = runs.get((label, n))
            if not first or not first.get("cycle") or not again.get("cycle"):
                print(f"{label + '/n' + str(n):>12}  not comparable (a run without steady telemetry)")
                continue
            change = again["cycle"] / first["cycle"] - 1.0
            t0, t1 = mid(first), mid(again)
            hours = (t1 - t0) / 3600.0 if t0 is not None and t1 is not None else None
            across = first["jobs"] != again["jobs"] or first["hosts"] != again["hosts"]
            per_hour = change / hours if hours and not across else None

            def rel_se(r):
                meds = [s["stats"]["op"]["cycle"] for s in r["steady"]]
                return statistics.stdev(meds) / statistics.fmean(meds) / math.sqrt(len(meds)) if len(meds) >= 2 else None
            ses = [rel_se(first), rel_se(again)]
            se = math.sqrt(sum(v * v for v in ses)) if None not in ses else None
            note = ""
            if across:
                note = (f"  across jobs {'/'.join(first['jobs']) or '?'} and {'/'.join(again['jobs']) or '?'}, hosts "
                        f"{','.join(first['hosts'])} and {','.join(again['hosts'])}: not a drift within one task")
            print(f"{label + '/n' + str(n):>12} {first['cycle']:8.1f} {again['cycle']:8.1f} {pct(change):>8} "
                  f"{pct(se):>6} {sr.fmt(hours, 2):>6} {pct(per_hour):>7} "
                  f"{pct(again['cpu'] / first['cpu'] - 1.0 if first.get('cpu') and again.get('cpu') else None):>8} "
                  f"{pct(again['gpu'] / first['gpu'] - 1.0 if first.get('gpu') and again.get('gpu') else None):>8}"
                  + note)

    if not pooled:
        print("no run with steady telemetry")
        return 1
    fitted = {n: p for n, p in pooled.items() if n not in baseline_only}
    fit = sr.fit_inverse([(n, p["cpu"]) for n, p in fitted.items() if p["cpu"] is not None])
    print()
    if fit is None:
        print("Fits: fewer than two counts measured")
    else:
        a, b = fit
        gfit = sr.fit_line([(n, p["gpu"]) for n, p in fitted.items() if p["gpu"] is not None])
        g0, g1 = (gfit if gfit and gfit[1] > 0 else
                  (median(p["gpu"] for p in fitted.values()), 0.0))
        n_bal = sr.balance(a, b, g0, g1)
        used = " ".join(str(n) for n in fitted)
        print(f"Fits over the counts {used}: md act = {a:.0f}/n + {b:.2f}; GPU act = {g0:.2f} + {g1:.4f} n; "
              f"balance {sr.fmt(n_bal)} md ranks")
        print("  residuals per count (%), md / GPU (* = left out of the fits): " + ", ".join(
            f"{n}{'*' if n in baseline_only else ''} {pct(p['cpu'] / (a / n + b) - 1.0, 1)}"
            f"/{pct(p['gpu'] / (g0 + g1 * n) - 1.0 if p['gpu'] is not None else None, 1)}"
            for n, p in pooled.items() if p["cpu"] is not None))
    for start, probe in sorted({(st.get("start"), st.get("probe")) for st in settings.values()
                                if st.get("start") and st.get("probe")}):
        pair = [pooled.get(start), pooled.get(probe)]
        if None in pair or any(p["cpu"] is None or p["gpu"] is None for p in pair):
            continue
        ca, cb = sr.fit_inverse([(start, pair[0]["cpu"]), (probe, pair[1]["cpu"])])
        line = sr.fit_line([(start, pair[0]["gpu"]), (probe, pair[1]["gpu"])])
        h0, h1 = line if line and line[1] > 0 else (statistics.fmean(p["gpu"] for p in pair), 0.0)
        print(f"Controller's view, the start {start} and its probe {probe} alone: md act = {ca:.0f}/n + {cb:.2f}; "
              f"GPU act = {h0:.2f} + {h1:.4f} n; balance {sr.fmt(sr.balance(ca, cb, h0, h1))} md ranks")

    print()
    print("Static baselines: seconds per 1000 exchanges (= cycle ms), pooled over the seeds. Against the oracle:")
    print("  the mean of the per-seed ratios over the k seeds that ran both counts, its standard error, and the")
    print("  ratio of the pooled medians. The oracle is the fastest pooled count, chosen on these same data, so")
    print("  the gaps against it lean high by about its noise")
    best_cycle, best_n = min((p["cycle"], n) for n, p in pooled.items() if p["cycle"] is not None)
    ceilings = {st.get("ceiling") for st in settings.values()} - {None}
    starts = {st.get("start") for st in settings.values()} - {None}

    def gap(n):
        ratios, across = [], 0
        for s in labels:
            r, o = runs.get((s, n)), runs.get((s, best_n))
            if r and o and r.get("cycle") and o.get("cycle"):
                ratios.append(r["cycle"] / o["cycle"] - 1.0)
                across += r["hosts"] != o["hosts"]
        mean = statistics.fmean(ratios) if ratios else None
        se = statistics.stdev(ratios) / math.sqrt(len(ratios)) if len(ratios) >= 2 else None
        return mean, se, f"{len(ratios)}" + (f", {across} across hosts" if across else "")

    def against(n, label):
        p = pooled.get(n)
        if p is None or p["cycle"] is None:
            print(f"  {label:>16}: {n} md ranks, not measured")
            return
        mean, se, k = gap(n)
        print(f"  {label:>16}: {n} md ranks, {p['cycle']:.1f} s; {pct(mean, 1)}% over [{k}] seed(s)"
              + ("" if se is None else f" (se {pct(se, 1)}%)")
              + f"; pooled medians {pct(p['cycle'] / best_cycle - 1.0, 1)}%")
    print(f"  {'oracle static':>16}: {best_n} md ranks, {best_cycle:.1f} s (fastest of {len(pooled)} measured counts)")
    for c in sorted(ceilings):
        against(c, "use-all")
    for c in sorted(starts):
        against(c, "static-at-start")
    for n, p in pooled.items():
        if p["cycle"] is not None:
            mean, se, k = gap(n)
            print(f"    {n:>4} md ranks: {p['cycle']:8.1f} s  {pct(mean, 1):>6}%"
                  + ("" if se is None else f" (se {pct(se, 1)}%)") + f"  [{k}]")
    bad = [f"{s}/n{n}{suffix}" for (s, n), r, suffix in every
           if r["rc"] != "0" or r["state"] != "finished" or r["dangerous"] or r["errors"]
           or r["failed_segments"] or r["events"]]
    print()
    def before_last(r):
        return r["unchecked"] == [x["name"] for x in r["segments"][:-1]]
    usual = sum(1 for _, r, _ in every if r["unchecked"] and before_last(r))
    blind = "; ".join(([f"{usual} of {len(every)} runs, their segments before the last"] if usual else [])
                      + [f"{s}/n{n}{suffix} {', '.join(r['unchecked'])}" for (s, n), r, suffix in every
                         if r["unchecked"] and not before_last(r)])
    print("Health: " + ("every run finished with rc 0, no failed or retried segment, no dangerous builds and "
                        "no error lines" if not bad else "check " + ", ".join(bad))
          + (f". Dangerous builds come from LAMMPS's neighbor summary at the end of a segment's last run, "
             f"which these did not print (a run stopped at a boundary prints none): {blind} unchecked"
             if blind else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
