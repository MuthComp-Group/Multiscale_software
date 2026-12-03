# mscouple

Couple two LAMMPS simulations through MUI and let the software choose the CPU
peer's rank count while the run is in progress (or, when the expensive peer
runs on GPUs, its GPU nodes, whose cores then go to the CPU peer). You write ordinary LAMMPS
scripts with one `fix mui` each and launch them with the mpirun
line you would type anyway, with `python -m mscouple` in place of `mpirun`
and `-np auto` for the CPU peer. There is no launcher script, no parameter
file and nothing to tune.

```bash
python -m mscouple --bind-to core \
    -np auto lmp -in in.md : \
    -np 1 lmp_kk -k on g 1 -sf kk -pk kokkos newton on neigh half -in in.dpd
```

The same scripts also run without mscouple, with a fixed allocation:

```bash
mpirun -np 4 lmp -in in.md : -np 1 lmp_kk -k on g 1 -sf kk -in in.dpd
```

## Install

Like MUI, mscouple sits next to LAMMPS and adds a command to it.

1. Put `mscouple/` next to your LAMMPS tree and link the fix into it (the MUI
   headers must already be in `lammps/src/mui`):

   ```bash
   python mscouple/install.py lammps        # --copy to copy instead of symlink
   ```

2. Build LAMMPS as a shared library, once for each build you use (for
   example CPU and Kokkos/CUDA):

   ```bash
   cmake -S lammps/cmake -B lammps/build -D BUILD_SHARED_LIBS=on -D PKG_MOLECULE=on \
         -D PKG_DPD-BASIC=on -D CMAKE_CXX_COMPILER=mpicxx
   cmake --build lammps/build -j
   cmake --build lammps/build --target install-python   # the lammps Python module
   ```

   A Kokkos/CUDA build names one GPU architecture, so there is one per GPU
   type, for example `lammps/build_kk_ampere80` for an A100 (`VOLTA70` for a
   V100, `HOPPER90` for an H100):

   ```bash
   cmake -S lammps/cmake -B lammps/build_kk_ampere80 -D BUILD_SHARED_LIBS=on \
         -D PKG_MOLECULE=on -D PKG_DPD-BASIC=on -D PKG_KOKKOS=on \
         -D Kokkos_ENABLE_CUDA=on -D Kokkos_ENABLE_OPENMP=on -D Kokkos_ARCH_AMPERE80=on \
         -D CMAKE_BUILD_TYPE=Release -D "CMAKE_CXX_FLAGS_RELEASE=-O3 -DNDEBUG" \
         -D CMAKE_CXX_COMPILER="$PWD/lammps/lib/kokkos/bin/nvcc_wrapper"
   cmake --build lammps/build_kk_ampere80 -j
   ```

   Keep the release flags explicit: a cache whose first configure failed
   keeps them empty, and nvcc_wrapper then compiles all host code, MUI and
   the fix included, at -O0: the GPU peer's MUI work runs about 16 times
   slower.

3. Make mscouple importable: `pip install ./mscouple` (this also provides a
   `mscouple` command and installs `mpi4py`), or run it without installing
   as `python path/to/mscouple ...`.

Every rank loads `liblammps.so` from the directory of the executable named
on the command line, so `lammps/build/lmp` and `lammps/build_kk_ampere80/lmp` select
their own builds, and no library symlinks are needed.

## The command line

```
python -m mscouple [--run-dir DIR] [mpirun options] -np auto|N EXE [LAMMPS options] -in SCRIPT \
                                                  : -np M     EXE [LAMMPS options] -in SCRIPT
```

