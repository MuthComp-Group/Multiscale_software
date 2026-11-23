#!/usr/bin/env python3
"""Summary of E3, the final goal, written by cluster/e3.sh.

    python cluster/e3_report.py DIR

DIR is an E3 directory (cluster/results/e3_<job id>) with the runs `auto`
(the user's own -np auto line, growth on, the controller choosing every
count) and `static` (md ranks on the job's node for the whole run, by
default the count -np auto starts at), and `plain` when E3_RUNS names it
(the static run's line under mpirun alone, no mscouple; run_plain in
cluster/lib.sh), with the auto run's first growth steered onto named nodes
when E3_FIRST_NODES set it (the restricted scans and when the gate closed), or with `plain_sized` alone (plain's line at the count
the growth reaches, over the nodes of a job that reserved them from the
start: cluster/job_e3_sized.slurm; its nodes and slots in sized.json). The
inputs: the scripts' run lines as scaled (inputs.diff). Per run: its state
with the reason it ended, the end of its output when it failed, and per
segment the md ranks, the nodes each peer ran on, the steady telemetry
windows with the median cycle and each peer's active service, the GPU
peer's MUI work, the transition cost into the segment and its wall time
(cluster/e1_report.py's segment table). For auto: every boundary the
manager placed (its log's "stop at cycle ..., next ranks N" lines, the
null relaunch marked), with the controller's prediction for a change beside
the cycle then measured at the count launched; the controller's proposals
that were not carried out (a short grant, too few cycles left); each
segment's last hold line, which says why the count held, the run's last
stationary hold record (pick, gain predicted against required, the lower
bound on the saving and the drift quantile) and the manager's last
decision; each growth attempt (slots wanted and gained, the wait allowed,
the time limit and floor asked, each satellite's start after sbatch, a
pending one's reason and the start Slurm expected for it, the ssh check);
the manager's growth, shrink, schedule, satellite-boundary and failure
lines; the satellites' nodes and Slurm's
account of them (from DIR, or from the earlier job whose auto run a
resubmission kept). For plain: its wall time, each peer's processor grid,
loop time and LAMMPS timer breakdown per exchange, and the core its first
rank, the GPU peer, was bound to. Then the comparison: wall time of each
run, md's time inside its LAMMPS loops and outside them, auto's
speedup over static (only when both finished with rc 0), the static run's
cost against plain (mscouple's at a fixed count) and auto's speedup over
plain, the largest md
count and node count auto reached and where it ended, CPU-hours (the
job's CPUs for the run plus each satellite's CPUs for the time it was
held) with their node equivalent, a static run at auto's final count from
the start (the exchanges at the cycle auto's last segment measured, plus
the static run's time outside its steady cycles; option A of 2026-10-18)
with the nodes it needs, and the job's own queue wait (scontrol.txt). The
wait of a static job on those nodes is cluster/queue_survey.sh's. Health: exit codes, run states, failed or
retried segments, dangerous builds, error lines, a peer's atom count that
changed during a run (in.dpd ignores lost atoms), and runs whose scripts or
inputs differ (run.json identity). Values to read, nothing judged; standard
library and the repository's mscouple package only.
"""

import datetime
import json
import pathlib
import re
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import e1_report as e1      # noqa: E402  the segment table, failure lines, satellite records
e0, sr = e1.e0, e1.sr

RUNS = ("auto", "static", "plain", "plain_sized")
PLAIN = ("plain", "plain_sized")     # runs under mpirun alone (run_plain, cluster/lib.sh)
STAMP = r"^\[manager [\d:]+\] "
# mpirun's binding report (--report-bindings, --display bind)
BOUND = re.compile(r"\brank (\d+) bound to (\S+)", re.I)
# a peer's atom count before its first run: read_data's, create_atoms', delete_atoms' new total
ATOMS = re.compile(r"^\s*(?:Created )?(\d+) atoms$|new total = (\d+)$", re.M)
SEGMENT_LINE = re.compile(STAMP + r"segment (\d+): \S+ ranks (\d+), window")
# a boundary the manager placed: 'window W, cycle C: <reason>; stop at cycle S (<detail>), next ranks N'
LAUNCHED = re.compile(STAMP + r"window (\d+), cycle (\d+): (.*); stop at cycle (\d+) \((.*)\), next ranks (\d+)$")
HOLD = re.compile(STAMP + r"window (\d+), cycle (\d+): hold \((.*)\)(?:; next consult in \d+ windows)?$")
# a proposal the manager did not carry out: too few cycles left, or no stop could be placed
NOT_CARRIED = re.compile(STAMP + r"(window \d+(?:, cycle \d+)?: .*(?:only \d+ cycles remain, hold|"
                         r"no boundary this window))$")
LAST_DECISION = re.compile(STAMP + r"last decision: (.*)$")


def run_wall(run):
    """Seconds from the first segment's launch to the last segment's mpirun exit; None when unknown."""
    records = [r for r in sr.jsonl(run / "segments.jsonl") if not r.get("event")]
    starts = [r["t_launch"] for r in records if isinstance(r.get("t_launch"), (int, float))]
    ends = [r["t_mpirun_exit"] for r in records if isinstance(r.get("t_mpirun_exit"), (int, float))]
    return (max(ends) - min(starts)) if starts and ends else None


