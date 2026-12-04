# Cluster jobs

Build LAMMPS for mscouple on a SLURM cluster and run the Gate A cluster checks
(`REALLOCATION.md`, Plan) on one GPU node. The defaults are Palmetto 2's
(Clemson): the modules in `env.sh`, the partition and GPU type in the
`#SBATCH` lines. For another site, change those, or override them on the
`sbatch` command line.

| File | Role |
|---|---|
| `env.sh` | Modules (`MSC_MODULES`), the venv (`MSC_VENV`) and the modules its Python may come from (`MSC_PYTHON_MODULES`); every job sources it. |
| `setup_venv.sh` | Makes the venv from a Python >= 3.8 it finds (Palmetto 2: the miniforge3 module's), with mpi4py built against the module MPI; `job_build.slurm` runs it when the venv is missing. |
| `job_build.slurm` | `remake_cluster.sh` on any node, no GPU: `lammps/build` and `lammps/build_kk_ampere80` (`KOKKOS_ARCH=AMPERE80`); the CPU build is checked by `check_build.sh`, the GPU build by the check job on its A100. |
| `check_build.sh` | Opens one build the way mscouple does: shared libraries, styles, the fix's collective stop, GPU start-up. |
| `job_check.slurm` | `check.sh` on every core of one A100 node (64 slots; Palmetto 2 refuses `--exclusive`). |
| `check.sh`, `check_report.py` | The Gate A steps and their PASS/FAIL report, `results/check_<job id>/report.txt`. |
| `job_size.slurm`, `size.sh`, `size_report.py`, `size_dpd.in` | E0 sizing: the example channel widened 10x, 4x and 1x at three md counts derived from the slots, plus lever runs (the DPD peer alone, with and without its host-side styles, on one and two GPUs; mode mean); the balance count per width, its limit, and what each lever does to it, `results/size_<job id>/report.txt`. |
| `job_e0.slurm`, `e0.sh`, `e0_report.py` | E0, the static calibration sweep: the example widened 5x at seven md counts chosen by grid shape plus the ceiling as baseline, three seeds as an array job, each run in four same-count segments; noise as the controller measures it, drift, fits and static baselines, `results/e0_<array job id>/`. |
| `job_e1.slurm`, `e1.sh`, `e1_report.py` | E1, the mechanism smoke on `example_couette` as written: a fixed schedule 60 -> 32 -> 60 md ranks on one node, then 60 -> 126 -> 60 growing through satellite jobs, `results/e1_<job id>/`. |
| `job_e3.slurm`, `e3.sh`, `e3_report.py`, `e3_preflight.sh` | E3, the final goal: `example_couette` at 50,000 exchanges (only its run lines scaled), first as the user runs it (`-np auto`, growth on, the controller choosing every count), then the count `-np auto` starts at (62) on one node as the baseline, `results/e3_<job id>/`; its login-node pre-flight. `E3_INPUTS=example_couette_wide` with `E3_EXCHANGES=100000`, `E3_BOUND_MS=150` and `--time=05:15:00` runs the wide case (section 8's lines); with the defaults alone its static run ends at the 75 ms bound. |
| `job_e3_sized.slurm`, `sized_hosts.py` | E3's sized ordinary launch (2026-11-19): `mpirun` alone at 242 md ranks on the GPU node and three CPU nodes reserved from the start, a heterogeneous job (run `plain_sized` of `e3.sh`); submitted with an auto job (section 8, runs after the paper's final read). |
| `e3_replay.py` | The controller of an E3 auto run replayed offline: exactly (every recorded consult through a given code, compared with the run's decision) or in a closed loop (the code's own path and wall time on the run's telemetry, counts it never ran modelled). |
| `queue_survey.sh`, `queue_report.py` | The queue wait of the static jobs E3's growth stands in for: from the login node, probe jobs asking what those static jobs would (one node, and the nodes for the auto run's last count as a heterogeneous job) and exiting when they start; then each probe's wait and the time to solution of auto against each static job, `results/queue_<date>/`. |
| `lib.sh` | What `e0.sh` and `e1.sh` use beside `size.sh`'s parts: executables, provenance, Slurm call spacing, a node-load sampler, one mscouple run with its bound. |
| `job_e4.slurm`, `e4.sh` | E4, GPU-node growth (2026-12-01): `example_couette` with MD on the GPUs of one V100 node and DPD on its cores; `plain` (the ordinary launch, the sizing run) and `auto` (MD grows by whole idle GPU nodes, DPD takes their cores), `results/e4_<job id>/` (section 9). |
| `job_gpu_probe.slurm` | Whether CUDA starts on one named GPU node, layer by layer (2026-12-03): device files, the kernel's device numbers and modules, the driver library alone (with a system-call trace when it fails), the toolkit runtime, Kokkos through the library and the executable (`lib_cuda_probe` in `lib.sh`, also appended to every E4 job's `gpus.txt`); `results/gpu_probe/<node>_<job id>.txt`, one result line per node in `gpuprobe.log` (section 9). |

Palmetto 2 rules behind these steps:
- Login nodes are for editing, git, `module`, `sinfo`, `sacctmgr` and `sbatch`.
  Compiling, installing, testing and AI assistants (Claude Code included) run
  inside a job.
- Keep the clone and the venv in `/home` or `/project` (Indigo, mounted on
  every node); `/scratch` purges files after 30 days.
- Transfers above 100 MB go through the data transfer nodes,
  `hpcdtn01.rcd.clemson.edu` or `hpcdtn02.rcd.clemson.edu`.
- When you poll Slurm, leave at least 60 s between commands.

## 1. Get the code

Branch `cluster-gate-a` holds the code. `main` holds only the release (mscouple/, example_couette/ and lammps/) without cluster/, so clone `cluster-gate-a`.

`<repo>` below is the clone's directory, for example `~/Multiscale_software`
or one under `/project/<group>`. Every script finds its files relative to
itself or to the directory the job was submitted from, so any directory that
every node sees works.

If Palmetto has a GitHub key (`ssh -T git@github.com` greets you):

```bash
git clone --branch cluster-gate-a git@github.com:MuthComp-Group/Multiscale_software.git <repo>
```

Without one, make a bundle on the desktop and copy it through a transfer node:

```bash
git bundle create ~/ms.bundle cluster-gate-a              # desktop, in the repository
scp ~/ms.bundle <user>@hpcdtn01.rcd.clemson.edu:          # desktop
git clone --branch cluster-gate-a ~/ms.bundle <repo>      # Palmetto
```

Either way, check two things:
- `git rev-parse HEAD` prints the desktop's commit.
- `git status --porcelain --untracked-files=no` prints nothing.

Later fixes arrive with `git pull --ff-only`, or with a bundle of the new
commits. Resubmit the build job only when `mscouple/src` or `lammps/` changed.

## 2. Pre-flight on the login node

```bash
cd <repo>
module purge
module load gcc/12.3.0 cuda/12.3.0 openmpi/5.0.1
module list                                                     # all three listed
which g++ mpicxx mpirun nvcc cmake && cmake --version | head -1    # cmake >= 3.16
sinfo -p work1 -N -o '%N %c %G' | grep a100 | head -3           # 64 CPUs per node
sacctmgr -nP show assoc user=$USER format=account | sort -u     # more than one: set --account
sbatch --test-only cluster/job_build.slurm
sbatch --test-only cluster/job_check.slurm
```

If something doesn't match:
- **`module list` drops a module:** load the three in another order and pass
  that to both jobs as `--export=ALL,MSC_MODULES="..."`. Keep Open MPI 5:
  Palmetto's openmpi/4.1.6 has no ssh launcher (`ompi_info | grep "MCA plm"`
  lists only isolated and slurm), so runs built with it cannot grow into
  other nodes; 5.0.1's PRRTE has one (`prte_info | grep "MCA plm"`: ssh).
- **The A100 nodes don't have 64 CPUs:** give the check job
  `--ntasks-per-node=<CPUs>`.
- **Whole A100 nodes are slow to come free** (the check job pends with
  `(Resources)`): a quarter node covers the same Gate A checks, and the
  expected counts follow from the slots (ceiling and start 14, fixed 4 → 2 →
  10 or so). Submit
  `sbatch --ntasks-per-node=16 --mem=32G --time=01:00:00 cluster/job_check.slurm`;
  command-line options override the `#SBATCH` lines.

## 3. Build, then check

A clone built before 2026-10-15 used openmpi/4.1.6. CMake keeps the MPI it
found in each build directory, and `setup_venv.sh` keeps an installed
mpi4py, so move both builds and the venv aside first; the build job then
makes all three against openmpi/5.0.1:

```bash
mv lammps/build lammps/build_ompi416
mv lammps/build_kk_ampere80 lammps/build_kk_ampere80_ompi416
mv ~/venvs/mscouple ~/venvs/mscouple_ompi416
```

```bash
sbatch cluster/job_build.slurm                             # job B
sbatch --dependency=afterok:<B> cluster/job_check.slurm    # job C
squeue -u $USER
```

The first build also makes the venv. Palmetto 2's own `python3` is 3.6, so
`setup_venv.sh` takes the Python of the first module in `MSC_PYTHON_MODULES`
(`cluster/env.sh`) that has one; `build-<B>.out` names it
(`python3 of module ...`). `MSC_PYTHON=<path>` in `--export` overrides the
search.

Once it starts, the build takes up to about an hour and the check about 20-30
minutes. If the build fails, the check never starts: `scancel <C>` and read
`build-<B>.out`.

The venv goes to `~/venvs/mscouple` wherever the clone is. To put it
elsewhere, give both jobs the same `MSC_VENV=<path>` in `--export`.

## 4. Read the result

A good build ends `build-<B>.out` with the `check_build.sh` block of the CPU
build (`== lammps/build`) followed by `done.`. `check_build.sh` stops when
`lmp` or the venv's mpi4py runs on another Open MPI than `mpirun` (a build
or venv left from the previous MPI: step 3). The GPU build is test-run at the
start of the check job, on its A100: `check-<C>.out` opens with the block
`== .../lammps/build_kk_ampere80`.

`cluster/results/check_<C>/report.txt` has one PASS, FAIL, WARN or SKIP line
per check. A pass on a 64-core A100 node has no FAIL and no SKIP, and its notes
show:
- ceiling 62 and start 62: 64 slots, less the GPU rank and the manager's core;
- the fixed schedule 16 → 8 → 45, where the manager moved 46 to the grid
  candidate 45;