- **Malleable peer:** the peer written `-np auto`. Outside a batch system it
  starts at the rank ceiling derived from the node, which is the
  SMT-capable cores minus the fixed peer's ranks; under a scheduler, see
  below. Without `auto`, mscouple picks the first peer that
  does not request a GPU and starts it at the `-np` you wrote. A peer
  written `-np auto` that requests GPUs grows by GPU nodes instead, and the
  other peer may then be written `-np auto` too (see "Growing a GPU peer
  over GPU nodes").
- **Fixed peer:** keeps `-np M` for the whole run.
- **Pass-through:** everything else goes where mpirun would send it.
  Options before the first `-np` go to mpirun. Options between `-np` and
  the executable go to that app context. Everything after the executable
  goes to LAMMPS, `-var` included.
- **Peer names:** taken from the script names (`in.md` gives `md`). They
  are used for file names only.
- **Output:** written to `DIR`, which defaults to
  `mscouple-<peer>-<peer>-<id>/` in the current directory, named after the
  two scripts and the first eight hex digits of the run's identity
  (`mscouple-md-dpd-3f2a9c1e/`), so runs of other scripts, inputs or `-var`
  values never share a directory.
  It holds one `segNN/` directory per segment with that segment's LAMMPS
  logs, output files, restarts and telemetry, plus `manager.log`,
  `segments.jsonl`, `decisions.jsonl` and `run.json`. The same command
  started again continues an unfinished run there; see "Time limits,
  failures and continuing a run".

## Batch systems

Inside a SLURM or PBS job the command line is the same. mscouple reads the
allocation from the scheduler (`SLURM_TASKS_PER_NODE`, or
`SLURM_JOB_CPUS_PER_NODE` over `SLURM_CPUS_PER_TASK`, or `PBS_NODEFILE`):

- **Ceiling:** every allocated slot minus the fixed peer's ranks.
- **Placement:** the fixed (GPU) peer is launched first, so it takes the
  first slot of the first node.
- **Start:** the CPU peer starts at the first node's remaining slots, less
  one that is kept for mscouple's own process when every core of the node
  carries a slot (so a 64-slot GPU node with one GPU rank starts 62 CPU
  ranks). It grows across nodes only when the model predicts that the extra
  ranks shorten the run, and no farther than the balance point, where its
  time per exchange meets the accelerator peer's (slots your job holds
  beyond it stay idle); a growth that does not deliver is reverted. If
  that count forms a poor processor grid for your box (a prime count gives
  LAMMPS a thin slab), it moves to a grid-good count below it when that is
  needed or pays, or with the first safety checkpoint when the controller
  predicts that count no slower; an accelerator-bound start probes the
  release direction at that checkpoint instead. See "Rank counts and the
  processor grid" and "Probe of the release direction".
- **Manager core:** mscouple's own process polls files, runs the
  controller and asks the scheduler, so it pins itself to one core of the
  first node: a core beyond the node's slots when there is one (on the
  desktop, an efficiency core), else the last core, whose slot the start
  leaves free. On a single-node allocation the ceiling stays one below the
  slots as well, and a launch over satellites lists the first node with one
  slot less, so the core stays free at any count. On a job of several nodes
  a count past the first node fills it (mpirun places by slot), and the
  manager then shares its core. `mpirun` itself is started with the CPU set
  mscouple had before pinning, so your `--bind-to` options apply unchanged.
  `manager.log` names the core.
- **Relaunch:** each segment is a new `mpirun` inside the same allocation.
  The run directory must be on a filesystem every node sees.
- **MPI:** use `mpirun` or `mpiexec` (Open MPI or MPICH). `srun` does not set
  `MPI_APPNUM`, which MUI needs to split the two peers.

To check what mscouple sees in a job before running anything, put
`python -m mscouple.allocation --fixed-ranks M` (M is the fixed peer's `-np`)
in the job script; add `--np N` when the CPU peer is written `-np N` rather
than `-np auto`. It prints JSON: the slots it detected and the scheduler
variables they came from, this node's logical CPUs and SMT cores, the job's
end as squeue reports it, whether growth into idle SLURM resources would be
active and the whole idle nodes and spare cores it sees, the rank ceiling, starting count and
node size the manager would derive, and the core it would pin itself to.
Nothing is launched or submitted. Compare it with `scontrol show job -d`,
since a job script that sets only `--cpus-per-task`, or counts hardware
threads, changes what mscouple reads.

### Growing into idle nodes and spare cores (SLURM)

A SLURM job only needs to reserve the GPU node. mscouple works like DMR
malleability, but starts on its own: the controller may aim above the slots
the job holds, up to those plus what the job's partition offers now
(`scontrol -o show node`, read at most once a minute):

- whole idle nodes without GPUs, every core of each (fewer when the node's
  free memory holds fewer at your job's memory per CPU);
- spare cores of partly used nodes. A node with a free GPU is never used,
  idle or partly used, so CPU ranks do not strand a GPU another job could
  use; cores a site keeps for GPU jobs (`RestrictedCoresPerGPU`) are not
  counted.

Nodes in any other state, or with a flag such as drained, planned for a
pending job, reserved or powered down, are not offered. When the site gives
every job a constraint over its network fabrics (`Features=[a|b|...]`, as
Palmetto 2 does for its interconnects), only nodes that carry every one of
those fabrics your job's nodes carry are offered (on Palmetto 2's A100
nodes, interconnect_hdr and interconnect_25ge). A slot is a physical
core (with hyperthreading, one per core), and a node offers no more slots
than its free memory holds at your job's memory per CPU. With each decision
the manager tells the controller the node count and launch path
a move onto new nodes would take, which no boundary may have measured yet, and
how long a satellite takes to start (the slowest start measured in the run,
else the time the pool allows: its grace period plus 20 s for a first ssh
check). When its pick needs more slots than the job holds:

- **Acquire:** `elastic.py` covers the slots with at most two extra jobs
  ("satellites"), each naming its nodes (`--nodelist`), in the same
  partition and account, with the parent's remaining time limit, not
  requeued:
  - whole idle nodes first, by best fit: the smallest node that covers the
    slots needed (several, the largest first, when no single node does), so
    the run holds no more of a node than it needs and grows into further
    nodes when it needs more; every slot each node offers, which keeps other
    jobs off those cores (sites refuse `--exclusive`, and Palmetto 2 refuses
    `--mem=0`), at your job's memory per CPU;
  - the rest from spare cores: the slots still needed, from the nodes with
    the most spare cores (the fewest nodes), at your job's memory per CPU;
    Slurm decides how many tasks each node gets.

  A satellite may only start promptly: within the grace period. In a busy
  partition a job like it starts in a backfill cycle, which begins
  `bf_interval` seconds after the previous one ended and may run
  `bf_max_time` seconds, so the grace period is 20 s plus both of the
  site's values (`scontrol show config`; 80 s with Slurm's defaults). If
  sbatch refuses a satellite, Slurm's message and the options are logged.
  Once running a satellite writes its node list and tasks and CPUs per node
  to a file in the run directory, and the manager waits for that file. If
  no file has appeared by the end of the grace period (a shared filesystem
  may show it late), one `squeue` decides, and the CPUs Slurm allocated on
  each node (`scontrol show job -d`) give a running satellite's slots. A
  satellite that is not running is cancelled with its pending reason in the
  log, the run carries on at the slots it already holds, and nothing is
  offered again for 5 minutes. Scheduler queries that repeat are
  at least a minute apart, as
  sites ask of Slurm commands in a loop: the node list is reused for a
  minute, acquisitions start at least a minute apart, and a satellite checks
  for its parent job once a minute. The
  simulation keeps running while the manager waits for the satellite, and
  the stop cycle is placed only afterwards, ahead of the cycle the peers have
  reached by then.