def host_balance_note(seg):
    """The md driver's host balance of a segment (status host_balance, driver.balance_hosts) as one line,
    None before it existed (2026-11-03) or for a segment on one host."""
    try:
        status = json.loads((pathlib.Path(seg) / "md.status.json").read_text())
    except (OSError, TypeError, ValueError):
        return None
    hb = status.get("host_balance") if isinstance(status, dict) else None
    if not isinstance(hb, dict) or hb.get("reason") == "one host":
        return None
    costs = ", ".join(f"{h} {c}" for h, c in sorted((hb.get("costs") or {}).items()))
    if hb.get("applied"):
        gain = hb.get("gain") or 1.0
        return (f"md hosts balanced along {hb.get('axis')}: Pair us per exchange per atom {costs}; the slowest "
                f"ranks' pair time predicted {1.0 - 1.0 / gain:.1%} shorter")
    return f"md hosts not balanced: {hb.get('reason')}" + (f" (Pair us per atom {costs})" if costs else "")


def segment_walls(run):
    return {r["segment"]: r.get("wall_s") for r in sr.jsonl(run / "segments.jsonl")
            if not r.get("event") and "segment" in r}


def log_loops(path):
    """[(seconds, procs, steps, atoms, {section: avg seconds})] of a LAMMPS log, one per 'Loop time' line;
    the timer breakdown only when the run printed one (post yes) before the next run's line."""
    raw = sr.text(path)
    marks = list(sr.LOOP.finditer(raw))
    out = []
    for k, m in enumerate(marks):
        end = marks[k + 1].start() if k + 1 < len(marks) else len(raw)
        sections = {}
        for s in sr.SECTION.finditer(raw, m.end(), end):
            cells = [c.strip() for c in s.group(2).split("|")]
            try:      # min | avg | max | %varavg | %total; the Other row leaves min and max empty
                sections.setdefault(s.group(1), float(cells[1]))
            except (ValueError, IndexError):
                pass
        out.append((float(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), sections))
    return out


def md_loop_s(run):
    """Seconds md spent inside its LAMMPS loops over a run (its segments' md.log, or a plain run's own);
    None without a loop."""
    logs = sorted(p / "md.log" for p in run.iterdir() if p.is_dir() and e0.SEG.match(p.name))
    loops = [loop for path in (logs or [run / "md.log"]) for loop in log_loops(path)]
    return sum(loop[0] for loop in loops) if loops else None


def plain_run(d, run, exchanges, bad):
    """Print the plain run (run_plain, cluster/lib.sh) and return (wall seconds or None, (state, rc)).

    A failure, a missing log, dangerous builds, error lines or a peer's atom
    count that changed go into bad.
    """
    state = sr.load_json(run / "run.json") or {}
    rc = sr.text(d / f"{run.name}.rc").strip() or "?"
    wall = state.get("wall_s") if isinstance(state.get("wall_s"), (int, float)) else None
    print(f"\n{run.name}: mpirun alone, no mscouple; state {state.get('state')}, rc {rc}"
          + (f"; {state['reason']}" if state.get("reason") else "")
          + (f"; wall {wall:.0f} s" if wall is not None else ""))
    if rc != "0":
        for line in e1.tail(run / "coupling.log"):
            print(f"  out: {line}")
    bound = dict(BOUND.findall(sr.text(run / "coupling.log")))
    if bound:
        print(f"  {len(bound)} ranks bound to cores; rank 0, the GPU peer: {bound.get('0', '?')}")
    sized = (sr.load_json(d / "sized.json") or {}) if run.name == "plain_sized" else {}
    if sized.get("hosts"):
        print(f"  {sized.get('ranks')} md ranks and the GPU peer over {sized.get('nodes')} node(s), "
              f"{sized.get('slots')} slots of {sized.get('cpus')} CPUs: "
              + ", ".join(f"{h} {slots}" for h, _, slots in sized["hosts"]))
    per = 1000.0 / exchanges if exchanges else None     # seconds over the run -> ms per exchange
    dangerous, errors = 0, 0
    for log in state.get("logs") or ("dpd.log", "md.log"):
        raw = sr.text(run / log)
        loops = log_loops(run / log)
        if not loops:
            print(f"  {log}: no run finished")
            bad.append(f"{run.name} ({log}: no run finished)")
        dangerous += sum(int(x) for x in e0.DANGEROUS.findall(raw))
        errors += len(e0.ERROR_LINE.findall(raw))
        grid = e0.PROCGRID.search(raw)
        if len(loops) > 3:      # E3's scripts have one run each (e3.sh); another script may have more
            print(f"  {log}: {len(loops)} runs, {sum(loop[2] for loop in loops)} steps in "
                  f"{sum(loop[0] for loop in loops):.1f} s; the last three:")
        for seconds, procs, steps, atoms, sections in loops[-3:]:
            print(f"  {log}: {procs} procs" + (f" ({'x'.join(grid.groups())})" if grid else "")
                  + f", {steps} steps with {atoms} atoms in {seconds:.1f} s"
                  + (f", {seconds * per:.2f} ms per exchange" if per else "")
                  + (": " + ", ".join(f"{k} {v * per:.2f}" for k, v in sections.items()) if per and sections else ""))
        counts = [int(a or b) for a, b in ATOMS.findall(raw[:sr.LOOP.search(raw).start()])] if loops else []
        if counts and counts[-1] != loops[-1][3]:
            bad.append(f"{run.name} ({log}: {counts[-1]} atoms at the start, {loops[-1][3]} at the end)")
    if rc != "0" or state.get("state") != "finished" or dangerous or errors:
        bad.append(f"{run.name} (rc {rc}, state {state.get('state')}, {dangerous} dangerous builds, "
                   f"{errors} error lines)")
    return wall, (state.get("state"), rc)


