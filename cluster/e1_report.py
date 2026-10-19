#!/usr/bin/env python3
"""Summary of the E1 mechanism smoke written by cluster/e1.sh.

    python cluster/e1_report.py DIR

DIR is an E1 directory (cluster/results/e1_<job id>) with the runs `fixed`
(60 -> 32 -> 60 md ranks on the job's node) and `grow` (60 -> 126 -> 60
through satellite jobs). Per run: its state with the reason it ended, and the
end of its output when it failed. Per segment: the md ranks, the nodes each
peer ran on, the steady telemetry windows (all but each segment's first, as
the controller takes them) with the median cycle and each peer's active
service (cluster/e0_report.py's segment statistics), the GPU peer's MUI work,
the transition cost into the segment and, for a failed segment, the lines of
its mpirun log that name a failure (the manager's own rule). A segment without
a record (its boundary did not verify, or the run ended inside it) takes its
hosts from the drivers' statuses and, as the run's last, the run's reason.
Readings: each segment's cycle against segment 2's (60 md ranks as in
segment 0, but started from a restart as segment 1 is), and the GPU peer's
MUI work in segment 0 against segment 2 (E0's first-segment effect). Then the pool right
before the grow run (alloc_grow.json: whole idle nodes, spare cores, the
fabric features a satellite must carry, the memory per CPU it asks for, how
long it may take to start), each growth attempt (slots wanted and gained, the
wait allowed, each satellite's start after sbatch, the ssh check and the
locked-memory limit there), the satellites' nodes (satellite_nodes.txt: CPU
type) and Slurm's account of the satellite jobs (satellites.txt), the
manager's growth, schedule and failure lines, and health: exit codes, run
states, retried segments, dangerous builds, error lines, and whether the grow
run ran on a satellite at all. Values to read, nothing judged; standard
library and the repository's mscouple package only.
"""

import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import e0_report as e0      # noqa: E402  segment statistics, run statistics, formatting; puts the repo on the path
import size_report as sr    # noqa: E402
from mscouple import manager as mgr   # noqa: E402  the rule the manager reads mpirun's log with

RUNS = ("fixed", "grow")
# the manager's lines on growth, the schedule and failures: the tag right after the timestamp
MANAGER_LINE = re.compile(r"^\[manager [\d:]+\] (grow|shrink|blacklist|elastic|schedule|segment \d+ failed|"
                          r"segment \d+: (mpirun|no progress|satellite)|SIG\w+ received|final boundary|satellite boundary)")
NODE_FIELDS = re.compile(r"\b(NodeName|CPUTot|RealMemory|ThreadsPerCore)=(\S+)")
# a driver's normal last line, which names no failure although it says "exited"
DRIVER_NOTE = re.compile(r"^\[driver \S+ [\d:]+\] (exited at checkpoint|script finished)$")
NODE_FEATURES = ("chip_type_", "cpu_gen_", "interconnect_")


def short(host):
    return str(host).split(".")[0]


def status_hosts(seg):
    """{peer: {host: ranks}} from the drivers' statuses of a segment (short host names)."""
    out = {}
    for path in sorted(seg.glob("*.status.json")):
        hosts = (sr.load_json(path) or {}).get("hosts") or {}
        if hosts:
            out[path.name.split(".")[0]] = {short(h): n for h, n in hosts.items()}
    return out


def failure_lines(seg, limit=10):
    """The lines of a segment's mpirun log that name a failure, as the manager reads it; else its last 5."""
    lines = [line.rstrip() for line in sr.text(seg / "coupling.log").splitlines()
             if line.strip() and not line.rstrip().endswith("(ignored)")][-400:]
    named = [line for line in lines if not DRIVER_NOTE.match(line)
             and (mgr.FAILURE_WORDS.search(line) or mgr.DAEMON_NODE.search(line))]
    return named[-limit:] if named else lines[-5:]


def segment_rows(run, reason):
    """One dict per segment directory of a run: index, md ranks, hosts and nodes per peer, statistics,
    transition cost, error, md solver per host, directory."""
    records = sr.jsonl(run / "segments.jsonl")
    by_index = {r["segment"]: r for r in records if not r.get("event") and "segment" in r}
    costs = {r["segment"]: r.get("cost_s") for r in records if r.get("event") == "transition"}
    segs = sorted(p for p in run.iterdir() if p.is_dir() and e0.SEG.match(p.name))
    rows = []
    for k, seg in enumerate(segs):
        index = int(e0.SEG.match(seg.name).group(1))
        rec = by_index.get(index)
        if rec is not None:
            ranks = (rec.get("ranks") or {}).get("md")
            hosts = {peer: {short(h): n for h, n in per.items()} for peer, per in (rec.get("hosts") or {}).items()}
            error = rec.get("error")
        else:
            # no record: the boundary did not verify, or the run ended inside this segment
            hosts = status_hosts(seg)
            ranks = sum(hosts.get("md", {}).values()) or None
            error = reason if k == len(segs) - 1 and reason else None
        rows.append(dict(index=index, ranks=ranks, hosts=hosts, stats=e0.segment_stats(seg),
                         cost=costs.get(index), error=error, dir=seg,
                         solver=(((rec or {}).get("solver_by_host") or {}).get("md") or {}),
                         nodes={peer: ",".join(f"{h} {n}" for h, n in sorted(per.items()))
                                for peer, per in hosts.items()}))
    return rows


