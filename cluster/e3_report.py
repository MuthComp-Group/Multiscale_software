#!/usr/bin/env python3
"""Summary of E3, the final goal, written by cluster/e3.sh.

    python cluster/e3_report.py DIR

DIR is an E3 directory (cluster/results/e3_<job id>) with the runs `auto`
(the user's own -np auto line, growth on, the controller choosing every
count) and `static` (60 md ranks on the job's node for the whole run). The
inputs: the scripts' run lines as scaled (inputs.diff). Per run: its state
with the reason it ended, the end of its output when it failed, and per
segment the md ranks, the nodes each peer ran on, the steady telemetry
windows with the median cycle and each peer's active service, the GPU
peer's MUI work, the transition cost into the segment and its wall time
(cluster/e1_report.py's segment table). For auto: every decision that
changed the count (the controller's, or the manager's start snap and
probes), with what it predicted beside the cycle then measured at the new
count; each growth attempt (slots wanted and gained, the wait allowed, each
satellite's start after sbatch, the ssh check); the manager's growth,
shrink, schedule and failure lines; the satellites' nodes and Slurm's
account of them. Then the comparison: wall time of each run, auto's speedup
over static, the largest md count and node count auto reached and where it
ended, and node-hours (the job's node for the run plus the satellites' held
time). Health: exit codes, run states, failed or retried segments, dangerous
builds and error lines. Values to read, nothing judged; standard library and
the repository's mscouple package only.
"""

import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import e1_report as e1      # noqa: E402  the segment table, failure lines, satellite records
e0, sr = e1.e0, e1.sr

RUNS = ("auto", "static")


def run_wall(run):
    """Seconds from the first segment's launch to the last segment's mpirun exit; None when unknown."""
    records = [r for r in sr.jsonl(run / "segments.jsonl") if not r.get("event")]
    starts = [r["t_launch"] for r in records if isinstance(r.get("t_launch"), (int, float))]
    ends = [r["t_mpirun_exit"] for r in records if isinstance(r.get("t_mpirun_exit"), (int, float))]
    return (max(ends) - min(starts)) if starts and ends else None


def segment_walls(run):
    return {r["segment"]: r.get("wall_s") for r in sr.jsonl(run / "segments.jsonl")
            if not r.get("event") and "segment" in r}


def hostlist_count(text):
    """Number of nodes in a Slurm hostlist such as 'node[0425-0427,0500],node0612'."""
    count = 0
    for item in re.findall(r"[^,\[]+(?:\[[^\]]*\])?", text or ""):
        ranges = re.search(r"\[([^\]]*)\]", item)
        if not ranges:
            count += 1 if item.strip() else 0
            continue
        for part in ranges.group(1).split(","):
            lo, _, hi = part.partition("-")
            count += (int(hi) - int(lo) + 1) if hi.isdigit() and lo.isdigit() else 1
    return count


def elapsed_s(text):
    """Seconds of a sacct Elapsed such as '1-02:03:04', '02:03:04' or '03:04'."""
    days, _, rest = (text or "").rpartition("-")
    parts = [int(p) for p in rest.split(":") if p.isdigit()]
    while len(parts) < 3:
        parts.insert(0, 0)
    return (int(days) if days.isdigit() else 0) * 86400 + parts[-3] * 3600 + parts[-2] * 60 + parts[-1]


def satellite_node_seconds(path):
    """Node-seconds the satellite jobs held (sacct: Elapsed x nodes), and how many there were."""
    lines = [line for line in sr.text(path).splitlines() if line.strip()]
    if len(lines) < 2:
        return 0.0, 0
    head = lines[0].split("|")
    total, jobs = 0.0, 0
    for line in lines[1:]:
        row = dict(zip(head, line.split("|")))
        if not row.get("JobID") or not row.get("Start") or row.get("Start") in ("Unknown", "None"):
            continue
        jobs += 1
        total += elapsed_s(row.get("Elapsed")) * max(1, hostlist_count(row.get("NodeList")))
    return total, jobs


def decisions(run):
    """The decision records that changed the count, in order."""
    out = []
    for r in sr.jsonl(run / "decisions.jsonl"):
        if r.get("choice") is not None and r.get("current_ranks") is not None and r["choice"] != r["current_ranks"]:
            out.append(r)
    return out


