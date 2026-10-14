"""Grow and shrink the CPU peer's nodes with idle resources of the cluster (SLURM).

The user's job reserves a small base allocation: the accelerator node and its
CPU cores. When the controller's balance pick exceeds the slots held, the
manager asks this pool for more. The pool reads the nodes of the job's
partition (`scontrol -o show node`) and offers two kinds of resources, whole
nodes first (owner decision of 2026-10-14):
- whole idle nodes without GPUs, every core of each;
- spare cores of partly used nodes: a node in state MIXED whose GPUs, if it
  has any, are all in use, less the cores the site keeps for GPU jobs
  (RestrictedCoresPerGPU). A node with a free GPU, idle or partly used, is
  left alone, so CPU ranks never strand a GPU that another job could use.
A node in any other state, or with a state flag (drained, planned for a
pending job, reserved, powered down, ...), is not offered, nor are the base
job's nodes, nodes this run already holds, and nodes a failed segment named.
When the site gives every job a matching-OR constraint over its fabrics
(`Features=[a|b|...]`, Palmetto 2's interconnects), only nodes carrying the
base node's fabric are offered and every satellite is constrained to it, so
one MPI job never spans two fabrics. Slots are physical cores (cores per
socket x sockets, or the effective CPUs over the threads per core) divided by
the job's CPUs per task.

One acquisition covers the slots asked with at most two extra jobs
("satellites"), each naming its nodes, so Slurm cannot place it on a node the
scan did not offer: whole idle nodes first, those with the most slots first,
every slot and all the memory of each (which keeps other jobs off their cores
without --exclusive, which some sites refuse); the rest from spare cores, the
slots still needed from the nodes with the most of them, at the base job's
memory per CPU. Satellites are not requeued. They may only start promptly:
one not running within the grace period (GRACE_S plus one backfill interval
of the site, from `scontrol show config`, since in a busy partition a
low-priority job usually starts in a backfill cycle) is cancelled, the
pending reason is logged, and the run continues at the slots it holds. A
satellite announces its start by writing its node list and tasks and CPUs per
node to a file in the run directory, so the manager waits on the shared
filesystem rather than on the scheduler. When no file has appeared by the end
of the grace period (a filesystem may show a new file late), one squeue
decides for a whole-node satellite; a spare-core satellite, whose tasks per
node only the file gives, is then cancelled. The manager times each
acquisition; until one has granted slots it takes acquisition_bound_s() (the
grace period plus the first satellite's ssh check) as the time a boundary
onto new resources waits for them. A running satellite only holds its slots:
its batch script asks squeue about the parent job once a minute and lets go
after HOLD_MISSES empty answers in a row, so a scheduler timeout does not end
it, while a crashed manager cannot leave it behind. Its time limit is the
parent's time left (the manager's job end). The next segment's mpirun places
ranks on the satellites from a hostfile that lists the base nodes first, so
the accelerator peer keeps the first slot of the first node. When the
controller releases ranks, satellites that are no longer needed are cancelled
at the boundary and their resources return to the cluster.

Repeated scheduler queries are at least SLURM_POLL_S apart, as sites ask of
Slurm commands in a loop (Palmetto 2: 60 s): the node scan is cached that
long (and refreshed for an acquisition whose offers are older than the grace
period), acquisitions start no sooner after the previous one, and each
satellite checks its parent job once per SLURM_POLL_S.

A launch that spans the base job and satellites cannot use the job's own
srun-based startup, which only reaches the base job's nodes, so the SLURM
variables are removed from mpirun's environment and it starts remote ranks
over ssh. That needs ssh into nodes of one's own jobs, which clusters with
pam_slurm_adopt allow. The first satellite is checked with a non-interactive
ssh before use; if that fails it is cancelled and growth is disabled for the
run. Open MPI is given the prefix of the mpirun in use when its remote daemon
lives there, so the remote daemons start from the same installation without
the job's modules, and starts every remote daemon from the first node (no
tree spawn).

A segment whose mpirun fails on a launch over satellites is retried without
the host the failure names (blacklist: its satellite is cancelled with every
host it held, and the host is never offered again), or on the base job's
nodes alone when no host is named. A segment the manager terminated as hung
is retried on the base job's nodes without blaming a host, since mpirun then
names the nodes of the ranks the manager's own signal ended.

When the manager keeps a core of the first node for itself (a single-node
base job whose cores all carry slots), the hostfile lists the first node
with one slot less, so mpirun's by-slot placement leaves that core free.

Outside SLURM, or without sbatch/sinfo, the pool is inactive and the run keeps
the slots of its allocation. Standard library only.
"""

