#!/usr/bin/env python3
"""Summary of the E1 mechanism smoke written by cluster/e1.sh.

    python cluster/e1_report.py DIR

DIR is an E1 directory (cluster/results/e1_<job id>) with the runs `fixed`
(60 -> 32 -> 60 md ranks on the job's node) and `grow` (60 -> 126 -> 60
through satellite jobs). Per run and segment: the md ranks, the nodes each
peer ran on, the steady telemetry windows (all but each segment's first, as
the controller takes them) with the median cycle and each peer's active
service (cluster/e0_report.py's segment statistics), the GPU peer's MUI work
and the transition cost into the segment. Then what the pool offered at the
start (alloc_grow.json: whole idle nodes and spare cores), each growth
attempt (the slots wanted and gained, the satellite kinds, the time it
blocked the manager), the manager's grow, shrink and ssh lines, and health:
exit codes, run states, retried segments, dangerous builds and error lines.
Values to read, nothing judged; standard library and the repository's
mscouple package only.
"""

import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import e0_report as e0      # noqa: E402  segment statistics, run statistics, formatting
import size_report as sr    # noqa: E402

RUNS = ("fixed", "grow")


def segment_rows(run):
    """[(segment, md ranks, nodes per peer, stats, transition cost s, error, md solver per host)] of one run."""
    records = sr.jsonl(run / "segments.jsonl")
    by_index = {r["segment"]: r for r in records if not r.get("event") and "segment" in r}
    costs = {r["segment"]: r.get("cost_s") for r in records if r.get("event") == "transition"}
    rows = []
    for seg in sorted(p for p in run.iterdir() if p.is_dir() and e0.SEG.match(p.name)):
        index = int(e0.SEG.match(seg.name).group(1))
        rec = by_index.get(index, {})
        ranks = (rec.get("ranks") or {}).get("md")
        hosts = rec.get("hosts") or {}
        nodes = {peer: ",".join(f"{h} {n}" for h, n in sorted(per.items())) for peer, per in hosts.items()}
        solver = ((rec.get("solver_by_host") or {}).get("md") or {})
        rows.append((index, ranks, nodes, e0.segment_stats(seg), costs.get(index), rec.get("error"), solver))
    return rows


def main(argv):
    if len(argv) != 2 or not pathlib.Path(argv[1]).is_dir():
        print(__doc__.strip().splitlines()[2].strip())
        return 2
    d = pathlib.Path(argv[1])
    print("E1 mechanism smoke")
    for env in e0.env_files(d):
        job, host, cpu, gpu, cpus = e0.env_line(env)
        print(f"  job {job}: host {host}; {cpu}; {gpu}; cores {cpus}")
        for line in re.findall(r"^(?:git|dirty|flags):.*$", sr.text(env), re.M):
            print("    " + line)
    offer = sr.load_json(d / "alloc_grow.json") or {}
    pool = offer.get("pool") or {}
    if pool:
        print(f"  pool at the start: {pool.get('reason')}; partition {pool.get('partition')}; "
              f"whole idle nodes {pool.get('idle_nodes')}; spare cores {pool.get('spare_nodes')}; "
              f"reachable md ceiling {offer.get('reachable_ceiling')}")
    bad = []
    for name in RUNS:
        run = d / name
        if not run.is_dir():
            print(f"\n{name}: not run")
            bad.append(f"{name} (not run)")
            continue
        state = (sr.load_json(run / "run.json") or {}).get("state")
        rc = sr.text(d / f"{name}.rc").strip() or "?"
        print(f"\n{name}: state {state}, rc {rc}")
        print(f"{'seg':>3} {'md':>4} {'steady':>6} {'cycle':>8} {'md act':>8} {'GPU act':>8} {'GPU MUI':>8} "
              f"{'cost s':>7}  md nodes (ranks) | dpd")
        for index, ranks, nodes, stats, cost, error, solver in segment_rows(run):
            if stats:
                op = stats["op"]
                values = (f"{stats['windows']:>6} {sr.fmt(op['cycle']):>8} {sr.fmt(op['cpu']):>8} "
                          f"{sr.fmt(op['gpu']):>8} {sr.fmt(stats['gpu_mui']):>8}")
            else:
                values = f"{'-':>6} {'fewer than three steady windows':>35}"
            print(f"{index:>3} {ranks if ranks is not None else '?':>4} {values} {sr.fmt(cost, 2):>7}  "
                  f"{nodes.get('md', '?')} | {nodes.get('dpd', '?')}" + (f"  FAILED: {error}" if error else ""))
            if len(solver) > 1:
                # md's own work per host (mean/max over its ranks): a slow host sets the cycle
                print("      md solver ms per host, mean/max: " + ", ".join(
                    f"{h} {sr.fmt(v.get('solver_ms_mean'))}/{sr.fmt(v.get('solver_ms_max'))}"
                    for h, v in sorted(solver.items())))
        records = sr.jsonl(run / "segments.jsonl")
        for r in records:
            if r.get("event") == "grow":
                took = r.get("acquisition_s", r.get("blocked_s"))
                print(f"  grow: wanted {r.get('wanted')} md ranks, gained {r.get('gained_slots')} slots "
                      f"({'granted' if r.get('gained_slots') else 'none granted'} after {sr.fmt(took, 1)} s), "
                      f"held ranks {r.get('held_ranks')}, satellites {r.get('satellites')} "
                      f"kinds {r.get('satellite_kinds')}")
        for line in sr.text(run / "manager.log").splitlines():
            if re.search(r"\b(grow|shrink|blacklist|elastic|ssh|satellite)\b", line):
                print("  log: " + line.strip()[:220])
        rs = e0.run_stats(run)
        if rc != "0" or state != "finished" or rs["dangerous"] or rs["errors"] or rs["failed_segments"] or rs["events"]:
            bad.append(name)
    print()
    print("Health: " + ("every run finished with rc 0, no failed or retried segment, no dangerous builds and "
                        "no error lines" if not bad else "check " + ", ".join(bad)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