def elapsed_s(text):
    """Seconds of a sacct Elapsed such as '1-02:03:04', '02:03:04' or '03:04'."""
    days, _, rest = (text or "").rpartition("-")
    parts = [int(p) for p in rest.split(":") if p.isdigit()]
    while len(parts) < 3:
        parts.insert(0, 0)
    return (int(days) if days.isdigit() else 0) * 86400 + parts[-3] * 3600 + parts[-2] * 60 + parts[-1]


def satellite_cpu_seconds(path):
    """CPU-seconds the satellite jobs held (sacct: Elapsed x AllocCPUS), and how many there were."""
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
        cpus = row.get("AllocCPUS", "")
        total += elapsed_s(row.get("Elapsed")) * (int(cpus) if cpus.isdigit() else 0)
    return total, jobs


def records_dir(d):
    """Where the auto run's pool snapshot and satellite records are: DIR, else the newest earlier*/ holding them.

    satellite_record writes satellites.txt in every job that ran auto; a
    resubmission that kept a finished auto run moved that job's records to
    earlier<k>/ and wrote none.
    """
    if (d / "satellites.txt").exists():
        return d
    earlier = [p for p in d.glob("earlier*") if (p / "satellites.txt").exists() and p.name[7:].isdigit()]
    return max(earlier, key=lambda p: int(p.name[7:])) if earlier else d


def queue_wait(d):
    """(seconds, submit, start) this job waited in the queue, from scontrol.txt; None when unknown."""
    text = sr.text(d / "scontrol.txt")
    submit = re.search(r"\bSubmitTime=(\S+)", text)
    start = re.search(r"\bStartTime=(\S+)", text)
    if not submit or not start:
        return None
    try:
        t0 = datetime.datetime.fromisoformat(submit.group(1))
        t1 = datetime.datetime.fromisoformat(start.group(1))
    except ValueError:
        return None
    # local times, through a daylight-saving change
    return time.mktime(t1.timetuple()) - time.mktime(t0.timetuple()), submit.group(1), start.group(1)


def base_cpus(d):
    """CPUs of the job's own node(s), from scontrol.txt; None when unknown."""
    m = re.search(r"\bNumCPUs=(\d+)", sr.text(d / "scontrol.txt"))
    return int(m.group(1)) if m else None


def manager_segments(run):
    """{segment: {ranks, launched, hold, not_carried}} from a run's manager.log, and its last decision line.

    launched is the boundary the manager placed in that segment, (window,
    cycle, reason, stop, next ranks), or None; hold the segment's last hold
    line, (window, cycle, reason); not_carried the proposals it did not
    carry out.
    """
    segs, current, last = {}, None, None
    for line in sr.text(run / "manager.log").splitlines():
        line = line.rstrip()
        m = SEGMENT_LINE.match(line)
        if m:
            current = int(m.group(1))
            segs[current] = dict(ranks=int(m.group(2)), launched=None, hold=None, not_carried=[])
            continue
        m = LAST_DECISION.match(line)
        if m:
            last = m.group(1)
            continue
        if current is None:
            continue
        m = LAUNCHED.match(line)
        if m:
            segs[current]["launched"] = (int(m.group(1)), int(m.group(2)), m.group(3), int(m.group(4)),
                                         int(m.group(6)))
            continue
        m = HOLD.match(line)
        if m:
            segs[current]["hold"] = (int(m.group(1)), int(m.group(2)), m.group(3))
            continue
        m = NOT_CARRIED.match(line)
        if m:
            segs[current]["not_carried"].append(m.group(1))
    return segs, last


def count_changes(run):
    """{segment: [records]}: the decision records that proposed another count, in order."""
    out = {}
    for r in sr.jsonl(run / "decisions.jsonl"):
        if r.get("choice") is not None and r.get("current_ranks") is not None and r["choice"] != r["current_ranks"]:
            out.setdefault(r.get("segment"), []).append(r)
    return out