import os
import re
import shlex
import shutil
import time

from . import allocation

GRACE_S = 20.0            # the main scheduler's chance to start a satellite (the site's backfill interval is added)
BF_INTERVAL_S = 30.0      # Slurm's default bf_interval, when the site's SchedulerParameters name none
SLURM_POLL_S = 60.0       # least time between repeated calls of one scheduler query (Palmetto 2: 60 s)
IDLE_CACHE_S = SLURM_POLL_S   # the node scan is not repeated more often than this
BACKOFF_S = 300.0         # after a satellite failed to start, nothing is offered for this long
SSH_TIMEOUT_S = 15
HOLD_MISSES = 3           # a satellite lets go after this many empty answers in a row about its parent (a minute apart)


run_cmd = allocation.run_cmd     # stdout of a scheduler command, '' on any failure


def scheduler_grace_s(config):
    """Seconds a satellite may take to start: GRACE_S plus one backfill interval of the site.

    In a busy partition the main scheduler stops at the first pending job it
    cannot start, so a low-priority satellite usually starts in a backfill
    cycle, which runs every bf_interval seconds (`scontrol show config`,
    SchedulerParameters; Slurm's default 30 s). Without the backfill
    scheduler only GRACE_S is allowed.
    """
    text = config or ""
    kind = re.search(r"^SchedulerType\s*=\s*(\S+)", text, re.M)
    if kind and "backfill" not in kind.group(1):
        return GRACE_S
    m = re.search(r"\bbf_interval=(\d+)", text)
    return GRACE_S + (float(m.group(1)) if m else BF_INTERVAL_S)


def acquisition_bound_s(ssh_checked=False, grace_s=None):
    """Longest a satellite acquisition can block the manager, from the pool's declared limits.

    A satellite not running within the grace period (scheduler_grace_s;
    GRACE_S plus Slurm's default backfill interval when unknown) is
    cancelled, and the first one is also checked with an ssh of at most
    SSH_TIMEOUT_S (+5 s for the command itself). The manager passes this
    bound to the controller as the acquisition time of a boundary onto new
    nodes until an acquisition was measured.
    """
    grace = GRACE_S + BF_INTERVAL_S if grace_s is None else grace_s
    return grace + (0.0 if ssh_checked else SSH_TIMEOUT_S + 5.0)


def expand_hostlist(text, runner=run_cmd):
    """['n01', 'n02'] from a SLURM hostlist such as 'n[01-02]'."""
    if not text:
        return []
    out = runner(["scontrol", "show", "hostnames", text])
    hosts = out.split()
    return hosts or [text]


def mpi_flavor(runner=run_cmd):
    """'openmpi' or 'hydra' (MPICH, Intel MPI) from `mpirun --version`."""
    out = runner(["mpirun", "--version"]).lower()
    if "open mpi" in out or "open-mpi" in out or "openrte" in out:
        return "openmpi"
    return "hydra"


OFFERED_STATES = ("IDLE", "MIXED")    # a state with any flag (+DRAIN, +PLANNED, +RESERVED, ...) is not offered


def parse_nodes(text):
    """[{key: value}] from `scontrol -o show node`, one dict per node line.

    A line is read up to its free-text fields (Reason, Comment, Extra), whose
    values may hold spaces; the fields the pool needs come before them.
    """
    nodes = []
    for line in (text or "").splitlines():
        line = re.split(r"\s(?:Reason|Comment|Extra)=", line, maxsplit=1)[0]
        fields = dict(re.findall(r"(?:^|\s)(\w+)=(\S*)", line))
        if fields.get("NodeName"):
            nodes.append(fields)
    return nodes