- static at 62;
- auto starting at 62, with the null relaunch passed;
- resume continued from its checkpoint;
- every unit test OK, with LammpsStopTests 3 of 3.

Copy the whole directory back, for the record and the desktop comparison. It
is about 25 MB, under the 100 MB that may go through a login node; use
`hpcdtn01.rcd.clemson.edu` for anything larger.

```bash
scp -r <user>@slogin.palmetto.clemson.edu:<repo>/cluster/results/check_<C> cluster/results/   # desktop
```

If a job ended before writing `report.txt`, run
`python3 cluster/check_report.py cluster/results/check_<C>` on the desktop
copy; it needs only the standard library.

## 5. Size the E0 workload

E0 sweeps one workload over grid-good rank counts on one to four nodes
(`REALLOCATION.md`, Minimum cluster experiments). The package example is too
small for that: on a 64-core A100 node its md side already waits for the GPU
side from about 14 md ranks on. `job_size.slurm` widens the example channel in
x and y, 10, 4 and 1 times, so the area and both particle counts grow up to
100 times; z and the physics stay as they are. Each width runs as a static
mscouple run at three md rank counts derived from the job's slots: the md
ceiling, about half and about a quarter of it (60, 30 and 15 on a whole
64-core node).

Widening alone probably does not reach two nodes. It raises the GPU peer's
work with the particle count too. Most of that work is not GPU compute: each
step copies the per-atom arrays between device and host for two styles with
no Kokkos version (the reservoir's dynamic group and its atom-style addforce),
and atom mode's MUI work runs on the GPU rank's one core. So the job also
prices the levers that could raise the balance count, in the same allocation:
- the DPD peer alone (`size_dpd.in`, no coupling) with and without those
  styles and the profile fix;
- the same on two GPUs, when the job has two;
- one coupled run in mode mean.

```bash
sbatch cluster/job_size.slurm   # job S
```

The job takes every core and one A100 of a 64-core node; the script excludes
the 4x and 8x A100 nodes, so it runs on the type E0 will use. It may wait
like the whole-node check did. Once it starts, the runs take about an hour,
the widest first, and each run has its own time bound.

When no such node comes free, a part of a node is enough for sizing:

```bash
sbatch --ntasks-per-node=40 --mem=32G cluster/job_size.slurm   # md counts 36, 18, 9
```

It runs the same steps at the md counts its 38-rank ceiling gives. The
balance count is expected well below 38, so they still bracket it. The cost
is precision, not the answer: other jobs on the node add timing noise, and
the node may be the 56-core type (`report.txt` names it), whose GPU peer is
slower. `--gpus-per-node=a100:2` adds the 2-GPU lever runs, but two free
GPUs on one node are much rarer than one.

`cluster/results/size_<S>/report.txt` holds:
- each coupled run's per-exchange times: the cycle, each peer's active
  service, the GPU peer's LAMMPS timer categories and MUI work, the receive
  work, and the push frame copied to each md rank. Under Kokkos the timer
  categories are not component costs, because device time lands in whichever
  category synchronizes next; G and the balance count use only the totals;
- per width: md's a/n + b, the GPU peer's g0 + g1 n, and the balance count,
  the md rank count above which more ranks no longer help. In atom mode the
  GPU rank copies its whole push frame to every md rank (no MUI spans, P1.2),
  so g1 grows with the width; on several nodes those copies also cross the
  GPU node's network link, which a one-node job cannot see;
- the balance count's limit as the width grows, and the width at which it
  would reach one to four nodes, if it would within twice the widest width;
- the DPD-alone timings, and the balance count at the widest width if the GPU
  peer lost the host-side styles, ran in mode mean, or used two GPUs.

If the job ended before writing `report.txt`, run
`python3 cluster/size_report.py cluster/results/size_<S>` on the copy; it
needs only the standard library.

The directory is about 5 MB; copy it back as in step 4:

```bash
scp -r <user>@slogin.palmetto.clemson.edu:<repo>/cluster/results/size_<S> cluster/results/   # desktop
```

Results (`REALLOCATION.md`, Status 2026-10-14): the balance count stays
inside one node at every width, because widening grows both peers' work
alike. It tends to about 27 md ranks on the 64-core type (job 17166672, the
whole node and two A100s) and about 19 on the 56-core type (job 17180458, 40
cores), whose slower cores make the GPU peer's host work about 1.5 times
longer. E0 therefore runs on one node (step 6).

## 6. E0: the static calibration sweep

```bash
sbatch cluster/job_e0.slurm   # array job A: seeds 0, 1 and 2
```

Each array task takes every core and one A100 of a 64-core A100 node, the
start the elastic runs will have; the script excludes the other types. Like
the whole-node check, a task may wait for a node to come free. The task runs
the example's scripts unchanged, widened 5x through their own input
variables (370,000 md atoms, 330,000 DPD particles).

- **Counts.** Seven md counts are chosen by the shape of md's processor grid:
  60, 48, 30, 28, 24, 15 and 10. The balance count, near 25-28, falls among
  them. Two more run as baselines:
  - the ceiling, 62, for use-all and static-at-start;
  - 46, the controller's first release probe from that start.

  Their grids, 2x31x1 and 2x23x1, are slabs that mscouple admits because
  they need only one ghost swap per dimension. The fits leave them out, and
  the report fits the pair alone, as the controller first would.
- **Order.** Seed 0 runs the counts in descending order, seed 1 ascending and
  seed 2 shuffled. Each task ends with its first count again, which measures
  the drift over the task.
- **Runs.** Each count is one static mscouple run of 2000 exchanges, cut into
  four segments at the same count.

A task takes about 1.5-2 h once it starts, and the three may run at the same
time on different nodes.

`cluster/results/e0_<A>/seed<k>/report.txt` covers one seed; a task ended by
its time limit or a preemption writes none. For all three together, run this
on the desktop copy:

```bash
python3 cluster/e0_report.py cluster/results/e0_<A>
```

The report gives, per md count:
- the operating point: the cycle, each peer's active service, MUI and receive
  work, and md's processor grid with its shape factor;
- the noise as the controller measures it, using its own functions: window
  scatter and lag-1 autocorrelation; 8 tau, the windows a well-estimated tau
  asks for; the window at which the controller's stationarity test, replayed
  on each segment's windows, first passes; the variance between same-count
  segments and between seeds; the trend; and the drift over each task;
- the CUSUM's alarms over the windows it watched, false ones on a static
  run. It arms only after 26 tau steady windows, so a 49-window segment is
  watched for about 20 windows or not at all. The whole sweep watches about
  2000 windows, so it can show only a gross excess over the design rate of
  one false alarm in 3600;
- the same-count transition costs;
- md's a/n + b and the GPU peer's g0 + g1 n over the counts chosen by shape,
  with the balance count and each count's residual (the slabs' included),
  and the same fits over the start and its probe alone;
- the oracle static (the fastest measured count), use-all and
  static-at-start baselines, as per-seed ratios with their standard errors.

A seed whose jobs ran different code is flagged in the report header. So is
a drift pair split across a resubmission.

`node_load.jsonl` records how busy the node's cores outside the job were
(none, when the task holds every core).

If owner jobs preempt a task, resubmit it into the same directory. It keeps
the runs that finished, moves the earlier job's provenance to `earlier<k>/`,
and stops before running anything if its settings differ from the earlier
job's:

```bash
sbatch --array=<k> --export=ALL,E0_DIR=cluster/results/e0_<A> cluster/job_e0.slurm
```

Each seed directory is a few MB, because a finished run's restart files are
deleted. Copy back as in step 4:

```bash
scp -r <user>@slogin.palmetto.clemson.edu:<repo>/cluster/results/e0_<A> cluster/results/   # desktop
```

## 7. E1: example_couette across nodes

Before submitting, check on the login node that Palmetto's submit checks
accept a satellite as mscouple now asks for one (memory per CPU, its node
named, no `--constraint`); take any idle CPU node `sinfo` lists with both
interconnect features of an A100 node, and its CPU count (the second
column):

```bash
sinfo -p work1 -N -h -t idle -o '%N %c %m %G %f' | grep interconnect_hdr | grep interconnect_25ge | grep -v gpu:
sbatch --test-only --nodes=1 --nodelist=<node> --ntasks=<its CPUs> --mem-per-cpu=1024 --cpus-per-task=1 \
    --no-requeue --partition=work1 --time=30 --wrap='sleep 1'
sbatch cluster/job_e1.slurm   # job J
```

`Submit checks complete` is what matters; the start estimate only reflects
that node's state now.

The job takes every core and one A100 of a 64-core A100 node, like E0, and
runs `example_couette` with its own scripts (10,000 exchanges) twice:
- **fixed:** 60 -> 32 -> 60 md ranks on the job's node, without growth. It
  shows md's time at 60 and 32 ranks, and whether the first segment runs
  slower than a later one at the same count, as E0 found for the package
  example.
- **grow:** 60 -> 126 -> 60 md ranks. As the run starts, mscouple submits
  satellite jobs for the 64 slots 126 ranks need: whole idle nodes without
  GPUs first, then spare cores of partly used nodes whose GPUs are all in
  use, all on the same network fabric as your job (since 2026-10-17 spare
  cores for the same slots are asked for alongside the whole nodes; for a
  scheduled count like this one the whole nodes are kept if they start
  before the boundary). It holds them until the
  first boundary, and cancels them at the second. This tests the whole
  growth path on Palmetto: the node scan, the satellites' start, ssh into
  their nodes (`pam_slurm_adopt`) and `mpirun` over ssh. A satellite may
  take until shortly before the first boundary to start (about 2 minutes).
  When nothing is free, sbatch refuses, a satellite does not start in time,
  ssh fails, or the first launch over ssh fails or stalls, the run goes on
  at 60 ranks on the job's node and the report gives the reason (Slurm's,
  ssh's or mpirun's).

The job takes about 25 minutes once it starts. Satellites are short extra
jobs under your account that the run submits and cancels by itself; `squeue
-u $USER` shows them as `mscouple-<J>` while they run.