def atom_counts(run):
    """{peer: (atoms_total in the run's first monitor row, in its last)} over the run's segments."""
    out = {}
    for seg in sorted(p for p in run.iterdir() if p.is_dir() and e0.SEG.match(p.name)):
        for path in sorted(seg.glob("*_monitor.jsonl")):
            rows = [r["atoms_total"] for r in sr.jsonl(path) if isinstance(r.get("atoms_total"), (int, float))]
            if rows:
                peer = path.name[:-len("_monitor.jsonl")]
                out[peer] = (out.get(peer, (rows[0],))[0], rows[-1])
    return out


def prediction(r):
    """The prediction of a count-changing record, for its decision line."""
    predicted = r.get("t_pick_ms", r.get("predicted_ms"))
    text = f"cycle {sr.fmt(r.get('t_current_ms'))} ms, predicted {sr.fmt(predicted)} ms"
    if r.get("predicted_gain_s") is not None:
        text += (f", gain predicted {sr.fmt(r['predicted_gain_s'], 0)} s against "
                 f"{sr.fmt(r.get('required_gain_s'), 0)} s required")
    return text + f", {r.get('remaining_cycles') or 0} cycles left"


def print_decisions(run, rows):
    """The boundaries the manager placed, the proposals it did not carry out, and why the count held."""
    by_index = {row["index"]: row for row in rows}
    segs, last = manager_segments(run)
    changes = count_changes(run)
    used = set()
    for index in sorted(segs):
        seg = segs[index]
        launched = seg["launched"]
        if launched:
            window, cycle, reason, stop, nxt_ranks = launched
            nxt = by_index.get(index + 1)
            ran = nxt["ranks"] if nxt else None
            if nxt_ranks == seg["ranks"]:
                print(f"  seg{index:02d} window {window}: null relaunch at {nxt_ranks} (stop at cycle {stop})"
                      + (f"; seg{index + 1:02d} ran {ran} (the start snap or probe it carried)"
                         if ran is not None and ran != nxt_ranks else ""))
            else:
                # the record the boundary carries out: the segment's last proposal of another count, not a
                # forced release the manager added for a satellite's end (printed as a manager change)
                record = ([r for r in changes.get(index) or [] if not r.get("forced")] or [None])[-1]
                if record is not None:
                    used.add(id(record))
                measured = (f"then measured {sr.fmt(nxt['stats']['op']['cycle'])} ms at {ran} in seg{index + 1:02d}"
                            if nxt and nxt["stats"] and ran == nxt_ranks else
                            f"seg{index + 1:02d} ran {ran if ran is not None else '?'} md ranks"
                            + (", failed" if nxt and nxt["error"] else ""))
                print(f"  seg{index:02d} window {window}: {seg['ranks']} -> {nxt_ranks} (stop at cycle {stop}; "
                      + (prediction(record) + "; " if record else "") + f"{measured}): {reason[:220]}")
        for line in seg["not_carried"]:
            print(f"  seg{index:02d} not carried out: {line[:260]}")
        if seg["hold"]:
            window, cycle, reason = seg["hold"]
            print(f"  seg{index:02d} last hold, window {window}, cycle {cycle}: {reason[:300]}")
    # the manager's own changes (a satellite's end, the start snap, a probe) were carried out at the
    # boundary they name, a satellite or safety boundary rather than a decided one; a verification it
    # carried into the next segment (carry_verification) is no move of its own
    for index in sorted(changes, key=lambda i: -1 if i is None else i):
        for r in changes[index]:
            if r.get("source") == "manager" and id(r) not in used:
                used.add(id(r))
                kind = ("forced release" if r.get("forced") else "probe" if r.get("probe")
                        else "start snap" if r.get("start_snap") else None)
                if kind is None:
                    print(f"  seg{(r.get('segment') or 0):02d} verification of {r['current_ranks']} -> "
                          f"{r['choice']} carried into the next segment: {(r.get('reason') or '')[:160]}")
                    continue
                print(f"  seg{(r.get('segment') or 0):02d} manager change at its boundary ({kind}): "
                      f"{r['current_ranks']} -> {r['choice']}: {(r.get('reason') or '')[:200]}")
    unused = [r for index in sorted(changes, key=lambda i: -1 if i is None else i) for r in changes[index]
              if id(r) not in used]
    for r in unused[:12]:
        print(f"  seg{(r.get('segment') or 0):02d} proposal not carried out: {r['current_ranks']} -> {r['choice']} "
              f"({r.get('action')}; {prediction(r)}): {(r.get('reason') or '')[:160]}")
    if len(unused) > 12:
        print(f"  ... and {len(unused) - 12} more proposals not carried out (decisions.jsonl)")
    holds = [r for r in sr.jsonl(run / "decisions.jsonl")
             if r.get("stationary") and r.get("choice") == r.get("current_ranks") and r.get("pick") is not None]
    if holds:
        r = holds[-1]
        parts = [f"at {r.get('current_ranks')}, pick {r.get('pick')}"]
        if r.get("balance_pick") is not None:
            # growth stops at the first count at or above it (balance_cap; since 2026-10-29)
            parts.append(f"balance {r['balance_pick']}"
                         + (f", growth capped at {r['balance_cap']}" if r.get("balance_cap") is not None else ""))
        if r.get("predicted_gain_s") is not None:
            parts.append(f"gain predicted {sr.fmt(r['predicted_gain_s'], 0)} s against "
                         f"{sr.fmt(r.get('required_gain_s'), 0)} s required")
        if r.get("lcb_saving_ms") is not None:
            parts.append(f"lower bound on the saving {sr.fmt(r['lcb_saving_ms'], 2)} ms")
        if r.get("quantile") is not None:
            parts.append(f"quantile {sr.fmt(r['quantile'], 2)}")
        parts.append(f"{r.get('remaining_cycles') or 0} cycles left")
        print(f"  last stationary hold record (seg{(r.get('segment') or 0):02d}, {r.get('consults') or 1} consult(s)): "
              + ", ".join(parts))
    if last:
        print(f"  last decision: {last[:300]}")


