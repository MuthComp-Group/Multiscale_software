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
(`Features=[a|b|...]`, Palmetto 2's interconnects), only nodes carrying every
one of those features the base nodes carry are offered, so one MPI job never
spans two fabrics and keeps the best one its base node has (a Palmetto 2 A100
node carries both interconnect_hdr and interconnect_25ge: a satellite must
have HDR InfiniBand too, not only the Ethernet). A satellite passes no
--constraint: it names its nodes, and a site may refuse a constraint naming
several interconnects (Palmetto 2: "Multiple interconnect types are not
allowed") and add its own matching-OR, which the named nodes satisfy. Slots
are physical cores (cores per
socket x sockets, or the effective CPUs over the threads per core) divided by
the job's CPUs per task.

One acquisition covers the slots asked with at most two extra jobs
("satellites"), each naming its nodes, so Slurm cannot place it on a node the
scan did not offer: whole idle nodes first, by best fit (the smallest node
that covers the slots still needed, the largest while none does), every
slot of each (no other job can start on a node whose cores are all
taken; sites refuse --exclusive, and Palmetto 2 refuses --mem=0); the rest
from spare cores, the slots still needed from the nodes with the most of them.
Both kinds ask for the base job's memory per CPU, and a node offers no more
slots than its free memory holds at that rate (less the memory the site keeps
for the system, MemSpecLimit). Satellites are not requeued. They may only
start promptly: one not running within the grace period is cancelled, the
pending reason and the start Slurm expected for it (squeue %S) are logged,
and the run continues at the slots it holds. Its
nodes are not offered again (the best fit would ask for the same nodes
after every backoff); one held back by a limit of the user, account or
QOS (a pending reason such as QOSMaxCpuPerUserLimit) ends growth for the
run, since the slots the run holds count against it. In a
busy partition a low-priority job starts in a backfill cycle, which begins
bf_interval seconds after the previous one ended and may run bf_max_time
seconds (default bf_interval); a job submitted while one runs waits for the
next. The grace period is therefore GRACE_S plus bf_max_time plus
bf_interval of the site (`scontrol show config`). A developer's fixed
schedule, whose boundary cannot use the slots before its stop anyway, lets a
satellite take until shortly before that stop (acquire's wait_s). A
satellite announces its start by writing its node list and tasks and CPUs per
node to a file in the run directory, so the manager waits on the shared
filesystem rather than on the scheduler; it lists the directory before each
look, which makes a network filesystem revalidate a cached lookup of the
missing name. When no file has appeared by the end of the wait, one squeue
decides; a running satellite's CPUs per node then come from `scontrol show
job -d` (a whole-node satellite holds every slot it asked for), and one
whose allocation cannot be read is cancelled. The manager times each
acquisition; until one has granted slots it takes acquisition_bound_s() (the
grace period plus the first satellite's ssh check) as the time a boundary
onto new resources waits for them. A running satellite only holds its slots:
its batch script asks squeue about the parent job once a minute and lets go
after HOLD_MISSES empty answers in a row, so a scheduler timeout does not end
it, while a crashed manager cannot leave it behind. Its time limit is the
parent's time left (the manager's job end), with a floor (--time-min) of the
time the run can use it, which the manager passes: the run's time left at
the count held. An idle node Slurm keeps for a higher-priority job takes a
lower-priority one only by backfill and only if it ends before that job
starts; in E3 (2026-10-17) two whole idle nodes stayed pending (Priority)
for the satellites' 160 min, when the run needed about 40 more. The floor
lets the backfill scheduler cut the limit to fit. A satellite announces its
own end (SLURM_JOB_END_TIME) in its start file, else the floor after sbatch
stands for it; the manager leaves one that ends before the run at a
boundary of its own (drop). The next segment's mpirun places
ranks on the satellites from a hostfile that lists the base nodes first, so
the accelerator peer keeps the first slot of the first node. When the
controller releases ranks, satellites that are no longer needed are cancelled
at the boundary and their resources return to the cluster.

Repeated scheduler queries are at least SLURM_POLL_S apart, as sites ask of
Slurm commands in a loop (Palmetto 2: 60 s): the node scan is cached that
long, acquisitions start no sooner after the previous one, and each
satellite checks its parent job once per SLURM_POLL_S.

A launch that spans the base job and satellites cannot use the job's own
srun-based startup, which only reaches the base job's nodes, so the SLURM
variables are removed from mpirun's environment and it starts remote ranks
over ssh. That needs ssh into nodes of one's own jobs, which clusters with
pam_slurm_adopt allow. The first satellite is checked with a non-interactive
ssh before use, which also reports the session's locked-memory limit (it
decides whether MPI may register memory with InfiniBand); if the check fails,
ssh's message is logged, the satellite is cancelled and growth is disabled
for the run (the manager also disables it when launches over satellites
fail before their first coupled window: Manager.retry_segment). Open MPI is given the prefix of the mpirun in use when its remote
daemon lives there, so the remote daemons start from the same installation
without the job's modules, and starts every remote daemon from the first node
(no tree spawn). An MPI whose mpirun cannot start daemons over ssh
(Palmetto 2's openmpi/4.1.6 has only its isolated and slurm launchers)
cannot launch over satellites. The site's PMIx settings (PMIX_MCA_*) stay in mpirun's
environment; when the environment already lists the variables Open MPI
forwards (OMPI_MCA_mca_base_env_list, which Open MPI refuses to combine with
-x), the forwarded ones are added to that list instead.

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

import math
import os
import re
import shlex
import shutil
import subprocess
import time

from . import allocation

GRACE_S = 20.0            # the main scheduler's chance to start a satellite (the site's backfill timing is added)
BF_INTERVAL_S = 30.0      # Slurm's default bf_interval, when the site's SchedulerParameters name none
                          # (bf_max_time defaults to bf_interval)
SLURM_POLL_S = 60.0       # least time between repeated calls of one scheduler query (Palmetto 2: 60 s)
IDLE_CACHE_S = SLURM_POLL_S   # the node scan is not repeated more often than this
BACKOFF_S = 300.0         # after a satellite failed to start, nothing is offered for this long
SSH_TIMEOUT_S = 15
SSH_CHECK_S = SSH_TIMEOUT_S + 5.0   # the longest the first satellite's ssh check takes (connect plus command)
HOLD_MISSES = 3           # a satellite lets go after this many empty answers in a row about its parent (a minute apart)


run_cmd = allocation.run_cmd     # stdout of a scheduler command, '' on any failure


def run_capture(args, timeout=30):
    """(stdout, '') of a command that succeeded, else ('', its message): why sbatch or ssh refused."""
    try:
        # a site banner or an rc file may write bytes that are not UTF-8
        r = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return "", str(e)
    if r.returncode == 0:
        return r.stdout, ""
    return "", " ".join((r.stderr or r.stdout or "").split()) or f"exit status {r.returncode}"


def scheduler_grace_s(config):
    """Seconds a satellite may take to start: GRACE_S plus the time a backfill cycle takes to come round.

    In a busy partition the main scheduler stops at the first pending job it
    cannot start, so a low-priority satellite usually starts in a backfill
    cycle. A cycle begins bf_interval seconds after the previous one ended and
    may run bf_max_time seconds (`scontrol show config`, SchedulerParameters;
    Slurm's defaults 30 s and bf_interval), and a job submitted while one runs
    waits for the next: up to bf_max_time + bf_interval before a cycle
    considers it. Without the backfill scheduler only GRACE_S is allowed.
    """
    text = config or ""
    kind = re.search(r"^SchedulerType\s*=\s*(\S+)", text, re.M)
    if kind and "backfill" not in kind.group(1):
        return GRACE_S
    m = re.search(r"\bbf_interval=(\d+)", text)
    interval = float(m.group(1)) if m else BF_INTERVAL_S
    m = re.search(r"\bbf_max_time=(\d+)", text)
    return GRACE_S + interval + (float(m.group(1)) if m else interval)


def acquisition_bound_s(ssh_checked=False, grace_s=None):
    """Longest a satellite acquisition can block the manager, from the pool's declared limits.

    A satellite not running within the grace period (scheduler_grace_s;
    GRACE_S plus Slurm's default backfill timing, twice bf_interval, when
    unknown) is cancelled, and the first one is also checked with an ssh of
    at most SSH_TIMEOUT_S (+5 s for the command itself). The manager passes
    this bound to the controller as the acquisition time of a boundary onto
    new nodes until an acquisition was measured.
    """
    grace = GRACE_S + 2 * BF_INTERVAL_S if grace_s is None else grace_s
    return grace + (0.0 if ssh_checked else SSH_CHECK_S)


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
    state IDLE or MIXED without flags, and carry every feature of `fabric`
    (a list) among its active features when one is given.
    """
    if partition and partition not in fields.get("Partitions", "").split(","):
        return None
    state = fields.get("State", "")
    if state not in OFFERED_STATES:
        return None
    if fabric and not set(fabric) <= set(fields.get("ActiveFeatures", "").split(",")):
        return None
    threads = max(1, _int(fields.get("ThreadsPerCore"), 1))
    cpus = _int(fields.get("CPUEfctv")) or _int(fields.get("CPUTot"))
    alloc = _int(fields.get("CPUAlloc"))
    gpus = gpu_count(fields.get("CfgTRES"), fields.get("Gres"))
    used_gpus = gpu_count(fields.get("AllocTRES"), fields.get("GresUsed"))
    # what Slurm can still schedule: the memory the site keeps for the system is not
    free_mb = _int(fields.get("RealMemory")) - _int(fields.get("MemSpecLimit")) - _int(fields.get("AllocMem"))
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
    <prefix>/bin/prted (Palmetto 2's openmpi/5.0.1 has its prted there). An
    Open MPI 5 built against an external PRRTE has no prted under its own
    prefix; --prefix would then break the remote start, so none is given.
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
    def __init__(self, env=None, runner=run_cmd, clock=time.time, sleep=time.sleep, say=print, run_dir=None,
                 capture=None):
        """run_dir: a directory every node sees, where satellites announce their start (the run directory);
        without one the pool learns of a start from one squeue at the end of the grace period. capture:
        (stdout, message) of a command, for sbatch and the ssh check (default run_capture; with a test's
        runner, its output and no message)."""
        self.env = dict(os.environ if env is None else env)
        self.run_dir = os.path.abspath(str(run_dir)) if run_dir else None
        self.runner, self.clock, self.sleep, self.say = runner, clock, sleep, say
        # sbatch and ssh through a call that keeps their message, so a refusal is logged with its reason
        self.capture = capture or (run_capture if runner is run_cmd else
                                   lambda args, timeout=30: (runner(args, timeout=timeout), ""))
        self.job = self.env.get("SLURM_JOB_ID")
        self.partition = self.env.get("SLURM_JOB_PARTITION")
        self.account = self.env.get("SLURM_JOB_ACCOUNT")
        self.cpus_per_task = int(self.env.get("SLURM_CPUS_PER_TASK") or 1)
        self.mem_per_cpu = base_mem_per_cpu(self.env)     # MB per CPU every satellite asks for; caps offers
        per_node = allocation.slurm_slots(self.env) if self.job else []
        names = expand_hostlist(self.env.get("SLURM_JOB_NODELIST"), runner) if self.job else []
        self.base = list(zip(names, per_node)) if len(names) == len(per_node) else []
        self.active = bool(self.job and self.base and runner(["sinfo", "--version"]))
        self.satellites = []      # dict(job, kind, hosts=[(host, slots)])
        self.blacklisted = set()  # hosts a failed segment named; never offered again
        self.passed_over = set()  # nodes a satellite did not start on within its wait; never offered again
        self.ssh_checked = False
        self._scan = (None, ([], []))
        self.backoff_until = 0.0
        self.last_acquire = None  # when the last acquisition began (its sbatch)
        self.last_acquisition = {}   # the latest acquisition's wait, start latencies and ssh check (grow record)
        self.job_end = None       # the manager's allocation.JobEnd, for the satellites' time limit
        self.flavor = mpi_flavor(runner) if self.active else None
        self.grace_s = scheduler_grace_s(runner(["scontrol", "show", "config"])) if self.active else GRACE_S
        # the base job's fabrics: the features of its matching-OR constraint all its nodes carry, in the
        # constraint's order, read from the first node scan; satellites must carry every one (None: no
        # such constraint)
        self.fabrics = job_fabrics(runner(["scontrol", "show", "job", self.job])) if self.active else []
        self.fabric = None

    # -- slots -------------------------------------------------------------------

    def held_slots(self):
        return sum(n for _, n in self.base) + sum(n for s in self.satellites for _, n in s["hosts"])

    def mine(self):
        """Hosts the pool never offers: the base job's, its satellites', blacklisted and passed-over ones."""
        return {h for h, _ in self.base} | set(self.satellite_hosts()) | self.blacklisted | self.passed_over

    def scan(self):
        """(whole, spare): the offers (node_offer) of the job's partition, most slots first.

        One `scontrol -o show node`, repeated at most every IDLE_CACHE_S; the
        hosts the pool holds or never offers are filtered out on every read,
        so an acquisition or a blacklisting needs no new scan. An offer is
        capped by the node's free memory at the base job's memory per CPU (a
        slot holds every thread of its core).
        """
        if not self.active or self.clock() < self.backoff_until:
            return [], []
        stamp, offers = self._scan
        if stamp is None or self.clock() - stamp >= IDLE_CACHE_S:
            nodes = parse_nodes(self.runner(["scontrol", "-o", "show", "node"]))
            if self.fabrics and self.fabric is None:
                base = {h for h, _ in self.base}
                carried = [set(n.get("ActiveFeatures", "").split(",")) for n in nodes if n["NodeName"] in base]
                common = set.intersection(*carried) if carried else set()
                self.fabric = [f for f in self.fabrics if f in common] or None
                if self.fabric:
                    self.say(f"elastic: satellites keep to the base job's fabrics, every one of "
                             f"{', '.join(self.fabric)} (the job's interconnect features its nodes carry)")
            seen, whole, spare = set(), [], []
            for fields in nodes:
                offer = node_offer(fields, self.partition, self.cpus_per_task, self.fabric)
                if not offer or offer["name"] in seen:
                    continue
                seen.add(offer["name"])
                if self.mem_per_cpu and offer["free_mb"] is not None:
                    per_slot = self.mem_per_cpu * self.cpus_per_task * offer["threads"]
                    offer["slots"] = min(offer["slots"], offer["free_mb"] // per_slot)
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
                f'echo "$SLURM_JOB_NODELIST $SLURM_TASKS_PER_NODE $SLURM_JOB_CPUS_PER_NODE '
                f'${{SLURM_JOB_END_TIME:-0}}" > "$f.tmp" && mv "$f.tmp" "$f.nodes"; ' + hold)

    def wait_for_starts(self, jobs, started, wait_s=None, stop=None):
        """{job: (state, nodes, tasks per node or '', CPUs per node or '', pending reason, start s or None,
        Slurm's expected start or '', end or None)}.

        Waits until the end of the grace period, or of wait_s when that is
        longer, or until stop() returns True. The start files are polled once
        a second, the run directory listed first (on a network filesystem the
        listing revalidates a cached lookup of a name that did not exist yet);
        one squeue then reports the jobs without one, which gives no tasks per
        node, and for a pending one the start Slurm expects for it (squeue %S,
        'N/A' when it has none). The start time is the seconds from `started`
        to the file, None when squeue reported it; the end is the satellite's
        own time limit as an epoch (its SLURM_JOB_END_TIME, in the file), None
        when unknown.
        """
        limit = max(self.grace_s, wait_s or 0.0)
        stopped = stop or (lambda: False)
        found = {}
        while (self.run_dir and len(found) < len(jobs) and self.clock() - started < limit
               and not stopped()):
            try:
                os.listdir(self.run_dir)
            except OSError:
                pass
            for job in jobs:
                if job in found:
                    continue
                try:
                    with open(self.start_file(job)) as f:
                        text = f.read().split()
                except OSError:
                    text = []
                if text:
                    end = float(text[3]) if len(text) > 3 and text[3].isdigit() and int(text[3]) > 0 else None
                    found[job] = ("RUNNING", text[0], text[1] if len(text) > 1 else "",
                                  text[2] if len(text) > 2 else "", "", self.clock() - started, "", end)
            if len(found) < len(jobs):
                self.sleep(1.0)
        missing = [job for job in jobs if job not in found]
        if missing:
            while not stopped() and self.clock() - started < limit:
                self.sleep(min(1.0, limit - (self.clock() - started)))
            # '|' between the fields: a pending job's node list is empty, and a reason may hold spaces
            out = self.runner(["squeue", "-h", "-j", ",".join(missing), "-o", "%i|%T|%N|%r|%S"])
            seen = {}
            for line in out.splitlines():
                parts = [part.strip() for part in line.split("|", 4)]
                if parts[0]:
                    seen[parts[0]] = tuple((parts + ["", "", "", ""])[1:5])
            for job in missing:
                state, nodes, reason, expected = seen.get(job, ("", "", "", ""))
                found[job] = (state, nodes if state == "RUNNING" else "", "", "", reason, None,
                              expected if state == "PENDING" else "", None)
        return found

    def allocated_hosts(self, job, chosen):
        """[(host, slots)] of a running satellite from the CPUs Slurm allocated on each node; None if unread.

        `scontrol show job -d` lists them per group of nodes with the same
        allocation ('Nodes=c[01-02] CPU_IDs=0-31 Mem=...'); a node's slots are
        its CPUs over its threads per core and the CPUs per task.
        """
        text = self.runner(["scontrol", "show", "job", "-d", job])
        threads = {o["name"]: o["threads"] for o in chosen}
        hosts = []
        for nodes, cpus in re.findall(r"(?<![\w-])Nodes=(\S+)\s+CPU_IDs=(\S+)", text):
            count = cpu_list_count(cpus)
            for host in expand_hostlist(nodes, self.runner):
                slots = count // threads.get(host, 1) // self.cpus_per_task
                if slots > 0:
                    hosts.append((host, slots))
        return hosts or None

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

        Whole idle nodes first, by best fit, every slot of each: while no
        single node covers the slots still needed, the largest is taken, and
        then the smallest that covers the rest (in the scan's order among
        equal sizes), so the run holds no more of a node than it needs and
        grows into further nodes when it needs them (owner, 2026-10-15: E1's
        idle list would otherwise have given a 192-core node for 64 ranks).
        The rest from spare cores, from the nodes with the most of them, only
        the slots still needed. Every satellite names its nodes, so Slurm
        cannot put it on a node the scan did not offer (an idle GPU node,
        another fabric).
        """
        whole, spare = self.scan()
        plans, need = [], slots
        if whole:
            chosen, total, rest = [], 0, list(whole)     # most slots first, the scan's order among equals
            while total < need and rest:
                covering = [o for o in rest if o["slots"] >= need - total]
                offer = min(covering, key=lambda o: o["slots"]) if covering else rest[0]
                chosen.append(offer)
                rest.remove(offer)
                total += offer["slots"]
            # every slot of each node: no other job can start on its cores (sites refuse --exclusive,
            # Palmetto 2 refuses --mem=0); memory at the base job's rate per CPU, as for spare cores
            opts = [f"--nodes={len(chosen)}", "--nodelist=" + ",".join(o["name"] for o in chosen),
                    f"--ntasks={total}"]
            if self.mem_per_cpu:
                opts.append(f"--mem-per-cpu={self.mem_per_cpu}")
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

    def time_floor(self, need_s, left):
        """--time-min in whole minutes for a satellite the run needs need_s seconds of, else None.

        The time limit asked stays the parent's time left; the floor lets the
        backfill scheduler start the satellite with a shorter one, down to
        need_s, on nodes it holds for a higher-priority job that starts
        sooner. Only when the time left is known in minutes (the manager's
        job end) and the floor lies below it.
        """
        if need_s is None or not left or not str(left).isdigit():
            return None
        floor = max(1, int(math.ceil(need_s / 60.0)))
        return floor if floor < int(left) else None

    def acquire(self, slots, wait_s=None, stop=None, need_s=None):
        """Try to add at least `slots` slots now, whole idle nodes first, then spare cores; returns the slots gained.

        A satellite may take the grace period to start, or wait_s when that is
        longer (a scheduled count's time until its boundary); stop() returning
        True ends the wait early (the segment's mpirun exited), after which
        one squeue still decides. need_s: the seconds of the satellite the run
        needs at most (time_floor). last_acquisition then holds the wait
        allowed, the time limit and floor asked, each satellite's start in
        seconds after sbatch, a pending one's reason and expected start, and
        the ssh check's time and the remote locked-memory limit, or its error.
        """
        self.last_acquisition = {}
        if not self.active or slots <= 0:
            return 0
        if self.last_acquire is not None and self.clock() - self.last_acquire < SLURM_POLL_S:
            self.say(f"grow: the last acquisition began {self.clock() - self.last_acquire:.0f} s ago; "
                     f"the next waits until {SLURM_POLL_S:.0f} s have passed (scheduler calls at most once a minute)")
            return 0
        plans = self.plan(slots)
        if not plans:
            if self.clock() < self.backoff_until:
                self.say(f"grow: no acquisition for {slots} slots: backing off {self.backoff_until - self.clock():.0f} s "
                         f"more after a satellite that did not start")
            else:
                self.say(f"grow: no offer for {slots} slots now: no whole idle node and no spare cores in partition "
                         f"{self.partition}" + (f" carrying {' and '.join(self.fabric)}" if self.fabric else "")
                         + " (node scan at most a minute old)")
            return 0
        limit = max(self.grace_s, wait_s or 0.0)
        self.last_acquisition = dict(wait_s=round(limit, 1), starts={})
        common = [f"--cpus-per-task={self.cpus_per_task}", "--output=/dev/null", "--no-requeue"]
        if self.partition:
            common.append(f"--partition={self.partition}")
        if self.account:
            common.append(f"--account={self.account}")
        left = self.remaining_time()
        floor = self.time_floor(need_s, left)
        if left:
            common.append(f"--time={left}")
            self.last_acquisition["time_limit"] = left
        if floor:
            common.append(f"--time-min={floor}")
            self.last_acquisition["time_min"] = floor
        limits = f"--time={left}" + (f" --time-min={floor}" if floor else "") if left else "no --time"
        started = self.clock()
        self.last_acquire = started
        submitted = []
        for kind, opts, chosen, asked in plans:
            args = (["sbatch", "--parsable", f"--job-name=mscouple-{self.job}"] + opts + common
                    + ["--wrap=" + self.satellite_script()])
            out, why = self.capture(args)
            job = out.strip().split(";")[0]
            text = f"{asked} slots of {kind} {'idle nodes' if kind == 'whole' else 'spare cores'} on " + \
                ",".join(o["name"] for o in chosen)
            if job:
                submitted.append((job, kind, chosen, text))
            else:
                self.say(f"grow: sbatch refused the satellite for {text}: {why or 'no job id returned'} "
                         f"(options {' '.join(opts + common)})")
        if not submitted:
            self.backoff_until = self.clock() + BACKOFF_S
            return 0
        states = self.wait_for_starts([job for job, _, _, _ in submitted], started, wait_s, stop)
        gained, failed = 0, False
        for job, kind, chosen, text in submitted:
            state, nodes, tasks, cpus, reason, start_s, expected, end = states[job]
            hosts = self.hosts_of(chosen, nodes, tasks, cpus) if state == "RUNNING" and nodes else None
            if state == "RUNNING" and nodes and hosts is None and kind == "whole" and cpus == "" and tasks == "":
                # seen by squeue, not by its file: a whole-node satellite holds every slot it asked for
                hosts = [(o["name"], o["slots"]) for o in chosen] if \
                    sorted(expand_hostlist(nodes, self.runner)) == sorted(o["name"] for o in chosen) else None
            if state == "RUNNING" and nodes and hosts is None:
                # running, its start file not seen in time: the CPUs Slurm allocated on each node
                hosts = self.allocated_hosts(job, chosen)
            if not hosts:
                self.cancel(job)
                failed = True
                why = (f"{state or 'unknown'}{', ' + reason if reason else ''}" if state != "RUNNING"
                       else "running, but neither its start file nor scontrol gave its CPUs per node")
                if state == "PENDING":
                    # when Slurm planned to start it, against the time limit asked: a start
                    # after the run's end, or none, means the nodes are promised elsewhere
                    why += f"; Slurm's expected start {expected or 'unknown'}, asked {limits}"
                    self.last_acquisition.setdefault("pending", {})[job] = dict(
                        nodes=[o["name"] for o in chosen], reason=reason, expected_start=expected)
                if state == "PENDING" and re.search(r"Limit\b", reason or ""):
                    # a limit of the user, account or QOS, which the slots held count against:
                    # no later acquisition can start either
                    self.active = False
                    self.say(f"grow: satellite {job} for {text} did not start within {limit:.0f} s ({why}); "
                             f"cancelled; a limit, which the slots held count against, so growth stops here")
                    continue
                if state != "RUNNING":
                    # the scheduler did not start a job on these nodes in time (a reservation, a
                    # job planned there): the next plan takes other offers
                    self.passed_over |= {o["name"] for o in chosen}
                self.say(f"grow: satellite {job} for {text} did not start within {limit:.0f} s ({why}); "
                         f"cancelled" + ("; its nodes are not offered again" if state != "RUNNING" else ""))
                continue
            self.last_acquisition["starts"][job] = None if start_s is None else round(start_s, 1)
            if not self.ssh_checked:
                host = hosts[0][0]
                t_ssh = self.clock()
                # The remote shell runs sh, which prints the session's locked-memory limit last
                # (an rc file may print before it). LogLevel=INFO keeps what PAM sends before it
                # closes the connection (pam_slurm_adopt's denial), even over a user's quieter
                # ssh_config; stderr is read only on failure.
                out, why = self.capture(["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={SSH_TIMEOUT_S}",
                                         "-o", "LogLevel=INFO", host, "sh", "-c",
                                         shlex.quote("echo ok $(ulimit -l)")], timeout=SSH_CHECK_S)
                ssh_s = self.clock() - t_ssh
                words = (out.strip().splitlines() or [""])[-1].split()
                self.last_acquisition["ssh_s"] = round(ssh_s, 1)
                if not words or words[0] != "ok":
                    for other, _, _, _ in submitted:
                        self.cancel(other)
                    self.satellites = [s for s in self.satellites if s["job"] not in {j for j, _, _, _ in submitted}]
                    self.active = False
                    message = " ".join((why or out or "no output").split())[-200:]
                    self.last_acquisition["ssh_error"] = message
                    self.say(f"grow: cannot ssh to {host} in satellite {job} ({message}; after {ssh_s:.1f} s); "
                             f"mpirun could not start ranks there, so growth beyond this job is disabled (the "
                             f"cluster needs ssh into nodes of one's own jobs, e.g. pam_slurm_adopt)")
                    return 0
                self.ssh_checked = True
                memlock = words[1] if len(words) > 1 else "unknown"
                self.last_acquisition["memlock"] = memlock
                self.say(f"grow: ssh to {host} works ({ssh_s:.1f} s); locked-memory limit there: {memlock}"
                         + (" KB" if memlock.isdigit() else ""))
            if end is None and floor:
                # Slurm may have cut the limit to the floor: its end is at least the floor after sbatch
                end = started + 60.0 * floor
            self.satellites.append(dict(job=job, kind=kind, hosts=hosts, end=end))
            gained += sum(n for _, n in hosts)
            what = "whole idle nodes" if kind == "whole" else "spare cores of partly used nodes"
            when = (f"started {start_s:.1f} s after sbatch" if start_s is not None
                    else f"seen running by squeue after {limit:.0f} s")
            self.say(f"grow: satellite {job} running on {nodes} (+{sum(n for _, n in hosts)} slots, {what}: "
                     f"{', '.join(f'{h} {n}' for h, n in hosts)}); {when} (wait allowed {limit:.0f} s); "
                     f"ready after {self.clock() - started:.1f} s")
        if failed and not gained:
            self.backoff_until = self.clock() + BACKOFF_S
        return gained

    # -- shrinking -----------------------------------------------------------------

    def drop(self, jobs):
        """Cancel the satellites named (their time limit ends before the run); returns the slots given up."""
        freed = 0
        for s in [s for s in self.satellites if s["job"] in set(jobs)]:
            self.cancel(s["job"])
            self.satellites.remove(s)
            size = sum(n for _, n in s["hosts"])
            freed += size
            self.say(f"shrink: cancelled satellite {s['job']} before its time limit, {size} slots returned "
                     f"to the cluster")
        return freed

    def ending(self, before):
        """[(job, end, slots)] of the satellites whose time limit ends before `before` (an epoch), soonest first."""
        out = [(s["job"], s["end"], sum(n for _, n in s["hosts"])) for s in self.satellites
               if s.get("end") is not None and s["end"] < before]
        return sorted(out, key=lambda item: item[1])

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
        # the job step's variables go (they would select Slurm's launcher), the site's PMIx settings stay
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("SLURM_", "SLURMD_", "PMI_", "OMPI_MCA_plm", "OMPI_MCA_ras"))
               and not (k.startswith("PMIX_") and not k.startswith("PMIX_MCA_"))}
        if self.flavor == "openmpi":
            opts = ["--hostfile", path]
            prefix = mpi_prefix()
            if prefix:
                opts += ["--prefix", prefix]      # remote daemons from the same installation, no modules needed
            # every remote daemon started from this node (Open MPI 4: plm_rsh, 5: PRRTE's plm_ssh)
            env["OMPI_MCA_plm_rsh_no_tree_spawn"] = "1"
            env["PRTE_MCA_plm_ssh_no_tree_spawn"] = "1"
            names = [var for var in ("PATH", "LD_LIBRARY_PATH", "PYTHONPATH", "OMP_NUM_THREADS",
                                     "CUDA_VISIBLE_DEVICES") if var in env]
            listed = env.get("OMPI_MCA_mca_base_env_list")
            if listed is not None:
                # Open MPI aborts an mpirun that combines -x with this list: extend the list instead
                delim = env.get("OMPI_MCA_mca_base_env_list_delimiter") or ";"
                entries = [e for e in listed.split(delim) if e]
                present = {e.split("=", 1)[0] for e in entries}
                env["OMPI_MCA_mca_base_env_list"] = delim.join(entries + [n for n in names if n not in present])
            else:
                for var in names:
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
