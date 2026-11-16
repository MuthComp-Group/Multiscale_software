#!/usr/bin/env python3
"""Unit tests for elastic.py against a fake SLURM.

The fake answers scontrol (hostnames and the node table), sinfo, sbatch,
squeue, scancel, ssh and mpirun the way a cluster would, so the pool's grow
(whole idle nodes first, then spare cores of partly used nodes), refuse,
ssh-check, shrink, blacklist and launch paths run without a scheduler. Also covered: the job's end from
squeue (allocation.JobEnd, with a fake clock), the developer switch
--no-grow, the fixed schedule's slot planning, and the
`python -m mscouple.allocation` dry run. Standard library only:

    python -m unittest discover mscouple/tests
"""

import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from mscouple import allocation, elastic, launch  # noqa: E402

ENV = {"SLURM_JOB_ID": "100", "SLURM_JOB_PARTITION": "work", "SLURM_JOB_NODELIST": "g01",
       "SLURM_TASKS_PER_NODE": "8", "SLURM_JOB_ACCOUNT": "lab"}


def node_line(name, state="IDLE", cores=64, alloc=0, gpus=0, used_gpus=0, threads=1, partitions="work",
              real_mb=256000, alloc_mb=0, reason="none", features="ib_hdr", restricted=""):
    """One `scontrol -o show node` line."""
    cpus = cores * threads
    gres = f"gpu:a100:{gpus}(S:0-1)" if gpus else "(null)"
    used = f"gpu:a100:{used_gpus}(IDX:0)" if gpus else "gpu:0"
    cfg = f"cpu={cpus},mem={real_mb}M,billing={cpus}" + (f",gres/gpu={gpus}" if gpus else "")
    allocated = (f"cpu={alloc},mem={alloc_mb}M" + (f",gres/gpu={used_gpus}" if used_gpus else "")) if alloc else ""
    return (f"NodeName={name} Arch=x86_64 CoresPerSocket={cores // 2} CPUAlloc={alloc} CPUEfctv={cpus} "
            f"CPUTot={cpus} CPULoad=0.00 Gres={gres} GresUsed={used} NodeAddr={name} NodeHostName={name} "
            f"AvailableFeatures={features} ActiveFeatures={features} "
            + (f"RestrictedCoresPerGPU={restricted} " if restricted else "")
            + f"OS=Linux 4.18.0 #1 SMP RealMemory={real_mb} AllocMem={alloc_mb} Sockets=2 Boards=1 "
            f"State={state} ThreadsPerCore={threads} Partitions={partitions} CfgTRES={cfg} "
            f"AllocTRES={allocated} Reason={reason} [root@2026-10-14T00:00:00]")


class FakeSlurm:
    def __init__(self, idle=("c01", "c02", "c03"), cores=64, starts=True, ssh=True, mpi="Open MPI",
                 left="1:30:00", end="2026-09-25T18:00:00", announce_dir=None, mixed=(), others=(),
                 config="SchedulerType = sched/backfill\n", job_text="JobId=100 Features=(null)\n",
                 pending=(), reason="Priority"):
        self.idle, self.cores, self.starts, self.ssh, self.mpi = list(idle), cores, starts, ssh, mpi
        self.mixed = dict(mixed)                # partly used CPU nodes: name -> free cores
        self.others = list(others)              # further node lines (GPU nodes, flagged states, ...)
        self.config, self.job_text = config, job_text    # scontrol show config / show job of the parent
        self.pending = set(pending)             # nodes a satellite naming them would wait for
        self.reason = reason                    # squeue's pending reason
        self.left, self.end = left, end         # the parent job's time left and end (squeue %L, %e)
        self.announce_dir = announce_dir        # where a started satellite writes its start file
        self.calls, self.jobs, self.cancelled, self.next_job = [], {}, [], 200

    def free_cores(self, name):
        if name in self.idle:
            return self.cores
        return self.mixed.get(name, 0)

    def node_table(self):
        lines = [node_line(n, cores=self.cores) for n in self.idle]
        lines += [node_line(n, "MIXED", self.cores, alloc=self.cores - free, alloc_mb=1000)
                  for n, free in self.mixed.items()]
        return "\n".join(lines + self.others) + "\n"

    def option(self, args, name):
        return next((a.split("=", 1)[1] for a in args if a.startswith(name + "=")), None)

    def status_queries(self, job):
        """The squeue calls that asked for satellite `job`'s state."""
        return [a for a in self.calls if a[0] == "squeue" and job in a[a.index("-j") + 1].split(",")]

    def __call__(self, args, timeout=30):
        self.calls.append(args)
        tool = args[0]
        if tool == "scontrol":
            if args[1:] == ["-o", "show", "node"]:
                return self.node_table()
            if args[1:] == ["show", "config"]:
                return self.config
            if args[1:3] == ["show", "job"]:
                return self.job_text
            return "\n".join(args[3].split(",")) + "\n"
        if tool == "sinfo":
            if "--version" in args:
                return "slurm 23.11\n"
            return "".join(f"{n} {self.cores}\n" for n in self.idle)
        if tool == "mpirun":
            return f"mpirun ({self.mpi}) 4.1.5\n"
        if tool == "sbatch":
            job = str(self.next_job)
            self.next_job += 1
            # every satellite names its nodes; Slurm spreads --ntasks over them, at least one each
            names, left = self.option(args, "--nodelist").split(","), int(self.option(args, "--ntasks"))
            starts = self.starts and not (set(names) & self.pending)
            counts = []
            for i, name in enumerate(names):
                take = min(self.free_cores(name), left - (len(names) - i - 1))
                counts.append(take)
                left -= take
            nodes = names if starts else []
            if starts:
                for name, take in zip(names, counts):
                    if name in self.idle:
                        self.idle.remove(name)
                    else:
                        self.mixed[name] -= take
            tasks = ",".join(map(str, counts))
            self.jobs[job] = ("RUNNING" if starts else "PENDING", ",".join(nodes), args)
            if starts and self.announce_dir:
                pathlib.Path(self.announce_dir, f"satellite.{job}.nodes").write_text(
                    f"{','.join(nodes)} {tasks} {tasks}\n")
            return f"{job}\n"
        if tool == "squeue":
            job = args[args.index("-j") + 1]
            if args[-1] == "%L":
                return f"{self.left}\n"
            if args[-1] == "%L|%e":
                return f"{self.left}|{self.end}\n" if job == ENV["SLURM_JOB_ID"] else ""
            lines = []
            for one in job.split(","):
                state, nodes, _ = self.jobs[one]
                # as squeue prints '%i|%T|%N|%r': a pending job's node list is empty
                lines.append(f"{one}|{state}|{nodes}|{self.reason if state == 'PENDING' else 'None'}")
            return "\n".join(lines) + "\n"
        if tool == "scancel":
            self.cancelled.append(args[1])
            return ""
        if tool == "ssh":
            return "ok\n" if self.ssh else ""
        return ""


