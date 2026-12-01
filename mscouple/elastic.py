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
When the plan takes whole idle nodes (alone, or with spare cores for the
rest), spare cores for all the slots, on nodes the plan does not name, are
asked for at the same time as an alternative when they cover them (owner,
2026-10-17): Slurm may hold an idle node for a pending job (E3: two
whole-node satellites, asked for one after the other, kept the run at the
count it held for 1,270 s), and the run goes on while a satellite starts,
so a wait costs only the saving it defers. The wait ends when every
satellite of one of the two has started (for a scheduled count's wait only
the plan ends it, a started alternative being the fallback at its end);
the run keeps the first option all of whose satellites started, the plan
when both have, else the started part of one (a partial grant), and the
other is cancelled; its nodes are passed over only when it had its whole
wait or a limit held it back.
Both kinds ask for the base job's memory per CPU, and a node offers no more
slots than its free memory holds at that rate (less the memory the site keeps
for the system, MemSpecLimit). Satellites are not requeued. They may only
start promptly: one not running within the grace period is cancelled, the
pending reason and the start Slurm expected for it (squeue %S) are logged,
and the run continues at the slots it holds. Its
nodes are not offered again (the best fit would ask for the same nodes
after every backoff); a limit of the user, account or QOS (a pending
reason such as QOSMaxCpuPerUserLimit) that holds back every option of an
acquisition, or a part of the one kept, ends growth for the run, since the
slots the run holds count against it. In a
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
grace period, the wait for a late start file and the first satellite's ssh
check) as the time a boundary onto new resources waits for them. A running satellite only holds its slots:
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
names the nodes of the ranks the manager's own signal ended. A comm excess
(the manager's replacement_ready) blames the class (node_class: core layout
and features) of an added host whose class the segment before did not run,
and no node of that class is offered again (mark_class): E3's eighth job
replaced node0611 by node0612, a node of the same purchase and CPU model,
which showed the same excess. A blame the replacement refutes (it ran no
faster than the blamed hosts) returns its hosts and class (unmark). Blames
last for the run only: every run finds its slow nodes anew, with no record
kept between runs (owner, 2026-10-30). The blamed hosts leave at the
replacement's boundary: a satellite whose hosts all go is cancelled
(blacklist), and one that holds other hosts too gives up the blamed ones
alone (release_hosts: `scontrol update` to the hosts it keeps, its batch
host among them, can_release), so a growth's satellite of several nodes
loses only its slow node; after a site refused such a shrink, satellites
go whole.

When the manager keeps a core of the first node for itself (a single-node
base job whose cores all carry slots), the hostfile lists the first node
with one slot less, so mpirun's by-slot placement leaves that core free.