- **Launch:** the next segment's `mpirun` reads a hostfile
  (`<run-dir>/hosts.segNN`) that lists the job's own nodes first, then the
  satellites (the first node with one slot less when the manager keeps a
  core there). The SLURM variables are removed from its environment and
  remote ranks are started over ssh, because the job's own startup reaches
  only its own nodes. With Open MPI, `mpirun` is given the prefix of its own
  installation when its remote daemon (`orted`, or PRRTE's `prted` in Open
  MPI 5) lives there, so the remote daemons start without your modules,
  and it starts every remote daemon itself (no tree spawn). The MPI must be
  able to start daemons over ssh: `ompi_info | grep "MCA plm"` (Open MPI 4)
  or `prte_info | grep "MCA plm"` (Open MPI 5) lists `rsh` or `ssh`; a build
  without one (Palmetto 2's openmpi/4.1.6) cannot grow into other nodes. The
  cluster must allow ssh into nodes of your own jobs (`pam_slurm_adopt`). The first satellite is
  checked with a non-interactive ssh, which also logs the locked-memory
  limit there (it decides whether MPI may use InfiniBand); if the check
  fails, ssh's message is logged, the satellite is cancelled and growth is
  turned off for the run. Growth is also turned off when a launch over
  satellites stalls, or fails without its log naming a host, before the
  peers' first coupled window while no launch over satellites has reached
  one yet, and at the second launch over satellites that stalls before its
  first coupled window or fails there naming a host on such an unproven
  path (the first named host is only dropped): the launch path is then the
  suspect, not the count or the node. Until a relaunch has been measured, a
  launch over satellites may take three times the sum of one minute and the
  first segment's time to its first coupled window (setup and any uncoupled
  equilibration included) before the manager ends it as hung and retries on
  the job's own nodes.
- **Release:** when the controller gives ranks back, satellites no longer
  needed are cancelled at the boundary and their resources return to the
  cluster. All satellites are cancelled when the run ends, and a satellite
  also lets go by itself once squeue has not seen the parent job three times
  in a row, a minute apart.
- **Slow hosts:** a growth that missed its predicted cycle with the time
  outside the pair compute (or the pair work) risen blames hosts the
  boundary added, and the count is relaunched on other slots. The fix
  reports each host's Pair and Comm times, so the blame names the host
  whose ranks compute the pair interactions slower per atom or spend more
  time communicating; without them (an older build) it falls on the node
  class (core layout and `scontrol` features) the segment before did not
  run. After every growth the hosts it added are also checked on their own:
  a host whose ranks take at least 7% longer per atom for the pair
  interactions than those of every host held before is replaced whenever
  that pays, also after a growth of many times the ranks, whose cycle
  cannot show one slow node. The slow host alone leaves its satellite job
  (`scontrol update` shrinks the job to its other nodes) and only its slots
  are acquired anew, unless it is the job's first node, which runs the
  job's script: then the whole satellite goes, as before. Where the site
  refuses that shrink, the replacement is given up and satellites leave
  whole from then on. A replacement that
  runs slower than the hosts it replaced is blamed in turn and the growth
  undone. Blames last for the run only: nothing is kept between runs, so
  every run finds its slow nodes anew.

