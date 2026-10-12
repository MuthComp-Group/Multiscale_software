#!/usr/bin/env python3
"""PASS/FAIL summary of a cluster check directory written by cluster/check.sh.

    python cluster/check_report.py cluster/results/check_<job id>

Reads only what the check wrote (the dry-run JSON, scontrol output, the unit
test log and the mscouple run directories) and prints one line per check,
then the values a person should compare by eye. Exit status 1 when any check
fails. Standard library only.
"""

import json
import pathlib
import re
import sys

RESULTS = []          # (status, check, detail)
NOTES = []            # values to read, not judged


def record(status, check, detail=""):
    RESULTS.append((status, check, detail))


def ok(cond, check, detail=""):
    record("PASS" if cond else "FAIL", check, detail)
    return cond


def load_json(path):
    try:
        return json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError):
        return None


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


def text(path):
    try:
        return pathlib.Path(path).read_text(errors="replace")
    except OSError:
        return ""


def rc_lines(path):
    return [int(x) for x in text(path).split() if x.lstrip("-").isdigit()]


# --- allocation (P0.9) --------------------------------------------------------

def cpu_id_count(spec):
    """Number of CPUs in an scontrol CPU_IDs list such as 0-31,64-95."""
    n = 0
    for part in spec.split(","):
        if "-" in part:
            lo, hi = part.split("-", 1)
            n += int(hi) - int(lo) + 1
        elif part.isdigit():
            n += 1
    return n


def scontrol_fields(raw):
    fields = {}
    for key in ("NumNodes", "NumCPUs", "NumTasks", "CPUs/Task", "NodeList", "TRES"):
        m = re.search(r"(?:^|\s)" + re.escape(key) + r"=(\S+)", raw)
        if m:
            fields[key] = m.group(1)
    fields["nodes"] = [(m.group(1), cpu_id_count(m.group(2)))
                       for m in re.finditer(r"\bNodes=(\S+)\s+CPU_IDs=(\S+)", raw)]
    return fields


def slurm_tasks_per_node(value):
    """SLURM_TASKS_PER_NODE such as 64 or 64(x2),32 -> [64, 64, 32]."""
    out = []
    for part in value.split(","):
        m = re.fullmatch(r"(\d+)(?:\(x(\d+)\))?", part.strip())
        if m:
            out += [int(m.group(1))] * int(m.group(2) or 1)
    return out