def main(argv):
    if len(argv) != 2 or not pathlib.Path(argv[1]).is_dir():
        print(__doc__.strip().splitlines()[2].strip())
        return 2
    d = pathlib.Path(argv[1])
    settings = sr.load_json(d / "settings.json") or {}
    inputs = pathlib.PurePath(settings.get("inputs") or "example_couette").name
    print(f"E3: {inputs} at {settings.get('exchanges', '?')} exchanges from one node")
    for env in e0.env_files(d):
        job, host, cpu, gpu, cpus = e0.env_line(env)
        print(f"  job {job}: host {host}; {cpu}; {gpu}; cores {cpus}")
        for line in re.findall(r"^(?:git|dirty|flags|mpirun|ulimit -l):.*$", sr.text(env), re.M):
            print("    " + line)
    for line in sr.text(d / "inputs.diff").splitlines():
        if re.match(r"^[-+]\s*run\s+\d+", line):
            print(f"  inputs: {line}")
    kept = records_dir(d)
    if kept != d:
        print(f"  the auto run's pool snapshot and satellite records: {kept.name}/ (the job that ran it)")
    offer = sr.load_json(kept / "alloc_grow.json") or {}
    pool = offer.get("pool") or {}
    base = {e1.short(h) for h, _ in pool.get("base_nodes") or []} or \
        {e1.short(e0.env_line(env)[1]) for env in e0.env_files(d)}
    if pool:
        print(f"  pool before the auto run: {pool.get('reason')}; fabric {pool.get('fabric')}; memory per CPU "
              f"{pool.get('mem_per_cpu')} MB; start allowed {pool.get('grace_s')} s; whole idle nodes "
              f"{len(pool.get('idle_nodes') or [])} {[h for h, _ in pool.get('idle_nodes') or []][:12]}; "
              f"spare-core nodes {len(pool.get('spare_nodes') or [])} "
              f"{[f'{h} {n}' for h, n in pool.get('spare_nodes') or []][:8]}; reachable md ceiling "
              f"{offer.get('reachable_ceiling')}")

    if settings.get("first_nodes"):
        # E3_FIRST_NODES (e3.sh, first_nodes_gate): the auto run's first growth steered onto the nodes named
        lines = [line.split(" ", 1) for line in sr.text(d / "first_nodes" / "gate.log").splitlines() if " " in line]
        opened = next((float(s) for s, what in lines if what.startswith("opened")), None)
        closed = next(((float(s), what) for s, what in lines if what.startswith("closed")), None)
        scans = sum(1 for _, what in lines if what == "restricted")
        looks = [line.split(" ", 1) for line in sr.text(d / "first_nodes.wait").splitlines() if " " in line]
        if looks:
            print(f"  before the auto run the job waited {(float(looks[-1][0]) - float(looks[0][0])) / 60:.0f} min for "
                  f"{', '.join(settings['first_nodes'])} (E3_FIRST_NODES_WAIT), {len(looks)} look(s); the last: {looks[-1][1]}")
        print(f"  first growth of the auto run steered onto {', '.join(settings['first_nodes'])} (E3_FIRST_NODES, a fault "
              f"injection; at most {settings.get('first_nodes_s')} s): {scans} restricted scan(s), "
              + (f"the gate {closed[1]} {closed[0] - opened:.0f} s after the run's start" if closed and opened
                 else "the gate never closed (no satellite request, no scan after the deadline)"))
    bad, walls, summary, ends, identity, last_op, unchecked, loop_s = [], {}, {}, {}, {}, {}, {}, {}
    for name in RUNS:
        run = d / name
        if not run.is_dir():
            if name in PLAIN and name not in (settings.get("runs") or ()):
                continue        # not asked for (E3_RUNS), as in every job before 2026-11-09
            if "plain_sized" in (settings.get("runs") or ()) and name not in settings["runs"]:
                continue        # the sized launch's own job runs nothing else
            print(f"\n{name}: not run")
            if name in (settings.get("runs") or RUNS):
                bad.append(f"{name} (not run)")
            continue
        loop_s[name] = md_loop_s(run)
        if name in PLAIN:
            walls[name], ends[name] = plain_run(d, run, settings.get("exchanges"), bad)
            continue
        state = sr.load_json(run / "run.json") or {}
        reason = state.get("reason")
        rc = sr.text(d / f"{name}.rc").strip() or "?"
        walls[name] = run_wall(run)
        ends[name] = (state.get("state"), rc)
        identity[name] = state.get("identity")
        print(f"\n{name}: state {state.get('state')}, rc {rc}" + (f"; {reason}" if reason else "")
              + (f"; wall {walls[name]:.0f} s" if walls[name] is not None else ""))
        if rc != "0":
            for line in e1.tail(d / f"{name}.out"):
                print(f"  out: {line}")
        print(f"{'seg':>3} {'md':>4} {'steady':>6} {'cycle':>8} {'md act':>8} {'GPU act':>8} {'GPU MUI':>8} "
              f"{'cost s':>7} {'wall s':>7}  md nodes (ranks) | dpd")
        rows = e1.segment_rows(run, reason if state.get("state") != "finished" else None)
        measured = [row for row in rows if row["stats"] and row["ranks"] is not None]
        if measured:
            last_op[name] = (measured[-1]["ranks"], measured[-1]["stats"]["op"]["cycle"])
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
            note = host_balance_note(row.get("dir"))
            if note:
                print(f"      {note}")
            if row["error"]:
                for line in e1.failure_lines(row["dir"]):
                    print(f"      mpirun: {line}")
        if name == "auto":
            print_decisions(run, rows)
            records = sr.jsonl(run / "segments.jsonl")
            # slow_classes_cleared and "remembered" come only from runs before 2026-10-30, when slow node
            # classes were kept between jobs
            for r in (r for r in records if r.get("event") in ("grow", "comm_excess", "replaced", "replacement_check",
                                                               "slow_classes_cleared", "replacement_abandoned")):
                if r.get("event") == "replacement_abandoned":
                    print(f"  replacement given up: seg{r.get('segment', 0):02d}: satellite {r.get('satellite')} could "
                          f"not give up {', '.join(r.get('hosts') or [])} alone ({r.get('error')}); they stay")
                    continue
                if r.get("event") == "slow_classes_cleared":
                    print(f"  slow classes cleared: seg{r.get('segment', 0):02d}: {len(r.get('classes') or [])} "
                          f"class(es) earlier runs found slow ran clean on {', '.join(r.get('hosts') or [])}")
                    continue
                if r.get("event") == "replacement_check":
                    print(f"  replacement check: seg{r.get('segment', 0):02d}: "
                          f"{sr.fmt(r.get('replacement_ms'))} ms on the replacement against "
                          f"{sr.fmt(r.get('blamed_ms'))} ms on the blamed hosts (gain {sr.fmt(r.get('gain_ms'))} "
                          f"+- {sr.fmt(r.get('se_gain_ms'))} ms): "
                          + ("blame refuted, " + (', '.join(r.get('hosts') or []) or 'its hosts')
                             + " returned to the pool" if r.get("refuted") else
                             "slower with an excess of its own: blame stands, the replacement's hosts blamed too"
                             if r.get("own_excess") else "blame stands")
                          + (f"; {len(r['remembered'])} class(es) remembered" if r.get("remembered") else ""))
                    continue
                if r.get("event") == "comm_excess":
                    # the event of every blame; signal "slow cores" (from 2026-10-30): the hosts' own Pair
                    # time per atom named them at any growth, saving_ms the cycle their replacement saves
                    label = "slow cores" if r.get("signal") == "slow cores" else "comm excess"
                    print(f"  {label}: seg{r.get('segment', 0):02d} window {r.get('window')}, cycle {r.get('cycle')}: "
                          + (f"replacing them saves {sr.fmt(r.get('saving_ms'))} +- {sr.fmt(r.get('se_saving_ms'))} "
                             f"ms of the cycle; " if r.get("saving_ms") is not None else "") +
                          f"{sr.fmt(r.get('t_measured_ms'))} ms measured against {sr.fmt(r.get('t_predicted_ms'))} ms "
                          f"predicted; the rest of the cycle {sr.fmt(r.get('rest_before_ms'))} -> "
                          f"{sr.fmt(r.get('rest_after_ms'))} ms (comm {sr.fmt(r.get('comm_before_ms'))} -> "
                          f"{sr.fmt(r.get('comm_after_ms'))} ms)"
                          + (f"; pair work {100 * r['pair_work_rise']:+.1f}% (pair {sr.fmt(r.get('pair_before_ms'))} -> "
                             f"{sr.fmt(r.get('pair_after_ms'))} ms)" if r.get("pair_work_rise") is not None else "")
                          + (f"; signal: {r['signal']}" if r.get("signal") else "")
                          + "; blamed "
                          f"{', '.join(r.get('blamed_hosts') or r.get('hosts') or [])}"
                          + (f" and {len(r['classes'])} node class(es), passing over "
                             f"{', '.join(r.get('class_nodes') or []) or 'no other node'}" if r.get("classes") else "")
                          + (f"; spared {', '.join(r['spared_hosts'])}" if r.get("spared_hosts") else "")
                          + f" (satellite {', '.join(r.get('satellites') or [])})"
                          + (f"; by {'Pair time per 1,000 atoms' if r['attribution'] == 'pair' else 'Comm time'} per "
                             f"host: " + ", ".join(f"{h} {v['pair_ms_per_katom' if r['attribution'] == 'pair' else 'comm_ms']}"
                                                   for h, v in sorted((r.get('host_times') or {}).items()))
                             if r.get("attribution") in ("pair", "comm") else "")
                          + ("; the replacement's own hosts" if r.get("replacement") else "")
                          + (f"; {len(r['remembered'])} class(es) remembered for later runs" if r.get("remembered") else ""))
                    continue
                if r.get("event") == "replaced":
                    gave = (f"{', '.join(r.get('hosts') or [])} left satellite {', '.join(r['kept_satellites'])}, "
                            f"which kept its other hosts" if r.get("kept_satellites") else
                            f"released satellite {', '.join(r.get('satellites') or [])} "
                            f"({', '.join(r.get('hosts') or [])})")
                    print(f"  replaced: seg{r.get('segment', 0):02d} boundary: {gave}; "
                          f"{r.get('ranks')} md ranks relaunched on the replacement slots")
                    continue
                took = r.get("acquisition_s", r.get("blocked_s"))
                print(f"  grow: wanted {r.get('wanted')} md ranks, gained {r.get('gained_slots')} slots "
                      + (f"(replacing {r.get('replaced_slots')} slots on {', '.join(r.get('replaced_hosts') or [])}) "
                         if r.get("replacement") else "")
                      + f"({'granted' if r.get('gained_slots') else 'none granted'} after {sr.fmt(took, 1)} s"
                      + (f", wait allowed {r['wait_s']} s" if r.get("wait_s") is not None else "") + ")"
                      + e1.acquisition_text(r))
            for line in sr.text(run / "manager.log").splitlines():
                if e1.MANAGER_LINE.match(line) and not line.split("] ", 1)[-1].startswith("grow: ssh to"):
                    print("  log: " + line.strip())
            counts = [row["ranks"] for row in rows if row["ranks"]]
            node_counts = [len(set(h for per in row["hosts"].values() for h in per)) for row in rows if row["hosts"]]
            summary.update(final=counts[-1] if counts else None, largest=max(counts) if counts else None,
                           nodes=max(node_counts) if node_counts else None,
                           grew=any(set(h for per in row["hosts"].values() for h in per) - base for row in rows))
        rs = e0.run_stats(run)
        unchecked[name] = rs["unchecked"]
        failed = sum(1 for row in rows if row["error"])
        if (rc != "0" or state.get("state") != "finished" or rs["dangerous"] or rs["errors"]
                or failed or rs["events"]):
            bad.append(f"{name} (rc {rc}, state {state.get('state')}, {failed} failed segment(s), "
                       f"events {rs['events']}, {rs['dangerous']} dangerous builds, {rs['errors']} error lines)")
        for peer, (first, last) in sorted(atom_counts(run).items()):
            if first != last:
                bad.append(f"{name} ({peer} atoms {first:g} at the start, {last:g} at the end)")
    if identity.get("auto") and identity.get("static") and identity["auto"] != identity["static"]:
        bad.append(f"auto and static ran different scripts or inputs (run.json identity "
                   f"{identity['auto'][:12]} against {identity['static'][:12]})")

    nodes = e1.satellite_nodes(kept / "satellite_nodes.txt")
    if nodes:
        print("\nsatellite nodes:")
        for node, cpus, mem, threads, features in nodes:
            print(f"  {node}: {cpus} CPUs, {mem} MB, {threads} threads per core; {', '.join(features)}")
    accounts = [line for line in sr.text(kept / "satellites.txt").splitlines() if line.strip()]
    if accounts:
        print("\nsatellite jobs (sacct):")
        for line in accounts:
            print("  " + line)

    print("\ncomparison:")
    auto_wall, static_wall = walls.get("auto"), walls.get("static")
    cpus = base_cpus(d)
    if summary:
        print(f"  auto: md ranks {summary.get('final')} at the end, at most {summary.get('largest')} on "
              f"{summary.get('nodes')} node(s)" + ("" if summary.get("grew") else "; it stayed on the job's node"))

    def unfinished(name):
        state, rc = ends.get(name, (None, None))
        return "" if (state, rc) == ("finished", "0") else f" (state {state}, rc {rc}: not finished)"

    if auto_wall is not None:
        held_s, jobs = satellite_cpu_seconds(kept / "satellites.txt")
        if cpus:
            total = cpus * auto_wall + held_s
            print(f"  auto: wall {auto_wall:.0f} s{unfinished('auto')}; CPU-hours {total / 3600:.1f} (the job's "
                  f"{cpus} CPUs {cpus * auto_wall / 3600:.1f}, {jobs} satellite job(s) {held_s / 3600:.1f}), "
                  f"{total / cpus / 3600:.2f} node-hours of {cpus} CPUs")
        else:
            print(f"  auto: wall {auto_wall:.0f} s{unfinished('auto')}; {jobs} satellite job(s) held "
                  f"{held_s / 3600:.1f} CPU-hours (the job's CPU count unknown: no scontrol.txt)")
    if static_wall is not None:
        print(f"  static: wall {static_wall:.0f} s{unfinished('static')}"
              + (f"; CPU-hours {cpus * static_wall / 3600:.1f}, {static_wall / 3600:.2f} node-hours of {cpus} CPUs"
                 if cpus else ""))
    plain_wall = walls.get("plain")
    if plain_wall is not None:
        print(f"  plain: wall {plain_wall:.0f} s{unfinished('plain')}, mpirun alone at "
              f"{settings.get('static_ranks', '?')} md ranks"
              + (f"; CPU-hours {cpus * plain_wall / 3600:.1f}" if cpus else ""))
    sized_wall, sized = walls.get("plain_sized"), sr.load_json(d / "sized.json") or {}
    if sized_wall is not None:
        print(f"  plain_sized: wall {sized_wall:.0f} s{unfinished('plain_sized')}, mpirun alone at "
              f"{settings.get('sized_ranks', sized.get('ranks', '?'))} md ranks on {sized.get('nodes', '?')} node(s)"
              + (f"; CPU-hours {sized['cpus'] * sized_wall / 3600:.1f}" if sized.get("cpus") else ""))
    if auto_wall and static_wall and not unfinished("auto") and not unfinished("static"):
        print(f"  auto against static: {static_wall / auto_wall:.2f}x faster ({static_wall - auto_wall:.0f} s saved)")
        exchanges = settings.get("exchanges")
        if "auto" in last_op and "static" in last_op and exchanges:
            final, final_cycle = last_op["auto"]
            # the static run's time outside its steady cycles (start-up and end) stays
            overhead = static_wall - exchanges * last_op["static"][1] / 1000.0
            nodes_needed = -(-(final + 2) // cpus) if cpus else None
            print(f"  a static run at {final} md ranks from the start: about "
                  f"{exchanges * final_cycle / 1000.0 + overhead:.0f} s predicted ({exchanges} exchanges at auto's "
                  f"{final_cycle:.1f} ms, plus the static run's {overhead:.0f} s outside its steady cycles)"
                  + (f"; it needs {nodes_needed} nodes of {cpus} CPUs and one GPU, whose queue wait "
                     f"cluster/queue_survey.sh measures" if nodes_needed else ""))
    elif auto_wall or static_wall:
        print(f"  auto against static: not compared (auto state {ends.get('auto', ('-', '-'))[0]}, rc "
              f"{ends.get('auto', ('-', '-'))[1]}; static state {ends.get('static', ('-', '-'))[0]}, rc "
              f"{ends.get('static', ('-', '-'))[1]})")
    if static_wall and plain_wall and not unfinished("static") and not unfinished("plain"):
        print(f"  static against plain, mscouple at a fixed count: wall {static_wall / plain_wall - 1:+.1%} "
              f"({static_wall - plain_wall:+.0f} s)"
              + (f", md inside its loops {loop_s['static'] - loop_s['plain']:+.0f} s"
                 if loop_s.get("static") is not None and loop_s.get("plain") is not None else ""))
    if auto_wall and plain_wall and not unfinished("auto") and not unfinished("plain"):
        print(f"  auto against plain: {plain_wall / auto_wall:.2f}x faster ({plain_wall - auto_wall:.0f} s saved)")
    # where each run's wall time went: md inside its LAMMPS loops, or outside them (launches, set-up,
    # mscouple's pauses between chunks and its relaunches)
    for name in RUNS:
        if walls.get(name) is not None and loop_s.get(name) is not None:
            print(f"  {name}: md inside its LAMMPS loops {loop_s[name]:.0f} s, outside them "
                  f"{walls[name] - loop_s[name]:.0f} s")
    wait = queue_wait(d)
    if wait:
        hours, rest = divmod(int(wait[0]), 3600)
        asked = (f"{sized['cpus']} CPUs on {sized.get('nodes')} nodes" if sized.get("cpus") and sized_wall is not None
                 else f"{cpus} CPUs" if cpus else "its node")
        print(f"  this job waited {hours}:{rest // 60:02d}:{rest % 60:02d} in the queue for "
              f"{asked} and one GPU (submitted {wait[1]}, started {wait[2]}); "
              f"the auto run's satellite waits are inside its wall")
    print()
    blind = "; ".join(f"{name} {', '.join(segs)}" for name, segs in unchecked.items() if segs)
    print("Health: " + ("every run finished with rc 0, no failed or retried segment, no dangerous builds, "
                        "no error lines and no change of a peer's atom count" if not bad else
                        "check " + "; ".join(bad))
          + (f". Dangerous builds come from LAMMPS's neighbor summary at the end of a segment's last run, "
             f"which these did not print (a run stopped at a boundary prints none): {blind} unchecked"
             if blind else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