Segments that fit in the job's own allocation launch exactly as before. A
pick of 70 ranks in a 64-slot job needs 8 more slots (one is the GPU
peer's, one the manager's): one whole idle node of 64 cores, or else 8 spare cores. PBS jobs
keep the slots of their allocation.

`example_couette/job_mscouple.slurm` is a complete job script: SBATCH
resources, site modules, and the one mscouple line. It runs the CPU build,
`lammps/build`, and the Kokkos build for the node's GPU,
`lammps/build_kk_<arch>` (Install, step 2). That script names its run
directory after the job (`--run-dir results_mscouple_${SLURM_JOB_ID}`), so
every job starts a new run; leave `--run-dir` out, or give a fixed name, to
let a resubmitted job continue the previous one.

### Growing a GPU peer over GPU nodes (SLURM)

When the expensive application runs on GPUs, for example MD under Kokkos on
the GPUs and DPD on the CPU cores, write `-np auto` on the GPU peer:

```bash
python -m mscouple --bind-to core \
    -np auto lmp_kk -k on g 2 -sf kk -pk kokkos newton on neigh half -in in.md : \
    -np auto lmp -in in.dpd
```

- **Unit:** the GPU peer runs one rank per GPU. It starts on every GPU the
  job holds and grows by whole idle nodes like the base node: the same GPU
  type, as many GPUs as the job holds per node, all of them free, and every
  core. Ask the job for every GPU and every core of its node (on a 40-core
  node with two V100s, `--gpus-per-node=v100:2 --ntasks-per-node=40`). Nodes
  with more GPUs than the job holds on its node are not used, so a growth
  never strands a GPU.
- **The CPU peer:** written `-np auto`, it starts on the cores of the
  base node, all but one per GPU rank and the manager's core. A change of
  the GPU count keeps its count while the decision's model has the GPU
  peer still the slower at the new count (below the balance with the CPU
  peer, or slower at any count): cores it does not need buy nothing and
  would spread its collectives and halo over more nodes. At the balance it
  takes the cores of the nodes the GPU count runs on, the largest count at
  or below them that its processor grid suits (its box is known from its
  first status). A GPU count launched before keeps the CPU count it ran
  with. Written `-np N`, it keeps N ranks, which must fit beside the GPU
  ranks on the job's own nodes.
- **Decision:** the controller decides the GPU count as it decides a CPU
  count: a change must be predicted faster by more than the noise and
  repay its transition and the acquisition over the exchanges left;
  growth stops at the balance with the CPU peer; every change is verified
  and undone when it did not make the run faster. The GPU peer's LAMMPS
  timer categories (Pair, Comm) are not read, since CUDA kernels run
  asynchronously: its service is modelled as `a/n + b`, from ideal scaling
  at one count, and the slow-node test is off. One step goes at most to
  twice the largest GPU count measured (not to the count that would match
  the CPU peer under perfect scaling): `a/n + b` cannot see the
  communication that grows with the node count. The CPU peer's service is
  taken as unchanged by a growth (the cores a growth adds are not
  credited), so the balance with it, when the model gives one, stops
  growth early, never late. In `decisions.jsonl` the `cpu_*` fields
  describe the malleable GPU peer and the `gpu_*` fields the CPU peer.
- **Run length:** a growth beyond the nodes held must repay the wait for
  a satellite, priced at the pool's bound until the run has measured one
  acquisition: on Palmetto 2 about 6 min (the scheduler's grace period,
  the start file and the ssh check every GPU satellite gets). A shorter
  run never grows: `example_couette` at 24 ms per exchange on two V100s
  needed about 16,800 exchanges, while its scripts run 10,000.
- **Placement:** when a segment spans several nodes, mscouple places every
  rank itself: a hostfile with one rank per line (Open MPI `--map-by seq`,
  which replaces any `--map-by` on your line; binding options stay), the GPU
  peer's ranks first, one per GPU of each node, then the CPU peer's on the
  cores left, node by node. That launch runs both peers as one app context
  (Open MPI 5 aborts a two-app launch under `--map-by seq`): every rank
  starts the driver with a table of both peers' arguments and takes its
  peer's row by its rank. App-context options (between `-np` and the
  executable) must then be the same for both peers, or growth stays off. Each GPU rank takes the GPU of its ordinal among
  the GPU ranks on its node (the driver appends `d <ordinal>` to the
  `-k on ...` keywords), so the device does not depend on how mpirun numbers
  the node-local ranks, and `g N` only needs to be at least 1. The base
  node's `CUDA_VISIBLE_DEVICES` is not forwarded to other nodes; every ssh
  check of a new GPU node also counts the GPUs a session there sees.
- **Releases** keep the nodes the next GPU count runs on; a satellite of
  several nodes gives up those it no longer needs (`scontrol update`), and
  they may be offered again.