def readings(rows):
    """Each segment's cycle against segment 2's, and segment 0's GPU MUI work against segment 2's."""
    by = {r["index"]: r for r in rows if r["stats"]}
    ref = by.get(2)
    if not ref:
        return []
    out = []
    cycle = ref["stats"]["op"]["cycle"]
    for k in (0, 1):
        if k in by and cycle:
            out.append(f"cycle seg{k:02d} ({by[k]['ranks']} md ranks) / seg02 ({ref['ranks']}): "
                       f"{by[k]['stats']['op']['cycle'] / cycle:.3f}")
    mui = ref["stats"]["gpu_mui"]
    if 0 in by and mui and by[0]["stats"]["gpu_mui"]:
        out.append(f"GPU MUI work seg00 / seg02: {by[0]['stats']['gpu_mui'] / mui:.3f}")
    return out


def acquisition_text(r):
    """The pool's account of one acquisition in a grow record: the limits asked, the alternative and the
    satellites cancelled for it, the pending ones with Slurm's expected start, the starts and the ssh check."""
    cancelled = r.get("cancelled") or {}
    return ((f", asked --time={r['time_limit']}" if r.get("time_limit") else "")
            + (f" --time-min={r['time_min']}" if r.get("time_min") else "")
            + (f" (--time-min refused: {r['time_min_refused']})" if r.get("time_min_refused") else "")
            + (f", alternative {r['alternative']}" if r.get("alternative") else "")
            + "".join(f", {job} {'cancelled when the other option was kept' if job in cancelled else 'pending'} "
                      f"({p.get('reason') or '?'}, Slurm's expected start {p.get('expected_start') or 'unknown'})"
                      for job, p in (r.get("pending") or {}).items())
            + "".join(f", {job} cancelled ({why})" for job, why in cancelled.items()
                      if job not in (r.get("pending") or {}))
            + (f", start after sbatch {r['starts']} s" if r.get("starts") else "")
            + (f", ssh check {r['ssh_s']} s" if r.get("ssh_s") is not None else "")
            + (f", locked memory there {r['memlock']}" if r.get("memlock") else "")
            + (f", ssh error: {r['ssh_error']}" if r.get("ssh_error") else ""))


def satellite_nodes(path):
    """[(node, CPUs, memory MB, threads per core, CPU and fabric features)] from `scontrol show node`."""
    out = []
    for block in re.split(r"(?=^NodeName=)", sr.text(path), flags=re.M):
        fields = dict(NODE_FIELDS.findall(block))
        if "NodeName" not in fields:
            continue
        active = re.search(r"\bActiveFeatures=(\S+)", block)
        features = [f for f in (active.group(1).split(",") if active else []) if f.startswith(NODE_FEATURES)]
        out.append((fields["NodeName"], fields.get("CPUTot"), fields.get("RealMemory"),
                    fields.get("ThreadsPerCore"), features))
    return out


def tail(path, count=3):
    return [line.rstrip() for line in sr.text(path).splitlines() if line.strip()][-count:]