`cluster/results/e1_<J>/report.txt` gives, per run and segment, the md ranks
and the nodes they ran on, the cycle and each peer's active service, the
transition costs, why a run or segment failed, what the pool offered right
before the grow run (whole idle nodes, spare cores, the fabric, the memory
per CPU and the start allowed), each growth attempt (each satellite's start
after sbatch, the ssh check and the locked-memory limit there), the
satellites' node types (`satellite_nodes.txt`) and Slurm's account of them
(`satellites.txt`; its Reason column leaves out Priority and Resources, so a
satellite that pended on those shows its reason only in the manager's line
of the report), and the health of every run, including whether the grow run
reached a satellite at all. Each segment's `coupling.log` lists every
rank's cores (`--report-bindings`), and `env.txt` the MPI's transports and
the locked-memory limit. Copy it back as in step 4:

```bash
scp -r <user>@slogin.palmetto.clemson.edu:<repo>/cluster/results/e1_<J> cluster/results/   # desktop
```

## 8. E3: the final goal

E3 runs `example_couette` the way a user would, from one 64-core A100 node,
and lets mscouple decide everything: `-np auto`, growth on, no developer
option. The scripts are used as written except their run length, 50,000
exchanges (MD `run 250000`, DPD `run 50000`): `e3.sh` copies them into the
result directory with only those two lines changed (`inputs.diff`) and the
data file linked. Then the same inputs run on the node for the whole run at
the count `-np auto` starts at (the derived start, 62 = 31x2x1 on a 64-core
node; `E3_STATIC` sets another), the baseline the growth is measured
against. The first E3 job (17472144) ran the baseline at 60 = 5x4x3, which
splits the box's non-periodic z: md ran 11% slower there than at 62. The
baseline is one launch, as a user runs it. Its first 300 or so cycles run
up to 6% slower, a start-up transient of the fresh launch that the auto
run's first segment shows window for window (E3's second and third jobs);
it costs either run under a second.

Before submitting, on the login node, the pre-flight the 2026-10-16 review
of E3 asked for (about 15 minutes: Slurm queries and `sbatch --test-only`
only, one Slurm call a minute; `E3_PREFLIGHT_SSH=1` adds a 1-core,
5-minute job on the first spare-core node and an ssh into it; E3's first
job already ran a satellite on spare cores of CPU-only nodes and its ssh
check passed, so only spare cores of another user's GPU node are untried):

```bash
bash cluster/e3_preflight.sh     # writes cluster/results/e3_preflight_<date>.txt
```

It shows, each with what to look for: the code state; the base job's
`--test-only`; your other jobs (submit E3 with nothing else running: limits
count them, and pam_slurm_adopt adopts an ssh into your newest job on a
node); the limits with their current use (`scontrol show assoc_mgr`), the
association, account and QOS limits and the partition (growth to 442 md
ranks needs about 380 satellite CPUs beyond the base 64, 7-8 running jobs
and about 70,000 CPU-minutes, since each satellite asks for the job's time
left, about 160 minutes, with a floor of the run's time left that Slurm
may cut it to); the backfill timing (bf_interval + bf_max_time =
300 s gives the 320 s satellite wait and the 340 s acquisition bound E3 was
sized with), MessageTimeout and KillWait; reservations; the nodes the pool
would offer now, read with mscouple's own rule, with their CPU type and any
owner partition (owner jobs preempt work1 jobs a whole node at a time); the
growth steps E3 would take on that scan if every satellite started; and a
`--test-only` of the first whole-node and the first spare-core satellite as
the pool would shape them. A spare-core satellite on another user's GPU
node has never been submitted: its `--test-only` says whether Palmetto
admits one. Then:

```bash
sbatch cluster/job_e3.slurm   # job J
```

A job cut short (preempted, or the static run cut by the time limit) is
resubmitted into the same directory; the finished auto run is kept when the
settings match, and the report takes its satellite records from the job
that ran it:

```bash
sbatch --export=ALL,E3_DIR=cluster/results/e3_<J> cluster/job_e3.slurm
```

Since 2026-11-09 E3 also has a plain baseline, `E3_RUNS=plain`: the static
run's `mpirun` line without mscouple. It runs at the same count with the
same executables, LAMMPS options and binding, the GPU peer first as the
manager launches it, so every rank takes the static run's core (on node0370
the A100 sits on package 0, where rank 0 lands), and it runs the scaled
scripts, copied into `plain/` with the data file still a link, in one
launch of their own run lines. It is the run a user makes without
mscouple, and against it the static run shows what mscouple costs a run
whose count never changes: the static run goes in chunks of its
20-exchange starting window, and in job 19401733 it ran 5% slower per
exchange than the auto run's 62-rank segment (REALLOCATION.md, Status
2026-11-06). The default `E3_RUNS` leaves it out. For the paper's run, on
its node:

```bash
sbatch --nodelist=node0370 --time=01:30:00 --export=ALL,E3_RUNS=plain cluster/job_e3.slurm   # job P
```

Leave out `--nodelist` if node0370 stays busy: any node of the type
compares, up to the spread between nodes. Copy `e3_<P>` back like an E3
directory (below). Its `report.txt` gives the plain run's wall time
(mpirun's start to its exit, as the other runs count their first launch to
their last exit), each peer's processor grid, loop time and LAMMPS timers
per exchange, the core rank 0 was bound to, and its health; with auto or
static in the same directory, also the static run's cost against it,
auto's speed-up over it, and each run's md time inside and outside its
LAMMPS loops. All three runs in one job need `--time=03:45:00`.

Since 2026-11-16 E3 has two diagnostic runs for the pair-time gap between
plain and static (on node0370 the plain run's MD pair time per exchange was
2.9% above the static run's, and already 1.1% above in the minimization,
which is the same work in both; REALLOCATION.md, Status 2026-11-16):
`plain_heap` runs plain's line with glibc's mmap threshold at 32 MiB, so
LAMMPS's arrays come from the heap, which transparent huge pages can back;
`lib` runs plain's line with the MD peer started by `cluster/lib_md.py`,
which runs `in.md` through LAMMPS's Python module in one `file` call with
the communicator split as the driver splits it, and `lib_both` does so for
both peers. Neither has the driver's chunks, telemetry or replay. Since then
every E3 job also records the node's transparent-huge-page setting, glibc,
and the library that liblammps's `log`, `exp`, `sqrt`, `pow` and `erfc` bind
to in the `lmp` executable and in the venv's Python (env.txt), and
node_load.jsonl samples the cores' mean clock and the node's anonymous huge
pages every 30 s. The comparison, about 30 minutes on any node of the type:

```bash
git pull --ff-only                       # scripts only, no rebuild
E3_RUNS="plain plain_heap lib lib_both static" E3_EXCHANGES=10000 sbatch --time=00:50:00 cluster/job_e3.slurm   # job G
```

Copy `e3_<G>` back like an E3 directory, then
`python cluster/gap_report.py cluster/results/e3_<G>` prints, per run, the
minimization's pair time, the production run's pair, communication and
modify time per exchange, the MD loop time, the wall time, the cores' clock
and the huge pages: plain_heap near static puts the gap in where LAMMPS's
memory lies (and the huge pages show whether they back it), lib near static
puts it in running LAMMPS as a library in Python, lib near plain in the
driver (chunks, telemetry, replayed commands), and lib_both against lib
tests the GPU peer's part.

Job G ran as 20750317 (node0373, 2026-11-16): the runs without the driver agree
in pair time to 0.4% and the static run is 2.0% below them, with the same
thermodynamics, huge pages (`always`, 4.8-4.9 GB in every run), clock and libm
bindings; so the gap arises under the driver (REALLOCATION.md, Status
2026-11-17). Job H separates the driver's two remaining parts with plain's
line on input variants (`variant_inputs` in e3.sh): `plain_monitor`, the
fix's telemetry on (`monitor <peer>_monitor.jsonl window 20`), which also
gives the plain run a telemetry pair time to set beside the static run's;
`plain_chunks`, both scripts' production in chunks of 20 exchanges as the
driver runs it (`run C pre no` in a LAMMPS loop, each chunk `post yes` so
LAMMPS prints its timers); and `plain_chunks_monitor`, both:

```bash
git pull --ff-only                       # scripts only, no rebuild
E3_RUNS="plain plain_monitor plain_chunks plain_chunks_monitor static" E3_EXCHANGES=10000 sbatch --time=00:50:00 cluster/job_e3.slurm   # job H
```

`python cluster/gap_report.py cluster/results/e3_<H>`: a run that comes down
to the static run's pair time names the part of the driver that causes it.

Job H ran as 20895727 (node0284, 2026-11-17): plain 21.080 ms of pair time
per exchange, plain_monitor 21.069 (its telemetry equal to LAMMPS's own
timers), plain_chunks 21.080, plain_chunks_monitor 21.140, static 20.563
(-2.5%); the static run is below the others by a near-constant 0.5 ms from
the first fifth of the exchanges to the last, every rank alike (minimum,
mean and maximum), with the same neighbour count. Neither the telemetry nor
the chunks cause it. What only the runs under mscouple have is the driver and
the manager pinned to CPU 63, which the plain runs leave idle. Job I
separates them: `plain_core63` runs plain with a stand-in for the manager's
thread on CPU 63 (a process that wakes every 0.5 s, `core63_start` in
e3.sh), `driver` runs mscouple's drivers under mpirun alone without the
manager (no control file, so the scripts run to their end), and
`driver_core63` both:

```bash
git pull --ff-only                       # scripts only, no rebuild
E3_RUNS="plain plain_core63 driver driver_core63 static" E3_EXCHANGES=10000 sbatch --time=00:50:00 cluster/job_e3.slurm   # job I
```

driver near static puts the gap in the driver; plain_core63 near static puts
it in the busy core 63; driver_core63 alone near static in both together.