def check_alloc(d):
    nogrow = load_json(d / "alloc_nogrow.json")
    if not ok(nogrow is not None, "alloc: dry run (--no-grow) printed JSON"):
        return None
    grow = load_json(d / "alloc_grow.json")
    det = nogrow.get("detect", {})
    NOTES.append(f"dry run: source {det.get('source')}, slots {det.get('total')} on {det.get('nodes')} "
                 f"node(s), first node {det.get('first_node')}; ceiling {nogrow.get('ceiling')}, "
                 f"start {nogrow.get('start')}, manager core {nogrow.get('manager_core')}")
    NOTES.append(f"node: {nogrow.get('node')}")
    if nogrow.get("job_end") is not None:
        NOTES.append(f"job end seen by mscouple: {nogrow.get('job_end')}")
    if grow is not None:
        NOTES.append(f"growth pool without --no-grow: {grow.get('pool')}")
    else:
        NOTES.append("growth-pool dry run (without --no-grow) printed no JSON: see alloc_grow.json and "
                     "alloc_grow.err")
    raw = text(d / "scontrol.txt")
    env = dict(line.split("=", 1) for line in text(d / "slurm_env.txt").splitlines() if "=" in line)
    if not raw:
        record("SKIP", "alloc: compare with scontrol show job -d", "not inside a SLURM job")
        return nogrow
    f = scontrol_fields(raw)
    # the two comparisons below must not vanish because scontrol's output did not parse
    for key in ("NumTasks", "NumNodes"):
        if not f.get(key, "").split("-")[0].isdigit():
            record("FAIL", f"alloc: scontrol {key} read", raw.strip()[:100])
    NOTES.append(f"scontrol: NumNodes {f.get('NumNodes')}, NumCPUs {f.get('NumCPUs')}, NumTasks "
                 f"{f.get('NumTasks')}, CPUs/Task {f.get('CPUs/Task')}, per node {f.get('nodes')}")
    ok(str(det.get("source", "")).lower().startswith("slurm"), "alloc: slots read from SLURM",
       f"source {det.get('source')}")
    tasks = slurm_tasks_per_node(env.get("SLURM_TASKS_PER_NODE", ""))
    if tasks:
        ok(det.get("total") == sum(tasks) and det.get("first_node") == tasks[0],
           "alloc: slots = SLURM_TASKS_PER_NODE",
           f"mscouple {det.get('total')} (first node {det.get('first_node')}), SLURM {tasks}")
    else:
        record("FAIL", "alloc: slots = SLURM_TASKS_PER_NODE", "missing from slurm_env.txt")
    if f.get("NumTasks", "").isdigit():
        ok(det.get("total") == int(f["NumTasks"]), "alloc: slots = scontrol NumTasks",
           f"mscouple {det.get('total')}, scontrol {f['NumTasks']}")
    if f.get("NumNodes", "").split("-")[0].isdigit():
        ok(det.get("nodes") == int(f["NumNodes"].split("-")[0]), "alloc: nodes = scontrol NumNodes",
           f"mscouple {det.get('nodes')}, scontrol {f['NumNodes']}")
    node = nogrow.get("node") or {}
    cores = node.get("smt_core_ceiling")
    if f["nodes"]:
        NOTES.append(f"first node: scontrol CPU_IDs {f['nodes'][0][1]}; mscouple sees {node.get('logical_cpus')} "
                     f"logical CPUs, {cores} SMT-capable cores, allowed {node.get('allowed_cores')}")
    if cores and det.get("first_node"):
        ok(det["first_node"] <= cores, "alloc: slots do not exceed physical cores",
           f"{det['first_node']} slots on {cores} cores"
           + ("" if det["first_node"] <= cores else ": SLURM counts hardware threads"))
    return nogrow


# --- unit tests -------------------------------------------------------------

def check_unit(d):
    raw = text(d / "unittest.txt")
    if not raw:
        record("SKIP", "unit: tests", "not run")
        return
    rc = rc_lines(d / "unittest.rc")
    m = re.search(r"Ran (\d+) tests", raw)
    ok(rc == [0] and "\nOK" in raw, "unit: all tests pass", f"{m.group(0) if m else 'no summary'}; "
       f"{raw.strip().splitlines()[-1] if raw.strip() else ''}")
    stop_lines = [line for line in raw.splitlines() if "LammpsStopTests" in line and " ... " in line]
    ran = [line for line in stop_lines if line.rstrip().endswith("ok")]
    ok(bool(ran) and len(ran) == len(stop_lines), "unit: LammpsStopTests ran on this build (real fix)",
       f"{len(ran)} of {len(stop_lines)} ok" + ("" if stop_lines else "; none listed (skipped?)"))


# --- one mscouple run -----------------------------------------------------------

NAN = re.compile(r"(?<![A-Za-z])nan(?![A-Za-z])", re.IGNORECASE)


def segment_dirs(run):
    return sorted(p for p in run.glob("seg[0-9][0-9]*") if p.is_dir())