def _int(text, default=0):
    try:
        return int(str(text).rstrip("M"))
    except (TypeError, ValueError):
        return default


def cpu_list_count(text):
    """Number of CPUs in a list such as '0-3,8,10-11'."""
    count = 0
    for item in (text or "").split(","):
        lo, _, hi = item.partition("-")
        if lo.isdigit():
            count += (int(hi) - int(lo) + 1) if hi.isdigit() else 1
    return count


def gpu_count(tres, gres=""):
    """GPUs in a TRES list ('cpu=64,mem=...,gres/gpu=2'), else in a Gres list ('gpu:a100:2(S:0-1)')."""
    m = re.search(r"(?:^|,)gres/gpu=(\d+)", tres or "")
    if m:
        return int(m.group(1))
    return sum(int(n) for n in re.findall(r"(?:^|,)gpu(?::[^:,(]+)?:(\d+)", gres or ""))


def job_fabrics(job_text):
    """The features of a job's matching-OR constraint ('Features=[a|b|c]'), [] without one.

    Some sites (Palmetto 2) add such a constraint to every job, one feature
    per interconnect, so that all nodes of a job share one fabric.
    """
    m = re.search(r"\bFeatures=\[([^\]]*)\]", job_text or "")
    return [f for f in m.group(1).split("|") if f] if m else []


