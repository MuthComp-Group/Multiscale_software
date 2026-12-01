"""Rank slots available to the run: the batch allocation, or this node.

Under SLURM or PBS the slots are the tasks the job was granted, which is what
mpirun inside the job can place; outside a batch system they are the node's
SMT-capable cores (on a hybrid CPU, the performance cores). Returns the total
slot count and the slots on the first node, where the job script and the
manager run and where the accelerator peer is placed. Inside a SLURM job
it also reads when the job ends (JobEnd, from squeue), which bounds the
manager's horizon and places its final checkpoint. Standard library only.

`python -m mscouple.allocation [--fixed-ranks N] [--np auto|M] [--no-grow]` is
a dry run for a new cluster or job script: it prints, as JSON, the slots
detected here, the scheduler variables they came from, the job's end as
squeue reports it, whether a SLURM growth pool would be active and what it
sees (idle nodes, slots held and reachable), and the rank ceiling, starting
count and node size the manager would derive for a fixed peer of N ranks
(default 1) and a malleable peer written `-np M` (default `-np auto`), and
the core the manager would be pinned to.
Nothing is launched or submitted; compare the output with
`scontrol show job -d` inside the job.
"""

import collections
import json
import os
import re
import socket
import subprocess
import sys
import time

# squeue is asked for the job's end at most once per this many seconds: a bound
# on the load a run puts on slurmctld, not a tuning value. Between polls the
# local clock carries the end, and a limit changed with `scontrol update` is
# seen within one poll.
JOB_END_POLL_S = 60.0


def run_cmd(args, timeout=30):
    """stdout of a scheduler command, '' on any failure."""
    try:
        r = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def expand_slurm_counts(text):
    """[64, 64, 32] from SLURM's compressed per-node counts '64(x2),32'."""
    counts = []
    for item in (text or "").split(","):
        item = item.strip()
        if not item:
            continue
        m = re.fullmatch(r"(\d+)(?:\(x(\d+)\))?", item)
        if not m:
            raise ValueError(f"cannot parse SLURM per-node count '{text}'")
        counts += [int(m.group(1))] * int(m.group(2) or 1)
    return counts


