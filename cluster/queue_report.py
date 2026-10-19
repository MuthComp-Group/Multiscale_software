#!/usr/bin/env python3
"""Queue waits of cluster/queue_survey.sh's probes, with E3's time to solution beside them.

    python cluster/queue_report.py SURVEY [E3] [--cancel]

SURVEY is a survey directory (cluster/results/queue_<date>, its probes.tsv).
Where sacct runs (the login node), one sacct call reads the probes into
SURVEY/sacct.txt, unless that file already holds every probe in a final
state; --cancel then cancels the probes still pending (one scancel), whose
wait counts as at least the time until then. On a copy, sacct.txt is read
as saved. Per probe: nodes, md ranks, the time limit asked, Slurm's state,
the wait (its start less its submission; for a probe still pending, or
cancelled or removed at its deadline before it started, at least the time
until then) and the nodes it started on.

With E3, the E3 directory the survey was planned from (cluster/results/
e3_<J>): the time to solution, wait plus run, of each way to run E3's case:
auto (the one-node probe's wait plus the auto run's wall; the E3 job's own
wait, from its scontrol.txt, beside it), static on one node (the same wait
plus the static run's wall) and static on k nodes at k x CPUs - 2 md ranks
(the k-node probe's wait plus a predicted run: E3's exchanges at the cycle
the auto run's controller model gives the count, md(n) = a/n + b with the
GPU's time per exchange as a floor, plus the static run's time outside its
steady cycles). The model leaves out the cycle's excess over the slower
peer (1% at 286 md ranks in E3's third job), in the static jobs' favour.
Values to read, nothing judged.
"""

import datetime
import pathlib
import re
import shutil
import subprocess
import sys

FIELDS = ("JobID", "State", "Submit", "Start", "End", "NodeList", "Reason")
STAMP = "%Y-%m-%dT%H:%M:%S"


def when(text):
    try:
        return datetime.datetime.strptime((text or "").strip(), STAMP)
    except ValueError:
        return None


def hms(seconds):
    seconds = int(round(seconds))
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def probes(survey):
    rows = []
    for line in (survey / "probes.tsv").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            k, ranks, run_s, limit, job, submitted = line.split("\t")
            rows.append(dict(k=int(k), ranks=int(ranks), run_s=float(run_s), limit=int(limit), job=job,
                             submitted=submitted))
    return rows


def saved(survey):
    """({job id: {field: value}}, the time sacct.txt was read) from SURVEY/sacct.txt."""
    jobs, read, fields = {}, None, None
    path = survey / "sacct.txt"
    if path.is_file():
        for line in path.read_text().splitlines():
            if line.startswith("# read "):
                read = when(line[len("# read "):])
            elif line.startswith("# fields "):
                fields = line[len("# fields "):].strip().split("|")
            elif line.strip() and fields:
                row = dict(zip(fields, line.split("|")))
                jobs[row.get("JobID", "")] = row
    return jobs, read


def state(row):
    """Slurm's state of a probe ('CANCELLED by 1234' read as CANCELLED), '' without a row."""
    return ((row or {}).get("State") or "").split(" ")[0]