def check_logs(name, run):
    errors, lost, nans, dangerous = [], [], [], []
    dpd_logs, not_kk = 0, []      # every segment's dpd peer must run on the device
    keys = None
    for seg in segment_dirs(run):
        for log in ("md.log", "dpd.log", "coupling.log", "md.driver.log", "dpd.driver.log"):
            raw = text(seg / log)
            if not raw:
                continue
            for line in raw.splitlines():
                if line.startswith("ERROR") or " ERROR" in line[:20]:
                    errors.append(f"{seg.name}/{log}: {line.strip()[:120]}")
                if "Lost atoms" in line:
                    lost.append(f"{seg.name}/{log}")
                m = re.search(r"Dangerous builds\s*=\s*(\d+)", line)
                if m and int(m.group(1)) > 0:
                    dangerous.append(f"{seg.name}/{log}: {m.group(1)}")
            if log in ("md.log", "dpd.log"):
                body = "\n".join(l for l in raw.splitlines() if not l.lstrip().startswith(("variable", "#")))
                if NAN.search(body):
                    nans.append(f"{seg.name}/{log}")
            if log == "dpd.log":
                dpd_logs += 1
                if "dpd/kk" not in raw or "kokkos_device" not in raw:
                    not_kk.append(seg.name)
        if keys is None:
            rows = jsonl(seg / "md_monitor.jsonl")
            if rows:
                keys = set(rows[0])
    ok(not errors, f"{name}: no ERROR lines in the logs", "; ".join(errors[:3]))
    ok(not lost and not nans, f"{name}: no lost atoms or NaN", ", ".join(lost + nans)[:200])
    if dangerous:
        record("WARN", f"{name}: dangerous neighbor-list builds", "; ".join(dangerous[:4]))
    ok(dpd_logs and not not_kk, f"{name}: dpd peer on pair dpd/kk with a kokkos_device list",
       f"{dpd_logs} dpd.log" + (f"; not in {', '.join(not_kk)}" if not_kk else ""))
    wanted = {"recv_ms_mean", "recv_mpi_ms_max", "peers_committed", "solver_by_host", "timer_pair_ms_max",
              "barrier_ms_min", "bytes_sent"}
    ok(keys is not None and wanted <= keys, f"{name}: monitor windows carry the Gate A telemetry",
       f"{len(keys or ())} keys" + (f", missing {sorted(wanted - keys)}" if keys and not wanted <= keys else ""))


def scheduled_counts(run, schedule):
    """The counts a fixed schedule [(cycle, count), ...] launches, with the moves manager.log reports.

    The manager lowers a count above the slots a batch allocation places and
    moves one that is not a grid candidate to the best candidate below it
    (manager.py plan_fixed_count, scheduled_count); it logs both.
    """
    log, out = text(run / "manager.log"), []
    for cycle, wanted in schedule:
        n = wanted
        m = re.search(rf"schedule: {n} \S+ ranks after cycle {cycle} exceed the \d+ the allocation places; "
                      r"that boundary uses (\d+)", log)
        n = int(m.group(1)) if m else n
        m = re.search(rf"schedule after cycle {cycle}: {n} \S+ ranks is not a grid candidate .*; using (\d+)",
                      log)
        n = int(m.group(1)) if m else n
        if n != wanted:
            NOTES.append(f"{run.name}: manager.log moves the count after cycle {cycle} from {wanted} to {n}")
        out.append(n)
    return out