Job I ran as 20905470 (node0281, 2026-11-17): plain 20.899 ms, plain_core63
20.970 (+0.3%), driver 20.453 (-2.1%), driver_core63 20.444 (-2.2%), static
20.461 (-2.1%). The drivers alone carry the gap; the manager's core does not.
It is there before any chunk: the MD minimization, which runs before the
coupling fix exists, has a mean pair time of 1.042-1.051 s in all seven
driver runs on record (jobs 19401733, G, H and I) against 1.052-1.063 s in
all eleven others, and its bond time is 5-6% shorter. What the driver does
before the minimization that `lib` (cluster/lib_md.py, one `file` call) does
not is import its own modules and issue the script line by line. Job J
splits those: `lib_import` is lib with the driver module imported first
(`--import-driver`), `lib_lines` lib with the script issued line by line
(`--lines`), and `driver_md` the driver for the MD peer only, the GPU peer as
plain starts it. The MD ranks of lib, lib_import, lib_lines, driver_md and
driver record where LAMMPS's arrays lie once the script has finished
(`layout.jsonl`: heap or a mapping of their own, that mapping's huge pages,
the offsets from x modulo 4 KiB, glibc's mmap-served chunks;
`cluster/layout_probe.py`, which runs the driver unchanged and is how the
driver arms start their MD peer from job J on). On the desktop all modes put
x, f and v in mappings of their own at equal offsets modulo 4 KiB, and the
driver ran at lmp's pair time there (4 paired runs, -0.1 to -0.3%).

```bash
git pull --ff-only                       # scripts only, no rebuild
E3_RUNS="plain lib lib_import lib_lines driver_md driver" E3_EXCHANGES=10000 sbatch --time=00:50:00 cluster/job_e3.slurm   # job J
```

`python cluster/gap_report.py cluster/results/e3_<J>` prints the times and,
below them, each arm's array placement. An arm near the driver's pair time
names the step; a placement that differs between lib and the driver arms
names the mechanism.

Job J ran as 20951441 (node0384, 2026-11-18). Pair time per exchange: plain
21.227 ms, lib 21.232, lib_import 21.234, lib_lines 21.025 (-1.0%), driver_md
20.761 (-2.2%), driver 20.807 (-2.0%). The time follows where glibc's malloc
put LAMMPS's per-atom arrays. In lib and lib_import every rank holds them
back to back in the heap (x, its row pointers, v, its pointers, f): v lies
524,320 bytes past x and f 1,048,640, so 32 and 64 bytes modulo 4 KiB. In
driver_md and driver no rank does: x sits about 120 KB lower relative to v
and f (v - x = 643-647 KB), and f lies anywhere from x modulo 4 KiB. In
lib_lines 25 of 62 ranks have x moved so and 37 do not, and the run gained
half as much. f lies 32 bytes past v in every run. A store to f[j] and a
later load of x[j+2] or x[j+3] then share their low 12 address bits, which on
Intel cores delays the load (4K aliasing); atoms whose neighbour lists run
through consecutive indices hit that in the pair loop, and consecutive bonds
in the bond loop. That is the likely mechanism, not yet measured. Job K
tests it causally. `plain_mmap` is plain with glibc's mmap threshold fixed at
256 KiB for the MD peer (`env MALLOC_MMAP_THRESHOLD_=262144`), so that x, v
and f each get a mapping of their own at the same place in its first page
(f - x and f - v both 0 modulo 4 KiB, which leaves only an atom's own x
behind its own f). `driver_mmap` is the driver so. `plain_alloc` is plain
with cluster/alloc_log.c preloaded into the MD peer; it records where the lmp
executable's x, v and f lie (alloc.<pid>.txt, built with the job's gcc),
which no record shows so far, and plain_mmap preloads it too. E3_PROBE=1
has cluster/proc_probe.py take each run's MD processes' memory maps 90 s
in and, where perf may count a user's own processes, 30 s of their
LD_BLOCKS_PARTIAL.ADDRESS_ALIAS counts:

```bash
git pull --ff-only                       # scripts only, no rebuild
E3_RUNS="plain plain_alloc plain_mmap driver driver_mmap" E3_EXCHANGES=10000 E3_PROBE=1 sbatch --time=00:50:00 cluster/job_e3.slurm   # job K
```

Expected if the placement is the cause: plain_alloc at plain's time, its x,
v and f back to back as in lib; plain_mmap at or below the driver's pair
time; driver_mmap no slower than driver. plain_mmap at plain's time refutes
4K aliasing as the mechanism (the placement would still be the cause, with
the mechanism open).

Job K ran as 21000604 (node0398, 2026-11-18) and confirmed it. Pair time per
exchange: plain 21.095 ms, plain_alloc 21.190 (+0.5%), plain_mmap 20.718
(-1.8%), driver 20.671 (-2.0%), driver_mmap 20.628 (-2.2%). The lmp
executable holds x, v and f back to back in the heap on all 62 processes (f
64 and v 32 bytes past x modulo 4 KiB), plain_mmap in mappings of their own
(both 0). perf ran on every run (Palmetto 2 lets a user count its own
processes): 4K-alias events per 1,000 user instructions, median over the 62
MD processes, 13.47 in plain and 13.42 in plain_alloc against 6.62
(plain_mmap), 6.97 (driver) and 7.21 (driver_mmap). In the driver run the
two processes with f 80 bytes past x, whose stores to f[j] alias loads of
x[j+3], counted the most (11.7 and 14.4). The diagnosis is closed;
REALLOCATION.md, Status 2026-11-17 to 2026-11-18, has the record; the
paper does not mention the gap (owner: an accident of memory layout).

### Runs after the paper's final read (2026-11-19)

The final read of the paper (`manuscript/final_read_2026-11-19.md`) found
one run of one case too little, and the owner accepted the runs it asks
for. They are all runs of one revision, the commit pushed for them: the
controller files a request for slots as soon as its gain test passes
(REALLOCATION.md, Status 2026-11-19), and nothing in C++ changed, so
`git pull --ff-only` suffices (no rebuild). Run from the repository root.

**A pair a day, on three to five days** (any hour; submit the two together,
so both wait in the same queue):

```bash
E3_RUNS="auto plain" sbatch --time=01:15:00 cluster/job_e3.slurm   # job B: the auto run, then the ordinary launch on its node (about 35 min)
sbatch cluster/job_e3_sized.slurm                                  # job A: the ordinary launch at 242 md ranks on four nodes (about 10 min)
```

Job B is the paper's comparison, repeated: the same node runs the auto run
and the one-node ordinary launch. The time limit is the same on every day
because the satellites ask for the job's time left. Job A
(`job_e3_sized.slurm`, run `plain_sized` of `e3.sh`) is the launch of a user
who knows the count and reserves its nodes: `mpirun` alone at 242 md ranks
on the GPU node and three CPU nodes, a heterogeneous job with the request
`queue_survey.sh` probed. It measures what the paper predicted (412 s) and
the larger reservation's queue wait on the day of the auto run; each
report prints its job's wait. The prediction took the auto run's step at
242 ranks, where mscouple's driver had shifted the z cuts (242 = 11x11x2
splits the non-periodic z) and balanced the hosts along x; the ordinary
launch has LAMMPS's default cuts, as the user's script asks, so it may
come out slower than 412 s, which is a result and not a fault of the job. `e3.sh` writes the nodes and slots to
`hosts.plain_sized` and `sized.json` (`cluster/sized_hosts.py`: the GPU node
first and one slot short, so the ranks take the cores of an mscouple
segment at that count), logs an ssh into each CPU node, and starts the
ranks over ssh as mscouple starts a segment over satellites. If the job's
log (`e3-sized-<A>.out`, `e3.log`) says the nodes could not be read, send
`slurm_env.txt` and `scontrol.txt` of the directory: the script reads the
parts of a heterogeneous job from `SLURM_JOB_NODELIST_HET_GROUP_<i>` and
`SLURM_JOB_CPUS_PER_NODE_HET_GROUP_<i>`, else from `scontrol.txt`, and
no heterogeneous job has run a launch here before.

**Once: mscouple at a fixed count against the ordinary launch**, on one
node (the static run of the paper's Section 6.4; about 45 min):

```bash
E3_RUNS="static plain" sbatch --time=01:15:00 cluster/job_e3.slurm   # job S
```

**Once: the velocity profiles** of the auto run and the ordinary launch
(the physics check). `E3_PROFILES=1` switches on the scripts' own profile
lines in the copies the runs read (`compute cc1`, `compute mychunk` and the
vx `fix ... ave/chunk ... file`, commented out in `example_couette`;
`inputs.diff` shows them), so `plain/v_md.out` and `plain/v_dpd.out` hold
the ordinary launch's profiles and `auto/seg<k>/v_md.out`, `v_dpd.out` the
auto run's, one file per segment (a relaunch starts the time averages
anew). Its timings are not compared with the other jobs':

```bash
E3_RUNS="auto plain" E3_PROFILES=1 sbatch --time=01:15:00 cluster/job_e3.slurm   # job C
```

**Once: the wide case**, the second workload (`example_couette_wide`,
below; its scripts have the profile lines switched on already). The
ordinary launch at 62 ranks has not been measured there; at the 110-125 ms
per exchange predicted it takes 3 to 3.5 hours, the auto run 20 to 30
minutes:

```bash
E3_RUNS="auto plain" E3_INPUTS=example_couette_wide E3_EXCHANGES=100000 E3_BOUND_MS=150 sbatch --time=05:15:00 cluster/job_e3.slurm   # job D
```