def smt_core_ceiling():
    """Cores of this node to consider for ranks, from the topology.

    Cores that carry two or more logical CPUs are counted; on a hybrid chip
    those are the performance cores, which is where the desktop cliff sits.
    On a uniform node every core qualifies, or, without SMT, every core is
    counted. Falls back to half the logical CPUs.
    """
    try:
        out = subprocess.run(["lscpu", "-p=CPU,CORE"], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return max(1, (os.cpu_count() or 2) // 2)
    threads = {}
    for line in out.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        cpu, core = line.split(",")[:2]
        threads.setdefault(int(core), set()).add(int(cpu))
    if not threads:
        return max(1, (os.cpu_count() or 2) // 2)
    smt = [c for c, t in threads.items() if len(t) >= 2]
    return len(smt) if smt else len(threads)


def slurm_slots(env):
    per_node = expand_slurm_counts(env.get("SLURM_TASKS_PER_NODE"))
    if not per_node:
        cpus = expand_slurm_counts(env.get("SLURM_JOB_CPUS_PER_NODE"))
        per_task = int(env.get("SLURM_CPUS_PER_TASK") or 1)
        per_node = [max(1, c // per_task) for c in cpus]
    if not per_node and env.get("SLURM_NTASKS"):
        per_node = [int(env["SLURM_NTASKS"])]
    return per_node


def pbs_slots(env):
    path = env.get("PBS_NODEFILE")
    if not path or not os.path.isfile(path):
        return []
    with open(path) as f:
        hosts = [line.strip() for line in f if line.strip()]
    return list(collections.Counter(hosts).values())   # insertion order = node order


def detect(env=None, topology=smt_core_ceiling):
    """dict(source, total, first_node, nodes) for the slots this run may use."""
    source, per_node = batch_allocation(os.environ if env is None else env)
    if per_node:
        return dict(source=source, total=sum(per_node), first_node=per_node[0], nodes=len(per_node))
    cores = topology()
    return dict(source="node topology", total=cores, first_node=cores, nodes=1)


def batch_allocation(env):
    """(scheduler, slots of each node in the order mpirun fills them), (None, []) outside a batch job."""
    for source, finder in (("slurm", slurm_slots), ("pbs", pbs_slots)):
        if source == "slurm" and not env.get("SLURM_JOB_ID"):
            continue
        per_node = finder(env)
        if per_node:
            return source, list(per_node)
    return None, []


def batch_nodes(env=None):
    """Slots of each node of the batch allocation, in the order mpirun fills them; [] outside one."""
    return batch_allocation(os.environ if env is None else env)[1]


def derive(slots, fixed_ranks, requested=None, reserve=0):
    """dict(ceiling, start) of the malleable peer on the slots held.

    The ceiling is every slot minus the fixed peer's ranks. The start is the
    user's `-np N`, or else the first node's share of that ceiling, where the
    fixed peer takes the first slots. A requested start above the ceiling is
    the user's own count and raises the ceiling to it. `reserve` (0 or 1,
    manager_core) is the first-node slot kept for the manager: the derived
    start leaves it free, and on a single-node allocation so does the
    ceiling. On several nodes mpirun fills the first node's slots before the
    next node's, so a count past the first node cannot keep that slot free,
    and the ceiling is not lowered there.
    """
    ceiling = max(1, slots["total"] - fixed_ranks - ceiling_reserve(slots, reserve))
    start = int(requested or max(1, min(ceiling, slots["first_node"] - fixed_ranks - reserve)))
    return dict(ceiling=max(ceiling, start), start=start)


def ceiling_reserve(slots, reserve):
    """The part of the manager's reserved slot that also lowers the ceilings: all of it on one node."""
    return reserve if slots.get("nodes", 1) == 1 else 0


def gpus_per_node(env=None, runner=None):
    """GPUs the run holds on each node, from its first node: what a GPU peer's ranks use there; 0 for none.

    Inside a SLURM job SLURM_GPUS_ON_NODE, else the entries of SLURM_JOB_GPUS;
    otherwise (and when the job names none) the entries of
    CUDA_VISIBLE_DEVICES when it is set, else the GPUs `nvidia-smi -L` lists.
    GPU-node growth takes every node like the first, so one number serves
    for all of them.
    """
    env = os.environ if env is None else env
    if env.get("SLURM_JOB_ID"):
        on_node = (env.get("SLURM_GPUS_ON_NODE") or "").strip()
        if on_node.isdigit():
            return int(on_node)
        listed = [g for g in (env.get("SLURM_JOB_GPUS") or "").split(",") if g.strip()]
        if listed:
            return len(listed)
    visible = env.get("CUDA_VISIBLE_DEVICES")
    if visible is not None:
        if visible.strip() in ("", "NoDevFiles", "-1"):
            return 0
        return len([d for d in visible.split(",") if d.strip()])
    out = (runner or run_cmd)(["nvidia-smi", "-L"])
    return sum(1 for line in out.splitlines() if line.startswith("GPU "))


# ----------------------------------------------------------------------------- the manager's core

SYSFS_CPU = "/sys/devices/system/cpu"


def allowed_cores(cpus=None, sysfs=SYSFS_CPU):
    """[[logical CPUs of one core], ...] this process may run on, ordered by first CPU; [] when unknown.

    cpus defaults to the process's affinity (under a batch system, the job's
    CPUs on this node). CPUs of one core share (package, die, core) ids in
    sysfs; a CPU whose ids cannot be read counts as a core of its own. The
    order by first CPU id follows hwloc's logical order on common Linux
    numberings, which mpirun's binding fills from the front.
    """
    try:
        cpus = sorted(os.sched_getaffinity(0) if cpus is None else cpus)
    except (AttributeError, OSError):
        return []
    cores = {}
    for cpu in cpus:
        ids = []
        for name in ("physical_package_id", "die_id", "core_id"):
            try:
                with open(os.path.join(sysfs, f"cpu{cpu}", "topology", name)) as f:
                    ids.append(int(f.read().strip()))
            except (OSError, ValueError):
                if name != "die_id":           # older kernels have no die_id
                    ids = None
                    break
        key = tuple(ids) if ids else ("cpu", cpu)
        cores.setdefault(key, []).append(cpu)
    return sorted(cores.values(), key=lambda core: core[0])


def manager_core(slots, fixed_ranks, cores):
    """(reserve, cpus): the first-node slot the malleable peer gives up (0 or 1) and the manager's core.

    cores are the first node's cores this process may use (allowed_cores).
    A node with more cores than slots has a core no rank is placed on: the
    last one, with no reservation. Otherwise one slot is reserved, so the
    derived start (first-node slots - fixed ranks - 1) leaves the last core,
    which mpirun's by-slot placement fills last, to the manager. cpus is
    None (no pinning) when the topology is unknown or the node has too few
    slots to give one up.
    """
    if not cores:
        return 0, None
    if len(cores) > slots["first_node"]:
        return 0, list(cores[-1])
    if slots["first_node"] - fixed_ranks - 1 < 1:
        return 0, None
    return 1, list(cores[-1])


def pin_thread(cpus):
    """Bind the calling thread to cpus; returns its previous CPU set, None when that is not possible.

    On Linux the affinity belongs to the thread and a child process inherits
    the affinity of the thread that starts it, so a caller that pins itself
    starts its children from a thread holding the previous set.
    """
    try:
        previous = os.sched_getaffinity(0)
        os.sched_setaffinity(0, set(cpus))
    except (AttributeError, OSError, ValueError):
        return None
    return previous


# ----------------------------------------------------------------------------- job end

NO_LIMIT = ("UNLIMITED", "NOT_SET", "INVALID", "INFINITE", "N/A", "NONE", "UNKNOWN")


def parse_slurm_duration(text):
    """Seconds in a SLURM duration, None for none or no limit.

    squeue prints the time left as M:SS, H:MM:SS or D-HH:MM:SS; the forms
    SLURM accepts for --time (minutes, D-HH, D-HH:MM) are read as well.
    """
    text = (text or "").strip()
    if not text or text.upper() in NO_LIMIT:
        return None
    days, rest = 0, text
    if "-" in text:
        day_text, rest = text.split("-", 1)
        if not day_text.isdigit():
            return None
        days = int(day_text)
    parts = rest.split(":")
    if not 1 <= len(parts) <= 3 or not all(p.isdigit() for p in parts):
        return None
    values = [int(p) for p in parts]
    if "-" in text:                            # D-H, D-H:M, D-H:M:S
        h, m, s = (values + [0, 0])[:3]
    elif len(values) == 3:                     # H:M:S
        h, m, s = values
    else:                                      # M or M:S
        h, (m, s) = 0, (values + [0])[:2]
    return float(((days * 24 + h) * 60 + m) * 60 + s)


def parse_slurm_time(text):
    """Epoch seconds of a SLURM timestamp such as 2026-09-25T18:00:00 (local time), None otherwise."""
    try:
        return time.mktime(time.strptime((text or "").strip(), "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, OverflowError):
        return None


class JobEnd:
    """When the batch job holding the run ends, in epoch seconds, from squeue (polled, cached).

    Inside a SLURM job `squeue -h -j JOB -o %L|%e` gives the time left and
    the end time. The time left is preferred, since it needs no agreement
    between this node's clock and slurmctld's; the end time is the fallback.
    A failed query keeps the last known end; before any answer,
    SLURM_JOB_END_TIME (set at job start by SLURM 21.08 and later) stands in.
    end() is None outside SLURM, for a job without a time limit, and when
    nothing answers; PBS jobs are not read. `source` says where the value
    came from. runner and clock replace squeue and time.time in tests.
    """

    def __init__(self, env=None, runner=run_cmd, clock=time.time, poll_s=JOB_END_POLL_S):
        env = os.environ if env is None else env
        self.job = env.get("SLURM_JOB_ID")
        try:
            self.env_end = float(env.get("SLURM_JOB_END_TIME") or 0) or None
        except ValueError:
            self.env_end = None
        self.runner, self.clock, self.poll_s = runner, clock, poll_s
        self.value, self.source, self.polled = None, None, None
        self.answered = False     # squeue answered at least once

    def end(self):
        if not self.job:
            return None
        now = self.clock()
        if self.polled is not None and now - self.polled < self.poll_s:
            return self.value
        self.polled = now
        out = self.runner(["squeue", "-h", "-j", self.job, "-o", "%L|%e"]).strip()
        if out:
            self.answered = True
            left_text, _, end_text = out.splitlines()[0].partition("|")
            left, end = parse_slurm_duration(left_text), parse_slurm_time(end_text)
            if left is not None:
                self.value, self.source = now + left, "squeue %L"
            elif end is not None:
                self.value, self.source = end, "squeue %e"
            else:
                self.value, self.source = None, "no time limit (squeue)"
        elif not self.answered and self.env_end:
            self.value, self.source = self.env_end, "SLURM_JOB_END_TIME"
        return self.value

    def left(self):
        """Seconds until the job's end, None without one."""
        end = self.end()
        return None if end is None else end - self.clock()


def node_slots(slots):
    """Slots of one node for whole-node candidate counts: the first node's (the node itself outside a batch system)."""
    return slots["first_node"]


def held_ceiling(current, held_slots, fixed_ranks, reserve=0):
    """Malleable-peer ranks a growth pool's held slots place, never below the count running.

    reserve is the first-node slot kept for the manager (the pool's hostfile
    lists the first node with one slot less).
    """
    return max(current, held_slots - fixed_ranks - reserve)


def reachable_ceiling(held, reachable_slots, fixed_ranks, reserve=0):
    """Ceiling offered to the controller with a growth pool: held, or held plus what the pool offers."""
    return max(held, reachable_slots - fixed_ranks - reserve)


# ----------------------------------------------------------------------------- dry run

SCHEDULER_VARIABLES = ("SLURM_JOB_ID", "SLURM_JOB_NODELIST", "SLURM_JOB_PARTITION", "SLURM_NNODES",
                       "SLURM_NTASKS", "SLURM_TASKS_PER_NODE", "SLURM_JOB_CPUS_PER_NODE",
                       "SLURM_CPUS_PER_TASK", "SLURM_CPUS_ON_NODE", "SLURM_JOB_END_TIME", "PBS_JOBID",
                       "PBS_NODEFILE")


def report(env=None, fixed_ranks=1, grow=True, runner=None, topology=smt_core_ceiling, requested=None,
           cores=None):
    """What the manager would derive here, as a JSON-ready dict (see the module docstring).

    requested is the malleable peer's `-np M`, None for `-np auto`; like the
    manager, the start is then M and the ceiling at least M. The pool is
    built the way the manager builds it: only inside a SLURM job, only when
    growth is on (`--no-grow` turns it off), and it is active only when the
    job's node list matches its per-node counts and sinfo answers. `runner`
    replaces the scheduler commands in tests. The candidate counts the
    manager later offers the controller need the box, which only the
    running script reports; node_slots is the node size they prefer. The
    start is the one derived from the slots: the manager also moves a
    derived start onto a count that keeps the pinned factors of the CPU
    peer's `processors` command, read from its script, which the dry run
    does not see.
    Inside a SLURM job, job_end is the job's end as the manager reads it.
    manager_core is the slot reserved for the manager (0 or 1) and the CPUs
    it would be pinned to; `cores` replaces this node's allowed_cores() in
    tests.
    """
    from . import elastic    # elastic imports this module
    env = dict(os.environ if env is None else env)
    slots = detect(env, topology)
    cores = allowed_cores() if cores is None else cores
    reserve, cpus = manager_core(slots, fixed_ranks, cores)
    derived = derive(slots, fixed_ranks, requested, reserve)
    out = dict(detect=slots, variables={k: env[k] for k in SCHEDULER_VARIABLES if k in env},
               node=dict(hostname=socket.gethostname(), logical_cpus=os.cpu_count(),
                         smt_core_ceiling=topology(), allowed_cores=len(cores)),
               fixed_ranks=fixed_ranks, requested=requested, ceiling=derived["ceiling"],
               start=derived["start"], node_slots=node_slots(slots),
               manager_core=dict(reserve=reserve, cpus=cpus),
               # a GPU peer written -np auto grows by such nodes, one rank per GPU (GPU-node growth)
               gpus_per_node=gpus_per_node(env, runner))
    if slots["source"] == "slurm":
        job_end = JobEnd(env=env, runner=runner or run_cmd)
        end = job_end.end()
        out["job_end"] = dict(
            end=None if end is None else time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(end)),
            left_s=None if end is None else round(end - time.time()), source=job_end.source)
    pool = None
    if not grow:
        reason = "growth off (--no-grow)"
    elif slots["source"] != "slurm":
        reason = "not inside a SLURM job"
    else:
        pool = elastic.SlurmPool(env=env, runner=runner or elastic.run_cmd, say=lambda msg: None)
        reason = ("active" if pool.active else
                  "SLURM_JOB_NODELIST does not match the per-node task counts" if not pool.base else
                  "sinfo does not answer")
    info = dict(active=bool(pool and pool.active), reason=reason)
    if pool and pool.active:
        held, reachable = pool.held_slots(), pool.reachable_slots()
        info.update(partition=pool.partition, mpi=pool.flavor, cpus_per_task=pool.cpus_per_task,
                    base_nodes=[list(h) for h in pool.base], idle_nodes=[list(h) for h in pool.idle_nodes()],
                    spare_nodes=[list(h) for h in pool.spare_nodes()],
                    held_slots=held, reachable_slots=reachable,
                    # the fabric features satellites must carry (read by the scans above), the
                    # memory per CPU they ask for and how long one may take to start
                    fabric=pool.fabric, mem_per_cpu=pool.mem_per_cpu, grace_s=pool.grace_s)
        # the manager's held_ceiling and reachable_ceiling at the first decision
        lowered = ceiling_reserve(slots, reserve)
        out["held_ceiling"] = held_ceiling(derived["start"], held, fixed_ranks, lowered)
        out["reachable_ceiling"] = reachable_ceiling(out["held_ceiling"], reachable, fixed_ranks, lowered)
    else:
        out["held_ceiling"] = out["reachable_ceiling"] = derived["ceiling"]
    out["pool"] = info
    return out


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(prog="python -m mscouple.allocation",
                                     description="Print the slots, SLURM growth pool and rank ceiling "
                                                 "mscouple would use here; nothing is launched.")
    parser.add_argument("--fixed-ranks", type=int, default=1, metavar="N",
                        help="ranks of the fixed (accelerator) peer, its -np (default 1)")
    parser.add_argument("--np", default="auto", metavar="auto|M", dest="np",
                        help="the malleable peer's -np as written on the mscouple line (default auto)")
    parser.add_argument("--no-grow", action="store_true",
                        help="as the developer option of python -m mscouple: no SLURM growth pool")
    args = parser.parse_args(argv)
    if args.np != "auto" and not (args.np.isdigit() and int(args.np) > 0):
        parser.error(f"--np must be auto or a positive integer, not {args.np}")
    requested = None if args.np == "auto" else int(args.np)
    print(json.dumps(report(fixed_ranks=args.fixed_ranks, grow=not args.no_grow, requested=requested),
                     indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