def check_run(d, name, expect_cycles, expect_ranks=None, stops=None, state="finished", transitions=None):
    run = d / name
    if not (run / "run.json").exists():
        record("SKIP" if not (d / f"{name}.rc").exists() else "FAIL", f"{name}: run directory", "no run.json")
        return None
    rcs = rc_lines(d / f"{name}.rc")
    ok(bool(rcs) and rcs[-1] == 0, f"{name}: mscouple exit status 0", f"rc {rcs}")
    info = load_json(run / "run.json") or {}
    ok(info.get("state") == state, f"{name}: run.json state {state}", f"state {info.get('state')}, "
       f"reason {info.get('reason')}")
    rows = jsonl(run / "segments.jsonl")
    segs = [r for r in rows if "event" not in r]
    events = [r for r in rows if "event" in r]
    ranks = [((r.get("ranks") or {}).get("md")) for r in segs]
    # A segment whose mpirun failed or hung at teardown after both peers reached the stop (a
    # teardown_failure event) or the scripts' end (finished=True on its record) is kept by design
    # (manager.py complete_despite_exit); any other non-zero exit is a failure.
    teardown = {r.get("segment") for r in events if r.get("event") == "teardown_failure"}
    kept = [r.get("segment") for r in segs
            if r.get("exit_code") != 0 and (r.get("segment") in teardown or r.get("finished") is True)]
    ok(segs and all(r.get("exit_code") == 0 or r.get("segment") in kept for r in segs),
       f"{name}: every segment exited 0 (or kept its result at teardown)",
       f"exit codes {[r.get('exit_code') for r in segs]}")
    if kept:
        record("WARN", f"{name}: segments kept despite a non-zero exit at teardown",
               f"segments {kept}, exit codes {[r.get('exit_code') for r in segs if r.get('segment') in kept]}")
    if expect_ranks is not None:
        ok(ranks == expect_ranks, f"{name}: md ranks per segment", f"{ranks}, expected {expect_ranks}")
    manifest_ok, last = True, {}
    for r in segs:
        # the segment in the directory checked: the recorded absolute path may name the original of a copy
        seg_dir = run / pathlib.Path(r.get("dir") or f"seg{r.get('segment', 0):02d}").name
        for peer in ("md", "dpd"):
            man = load_json(seg_dir / f"{peer}.manifest.json") or {}
            last[peer] = man
            if r.get("stop_at_cycle") is not None and man.get("stop_agreed") != r["stop_at_cycle"]:
                manifest_ok = False
    agreed = [r.get("stop_at_cycle") for r in segs if r.get("stop_at_cycle") is not None]
    ok(manifest_ok, f"{name}: every stop agreed by both fixes (manifest stop_agreed)", f"stops {agreed}")
    if stops is not None:
        ok(agreed == stops, f"{name}: stops at the scheduled cycles", f"{agreed}, expected {stops}")
    cycles = {peer: (last.get(peer) or {}).get("cycle") for peer in ("md", "dpd")}
    ok(cycles == {"md": expect_cycles, "dpd": expect_cycles}, f"{name}: both peers reached cycle {expect_cycles}",
       f"{cycles}")
    costs = [r.get("cost_s") for r in events if r.get("event") == "transition"]
    if transitions is not None:
        ok(len(costs) == transitions, f"{name}: a transition cost measured at each boundary (P0.7)",
           f"{len(costs)} of {transitions}")
    hosts = sorted({h for r in segs for h in ((r.get("hosts") or {}).get("md") or {})})
    NOTES.append(f"{name}: md ranks {ranks}; transition costs {costs} s; launch paths "
                 f"{sorted({r.get('launch_path') for r in segs})}; md hosts {hosts}; "
                 f"wall {sum(r.get('wall_s') or 0 for r in segs):.1f} s over segments that wrote it")
    # The manager logs 'growth off' only where a pool could exist: slots from SLURM (manager.py).
    manager_log = text(run / "manager.log")
    growth = f"{name}: manager ran with growth off (--no-grow)"
    if "elastic: may grow" in manager_log:
        record("FAIL", growth, "a growth pool was active")
    elif re.search(r"allocation: \d+ slots on \d+ node\(s\) from slurm", manager_log):
        ok("growth off (--no-grow)" in manager_log, growth)
    elif (d / "slurm_env.txt").exists():
        record("FAIL", growth, "inside a SLURM job, but manager.log shows no slots from SLURM")
    else:
        record("SKIP", growth, "slots not from SLURM: no growth pool either way")
    check_logs(name, run)
    return info