GPU-node growth (a GPU peer written -np auto; the pool is made with the GPUs
the job holds per node): the pool counts GPUs as well as slots and offers
only whole idle nodes like the base node, with as many GPUs as the job holds
on it, all free, of the same GPU type (read from the base node's Gres at the
first scan; a Kokkos build serves one GPU architecture), and in the job's
partition and fabrics. A satellite takes every core and every GPU of its
nodes (--gpus-per-node=<type>:<count>), so no GPU is stranded, the device
indices on every node are the base node's, and an ssh session sees the
satellite's GPUs whether or not the site confines devices. Each GPU
satellite's first host is checked by ssh, the GPUs a session there sees
included. A pending reason naming a GRES limit ends growth like a CPU limit.
Releases keep the GPUs the next count needs. The launch lists one rank per
hostfile line in world-rank order (Open MPI: --map-by seq), the GPU peer's
ranks node by node first, each node's GPUs carrying one rank each, then the
CPU peer's on the remaining cores (Manager.placement), and the base node's
CUDA_VISIBLE_DEVICES is not forwarded: every node shows its own GPUs.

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
    unknown) is cancelled; one Slurm reports started may take up to
    SSH_CHECK_S more for its start file (the prolog); and the first one is
    also checked with an ssh of at most SSH_TIMEOUT_S (+5 s for the command
    itself). The manager passes this bound to the controller as the
    acquisition time of a boundary onto new nodes until an acquisition was
    measured.
    """
    grace = GRACE_S + 2 * BF_INTERVAL_S if grace_s is None else grace_s
    return grace + SSH_CHECK_S + (0.0 if ssh_checked else SSH_CHECK_S)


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


def gpu_type(gres):
    """The GPU type of a node's Gres ('gpu:v100:2(S:0-1)' -> 'v100', '' untyped, None without GPUs).

    A node listing several types gives the first; GPU-node growth offers a
    node only when its type equals the base node's.
    """
    m = re.search(r"(?:^|,)gpu(?::([^:,(]+))?:\d+", gres or "")
    if not m:
        return None
    return m.group(1) or ""


def job_fabrics(job_text):
    """The features of a job's matching-OR constraint ('Features=[a|b|c]'), [] without one.

    Some sites (Palmetto 2) add such a constraint to every job, one feature
    per interconnect, so that all nodes of a job share one fabric.
    """
    m = re.search(r"\bFeatures=\[([^\]]*)\]", job_text or "")
    return [f for f in m.group(1).split("|") if f] if m else []


def node_offer(fields, partition, cpus_per_task, fabric=None, gpus=None):
    """dict(name, kind, slots, threads, free_mb (None when unknown)) a node offers the pool, or None.

    kind "whole": an idle node without GPUs, all its physical cores. kind
    "spare": the idle cores of a partly used node whose GPUs, if any, are all
    in use, less the cores the site keeps for GPU jobs
    (RestrictedCoresPerGPU). The node must be in the job's partition, in
    state IDLE or MIXED without flags, and carry every feature of `fabric`
    (a list) among its active features when one is given. With gpus, a
    (type, count) pair, the pool grows a GPU peer (GPU-node growth) and the
    only offer is kind "gpu": an idle node with exactly `count` GPUs, none in
    use, of that type, all its physical cores, its GPU count in the offer's
    "gpus".
    """
    if gpus is not None:
        return gpu_node_offer(fields, partition, cpus_per_task, fabric, gpus)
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


def gpu_node_offer(fields, partition, cpus_per_task, fabric, gpus):
    """node_offer's kind "gpu": a whole idle node with exactly gpus[1] GPUs of type gpus[0], none in use."""
    want_type, want_count = gpus
    if want_type is None or not want_count:
        return None                   # the base node's GPU type is not known yet
    if partition and partition not in fields.get("Partitions", "").split(","):
        return None
    if fields.get("State", "") != "IDLE" or _int(fields.get("CPUAlloc")):
        return None
    if fabric and not set(fabric) <= set(fields.get("ActiveFeatures", "").split(",")):
        return None
    count = gpu_count(fields.get("CfgTRES"), fields.get("Gres"))
    if count != want_count or gpu_count(fields.get("AllocTRES"), fields.get("GresUsed")):
        return None
    if gpu_type(fields.get("Gres")) != want_type:
        return None
    threads = max(1, _int(fields.get("ThreadsPerCore"), 1))
    cpus = _int(fields.get("CPUEfctv")) or _int(fields.get("CPUTot"))
    cores = _int(fields.get("Sockets")) * _int(fields.get("CoresPerSocket"))
    cores = min(cores, cpus // threads) if cores else cpus // threads
    slots = cores // max(1, cpus_per_task)
    if slots <= count:
        return None                   # a core for each GPU rank and at least one for the CPU peer
    free_mb = _int(fields.get("RealMemory")) - _int(fields.get("MemSpecLimit")) - _int(fields.get("AllocMem"))
    return dict(name=fields["NodeName"], kind="gpu", slots=slots, threads=threads, gpus=count,
                free_mb=free_mb if _int(fields.get("RealMemory")) > 0 else None)


def node_class(fields):
    """A node's hardware class: its core layout and the features it carries ('2x32x1:a,b,c').

    Nodes of one purchase share a class: Palmetto 2 tags each node with its
    purchase phase, CPU model, interconnects and instruction sets as
    features, and node0611 and node0612, two EPYC 7543 nodes of one phase,
    carry the same set. A fault of a node's kind (both slowed E3's
    communication by 4-5 ms per cycle, Status 2026-10-22) recurs on its
    siblings, so a comm excess blames the class. A site without features
    gives classes by core layout alone.
    """
    features = sorted(f for f in fields.get("ActiveFeatures", "").split(",") if f and f != "(null)")
    layout = (f"{_int(fields.get('Sockets'))}x{_int(fields.get('CoresPerSocket'))}"
              f"x{max(1, _int(fields.get('ThreadsPerCore'), 1))}")
    return layout + ":" + ",".join(features)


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


def placement_lines(placement, flavor):
    """Hostfile lines placing rank i of the world on placement[i] (GPU-node growth).

    Open MPI: one host per line, mapped in order by --map-by seq. Hydra: one
    `host:count` line per run of equal hosts, which it fills in order.
    """
    if flavor == "openmpi":
        return list(placement)
    runs = []
    for host in placement:
        if runs and runs[-1][0] == host:
            runs[-1][1] += 1
        else:
            runs.append([host, 1])
    return [f"{h}:{n}" for h, n in runs]


def limit_reason(reason, kind):
    """A pending reason that is a limit of the user, account or QOS (QOSMaxCpuPerUserLimit, ...); for a
    GPU satellite also a GRES one (QOSMaxGRESPerUser, AssocGrpGRES, ...)."""
    return bool(re.search(r"Limit\b", reason or "") or (kind == "gpu" and "GRES" in (reason or "")))


class SlurmPool:
    def __init__(self, env=None, runner=run_cmd, clock=time.time, sleep=time.sleep, say=print, run_dir=None,
                 capture=None, gpus=0):
        """run_dir: a directory every node sees, where satellites announce their start (the run directory);
        without one the pool learns of a start from one squeue at the end of the grace period. capture:
        (stdout, message) of a command, for sbatch and the ssh check (default run_capture; with a test's
        runner, its output and no message). gpus: the GPUs the job holds on each node when the pool grows
        a GPU peer (GPU-node growth: whole idle nodes like the base node, see the module text), else 0."""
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
        self.classes = {}         # node -> node_class, of every node a scan read (the base job's too)
        self.blamed_classes = set()   # classes a comm excess blamed (mark_class); none of their nodes is offered
        self.shrink_refused = None    # why the site refused to shrink a satellite (release_hosts); none tried again
        self.ssh_checked = False
        self._scan = (None, ([], []))
        self.backoff_until = 0.0
        self.last_acquire = None  # when the last acquisition began (its sbatch)
        self.last_acquisition = {}   # the latest acquisition's wait, start latencies and ssh check (grow record)
        self.job_end = None       # the manager's allocation.JobEnd, for the satellites' time limit
        self.flavor = mpi_flavor(runner) if self.active else None
        config = runner(["scontrol", "show", "config"]) if self.active else ""
        self.grace_s = scheduler_grace_s(config) if self.active else GRACE_S
        # the base job's fabrics: the features of its matching-OR constraint all its nodes carry, in the
        # constraint's order, read from the first node scan; satellites must carry every one (None: no
        # such constraint)
        self.fabrics = job_fabrics(runner(["scontrol", "show", "job", self.job])) if self.active else []
        self.fabric = None
        # GPU-node growth: the GPUs held on each node, and the base node's GPU type, read from its Gres
        # at the first scan (None until then; '' for untyped GPUs)
        self.gpus = int(gpus or 0)
        self.gpu_type = None

    # -- slots -------------------------------------------------------------------

    def held_slots(self):
        return sum(n for _, n in self.base) + sum(n for s in self.satellites for _, n in s["hosts"])

    def satellite_gpus(self, satellite):
        """GPUs a satellite holds: every GPU of each node of a GPU satellite, none of a CPU one."""
        return self.gpus * len(satellite["hosts"]) if satellite.get("kind") == "gpu" else 0

    def held_gpus(self):
        """GPUs the run holds (GPU-node growth): those of the base nodes and of its GPU satellites."""
        return self.gpus * len(self.base) + sum(self.satellite_gpus(s) for s in self.satellites)

    def reachable_gpus(self):
        """GPUs held plus those of every GPU node offered (GPU-node growth)."""
        return self.held_gpus() + sum(o.get("gpus", 0) for o in self.scan()[0] if o["kind"] == "gpu")

    def gpu_hosts(self):
        """[(host, slots, GPUs)] in the order a segment's placement fills them: base nodes, then satellites."""
        return [(h, n, self.gpus) for h, n in self.base] + \
            [(h, n, self.gpus if s.get("kind") == "gpu" else 0) for s in self.satellites for h, n in s["hosts"]]

    def spacing_left(self):
        """Seconds before an acquisition may call the scheduler again (acquire: at most once per
        SLURM_POLL_S), 0.0 when it may now."""
        if self.last_acquire is None:
            return 0.0
        return max(0.0, SLURM_POLL_S - (self.clock() - self.last_acquire))

    def mine(self):
        """Hosts the pool never offers: the base job's, its satellites', blacklisted and passed-over ones."""
        return {h for h, _ in self.base} | set(self.satellite_hosts()) | self.blacklisted | self.passed_over

    def scan(self):
        """(whole, spare): the offers (node_offer) of the job's partition, most slots first.

        One `scontrol -o show node`, repeated at most every IDLE_CACHE_S; the
        hosts the pool holds or never offers are filtered out on every read,
        so an acquisition or a blacklisting needs no new scan; so are the
        nodes of a class a comm excess blamed (mark_class). An offer is
        capped by the node's free memory at the base job's memory per CPU (a
        slot holds every thread of its core).
        """
        if not self.active or self.clock() < self.backoff_until:
            return [], []
        stamp, offers = self._scan
        if stamp is None or self.clock() - stamp >= IDLE_CACHE_S:
            nodes = parse_nodes(self.runner(["scontrol", "-o", "show", "node"]))
            self.classes.update((n["NodeName"], node_class(n)) for n in nodes)
            if self.fabrics and self.fabric is None:
                base = {h for h, _ in self.base}
                carried = [set(n.get("ActiveFeatures", "").split(",")) for n in nodes if n["NodeName"] in base]
                common = set.intersection(*carried) if carried else set()
                self.fabric = [f for f in self.fabrics if f in common] or None
                if self.fabric:
                    self.say(f"elastic: satellites keep to the base job's fabrics, every one of "
                             f"{', '.join(self.fabric)} (the job's interconnect features its nodes carry)")
            if self.gpus and self.gpu_type is None:
                self.learn_gpu_type(nodes)
            seen, whole, spare = set(), [], []
            for fields in nodes:
                offer = node_offer(fields, self.partition, self.cpus_per_task, self.fabric,
                                   gpus=(self.gpu_type, self.gpus) if self.gpus else None)
                if not offer or offer["name"] in seen:
                    continue
                seen.add(offer["name"])
                if self.mem_per_cpu and offer["free_mb"] is not None:
                    per_slot = self.mem_per_cpu * self.cpus_per_task * offer["threads"]
                    offer["slots"] = min(offer["slots"], offer["free_mb"] // per_slot)
                    if offer["slots"] <= 0:
                        continue
                (whole if offer["kind"] in ("whole", "gpu") else spare).append(offer)
            offers = (sorted(whole, key=lambda o: -o["slots"]), sorted(spare, key=lambda o: -o["slots"]))
            stamp = self.clock()
            self._scan = (stamp, offers)
        mine = self.mine()

        def offered(o):
            return o["name"] not in mine and self.classes.get(o["name"]) not in self.blamed_classes

        return [o for o in offers[0] if offered(o)], [o for o in offers[1] if offered(o)]

    def learn_gpu_type(self, nodes):
        """The base node's GPU type, from its Gres in a node scan (GPU-node growth); logged once.

        Satellites must be of that type, since a Kokkos build serves one GPU
        architecture, and must hold as many GPUs as the job holds per node.
        A base node with more GPUs than the job holds is named in the log:
        satellites then come only from nodes with the job's count.
        """
        base = {h for h, _ in self.base}
        found = [n for n in nodes if n["NodeName"] in base and gpu_type(n.get("Gres")) is not None]
        if not found:
            return
        self.gpu_type = gpu_type(found[0].get("Gres"))
        total = gpu_count(found[0].get("CfgTRES"), found[0].get("Gres"))
        text = (f"elastic: GPU satellites are whole idle nodes with {self.gpus} GPU(s) of type "
                f"{self.gpu_type or '(untyped)'}, like the base node {found[0]['NodeName']}")
        if total > self.gpus:
            text += (f"; the job holds {self.gpus} of its {total} GPUs, so only nodes with {self.gpus} GPU(s) "
                     f"qualify (ask the job for every GPU of its node to grow into nodes like it)")
        self.say(text)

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
        """acquisition_bound_s for this pool: its grace period and late-file wait, and the ssh check until a
        first satellite passed it (for every GPU satellite, whose GPUs it also checks)."""
        return acquisition_bound_s(self.ssh_checked and not self.gpus, self.grace_s)

    # -- growing -------------------------------------------------------------------

    def remaining_time(self):
        """The satellites' --time: the parent's time left, from the manager's job end, else one squeue.

        Whole minutes rounded up: a satellite given all of it ends with its
        parent or at most a minute after (the run's end lets it go: pool.close,
        and its hold loop when the parent is gone), never before the parent's
        final boundary; rounded down it could end up to a minute before the
        job and under that boundary. The parent's limit is whole minutes, so
        this never exceeds it.
        """
        end = self.job_end.end() if self.job_end is not None else None
        if end is not None:
            return str(max(1, int(math.ceil((end - time.time()) / 60.0))))
        out = self.runner(["squeue", "-h", "-j", self.job, "-o", "%L"]).strip()
        return None if not out or out.upper() in ("UNLIMITED", "NOT_SET", "INVALID") else out

    def start_file(self, job):
        """Where satellite `job` writes its node list once it runs; None without a run directory."""
        return os.path.join(self.run_dir, f"satellite.{job}.nodes") if self.run_dir else None

    def satellite_script(self):
        # Announce the nodes, tasks and CPUs per node, end and the node the script runs on, its batch
        # host (start_file, written whole by a rename), then hold them while the parent job exists:
        # squeue once per SLURM_POLL_S, letting go only after HOLD_MISSES empty answers in a row, so a
        # scheduler timeout does not end the satellite.
        hold = (f"n=0; while [ $n -lt {HOLD_MISSES} ]; do "
                f"if squeue -h -j {self.job} -o %T 2>/dev/null | grep -q .; then n=0; else n=$((n+1)); fi; "
                f"sleep {SLURM_POLL_S:.0f}; done")
        if not self.run_dir:
            return hold
        prefix = shlex.quote(os.path.join(self.run_dir, "satellite."))
        return (f'f={prefix}"$SLURM_JOB_ID"; '
                f'echo "$SLURM_JOB_NODELIST $SLURM_TASKS_PER_NODE $SLURM_JOB_CPUS_PER_NODE '
                f'${{SLURM_JOB_END_TIME:-0}}${{SLURMD_NODENAME:+ $SLURMD_NODENAME}}" > "$f.tmp" && '
                f'mv "$f.tmp" "$f.nodes"; ' + hold)

    def read_start(self, job, started):
        """wait_for_starts' entry of satellite `job` from its start file, None before the file exists.

        The file holds its node list, tasks and CPUs per node and its end
        (SLURM_JOB_END_TIME, 0 when unset; an older satellite wrote three
        fields), then its batch host when Slurm names it (batch_host).
        """
        try:
            with open(self.start_file(job)) as f:
                text = f.read().split()
        except (OSError, TypeError):
            return None
        if not text:
            return None
        end = float(text[3]) if len(text) > 3 and text[3].isdigit() and int(text[3]) > 0 else None
        return ("RUNNING", text[0], text[1] if len(text) > 1 else "", text[2] if len(text) > 2 else "", "",
                self.clock() - started, "", end)

    def wait_for_starts(self, jobs, started, wait_s=None, stop=None, enough=None):
        """{job: (state, nodes, tasks per node or '', CPUs per node or '', pending reason, start s or None,
        Slurm's expected start or '', end or None)}.

        Waits until the end of the grace period, or of wait_s when that is
        longer, or until stop() returns True, or until enough(found), the
        jobs started so far by their files, returns True (default: all
        jobs). The start files are polled once
        a second, the run directory listed first (on a network filesystem the
        listing revalidates a cached lookup of a name that did not exist yet);
        one squeue then reports the jobs without one, which gives no tasks per
        node, and for a pending one the start Slurm expects for it (squeue %S,
        'N/A' when it has none). The start time is the seconds from `started`
        to the file, None when squeue reported it; the end is the satellite's
        own time limit as an epoch (its SLURM_JOB_END_TIME, in the file, or
        squeue %e for one squeue reports started), None when unknown.
        """
        limit = max(self.grace_s, wait_s or 0.0)
        stopped = stop or (lambda: False)
        complete = enough or (lambda seen: len(seen) == len(jobs))
        found = {}
        while (self.run_dir and not complete(found) and self.clock() - started < limit
               and not stopped()):
            try:
                os.listdir(self.run_dir)
            except OSError:
                pass
            for job in jobs:
                if job in found:
                    continue
                entry = self.read_start(job, started)
                if entry:
                    found[job] = entry
            if not complete(found):
                self.sleep(1.0)
        missing = [job for job in jobs if job not in found]
        if missing:
            while not stopped() and not complete(found) and self.clock() - started < limit:
                self.sleep(min(1.0, limit - (self.clock() - started)))
            # '|' between the fields: a pending job's node list is empty, and a reason may hold spaces
            out = self.runner(["squeue", "-h", "-j", ",".join(missing), "-o", "%i|%T|%N|%r|%S|%e"])
            seen = {}
            for line in out.splitlines():
                parts = [part.strip() for part in line.split("|", 5)]
                if parts[0]:
                    seen[parts[0]] = tuple((parts + ["", "", "", "", ""])[1:6])
            for job in missing:
                state, nodes, reason, expected, end = seen.get(job, ("", "", "", "", ""))
                started_now = state in ("RUNNING", "CONFIGURING")
                found[job] = (state, nodes if state == "RUNNING" else "", "", "", reason, None,
                              expected if state == "PENDING" else "",
                              allocation.parse_slurm_time(end) if started_now else None)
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
        another fabric). In GPU-node growth `slots` are GPUs (gpu_plan).
        """
        if self.gpus:
            return self.gpu_plan(slots)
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
            plans.append(self.spare_plan(spare, need))
        return plans

    def gpu_plan(self, gpus):
        """[("gpu", sbatch options, offers, GPUs asked)] of the whole idle GPU nodes for `gpus` more GPUs.

        As many nodes as the GPUs need (a node brings the job's GPUs per
        node), nodes of the base node's class (core layout and features)
        first, then the scan's order (most slots first); fewer when fewer are
        offered, a partial grant. Each satellite asks for every core and every
        GPU of its nodes.
        """
        offers = [o for o in self.scan()[0] if o["kind"] == "gpu"]
        need = -(-int(gpus) // self.gpus) if self.gpus else 0
        if not offers or need <= 0:
            return []
        base_classes = {self.classes.get(h) for h, _ in self.base}
        chosen = sorted(offers, key=lambda o: self.classes.get(o["name"]) not in base_classes)[:need]
        opts = [f"--nodes={len(chosen)}", "--nodelist=" + ",".join(o["name"] for o in chosen),
                f"--ntasks={sum(o['slots'] for o in chosen)}"]
        if self.mem_per_cpu:
            opts.append(f"--mem-per-cpu={self.mem_per_cpu}")
        if any(o["threads"] > 1 for o in chosen):
            opts.append("--hint=nomultithread")
        opts.append(f"--gpus-per-node={self.gpu_type + ':' if self.gpu_type else ''}{self.gpus}")
        return [("gpu", opts, chosen, self.gpus * len(chosen))]

    def spare_plan(self, spare, need):
        """(kind, sbatch options, offers, slots asked) of spare cores for `need` slots: the nodes with the
        most of them first (the offers' order), only the slots still needed."""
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
        return ("spare", opts, chosen, tasks)

    def alternative(self, slots, plans):
        """Spare cores for all `slots`, asked for alongside a plan that takes whole idle nodes; else None.

        Whole idle nodes come first (owner, 2026-10-14), but Slurm may hold
        an idle node for a pending job and not start a satellite there: in
        E3 (2026-10-17) two such nodes, asked for one after the other, each
        pending until cancelled, kept the run at the count held for 1,270 s
        while spare cores started in 171 s once asked for. The run goes on
        while a satellite starts, so a wait costs only the saving it defers:
        the spare cores are asked for at the same time and the run keeps the
        first of the two to start, the whole nodes when both have (owner,
        2026-10-17). Also when the whole nodes cover only part of the slots
        and the plan takes the rest from spare cores: its whole part could
        hold the plan back as well. The alternative names only nodes the
        plan does not, so the two never wait for the same cores, and is
        made only when those spare cores cover all the slots.
        """
        if not plans or plans[0][0] != "whole":
            return None
        named = {o["name"] for _, _, chosen, _ in plans for o in chosen}
        spare = [o for o in self.scan()[1] if o["name"] not in named]
        if sum(o["slots"] for o in spare) < slots:
            return None
        return self.spare_plan(spare, slots)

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

        With an alternative (alternative: spare cores for all the slots, on
        nodes the plan does not name, beside a plan that takes whole idle
        nodes), both are asked for at once. The wait ends when every
        satellite of one of them has started (of the plan alone for a
        scheduled count, whose boundary waits for its stop anyway); the run
        keeps the first option in order of preference whose satellites all
        started, the plan when both have, else the started satellites of the
        first option with any (a partial grant, as before). A satellite
        Slurm reports started but whose batch script has not announced it
        yet (its prolog, before which pam_slurm_adopt may refuse the ssh
        check; a late file) is given up to SSH_CHECK_S more for its file
        before the choice. A satellite may take the grace period to start,
        or wait_s when that is longer (a scheduled count's time until its
        boundary); stop() returning True ends the wait early (the segment's
        mpirun exited, or the manager must be back in its loop), after which
        one squeue still decides. Only a satellite that did not start in its
        whole wait, or that a limit held back, has its nodes passed over, and
        only an acquisition whose whole wait passed without a start backs off.
        need_s: the seconds of the satellite the run needs at most
        (time_floor); a refused sbatch that carried --time-min is sent again
        without it, and when that is accepted the rest of that acquisition asks
        for none (the next one tries again: a refusal may have had another
        cause). last_acquisition
        then holds the wait allowed, the time limit and floor asked, the
        alternative and the satellites cancelled for it, each satellite's
        start in seconds after sbatch, a pending one's reason and expected
        start, and the ssh check's time and the remote locked-memory limit,
        or its error.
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
            unit = "GPUs" if self.gpus else "slots"
            if self.clock() < self.backoff_until:
                self.say(f"grow: no acquisition for {slots} {unit}: backing off {self.backoff_until - self.clock():.0f} s "
                         f"more after a satellite that did not start")
            elif self.gpus:
                self.say(f"grow: no offer for {slots} GPUs now: no whole idle node with {self.gpus} free GPU(s) of "
                         f"type {self.gpu_type or '(untyped)' if self.gpu_type is not None else '(not read yet)'} "
                         f"in partition {self.partition}"
                         + (f" carrying {' and '.join(self.fabric)}" if self.fabric else "")
                         + " (node scan at most a minute old)")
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
            self.last_acquisition["time_min"] = floor
        started = self.clock()
        self.last_acquire = started
        # option 0 is the plan (whole idle nodes first, spare cores for the rest); option 1, when the plan
        # takes whole idle nodes, spare cores for all the slots on other nodes (alternative)
        alternative = self.alternative(slots, plans)
        groups = [plans] + ([[alternative]] if alternative else [])
        parts_of = {option: len(group) for option, group in enumerate(groups)}
        submitted = []                    # (job, kind, offers, text, option, floor asked)
        for option, group in enumerate(groups):
            for kind, opts, chosen, asked in group:
                if kind == "gpu":
                    text = (f"{asked} GPUs and {sum(o['slots'] for o in chosen)} slots of whole idle GPU nodes on "
                            + ",".join(o["name"] for o in chosen))
                else:
                    text = f"{asked} slots of {'whole idle nodes' if kind == 'whole' else 'spare cores'} on " + \
                        ",".join(o["name"] for o in chosen)
                head = ["sbatch", "--parsable", f"--job-name=mscouple-{self.job}"] + opts + common
                wrap = ["--wrap=" + self.satellite_script()]
                tail = [f"--time-min={floor}"] if floor else []
                out, why = self.capture(head + tail + wrap)
                if not out.strip() and tail:
                    # the site may refuse the floor (a submit filter, a QOS), or the refusal had another
                    # cause: the same request without it; the rest of this acquisition then asks none, the
                    # next one tries the floor again
                    tail_refused, out, retry_why = tail, *self.capture(head + wrap)
                    tail = []
                    if out.strip():
                        floor = None
                        self.last_acquisition["time_min_refused"] = why or "no job id returned"
                        self.say(f"grow: sbatch refused the satellite with {tail_refused[0]} "
                                 f"({why or 'no job id returned'}) and accepted it without; this acquisition "
                                 f"asks for no floor")
                    else:
                        why = retry_why or why
                job = out.strip().split(";")[0]
                if job:
                    submitted.append((job, kind, chosen, text, option, int(tail[0].split("=", 1)[1]) if tail else None))
                else:
                    self.say(f"grow: sbatch refused the satellite for {text}: {why or 'no job id returned'} "
                             f"(options {' '.join(opts + common + tail)})")
        if not submitted:
            self.backoff_until = self.clock() + BACKOFF_S
            return 0
        if any(item[5] for item in submitted):
            self.last_acquisition["time_min"] = max(item[5] for item in submitted if item[5])
        else:
            self.last_acquisition.pop("time_min", None)
        options = sorted({item[4] for item in submitted})
        jobs_of = {o: [item[0] for item in submitted if item[4] == o] for o in options}
        # an option that lost a part to sbatch can only be a partial grant, never a complete option
        whole_option = {o for o in options if len(jobs_of[o]) == parts_of[o]}
        if len(options) > 1:
            self.last_acquisition["alternative"] = jobs_of[options[-1]]
            kinds = {item[1] for item in submitted if item[4] == options[0]}
            plan_text = ("whole idle nodes" if kinds == {"whole"} else "spare cores" if kinds == {"spare"}
                         else "whole idle nodes with spare cores for the rest")
            if options[0] not in whole_option:
                rule = "the plan lost a part to sbatch, so the alternative is kept if it starts"
            elif wait_s is None:
                rule = "the first to start is kept, the plan when both have"
            else:
                rule = "the plan is kept if it starts before the boundary, else the alternative if it has"
            self.say(f"grow: {plan_text} ({', '.join(jobs_of[options[0]])}) and, as an alternative, spare cores "
                     f"for all the slots ({', '.join(jobs_of[options[-1]])}) asked for at once; {rule}")
        # a scheduled count gains nothing by ending its long wait early (the boundary waits for its stop):
        # only the plan ends it, a started alternative being the fallback at its end or at stop()
        ends_wait = [o for o in (options[:1] if wait_s is not None else options) if o in whole_option]
        states = self.wait_for_starts([item[0] for item in submitted], started, wait_s, stop,
                                      enough=lambda found: len(found) == len(submitted)
                                      or any(all(j in found for j in jobs_of[o]) for o in ends_wait))
        observed = self.clock() - started  # when the files and the squeue were last read for every satellite
        full = observed >= limit           # every satellite not started then had its whole wait
        stopped = stop or (lambda: False)

        def filed(job):
            return states[job][5] is not None     # seen by its start file

        def first_done():
            return next((o for o in options if o in whole_option and all(filed(j) for j in jobs_of[o])), None)

        # Satellites Slurm reports started whose batch script has not announced them yet, in an option
        # preferred to the first one all of whose satellites announced (in any option when none has):
        # their files are awaited for at most SSH_CHECK_S, from the files alone, before an option is
        # chosen; the ssh check then runs after the prolog, and the end comes from the file
        def awaited():
            done = first_done()
            return [item[0] for item in submitted
                    if (done is None or (item[4] < done and item[4] in whole_option)) and not filed(item[0])
                    and states[item[0]][0] in ("RUNNING", "CONFIGURING")]

        t_late = self.clock()
        late = awaited()
        while late and self.run_dir and self.clock() - t_late < SSH_CHECK_S and not stopped():
            self.sleep(1.0)
            try:
                os.listdir(self.run_dir)
            except OSError:
                pass
            for job in late:
                entry = self.read_start(job, started)
                if entry:
                    states[job] = entry
            late = awaited()

        readable = {}

        def hosts_for(job, kind, chosen):
            if job in readable:
                return readable[job]
            state, nodes, tasks, cpus = states[job][:4]
            hosts = None
            if state == "RUNNING" and nodes:
                hosts = self.hosts_of(chosen, nodes, tasks, cpus)
                if hosts is None and kind in ("whole", "gpu") and cpus == "" and tasks == "":
                    # seen by squeue, not by its file: a whole-node satellite holds every slot it asked for
                    hosts = [(o["name"], o["slots"]) for o in chosen] if \
                        sorted(expand_hostlist(nodes, self.runner)) == sorted(o["name"] for o in chosen) else None
                if hosts is None:
                    # running, its start file not seen in time: the CPUs Slurm allocated on each node
                    hosts = self.allocated_hosts(job, chosen)
            readable[job] = hosts
            return hosts

        # the first option in order of preference whose satellites were all submitted, started and can be
        # read; else the started satellites of the first option with any (a partial grant)
        kept, keep_option = {}, None
        announced = first_done()
        for option in options:
            items = [item for item in submitted if item[4] == option]
            if announced is not None and announced > option and not all(filed(item[0]) for item in items):
                # seen running by squeue alone (its prolog may still refuse the ssh check) while a later
                # option has announced every satellite: that one is taken
                continue
            if option in whole_option and all(states[item[0]][0] == "RUNNING" for item in items):
                got = {item[0]: hosts_for(*item[:3]) for item in items}
                if all(got.values()):
                    kept, keep_option = got, option
                    break
        if keep_option is None:
            for option in options:
                got = {item[0]: hosts_for(*item[:3]) for item in submitted
                       if item[4] == option and states[item[0]][0] == "RUNNING"}
                got = {job: hosts for job, hosts in got.items() if hosts}
                if got:
                    kept, keep_option = got, option
                    break
        # a satellite pending on a limit of the user, account or QOS, which the slots held count
        # against: growth stops when a limit holds back every option asked for, or a part of the
        # option kept; a limit holding back only another option passes its nodes over
        blocked = {item[4] for item in submitted if states[item[0]][0] == "PENDING"
                   and limit_reason(states[item[0]][4], item[1])}
        if blocked and (blocked >= set(options) or keep_option in blocked):
            self.active = False
        kept_kinds = {item[1] for item in submitted if item[0] in kept}
        kept_text = ("the whole idle nodes" if "whole" in kept_kinds else "the GPU nodes" if "gpu" in kept_kinds
                     else "the spare cores")
        for job, kind, chosen, text, option, asked_floor in submitted:
            if job in kept:
                continue
            state, nodes, tasks, cpus, reason, start_s, expected, end = states[job]
            self.cancel(job)
            unreadable = state == "RUNNING" and job in readable and not readable[job]
            if state == "RUNNING":
                why = ("running, but neither its start file nor scontrol gave its CPUs per node"
                       if unreadable else "running too")
            else:
                why = f"{state or 'unknown'}{', ' + reason if reason and state == 'PENDING' else ''}"
            if state == "PENDING":
                # when Slurm planned to start it, against the time limit asked: a start
                # after the run's end, or none, means the nodes are promised elsewhere
                asked = (f"--time={left}" + (f" --time-min={asked_floor}" if asked_floor else "")) if left \
                    else "no --time"
                why += f"; Slurm's expected start {expected or 'unknown'}, asked {asked}"
                self.last_acquisition.setdefault("pending", {})[job] = dict(
                    nodes=[o["name"] for o in chosen], reason=reason, expected_start=expected)
            limited = bool(state == "PENDING" and limit_reason(reason, kind))
            # nodes are passed over when their satellite did not start in its whole wait (a reservation,
            # a job planned there: the next plan takes other offers), or a limit held it back; not when
            # another option ended the wait first or stop() cut it short
            passed = limited or (full and state not in ("RUNNING", "CONFIGURING"))
            if passed:
                self.passed_over |= {o["name"] for o in chosen}
            if keep_option is not None and option != keep_option:
                self.last_acquisition.setdefault("cancelled", {})[job] = why
                lead = (f"{kept_text} were kept" if option > keep_option or option in whole_option and
                        all(states[j][0] == "RUNNING" for j in jobs_of[option])
                        else f"{kept_text} were kept, this option lost a part to sbatch"
                        if option not in whole_option else f"{kept_text} started first")
                self.say(f"grow: satellite {job} for {text} cancelled: {lead} ({why})"
                         + ("; its nodes are not offered again" if passed else ""))
                continue
            outcome = "started, but its slots could not be read" if unreadable else \
                f"did not start within {observed:.0f} s"
            if limited and not self.active:
                self.say(f"grow: satellite {job} for {text} {outcome} ({why}); "
                         f"cancelled; a limit, which the slots held count against, so growth stops here")
                continue
            self.say(f"grow: satellite {job} for {text} {outcome} ({why}); "
                     f"cancelled" + ("; its nodes are not offered again" if passed else ""))
        gained = 0
        for job, kind, chosen, text, option, asked_floor in submitted:
            if job not in kept:
                continue
            hosts = kept[job]
            state, nodes, tasks, cpus, reason, start_s, expected, end = states[job]
            self.last_acquisition["starts"][job] = None if start_s is None else round(start_s, 1)
            if not self.ssh_checked or kind == "gpu":
                host = hosts[0][0]
                t_ssh = self.clock()
                # The remote shell runs sh, which prints the session's locked-memory limit last
                # (an rc file may print before it). LogLevel=INFO keeps what PAM sends before it
                # closes the connection (pam_slurm_adopt's denial), even over a user's quieter
                # ssh_config; stderr is read only on failure. A GPU satellite's session also
                # counts the GPUs it sees (each one, since the next may sit on another kind of node).
                probe = ("echo ok $(ulimit -l) $(nvidia-smi -L 2>/dev/null | grep -c '^GPU ')" if kind == "gpu"
                         else "echo ok $(ulimit -l)")
                out, why = self.capture(["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={SSH_TIMEOUT_S}",
                                         "-o", "LogLevel=INFO", host, "sh", "-c",
                                         shlex.quote(probe)], timeout=SSH_CHECK_S)
                ssh_s = self.clock() - t_ssh
                words = (out.strip().splitlines() or [""])[-1].split()
                self.last_acquisition["ssh_s"] = round(ssh_s, 1)
                if not words or words[0] != "ok":
                    for other in kept:
                        self.cancel(other)
                    self.satellites = [s for s in self.satellites if s["job"] not in kept]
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
                seen = ""
                if kind == "gpu":
                    count = int(words[2]) if len(words) > 2 and words[2].isdigit() else 0
                    self.last_acquisition.setdefault("ssh_gpus", {})[host] = count
                    if 0 < count < self.gpus:
                        # a session there sees fewer GPUs than the satellite holds: ranks would share one
                        for other in kept:
                            self.cancel(other)
                        self.satellites = [s for s in self.satellites if s["job"] not in kept]
                        self.active = False
                        self.say(f"grow: an ssh session on {host} in satellite {job} sees {count} GPU(s), not the "
                                 f"{self.gpus} the satellite holds; GPU ranks there could not each have their own, "
                                 f"so growth beyond this job is disabled")
                        return 0
                    seen = (f"; GPUs a session there sees: {count}" if count else
                            "; nvidia-smi listed no GPU there (not found, or no device visible to the session)")
                self.say(f"grow: ssh to {host} works ({ssh_s:.1f} s); locked-memory limit there: {memlock}"
                         + (" KB" if memlock.isdigit() else "") + seen)
            if end is None and asked_floor:
                # Slurm may have cut the limit to the floor: its end is at least the floor after sbatch
                end = started + 60.0 * asked_floor
            self.satellites.append(dict(job=job, kind=kind, hosts=hosts, end=end))
            when = (f"started {start_s:.1f} s after sbatch" if start_s is not None
                    else f"seen running by squeue after {observed:.0f} s")
            if kind == "gpu":
                # GPU-node growth counts GPUs, the unit of the GPU peer's ranks
                gained += self.gpus * len(hosts)
                # the form of the CPU kinds' line, the GPUs after the slots (cluster/e3_replay.py's GRANT)
                self.say(f"grow: satellite {job} running on {nodes} (+{sum(n for _, n in hosts)} slots, "
                         f"{self.gpus * len(hosts)} GPUs, whole idle GPU nodes: "
                         f"{', '.join(f'{h} {n}' for h, n in hosts)}); {when} (wait allowed {limit:.0f} s); "
                         f"ready after {self.clock() - started:.1f} s")
                continue
            gained += sum(n for _, n in hosts)
            what = "whole idle nodes" if kind == "whole" else "spare cores of partly used nodes"
            self.say(f"grow: satellite {job} running on {nodes} (+{sum(n for _, n in hosts)} slots, {what}: "
                     f"{', '.join(f'{h} {n}' for h, n in hosts)}); {when} (wait allowed {limit:.0f} s); "
                     f"ready after {self.clock() - started:.1f} s")
        if not gained and (full or None in readable.values()):
            # nothing started in the whole wait, or what started could not be read; a wait another
            # option or stop() ended early is no sign the offers are stale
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

    def release(self, keep, keep_gpus=None):
        """Cancel satellites, newest first, while the slots held stay >= keep (and, given keep_gpus, the GPUs
        held stay >= keep_gpus: GPU-node growth keeps the nodes the GPU peer's next count runs on)."""
        freed = 0
        while self.satellites:
            last = self.satellites[-1]
            size = sum(n for _, n in last["hosts"])
            if self.held_slots() - size < keep:
                break
            gpus = self.satellite_gpus(last)
            if keep_gpus is not None and self.held_gpus() - gpus < keep_gpus:
                break
            self.cancel(last["job"])
            self.satellites.pop()
            freed += size
            self.say(f"shrink: cancelled satellite {last['job']}, "
                     + (f"{gpus} GPUs and " if gpus else "") + f"{size} slots returned to the cluster")
        return freed

    def satellite_hosts(self):
        """Hosts of the satellites held now, in hostfile order."""
        return [h for s in self.satellites for h, _ in s["hosts"]]

    def mark(self, host):
        """Never offer a host again, while its satellite keeps running (a comm excess blamed it; the
        manager releases the satellite at the boundary that replaces it, blacklist)."""
        self.blacklisted.add(host)

    def host_class(self, host):
        """The node_class of a host a scan read, else None."""
        return self.classes.get(host)

    def mark_class(self, cls):
        """Never offer a node of this class again (a comm excess blamed it); returns the other nodes of
        the class the scans read, which are passed over from now on."""
        self.blamed_classes.add(cls)
        return sorted(h for h, c in self.classes.items() if c == cls and h not in self.mine())

    def unmark(self, hosts=(), classes=()):
        """Offer again the hosts and classes a comm excess marked, once a replacement refuted the
        blame (it ran no faster than the blamed hosts at the same count)."""
        self.blacklisted -= set(hosts)
        self.blamed_classes -= set(classes)

    def class_text(self, cls, against=()):
        """A class for the log: its core layout and the features that the classes `against` do not all
        carry (all its features without them)."""
        layout, _, features = cls.partition(":")
        sockets, cores, _ = (layout.split("x") + ["", "", ""])[:3]
        own = [f for f in features.split(",") if f]
        common = [set(c.partition(":")[2].split(",")) for c in against if c]
        if common:
            shared = set.intersection(*common)
            own = [f for f in own if f not in shared] or own
        return f"{sockets}x{cores} cores" + (f"; {', '.join(own)}" if own else "")

    def batch_host(self, job):
        """The node satellite `job`'s batch script runs on: the one its start file names (SLURMD_NODENAME),
        else the first of its nodes, where Slurm runs it; None for a satellite the pool does not hold."""
        s = next((s for s in self.satellites if s["job"] == job), None)
        if s is None:
            return None
        try:
            with open(self.start_file(job)) as f:
                fields = f.read().split()
        except (OSError, TypeError):
            fields = []
        return fields[4] if len(fields) > 4 else (s["hosts"][0][0] if s["hosts"] else None)

    def can_release(self, job, hosts):
        """Whether satellite `job` can give up `hosts` alone and keep its other hosts (release_hosts): it
        holds others, its batch host is among them, and the site has not refused a shrink this run."""
        s = next((s for s in self.satellites if s["job"] == job), None)
        if s is None or self.shrink_refused:
            return False
        kept = [h for h, _ in s["hosts"] if h not in set(hosts)]
        return bool(kept) and self.batch_host(job) in kept

    def release_hosts(self, job, hosts, offer_again=False):
        """Shrink satellite `job` to its other hosts, `hosts` returning to the cluster; '' once done, else why not.

        offer_again: the hosts were not blamed, only no longer needed (GPU-node
        growth's trim: Manager.trim_pool), and may be offered again.

        `scontrol update JobId=<job> NodeList=<the hosts kept>`: Slurm lets a
        job's owner shrink a running job to a subset of its nodes, ending the
        job's steps on the nodes it gives up (none run at a boundary, between
        segments, and the batch script that holds the satellite runs on a
        node kept: can_release). The hosts given up are never offered again.
        A refusal (a site may forbid it) is logged, and no shrink is tried
        again this run (can_release). scontrol run inside a job writes
        slurm_job_<job>_resize.sh and .csh into its working directory (the
        user's run directory); they are removed.
        """
        s = next((s for s in self.satellites if s["job"] == job), None)
        if s is None:
            return f"satellite {job} is not held"
        gone = set(hosts)
        kept = [(h, n) for h, n in s["hosts"] if h not in gone]
        _, error = self.capture(["scontrol", "update", f"JobId={job}", "NodeList=" + ",".join(h for h, _ in kept)])
        for ext in ("sh", "csh"):
            try:
                os.remove(f"slurm_job_{job}_resize.{ext}")
            except OSError:
                pass
        if error:
            self.shrink_refused = error
            self.say(f"shrink: satellite {job} could not give up {', '.join(sorted(gone))} alone: {error}; "
                     f"no satellite is shrunk again this run")
            return error
        size = sum(n for h, n in s["hosts"] if h in gone)
        gpus = self.satellite_gpus(dict(s, hosts=[h for h in s["hosts"] if h[0] in gone]))
        s["hosts"] = kept
        if not offer_again:
            self.blacklisted |= gone
        self.say(f"shrink: {', '.join(sorted(gone))} left satellite {job} ("
                 + (f"{gpus} GPUs and " if gpus else "") + f"{size} slots returned to the cluster); "
                 f"it keeps {', '.join(h for h, _ in kept)}")
        return ""

    def blacklist(self, host):
        """Stop using a host a failed segment named or a comm excess blamed; returns the slots given up.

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
                self.say(f"blacklist: {host} is not used again; cancelled satellite {s['job']} "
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

    def launch(self, run_dir, segment, reserve=0, placement=None):
        """(extra mpirun options, environment) for a segment; ([], None) on the base job alone.

        placement (GPU-node growth, Manager.placement): the host of every rank
        in world-rank order. The hostfile then holds one rank per line in that
        order (placement_lines; Open MPI maps it with --map-by seq), also on
        the base job's nodes alone when it spans several of them (the job's
        own startup then, environment unchanged), and the base node's
        CUDA_VISIBLE_DEVICES is not forwarded to the satellites' ranks.
        """
        spans = bool(placement) and len(set(placement)) > 1
        if not self.satellites and not spans:
            return [], None
        path = os.path.join(str(run_dir), f"hosts.seg{segment:02d}")
        if placement:
            lines = placement_lines(placement, self.flavor)
        else:
            lines = hostfile_lines(self.launch_hosts(reserve), self.flavor)
        with open(path, "w") as f:
            f.write("\n".join(lines) + "\n")
        mapped = ["--map-by", "seq"] if placement and self.flavor == "openmpi" else []
        if not self.satellites:
            return (["--hostfile", path] + mapped if self.flavor == "openmpi" else ["-f", path]), None
        # the job step's variables go (they would select Slurm's launcher), the site's PMIx settings stay
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("SLURM_", "SLURMD_", "PMI_", "OMPI_MCA_plm", "OMPI_MCA_ras"))
               and not (k.startswith("PMIX_") and not k.startswith("PMIX_MCA_"))}
        if self.flavor == "openmpi":
            opts = ["--hostfile", path] + mapped
            prefix = mpi_prefix()
            if prefix:
                opts += ["--prefix", prefix]      # remote daemons from the same installation, no modules needed
            # every remote daemon started from this node (Open MPI 4: plm_rsh, 5: PRRTE's plm_ssh)
            env["OMPI_MCA_plm_rsh_no_tree_spawn"] = "1"
            env["PRTE_MCA_plm_ssh_no_tree_spawn"] = "1"
            # with GPU ranks on the satellites each node shows its own GPUs: the base node's list stays home
            forwarded = ("PATH", "LD_LIBRARY_PATH", "PYTHONPATH", "OMP_NUM_THREADS") + \
                (() if placement else ("CUDA_VISIBLE_DEVICES",))
            names = [var for var in forwarded if var in env]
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


def pool(say=print, env=None, run_dir=None, gpus=0):
    """A SlurmPool when the run is inside a SLURM job with the scheduler tools; else None.

    gpus: the GPUs the job holds per node, for GPU-node growth (SlurmPool)."""
    env = os.environ if env is None else env
    if not env.get("SLURM_JOB_ID"):
        return None
    p = SlurmPool(env=env, say=say, run_dir=run_dir, gpus=gpus) if gpus else SlurmPool(env=env, say=say,
                                                                                      run_dir=run_dir)
    return p if p.active else None