def make_pool(fake, run_dir=None):
    clock = [0.0]

    def sleep(dt):
        clock[0] += dt
    return elastic.SlurmPool(env=ENV, runner=fake, clock=lambda: clock[0], sleep=sleep,
                             say=lambda msg: None, run_dir=run_dir), clock


class ElasticTests(unittest.TestCase):
    def test_base_allocation_and_idle_ceiling(self):
        pool, _ = make_pool(FakeSlurm())
        self.assertTrue(pool.active)
        self.assertEqual(pool.base, [("g01", 8)])
        self.assertEqual(pool.held_slots(), 8)
        self.assertEqual(pool.reachable_slots(), 8 + 3 * 64)

    def test_acquire_rounds_up_to_whole_idle_nodes(self):
        fake = FakeSlurm()
        pool, _ = make_pool(fake)
        self.assertEqual(pool.acquire(70), 128)
        self.assertEqual(pool.held_slots(), 136)
        args = fake.jobs["200"][2]
        for flag in ("--nodes=2", "--nodelist=c01,c02", "--ntasks=128", "--partition=work",
                     "--account=lab", "--time=1:30:00", "--no-requeue"):
            self.assertIn(flag, args)
        self.assertNotIn("--exclusive", args)              # Palmetto 2 refuses it; every slot keeps the node
        self.assertTrue(any(a.startswith("--wrap=") and "squeue -h -j 100" in a for a in args))

    def test_acquisition_bound_until_the_first_ssh_check(self):
        # P1.1: the longest an acquisition can block is the grace period, plus the ssh check of a
        # first satellite; the manager passes it to the controller until one is measured
        pool, _ = make_pool(FakeSlurm())
        grace = elastic.GRACE_S + 2 * elastic.BF_INTERVAL_S              # backfill with Slurm's defaults
        self.assertEqual(pool.grace_s, grace)
        self.assertEqual(pool.acquisition_bound_s(), grace + 2 * elastic.SSH_CHECK_S)   # late file, ssh check
        self.assertEqual(elastic.acquisition_bound_s(), pool.acquisition_bound_s())
        self.assertEqual(pool.acquire(10), 64)
        self.assertEqual(pool.acquisition_bound_s(), grace + elastic.SSH_CHECK_S)

    def test_pending_satellite_is_cancelled_and_backs_off(self):
        fake = FakeSlurm(starts=False)
        pool, clock = make_pool(fake)
        self.assertEqual(pool.acquire(10), 0)
        self.assertEqual(fake.cancelled, ["200"])
        self.assertEqual(pool.held_slots(), 8)
        self.assertEqual(pool.reachable_slots(), 8)       # idle nodes withheld during the backoff
        clock[0] += elastic.BACKOFF_S + 1
        self.assertEqual(pool.reachable_slots(), 8 + 2 * 64)  # the node it pended on is not offered again

    def test_unreachable_satellite_disables_growth(self):
        fake = FakeSlurm(ssh=False)
        pool, _ = make_pool(fake)
        self.assertEqual(pool.acquire(10), 0)
        self.assertEqual(fake.cancelled, ["200"])
        self.assertFalse(pool.active)
        self.assertEqual(pool.reachable_slots(), 8)

    def test_release_keeps_enough_slots_newest_first(self):
        fake = FakeSlurm()
        pool, clock = make_pool(fake)
        pool.acquire(64)
        clock[0] += elastic.SLURM_POLL_S
        pool.acquire(64)
        self.assertEqual(pool.held_slots(), 136)
        self.assertEqual(pool.release(keep=70), 64)
        self.assertEqual(fake.cancelled, ["201"])
        self.assertEqual(pool.release(keep=70), 0)
        pool.close()
        self.assertEqual(fake.cancelled, ["201", "200"])

    def test_launch_uses_hostfile_and_drops_slurm_environment(self):
        fake = FakeSlurm()
        pool, _ = make_pool(fake)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(pool.launch(tmp, 0), ([], None))     # base job alone: unchanged launch
            pool.acquire(64)
            os.environ["SLURM_JOB_ID"] = "100"
            try:
                opts, env = pool.launch(tmp, 1)
            finally:
                del os.environ["SLURM_JOB_ID"]
            self.assertEqual(opts[:2], ["--hostfile", os.path.join(tmp, "hosts.seg01")])
            self.assertEqual(pathlib.Path(opts[1]).read_text().split("\n")[:2], ["g01 slots=8", "c01 slots=64"])
            self.assertNotIn("SLURM_JOB_ID", env)

    def test_hostfile_keeps_the_managers_core_free_on_the_first_node(self):
        pool, _ = make_pool(FakeSlurm())
        pool.acquire(64)
        self.assertEqual(pool.launch_hosts(), [("g01", 8), ("c01", 64)])
        self.assertEqual(pool.launch_hosts(reserve=1), [("g01", 7), ("c01", 64)])
        with tempfile.TemporaryDirectory() as tmp:
            opts, _ = pool.launch(tmp, 3, reserve=1)
            self.assertEqual(pathlib.Path(opts[1]).read_text().split("\n")[:2], ["g01 slots=7", "c01 slots=64"])

    def test_hydra_hostfile_syntax(self):
        self.assertEqual(elastic.hostfile_lines([("g01", 8)], "hydra"), ["g01:8"])
        pool, _ = make_pool(FakeSlurm(mpi="HYDRA build details"))
        self.assertEqual(pool.flavor, "hydra")

    def test_blacklisted_host_loses_its_satellite_and_is_never_offered_again(self):
        fake = FakeSlurm(idle=("c01", "c02", "c03"))
        pool, _ = make_pool(fake)
        pool.acquire(100)                                  # two nodes in one satellite: c01, c02
        self.assertEqual(pool.satellite_hosts(), ["c01", "c02"])
        fake.idle.append("c02")                            # the scheduler would list it idle again
        self.assertEqual(pool.blacklist("c02"), 128)
        self.assertEqual(fake.cancelled, ["200"])
        self.assertEqual((pool.satellites, pool.held_slots()), ([], 8))
        self.assertNotIn("c02", [h for h, _ in pool.idle_nodes()])        # from the cached scan
        pool._scan = (None, pool._scan[1])
        self.assertEqual([h for h, _ in pool.idle_nodes()], ["c03"])      # nor after a new one
        self.assertEqual(pool.blacklist("g01"), 0)          # a base host stays
        self.assertEqual(pool.held_slots(), 8)

    def test_outside_slurm_there_is_no_pool(self):
        self.assertIsNone(elastic.pool(env={}))