def main(argv):
    if len(argv) != 2 or not pathlib.Path(argv[1]).is_dir():
        print(__doc__.strip().splitlines()[2].strip())
        return 2
    d = pathlib.Path(argv[1])
    settings = sr.load_json(d / "settings.json") or {}
    print(f"E3: example_couette at {settings.get('exchanges', '?')} exchanges from one node")
    for env in e0.env_files(d):
        job, host, cpu, gpu, cpus = e0.env_line(env)
        print(f"  job {job}: host {host}; {cpu}; {gpu}; cores {cpus}")
        for line in re.findall(r"^(?:git|dirty|flags|mpirun|ulimit -l):.*$", sr.text(env), re.M):
            print("    " + line)
    for line in sr.text(d / "inputs.diff").splitlines():
        if re.match(r"^[-+]\s*run\s+\d+", line):
            print(f"  inputs: {line}")
    offer = sr.load_json(d / "alloc_grow.json") or {}
    pool = offer.get("pool") or {}
    base = {e1.short(h) for h, _ in pool.get("base_nodes") or []} or \
        {e1.short(e0.env_line(env)[1]) for env in e0.env_files(d)}
    if pool:
        print(f"  pool before the auto run: {pool.get('reason')}; fabric {pool.get('fabric')}; memory per CPU "
              f"{pool.get('mem_per_cpu')} MB; start allowed {pool.get('grace_s')} s; whole idle nodes "
              f"{len(pool.get('idle_nodes') or [])} {[h for h, _ in pool.get('idle_nodes') or []][:12]}; "
              f"spare-core nodes {len(pool.get('spare_nodes') or [])}; reachable md ceiling "
              f"{offer.get('reachable_ceiling')}")

    bad, walls, summary = [], {}, {}
    for name in RUNS:
        run = d / name
        if not run.is_dir():
            print(f"\n{name}: not run")
            if name in (settings.get("runs") or RUNS):
                bad.append(f"{name} (not run)")
            continue
        state = sr.load_json(run / "run.json") or {}
        reason = state.get("reason")
        rc = sr.text(d / f"{name}.rc").strip() or "?"
        walls[name] = run_wall(run)
        print(f"\n{name}: state {state.get('state')}, rc {rc}" + (f"; {reason}" if reason else "")
              + (f"; wall {walls[name]:.0f} s" if walls[name] is not None else ""))
        if rc != "0":
            for line in e1.tail(d / f"{name}.out"):
                print(f"  out: {line}")
        print(f"{'seg':>3} {'md':>4} {'steady':>6} {'cycle':>8} {'md act':>8} {'GPU act':>8} {'GPU MUI':>8} "
              f"{'cost s':>7} {'wall s':>7}  md nodes (ranks) | dpd")
        rows = e1.segment_rows(run, reason if state.get("state") != "finished" else None)
        seg_wall = segment_walls(run)
        for row in rows:
            stats = row["stats"]
            if stats:
                op = stats["op"]
                values = (f"{stats['windows']:>6} {sr.fmt(op['cycle']):>8} {sr.fmt(op['cpu']):>8} "
                          f"{sr.fmt(op['gpu']):>8} {sr.fmt(stats['gpu_mui']):>8}")
            else:
                values = f"{'-':>6} {'fewer than three steady windows':>35}"
            ranks = row["ranks"] if row["ranks"] is not None else "?"
            print(f"{row['index']:>3} {ranks:>4} {values} {sr.fmt(row['cost'], 2):>7} "
                  f"{sr.fmt(seg_wall.get(row['index']), 0):>7}  "
                  f"{row['nodes'].get('md', '?')} | {row['nodes'].get('dpd', '?')}"
                  + (f"  FAILED: {row['error']}" if row["error"] else ""))
            if len(row["solver"]) > 1:
                print("      md solver ms per host, mean/max: " + ", ".join(
                    f"{h} {sr.fmt(v.get('solver_ms_mean'))}/{sr.fmt(v.get('solver_ms_max'))}"
                    for h, v in sorted(row["solver"].items())))
            if row["error"]:
                for line in e1.failure_lines(row["dir"]):
                    print(f"      mpirun: {line}")
        by_index = {row["index"]: row for row in rows}
        if name == "auto":
            for r in decisions(run):
                nxt = by_index.get((r.get("next_index") or (r.get("segment", -1) + 1)))
                measured = nxt["stats"]["op"]["cycle"] if nxt and nxt["stats"] else None
                predicted = r.get("t_pick_ms", r.get("predicted_ms"))
                gains = ""
                if r.get("predicted_gain_s") is not None:
                    gains = (f", gain predicted {sr.fmt(r['predicted_gain_s'], 0)} s against "
                             f"{sr.fmt(r.get('required_gain_s'), 0)} s required")
                print(f"  decision in seg{r.get('segment', 0):02d}: {r['current_ranks']} -> {r['choice']} "
                      f"({r.get('action')}; cycle {sr.fmt(r.get('t_current_ms'))} ms, predicted "
                      f"{sr.fmt(predicted)} ms, then measured {sr.fmt(measured)} ms{gains}; "
                      f"{(r.get('remaining_cycles') or 0)} cycles left): {(r.get('reason') or '')[:160]}")
            records = sr.jsonl(run / "segments.jsonl")
            for r in (r for r in records if r.get("event") == "grow"):
                took = r.get("acquisition_s", r.get("blocked_s"))
                print(f"  grow: wanted {r.get('wanted')} md ranks, gained {r.get('gained_slots')} slots "
                      f"({'granted' if r.get('gained_slots') else 'none granted'} after {sr.fmt(took, 1)} s"
                      + (f", wait allowed {r['wait_s']} s" if r.get("wait_s") is not None else "") + ")"
                      + (f", start after sbatch {r['starts']} s" if r.get("starts") else "")
                      + (f", ssh check {r['ssh_s']} s" if r.get("ssh_s") is not None else "")
                      + (f", ssh error: {r['ssh_error']}" if r.get("ssh_error") else ""))
            for line in sr.text(run / "manager.log").splitlines():
                if e1.MANAGER_LINE.match(line) and not line.split("] ", 1)[-1].startswith("grow: ssh to"):
                    print("  log: " + line.strip())
            counts = [row["ranks"] for row in rows if row["ranks"]]
            node_counts = [len(set(h for per in row["hosts"].values() for h in per)) for row in rows if row["hosts"]]
            summary.update(final=counts[-1] if counts else None, largest=max(counts) if counts else None,
                           nodes=max(node_counts) if node_counts else None,
                           grew=any(set(h for per in row["hosts"].values() for h in per) - base for row in rows))
        rs = e0.run_stats(run)
        failed = sum(1 for row in rows if row["error"])
        if (rc != "0" or state.get("state") != "finished" or rs["dangerous"] or rs["errors"]
                or failed or rs["events"]):
            bad.append(f"{name} (rc {rc}, state {state.get('state')}, {failed} failed segment(s), "
                       f"events {rs['events']}, {rs['dangerous']} dangerous builds, {rs['errors']} error lines)")

    nodes = e1.satellite_nodes(d / "satellite_nodes.txt")
    if nodes:
        print("\nsatellite nodes:")
        for node, cpus, mem, threads, features in nodes:
            print(f"  {node}: {cpus} CPUs, {mem} MB, {threads} threads per core; {', '.join(features)}")
    accounts = [line for line in sr.text(d / "satellites.txt").splitlines() if line.strip()]
    if accounts:
        print("\nsatellite jobs (sacct):")
        for line in accounts:
            print("  " + line)

    print("\ncomparison:")
    auto_wall, static_wall = walls.get("auto"), walls.get("static")
    if summary:
        print(f"  auto: md ranks {summary.get('final')} at the end, at most {summary.get('largest')} on "
              f"{summary.get('nodes')} node(s)" + ("" if summary.get("grew") else "; it stayed on the job's node"))
    if auto_wall is not None:
        held_s, jobs = satellite_node_seconds(d / "satellites.txt")
        print(f"  auto: wall {auto_wall:.0f} s; node-hours {(auto_wall + held_s) / 3600:.2f} (the job's node "
              f"{auto_wall / 3600:.2f}, {jobs} satellite job(s) {held_s / 3600:.2f})")
    if static_wall is not None:
        print(f"  static: wall {static_wall:.0f} s; node-hours {static_wall / 3600:.2f}")
    if auto_wall and static_wall:
        print(f"  auto against static: {static_wall / auto_wall:.2f}x faster ({static_wall - auto_wall:.0f} s saved)")
    print()
    print("Health: " + ("every run finished with rc 0, no failed or retried segment, no dangerous builds and "
                        "no error lines" if not bad else "check " + "; ".join(bad)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