def node_offer(fields, partition, cpus_per_task, fabric=None):
    """dict(name, kind, slots, threads, free_mb (None when unknown)) a node offers the pool, or None.

    kind "whole": an idle node without GPUs, all its physical cores. kind
    "spare": the idle cores of a partly used node whose GPUs, if any, are all
    in use, less the cores the site keeps for GPU jobs
    (RestrictedCoresPerGPU). The node must be in the job's partition, in
    state IDLE or MIXED without flags, and carry `fabric` among its active
    features when one is given.
    """
    if partition and partition not in fields.get("Partitions", "").split(","):
        return None
    state = fields.get("State", "")
    if state not in OFFERED_STATES:
        return None
    if fabric and fabric not in fields.get("ActiveFeatures", "").split(","):
        return None
    threads = max(1, _int(fields.get("ThreadsPerCore"), 1))
    cpus = _int(fields.get("CPUEfctv")) or _int(fields.get("CPUTot"))
    alloc = _int(fields.get("CPUAlloc"))
    gpus = gpu_count(fields.get("CfgTRES"), fields.get("Gres"))
    used_gpus = gpu_count(fields.get("AllocTRES"), fields.get("GresUsed"))
    free_mb = _int(fields.get("RealMemory")) - _int(fields.get("AllocMem"))
    per_task = max(1, cpus_per_task)
    if state == "IDLE" and alloc == 0:
        if gpus:
            return None           # an idle GPU node stays free for GPU jobs
        cores = _int(fields.get("Sockets")) * _int(fields.get("CoresPerSocket"))
        cores = min(cores, cpus // threads) if cores else cpus // threads
        slots = cores // per_task
        kind = "whole"
    else:
        if gpus and used_gpus < gpus:
            return None           # a free GPU keeps its node's cores for a job that would use it
        restricted = re.match(r"(\d+)\(([^)]*)\)", fields.get("RestrictedCoresPerGPU", ""))
        held_back = cpu_list_count(restricted.group(2)) if restricted else 0
        slots = max(0, cpus - alloc - held_back) // threads // per_task
        kind = "spare"
    if slots <= 0:
        return None
    return dict(name=fields["NodeName"], kind=kind, slots=slots, threads=threads,
                free_mb=free_mb if _int(fields.get("RealMemory")) > 0 else None)


def base_mem_per_cpu(env):
    """The base job's memory per CPU in MB (SLURM_MEM_PER_CPU, else SLURM_MEM_PER_NODE over its CPUs); None."""
    per_cpu = _int(env.get("SLURM_MEM_PER_CPU"))
    if per_cpu > 0:
        return per_cpu
    per_node = _int(env.get("SLURM_MEM_PER_NODE"))
    cpus = _int(env.get("SLURM_CPUS_ON_NODE"))
    if not cpus:
        counts = allocation.expand_slurm_counts(env.get("SLURM_JOB_CPUS_PER_NODE")) if \
            env.get("SLURM_JOB_CPUS_PER_NODE") else []
        cpus = counts[0] if counts else 0
    return per_node // cpus if per_node > 0 and cpus > 0 else None


def mpi_prefix(path=None):
    """The installation prefix of the mpirun in use, when its remote daemon lives there; else None.

    Open MPI 4 starts <prefix>/bin/orted on remote nodes, Open MPI 5 (PRRTE)
    <prefix>/bin/prted. An Open MPI 5 built against an external PRRTE has no
    prted under its own prefix; --prefix would then break the remote start,
    so none is given.
    """
    found = path or shutil.which("mpirun")
    if not found:
        return None
    prefix = os.path.dirname(os.path.dirname(os.path.realpath(found)))
    if any(os.path.exists(os.path.join(prefix, "bin", daemon)) for daemon in ("orted", "prted")):
        return prefix
    return None


def hostfile_lines(hosts, flavor):
    if flavor == "openmpi":
        return [f"{h} slots={n}" for h, n in hosts]
    return [f"{h}:{n}" for h, n in hosts]


class SlurmPool:
    def __init__(self, env=None, runner=run_cmd, clock=time.time, sleep=time.sleep, say=print, run_dir=None):
        """run_dir: a directory every node sees, where satellites announce their start (the run directory);
        without one the pool learns of a start from one squeue at the end of the grace period."""
        self.env = dict(os.environ if env is None else env)
        self.run_dir = os.path.abspath(str(run_dir)) if run_dir else None
        self.runner, self.clock, self.sleep, self.say = runner, clock, sleep, say
        self.job = self.env.get("SLURM_JOB_ID")
        self.partition = self.env.get("SLURM_JOB_PARTITION")
        self.account = self.env.get("SLURM_JOB_ACCOUNT")
        self.cpus_per_task = int(self.env.get("SLURM_CPUS_PER_TASK") or 1)
        self.mem_per_cpu = base_mem_per_cpu(self.env)     # MB a spare-core satellite asks for per CPU
        per_node = allocation.slurm_slots(self.env) if self.job else []
        names = expand_hostlist(self.env.get("SLURM_JOB_NODELIST"), runner) if self.job else []
        self.base = list(zip(names, per_node)) if len(names) == len(per_node) else []
        self.active = bool(self.job and self.base and runner(["sinfo", "--version"]))
        self.satellites = []      # dict(job, kind, hosts=[(host, slots)])
        self.blacklisted = set()  # hosts a failed segment named; never offered again
        self.ssh_checked = False
        self._scan = (None, ([], []))
        self.backoff_until = 0.0
        self.last_acquire = None  # when the last acquisition began (its sbatch)
        self.job_end = None       # the manager's allocation.JobEnd, for the satellites' time limit
        self.flavor = mpi_flavor(runner) if self.active else None
        self.grace_s = scheduler_grace_s(runner(["scontrol", "show", "config"])) if self.active else GRACE_S
        # the base job's fabric: the feature of its matching-OR constraint its first node carries,
        # read from the first node scan; satellites keep to it (None: no such constraint)
        self.fabrics = job_fabrics(runner(["scontrol", "show", "job", self.job])) if self.active else []
        self.fabric = None

    # -- slots -------------------------------------------------------------------

    def held_slots(self):
        return sum(n for _, n in self.base) + sum(n for s in self.satellites for _, n in s["hosts"])

    def mine(self):
        """Hosts the pool never offers: the base job's, those its satellites hold, blacklisted ones."""
        return {h for h, _ in self.base} | set(self.satellite_hosts()) | self.blacklisted

    def scan(self):
        """(whole, spare): the offers (node_offer) of the job's partition, most slots first.

        One `scontrol -o show node`, repeated at most every IDLE_CACHE_S; the
        hosts the pool holds or never offers are filtered out on every read,
        so an acquisition or a blacklisting needs no new scan. A spare-core
        offer is capped by the node's free memory at the base job's memory
        per CPU.
        """
        if not self.active or self.clock() < self.backoff_until:
            return [], []
        stamp, offers = self._scan
        if stamp is None or self.clock() - stamp >= IDLE_CACHE_S:
            nodes = parse_nodes(self.runner(["scontrol", "-o", "show", "node"]))
            if self.fabrics and self.fabric is None:
                first = next((n for n in nodes if n["NodeName"] == self.base[0][0]), {})
                active = first.get("ActiveFeatures", "").split(",")
                self.fabric = next((f for f in self.fabrics if f in active), None)
                if self.fabric:
                    self.say(f"elastic: satellites keep to the base job's fabric, feature {self.fabric}")
            seen, whole, spare = set(), [], []
            for fields in nodes:
                offer = node_offer(fields, self.partition, self.cpus_per_task, self.fabric)
                if not offer or offer["name"] in seen:
                    continue
                seen.add(offer["name"])
                if offer["kind"] == "spare" and self.mem_per_cpu and offer["free_mb"] is not None:
                    offer["slots"] = min(offer["slots"], offer["free_mb"] // (self.mem_per_cpu * self.cpus_per_task))
                    if offer["slots"] <= 0:
                        continue
                (whole if offer["kind"] == "whole" else spare).append(offer)
            offers = (sorted(whole, key=lambda o: -o["slots"]), sorted(spare, key=lambda o: -o["slots"]))
            stamp = self.clock()
            self._scan = (stamp, offers)
        mine = self.mine()
        return [o for o in offers[0] if o["name"] not in mine], [o for o in offers[1] if o["name"] not in mine]

    def idle_nodes(self):
        """[(node, slots)] of whole idle nodes without GPUs in the job's partition (scan)."""
        return [(o["name"], o["slots"]) for o in self.scan()[0]]

    def spare_nodes(self):
        """[(node, slots)] of spare cores on partly used nodes without a free GPU (scan)."""
        return [(o["name"], o["slots"]) for o in self.scan()[1]]

    def reachable_slots(self):
        """Slots held plus all offered (whole idle nodes and spare cores), which one acquisition can take."""
        whole, spare = self.scan()
        return self.held_slots() + sum(o["slots"] for o in whole) + sum(o["slots"] for o in spare)

    def acquisition_bound_s(self):
        """acquisition_bound_s for this pool: its grace period, and the ssh check until a first satellite passed it."""
        return acquisition_bound_s(self.ssh_checked, self.grace_s)

    # -- growing -------------------------------------------------------------------

    def remaining_time(self):
        """The satellites' --time: the parent's time left, from the manager's job end, else one squeue."""
        end = self.job_end.end() if self.job_end is not None else None
        if end is not None:
            return str(max(1, int((end - time.time()) // 60)))     # whole minutes, never past the parent
        out = self.runner(["squeue", "-h", "-j", self.job, "-o", "%L"]).strip()
        return None if not out or out.upper() in ("UNLIMITED", "NOT_SET", "INVALID") else out

    def start_file(self, job):
        """Where satellite `job` writes its node list once it runs; None without a run directory."""
        return os.path.join(self.run_dir, f"satellite.{job}.nodes") if self.run_dir else None

    def satellite_script(self):
        # Announce the nodes, tasks and CPUs per node (start_file, written whole by a rename), then
        # hold them while the parent job exists: squeue once per SLURM_POLL_S, letting go only after
        # HOLD_MISSES empty answers in a row, so a scheduler timeout does not end the satellite.
        hold = (f"n=0; while [ $n -lt {HOLD_MISSES} ]; do "
                f"if squeue -h -j {self.job} -o %T 2>/dev/null | grep -q .; then n=0; else n=$((n+1)); fi; "
                f"sleep {SLURM_POLL_S:.0f}; done")
        if not self.run_dir:
            return hold
        prefix = shlex.quote(os.path.join(self.run_dir, "satellite."))
        return (f'f={prefix}"$SLURM_JOB_ID"; '
                f'echo "$SLURM_JOB_NODELIST $SLURM_TASKS_PER_NODE $SLURM_JOB_CPUS_PER_NODE" > "$f.tmp" '
                f'&& mv "$f.tmp" "$f.nodes"; ' + hold)

    def wait_for_starts(self, jobs, started):
        """{job: (state, nodes, tasks per node or '', CPUs per node or '', pending reason)} by the end of the grace period.

        The start files, polled once a second, else one squeue for the jobs
        without one, which gives no tasks per node.
        """
        found = {}
        while self.run_dir and len(found) < len(jobs) and self.clock() - started < self.grace_s:
            for job in jobs:
                if job in found:
                    continue
                try:
                    with open(self.start_file(job)) as f:
                        text = f.read().split()
                except OSError:
                    text = []
                if text:
                    found[job] = ("RUNNING", text[0], text[1] if len(text) > 1 else "",
                                  text[2] if len(text) > 2 else "", "")
            if len(found) < len(jobs):
                self.sleep(1.0)
        missing = [job for job in jobs if job not in found]
        if missing:
            left = self.grace_s - (self.clock() - started)
            if left > 0:
                self.sleep(left)
            out = self.runner(["squeue", "-h", "-j", ",".join(missing), "-o", "%i %T %N %r"])
            seen = {}
            for line in out.splitlines():
                parts = line.split()
                if parts:
                    seen[parts[0]] = (parts + ["", "", ""])[1:4]
            for job in missing:
                state, nodes, reason = seen.get(job, ("", "", ""))
                found[job] = (state, nodes if state == "RUNNING" else "", "", "", reason)
        return found

    def cancel(self, job):
        """scancel a satellite and drop its start file."""
        self.runner(["scancel", job])
        path = self.start_file(job)
        if path:
            try:
                os.remove(path)
            except OSError:
                pass

    def plan(self, slots):
        """[(kind, sbatch options, offers, slots asked)] covering `slots` slots: at most one of each kind.

        Whole idle nodes first, those with the most slots first, every slot
        of each; the rest from spare cores, from the nodes with the most of
        them, only the slots still needed. Every satellite names its nodes, so
        Slurm cannot put it on a node the scan did not offer (an idle GPU
        node, another fabric).
        """
        whole, spare = self.scan()
        plans, need = [], slots
        if whole:
            chosen, total = [], 0
            for offer in whole:
                if total >= need:
                    break
                chosen.append(offer)
                total += offer["slots"]
            # every slot and all memory of each node: no other job can use its cores
            # (no --exclusive, which sites may refuse)
            opts = [f"--nodes={len(chosen)}", "--nodelist=" + ",".join(o["name"] for o in chosen),
                    f"--ntasks={total}", "--mem=0"]
            if any(o["threads"] > 1 for o in chosen):
                opts.append("--hint=nomultithread")
            plans.append(("whole", opts, chosen, total))
            need -= total
        if need > 0 and spare:
            chosen, total = [], 0
            for offer in spare:
                chosen.append(offer)
                total += offer["slots"]
                if total >= need:
                    break
            tasks = min(total, need)
            opts = [f"--nodes={len(chosen)}", "--nodelist=" + ",".join(o["name"] for o in chosen), f"--ntasks={tasks}"]
            if self.mem_per_cpu:
                opts.append(f"--mem-per-cpu={self.mem_per_cpu}")
            if any(o["threads"] > 1 for o in chosen):
                opts.append("--hint=nomultithread")
            plans.append(("spare", opts, chosen, tasks))
        return plans

    def planned_hosts(self, slots):
        """Hosts an acquisition of `slots` slots would add now (plan over the cached scan)."""
        return sum(len(chosen) for _, _, chosen, _ in self.plan(slots))

    def hosts_of(self, chosen, nodes, tasks, cpus):
        """[(host, slots)] of a started satellite from its announcement; None when they cannot be read."""
        names = expand_hostlist(nodes, self.runner)
        threads = {o["name"]: o["threads"] for o in chosen}
        try:
            task_counts = allocation.expand_slurm_counts(tasks)
            cpu_counts = allocation.expand_slurm_counts(cpus)
        except ValueError:
            return None
        if any(threads.get(h, 1) > 1 for h in names):
            # with SMT Slurm lays the tasks out over threads; the slots are the cores allocated
            if len(cpu_counts) != len(names):
                return None
            return [(h, c // threads.get(h, 1) // self.cpus_per_task) for h, c in zip(names, cpu_counts)]
        if len(task_counts) == len(names):
            return list(zip(names, task_counts))
        return None

    def acquire(self, slots):
        """Try to add at least `slots` slots now, whole idle nodes first, then spare cores; returns the slots gained."""
        if not self.active or slots <= 0:
            return 0
        if self.last_acquire is not None and self.clock() - self.last_acquire < SLURM_POLL_S:
            self.say(f"grow: the last acquisition began {self.clock() - self.last_acquire:.0f} s ago; "
                     f"the next waits until {SLURM_POLL_S:.0f} s have passed (scheduler calls at most once a minute)")
            return 0
        stamp = self._scan[0]
        if stamp is not None and self.clock() - stamp > self.grace_s:
            self._scan = (None, self._scan[1])     # offers older than a start may take are stale: scan again
        plans = self.plan(slots)
        if not plans:
            return 0
        common = [f"--cpus-per-task={self.cpus_per_task}", "--output=/dev/null", "--no-requeue"]
        if self.partition:
            common.append(f"--partition={self.partition}")
        if self.account:
            common.append(f"--account={self.account}")
        if self.fabric:
            common.append(f"--constraint={self.fabric}")
        left = self.remaining_time()
        if left:
            common.append(f"--time={left}")
        started = self.clock()
        self.last_acquire = started
        submitted = []
        for kind, opts, chosen, asked in plans:
            args = (["sbatch", "--parsable", f"--job-name=mscouple-{self.job}"] + opts + common
                    + ["--wrap=" + self.satellite_script()])
            job = self.runner(args).strip().split(";")[0]
            text = f"{asked} slots of {kind} {'idle nodes' if kind == 'whole' else 'spare cores'} on " + \
                ",".join(o["name"] for o in chosen)
            if job:
                submitted.append((job, kind, chosen, text))
            else:
                self.say(f"grow: sbatch refused the satellite for {text}")
        if not submitted:
            self.backoff_until = self.clock() + BACKOFF_S
            return 0
        states = self.wait_for_starts([job for job, _, _, _ in submitted], started)
        gained, failed = 0, False
        for job, kind, chosen, text in submitted:
            state, nodes, tasks, cpus, reason = states[job]
            hosts = self.hosts_of(chosen, nodes, tasks, cpus) if state == "RUNNING" and nodes else None
            if state == "RUNNING" and nodes and hosts is None and kind == "whole" and cpus == "" and tasks == "":
                # seen by squeue, not by its file: a whole-node satellite holds every slot it asked for
                hosts = [(o["name"], o["slots"]) for o in chosen] if \
                    sorted(expand_hostlist(nodes, self.runner)) == sorted(o["name"] for o in chosen) else None
            if not hosts:
                self.cancel(job)
                failed = True
                why = (f"{state or 'unknown'}{', ' + reason if reason else ''}" if state != "RUNNING"
                       else "running, but its tasks per node were not announced")
                self.say(f"grow: satellite {job} for {text} did not start within {self.grace_s:.0f} s ({why}); "
                         f"cancelled")
                continue
            if not self.ssh_checked:
                host = hosts[0][0]
                if not self.runner(["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={SSH_TIMEOUT_S}",
                                    host, "echo", "ok"], timeout=SSH_TIMEOUT_S + 5).strip():
                    for other, _, _, _ in submitted:
                        self.cancel(other)
                    self.satellites = [s for s in self.satellites if s["job"] not in {j for j, _, _, _ in submitted}]
                    self.active = False
                    self.say(f"grow: cannot ssh to {host} in satellite {job}; mpirun could not start ranks "
                             f"there, so growth beyond this job is disabled (the cluster needs ssh into "
                             f"nodes of one's own jobs, e.g. pam_slurm_adopt)")
                    return 0
                self.ssh_checked = True
            self.satellites.append(dict(job=job, kind=kind, hosts=hosts))
            gained += sum(n for _, n in hosts)
            what = "whole idle nodes" if kind == "whole" else "spare cores of partly used nodes"
            self.say(f"grow: satellite {job} running on {nodes} (+{sum(n for _, n in hosts)} slots, {what}: "
                     f"{', '.join(f'{h} {n}' for h, n in hosts)}) after {self.clock() - started:.1f} s")
        if failed and not gained:
            self.backoff_until = self.clock() + BACKOFF_S
        return gained

    # -- shrinking -----------------------------------------------------------------

    def release(self, keep):
        """Cancel satellites, newest first, while the slots held stay >= keep."""
        freed = 0
        while self.satellites:
            last = self.satellites[-1]
            size = sum(n for _, n in last["hosts"])
            if self.held_slots() - size < keep:
                break
            self.cancel(last["job"])
            self.satellites.pop()
            freed += size
            self.say(f"shrink: cancelled satellite {last['job']}, {size} slots returned to the cluster")
        return freed

    def satellite_hosts(self):
        """Hosts of the satellites held now, in hostfile order."""
        return [h for s in self.satellites for h, _ in s["hosts"]]

    def blacklist(self, host):
        """Stop using a host a failed segment named; returns the slots given up.

        The satellite holding the host is cancelled, with every host it holds,
        and the host is never offered again. A host of the base job stays (0
        slots): the run cannot leave its own allocation.
        """
        self.blacklisted.add(host)
        for s in self.satellites:
            if host in (h for h, _ in s["hosts"]):
                self.cancel(s["job"])
                self.satellites.remove(s)
                size = sum(n for _, n in s["hosts"])
                self.say(f"blacklist: {host} failed; cancelled satellite {s['job']} "
                         f"({size} slots on {', '.join(h for h, _ in s['hosts'])})")
                return size
        return 0

    def close(self):
        for s in self.satellites:
            self.cancel(s["job"])
        self.satellites = []

    # -- launching -----------------------------------------------------------------

    def launch_hosts(self, reserve=0):
        """[(host, slots)] in the order a segment's placement fills them: base nodes, then satellites.

        reserve (0 or 1) is taken off the first node, the manager's core.
        """
        hosts = list(self.base) + [h for s in self.satellites for h in s["hosts"]]
        if hosts and reserve:
            hosts[0] = (hosts[0][0], max(1, hosts[0][1] - reserve))
        return hosts

    def launch(self, run_dir, segment, reserve=0):
        """(extra mpirun options, environment) for a segment; ([], None) on the base job alone."""
        if not self.satellites:
            return [], None
        path = os.path.join(str(run_dir), f"hosts.seg{segment:02d}")
        hosts = self.launch_hosts(reserve)
        with open(path, "w") as f:
            f.write("\n".join(hostfile_lines(hosts, self.flavor)) + "\n")
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("SLURM_", "SLURMD_", "PMI_", "PMIX_", "OMPI_MCA_plm", "OMPI_MCA_ras"))}
        if self.flavor == "openmpi":
            opts = ["--hostfile", path]
            prefix = mpi_prefix()
            if prefix:
                opts += ["--prefix", prefix]      # remote daemons from the same installation, no modules needed
            # every remote daemon started from this node (Open MPI 4: plm_rsh, 5: PRRTE's plm_ssh)
            env["OMPI_MCA_plm_rsh_no_tree_spawn"] = "1"
            env["PRTE_MCA_plm_ssh_no_tree_spawn"] = "1"
            for var in ("PATH", "LD_LIBRARY_PATH", "PYTHONPATH", "OMP_NUM_THREADS", "CUDA_VISIBLE_DEVICES"):
                if var in env:
                    opts += ["-x", var]
        else:
            opts = ["-f", path, "-launcher", "ssh"]
        return opts, env


def pool(say=print, env=None, run_dir=None):
    """A SlurmPool when the run is inside a SLURM job with the scheduler tools; else None."""
    env = os.environ if env is None else env
    if not env.get("SLURM_JOB_ID"):
        return None
    p = SlurmPool(env=env, say=say, run_dir=run_dir)
    return p if p.active else None