Copy each directory back as below (`rsync`, without the trajectories). A
sized launch of the wide case (`E3_SIZED=<the count job D ended at>`,
`E3_INPUTS` and `E3_EXCHANGES` as for job D, `E3_SIZED_BOUND_MS=30`,
`--time=01:15:00`, and the CPU part's `--nodes` raised in a copy of
`job_e3_sized.slurm`: sbatch's own options reach the first part only)
needs about sixteen nodes at once and is optional.

These ran on 21 Nov 2026 with 02ff4e3f, once each (REALLOCATION.md, Status
2026-11-22): jobs 21546926 (B: auto 910 s, plain 1,306 s; its first request
was not started in 320 s), 21546931 (A: 439 s on node0282 and three CPU
nodes; the heterogeneous job's parts were read from the environment and the
ssh launch worked at the first attempt), 21547026 (S), 21547233 (C: auto 485
s, plain 1,283 s) and 21547245 (D). Job D was submitted with
`--time=01:15:00`, so its ordinary launch was cut after 22,000 exchanges;
the paper compares the two runs over their first 20,000 exchanges, which
both ran (owner, 22 Nov), and needs no rerun. Should the whole ordinary
launch be wanted, into the same directory on the cluster (the finished
auto run is kept, the cut plain run is set aside and run again; about 3.2
hours at the 115 ms per exchange it showed, bounded at 4 h 20 min):

```bash
E3_RUNS="auto plain" E3_INPUTS=example_couette_wide E3_EXCHANGES=100000 E3_BOUND_MS=150 E3_DIR=cluster/results/e3_21547245 sbatch --time=04:45:00 cluster/job_e3.slurm
```

### A slow node: the host replacement (2026-11-23)

No run of 02ff4e3f met a slow node: on 21 Nov the satellites were EPYC 9654
and Xeon 8358 nodes, whose Pair time per atom lies within 7% of the base
node's, so the slow-host test named none and the replacement never ran. The
cluster has slower nodes: node0422 (EPYC 7713P), whose ranks took about a
third longer per atom for the pair interactions than the base node's in
E3's jobs 10 to 16, and node0611, node0612 (EPYC 7543), which raised the
communication time by 2-5 ms per exchange in jobs 5, 6 and 14
(REALLOCATION.md). `E3_FIRST_NODES` steers the auto run's first growth onto
named nodes, a fault injection outside mscouple (`first_nodes_gate` in
`e3.sh`): until the run's first satellite request, at most
`E3_FIRST_NODES_S` seconds (300 by default), its manager sees every other
node as fully allocated. Then the released code runs as it would have: the
per-host test after the growth, the replacement on other nodes (the slow
node's class excluded), and the growth that follows.

A node's state at submission is a poor guide, since a job starts after its
queue wait (node0422, node0611 and node0612 were all fully allocated when job
21797303 was submitted on 23 Nov). `E3_FIRST_NODES_WAIT=<minutes>` makes the
job wait, holding its node, until one of the named nodes has free cores,
looking once a minute, before the auto run starts (it starts at the limit
either way); the time limit must allow for the wait. Every node of the slow
types, and when the job holding node0422 ends:

```bash
sinfo -N -p work1 -h -o '%N %T %C %f' | grep -E 'chip_type_(7713p|7543)' | sort -u
squeue -w node0422 -h -o '%i %T %L'
E3_RUNS="auto plain" E3_FIRST_NODES=node0422 E3_FIRST_NODES_WAIT=60 sbatch --time=02:15:00 cluster/job_e3.slurm   # job R1: slower cores
E3_RUNS="auto plain" E3_FIRST_NODES=node0611,node0612 E3_FIRST_NODES_WAIT=60 sbatch --time=02:15:00 cluster/job_e3.slurm   # job R2, optional: slower network
```

`E3_FIRST_NODES` takes a host list, so free nodes of the same type that the
first line finds can be named beside node0422. The report gives the wait
(`before the auto run the job waited ...`).

Expected in R1: 62 -> 126 onto node0422 within a minute of the start; at
126 the per-host test names node0422 by its Pair time per 1,000 atoms; the
controller weighs the replacement (the saving it brings over the exchanges
left against another relaunch and acquisition), the manager acquires 64
slots elsewhere and relaunches 126 there, compares the replacement with the
blamed segment, and the run then grows to the balance. The report shows
`first growth of the auto run steered onto node0422 (...)`, then `slow
cores:`, `replaced:` and `replacement check:` lines. If node0422 was not free
when the job started, the first line says the gate closed at its deadline
and the run grew as an ordinary automatic run: resubmit when the node is
free. R2 tests the other branch: the 7543 nodes slow the network, which only
a step that misses its prediction shows (`comm excess:`).

R2 ran as job 21798574 (23 Nov, harness 0f2fac9a, so without the wait;
typed `E3_FIRST_NODES=node01611,node0612`, so the gate admitted node0612
alone, which was idle). 62 -> 126 onto node0612; `comm excess:` at the
consult that verified the growth (16.6 ms against 13.9 ms predicted;
node0612's Comm 5.37 ms against the base node's 4.12, 7.5% of the cycle
against the 7% bound); replaced by node0425 (8358) after the pool's 21 s
spacing and a 17.5 s grant, node0611 passed over with its class; the
check upheld the blame (13.5 against 16.6 ms on matched windows); then 242
and 286 ranks on node0446 (EPYC 9654); 490 s against 1,288 s for its
ordinary launch, 2.63x. In the paper as Section 6.6 (REALLOCATION.md,
Status 2026-11-23). R1 (node0422, the pair-interaction test) has not run
with this revision; the commands above stand for it.

The baseline takes about 21 minutes (1,301 and 1,293 s in the fifteenth and
sixteenth jobs; about 43 before 2026-10-26, when MD exchanged every 10
steps, the cadence of the replay and emulation figures below). The auto
run starts at the derived 62 md ranks (31x2x1) and grows in whole-node
steps while a step's predicted
saving over the rest of the run repays its transition plus the saving the
satellite's wait defers (the run goes on while a satellite starts, so the
wait costs only that saving; since 2026-10-17). Since 2026-10-20 one
boundary may take several nodes, as many as the trust region (twice the
largest count measured) admits; the four jobs before took one node per
boundary. Since 2026-10-29 growth stops at the balance: a step goes no
farther than the first candidate at or above the count where md's
predicted time per exchange meets the GPU's, and none is taken once md is
the faster (the fifteenth and sixteenth jobs held 242, balance 214-226
there, by their gain gate before the rule; replayed with it, every one of
the 17 jobs' decisions is the same). Replayed on the telemetry of E3's second to fourth jobs
(`e3_replay.py --closed`, below; 242 and 434 modelled), the auto run goes
62 -> 126 -> 242 -> 434 in about 920-980 s (2.66-2.76x). Driven by
the real manager with E1's calibration and every satellite starting
promptly, the run of 2026-10-16's emulation (the older gate, which charged
the whole wait) reached 374 md ranks in about 16 minutes with quiet
telemetry (2.5-2.8x the baseline at 62) and stopped at 242 (about 18-19
minutes, 2.3-2.4x) when md drifted early as in E1. The first E3 job
(17472144) grew only to 126: no whole idle node would start, and the
spare cores came 21 minutes after the first request (1.34x against 60
static, about 1.2x against 62). Whole idle nodes and spare cores for the
same slots are now asked for at once, and the first to start is kept (the
whole nodes when both do); a satellite that does not start in its whole
320 s wait has its nodes passed over, and an acquisition whose whole
wait passes without a start (or whose every sbatch is refused) is followed
by a 300 s backoff. Beyond the whole idle nodes,
growth takes spare cores of other users' GPU nodes, up to two nodes per
step and often of another CPU type, and md then runs at the slowest host's
pace. A user, account or QOS limit stops growth only when it holds back
every option asked for, or a part of the option kept. If the run holds,
the report's hold lines say why (the predicted gain against the gain
required, or, since 2026-10-29, the balance point at or below the count
running, where growth stops); a hold whose record shows a quantile of 3 or more is the
drift-aware lower bound on the saving, not md flattening. `squeue -u
$USER` shows the satellites as `mscouple-<J>`; after the auto run, any of
them still queued is cancelled before the baseline.