def collect(survey, ids, since):
    """One sacct call (two when this sacct lacks the Reason field) into SURVEY/sacct.txt; False without it."""
    for fields in (FIELDS, FIELDS[:-1]):
        result = subprocess.run(["sacct", "-X", "-n", "-P", "-S", since, "-j", ",".join(ids),
                                 "-o", ",".join(fields)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                universal_newlines=True)
        if result.returncode == 0:
            break
    else:
        print(f"sacct failed: {result.stderr.strip()}")
        return False
    (survey / "sacct.txt").write_text(f"# read {datetime.datetime.now().strftime(STAMP)}\n"
                                      f"# fields {'|'.join(fields)}\n" + result.stdout)
    return True


def wait_of(probe, row, read):
    """(seconds, exact) the probe waited; exact False for a lower bound (not started yet, or never)."""
    submit = when((row or {}).get("Submit")) or when(probe["submitted"])
    start = when((row or {}).get("Start"))
    if start and state(row) != "PENDING":
        return (start - submit).total_seconds(), True
    until = (when(row.get("End")) if row and state(row) != "PENDING" else None) or read or datetime.datetime.now()
    return (until - submit).total_seconds(), False


def e3_numbers(e3):
    """The E3 values the time to solution needs, or (None, why)."""
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import e3_report as e3r     # the E3 report's walls and job wait, its segment table's cycles
    sr, e1 = e3r.sr, e3r.e1
    exchanges = (sr.load_json(e3 / "settings.json") or {}).get("exchanges")
    for name in ("auto", "static"):
        run = sr.load_json(e3 / name / "run.json") or {}
        if run.get("state") != "finished" or sr.text(e3 / f"{name}.rc").strip() != "0":
            return None, f"the {name} run did not finish with rc 0"
    walls = {name: e3r.run_wall(e3 / name) for name in ("auto", "static")}
    measured = {name: [r for r in e1.segment_rows(e3 / name, None) if r["stats"] and r["ranks"] is not None]
                for name in ("auto", "static")}
    fit = gpu = None
    for r in sr.jsonl(e3 / "auto" / "decisions.jsonl"):
        if (r.get("floor_fit") or {}).get("a_ms") is not None and r.get("gpu_active_ms"):
            fit, gpu = r["floor_fit"], r["gpu_active_ms"]
    if not exchanges or None in walls.values() or not all(measured.values()) or fit is None:
        return None, "its settings, walls, steady cycles or the auto run's model are missing"
    static = measured["static"][-1]
    return dict(exchanges=exchanges, walls=walls, final=measured["auto"][-1]["ranks"], static_ranks=static["ranks"],
                overhead=walls["static"] - exchanges * static["stats"]["op"]["cycle"] / 1000.0,
                a=fit["a_ms"], b=fit["b_ms"], gpu=gpu, job_wait=e3r.queue_wait(e3),
                limit=(re.findall(r"\bTimeLimit=(\S+)", sr.text(e3 / "scontrol.txt")) or ["?"])[0]), None


def main(argv):
    args = [a for a in argv[1:] if a != "--cancel"]
    if not 1 <= len(args) <= 2 or not (pathlib.Path(args[0]) / "probes.tsv").is_file():
        print(__doc__.strip().splitlines()[2].strip())
        return 2
    survey = pathlib.Path(args[0])
    rows = probes(survey)
    if not rows:
        print(f"{survey}: no probe was submitted (survey.txt has sbatch's answers)")
        return 1
    jobs, read = saved(survey)
    final = all(state(jobs.get(p["job"])) not in ("", "PENDING", "RUNNING") for p in rows)
    if not final and shutil.which("sacct"):
        since = min(p["submitted"] for p in rows)
        if collect(survey, [p["job"] for p in rows], since):
            jobs, read = saved(survey)
        if "--cancel" in argv:
            pending = [p["job"] for p in rows if state(jobs.get(p["job"])) == "PENDING"]
            if pending:
                subprocess.run(["scancel"] + pending)
                print(f"cancelled the pending probes {' '.join(pending)}; their waits are lower bounds until "
                      f"{datetime.datetime.now().strftime(STAMP)}, which the next read records")
    elif not final:
        print("sacct is not here: the saved sacct.txt" + (f" of {read.strftime(STAMP)}" if read else " (none yet)"))

    print(f"queue survey {survey.name}" + (f", sacct read {read.strftime(STAMP)}" if read else ""))
    print(f"{'k':>2} {'md':>4} {'limit':>6} {'state':>10} {'wait':>12}  nodes / reason")
    waits = {}
    for p in rows:
        row = jobs.get(p["job"])
        seconds, exact = wait_of(p, row, read)
        waits[p["k"]] = (seconds, exact)
        detail = (row.get("NodeList") if exact else row.get("Reason")) if row else "not in sacct.txt"
        print(f"{p['k']:>2} {p['ranks']:>4} {p['limit']:>4} m {state(row) or '?':>10} "
              f"{('' if exact else '>= ') + hms(seconds):>12}  job {p['job']}: {detail or '-'}")

    if len(args) < 2:
        return 0
    e3, why = e3_numbers(pathlib.Path(args[1]))
    if e3 is None:
        print(f"\ntime to solution: not compared ({why})")
        return 0
    print(f"\ntime to solution, wait plus run, of E3's {e3['exchanges']} exchanges (model md(n) = "
          f"{e3['a']:.0f}/n + {e3['b']:.2f} ms, GPU {e3['gpu']:.2f} ms per exchange; the static run's "
          f"{e3['overhead']:.0f} s outside its steady cycles added to each prediction):")

    def total(k, run_s):
        if k not in waits:
            return f"no {k}-node probe"
        seconds, exact = waits[k]
        return f"{'' if exact else '>= '}{hms(seconds)} + {run_s:.0f} s = {'' if exact else '>= '}{hms(seconds + run_s)}"

    print(f"  auto, one node growing to {e3['final']} md ranks: {total(1, e3['walls']['auto'])}")
    if e3["job_wait"]:
        print(f"    with the E3 job's own wait ({e3['limit']} limit, both runs): {hms(e3['job_wait'][0])} + "
              f"{e3['walls']['auto']:.0f} s = {hms(e3['job_wait'][0] + e3['walls']['auto'])}")
    print(f"  static, 1 node, {e3['static_ranks']} md ranks (measured): {total(1, e3['walls']['static'])}")
    for p in rows:
        if p["k"] > 1:
            cycle = max(e3["a"] / p["ranks"] + e3["b"], e3["gpu"])
            run_s = e3["exchanges"] * cycle / 1000.0 + e3["overhead"]
            print(f"  static, {p['k']} nodes, {p['ranks']} md ranks ({cycle:.1f} ms predicted): "
                  f"{total(p['k'], run_s)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