class SlurmPacingTests(unittest.TestCase):
    """Scheduler calls in loops at least SLURM_POLL_S apart, as Palmetto 2 asks; no --exclusive."""

    def test_start_file_ends_the_wait_without_polling_squeue(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeSlurm(announce_dir=tmp)
            pool, clock = make_pool(fake, run_dir=tmp)
            self.assertEqual(pool.acquire(10), 64)
            self.assertEqual(fake.status_queries("200"), [])           # the file answered, not squeue
            self.assertLess(clock[0], elastic.GRACE_S)
            wrap = next(a for a in fake.jobs["200"][2] if a.startswith("--wrap="))
            self.assertIn(os.path.join(os.path.abspath(tmp), "satellite."), wrap)
            self.assertIn(f"sleep {elastic.SLURM_POLL_S:.0f}", wrap)   # the parent checked once a minute
            pool.close()
            self.assertFalse(pathlib.Path(tmp, "satellite.200.nodes").exists())

    def test_start_file_the_filesystem_shows_late_falls_back_to_one_squeue(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeSlurm()                                          # running, but no file seen
            pool, clock = make_pool(fake, run_dir=tmp)
            self.assertEqual(pool.acquire(10), 64)
            self.assertEqual(len(fake.status_queries("200")), 1)
            self.assertGreaterEqual(clock[0], elastic.GRACE_S)

    def test_pending_satellite_is_asked_about_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeSlurm(starts=False)
            pool, _ = make_pool(fake, run_dir=tmp)
            self.assertEqual(pool.acquire(10), 0)
            self.assertEqual((len(fake.status_queries("200")), fake.cancelled), (1, ["200"]))

    def test_satellite_script_runs_under_sh(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, "run dir")                      # a space to quote
            os.mkdir(run_dir)
            pool, _ = make_pool(FakeSlurm(), run_dir=run_dir)
            script = pool.satellite_script().split("; while ")[0]      # the announcement alone
            outside = {k: v for k, v in os.environ.items() if k != "SLURMD_NODENAME"}   # no batch host named
            subprocess.run(["sh", "-c", script], check=True, timeout=30,
                           env=dict(outside, SLURM_JOB_ID="321", SLURM_JOB_NODELIST="c[01-02]",
                                    SLURM_TASKS_PER_NODE="20,15", SLURM_JOB_CPUS_PER_NODE="40,30"))
            self.assertEqual(pathlib.Path(run_dir, "satellite.321.nodes").read_text(), "c[01-02] 20,15 40,30 0\n")
            self.assertFalse(pathlib.Path(run_dir, "satellite.321.tmp").exists())

    def test_acquisitions_are_a_minute_apart(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeSlurm(announce_dir=tmp)                          # each satellite starts at once
            pool, clock = make_pool(fake, run_dir=tmp)
            self.assertEqual(pool.acquire(10), 64)
            before = len(fake.calls)
            self.assertEqual(pool.acquire(10), 0)                       # too soon: no scheduler call at all
            self.assertEqual(len(fake.calls), before)
            clock[0] += elastic.SLURM_POLL_S
            self.assertEqual(pool.acquire(10), 64)

    def test_node_scan_is_cached_for_a_minute(self):
        fake = FakeSlurm(mixed={"c10": 20})
        pool, clock = make_pool(fake)
        scans = lambda: [a for a in fake.calls if a[:4] == ["scontrol", "-o", "show", "node"]]   # noqa: E731
        pool.reachable_slots()
        pool.spare_nodes()
        clock[0] += elastic.SLURM_POLL_S - 1
        pool.reachable_slots()
        self.assertEqual(len(scans()), 1)
        clock[0] += 1
        pool.reachable_slots()
        self.assertEqual(len(scans()), 2)


class SpareCoreTests(unittest.TestCase):
    """Whole idle nodes first, then spare cores of partly used nodes (owner decision of 2026-10-14)."""

    def test_whole_idle_nodes_are_preferred_over_spare_cores(self):
        fake = FakeSlurm(idle=("c01",), mixed={"c10": 40})
        pool, _ = make_pool(fake)
        self.assertEqual(pool.reachable_slots(), 8 + 64 + 40)
        self.assertEqual(pool.acquire(30), 64)
        args = fake.jobs["200"][2]
        for flag in ("--nodes=1", "--nodelist=c01", "--ntasks=64"):
            self.assertIn(flag, args)
        self.assertEqual(fake.cancelled, ["201"])                              # the spare-core alternative
        self.assertEqual([s["kind"] for s in pool.satellites], ["whole"])

    def test_whole_nodes_then_spare_cores_cover_the_need_in_one_acquisition(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeSlurm(idle=(), mixed={"c10": 40, "c11": 30}, announce_dir=tmp,
                             others=[node_line("c05", "IDLE", cores=32)])
            fake.idle = ["c05"]                                                 # a 32-core idle node
            fake.cores = 32
            pool, _ = make_pool(fake, run_dir=tmp)
            self.assertEqual(pool.acquire(64), 64)
            whole, spare = fake.jobs["200"][2], fake.jobs["201"][2]
            self.assertIn("--nodelist=c05", whole)
            for flag in ("--nodelist=c10", "--ntasks=32"):
                self.assertIn(flag, spare)
            self.assertEqual([s["kind"] for s in pool.satellites], ["whole", "spare"])
            self.assertEqual(pool.launch_hosts(), [("g01", 8), ("c05", 32), ("c10", 32)])

    def test_one_satellite_of_two_failing_keeps_the_other(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeSlurm(idle=("c01",), mixed={"c10": 40}, announce_dir=tmp, pending=("c10",))
            pool, clock = make_pool(fake, run_dir=tmp)
            self.assertEqual(pool.acquire(100), 64)                             # the whole node; c10 pends
            self.assertEqual(fake.cancelled, ["201"])
            self.assertEqual(pool.backoff_until, 0.0)                            # something was gained

    def test_whole_nodes_are_named_so_no_idle_gpu_node_is_taken(self):
        fake = FakeSlurm(idle=("c01",), others=[node_line("g10", "IDLE", gpus=2), node_line("au1", "IDLE", gpus=8)])
        pool, _ = make_pool(fake)
        self.assertEqual(pool.idle_nodes(), [("c01", 64)])
        pool.acquire(10)
        self.assertIn("--nodelist=c01", fake.jobs["200"][2])

    def test_satellites_keep_to_the_base_jobs_fabric(self):
        others = [node_line("g01", "ALLOCATED", alloc=64, gpus=2, used_gpus=1, features="gpu,ib_hdr"),
                  node_line("c05", "IDLE", features="ib_fdr"), node_line("c06", "IDLE", features="ib_hdr,avx512")]
        fake = FakeSlurm(idle=(), others=others, job_text="JobId=100 Features=[ib_fdr|ib_hdr|eth25] Reservation=x\n")
        pool, _ = make_pool(fake)
        self.assertEqual(pool.fabrics, ["ib_fdr", "ib_hdr", "eth25"])
        self.assertEqual(pool.idle_nodes(), [("c06", 64)])
        self.assertEqual(pool.fabric, ["ib_hdr"])
        self.assertEqual(elastic.job_fabrics("JobId=7 Features=(null)"), [])

    def test_grace_period_adds_the_sites_backfill_interval(self):
        self.assertEqual(elastic.scheduler_grace_s("SchedulerType = sched/backfill\n"
                                                   "SchedulerParameters = bf_interval=90,bf_continue\n"), 200.0)
        self.assertEqual(elastic.scheduler_grace_s("SchedulerType = sched/backfill\n"), 80.0)
        self.assertEqual(elastic.scheduler_grace_s("SchedulerType = sched/builtin\n"), elastic.GRACE_S)
        pool, _ = make_pool(FakeSlurm(config="SchedulerType = sched/backfill\nSchedulerParameters = bf_interval=60\n"))
        self.assertEqual(pool.grace_s, 140.0)

    def test_pending_reason_is_logged(self):
        said = []
        clock = [0.0]
        pool = elastic.SlurmPool(env=ENV, runner=FakeSlurm(starts=False, reason="Priority"),
                                 clock=lambda: clock[0], sleep=lambda dt: clock.__setitem__(0, clock[0] + dt),
                                 say=said.append)
        self.assertEqual(pool.acquire(10), 0)
        self.assertTrue(any("PENDING, Priority" in line for line in said), said)

    def test_time_limit_follows_the_job_end_without_a_squeue(self):
        fake = FakeSlurm()
        pool, _ = make_pool(fake)
        pool.job_end = mock.Mock(end=mock.Mock(return_value=time.time() + 3600 + 30))
        pool.acquire(10)
        self.assertIn("--time=61", fake.jobs["200"][2])                     # whole minutes rounded up
        self.assertFalse([a for a in fake.calls if a[0] == "squeue" and a[-1] == "%L"])

    def test_restricted_cores_of_gpu_nodes_are_not_offered(self):
        others = [node_line("g20", "MIXED", alloc=34, gpus=2, used_gpus=2, restricted="2(0-3)")]
        pool, _ = make_pool(FakeSlurm(idle=(), others=others))
        self.assertEqual(pool.spare_nodes(), [("g20", 26)])                     # 64 - 34 - 4 restricted
        self.assertEqual(elastic.cpu_list_count("0-3,8,10-11"), 7)

    def test_planned_hosts_counts_a_spare_split(self):
        pool, _ = make_pool(FakeSlurm(idle=(), mixed={"c10": 30, "c11": 20, "c12": 20}))
        self.assertEqual(pool.planned_hosts(64), 3)
        pool2, _ = make_pool(FakeSlurm())
        self.assertEqual(pool2.planned_hosts(64), 1)

    def test_spare_cores_when_no_node_is_idle(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeSlurm(idle=(), mixed={"c10": 40, "c11": 20, "c12": 5}, announce_dir=tmp)
            pool, _ = make_pool(fake, run_dir=tmp)
            self.assertEqual(pool.spare_nodes(), [("c10", 40), ("c11", 20), ("c12", 5)])
            self.assertEqual(pool.reachable_slots(), 8 + 65)
            self.assertEqual(pool.acquire(50), 50)
            args = fake.jobs["200"][2]
            for flag in ("--nodes=2", "--nodelist=c10,c11", "--ntasks=50", "--partition=work"):
                self.assertIn(flag, args)
            self.assertFalse(any(a.startswith(("--ntasks-per-node=", "--mem=")) for a in args))
            self.assertEqual(pool.satellites[0]["kind"], "spare")
            self.assertEqual(pool.launch_hosts(), [("g01", 8), ("c10", 40), ("c11", 10)])
            opts, _ = pool.launch(tmp, 1)
            self.assertEqual(pathlib.Path(opts[1]).read_text().split("\n")[:3],
                             ["g01 slots=8", "c10 slots=40", "c11 slots=10"])

    def test_spare_takes_what_is_needed_from_the_fullest_node(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeSlurm(idle=(), mixed={"c11": 20, "c10": 40}, announce_dir=tmp)
            pool, _ = make_pool(fake, run_dir=tmp)
            self.assertEqual(pool.acquire(30), 30)
            for flag in ("--nodes=1", "--nodelist=c10", "--ntasks=30"):
                self.assertIn(flag, fake.jobs["200"][2])

    def test_spare_cores_short_of_the_need_are_a_partial_grant(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeSlurm(idle=(), mixed={"c10": 12}, announce_dir=tmp)
            pool, _ = make_pool(fake, run_dir=tmp)
            self.assertEqual(pool.acquire(64), 12)
            self.assertIn("--ntasks=12", fake.jobs["200"][2])

    def test_held_and_base_nodes_are_not_offered_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeSlurm(idle=(), mixed={"c10": 40, "g01": 30}, announce_dir=tmp)
            pool, clock = make_pool(fake, run_dir=tmp)
            self.assertEqual(pool.spare_nodes(), [("c10", 40)])        # the base job's node is not offered
            self.assertEqual(pool.acquire(10), 10)
            clock[0] += elastic.SLURM_POLL_S
            self.assertEqual(pool.spare_nodes(), [])                    # c10 is this run's already

    def test_gpu_nodes_offer_cores_only_when_every_gpu_is_in_use(self):
        others = [node_line("g10", "IDLE", gpus=2),                                    # idle GPU node
                  node_line("g11", "MIXED", alloc=16, gpus=2, used_gpus=1),            # a GPU free
                  node_line("g12", "MIXED", alloc=34, gpus=2, used_gpus=2)]            # both GPUs busy
        pool, _ = make_pool(FakeSlurm(idle=(), others=others))
        self.assertEqual(pool.idle_nodes(), [])
        self.assertEqual(pool.spare_nodes(), [("g12", 30)])

    def test_flagged_states_and_other_partitions_are_not_offered(self):
        others = [node_line("c20", "IDLE+PLANNED"), node_line("c21", "MIXED+DRAIN", alloc=10),
                  node_line("c22", "IDLE+RESERVED"), node_line("c23", "IDLE+POWERED_DOWN"),
                  node_line("c24", "DOWN"), node_line("c25", "ALLOCATED", alloc=64),
                  node_line("c26", "IDLE", partitions="other,debug"),
                  node_line("c27", "MIXED", alloc=10, partitions="debug,work")]
        pool, _ = make_pool(FakeSlurm(idle=(), others=others))
        self.assertEqual(pool.idle_nodes(), [])
        self.assertEqual(pool.spare_nodes(), [("c27", 54)])

    def test_slots_are_physical_cores_with_smt(self):
        fake = FakeSlurm(idle=(), others=[node_line("c30", "IDLE", cores=64, threads=2),
                                          node_line("c31", "MIXED", cores=64, threads=2, alloc=28)])
        pool, _ = make_pool(fake)
        self.assertEqual(pool.idle_nodes(), [("c30", 64)])
        self.assertEqual(pool.spare_nodes(), [("c31", 50)])            # (128 - 28) / 2 threads
        fake.idle = []
        plan = pool.plan(64)[0]
        self.assertEqual(plan[0], "whole")
        self.assertIn("--hint=nomultithread", plan[1])

    def test_spare_memory_follows_the_base_job(self):
        env = dict(ENV, SLURM_MEM_PER_NODE="8192", SLURM_CPUS_ON_NODE="8")             # 1024 MB per CPU
        others = [node_line("c40", "MIXED", alloc=24, alloc_mb=256000 - 20480),        # 40 cores, 20 GB free
                  node_line("c41", "MIXED", alloc=60, alloc_mb=1000)]                  # 4 cores, plenty
        pool = elastic.SlurmPool(env=env, runner=FakeSlurm(idle=(), others=others), say=lambda msg: None)
        self.assertEqual(pool.mem_per_cpu, 1024)
        self.assertEqual(pool.spare_nodes(), [("c40", 20), ("c41", 4)])
        self.assertIn("--mem-per-cpu=1024", pool.plan(10)[0][1])
        self.assertEqual(elastic.base_mem_per_cpu(dict(ENV, SLURM_MEM_PER_CPU="2000")), 2000)
        self.assertIsNone(elastic.base_mem_per_cpu(ENV))

    def test_spare_satellite_without_announced_tasks_is_cancelled(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeSlurm(idle=(), mixed={"c10": 40})                # running, but no start file seen
            pool, _ = make_pool(fake, run_dir=tmp)
            self.assertEqual(pool.acquire(10), 0)
            self.assertEqual(fake.cancelled, ["200"])
            self.assertEqual(pool.held_slots(), 8)

    def test_parse_nodes_stops_at_free_text(self):
        line = node_line("c50", "MIXED", alloc=4, reason="State=IDLE in the text CPUAlloc=0")
        fields = elastic.parse_nodes(line + "\n\n")[0]
        self.assertEqual((fields["NodeName"], fields["State"], fields["CPUAlloc"]), ("c50", "MIXED", "4"))
        self.assertEqual(elastic.gpu_count("cpu=64,gres/gpu=2"), 2)
        self.assertEqual(elastic.gpu_count("", "gpu:a100:1(IDX:0)"), 1)
        self.assertEqual(elastic.gpu_count("cpu=64", "(null)"), 0)

    def test_open_mpi_launch_names_its_prefix_and_spawns_from_the_first_node(self):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = pathlib.Path(tmp, "ompi", "bin")
            bin_dir.mkdir(parents=True)
            (bin_dir / "mpirun").write_text("")
            self.assertIsNone(elastic.mpi_prefix(str(bin_dir / "mpirun")))     # no daemon there: no --prefix
            (bin_dir / "orted").write_text("")
            pool, _ = make_pool(FakeSlurm())
            pool.acquire(64)
            with mock.patch.object(elastic.shutil, "which", return_value=str(bin_dir / "mpirun")):
                opts, env = pool.launch(tmp, 1)
            self.assertEqual(opts[opts.index("--prefix") + 1], os.path.realpath(os.path.join(tmp, "ompi")))
            self.assertEqual((env["OMPI_MCA_plm_rsh_no_tree_spawn"], env["PRTE_MCA_plm_ssh_no_tree_spawn"]),
                             ("1", "1"))


class StubPool:
    def __init__(self, held, idle, gain):
        self.held, self.idle, self.gain, self.satellites = held, idle, gain, []

    def held_slots(self):
        return self.held

    def reachable_slots(self):
        return self.held + self.idle

    def acquire(self, slots, wait_s=None, stop=None, need_s=None):
        self.held += self.gain
        self.satellites.append(dict(job="s", hosts=[("c01", self.gain)]))
        return self.gain


class ManagerCeilingTests(unittest.TestCase):
    def manager(self, tmp, pool):
        from mscouple.manager import Manager
        peers = [dict(name="md", ranks=7, malleable=True, args=["-in", "in.md"]),
                 dict(name="dpd", ranks=1, args=["-in", "in.dpd"])]
        with contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(allocation, "allowed_cores", return_value=[]):
            m = Manager(peers, tmp)
        m.say = lambda msg: None
        m.pool = pool
        self.addCleanup(m.records.close)
        self.addCleanup(m.log.close)
        return m

    def test_controller_sees_idle_nodes_and_pick_is_clipped_to_what_started(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = self.manager(tmp, StubPool(held=8, idle=128, gain=64))
            self.assertEqual(m.held_ceiling(), 7)
            self.assertEqual(m.reachable_ceiling(), 135)
            self.assertEqual(m.secure_slots(100), 71)          # one node started, not two
            self.assertEqual(m.held_ceiling(), 71)

    def test_failed_grow_keeps_the_held_ceiling(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = self.manager(tmp, StubPool(held=8, idle=64, gain=0))
            self.assertEqual(m.secure_slots(40), 7)


def quiet_manager(case, tmp, grow=True, pool=None, detect=None, md_ranks=7, cores=()):
    """A Manager built inside the fake SLURM job ENV, with elastic.pool replaced; logs to manager.log only.

    md_ranks is the malleable peer's -np (None for -np auto); cores stands in
    for allocation.allowed_cores() (none: the manager is not pinned).
    """
    from mscouple.manager import Manager
    peers = [dict(name="md", ranks=md_ranks, malleable=True, args=["-in", "in.md"]),
             dict(name="dpd", ranks=1, args=["-in", "in.dpd"])]
    factory = mock.Mock(return_value=pool)
    patches = [mock.patch.dict(os.environ, ENV), mock.patch.object(elastic, "pool", factory),
               mock.patch.object(allocation, "allowed_cores", return_value=[list(c) for c in cores])]
    if detect is not None:
        patches.append(mock.patch.object(allocation, "detect", return_value=detect))
    with contextlib.ExitStack() as stack, contextlib.redirect_stdout(io.StringIO()):
        for patch in patches:
            stack.enter_context(patch)
        m = Manager(peers, tmp, grow=grow)

    def say(msg):
        m.log.write(msg + "\n")
        m.log.flush()
    m.say = say
    case.addCleanup(m.records.close)
    case.addCleanup(m.log.close)
    return m, factory


class GrowthSwitchTests(unittest.TestCase):
    """--no-grow: a SLURM run keeps the job's slots; no pool, no satellites."""

    def test_no_grow_leaves_the_pool_unset_inside_slurm(self):
        with tempfile.TemporaryDirectory() as tmp:
            m, factory = quiet_manager(self, tmp, grow=False, pool=StubPool(held=8, idle=128, gain=64))
            factory.assert_not_called()
            self.assertIsNone(m.pool)
            self.assertTrue(m.batch)
            self.assertEqual((m.held_ceiling(), m.reachable_ceiling()), (7, 7))
            self.assertIn("growth off (--no-grow)", (pathlib.Path(tmp) / "manager.log").read_text())

    def test_growth_is_on_by_default_inside_slurm(self):
        stub = StubPool(held=8, idle=128, gain=64)
        stub.partition, stub.flavor = "work", "openmpi"
        with tempfile.TemporaryDirectory() as tmp:
            m, factory = quiet_manager(self, tmp, grow=True, pool=stub)
            factory.assert_called_once()
            self.assertIs(m.pool, stub)
            self.assertEqual(m.reachable_ceiling(), 135)

    def test_command_line_switch(self):
        exe = sys.executable
        line = ["-np", "auto", exe, "-in", "in.md", ":", "-np", "1", exe, "-k", "on", "g", "1", "-in", "in.dpd"]
        options, mpirun, _ = launch.parse(["--no-grow", "--bind-to", "core"] + line)
        self.assertFalse(options["grow"])
        self.assertEqual(mpirun, ["--bind-to", "core"])     # the switch takes no value
        self.assertTrue(launch.parse(line)[0]["grow"])


class FixedScheduleSlotTests(unittest.TestCase):
    """A --ranks-at count above the slots held (the loop itself: test_manager.py)."""

    def test_with_a_pool_the_count_waits_for_an_acquisition(self):
        with tempfile.TemporaryDirectory() as tmp:
            stub = StubPool(held=8, idle=128, gain=64)
            stub.partition, stub.flavor = "work", "openmpi"
            m, _ = quiet_manager(self, tmp, pool=stub)
            self.assertEqual(m.plan_fixed_count(40, 5), (5, None))
            self.assertEqual(m.plan_fixed_count(40, 100), (7, 100))   # launch at held unless acquired
            self.assertEqual(m.fixed_growth(40, 100), 71)              # one node started, not two
            self.assertEqual(stub.held, 72)

    def test_batch_allocation_without_a_pool_lowers_the_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            m, _ = quiet_manager(self, tmp, grow=False)
            self.assertEqual(m.plan_fixed_count(40, 100), (7, None))
            self.assertIn("that boundary uses 7", (pathlib.Path(tmp) / "manager.log").read_text())

    def test_outside_a_batch_system_the_developer_count_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            m, _ = quiet_manager(self, tmp, detect=dict(source="node topology", total=8, first_node=8, nodes=1))
            self.assertIsNone(m.pool)
            self.assertEqual(m.plan_fixed_count(40, 12), (12, None))


class JobEndTests(unittest.TestCase):
    """The job's end from squeue: parsing, preference, caching and fallbacks, on a fake clock."""

    def make(self, answers, env=ENV, poll_s=60.0):
        clock, calls = [1000.0], []

        def runner(args, timeout=30):
            calls.append(args)
            return answers.pop(0) if answers else ""
        return allocation.JobEnd(env=env, runner=runner, clock=lambda: clock[0], poll_s=poll_s), clock, calls

    def test_durations(self):
        cases = {"45": 2700, "3:04": 184, "2:03:04": 7384, "1-02:03:04": 93784, "1-02": 93600,
                 "1-02:03": 93780, "0:00": 0}
        for text, seconds in cases.items():
            self.assertEqual(allocation.parse_slurm_duration(text), seconds, text)
        for text in ("", "UNLIMITED", "NOT_SET", "INVALID", "x", "1-", "1:2:3:4", "N/A"):
            self.assertIsNone(allocation.parse_slurm_duration(text), text)
        stamp = allocation.parse_slurm_time("2026-09-25T18:00:00")
        self.assertEqual(time.localtime(stamp)[:6], (2026, 9, 25, 18, 0, 0))
        self.assertIsNone(allocation.parse_slurm_time("Unknown"))

    def test_time_left_is_preferred_and_cached(self):
        job_end, clock, calls = self.make(["1:00:00|2030-01-01T00:00:00\n", "0:30:00|x\n"])
        self.assertEqual(job_end.end(), 1000.0 + 3600)
        self.assertEqual(job_end.source, "squeue %L")
        self.assertEqual(calls[0], ["squeue", "-h", "-j", "100", "-o", "%L|%e"])
        clock[0] += 59.0
        self.assertEqual(job_end.end(), 4600.0)             # cached: squeue asked once a minute
        self.assertAlmostEqual(job_end.left(), 3541.0)
        self.assertEqual(len(calls), 1)
        clock[0] += 1.0                                     # a limit shortened by scontrol update
        self.assertEqual(job_end.end(), 1060.0 + 1800)
        self.assertEqual(len(calls), 2)

    def test_end_time_fallback_failures_and_no_limit(self):
        job_end, clock, _ = self.make(["UNLIMITED|2026-09-25T18:00:00\n", "", "UNLIMITED|Unknown\n"], poll_s=0.0)
        self.assertEqual(job_end.end(), allocation.parse_slurm_time("2026-09-25T18:00:00"))
        self.assertEqual(job_end.source, "squeue %e")
        kept = job_end.end()                                # squeue failed: the last end is kept
        self.assertEqual(kept, allocation.parse_slurm_time("2026-09-25T18:00:00"))
        self.assertIsNone(job_end.end())                    # no time limit
        self.assertEqual(job_end.source, "no time limit (squeue)")

    def test_environment_stands_in_until_squeue_answers(self):
        env = dict(ENV, SLURM_JOB_END_TIME="5000")
        job_end, _, _ = self.make(["", "0:10:00|x\n"], env=env, poll_s=0.0)
        self.assertEqual((job_end.end(), job_end.source), (5000.0, "SLURM_JOB_END_TIME"))
        self.assertEqual((job_end.end(), job_end.source), (1600.0, "squeue %L"))

    def test_outside_slurm_there_is_no_end(self):
        job_end, _, calls = self.make(["1:00:00|x"], env={})
        self.assertIsNone(job_end.end())
        self.assertIsNone(job_end.left())
        self.assertEqual(calls, [])


class ManagerCoreTests(unittest.TestCase):
    """The manager's own core (P0.3): beyond the node's slots, else one slot the derived start gives up."""

    SLOTS = dict(source="slurm", total=64, first_node=64, nodes=1)

    def test_core_beyond_the_slots_needs_no_reservation(self):
        cores = [[k, k + 32] for k in range(32)] + [[64], [65]]
        slots = dict(self.SLOTS, total=32, first_node=32)
        self.assertEqual(allocation.manager_core(slots, 1, cores), (0, [65]))

    def test_fully_slotted_node_reserves_one_slot_and_the_start_snaps_below(self):
        cores = [[k, k + 64] for k in range(64)]
        self.assertEqual(allocation.manager_core(self.SLOTS, 1, cores), (1, [63, 127]))
        self.assertEqual(allocation.derive(self.SLOTS, 1, None, reserve=1), dict(ceiling=62, start=62))
        self.assertEqual(allocation.derive(self.SLOTS, 1, 63, reserve=1), dict(ceiling=63, start=63))  # -np 63
        two = dict(self.SLOTS, total=128, nodes=2)
        # by-slot placement fills the first node before the second: only the start keeps the core
        self.assertEqual(allocation.derive(two, 1, None, reserve=1), dict(ceiling=127, start=62))
        self.assertEqual((allocation.ceiling_reserve(self.SLOTS, 1), allocation.ceiling_reserve(two, 1)), (1, 0))
        self.assertEqual(allocation.held_ceiling(62, 64 + 64, 1, reserve=1), 126)
        self.assertEqual(allocation.reachable_ceiling(126, 64 * 4, 1, reserve=1), 254)

    def test_unknown_topology_or_too_few_slots_leave_the_manager_unpinned(self):
        self.assertEqual(allocation.manager_core(self.SLOTS, 1, []), (0, None))
        tiny = dict(self.SLOTS, total=2, first_node=2)
        self.assertEqual(allocation.manager_core(tiny, 1, [[0], [1]]), (0, None))

    def test_batch_nodes_in_fill_order(self):
        self.assertEqual(allocation.batch_nodes(dict(ENV, SLURM_TASKS_PER_NODE="64(x2),32")), [64, 64, 32])
        self.assertEqual(allocation.batch_nodes({}), [])

    def test_allowed_cores_group_hyperthreads_by_core(self):
        with tempfile.TemporaryDirectory() as sysfs:
            for cpu, core in ((0, 0), (1, 1), (2, 0), (3, 1), (4, 7)):
                folder = pathlib.Path(sysfs) / f"cpu{cpu}" / "topology"
                folder.mkdir(parents=True)
                (folder / "physical_package_id").write_text("0\n")
                (folder / "core_id").write_text(f"{core}\n")
            self.assertEqual(allocation.allowed_cores(cpus={0, 1, 2, 3, 4, 5}, sysfs=sysfs),
                             [[0, 2], [1, 3], [4], [5]])          # cpu5 has no topology: its own core

    def test_report_matches_a_manager_that_reserves(self):
        cores = [[k] for k in range(8)]
        with tempfile.TemporaryDirectory() as tmp:
            m, _ = quiet_manager(self, tmp, grow=False, md_ranks=None, cores=cores)
            out = allocation.report(env=ENV, fixed_ranks=1, grow=False, runner=FakeSlurm(), topology=lambda: 32,
                                    cores=cores)
            self.assertEqual((out["ceiling"], out["start"]), (m.max_ranks, m.ranks["md"]))
            self.assertEqual((out["ceiling"], out["start"]), (6, 6))           # 8 slots - 1 fixed - 1 manager
            self.assertEqual(out["manager_core"], dict(reserve=1, cpus=[7]))
            self.assertEqual((m.reserve, m.manager_cpus), (1, [7]))
            self.assertIn("manager: pinned to CPU 7, the last core of the first node",
                          (pathlib.Path(tmp) / "manager.log").read_text())


class DryRunTests(unittest.TestCase):
    """python -m mscouple.allocation: what the manager would see and derive."""

    def test_report_inside_a_slurm_job(self):
        out = allocation.report(env=ENV, fixed_ranks=1, runner=FakeSlurm(), topology=lambda: 32, cores=[])
        self.assertEqual(out["detect"], dict(source="slurm", total=8, first_node=8, nodes=1))
        self.assertEqual(out["manager_core"], dict(reserve=0, cpus=None))
        self.assertEqual(out["variables"]["SLURM_TASKS_PER_NODE"], "8")
        self.assertEqual((out["ceiling"], out["start"]), (7, 7))
        pool = out["pool"]
        self.assertTrue(pool["active"])
        self.assertEqual((pool["held_slots"], pool["reachable_slots"]), (8, 8 + 3 * 64))
        self.assertEqual(pool["idle_nodes"], [["c01", 64], ["c02", 64], ["c03", 64]])
        self.assertEqual(pool["spare_nodes"], [])
        self.assertEqual(pool["base_nodes"], [["g01", 8]])
        self.assertEqual((out["held_ceiling"], out["reachable_ceiling"]), (7, 199))
        self.assertEqual(out["job_end"]["source"], "squeue %L")
        self.assertAlmostEqual(out["job_end"]["left_s"], 5400, delta=5)
        json.dumps(out)

    def test_report_matches_the_manager(self):
        with tempfile.TemporaryDirectory() as tmp:
            m, _ = quiet_manager(self, tmp, grow=False)
            out = allocation.report(env=ENV, fixed_ranks=1, grow=False, runner=FakeSlurm(), topology=lambda: 32,
                                    cores=[])
            self.assertEqual((out["ceiling"], out["start"]), (m.max_ranks, m.ranks["md"]))

    def test_report_matches_the_manager_with_a_pool(self):
        with tempfile.TemporaryDirectory() as tmp:
            pool = elastic.SlurmPool(env=ENV, runner=FakeSlurm(), say=lambda msg: None)
            m, _ = quiet_manager(self, tmp, pool=pool)
            self.assertIs(m.pool, pool)
            out = allocation.report(env=ENV, fixed_ranks=1, runner=FakeSlurm(), topology=lambda: 32, cores=[])
            self.assertEqual((out["ceiling"], out["start"]), (m.max_ranks, m.ranks["md"]))
            self.assertEqual((out["held_ceiling"], out["reachable_ceiling"]),
                             (m.held_ceiling(), m.reachable_ceiling()))
            self.assertEqual(out["reachable_ceiling"], 7 + 3 * 64)

    def test_report_honours_an_explicit_start(self):
        # a 16-slot job: -np auto starts at 15, an explicit -np 5 starts at 5, as the manager does
        env = dict(ENV, SLURM_TASKS_PER_NODE="16")
        detect = allocation.detect(env)
        for md_ranks in (None, 5):
            with tempfile.TemporaryDirectory() as tmp:
                m, _ = quiet_manager(self, tmp, grow=False, detect=detect, md_ranks=md_ranks)
                out = allocation.report(env=env, fixed_ranks=1, grow=False, runner=FakeSlurm(),
                                        topology=lambda: 32, requested=md_ranks, cores=[])
                self.assertEqual((out["requested"], out["start"], out["ceiling"]),
                                 (md_ranks, m.ranks["md"], m.max_ranks))
                self.assertEqual(out["node_slots"], m.node_slots)
        self.assertEqual(out["start"], 5)
        out = allocation.report(env=env, fixed_ranks=1, grow=False, runner=FakeSlurm(), topology=lambda: 32,
                                requested=40, cores=[])
        self.assertEqual((out["start"], out["ceiling"]), (40, 40))     # the user's count raises the ceiling

    def test_report_without_growth_or_scheduler(self):
        out = allocation.report(env=ENV, fixed_ranks=2, grow=False, runner=FakeSlurm(), topology=lambda: 32,
                                cores=[])
        self.assertEqual((out["pool"]["active"], out["pool"]["reason"]), (False, "growth off (--no-grow)"))
        self.assertEqual((out["ceiling"], out["start"], out["reachable_ceiling"]), (6, 6, 6))
        out = allocation.report(env={}, fixed_ranks=1, runner=FakeSlurm(), topology=lambda: 32, cores=[])
        self.assertEqual(out["detect"]["source"], "node topology")
        self.assertEqual((out["pool"]["reason"], out["ceiling"]), ("not inside a SLURM job", 31))
        out = allocation.report(env=ENV, runner=lambda args, timeout=30: "", topology=lambda: 32, cores=[])
        self.assertEqual(out["pool"]["reason"], "sinfo does not answer")

    def test_module_entry_point_prints_json(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("SLURM_", "PBS_"))}
        env["PYTHONPATH"] = str(ROOT)
        result = subprocess.run([sys.executable, "-m", "mscouple.allocation", "--fixed-ranks", "1"],
                                capture_output=True, text=True, env=env, cwd=str(ROOT), timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["detect"]["source"], "node topology")
        self.assertEqual(out["ceiling"], max(1, out["detect"]["total"] - 1 - out["manager_core"]["reserve"]))
        self.assertEqual((out["requested"], out["node_slots"]), (None, out["detect"]["first_node"]))
        result = subprocess.run([sys.executable, "-m", "mscouple.allocation", "--np", "3"],
                                capture_output=True, text=True, env=env, cwd=str(ROOT), timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((json.loads(result.stdout)["requested"], json.loads(result.stdout)["start"]), (3, 3))
        result = subprocess.run([sys.executable, "-m", "mscouple.allocation", "--np", "zero"],
                                capture_output=True, text=True, env=env, cwd=str(ROOT), timeout=60)
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