def main(argv):
    if len(argv) != 2 or not pathlib.Path(argv[1]).is_dir():
        print(__doc__.strip().splitlines()[2].strip())
        return 2
    d = pathlib.Path(argv[1])
    print("E1 mechanism smoke")
    for env in e0.env_files(d):
        job, host, cpu, gpu, cpus = e0.env_line(env)
        print(f"  job {job}: host {host}; {cpu}; {gpu}; cores {cpus}")
        for line in re.findall(r"^(?:git|dirty|flags|ulimit -l):.*$", sr.text(env), re.M):
            print("    " + line)
    offer = sr.load_json(d / "alloc_grow.json") or {}
    pool = offer.get("pool") or {}
    base = {short(h) for h, _ in pool.get("base_nodes") or []} or \
        {short(e0.env_line(env)[1]) for env in e0.env_files(d)}
    if pool:
        print(f"  pool before the grow run: {pool.get('reason')}; partition {pool.get('partition')}; "
              f"fabric {pool.get('fabric')}; memory per CPU {pool.get('mem_per_cpu')} MB; "
              f"start allowed {pool.get('grace_s')} s; whole idle nodes {pool.get('idle_nodes')}; "
              f"spare cores {pool.get('spare_nodes')}; reachable md ceiling {offer.get('reachable_ceiling')}")
    bad, unchecked = [], {}
    for name in RUNS:
        run = d / name
        if not run.is_dir():
            print(f"\n{name}: not run")
            bad.append(f"{name} (not run)")
            continue
        state = sr.load_json(run / "run.json") or {}
        reason = state.get("reason")
        rc = sr.text(d / f"{name}.rc").strip() or "?"
        print(f"\n{name}: state {state.get('state')}, rc {rc}" + (f"; {reason}" if reason else ""))
        if rc != "0":
            for line in tail(d / f"{name}.out"):
                print(f"  out: {line}")
        print(f"{'seg':>3} {'md':>4} {'steady':>6} {'cycle':>8} {'md act':>8} {'GPU act':>8} {'GPU MUI':>8} "
              f"{'cost s':>7}  md nodes (ranks) | dpd")
        rows = segment_rows(run, reason if state.get("state") != "finished" else None)
        for row in rows:
            stats = row["stats"]
            if stats:
                op = stats["op"]
                values = (f"{stats['windows']:>6} {sr.fmt(op['cycle']):>8} {sr.fmt(op['cpu']):>8} "
                          f"{sr.fmt(op['gpu']):>8} {sr.fmt(stats['gpu_mui']):>8}")
            else:
                values = f"{'-':>6} {'fewer than three steady windows':>35}"
            ranks = row["ranks"] if row["ranks"] is not None else "?"
            print(f"{row['index']:>3} {ranks:>4} {values} {sr.fmt(row['cost'], 2):>7}  "
                  f"{row['nodes'].get('md', '?')} | {row['nodes'].get('dpd', '?')}"
                  + (f"  FAILED: {row['error']}" if row["error"] else ""))
            if len(row["solver"]) > 1:
                # md's own work per host (mean/max over its ranks): a slow host sets the cycle
                print("      md solver ms per host, mean/max: " + ", ".join(
                    f"{h} {sr.fmt(v.get('solver_ms_mean'))}/{sr.fmt(v.get('solver_ms_max'))}"
                    for h, v in sorted(row["solver"].items())))
            if row["error"]:
                for line in failure_lines(row["dir"]):
                    print(f"      mpirun: {line}")
        for line in readings(rows):
            print(f"  reading: {line}")
        records = sr.jsonl(run / "segments.jsonl")
        grows = [r for r in records if r.get("event") == "grow"]
        for r in grows:
            took = r.get("acquisition_s", r.get("blocked_s"))
            print(f"  grow: wanted {r.get('wanted')} md ranks, gained {r.get('gained_slots')} slots "
                  f"({'granted' if r.get('gained_slots') else 'none granted'} after {sr.fmt(took, 1)} s"
                  + (f", wait allowed {r['wait_s']} s" if r.get("wait_s") is not None else "") + "), "
                  f"held ranks {r.get('held_ranks')}, satellites {r.get('satellites')} "
                  f"kinds {r.get('satellite_kinds')}" + acquisition_text(r))
        for line in sr.text(run / "manager.log").splitlines():
            if MANAGER_LINE.match(line):
                print("  log: " + line.strip())
        rs = e0.run_stats(run)
        unchecked[name] = rs["unchecked"]
        failed = sum(1 for row in rows if row["error"])
        if (rc != "0" or state.get("state") != "finished" or rs["dangerous"] or rs["errors"]
                or failed or rs["events"]):
            bad.append(f"{name} (rc {rc}, state {state.get('state')}, {failed} failed segment(s), "
                       f"events {rs['events']}, {rs['dangerous']} dangerous builds, {rs['errors']} error lines)")
        if name == "grow":
            # the run's own nodes: the pool's base nodes and the batch hosts of the jobs that ran it
            # (a run kept from an earlier job brings that job's node)
            own = base | {short(j.get("host")) for j in state.get("jobs") or [] if j.get("host")}
            reached = sorted({h for row in rows for per in row["hosts"].values() for h in per} - own)
            if not reached:
                gained = [r.get("gained_slots") for r in grows]
                bad.append(f"grow (never ran on a satellite: slots gained {gained or 'none asked'})")
    nodes = satellite_nodes(d / "satellite_nodes.txt")
    if nodes:
        print("\nsatellite nodes:")
        for node, cpus, mem, threads, features in nodes:
            print(f"  {node}: {cpus} CPUs, {mem} MB, {threads} threads per core; {', '.join(features)}")
    accounts = [line for line in sr.text(d / "satellites.txt").splitlines() if line.strip()]
    if accounts:
        print("\nsatellite jobs (sacct):")
        for line in accounts:
            print("  " + line)
    print()
    blind = "; ".join(f"{name} {', '.join(segs)}" for name, segs in unchecked.items() if segs)
    print("Health: " + ("every run finished with rc 0, no failed or retried segment, no dangerous builds, "
                        "no error lines, and the grow run reached a satellite" if not bad
                        else "check " + "; ".join(bad))
          + (f". Dangerous builds come from LAMMPS's neighbor summary at the end of a segment's last run, "
             f"which these did not print (a run stopped at a boundary prints none): {blind} unchecked"
             if blind else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