- **MPI:** with more than one GPU rank, Kokkos uses GPU-aware MPI when the
  library reports it (Open MPI's `MPIX_Query_cuda_support`) and turns it off
  otherwise; an MPI that cannot report it needs `-pk kokkos gpu/aware off`
  on the GPU peer's line.

Without a batch system, and with `--no-grow`, the run keeps the GPUs of
its node. A job of several nodes needs the SLURM pool, which names them.

## What happens during a run

- **Driver:** each rank runs `driver.py`, which feeds your script to LAMMPS
  through the library interface one command at a time. It adds telemetry,
  a manifest and resume keywords to the `fix mui` line; your
  physics commands are unchanged. It splits `run` commands into chunks of
  one telemetry window, so the run can stop after any coupling exchange.
  Before the first run of each launch it balances the CPU ranks' pair work
  once (`run 0`, then LAMMPS's `balance ... shift ... weight neigh`) along
  the dimensions the processor grid splits and the box does not wrap: with
  `newton on`, the pairs across a cut through a non-periodic dimension are
  all computed on its lower side, so a grid with two layers there would run
  at the pace of the lower layer. Periodic dimensions keep their cuts,
  since a fluid's load along them moves with the atoms. Balancing moves
  only the cuts between ranks. It is skipped with KOKKOS, for a first run
  with `pre no`, when the grid splits no non-periodic dimension, and when
  your script issues `balance`, `fix balance` or `comm_style` itself. When
  the CPU ranks span several hosts, the first window of each launch also
  measures every host's Pair time per atom, and the driver then narrows
  the slower hosts' slabs along a periodic dimension (`balance 1.0 x ...`)
  so that every rank's pair work takes about as long; the controller drops
  that first window anyway, as the post-restart transient.
- **Manager:** `manager.py` reads both peers' telemetry files by offset
  and asks the controller (`controller.py`, in the same process) for a rank
  count after every new window. The controller keeps each measured count's
  operating point (median cycle and each peer's active service, with a
  noise estimate that includes the load drift the run shows) and predicts
  an unmeasured count from the nearest measured one: the CPU peer's service
  split by the LAMMPS timers it reports (the Pair and Neigh work scaled as
  1/n, the Comm time as a sub-domain's surface, with its own value once the
  run spans more than one node, the rest held; nothing fitted), or, when
  your script turns LAMMPS's timers off, as `a/n + b`, fitted from the run
  itself, plus a strong-scaling rollover term shaped by your box's ghost
  volume once three counts are measured;
  the accelerator peer's service from its current measurement plus a
  per-rank slope when the run shows one (never below the smallest service
  measured; a slope measured precisely across rank changes far enough apart
  to identify it is followed one such step further, so each further
  release is measured first), except at a measured count whose own measurement
  differs by more than the drift the run shows (then that measurement, so
  a count measured faster can be returned to); the cycle as the expected
  maximum of the two. Candidate counts respect the processor grid LAMMPS builds,
  including your `processors` command. Once the controller reports
  converged, stationary telemetry, the manager asks after 2, 4, 8, ... up
  to 64 windows; the controller still reads every window, and
  non-stationary telemetry brings the manager back to every window.
- **Rank change:** the objective is wall time. A change is made only when
  its predicted saving is significant against the measured noise and
  repays the measured cost of a relaunch over the remaining exchanges (onto
  more nodes than a boundary has reached, also inside your allocation, a
  bound scaled from the launch measured at the nearest node count). A
  growth, which is measured right after it and undone when it ran slower,
  is judged on its expected saving, net of the cost of undoing it at the
  chance it is not faster; a release keeps a stricter bound. While the
  CPU peer is the slower, one step may reach the count that would match
  the accelerator if the CPU code scaled perfectly (never past the true
  balance point), or twice the largest count measured, whichever is
  larger. Growth stops at the balance: no step goes past the first
  candidate count at or above the count where the CPU peer's predicted
  time per exchange meets the accelerator's, and none is made once the
  CPU peer is the faster, inside your allocation as beyond it (past that
  point more ranks only make the accelerator wait less often, a few
  percent of the cycle for about twice the CPUs). A move back to a count
  already measured must also have been predicted for long enough that the
  time it would have saved repays that cost (lazy capacity provisioning).
  A change to a count not measured yet is made at once inside your
  allocation, and beyond it the slots are asked for at once (the run goes
  on while they are acquired, and the saving is checked again when they
  arrive); of two such changes the one inside your allocation goes first.
  Ranks you already hold are never given up to save resources, only when
  fewer are predicted, and then measured, to be faster (and once to probe
  the release direction, below). After each change the new count is compared with
  the old over matched telemetry windows; a change that made the run
  significantly slower is undone and the counts beyond it are not tried
  again, and one measured slower within the noise is undone and only that
  count is set aside. Both peers
  then stop at the same coupling cycle and write restarts; the two peers
  agree on that cycle through the coupling, and a stop they could not agree
  on in time is placed again further ahead. mpirun is relaunched with the
  new count, and the driver replays your script from the top: it restores
  the restart and skips completed runs and state-creating commands. The
  telemetry window of the new segment is sized from the cycle time the
  controller predicts at the new count.
- **Null relaunch:** before any rank change, one relaunch at the same count
  confirms that your script survives checkpoint and replay with identical
  thermodynamic output. It is placed once the controller first reports
  stationary telemetry.

## Time limits, failures and continuing a run

Nothing here needs a setting or a change to your job script.

- **Job end:** inside a SLURM job mscouple asks `squeue` for the job's time
  left once a minute (falling back to its end time, then to
  `SLURM_JOB_END_TIME`). The controller weighs a rank change only against
  the exchanges that fit before the job's end, and once the end comes within
  reach both peers stop at a cycle chosen so that their checkpoint completes
  a reserve ahead of it: three times the slowest checkpoint measured so far
  (one minute is assumed before the first), at least 30 s. The run then
  stops without a relaunch, and `run.json` says `checkpointed`. A boundary
  after which a new segment could not reach its own final checkpoint ends
  the run the same way. PBS time limits are not read yet.
- **Signals:** SIGTERM or SIGUSR1 sent to the mscouple process itself
  (`kill -USR1 <pid>`) makes both peers checkpoint at the earliest safe
  cycle, and the run stops. A signal sent to every process of the job also
  reaches mpirun and the peers; if they die with it, as they do at SLURM's
  time limit, the run keeps its last verified checkpoint and is not
  relaunched.
- **Watchdog:** inside a coupled run, a segment that writes no telemetry
  and no status for 30 s, or for 20 telemetry windows when that is longer,
  is taken as hung. At a stop and after the script the allowance grows to
  three checkpoint times. Between `run` commands and in uncoupled runs after
  the coupled phase (after an `unfix` of the coupling fix) the same
  allowance holds once the drivers split uncoupled runs into chunks of one
  telemetry window, which they do from the second segment on, when both
  peers' coupling cadences are known; in the first segment the watchdog is
  off there. The silence of the first segment's setup and uncoupled
  equilibration is not timed. A relaunch's setup is timed at three times
  the slowest relaunch measured in this job over the same launch path and
  node count; the first launch over a new path or onto new nodes (the first
  satellite) is allowed three times the sum of the replay measured
  elsewhere and one minute. Until a relaunch has been measured, a launch
  over satellites is allowed three times the sum of one minute and the
  first segment's time to its first coupled window; other relaunches are
  then not timed. A command other than `run` that computes longer than the
  allowance after the coupled phase of a later segment (a long `minimize`)
  is taken as a hang.
- **Retry:** a hung segment is terminated, and a segment whose `mpirun`
  fails ends; either is relaunched once from the last verified checkpoint
  pair (or from the start, before the first boundary). When the failed
  segment was the first at a new rank count, the retry returns to the count
  that ran up to that checkpoint, and a continuation of the run does too.
  The new count is banned for the rest of the run when it failed before its
  first coupling exchange (a decomposition, memory or launch fault) or fails
  a second time, unless a satellite host took the blame, the hung launch
  spanned satellites, or a launch over satellites failed before its first
  coupled window without naming a host while none had reached one (the
  launch, not the count, is then the suspect; growth may also be turned
  off, see Launch). When the failed launch spanned satellite nodes, the host
  `mpirun` names in its error message is dropped for the rest of the run; if
  it names none, or if mscouple terminated a hung segment (the messages
  `mpirun` writes then name the nodes of the ranks mscouple's own signal
  ended), the retry runs on the job's own nodes and no host is blamed. A
  second failure from the same checkpoint stops the run, with that
  checkpoint kept for a continuation. A segment whose peers both wrote
  their checkpoint at the stop (or finished the scripts) before `mpirun`
  exited with an error or hung at teardown keeps its result; the exit is
  logged.
- **Safety checkpoints:** while the rank count holds, a boundary at that
  count (unless the start snap or the probe below rides on it) is placed
  every 100 times the measured relaunch cost, at least every 30
  minutes, so that these boundaries cost at most 1% of the run. Up to a
  relaunch of 36 s that is every 30 to 60 minutes; a costlier relaunch
  spaces them further, and a failure then loses more than an hour of work.
  None is placed when the job's final checkpoint, or the end of the run,
  comes soon enough to keep the work at risk within that interval (an hour
  at least), and while the
  controller is still verifying a rank change, up to the same bound. If the
  controller has not yet found the telemetry stationary, the first one also
  serves as the null relaunch. Developer schedules (`--boundaries`) get
  none.
- **Probe of the release direction:** a run that holds a count no
  measurement lies below, typically mscouple's own start at the ceiling,
  cannot predict fewer ranks faster: below it neither the CPU peer's
  scaling nor the accelerator peer's dependence on the CPU count has been
  measured. Its first safety checkpoint, which it pays for anyway, then
  relaunches at the largest candidate count far enough below to measure
  both (at most about 0.77 times the count: 7 -> 5, or 62 -> 45 on a box
  whose grid skips 46 and 47) when the controller predicts that count no
  slower, and the controller decides from the count measured there: back
  up (the count left stays a return target, grid-good or not), further
  down, or stay. Its own measurement ends further probing, so it happens
  once per run unless the probe's segment fails before its telemetry is
  steady; it never happens while the controller wants more ranks or
  verifies a change. It replaces the start snap below when the start is
  merely off the grid (the probe lands on a candidate); a start that breaks
  pinned `processors` factors snaps first. The move goes into the
  controller's history as a release marked `probe`, which is neither
  verified nor undone. If the probe's segment is cut by the job's end
  before its telemetry is steady, the run stays at the probe count, which
  was predicted no slower. If it fails, the retry returns to the count it
  left and nothing is compared across the retry: a failure before the
  probe count's telemetry is steady leaves no measurement, and the probe
  may be made again; a later one keeps what the probe measured (the probe
  count and its comparison with the count left), which ends probing. A run
  or job shorter than about an hour has no safety checkpoint and so never
  probes. A continuation job's restart is not itself a probe, but a probe
  on a checkpoint that the job's end turns into the final one carries over
  to the next job's restart, without the comparison across its boundary.
- **Restarts kept:** only the restart files of the last two verified
  boundaries stay on disk; older ones are deleted, with their checkpoint
  records, logs and telemetry kept.
- **Continuing:** `run.json` records the run's identity, its state and its
  last verified boundaries. The identity is a hash of both scripts, their
  LAMMPS options (`-var` values included), the files they read (data,
  restart, molecule and potential files, file-style variables and
  `include`d scripts, found as the driver finds them, after `-var` and
  index/string variables are substituted) and the environment variables
  they read with `variable ... getenv`. Start the same command again in the
  same directory, for example from a resubmitted job, and mscouple continues
  a `mscouple-<peer>-<peer>-<id>[-N]/` of that identity (or a
  `mscouple-<peer>-<peer>[-N]/` from an earlier version) when that run did
  not finish, a verified checkpoint pair is on disk and no other mscouple
  process holds the directory. The continuation resumes from that pair at
  the rank count the run had reached (lowered to what the new allocation
  holds), does not repeat a null relaunch that passed, and keeps the
  controller's history: a rank change the previous job made just before it
  ended is still compared with the count it left, in the continuation's
  first segment. A finished run or a run that cannot continue (a
  failed null relaunch, peers with different coupling cadences) leaves the
  next start a new directory with the next suffix
  (`mscouple-md-dpd-3f2a9c1e-2/`), and so does a directory another mscouple
  process holds: two jobs of one identity started at once run side by side.
  Changed scripts, inputs or options give another identity and so another
  name. With `--run-dir DIR` the same rules apply to DIR, and a non-empty
  DIR that cannot be continued is refused. A script whose file names come
  from something else (`shell`, `python`, an equal-style variable) is
  identified by its text alone; give such runs their own `--run-dir`.

## Rank counts and the processor grid

LAMMPS splits the CPU peer's box into a grid of `px x py x pz` sub-domains,
one per rank, choosing the factorization with the smallest surface among
those your `processors` command allows. Some counts make poor grids: a prime
count can only form a `1 x n x 1` slab much thinner than the ghost cutoff.
Once the CPU peer's driver reports the box, the ghost cutoff and the factors
your `processors` command pins, `grid.py` replicates that choice, and the
controller only moves to grid-good counts (up to the slots held; above them,
whole nodes), with two exceptions that return to a count already run: a
revert to the count a failed change left, and a return to the count a probe
left. The manager logs the candidate list in `manager.log`, and:

- **Start:** your `-np N` is launched as written, with a note in
  `manager.log` if its grid is poor or cannot keep your `processors`
  factors. A start mscouple derived itself is launched before the box is
  known, but the factors your `processors` command pins are read from the
  script first (literal numbers, `-var` values and index or string
  variables; not equal-style variables or commands inside an `if`), so it
  starts at the largest count at or below the derived one that keeps them.
  If the start is not grid-good, it moves to the best candidate below it
  only when that is needed or pays: at the first stationary decision after
  the null relaunch when it breaks pinned factors the script text did not
  show, or when the controller's fastest predicted count is that candidate
  and the time it is predicted to save over the rest of the run repays the
  boundary; otherwise with the next safety boundary once the controller
  predicts the candidate no slower (or with the next rank change, which
  lands on a candidate anyway). It never moves onto a count predicted
  slower (a run near balance or CPU-bound stays), nor while the controller
  wants more ranks, for example while it holds at the ceiling for want of
  slots. A return to the start (a rank change that failed and was undone,
  or a return to the count a probe left) arms the move again. That move
  goes into the controller's history as a release marked `start_snap`: it
  corrects the launch count onto the candidate set rather than being
  predicted faster, so the controller measures the new count like any other
  but does not verify or revert the move and bans nothing below it. It does
  not return to the count left, which is not a candidate, unless a probe
  left that count too.
- **Short grants:** when the pool gives fewer slots than the pick, the next
  segment uses the best candidate that fits, not simply every slot held.
- **Your `processors` command:** counts that keep its factors are preferred.
  When the driver has to relax it for a count (a pinned factor becomes `*`,
  or an infeasible `grid` keyword is dropped), the driver's notice is copied
  into `manager.log` for every segment where it happens.
- **Script restrictions:** `jump` loops and `run ... every` stop the run
  with a message, because the replay rule cannot place them. Every other
  command is classified in `driver.py`.

## Developer options

These options are for mechanism tests and calibration. They are not part of
the user interface, and a production run needs none of them. Put them before
the first `-np`:

- `--boundaries C1,C2,...` gives a fixed list of stop cycles, one per
  segment, in increasing order. It replaces the controller and skips the
  null relaunch. A boundary may lie inside the first chunk of the segment
  before it; that chunk then ends at the boundary. A scheduled stop binds
  both peers from the segment's launch, so the job's end is honoured only
  after the last scheduled boundary, and no safety boundaries are added.
- `--ranks-at C=N,...` sets the malleable peer's count after boundary C,
  which must be one of the boundaries.
  A count above the slots held is acquired from the pool (idle nodes, then spare cores) while the
  segment before C runs, once its first window has given the cycle time: a
  satellite may take until shortly before the stop at C to start, not only
  the grace period. If the grant is short, that boundary uses the slots
  held, and the change is logged. A batch allocation without a pool is never
  launched with more ranks than it holds. A count that is not grid-good is
  moved to the best candidate below it, with a log line; outside a batch
  system a count above the derived ceiling is launched as asked.
- `--window W` sets the first telemetry window in coupling cycles.
- `--safety-interval S` places the safety checkpoints every S seconds
  instead of every 30 to 60 minutes, and takes S as the work a failure may
  lose near the run's or the job's end, for short tests of what rides on
  them (the start snap, the probe). A rank change being verified still
  holds a checkpoint off as in production. The option is logged at start
  and recorded in `run.json`; with `--boundaries` it has no effect (a fixed
  schedule gets no safety checkpoints), which the log says.
- `--no-grow` keeps a SLURM run on the slots its job holds, with no satellite
  jobs. For a calibration run at a fixed count, use
  `--no-grow --boundaries <a cycle past the run's end> ... -np N ...`: the
  scripts run once, with no controller, no pool and no relaunch.

## Contents

| Path | Role |
| --- | --- |
| `src/fix_mui.{h,cpp}` | The `fix mui` coupling command (C++), linked into `lammps/src` by `install.py`. |
| `doc/fix_mui.rst` | Its command documentation. |
| `launch.py`, `__main__.py` | The `python -m mscouple` command line. |
| `manager.py` | Segments, boundaries, relaunch, verification, time limits, retries, continuation. |
| `allocation.py` | Rank slots from SLURM, PBS, or the node topology; the SLURM job's end. |
| `elastic.py` | Growing into idle SLURM nodes, then spare cores, through extra jobs, and giving them back. |
| `driver.py` | One peer's script through the LAMMPS library, with chunked runs and replay. |
| `controller.py`, `monitor.py` | Rank decision from the run's own telemetry. |
| `grid.py` | Grid-good rank counts from the box, the ghost cutoff and the `processors` factors. |
| `examples/couette/` | CPU-MD/GPU-DPD Couette channel; see below. |
| `tests/` | `python -m unittest discover -s mscouple/tests`. |

## Example

```bash
cd mscouple/examples/couette
python -m mscouple --bind-to core --map-by slot \
    -np auto ../../../lammps/build/lmp -in in.md : \
    -np 1 ../../../lammps/build_kk_ampere80/lmp -k on g 1 t 1 -sf kk -pk kokkos newton on neigh half -in in.dpd
```

The scripts contain every physical and coupling setting of the reference
channel: 2000 uncoupled equilibration steps and 6000 coupled steps at 600
exchanges. To run the DPD peer on the CPU, drop the Kokkos options and use
`lammps/build/lmp` for both peers. `-var production_steps 200` shortens the
run without editing the scripts.

## License

mscouple is released under the MIT License (`LICENSE`). The coupling fix in
`src/` is compiled into LAMMPS, which is licensed under the GNU GPL version 2,
so a LAMMPS executable or library built with it is distributed under
LAMMPS's license.