def main(argv):
    if len(argv) != 2:
        print(__doc__.split("\n\n")[1])
        return 2
    d = pathlib.Path(argv[1])
    counts = load_json(d / "counts.json") or {}
    env = text(d / "env.txt")
    if env:
        ok("lammps module:" in env and "mpi4py:" in env, "env: lammps and mpi4py import in the job's Python")
    check_alloc(d)
    check_unit(d)
    if (d / "fixed.rc").exists():
        n1, n2, n3 = counts.get("n1"), counts.get("n2"), counts.get("n3")
        check_run(d, "fixed", 100, expect_ranks=[n1] + scheduled_counts(d / "fixed", [(10, n2), (30, n3)]),
                  stops=[10, 30], transitions=2)
    if (d / "static.rc").exists():
        info = check_run(d, "static", 600, expect_ranks=[counts.get("start")])
        if info is not None:
            ok(not (d / "static" / "decisions.jsonl").exists(), "static: no controller (no decisions.jsonl)")
    if (d / "auto.rc").exists():
        info = check_run(d, "auto", 10000)
        if info is not None:
            ok(info.get("null_relaunch") == "passed", "auto: null relaunch passed",
               f"null_relaunch {info.get('null_relaunch')}")
            segs = [r for r in jsonl(d / "auto" / "segments.jsonl") if "event" not in r]
            start = (segs[0].get("ranks") or {}).get("md") if segs else None
            ok(start is not None and start == counts.get("start"), "auto: first segment at the dry run's start",
               f"{start} md ranks, dry run {counts.get('start')}")
            safety = [r.get("segment") for r in segs if r.get("safety_boundary")]
            null = [r.get("segment") for r in segs if r.get("null_relaunch")]
            NOTES.append(f"auto: safety boundaries after segments {safety}, null relaunch after {null}")
            decisions = jsonl(d / "auto" / "decisions.jsonl")
            moves = [(r.get("segment"), r.get("action"), r.get("choice"), "probe" if r.get("probe") else "")
                     for r in decisions if r.get("action") not in (None, "hold")]
            NOTES.append(f"auto: {len(decisions)} decision records; changes {moves}")
    if (d / "resume.rc").exists():
        first = load_json(d / "resume.run1.json") or {}
        rcs = rc_lines(d / "resume.rc")
        signalled = "SIGUSR1 sent" in text(d / "check.log")
        if signalled:
            ok(first.get("state") == "checkpointed" and "SIGUSR1" in str(first.get("reason")) and rcs[:1] == [0],
               "resume: SIGUSR1 ended the first launch at a checkpoint",
               f"state {first.get('state')}, reason {first.get('reason')}, rc {rcs[:1]}")
            # the pid check.sh signalled is the manager's (run.json), and the peers were not signalled:
            # the segment of the final boundary the signal placed exited 0 (its stop: the manifest check)
            pid = text(d / "resume.pid").strip()
            jobs1 = first.get("jobs") or [{}]
            rows = jsonl(d / "resume" / "segments.jsonl")
            final = [r for r in rows if r.get("event") == "final_boundary" and "SIGUSR1" in str(r.get("reason"))]
            ended = [r for r in rows if "event" not in r and final
                     and r.get("segment") == final[0].get("segment")]
            ok(pid == str(jobs1[0].get("pid")) and len(final) == 1 and ended
               and all(r.get("exit_code") == 0 for r in ended), "resume: the signal went to the manager alone",
               f"signalled {pid}, manager {jobs1[0].get('pid')}; final boundary "
               + (f"after segment {ended[0].get('segment')}, exit {[r.get('exit_code') for r in ended]}"
                  if ended else "not found"))
        else:
            record("FAIL", "resume: SIGUSR1 reached the manager", "see check.log")
        info = check_run(d, "resume", 3000)
        if info is not None:
            # the second launch starts at the first launch's last verified pair, not at the scripts' top
            jobs = info.get("jobs") or []
            last = (first.get("verified") or [{}])[-1]
            cont = [r for r in jsonl(d / "resume" / "segments.jsonl") if r.get("event") == "continuation"]
            c = cont[0] if cont else {}
            ok(len(jobs) == 2 and len(cont) == 1 and (c.get("from_segment"), c.get("cycle")) ==
               (last.get("segment"), last.get("cycle")) and jobs[1].get("first_segment") == c.get("segment"),
               "resume: the second launch continued the same run",
               f"{len(jobs)} launches; " + (f"segment {c.get('segment')} resumed the pair of segment "
                                            f"{c.get('from_segment')} at cycle {c.get('cycle')}" if cont else
                                            "no continuation record")
               + f" (first launch's last pair: segment {last.get('segment')}, cycle {last.get('cycle')})")
    width = max((len(c) for _, c, _ in RESULTS), default=10)
    for status, check, detail in RESULTS:
        print(f"{status:4}  {check:{width}}  {detail}".rstrip())
    print()
    for note in NOTES:
        print(f"note  {note}")
    failed = [r for r in RESULTS if r[0] == "FAIL"]
    print()
    print(f"{len(RESULTS)} checks: {sum(r[0] == 'PASS' for r in RESULTS)} pass, {len(failed)} fail, "
          f"{sum(r[0] == 'WARN' for r in RESULTS)} warn, {sum(r[0] == 'SKIP' for r in RESULTS)} skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