E3's fifth job (17788096, job 4's code) and sixth (17804470, the first run
of the multi-node step: 126 -> 242 took two whole nodes in one boundary)
finished 1.66x and 1.88x faster: one node, node0611 (EPYC 7543), lifted
every segment it was in by 3-5 ms of communication per cycle (126 ranks:
36 ms with it, 29 ms without; 242: 25 ms against 17 ms in job 4), with the
per-rank Pair time unchanged, and the controller read the miss as
rollover and held. Since 2026-10-21 the verification of a growth
attributes such a miss: when the cycle misses its predicted value and the
rest of the cycle outside the Pair timer rises by at least 7% of the cycle
(since 2026-10-23; until then by at least half of the miss, which a host
with slower cores holding half the ranks reaches only by chance), the satellites the
boundary added are blamed, marked in the pool (never offered again),
their slots acquired elsewhere while the run goes on, and at the boundary
the same count is relaunched on the replacement with the blamed satellites
cancelled; the segment's measurement is set aside and the count measured
again. The report shows it as `comm excess:`, a `grow:` line marked
replacing, and `replaced:`; a second excess on the replacement refutes the
blame and the measurement stands. Replayed exactly on jobs 2-6 the rule is
silent on the clean jobs and fires 9-13 windows into the slow segment of
jobs 5 and 6. The seventh job (17836576) ran it with no slow node
offered: the rule evaluated both steps and blamed nothing, the run grew
62 -> 126 -> 242 over spare cores of five nodes (the 126 -> 242 step took
three nodes in one acquisition) and finished 2.60x faster, the fastest E3
run, and held at 242 with 434 at the edge of the gate: a three-count fit
extrapolated 1.8x carries about 2 ms of error there against a 5 ms
predicted saving (REALLOCATION.md, Status 2026-10-21). The eighth job
(17936183) ran the replacement twice: a slow EPYC 7713P node at 126 ranks
was replaced by a clean node (37.9 -> 29.0 ms), and node0611 at 242 by
node0612, an EPYC 7543 of the same procurement, where the excess recurred,
so the blame was read as refuted and the run held at 242 (1.68x). Since
then (owner, 2026-10-22) an added host whose node class (core layout and
node features, as `scontrol show node` reports them) the segment before
did not run is blamed with its class: no node of that class is offered
again, and an added host whose class ran before is spared (released only
with a blamed host's satellite). The report's `comm excess:` line names
the blamed hosts, the classes and the nodes they pass over, and the spared
hosts (REALLOCATION.md, Status 2026-10-22). The ninth job (17964555)
met the EPYC 7713P node again at its first step; the check of the time
(half of the miss) passed it at 47%, the node stayed to the end, and the
run finished 1.87x faster; since then the rise must be at least 7% of the
new cycle, which the clean steps of jobs 1-9 never exceeded 3.3% of and
the slow ones never fell below 13.9% of (Status 2026-10-23). The tenth job
(17971324), the first run of that test, caught the EPYC 7713P node at
16.5% of the cycle, replaced it, and grew to 242 ranks on clean nodes at
16.9 ms (2.07x); the re-check of its clean replacement against the
segment before the step rose 9.2% and refuted the blame. Since then a
replacement is compared with the blamed segment at the same count: the
blame stands when the replacement is significantly faster, and is
refuted otherwise, its hosts and class returning to the pool; the report
prints the verdict as `replacement check:`. The eleventh job (18017279)
caught both slow node kinds this way and confirmed both replacements
(1.94x); in the twelfth (18020872) the EPYC 7713P node passed the 7% test
by 0.003 ms (1.73x), and both held 242 ranks, as job 7 did, with the
balance point near 700-1,100. Since then (owner, 2026-10-25) a growth is
decided on its expected gain (its saving resolved at the normal quantile,
the gain the expected saving over the exchanges left against the
transition, the deferral and a transition back at the chance it is not
faster), a step may reach the zero-floor balance estimate n C/G when that
lies beyond twice the largest count measured (from 62 ranks about 245-320),
and slower cores are also blamed when the pair work (ranks x mean Pair time)
rises by 7% or more; the report's `comm excess:` line gives the pair work
and the `signal` that fired (REALLOCATION.md, Status 2026-10-25). The
thirteenth job (18165333), the first run of those rules, grew 62 -> 286 ->
506 in two steps, each onto two whole idle nodes that started within 16 s,
and finished 3.55x faster, the fastest E3 run. At 506 the check blamed the
EPYC 7713P node (the rest of the cycle rose 16.1% of it), but the
replacement's acquisition came 33 s after the growth's, inside the
minute the pool leaves between scheduler calls, and was dropped as if the
pool had no slots; since then the replacement waits out that minute, and
the report shows the wait as a `grow: the replacement of ... waits` line.
Since then (owner, 2026-10-25) the md service at a count not measured is
split by the LAMMPS timers (Pair + Neigh as 1/n, Comm as n^(-2/3), the rest
held) instead of a/n + b. The fourteenth job (18204268), the first run of
that, predicted its first step within 2% (13.56 against 13.8 ms) and grew
62 -> 286 -> 506; at 506 the check blamed the EPYC 7713P node with the
8360Y and 8358 classes that joined it, the replacement waited 18 s for the
scheduler's minute and drew the two EPYC 7543 nodes, which raised Comm
again, and the run reverted to 286 and held there, 3.10x (REALLOCATION.md,
Status 2026-10-26). Since then (owner, 2026-10-26) the fix writes each
host's Pair and Comm times in `solver_by_host` (rebuild both targets with
`job_build.slurm` first), and a blame names the hosts whose ranks' Pair
time per atom or Comm time stands out (the class rule only without them);
a replacement slower than the hosts it replaced, with an excess of its
own, is blamed in turn and the growth undone without a ban; and classes
blamed on such evidence are remembered between jobs in
`~/.cache/mscouple/slow_node_classes.json`, whose nodes later jobs take
only when nothing else fills a request. The report's `comm excess:` line
shows the per-host numbers behind a blame, and `replacement check:` a
replacement's own excess. From the same day example_couette's MD exchanges
every 5 steps instead of 10 (the DPD time step halved to keep the coupling
period), so its balance with the GPU lies near 230 md ranks instead of
600-1,000, E3's 50,000 exchanges simulate 25 ps, and its static run takes
about 21 min (REALLOCATION.md, Status 2026-10-26). The fifteenth job
(18303645), the first run of both, grew 62 -> 126 onto the EPYC 7713P
node, named it alone by its ranks' Pair time per atom (+34%), replaced it
with a clean Xeon 8358 node, grew to 242 ranks, where the GPU set the pace,
and held there: 597 s against 1,301 s static, 2.18x; its replacement check
fell in a 20 s burst and refuted the correct blame, which also emptied the
cross-run record (Status 2026-10-27). Since then a blame stands as soon as
its replacement runs significantly faster than the blamed hosts and is
refuted only on the whole replacement segment's measurement, and a growth
waits out the scheduler's minute; the report's `replacement check:` line
may therefore come at a later consult or at the next segment's start.
The sixteenth job (18324031), the first run of both, took the same path
without a defect: node0422 named by its Pair time and replaced after a
22 s wait for the minute, the replacement check confirming the blame
(14.24 against 17.87 ms), the growth to 242 ranks waiting 28 s for the
minute, then held at the balance: 607 s against 1,293 s static, 2.13x
(REALLOCATION.md, Status 2026-10-27). It is the paper's run. Since
2026-10-30 (owner) nothing is remembered between jobs: a blame lasts for
its run, each run finds its slow nodes anew, and
`~/.cache/mscouple/slow_node_classes.json` is neither read nor written any
more (it can be deleted). From the same day every growth checks the hosts
it added by their ranks' Pair time per atom (7% above every host held
before names one), so a slow node is replaced also after a step of many
times the ranks (example_couette_wide's first growth), and a slow node
leaves its satellite alone (`scontrol update` to the satellite's other
nodes) instead of taking the whole satellite with it, unless it is the
satellite's first node, which runs the satellite's script (Slurm puts it on
the lowest-numbered node: node0422 beside EPYC 9654 nodes such as node0449
still takes its satellite with it). The report shows such
a blame as `slow cores:`, a shrink as `... left satellite ...` in its
`replaced:` line, and a shrink the site refused as `replacement given up:`.

`cluster/results/e3_<J>/report.txt` gives the run lengths as scaled, the pool
before the auto run, each run's segments (md ranks, nodes, cycle, each
peer's active service, transition cost, wall time), every boundary the
manager placed with the controller's prediction beside the cycle measured
after it, the proposals not carried out, each segment's last hold line,
each growth attempt, the satellites' node types and Slurm's account of
them, and the comparison: wall time of both runs, auto's speedup over the
baseline (when both finished), the largest and final md count, CPU-hours,
a static run at auto's final count from the start (auto's last measured
cycle over all the exchanges, plus the baseline's time outside its steady
cycles) with the nodes it needs, and the job's own queue wait. Copy it back as in step 4, leaving out the trajectories the
scripts' `dump` writes (about 90 MB per run at 50,000 exchanges; the report
does not read them, and Palmetto asks that transfers above 100 MB go
through its data transfer nodes), and the pre-flight output with it:

```bash
rsync -a --exclude '*.lammpstrj' --exclude '*.restart' <user>@slogin.palmetto.clemson.edu:<repo>/cluster/results/e3_<J> cluster/results/   # desktop
rsync -a '<user>@slogin.palmetto.clemson.edu:<repo>/cluster/results/e3_preflight_*.txt' cluster/results/            # desktop
```

