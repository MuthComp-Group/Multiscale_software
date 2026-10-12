"""Grow and shrink the CPU peer's nodes with idle nodes of the cluster (SLURM).

The user's job reserves a small base allocation: the accelerator node and its
CPU cores. When the controller's balance pick exceeds the slots held, the
manager asks this pool for more. The pool looks for idle nodes in the job's
partition and submits one extra job ("satellite") for whole nodes that may only
start immediately: if it is not running within GRACE_S it is cancelled and the
run continues at the slots it holds. The manager times each acquisition; until
one has granted slots it takes acquisition_bound_s() (the grace period plus the
first satellite's ssh check) as the time a boundary onto new nodes waits for
them. A running satellite only holds its nodes
(its batch script sleeps while the parent job exists, so a crashed manager
cannot leave it behind); the next segment's mpirun places ranks on them from a
hostfile that lists the base nodes first, so the accelerator peer keeps the
first slot of the first node. When the controller releases ranks, satellites
that are no longer needed are cancelled at the boundary and their nodes return
to the cluster.

A launch that spans the base job and satellites cannot use the job's own
srun-based startup, which only reaches the base job's nodes, so the SLURM
variables are removed from mpirun's environment and it starts remote ranks
over ssh. That needs ssh into nodes of one's own jobs, which clusters with
pam_slurm_adopt allow. The first satellite is checked with a non-interactive
ssh before use; if that fails it is cancelled and growth is disabled for the
run.

A segment whose mpirun fails on a launch over satellites is retried without
the host the failure names (blacklist: its satellite is cancelled and the
host is never offered again), or on the base job's nodes alone when no host
is named. A segment the manager terminated as hung is retried on the base
job's nodes without blaming a host, since mpirun then names the nodes of the
ranks the manager's own signal ended.

When the manager keeps a core of the first node for itself (a single-node
base job whose cores all carry slots), the hostfile lists the first node
with one slot less, so mpirun's by-slot placement leaves that core free.

Outside SLURM, or without sbatch/sinfo, the pool is inactive and the run keeps
the slots of its allocation. Standard library only.
"""

import os
import time

from . import allocation

GRACE_S = 20.0            # a satellite not running by then would wait in the queue
IDLE_CACHE_S = 30.0       # sinfo is not called more often than this
BACKOFF_S = 300.0         # after a satellite failed to start, idle nodes are not offered for this long
SSH_TIMEOUT_S = 15


run_cmd = allocation.run_cmd     # stdout of a scheduler command, '' on any failure


def acquisition_bound_s(ssh_checked=False):
    """Longest a satellite acquisition can block the manager, from the pool's declared limits.

    A satellite not running within GRACE_S is cancelled, and the first one
    is also checked with an ssh of at most SSH_TIMEOUT_S (+5 s for the
    command itself). The manager passes this bound to the controller as the
    acquisition time of a boundary onto new nodes until an acquisition was
    measured.
    """
    return GRACE_S + (0.0 if ssh_checked else SSH_TIMEOUT_S + 5.0)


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


def hostfile_lines(hosts, flavor):
    if flavor == "openmpi":
        return [f"{h} slots={n}" for h, n in hosts]
    return [f"{h}:{n}" for h, n in hosts]