On the copy, `e3_replay.py` replays the auto run's controller. Exactly
(the default), every consult the manager logged goes through a given code
with the telemetry the run's controller had then; with the code the run
ran, every decision matches (E3's third and fourth jobs: 116 of 120
consults identical and four holds with other numbers, and 342 of 342), and
with later code the first difference shows where it leaves the run's path.
A count beyond the slots held is priced on the nodes the manager named for
it: the hosts held at their own sizes plus the nodes of the run's next
grant (read from the `grow: satellite ... running on` lines), as
`Manager.nodes_for` passes them since 2026-10-20; beyond that grant, whose
plan the log does not record, one node per 64 slots.
In a closed loop (`--closed`) the code decides on the run's telemetry, a
count the run never measured modelled from the controller's last fit,
and the path and wall time are printed against the static run (with the
fourth job's own code it gives 1,155 s against the 1,156 s measured).
`--timers-off` replays the a/n + b model in place of the timer split
(2026-10-25):

```bash
python3 cluster/e3_replay.py cluster/results/e3_<J>                 # the current code against the run's decisions
python3 cluster/e3_replay.py cluster/results/e3_<J> --closed        # the current code's own path, modelled where unmeasured
python3 cluster/e3_replay.py cluster/results/e3_<J> --closed --timers-off   # the same with a/n + b
git worktree add ../mscouple_<commit> <commit>                      # the code the run ran (code_md5.txt, env.txt git line)
python3 cluster/e3_replay.py cluster/results/e3_<J> --code ../mscouple_<commit>
```

The wide case (2026-10-29). In `example_couette` the balance, where md's
time per exchange meets the GPU's 8.6 ms, lies near 230 atoms per md rank
with MD exchanging every 5 steps, whatever the system's size; there md
spends about 62% of its time in Pair (E3's sixteenth job at 242 ranks;
80% at 1,600 atoms per rank in E1's 32-rank run). The owner asked for a
case that uses many CPUs at high efficiency (2026-10-29), and dropped the
enlarged case of 2026-10-28 (`replicate 2 2 1` at the same cadence, whose
balance lies at the same 230 atoms per rank). `example_couette_wide/` is
`example_couette` with three changes:

- the MD box replicated 5 x 5 to the DPD box's whole width (`replicate 5 5
  1` after `read_data`: 1,275,000 atoms in 503 x 503 x 51 A against the
  DPD's 500 x 500 A); the data file's bonds carry consistent image flags,
  none crossing a periodic boundary, so `replicate` copies every molecule
  whole, and mean mode still exchanges one value at a fixed point;
- MD exchanging every step (`nevery 1`), `in.dpd`'s time step
  `0.1/${tratio}` for the same 0.1 fs shared period; both run lines stay at
  10,000 exchanges, so `E3_EXCHANGES` scales them as before;
- one rank layer in z (`processors * * 1`): every rank holds a full-height
  column with the same wall and fluid layers, where a z split leaves the
  slowest rank's Pair 18-48% above the mean (E1 and E3, rising as atoms per
  rank fall).

Predicted from the timers of E3's fifteenth and sixteenth jobs and E1, not
measured (REALLOCATION.md, Status 2026-10-29): md about 110-125 ms per
exchange at 62 ranks, so the static baseline at 100,000 exchanges (10 ps)
takes about 3.1-3.5 hours; the balance near 1,450-1,600 atoms per rank,
about 800-875 md ranks. The auto run's first growth goes in one
acquisition to about 62 x C/G, the controller's zero-floor reach, about
640-830 md ranks (the GPU's time read at 62 ranks is 9.5-10 ms), where md
spends about 80% of its time in Pair beside faster satellite cores and the
step is about 10-12x shorter than at 62 (step efficiency about 0.9). After
that growth stops at the balance (owner, 2026-10-29): a second step goes no
farther than the first candidate at or above the balance re-estimated at
the new count, and none is taken once md is the faster. Emulated through
the controller on synthetic telemetry: with four 192-core nodes held for a
pick of 702 or 765 (830 slots) the run moves inside them to 828 and stays
(step efficiency 0.89-0.94); with exactly the pick held, a second,
lazy-gated acquisition after 17,000-43,000 exchanges takes it to 828-1,020
md ranks (1,250-1,540 atoms per rank, md 4-10% faster than the GPU, step
efficiency 0.84-0.88), or, with a dearer transition, it stays at the first
count. Without the stop the controller took the edge of its trust region,
about 1,280-1,530 md ranks at step efficiency 0.55-0.64, for a run no
shorter (within 1.4%). Either way the auto run takes about 20 minutes if
its satellites start promptly (below), about 9-10x faster than the static
run.

The scripts must reach the cluster and the builds must know `fix mui`
(the rename of 2026-10-28 has no alias, so a build made before it stops
at the inputs' fix line): commit and push `example_couette_wide/` and the
`cluster/` changes from the desktop, then on the cluster pull and rebuild
both targets, and submit the run behind the build. `E3_BOUND_MS=150` bounds
each run at 4 h 20 min, and the time limit covers the auto run and the
static run's bound:

```bash
git pull --ff-only
sbatch cluster/job_build.slurm   # job B
sbatch --dependency=afterok:<B> --time=05:15:00 --export=ALL,E3_INPUTS=example_couette_wide,E3_EXCHANGES=100000,E3_BOUND_MS=150 cluster/job_e3.slurm   # job J
```

Run the pre-flight first, with the wide job's time limit:
`SBATCH_TIMELIMIT=05:15:00 bash cluster/e3_preflight.sh` (sbatch's input
variable replaces the script's `--time`; the satellite tests give their
own). Its printed hints describe `example_couette` (growth to 442 md
ranks, satellites asking `--time=160 --time-min=45`); compare its limits
with the wide case's instead. The first growth is one acquisition of about
770 satellite CPUs: the pool puts all whole idle nodes of an acquisition
into one satellite job (on E3's recent pools three or four 192-core EPYC
9654 nodes) and submits a spare-core job beside it, keeping the first to
start. Each satellite asks for the job's time left, about 305-310 minutes,
with a floor (`--time-min`) of the run's time left at the count held:
about 3-3.5 hours at the first growth, where E3's earlier runs asked 11-44
minutes. That is about 230,000 CPU-minutes; a second acquisition, made
only when the first holds exactly its pick, asks for one or two more nodes
(64-256 slots), about 20,000-70,000 CPU-minutes more. Test that shape by hand on whole idle
nodes the pre-flight lists:

```bash
sbatch --test-only --partition=work1 --nodes=4 --nodelist=<four idle 192-core nodes> --ntasks=768 --cpus-per-task=1 \
    --mem-per-cpu=1024 --time=310 --time-min=200 --no-requeue --output=/dev/null --wrap=true
```

A floor that long fits a backfill window less easily (with about 160
minutes asked and no floor, E3's first two jobs saw 4 of 4 whole-node
satellites pending), so read the first `grow:` lines in `auto/manager.log`
within about 10 minutes of the auto run's start (or `squeue -u $USER` for
`mscouple-<J>` jobs): a satellite that did not start within the 320 s wait
keeps the run at 62 ranks longer, and the static run may then need a
second job. Submitted into job J's directory with the same `E3_INPUTS`
and `E3_EXCHANGES` (the guard compares `settings.json`: inputs, exchanges,
the static count and the runs; `E3_BOUND_MS` and the time limit are not in
it and must be given again), the job keeps a finished auto run and runs
only the static one; 04:30:00 then suffices:

```bash
sbatch --time=05:15:00 --export=ALL,E3_INPUTS=example_couette_wide,E3_EXCHANGES=100000,E3_BOUND_MS=150,E3_DIR=cluster/results/e3_<J> cluster/job_e3.slurm
```

`in.md`'s `dump` writes about 50 MB per frame here, about 0.6 GB per run,
and an auto run that did not finish keeps the restarts of its last two
verified boundaries, about 221 MB per `md.restart`; the copy above leaves
both out.

The other half of the comparison is the queue (owner, 2026-10-18, option
A: the wait is measured, the run time comes from E3's cycles). A static job
that runs at the count auto reached needs its k nodes from the start, and
waits for them. `queue_survey.sh` measures that wait with probe jobs that
ask what the static jobs would and exit as soon as they start: by default
one on one node (`job_e3.slurm`'s request with the E3 job's account, which
is also the request of an auto job) and one on the k nodes a static run at
the auto run's last count needs (`QUEUE_NODES` replaces them; keep 1 in
it for the auto and one-node comparison). On Palmetto
a static run with one A100 across k nodes can only be a heterogeneous job:
the GPU node, and k - 1 CPU nodes started with it. Slurm 26.05 refuses
`--gpus` below the node count, and Palmetto refuses a QOS the user names;
the first survey (2026-10-19) was refused for both. The CPU part asks for
the A100 node's InfiniBand (`QUEUE_FABRIC`, default `interconnect_hdr`,
empty for none). Each probe asks for the time the static run at k x 64 - 2
md ranks needs (the auto run's fitted model) plus 10 minutes. Slurm starts
a heterogeneous job only in a backfill cycle, all its parts at once, so
its wait may run longer than a single job's would; `scheduler.txt` keeps
the scheduler's settings. Palmetto's submit filter puts the CPU part in
the `interact` partition whatever partition it asks for (sbatch's
`1: Verifying interactive job limits`, `1: Setting partition to
interact`: a later part of a heterogeneous job carries no script, so the
filter takes it for an interactive job); the GPU part stays in `work1`,
the job starts only when both parts can, and the report shows the pair
as `work1+interact`. That changes little: `interact` is the same 1,090
nodes in the same priority tier (`scontrol show partition`, 2026-10-22),
its partition factor 1000 against `work1`'s 1 is worth at most 1,000
priority points under a partition weight of 1,000, against 300,000 for
fair share and 100,000 for job size (`scheduler.txt`), and its 12-hour
limit holds any probe; so the CPU part waits about as it would in
`work1`. The first survey that submitted probes
(2026-10-21, after E3's seventh job: one node, and four as the
heterogeneous job) ran this way. Both its probes started on the same A100
node, after 44 min 53 s and 47 min 19 s, so the static four-node job tied
auto in time to solution (REALLOCATION.md, Status 2026-10-22). The second
(2026-10-22, after the eighth job) waited 4 h 21 min and 4 h 24 min, both
probes again on one A100 node, and the four-node job finished 8 min ahead
of that job's auto run, which had met slow hosts. Copy the survey
directory itself (no trailing slash on the source), else its files land
in `cluster/results/`. On the login node, after the E3 job and with no
E3 job or satellite queued (the probes would compete with them, and the
script refuses):

```bash
bash cluster/queue_survey.sh cluster/results/e3_<J>     # one Slurm call a minute: about 3 minutes
"${MSC_VENV:-$HOME/venvs/mscouple}/bin/python" cluster/queue_report.py cluster/results/queue_<date> cluster/results/e3_<J>
```

Run the report at any time (it calls sacct once) and again when every probe
has started; it saves sacct's account in the survey directory and prints
each probe's wait, with each part's partition and why it waits, and the
time to solution, wait plus run, of auto against the static run on each k.
Slurm removes a probe still pending 24 hours after its submission
(`QUEUE_HOURS`); the report's `--cancel` has Slurm cancel those still
pending sooner. Either way their waits are lower bounds. Each probe makes
the scheduler gather its k nodes, as the static job would, and holds them
for a moment; the two probes also compete with each other for the A100
nodes. A survey is one sample of the queue; repeat it at other times of
day. Copy the survey directory back as the E3 results; the report reads the
saved account on the copy:

```bash
rsync -a <user>@slogin.palmetto.clemson.edu:<repo>/cluster/results/queue_<date> cluster/results/   # desktop
python3 cluster/queue_report.py cluster/results/queue_<date> cluster/results/e3_<J>                # desktop
```

## 9. E4: GPU-node growth (V100)

The second arrangement (2026-12-01; mscouple/README.md, "Growing a GPU peer
over GPU nodes"): `example_couette` as written, with MD on the GPUs of one
V100 node under Kokkos, one rank per GPU, and DPD on the node's cores. The
user's line has `-np auto` on both peers; mscouple grows MD by whole idle
GPU nodes like the base node, and each node it adds brings its cores to
DPD. Nothing of this has run yet: `in.md` under Kokkos on several GPUs, the
per-rank placement over several nodes (`--map-by seq`) and the device each
rank opens are first seen in these jobs. Job 22045171 decided and acquired
the first growth, but Open MPI 5.0.1 aborted the two-node launch ("double
free" under `--map-by seq` with two app contexts); since 2026-12-02 that
launch runs both peers as one app context (REALLOCATION.md, Status
2026-12-02).

Site facts first, on the login node (one Slurm call a minute): the V100
nodes' cores, GPUs and gres type, and their CPU types.

```bash
sinfo -p work1 -N -h -o '%N %c %G %t %f' | grep -i v100
```

Set `job_e4.slurm`'s `--ntasks-per-node` (every core) and
`--gpus-per-node=<type>:<count>` (every GPU of the node) to what that shows,
and pin one CPU type with `--constraint` (or `--exclude` the others), as the
A100 jobs pin theirs. A satellite takes only nodes with the base node's GPU
type and as many GPUs as the job holds per node, so a job holding one GPU of
a two-GPU node finds no node to grow into.

Build the Volta library once (any node, no GPU needed), then the sizing job,
the ordinary launch alone at the scripts' own 10,000 exchanges:

```bash
sbatch --export=ALL,SKIP_CPU=1,KOKKOS_ARCH=VOLTA70 cluster/job_build.slurm   # lammps/build_kk_volta70
sbatch cluster/job_e4.slurm                                                  # E4_RUNS=plain
```

Copy it back and read `plain/md.log` and `plain/dpd.log` (loop times per
exchange), `plain/coupling.log` (each rank's cores, `--display bind`) and
`gpus.txt` (the devices, whether Open MPI and UCX carry CUDA). Growth has
something to gain only when MD is the slower peer there; `md.log` must show
`hybrid/overlay/kk` and a `kokkos_device` neighbor list. If `gpus.txt`
shows no CUDA support and the MD peer of the auto run crashes in its first
exchange of atoms between GPU ranks, add `-pk kokkos gpu/aware off` to
`E4_KOKKOS` (e4.sh).

The sizing, job 22033096 (node0026, 1 Dec 2026): plain 244.0 s for 10,000
exchanges (MD loop 24.0 ms per exchange). Job 22036826 (node0125)
reproduced it within 0.15%, and its auto run's telemetry gives the two
services: MD on two V100s 24.4 ms per exchange, DPD on 37 cores 8.3 ms, so
MD is the slower peer by 2.9x and DPD waits 66% of the cycle. Its auto run held at 2 GPUs (above) and
took 253.7 s, 4.1% over plain: the null relaunch 3.6 s and about 26 ms
between 41-exchange run chunks. On the GPUs, 53% of MD's step is Modify,
host work around the four dynamic groups of `in.md` (1.2% on 62 CPU
ranks), so MD may scale poorly over GPUs; the first growth's verification
measures it. Both MD ranks are bound to package 0 while GPU1 sits on
NUMA 1, in plain and auto alike (`--map-by slot` fills package 0 first).
`gpus.txt` lists no CUDA transport for the UCX on the path; since
2026-12-01 e4.sh records the UCX Open MPI loads and all its transports.

The experiment, the auto run then the ordinary launch on the same node, at
E3's 50,000 exchanges, pinned to the class of the first two base nodes
(Xeon 6148G, two V100-PCIE-16GB). Palmetto 2 refuses phase features
(`--constraint=sphase13b`: "Phases cannot be requested on Palmetto 2"), so
the pin names the CPU type and the GPU link; `chip_type_6148g` alone would
also admit the 4-GPU NVLink nodes of phase 13a. If the site refuses the
pair, drop the constraint: auto and plain still share one base node, and
satellites still come from the base node's class first.

```bash
sbatch --time=01:20:00 --constraint="chip_type_6148g&gpu_interconnect_pcie" \
    --export=ALL,E4_RUNS="auto plain",E4_EXCHANGES=50000,E4_BOUND_MS=40 cluster/job_e4.slurm
```

It must be that long. Until a run has measured one acquisition, mscouple
prices a satellite at the pool's bound, about 6 min on Palmetto 2 (the
scheduler's grace period, the start file and the ssh check, which a GPU
satellite always gets), and a growth must repay that wait and the
relaunch. Job 22036826 ran the line above at the scripts' 10,000 exchanges,
about 4 min, and held at 2 GPUs at every consult: 2 -> 4 GPUs was predicted
to gain at most 112 s against 194 s needed (14 s relaunch plus 180 s of
saving the 360 s wait would defer). Growth needs about 16,800 exchanges at
24 ms per exchange; at 50,000 the first consult predicts about 595 s. Each
run is bounded at 2,600 s (E4_BOUND_MS=40); the job takes 36-46 min, about
76 min at worst.

**The wide case as the GPU case (owner, 2026-12-03).** `example_couette`
gives GPU-node growth nothing to gain: jobs 22056047 and 22088625 took MD
from 2 to 4 GPUs for 24.2 -> 20.6 and 22.5 -> 25.6 ms per exchange (1.21x
and 0.95x against plain). Its 51,000 atoms leave two V100s short of force
work (Pair about 5 ms per exchange at any count), half of MD's step is the
device-host copies of `in.md`'s four dynamic groups (LAMMPS syncs every
per-atom array around each GROUP fix on every step,
`lammps/src/KOKKOS/modify_kokkos.cpp`), and every node added adds
communication (REALLOCATION.md, Status 2026-12-03). `example_couette_wide`
(section 8; MD replicated 5 x 5 to 1,275,000 atoms, an exchange every MD
step, the same DPD) gives each GPU 25 times the atoms. The ordinary launch
is measured (job 22092456, 1,699 s): MD on two V100s takes 84 ms per
exchange (Modify 48, Pair 25, Bond 8) against DPD's 9 ms on 37 cores.
That job's auto run stopped after 47 s on a false alarm of the
null-relaunch check (the manager read `md.log` before LAMMPS had flushed
it; fixed in `manager.py` the same day, REALLOCATION.md). The growth run
is job 22102926 (3 Dec, base node0092): 2 -> 4 -> 8 -> 16 GPUs over seven
satellite nodes, every idle two-GPU V100 node at the time, in 458 s
against the ordinary launch's 1,674 s on the same node, 3.66x. MD took
97, 47, 26.5 and 15.1 ms per exchange at 2, 4, 8 and 16 GPUs, each step
within 4 points of its prediction; DPD kept its 37 ranks and still waited
41% of the cycle at 16 GPUs, the balance lying near 44 GPUs. Under
mscouple the pace is behind LAMMPS's own loop by what LAMMPS/Kokkos spends
at the end and start of every `run` chunk of this many atoms, once per
telemetry window of about 1 s: 0.17 s per window at 2 GPUs (9-16% of the
pace), 0.035 s at 16 (4%).

First count the idle nodes a growth could take (one Slurm call): 16 GPUs
need seven besides the base node, 8 GPUs three.

```bash
sinfo -p work1 -N -h -o '%N %G %t' | grep 'v100:2' | grep -c idle
```

Then the auto run and the ordinary launch on one base node, 20,000
exchanges (the length the paper compares E3's wide runs over):

```bash
sbatch --time=02:10:00 --constraint=gpu_interconnect_pcie \
    --export=ALL,E4_INPUTS=example_couette_wide,E4_RUNS="auto plain",E4_EXCHANGES=20000,E4_BOUND_MS=150 cluster/job_e4.slurm
```

`gpu_interconnect_pcie` is carried by the 103 two-GPU V100 nodes (6148G
with 16 GB cards, 6248G with 32 GB) and by none of the 4-, 8- and 16-GPU
V100 nodes, so the base node is one a satellite can match (job 22088625's
base was the 8-GPU node nodeau03, its satellite a 6148G node). If the site
refuses the constraint, drop it. Each run is bounded at 3,600 s
(`E4_BOUND_MS=150`); the ordinary launch takes 28 min and the auto run
took 7.6 min with seven nodes there (about 35 min when none is: the
two-GPU pace above), so the job takes 40-65 min (job 22102926: 42).
The first lines to read: `plain/md.log`'s loop time (MD on two V100s),
`auto/manager.log`'s `segment` lines (job 22102926: 2 -> 4 -> 8 -> 16 GPUs,
DPD staying at 37 ranks on the base node while MD is the slower peer) and
each growth's verification.

**When no V100 node is idle: the P100 nodes (prepared 2026-12-03; both
jobs so far, 22095741 and 22098545, failed at CUDA start, below).** At the six E4 job starts of 1-3 December the idle two-GPU V100
nodes numbered 28, 22, 63, 56, 0 and 1. Of the 60 two-GPU P100 nodes
(phases 11 and 12: 28-core E5-2680v4, FDR), 55 to 60 were idle every time.
The case runs there unchanged once a Pascal build exists; the scripts pick
`lammps/build_kk_pascal60` from the GPU's compute capability (6.0). The
build needs no GPU:

```bash
sbatch --export=ALL,SKIP_CPU=1,KOKKOS_ARCH=PASCAL60 cluster/job_build.slurm
sinfo -p work1 -N -h -o '%N %G %t' | grep 'p100:2' | grep -c idle
sbatch --gpus-per-node=p100:2 --ntasks-per-node=28 --time=02:50:00 \
    --export=ALL,E4_INPUTS=example_couette_wide,E4_RUNS="auto plain",E4_EXCHANGES=20000,E4_BOUND_MS=200 cluster/job_e4.slurm
```

The options on the command line replace the job script's V100 values: two
GPUs and 28 cores per node, so DPD starts on 25 ranks. Nothing is measured
on these nodes. A P100 is put at about 1.5 times a V100's time for the
force work and the host copies at about the same, so MD on two P100s at
roughly 110-130 ms per exchange and the ordinary launch at about 40 min;
`E4_BOUND_MS=200` bounds each run at 4,600 s. The first job there also
tests what no job has yet: the Pascal build, Open MPI between these FDR
nodes, and 0.64 million atoms on a P100. The job script's `--mem=64G`
stays (node0005 granted it).

Job 22095741 (7ea3d99e, base node0005) measured nothing: the Pascal build
loaded, `nvidia-smi` listed both P100s (driver 580.178.04, the V100 nodes'
version), and both runs failed within a second in Kokkos's first CUDA call
(`cudaGetDeviceCount(&count) error( cudaErrorUnknown)`), the ordinary
launch as well as mscouple. Job 22098545 (9dcecd86, base node0039) failed
the same way, and the CUDA start test that every E4 job now runs placed
the fault in the driver library alone: `cuInit` of libcuda.so.1 in a bare
Python process returns 999 (CUDA_ERROR_UNKNOWN), with nvidia-uvm loaded,
its device file present and both GPUs in the default compute mode. Two
P100 nodes of two: not a fault of one node, and `--exclude` does not help.
The same test passes on the V100 node0092 (job 22102926) with the same
modules, kernel and driver version, so the modules alone are not the
cause.
That test's record is the end of `gpus.txt` (`lib_cuda_probe` in lib.sh):
the device files, the kernel's device numbers and modules, then four tests
whose result lines start with `driver:` (the driver library alone),
`no modules:` (the same call in an empty environment with the system's
python), `runtime:` (the toolkit runtime of the Kokkos build) and
`after MPI_Init:`; since 2026-12-03 (night) e4.log repeats those lines in
its warning, and a failed driver test leaves a system-call trace,
`gpus.strace`. The probe job writes the same record for one named node in
a few minutes and adds Kokkos through the library and through the
executable:

```bash
for n in node0039 node0009; do sbatch --nodelist=$n cluster/job_gpu_probe.slurm; done
cat cluster/results/gpu_probe/gpuprobe.log        # one result line per node, with CUDA's return codes
```

When `driver:` and `no modules:` both fail, the fault is below this
software and its modules (the node's driver set-up: a CUDA program of any
kind fails there) and the P100 nodes need the cluster's support, with the
record and the trace as the report. When `no modules:` passes and
`driver:` fails, it is this job's environment; when `driver:` passes and
`runtime:` fails, the toolkit module on these nodes. Until then no P100
job can run. mscouple's own check of a new GPU
node asks `nvidia-smi`, which passes on such a node: a grown launch onto
one fails once, the manager bars the node its log names and goes on with
the others.

In `auto/manager.log` the `segment` lines name both counts (`md ranks 4,
...; dpd ranks 75, 2 node(s)`), `hosts.segNN` lists the host of every rank
in order (one line each), each segment's `md.driver.log` names the GPU of
every rank (`GPU of each rank: its ordinal on its host`), and each grow
line names the GPUs and slots a satellite brought. Results come back as
E3's do:

```bash
rsync -a --exclude '*.restart' <user>@slogin.palmetto.clemson.edu:<repo>/cluster/results/e4_<J> cluster/results/
```