class SlurmPool:
    def __init__(self, env=None, runner=run_cmd, clock=time.time, sleep=time.sleep, say=print):
        self.env = dict(os.environ if env is None else env)
        self.runner, self.clock, self.sleep, self.say = runner, clock, sleep, say
        self.job = self.env.get("SLURM_JOB_ID")
        self.partition = self.env.get("SLURM_JOB_PARTITION")
        self.account = self.env.get("SLURM_JOB_ACCOUNT")
        self.cpus_per_task = int(self.env.get("SLURM_CPUS_PER_TASK") or 1)
        per_node = allocation.slurm_slots(self.env) if self.job else []
        names = expand_hostlist(self.env.get("SLURM_JOB_NODELIST"), runner) if self.job else []
        self.base = list(zip(names, per_node)) if len(names) == len(per_node) else []
        self.active = bool(self.job and self.base and runner(["sinfo", "--version"]))
        self.satellites = []      # dict(job, hosts=[(host, slots)])
        self.blacklisted = set()  # hosts a failed segment named; never offered again
        self.ssh_checked = False
        self._idle = (None, [])
        self.backoff_until = 0.0
        self.flavor = mpi_flavor(runner) if self.active else None

    # -- slots -------------------------------------------------------------------

    def held_slots(self):
        return sum(n for _, n in self.base) + sum(n for s in self.satellites for _, n in s["hosts"])

    def idle_nodes(self):
        """[(node, slots)] idle in the job's partition, cached for IDLE_CACHE_S."""
        if not self.active or self.clock() < self.backoff_until:
            return []
        stamp, nodes = self._idle
        if stamp is not None and self.clock() - stamp < IDLE_CACHE_S:
            return nodes
        args = ["sinfo", "-h", "-N", "-t", "idle", "-o", "%N %c"]
        if self.partition:
            args[1:1] = ["-p", self.partition]
        seen, nodes = set(), []
        for line in self.runner(args).splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1].isdigit() and parts[0] not in seen | self.blacklisted:
                seen.add(parts[0])
                nodes.append((parts[0], max(1, int(parts[1]) // self.cpus_per_task)))
        self._idle = (self.clock(), nodes)
        return nodes

    def reachable_slots(self):
        """Slots held plus those of idle nodes: the ceiling the controller may aim at now."""
        return self.held_slots() + sum(n for _, n in self.idle_nodes())

    def acquisition_bound_s(self):
        """acquisition_bound_s for this pool: the ssh check only until a first satellite passed it."""
        return acquisition_bound_s(self.ssh_checked)

    # -- growing -------------------------------------------------------------------

    def remaining_time(self):
        out = self.runner(["squeue", "-h", "-j", self.job, "-o", "%L"]).strip()
        return None if not out or out.upper() in ("UNLIMITED", "NOT_SET", "INVALID") else out

    def satellite_script(self):
        # Hold the nodes while the parent job exists; ranks arrive by ssh.
        return (f"while squeue -h -j {self.job} -o %T 2>/dev/null | grep -q .; do sleep 30; done")

    def acquire(self, slots):
        """Try to add at least `slots` slots from idle nodes now; returns the slots gained."""
        if not self.active or slots <= 0:
            return 0
        idle = sorted(self.idle_nodes(), key=lambda x: -x[1])
        if not idle:
            return 0
        per_node = idle[0][1]
        idle = [x for x in idle if x[1] == per_node]      # one node shape per satellite
        count = min(len(idle), -(-slots // per_node))
        args = ["sbatch", "--parsable", f"--job-name=mscouple-{self.job}", f"--nodes={count}",
                "--exclusive", f"--ntasks-per-node={per_node}", f"--cpus-per-task={self.cpus_per_task}",
                "--output=/dev/null"]
        if self.partition:
            args.append(f"--partition={self.partition}")
        if self.account:
            args.append(f"--account={self.account}")
        left = self.remaining_time()
        if left:
            args.append(f"--time={left}")
        args.append("--wrap=" + self.satellite_script())
        started = self.clock()
        job = self.runner(args).strip().split(";")[0]
        if not job:
            self.backoff_until = self.clock() + BACKOFF_S
            self.say("grow: sbatch refused the satellite job")
            return 0
        state, nodes = "", ""
        while self.clock() - started < GRACE_S:
            out = self.runner(["squeue", "-h", "-j", job, "-o", "%T %N"]).split()
            state, nodes = (out + ["", ""])[:2]
            if state == "RUNNING" and nodes:
                break
            self.sleep(1.0)
        self._idle = (None, [])
        if state != "RUNNING" or not nodes:
            self.runner(["scancel", job])
            self.backoff_until = self.clock() + BACKOFF_S
            self.say(f"grow: satellite {job} for {count} node(s) did not start within {GRACE_S:.0f} s "
                     f"({state or 'unknown'}); cancelled")
            return 0
        hosts = [(h, per_node) for h in expand_hostlist(nodes, self.runner)]
        if not self.ssh_checked:
            host = hosts[0][0]
            if not self.runner(["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={SSH_TIMEOUT_S}",
                                host, "echo", "ok"], timeout=SSH_TIMEOUT_S + 5).strip():
                self.runner(["scancel", job])
                self.active = False
                self.say(f"grow: cannot ssh to {host} in satellite {job}; mpirun could not start ranks "
                         f"there, so growth beyond this job is disabled (the cluster needs ssh into "
                         f"nodes of one's own jobs, e.g. pam_slurm_adopt)")
                return 0
            self.ssh_checked = True
        self.satellites.append(dict(job=job, hosts=hosts))
        gained = sum(n for _, n in hosts)
        self.say(f"grow: satellite {job} running on {nodes} (+{gained} slots) after "
                 f"{self.clock() - started:.1f} s")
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
            self.runner(["scancel", last["job"]])
            self.satellites.pop()
            freed += size
            self.say(f"shrink: cancelled satellite {last['job']}, {size} slots returned to the cluster")
        return freed

    def satellite_hosts(self):
        """Hosts of the satellites held now, in hostfile order."""
        return [h for s in self.satellites for h, _ in s["hosts"]]

    def blacklist(self, host):
        """Stop using a host a failed segment named; returns the slots given up.

        The satellite holding the host is cancelled and the host is never
        offered again. A host of the base job stays (0 slots): the run cannot
        leave its own allocation.
        """
        self.blacklisted.add(host)
        self._idle = (None, [])
        for s in self.satellites:
            if host in (h for h, _ in s["hosts"]):
                self.runner(["scancel", s["job"]])
                self.satellites.remove(s)
                size = sum(n for _, n in s["hosts"])
                self.say(f"blacklist: {host} failed; cancelled satellite {s['job']} ({size} slots)")
                return size
        return 0

    def close(self):
        for s in self.satellites:
            self.runner(["scancel", s["job"]])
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
            for var in ("PATH", "LD_LIBRARY_PATH", "PYTHONPATH", "OMP_NUM_THREADS", "CUDA_VISIBLE_DEVICES"):
                if var in env:
                    opts += ["-x", var]
        else:
            opts = ["-f", path, "-launcher", "ssh"]
        return opts, env


def pool(say=print, env=None):
    """A SlurmPool when the run is inside a SLURM job with the scheduler tools; else None."""
    env = os.environ if env is None else env
    if not env.get("SLURM_JOB_ID"):
        return None
    p = SlurmPool(env=env, say=say)
    return p if p.active else None

