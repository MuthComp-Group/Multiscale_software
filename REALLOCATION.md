# Automatic CPU-rank reallocation: plan and status

Status: plan and implementation status, 2026-11-02. Supersedes the
2026-09-23 plan and its 2026-09-24 updates. It applies the verified review
of 2026-09-25: a literature review (five sweeps), a code review (model,
policy, mechanism and evidence lenses) and a simulation study that drives
the real `mscouple/controller.py` with the real `manager.py` constants,
each checked by an adversarial verifier. The review report and its digests
live in the session directory `review-state-2026-09-25/`, outside the
repository. Gate A was verified on the desktop the same day (integration
round 3 and a final verifier); its single-node cluster checks passed on
Palmetto 2 (Clemson) on 2026-10-12 (Status 2026-10-12). On 2026-10-13 the
desktop GPU build was found to compile its host code at -O0, which inflates
every desktop GPU-peer host timing (Status 2026-10-13). On 2026-10-14 the
E0 sizing jobs were read, the owner ruled that experiments take the user's
scripts as written, and set the final goal: `example_couette` growing from
one GPU node to about 105 md ranks (Status 2026-10-14). E1's first attempt
the same day ran only the first segment of each run: an exact comparison of
the peers' shared times stopped both at the first boundary, and Palmetto
refused the satellite's `--mem=0` (Status 2026-10-14, E1). Its rerun on
2026-10-15 completed the fixed schedule; growth was refused again (a
constraint naming two interconnects), and the run's provenance showed that
Palmetto's Open MPI has no ssh launcher, so a launch over satellites cannot
start with it (Status 2026-10-15). On 2026-10-15/16, after the move to
Open MPI 5.0.1, E1's grow run grew onto a second node and back as
scheduled, and E3, the final goal at 50,000 exchanges, was set up, reviewed
before submission and fixed (Status 2026-10-16). E3 ran on 2026-10-17:
the run grew from 62 to 126 md ranks on three nodes and finished 1.34x
faster than 60 ranks static on one node (about 1.2x against 62), short of
the 2.7-3.0x expected, because no whole idle node would start (Status
2026-10-17). The owner then had the gain gate charge a satellite's wait only
the saving it defers, and spare cores asked for alongside whole idle nodes;
a review of these changes and of the time floor found three major defects,
fixed the same day (Status 2026-10-17). E3's second job, on commit
8ec587f6 (before the gate change), grew 62 -> 126 -> 190 and finished 2.05x
faster than 62 static on one node, and its third job, with the new gate and
the whole-plus-spare requests (171565ec), grew 62 -> 126 -> 190 -> 286 and
finished 2.56x faster (Status 2026-10-18). The fourth, with the start-up
segment out of the drift pool (29be61d2), grew 62 -> 126 -> 190 -> 242 and
finished 2.22x faster: one whole idle node in the pool, then spare cores one
band at a time, each step behind its lazy gate; the drift change did not
engage, its start-up step being within the noise (Status 2026-10-19). On
2026-10-20 the owner let growth take several nodes in one boundary (lazy
gate unchanged); replayed on the jobs' telemetry, the run would go 62 ->
126 -> 242 -> 434, about 2.7x (Status 2026-10-20). E3's fifth job
(2026-10-20, on job 4's code) grew 62 -> 126 -> 190 and finished 1.66x
faster, and its sixth (2026-10-21, the first run of the multi-node step)
took two whole nodes in one boundary, 62 -> 126 -> 242, and finished 1.88x
faster; one node, node0611, slowed every segment it was in by 3-5 ms of
communication per cycle, and the owner had a host whose segment shows such
a comm excess blacklisted and replaced, which is implemented and replays
as intended on both jobs (Status 2026-10-21). E3's seventh job
(2026-10-21), the first run of that rule, met no slow node, grew 62 -> 126
-> 242 over spare cores of five nodes and finished 2.60x faster, the
fastest E3 run; 434 stayed at the edge of the gate (Status 2026-10-21).
The first measurement of the static jobs' queue wait (2026-10-21, after
job 7) found the four-node static job waiting 2.5 min longer than the
one-node job, so it tied auto in time to solution (1:01:42 against
1:01:52, its run predicted), while auto finished 1.44x sooner than the
one-node static job (Status 2026-10-22); a second sample after job 8
(4 h 22 min waits) repeated the pattern: the four-node probe 2.6 min
behind on the same A100 node, auto within 3% of the static four-node job,
1.06x against one node. E3's eighth job (2026-10-22) ran
the replacement path twice: replacing a slow EPYC 7713P node restored the
clean cycle, replacing node0611 brought node0612, an EPYC 7543 of the same
procurement, the excess recurred, the blame was read as refuted, and the
run finished 1.68x faster; the owner then had a comm excess blame the node
class (core layout and features) instead of the host, implemented the same
day and not yet run (Status 2026-10-22). E3's ninth job (2026-10-23, the class
rule) met the EPYC 7713P node again; the slow-host check passed it (47% of
the miss outside Pair against the half required), the node stayed, and the
run finished 1.87x faster; the owner then had the check test the size of
the rise, at least 7% of the new cycle, which separates the 13 clean and 6
slow verifications of jobs 1-9 by a factor four (Status 2026-10-23). The tenth (2026-10-23), the first
run of that test, caught and replaced the EPYC 7713P node and grew to 242
ranks on clean nodes at 16.9 ms, 2.07x; its re-check misread the clean
replacement (9.2%) as a recurrence, so a replacement is now judged against
the blamed segment at the same count, and a refuted blame returns its
hosts and class to the pool (Status 2026-10-23). E3's eleventh job (2026-10-23, the
comparison) caught both slow node kinds and replaced them, 1.94x; the
twelfth's EPYC 7713P node passed the 7% test by 0.003 ms, 1.73x; both held
242 ranks with the balance point near 700-1,100. The owner then had growth
decided on its expected gain with steps up to the zero-floor balance
estimate, and slower cores tested by the pair work (Status 2026-10-25).
E3's thirteenth job (2026-10-25), the first run of those rules, grew 62 ->
286 -> 506 in two steps, each onto two whole idle nodes that started within
16 s, and finished 3.55x faster, the fastest E3 run; at 506 the host check
blamed the EPYC 7713P node, but the replacement's acquisition came 33 s
after the growth's, and the pool, which calls the scheduler at most once a
minute, answered with no slots, read as a refusal; the replacement now
waits out that minute (Status 2026-10-25, job 13). The owner then had the
CPU service split by the LAMMPS timers, after a survey of other
allocators' scaling models; replayed on the E3 jobs (Status 2026-10-25,
timer split). E3's fourteenth job (2026-10-26), the first run of the split,
predicted its first step within 2% and grew 62 -> 286 -> 506; at 506 the
host check blamed the EPYC 7713P node together with two clean node classes,
the replacement drew the two EPYC 7543 nodes, the run reverted to 286 and
held there, 3.10x; the owner then had a replacement that runs slower than
the hosts it replaced blamed in turn, the blame laid by each host's own
Pair and Comm times, and slow node classes remembered between runs, and
made MD exchange every 5 steps so the balance lies near 230 ranks (Status
2026-10-26). E3's fifteenth job (2026-10-27), the first run of both, grew
62 -> 126 onto the EPYC 7713P node, named it alone by its ranks' Pair time
per atom (+34%), replaced it with a clean node, grew to 242 ranks, where
the GPU application set the pace, and held there, 2.18x; the replacement
check, read during a 20 s burst, refuted the correct blame (Status
2026-10-27). The owner then had the replacement judged on its whole
segment and a growth wait out the scheduler's minute; E3's sixteenth job
(2026-10-27), the first run of both, took the same path without a
defect: 62 -> 126 onto the EPYC 7713P node, named by its Pair time and
replaced, the blame confirmed (14.2 against 17.9 ms), then 242 ranks at
the balance, 2.13x; it is the paper's run (Status 2026-10-27, job 16). A third queue
sample sized for job 16 (2026-10-27) broke the pattern: the four-node probe
waited 2 h 18 min longer than the one-node probe and started on another
A100 node, so job 16 finished 1.57x sooner than the predicted four-node
static job and 1.05x sooner than the one-node static job, queue-inclusive;
the paper reports all three samples (Status 2026-10-27, third queue
sample). On 2026-10-28 the owner asked why 3.9x the md ranks gave 2.13x in
wall time: md scales like the reference study's, and the GPU's 8.6 ms
bounds the step at about 2.9x from 62 ranks (one sentence in the paper's
6.2); the 204,000-atom `example_couette_large` and two static scaling
sweeps (one A100 node at 8-62 md ranks, 40-core V100 nodes at 2-128) were
prepared and not run, and `fix mui/multiscale` became `fix mui`, which
builds made before the rename reject (Status 2026-10-28). On 2026-10-29 the
owner asked for a case that uses many CPUs at high efficiency and dropped
that enlarged case and the sweeps: with MD exchanging every 5 steps the
balance lies near 230 atoms per md rank at any system size, so
`example_couette_wide` spans the DPD box's width with MD (1,275,000
atoms), exchanges every MD step and keeps one rank layer in z; its balance
is predicted near 800-875 md ranks at 1,450-1,600 atoms per rank and the
controller's first growth reaches about 640-830. Later the same day the
owner had growth stop at the balance: a step goes no farther than the
first candidate at or above it, and none once md is the faster
(`Controller._balance_cap`). Replayed, the 17 E3 jobs decide as before,
and in emulation the wide case ends at 828-1,020 md ranks at step
efficiency 0.84-0.94 instead of about 1,300 at 0.55-0.64, in the same wall
time; it is unrun (Status 2026-10-29). On 2026-10-30 the GPU build was
made to link on nodes without the NVIDIA driver, and the owner dropped the
record of slow node classes kept between runs: a blame lasts for its run;
instead every growth checks the hosts it added by their Pair time per atom,
and a slow node leaves its satellite alone (Status 2026-10-30). The first
wide-case jobs (2026-10-30) grew 62 -> 574 -> 638 md ranks on A100 (7.28x
in wall time against 62 static) and 28 -> 418 -> 468 on V100; md's own
step scaled with its ranks, the exchange did not, because the one GPU rank
handled one MUI message per md rank. On 2026-11-02 the owner had only md
rank 0 exchange with the peer in mean mode; its first run (`example_couette`,
E3 job 18977385) kept the GPU rank's receive work flat at about 0.013 ms
from 62 to 238 md ranks and shortened the final cycle 4.7%, at 1.86x in
wall time because its satellites started slowly. On the wide case (E3 job
19021762) it grew 62 -> 574 -> 957 md ranks and finished in 1,190 s,
against 1,622 s at 638 before the change, with the GPU rank now the slower
peer (Status 2026-11-02). The same day one pass over the GPU rank's atoms
replaced three (fix A), and growth was made to stop at the balance count
(change 1). Their first run (`example_couette`, E3 job 19048966) grew 62 ->
190 -> 286 md ranks, held at the balance, and finished 2.29x sooner than
static. The GPU rank's MUI work fell from 2.4-2.5 to 1.0 ms, and change 1
fired without changing a decision. The reading found two measurement biases
in every E3 job: the static run's 20-exchange chunks, and the pause between
chunks counted as solver time (Status 2026-11-02). Per exchange that job ran
at 76% efficiency (3.51x at 4.61x the ranks). The loss is md's pair work,
unbalanced between the two z layers of its grid, and since 2026-11-03 the
driver balances it at every launch (Status 2026-11-03). Its first run (E3
job 19207362) evened the 190-rank grid but slowed the 62-rank runs, which
had shifted x at step 0; the driver now shifts only the dimensions the grid
splits and the box does not wrap, and after the first window of a launch
over several hosts it narrows the slower hosts' x slabs (Status
2026-11-03, job 19207362). Their first run (E3 job 19268254) grew 62 ->
190 -> 242 -> 374 and finished 2.73x sooner than static, the fastest E3 run
at cadence 5; the hosts' mean Pair times agreed within 1.5%, but the slowest
rank's fell 0-6% against 5-12% predicted, md keeps the GPU's pace from about
275 ranks as before, and 374 overshot that because a 25 s slowdown on the
GPU node was read as a new level (Status 2026-11-04, job 19268254).
The owner then had the lower bound on a growth's saving checked again after
its acquisition; its first run (E3 job 19401733) grew 62 -> 190 -> 242,
held there and finished 2.27x sooner than static, and it is the paper's run
(Status 2026-11-05, 2026-11-06). Its static run, kept in chunks of the
20-exchange starting window, ran 5% slower per exchange than the automatic
run at the same count, so E3 has had a plain mpirun run of the same line
since 2026-11-09; it took 1,281 s (job 19894940, on another node of the
type), the automatic run 2.10x faster (Status 2026-11-09). Its rerun on the
run's own node0370 (job 19915644) took 1,285 s with the same pair time, so the
nodes do not differ; it replaced job 19894940 as the paper's baseline, 2.10x
(Status 2026-11-16).
Gate B was
implemented on 2026-09-25 and verified on the desktop in the night to
2026-09-26 (integration round 3, a simulator of 1010 runs and a final
verifier): it worked mechanically but did not meet its own gate. The
defects that verifier left open were repaired on the morning of 2026-09-26
(three repair rounds, code of 01:25-06:35) and the repair was verified the
same morning by a desktop integration round, a re-run of the same
simulator matrix against the repaired code (1186 runs) and a final
verifier. The floor-fit identification, the pinned-factor start, the
timing of the start snap, the lazy regret and the decision-record rate are
fixed; the imbalance-dependent cycle gap, the revert of an inconclusive
growth and the pricing of boundaries onto new nodes are implemented but do
not yet pay in the simulator. P0.3 is now done on the desktop, and P0.6b is
done except for pins known only late. Gate B still misses its simulator
targets, both literally and when only the controller's own decisions are
counted, so P0.2 stays open and Gate B is not done; the Gate B rows say
item by item what is done. On 2026-10-08 the owner settled the two
questions the repair left open and design limit O1 (Status 2026-10-08,
decision log): Gate B is judged on the controller's own decisions, inside
the slots held a change to a count not measured yet no longer waits for
lazy regret, and a run that holds a count no measurement lies below
probes the release direction at a safety boundary. These were implemented
and checked the same day by unit tests, the simulator matrix with four
start-at-the-ceiling scenarios added, two desktop runs and an adversarial
review, and the fixes of a second review and of a final review of those
fixes followed on 2026-10-09 (Status 2026-10-09). Gate B still misses its
decision-only targets in five rows of four scenarios: a2 heavy and b3
(heavy and light) are structural; c2 light (5 decision boundaries, from
releases near balance to counts not measured yet) and one elastic h_c_gpu
light seed (a move about 0.3-0.5% slower) are the rule's. Nothing below is
supported by a run unless the evidence register names the run directory.
Desktop results hold for the desktop only.

## Status 2026-12-03 (late night), E4 job 22102926: the wide case grows 2 -> 4 -> 8 -> 16 GPUs, 3.66x

Job 22102926 (9dcecd86; the wide case's V100 line with `--time=02:00:00`;
base node0092, sphase13b, two V100-PCIE-16GB; started 21:52). The first
growth run of the GPU case.

- **Result:** auto 457.5 s, plain 1,674.1 s (first launch to last exit):
  3.66x. Both rc 0.
- **Path:** 2 GPUs (400 exchanges, the null relaunch at 222) -> 4 (1,031)
  -> 8 (2,576) -> 16 (15,993 of the 20,000), each step at the 2x cap.
  16 GPUs ran from 205 s into the run. dpd kept its 37 ranks on the base
  node at every step (md the slower below the balance); the satellites'
  266 other cores stayed free.
- **Satellites:** three requests of one, two and four whole idle nodes
  (node0093; node0097, node0113; node0143, node0174, node0766, node1415),
  started 3.1, 3.1 and 23.1 s after sbatch and ready (ssh, locked memory,
  both GPUs seen) after 4.6, 4.1 and 24.2 s. The second and third waited
  33 and 29 s for the scheduler's minute.
- **Predictions against measurements:** 97.4 -> 46.8 -> 26.5 -> 15.1 ms
  per exchange (telemetry). 2 -> 4 predicted -50.0%, measured -52.6%;
  4 -> 8 -45.5% and -43.8%; 8 -> 16 -39.6% and -43.1%. MD's fit ends at
  a/n + b with a = 169.8 ms and b = 4.4 ms.
- **Where growth ended:** at the pool, not at the balance. The seven nodes
  were every idle two-GPU V100 node of the partition (six idle in the
  job's sinfo at 21:54; the seventh, node0174, was still in use then),
  and the ceiling stayed 16 at every later consult. At 16 GPUs md is
  still the slower peer: dpd waits 41% of the cycle, and the fit puts the
  balance at 43-44 GPUs, 22 nodes (the estimate of 19 before the run had
  no floor b). The run therefore shows growth to the nodes there are, not
  the stop at the balance.
- **Checks:** the null relaunch passed for both peers (state identical at
  step 222; the wait of 7ea3d99e); 20,000 exchanges over the five
  segments; 1,275,000 MD atoms in each, grids 2x1x1, 2x1x1, 2x2x1, 4x2x1,
  4x4x1; one rank per GPU, devices 0-1 on every host, 53 distinct cores at
  16 GPUs; no error in any coupling log, the warnings being the ordinary
  launch's plus `read_restart`'s note of the changed processor count; no
  dangerous build, no lost atom. Exact replay with the local package (the
  job's md5 sums): 53 consults, 51 identical, 2 the same decision with
  `deferred_s` differing in the fifth digit, none otherwise.
- **Physics against the ordinary launch:** the thermo rows of both peers
  follow it within about 0.1% wherever compared (step 20,000: MD
  temperature 241.24 against 241.16, dpd 0.6258 against 0.6289), and so do
  the velocity profiles (the dpd layer next to the moving wall 0.33 +- 0.05
  in both over the last ten blocks). The auto run's profile files lack the
  blocks of steps 1,000 and 2,000: a relaunch restarts the time averages
  (cluster/README.md), and the relaunches at 222, 400 and 1,431 fell
  inside those blocks' averaging spans.
- **The pause at chunk ends, now measured at every count:** telemetry cycle
  against LAMMPS's loop time per exchange: 2 GPUs 88.9 against 80.4 ms
  (20-cycle window) and 97.4 against 81.4 (11 cycles); 4 GPUs 46.8 against
  42.7; 8 GPUs 26.5 against 24.9; 16 GPUs 15.1 against 14.5. Per window
  0.17, 0.09, 0.06 and 0.035 s; of the pace 9-16%, 9%, 6% and 4% (the guess
  was 10, 5 and 3% at 4, 8 and 16). The ordinary launch's loop takes 82.9
  ms, so at 2 GPUs auto paces 7-17% behind it. Over this run the pauses
  sum to about 22 s of the 458.
- **The base node's GPU ranks are the slowest:** md solver time per
  exchange by host at 16 GPUs: node0092 14.0 ms, the seven satellites
  12.3-12.8 (at 8 GPUs 24.4 against 22.6-22.7, at 4 GPUs 43.7 against
  41.6). Every rank advances at the slowest one's pace. node0092 also runs
  the 37 dpd ranks: its cores ran at 3.06 GHz under that load against 3.68
  GHz idle (node_load.jsonl), and a satellite has two busy cores. Whether
  the clock or the shared memory makes the 11% is not separated (the
  sampler runs on the base node only).
- **Where the 458 s went:** 65 s at 2 GPUs (start-up 19 s, the null
  relaunch, the first satellite), 59 s at 4, 80 s at 8, 253 s at 16. The
  four relaunches cost 9.0, 10.2, 11.6 and 11.4 s. The two waits for the
  scheduler's minute held the run 62 s at the lower count, about 27 s of
  wall time. At the measured pace, 20,000 exchanges on 16 GPUs from the
  start would take about 320 s with the start-up (not run).
- **The baseline repeats:** plain 1,674 s here and 1,699 s in job 22092456
  (node0146), 1.5% apart; MD loop 82.9 ms per exchange (Modify 46.8, Pair
  25.6, Bond 8.1, Comm 1.7).
- **A control for the P100 fault:** this job's start test (the 9dcecd86
  version) passed on node0092: cuInit 0, a context on each V100,
  cudaGetDeviceCount 0, cuInit after MPI_Init 0, with the modules, the
  kernel (4.18.0-553.150.1.el8_10, booted the same day) and the driver
  version (580.178.04) of node0039, where cuInit returns 999. The modules
  alone are therefore not the cause; what differs is the P100 nodes'
  set-up. (Seen here and not there: nvidia_peermem loaded, nvidia_uvm with
  4 users at rest against 2, 214-324 MiB in use per GPU against 13-21.)
- **Open:** one run; a repeat needs seven idle two-GPU V100 nodes again.
  Owner: whether the paper's GPU case reports this run, and the items held
  before (the window derived from the measured pause, partly used nodes
  with free GPUs, a real CUDA start test in the pool's check, P100
  hardware for the paper).

## Status 2026-12-03 (night), E4 job 22098545: a second P100 node fails, in the driver library alone

Job 22098545 (9dcecd86, the P100 line again with node0005 and node0017
excluded; base node0039, two Tesla P100-PCIE-12GB).

- **Result:** nothing measured. auto rc 1 after two launches, plain rc 1;
  all three launches ended in the Kokkos error of node0005
  (`cudaGetDeviceCount(&count) error( cudaErrorUnknown)`).
- **Where it fails:** in the driver library alone. The start test that
  e4.sh ran on node0039 before the runs (the end of `gpus.txt`): `cuInit(0)`
  of libcuda.so.1 in a bare Python process returns 999
  (CUDA_ERROR_UNKNOWN); `cudaGetDeviceCount` of the toolkit's
  libcudart.so.12 returns 999; `cuInit` in a process MPI has initialized
  returns 999. The fault is therefore below Kokkos, LAMMPS, MPI and the
  toolkit runtime, and two P100 nodes of two show it: not one bad node, and
  `--exclude` does not help.
- **What the record rules out:** a missing nvidia-uvm, my guess for
  node0005 (the module is loaded, 2 users, and /dev/nvidia-uvm exists,
  open to all, made at the node's boot on 2026-08-07); an exclusive or
  prohibited compute mode (Default on both GPUs); another process on the
  GPUs (none listed); an MPS pipe directory (none).
- **What it does not tell:** why cuInit fails (the kernel log would; the
  record did not read it), and which libcuda.so.1 the loader took: the test
  ran with the job's modules loaded (gcc/12.3.0 cuda/12.3.0 openmpi/5.0.1).
  The system's is the only one known on the path (the toolkit's stub is
  named libcuda.so and returns another code, 34), but that is an argument,
  not a reading.
- **Other P100 nodes:** node0051, node0159 and node0217 were in use by
  others at both starts; whether with their GPUs is not in the records (the
  probe job lists the GPUs in use per node).
- **Hints in the records at hand, none of them proof:** the P100 nodes run
  another system image than the V100 nodes (node0005 and node0039: UCX
  1.15.0 from /lib64 without knem or xpmem, and Open MPI warns that
  /dev/knem is missing; node0146: UCX 1.18.0 with both), with the same
  driver version (580.178.04, which also runs CUDA on the desktop's RTX
  4090 and on every V100 node used). At each of the eight E4 job starts of
  1-3 December, 55 to 60 of the 60 P100 nodes were idle and none of the 99
  two-GPU A100 nodes was.
- **Probe (uncommitted):** result lines now start with the test's name
  (`driver:`, `no modules:`, `runtime:`, `after MPI_Init:`) and name CUDA's
  return code; e4.log's warning and the probe job's result line repeat them
  (`lib_cuda_probe_results`), so that the log alone tells the layer. New in
  the record: the library the driver test loaded; `no modules:`, cuInit in
  an empty environment with the system's python (the node without this
  job's modules); the kernel's device numbers (a stale device file shows as
  another major number), the kernel module's version line, nvidia-modprobe,
  the driver's processes this user can see and the kernel log where
  readable; a failed driver test runs once more under strace (`gpus.strace`,
  or `<node>_<job>.strace` beside a probe record): the device files it
  opened and the calls that failed. Checked on the desktop GPU only, the
  failing path with the GPU hidden (`CUDA_VISIBLE_DEVICES=`).
- **Next:** the probe job on node0039 and one more P100 node; with
  `no modules:` failing too, a report to the cluster's support (the record
  and the trace). No P100 job before that is resolved.
- **Idle nodes at this start (19:14):** two-GPU V100 0 (68 mixed, 35
  allocated; the counts at the earlier starts were 28, 22, 63, 56, 0, 1
  and 0); two-GPU P100 56 of 60.

## Status 2026-12-03 (evening), E4 job 22095741: the first P100 job; CUDA does not start on node0005

Job 22095741 (7ea3d99e; the wide case's line with `--gpus-per-node=p100:2
--ntasks-per-node=28`, `E4_BOUND_MS=200`; base node0005, sphase11, two
Tesla P100-PCIE-12GB).

- **Result:** nothing measured. auto rc 1 after two launches, plain rc 1;
  each launch ended within a second.
- **What failed:** Kokkos's first CUDA call in both MD ranks,
  `cudaGetDeviceCount(&count) error( cudaErrorUnknown): unknown error`
  (Kokkos_Core.cpp:134), in the ordinary launch as in mscouple's. The
  manager did as designed: one relaunch from the start of the run, then
  the stop. dpd had started normally (5 x 5 x 1 grid on 25 ranks).
- **What the records rule out:** the build (`build_kk_pascal60` loaded,
  LAMMPS started), the GPUs' visibility (`nvidia-smi` listed both,
  `CUDA_VISIBLE_DEVICES=0,1`), a driver too old for the toolkit (580.178.04,
  the version on every V100 node the same code ran on), the Slurm request
  (28 cores, 64 GB, both GPUs granted).
- **What they cannot tell:** a fault of node0005 (the usual cause of this
  error with `nvidia-smi` working is the nvidia-uvm module or device file,
  which `nvidia-smi` does not use), of every P100 node, or of this stack on
  them. node0005 is the first P100 node in Slurm's order and was in use by
  others at three of the six earlier job starts.
- **Probe (9dcecd86):** `lib_cuda_probe` (cluster/lib.sh) records the
  GPUs' modes, the device files and kernel modules, the driver library
  alone (cuInit, a context per device), the toolkit runtime
  (cudaGetDeviceCount) and the driver library after MPI_Init; e4.sh appends
  it to `gpus.txt` and warns in e4.log when a test fails.
  `cluster/job_gpu_probe.slurm` runs it on one named node and adds Kokkos
  through the library (check_build.sh) and through the executable; it also
  lists the GPUs in use per node (`gres_used_<job>.txt`). Checked on the
  desktop GPU only (every test passes there).
- **Growth onto such a node:** the pool's check of a GPU satellite counts
  the GPUs `nvidia-smi -L` lists, so node0005 would pass it; the grown
  launch would fail, its log would name the node (`prterun noticed that
  process rank ... on node node0005 exited on signal 6`), and
  `retry_segment` would bar it and return to the count before (one strike;
  the second disables growth). Not changed.
- **Idle nodes at this start (16:56):** two-GPU V100 0 (30 allocated, 73
  mixed); two-GPU P100 56 of 60.

## Status 2026-12-03 (later), E4 job 22092456: the wide case's first job; auto stopped by a race in the null-relaunch check

Job 22092456 (109f3c6e; `E4_INPUTS=example_couette_wide`, 20,000
exchanges, `E4_RUNS="auto plain"`, pinned `gpu_interconnect_pcie`; base
node0146, sphase13b).

- **Result:** auto stopped after 47 s (rc 1, "null relaunch check
  failed"), a false alarm; plain finished in 1,699 s. No growth evidence
  yet.
- **Cause, a race in the manager:** the check ran at the first poll with
  a telemetry window of both peers and a status of one. dpd's status was
  there (14:32:28.02); MD returned from its first chunk 0.18 s after its
  last exchange (status 28.19), and LAMMPS flushes the log only when the
  run returns, so at the check (28.16) md.log had no thermo row: "no
  thermo rows to compare for md". On the finished logs the comparison
  passes for both peers (state identical at step 222, Press differs as
  expected). The race existed since the check was written; the cases
  before returned within milliseconds of the last exchange.
- **Fix (7ea3d99e):** the check waits until both drivers have written
  a status in the relaunched segment (`Manager._run`,
  `if not all(statuses.values()): continue`), as `measure_transition`
  already did. No test changed: the emulator writes both statuses
  together.
- **The ordinary launch, the baseline:** MD 84.1 ms per exchange (one MD
  step) on 2 V100s: Modify 48.1 (57%), Pair 25.4, Bond 8.1, Comm 1.7,
  Neigh 0.6. dpd needs about 9 ms on 37 ranks (Pair 6.4, Comm 1.3). The
  estimate was 70-80 and 9. The last consult before the stop: MD 90.4 ms
  against dpd 9.6, `balance_pick` 19.
- **The chunk pause is large here:** 0.20 s per window outside LAMMPS's
  loop time (ten 20-step chunks: 91.1 ms per exchange by the telemetry,
  81.1 by the loop times); the one window at the derived 11 cycles ran
  103.4 ms. At 2 GPUs auto paces about 20% behind the ordinary launch.
  By reading the code, not measured apart: `ModifyKokkos::post_run`
  wraps every fix in sync/modified, the next run uploads every field,
  `Domain::box_too_small_check` walks the bonds on the host, and each
  chunk's last step tallies energy and virial. All follow the atoms per
  rank, so the share should fall as GPUs are added while the window
  stays about 1 s (about 10% / 5% / 3% at 4 / 8 / 16; unmeasured). Not
  addressed; a window derived from the measured pause is the option.
- **Idle nodes:** 1 idle two-GPU V100 node at the start (35 allocated,
  67 mixed): this job could have reached 4 GPUs at most. Later that day
  none was idle (owner).
- **P100 nodes as the fallback (prepared, not run, owner undecided):** at
  the six E4 job starts the idle two-GPU V100 nodes numbered 28, 22, 63,
  56, 0, 1, the idle two-GPU P100 nodes 58, 60, 58, 58, 55, 57 of 60
  (phases 11 and 12: 28-core E5-2680v4, FDR). The scripts now map compute
  capability 6.0 to `build_kk_pascal60` (lib.sh, size.sh, check.sh,
  remake_cluster.sh); the build and job lines are in cluster/README.md
  section 9. Unmeasured there: the Pascal build, MPI between these nodes,
  the timings (MD put at 110-130 ms per exchange on two P100s, dpd on 25
  ranks).

## Status 2026-12-03, E4 job 22088625: 2 -> 4 GPUs slower over mixed nodes, 0.95x

Job 22088625 (d24b7759, with the step cap; `E4_RUNS="auto plain"`,
50,000 exchanges, unpinned). The base landed on nodeau03, an 8-GPU
V100-SXM2-32GB node (the job held 2 of its GPUs and 40 cores, ~3.6 GHz);
the one satellite was node1414, sphase13b (6148G, 2x V100-PCIE-16GB): the
pool matches GPU type and count, not the node type.

- **Result:** auto 1,184 s against plain 1,123 s (0.95x). Path 2 -> 4
  (reverted) -> 2. MD-bound throughout: dpd busy 44% at 37 ranks.
- **No idle node like the base for 13 min:** the ceiling stayed at 2
  until 11:27, when node1414 was offered; the satellite ran 16 s after
  sbatch.
- **2 -> 4 slowed the cycle by 13.4%** (predicted -50%), reverted after
  9 windows. MD's own communication: md solver 22.5 -> 25.6 ms per
  exchange, Comm 2.6 -> 9.8 ms (both hosts alike), Pair 5.5 -> 4.6, Modify
  10.5 -> 7.5. In 22056047 (all sphase13b) the same step gave Comm 3.7-4.8
  ms and a gain. Whether the node mix or the network path made the
  difference is not separable from one run.
- **The extra dpd ranks were not the cause:** dpd at 75 ranks over two
  nodes halved its solver (9.1 -> 4.4 ms), its coupling work stayed
  0.3 ms; it waited longer.
- **Where the 61 s went:** the 2-GPU segments ran 23.1 ms per exchange
  against plain's 22.4 (+3%, ~33 s over 48,800 exchanges), three
  transitions 16 s (3.4, 8.8, 3.8), the detour ~3 s at the slower pace,
  the null relaunch segment the rest.
- **Why more GPUs do not shorten MD (analysis 2026-12-03, no code):** per
  exchange at 2 -> 4 GPUs, 22056047: Modify 12.4 -> 8.0, Pair 6.0 -> 4.7,
  Comm 2.1 -> 4.8, rest 3.7 -> 3.1 (24.2 -> 20.6 ms); 22088625: Modify
  10.5 -> 7.5, Pair 5.5 -> 4.6, Comm 2.6 -> 9.8, rest 3.8 -> 3.8 (22.5 ->
  25.6 ms). Modify is mostly the device-host copies of in.md's four
  dynamic groups: `ModifyKokkos::post_force` wraps every GROUP fix in
  sync(Host, ALL_MASK) / modified(Host, ALL_MASK) on every step
  (lammps/src/KOKKOS/modify_kokkos.cpp:365-373), though the group acts
  every 100 (inference: no run without the groups; the time follows the
  atoms per rank with ghosts, 46.7k / 27.8k / 21.6k at 2 / 4 / 6). The
  force work of 51,000 atoms does not fill two V100s, and each node added
  adds communication. Not the allocator's to fix. Options put to the
  owner: the wide case (1,275,000 atoms) as the GPU case; a two-line
  LAMMPS change skipping the GROUP sync on steps the group does not act
  (same results; also changes E3's GPU dpd, six groups every 10); or this
  case as the try-verify-undo example.
- **Owner, 2026-12-03: the wide case is the GPU case.**
  `E4_INPUTS=example_couette_wide` (e4.sh took it already), 20,000
  exchanges, `E4_BOUND_MS=150`, `--time=02:10:00`, pinned by the single
  feature `gpu_interconnect_pcie` (the 103 two-GPU V100 nodes and none of
  the 4-, 8- and 16-GPU ones); the line is in cluster/README.md section 9
  and job_e4.slurm. Not measured yet. Estimate from example_couette's
  per-atom times (65 ns of force work per owned atom and step, 38.5 ns of
  Modify per atom with ghosts): MD 70-80 ms per exchange at 2 GPUs, about
  40 / 24 / 14 at 4 / 8 / 16, dpd 9 ms on 37 cores (kept there by
  `partner_kept`), so the balance lies near 30 GPUs and the step cap gives
  2 -> 4 -> 8 -> 16. Seven idle two-GPU nodes are needed for 16 GPUs; the
  five E4 jobs found 28, 22, 63, 56 and 0 idle at their starts. e4.sh's
  short-run note now applies to example_couette only.
- **dpd sized by need (owner 2026-12-03, uncommitted):** a change of the
  GPU count keeps dpd's count while the decision's model has MD still the
  slower there; at the balance dpd takes the cores as before
  (`Manager.partner_kept`, applied by `partner_count`; the controller is
  unchanged, so the replays are too). On the recorded decisions it keeps
  dpd at every growth: 22045171 and 22088625 2 -> 4 (balance 6 and 5),
  22056047 2 -> 4 (balance 6), 4 -> 20 (MD slower at any count) and 4 -> 6
  (rollover fit, 20.84 ms predicted against dpd's 4.30 ms). It would not
  have saved this job's step: MD's own Comm made 4 GPUs slower.

## Status 2026-12-02 (later), E4 job 22056047: growth over GPU nodes, 1.21x

Job 22056047 (e1907a61, the one-app-context launch; `E4_RUNS="auto
plain"`, 50,000 exchanges, no constraint: the pin was refused this time
as an invalid feature specification; base node0156 and every satellite
node were sphase13b, 2x V100-PCIE-16GB).

- **Result:** auto 1,019 s against plain 1,232 s (1.21x). Path 2 -> 4
  -> 20 (reverted) -> 4 -> 6 GPUs, held at 6 (3 nodes, dpd 112 ranks) for
  the last 44,000 exchanges. MD busy 98%, dpd waited 79%: MD-bound
  throughout, as at 2 GPUs.
- **The multi-node path works.** Four launches over 2, 10, 2 and 3 nodes,
  each one app context under `--map-by seq`: every rank on its own core
  (398 of 398 at 10 nodes), each host's GPU ranks on devices 0 and 1,
  transitions 7.7-10.5 s. The three satellites started 15-20 s after
  sbatch.
- **MD's own scaling over V100s is poor:** md solver 24.3 / 20.7 /
  17.9 ms per exchange at 2 / 4 / 6 GPUs (1.36x for 3x the GPUs), 22.9 ms
  at 20. Host Modify (in.md's dynamic groups) falls 12.2 -> 8.0 -> 6.3
  -> 5.3 ms, Pair stays ~4.3-4.8 ms, and Comm grows with the node count
  (2.1 ms on one node, 3.7-4.8 on 2-3, 10.0 on 10). The balance (dpd at
  ~3 ms) is out of reach at any count.
- **The 4 -> 20 step and its revert.** From 2 and 4 GPUs the a/n+b fit
  put MD's floor above dpd's service ("bound at any allocation"), so the
  pick was the largest count the step rule allows, 4 x T/G = 20 (8
  nodes in one satellite, predicted 17.8 ms). Measured: cycle +102%
  (bound 13.6%), reverted after 9 windows. Two causes: MD's solver at 20
  (22.9 ms, Comm 10 ms) was no faster than at 4, and dpd's coupling work
  rose from 0.2 ms to 23-55 ms per exchange (mean mode's two
  MPI_Allreduce and one MPI_Bcast over 378 ranks on 10 nodes, fix_mui.cpp
  push_mean_fields / apply_mean_sample), varying window to window; no
  host stands out in the per-host times. Cost of the detour about 30 s.
  Whether that collective cost comes from the rank count, the node count
  or one node is not separable from this run.
- **4 -> 6** was predicted at 2.9% (the fit now carried the 20 point) and
  gave 15% (21.5 -> 18.2 ms per exchange); the model then held at 6.
- **Placement:** on every node both GPU ranks sit on socket 0 (cores 0
  and 2) while GPU 1 hangs off socket 1 (nvidia-smi topo). Plain launches
  the same way.
- **Step cap (owner 2026-12-02, uncommitted):** in GPU-node growth a step
  reaches at most TRUST_FACTOR (2) x the largest count measured; the
  zero-floor reach n C/G no longer extends it (controller.py, consult:
  `reach = None` when `accelerated`). The GPU peer's a/n + b model cannot
  see the comm that grows with the node count. Exact replay of 22056047:
  the seg02 consult picks 4 -> 8 (predicted gain 96.6 s) instead of 20;
  its other 101 consults as before; all E3 replays and the other two E4
  jobs identical.
- **Log label (uncommitted):** in GPU-node growth the consult prefix read
  "CPU-bound at any allocation" for the GPU peer; it now reads
  "GPU-bound" there (controller.py, consult). The decision records'
  `cpu_active_ms` / `gpu_active_ms` keep their names: in this mode they are
  the malleable (MD) and the fixed (dpd) peer. Replays: 5 E3 identical,
  E4 22036826 and 22045171 identical, 22056047 101 of 102 consults as the
  run (1 the same decision with other numbers).

## Status 2026-12-02, E4 job 22045171: the first growth decided, its launch aborted by mpirun

Job 22045171 (revision 13409aea plus the uncommitted edits of 2026-12-01,
`E4_RUNS="auto plain"`, 50,000 exchanges, pinned by
`--constraint="chip_type_6148g&gpu_interconnect_pcie"` after the site
refused `sphase13b`, "Phases cannot be requested on Palmetto 2"; base
node0026 and satellite node0035, both sphase13b).

- **Growth decided and acquired as designed.** After the null relaunch
  (state identical) the first consult chose 2 -> 4 GPUs: predicted saving
  50.0% (lower bound 48.5%), expected gain 616 s over 49,427 exchanges
  against 13.8 s of transition plus 180 s of deferred saving. The GPU
  satellite started 5.2 s after sbatch on node0035, ssh worked (1.2 s)
  and the session there saw 2 GPUs; ready after 6.5 s.
- **The two-node launch failed in mpirun itself.** `mpirun --hostfile
  hosts.seg02 --map-by seq ... -np 4 ... : -np 75 ...` exited with
  SIGABRT after 1.7 s, its only output "free(): double free detected in
  tcache 2", no rank started. Reproduced on the desktop's Open MPI
  5.0.10 with `bash` as the program: `--map-by seq` with two app contexts
  aborts the same way, `--map-by rankfile` with two app contexts
  segfaults, and both map correctly with one app context.
- **The run recovered as designed:** the manager cancelled the
  satellite, relaunched from seg01's checkpoint at 2 GPUs and held there
  with growth off (no launch over satellites had reached a coupled
  window). Auto 1,230 s against plain 1,208 s (+1.8%); MD 2 ranks busy
  100%, DPD waited 64%.
- **Fix (uncommitted, unrun on the cluster):** the multi-node launch is
  now one app context: `mpirun --hostfile hosts.segNN --map-by seq ...
  -np <g+c> python driver.py --mpmd segNN/mpmd.json`. The table lists
  each peer's rank count and driver arguments in world-rank order (the
  placement's order); `driver.mpmd_argv` picks the row by world rank and
  `split_by_app(color)` splits by the row. MUI needs no app numbers: it
  pairs the peers by the hash of the interface's domain
  (`lammps/src/mui/communication/comm_mpi.h:119`). Checked on the desktop
  with a probe program that calls these two functions under that exact
  launch (rows, peer communicators, local ranks 0-5, one core each).
  Every other launch line is byte-identical to 13409aea's (a scratch
  comparison of Manager.command: classic batch and hostfile, GPU growth on
  one node). Differing app-context options of the two peers now turn
  growth off at the start, with a log line.
- **Node pin.** `--constraint="chip_type_6148g&gpu_interconnect_pcie"`
  in place of the refused phase works (cluster/README.md section 9).

Open (the next job, the same line): the one-app launch over two nodes
under PRRTE 5.0.1 (its `--display bind`), devices in the satellite's ssh
session, GPU-aware MPI between nodes, and MD's measured service at 4 GPUs
against the predicted 12.5 ms per exchange.

## Status 2026-12-01 (later), the first E4 jobs: no growth at 10,000 exchanges

Two jobs of revision 13409aea (code_md5.txt matches the repository), both
on sphase13b nodes (Xeon 6148G, two V100-PCIE-16GB, 40 cores), the scripts
as written at their 10,000 exchanges: 22033096 (`plain`, node0026) and
22036826 (`auto plain`, node0125). Read by an analysis workflow (five
analysts, each checked by an independent verifier, and a critic; 54
claims, 50 confirmed, 5 corrected, 1 undecidable, none refuted).

- **Sizing.** The ordinary launch, MD on the two GPUs and DPD on 37
  cores: 244.0 s and 243.7 s (the two nodes agree within 0.15%). Monitor
  medians of the auto run: MD 24.4 ms per exchange, DPD 8.3 ms; MD is the
  slower peer by 2.9x, DPD waits 66%. The start (2 GPUs) lies below the
  balance the controller estimates (balance_pick 6). On the GPUs, 53% of
  MD's step is Modify, host work around the four dynamic groups of in.md
  (1.2% on 62 CPU ranks in 21547233); Pair, Bond and Comm take 2.1 ms per
  step. MD's scaling over GPUs is unmeasured.
- **What one node could test worked.** Roles and counts (md malleable at
  2, dpd 37, manager on core 39), the GPU peer's app context first with
  --device-per-host on it alone, disjoint cores, d 0 / d 1 (MD timings
  equal to plain's, where the local rank picks the device), Kokkos device
  neighbor lists, GPU-aware MPI on within the node, the null relaunch and
  resume of a two-rank Kokkos peer (state identical), 10,000 exchanges on
  both sides, rc 0, no error or NaN, zero dangerous builds. The controller
  ignored MD's Timer categories (floor source prior). The pool read type
  v100 and offered 25, then 22, idle 2xV100 nodes on both fabrics.
  The exact replay of the auto run reproduces 38 of 38 consults; replays
  of 21547233 and 21798574 print identical text under 13409aea and
  02ff4e3f.
- **No growth, by the rule.** Every consult picked 4 GPUs and held: the
  first predicted 111.9 s of gain (9,269 exchanges at 12.08 ms saved,
  the ideal prior) against 194.0 s required, a 14.0 s relaunch bound plus
  180 s of saving the 360 s acquisition bound would defer (320 s grace,
  start file and ssh check, which every GPU satellite gets). The whole
  run lasts about 4 min, less than that bound: growth needs about 16,800
  exchanges at 24 ms; at 50,000 the first consult predicts 595 s. The
  experiment line in cluster/README.md section 9 omitted E4_EXCHANGES
  (mine); it now carries E3's 50,000, E4_BOUND_MS=40, --time=01:20:00 and
  a node-class pin. Palmetto 2 refused `--constraint=sphase13b` ("Phases
  cannot be requested on Palmetto 2", 2026-12-02); the pin is now
  `chip_type_6148g&gpu_interconnect_pcie` (6148G with two PCIe V100s,
  phases 13b and 13c).
- **Cost at a fixed count.** Auto 253.7 s, 4.1% over plain: the null
  relaunch 3.6 s and about 26 ms between 41-exchange run chunks (6.7 s).
- **Physics.** Thermo stable; MD's E_pair and Press differ between runs by
  2-5% from different GPU minimizations (Temp within 0.2%), so runs are
  compared statistically.
- **Binding.** --map-by slot puts both MD ranks on package 0 while GPU1
  sits on NUMA 1, in plain and auto alike; the cost is unmeasured
  (0-2.4%), left as is so the two stay comparable.
- **Changed after the jobs.** cluster/e4.sh records the UCX Open MPI loads
  and all its transports (gpus.txt listed no CUDA transport for the UCX on
  the path, which could not be told from a failed query) and notes an auto
  run too short to grow; the end summary caps a peer's busy share at 100%
  (it printed 101%: the two GPU ranks' maxima summed over the mean cycle).

Open (the next job, cluster/README.md section 9): the multi-node path,
--map-by seq with two app contexts and --bind-to core under PRRTE, devices
in a satellite's ssh session, GPU-aware MPI between nodes, a GPU
satellite's start-up, and MD's measured service at 4 GPUs against the
prior's 12.1 ms.

## Status 2026-12-01, GPU-node growth (second arrangement), unrun

Owner, 2026-11-30/12-01: one case (CPU MD, GPU DPD) is not enough; add MD
on GPUs with DPD on CPUs, the run starting on one GPU node (V100: the A100
nodes are taken) and growing into idle GPU nodes, "one-node base plus GPU
satellites", and since GPU nodes have cores, give those to DPD as MD gets
more GPUs. (Five GPU nodes held from the start was weighed and set aside:
the ordinary launch on them would leave mscouple at best a tie.) SPH was
checked and set aside as the second case: LAMMPS has no Kokkos SPH, and the
GPU package accelerates only its pair forces, so the GPU peer would be
host-bound.

What was built (mscouple, uncommitted; the existing arrangement takes the
old code paths unchanged):

- **Trigger and roles** (`launch.py`): `-np auto` on a peer that asks for
  GPUs makes it the malleable peer, counted in GPU ranks (one per GPU);
  the other peer, which must run on CPU ranks, may be written `-np auto`
  too (`follows`: the cores of the nodes in use) or `-np N`. Two CPU
  autos are still refused.
- **Start and units** (`allocation.gpus_per_node`, `Manager.setup_gpu_growth`):
  the GPU peer starts on every GPU the job holds (SLURM_GPUS_ON_NODE, else
  SLURM_JOB_GPUS, CUDA_VISIBLE_DEVICES, nvidia-smi); every ceiling, the
  node size and the candidates the controller sees are GPUs.
- **CPU peer's count** (`Manager.partner_count`): every core of the nodes
  the GPU count runs on but the GPU ranks' and the manager's, the largest
  grid-good count for its box once that is known (so the first segment
  and the null relaunch keep the raw count). Since 2026-12-03 (owner) a
  change of the GPU count keeps the CPU peer's count instead while the
  decision's model has the GPU peer still the slower at the new count
  (`Manager.partner_kept`: `cpu_bound`, else the count below
  `balance_pick`, else for a rollover fit the predicted cycle at the pick
  above the CPU peer's measured service). Remembered per GPU count so
  one GPU count stands for one allocation (the controller keys its
  operating points by the malleable count alone). Recomputed at every
  launch; recorded in run.json (`gpu_growth.partner_at`) for continuation.
- **Pool** (`elastic.py`, `gpus=G`): offers only whole idle nodes with
  exactly G GPUs, none in use, of the base node's GPU type (read from its
  Gres), in the job's partition and fabrics, nodes of the base node's
  class first; a satellite asks `--gpus-per-node=<type>:<G>` and every
  core; GPUs are counted held and reachable; a GRES pending reason is a
  limit; every GPU satellite's first host gets the ssh check, which also
  counts the GPUs a session sees (1 to G-1: growth off; none listed is
  logged and left to the launch, whose device check stops it); releases keep
  the GPUs the next count needs, and a satellite of several nodes gives up
  the nodes it no longer needs (`release_hosts(offer_again=True)`, not
  blacklisted).
- **Placement** (`Manager.placement`, `elastic.placement_lines`): over
  several nodes the hostfile lists the host of every rank in world-rank
  order, the GPU peer's app context first, one rank per GPU of each node,
  then the CPU peer's ranks on the cores left; Open MPI maps it with
  `--map-by seq` (the user's `--map-by` is dropped for that launch,
  binding kept). Since 2026-12-02 that launch is one app context
  (`driver.py --mpmd <seg>/mpmd.json`: each rank takes its peer's
  arguments by world rank and splits the world by the table's row), since
  PRRTE aborts the two-app form (Status 2026-12-02). On one node the old
  by-slot launch is used with the GPU peer first. The base node's CUDA_VISIBLE_DEVICES is no longer forwarded.
- **Device** (`driver.py --device-per-host`): each GPU rank appends
  `d <ordinal among the peer's ranks on its host>` to `-k on ...`, so the
  device does not depend on how mpirun numbers node-local ranks across two
  app contexts; a host with fewer visible GPUs than ranks stops the launch.
- **Controller** (`Controller(accelerated=True)`): the GPU peer's LAMMPS
  Timer categories are not read (asynchronous kernels: in job 21547233 the
  Kokkos DPD peer shows 0.05 ms Pair and 7.9 ms Modify per window), so its
  service is modelled a/n + b (ideal 1/n prior at one count) and the comm
  excess is not tested; the manager passes no slow_hosts. The partner
  model is the existing one (positive g1 only, floor at the smallest
  partner service measured): the cores a growth adds to the CPU peer are
  not credited, so a balance cap, set against the CPU peer's current
  service, stops growth early, never late. Where the GPU peer's fitted
  floor b reaches the CPU peer's service there is no balance and only the
  gain gate stops growth; the trust region's reach n C/G then grows as
  the CPU peer gets faster, so a late step may ask for many nodes at once
  (a watch item for long runs, critic of 2026-12-01). In decisions.jsonl
  the cpu_* fields describe the malleable GPU peer and gpu_* the CPU
  peer. Everything else (gates, trust region, balance cap, verification,
  bans, probe) is count-agnostic and unchanged.

Validation (no run, no unit test, owner rules): py_compile; exact and
closed-loop replays of jobs 21546926, 21547233, 21547245 and 21798574
through the edited package print text identical to the pre-edit package
(`git archive HEAD mscouple`), so the existing arrangement's decisions are
unchanged; scratch calls of the new pure parts (parse, gpus_per_node,
node_offer/scan/plan on a synthetic node table, placement, partner counts
with the DPD box, trim, kokkos_device_args) gave the intended values. The
unit tests were not run; none was found that the change breaks.

Open, to be seen on the cluster (cluster/README.md section 9, E4):
`in.md` under Kokkos on several GPUs (needs `-pk kokkos newton on neigh
half`; its four dynamic groups copy every per-atom array to the host
every step, so MD may scale poorly over GPUs); whether Palmetto's Open MPI
5.0.1 maps `--map-by seq` and binds the two app contexts to disjoint
cores; CUDA-aware MPI; device visibility in an adopted ssh session; the
V100 nodes' cores, GPUs and idle count. The first job is the sizing run
(E4_RUNS=plain): growth over GPU nodes has something to gain only if MD on
the node's GPUs is slower than DPD on its cores.

## Status 2026-11-23, figures and a slow-node experiment

Owner, 23 Nov: "add first two that you recommend. also show some results of
replacing slow nodes with fast nodes when the algorithm grow slow nodes."

- **Figures.** Fig. 4c: time to solution with the queue wait, for the jobs
  of 21 Nov submitted together and the three October probe samples
  (`audit_tables.queue_comparison`): with its node granted at once the
  automatic run finished first in all four samples (2 to 5 min before the
  four-node launch in three, 2 h 18 min in the fourth); the run whose first
  request was not started finished 2 to 5 min after it in three. Fig. 6d:
  every run's speed-up against its CPU-hours relative to the ordinary
  launch (`cost_points`): 2.6x for 1.42x, 1.4x for 1.25x, the four-node
  launch 2.9x for 1.37x, the static run 1.0x for 0.98x, the wide case 2.6x
  for 2.09x over its first 20,000 exchanges. Audit: 112 wordings.
- **Replacement.** None of the five runs of 02ff4e3f met a slow node (no
  `slow cores` or `comm excess` line in any manager.log; the wide run's 36
  hosts lay within 19% of each other per atom, none 7% above every host
  held before it). The paper's claim rests on the code and on earlier
  revisions' runs, which the owner's rule keeps out of the paper. Prepared:
  `E3_FIRST_NODES` (`cluster/e3.sh`, `first_nodes_gate`), a fault injection
  outside mscouple that shows the auto run's manager only the named nodes
  as free until its first satellite request (at most `E3_FIRST_NODES_S`,
  300 s). Commands and expectations in `cluster/README.md`, section 8, "A
  slow node". Checked: the wrapper's output through the pool's own
  `parse_nodes` and `node_offer` on node records of 21 Nov (only the named
  node offered while the gate is open; every node after the first sbatch
  or the deadline; other scontrol calls unchanged). Not run on the cluster.
  Why the replacement sees all nodes: the pool rescans at most once a
  minute, the gate closes at the growth's sbatch, and the replacement waits
  a minute after that acquisition began (`Manager.replacement_ready`), so
  its scan comes after the gate closed.
  - 23 Nov: job 21797303 submitted with `E3_FIRST_NODES=node0422` while
    node0422, node0611 and node0612 were all fully allocated. Unless node0422
    is free when the job starts, the gate holds the run at 62 ranks for 300 s
    and it then grows as an ordinary automatic run. Added
    `E3_FIRST_NODES_WAIT` (minutes; the job waits for a named node to have
    free cores before the auto run, one `sinfo` a minute, `first_nodes.wait`).
  - Expected for node0422 (7713P, a third slower per atom) at 126 ranks
    after a host balance: `balanced_saving` about 13% of the Pair time, about
    1.5 ms per exchange, about 70 s over the exchanges left against about
    15-20 s required, so the replacement should pay.
- **Result: job 21798574** (23 Nov, harness 0f2fac9a, mscouple identical
  to 02ff4e3f file for file; `E3_RUNS="auto plain"`,
  `E3_FIRST_NODES=node01611,node0612`: node0611 misspelt, so the gate let
  the pool see node0612 alone, which was idle; no wait option in
  0f2fac9a). Base node node0399 (8358, A100). The replacement worked as
  designed, through the communication branch:
  - 62 -> 126 onto node0612 (EPYC 7543), the request 23 s after the
    launch, granted in 16.9 s; the gate closed at that sbatch (one
    restricted scan).
  - At the consult that verified the growth (seg02 window 9, 648
    exchanges in): 16.61 ms against 13.92 ms predicted, the rest of the
    cycle up 2.11 ms (12.7% of the cycle; comm 3.23 -> 4.74 ms), the pair
    work -5.3%: comm excess. Per host: node0612 Comm 5.37 ms against
    node0399's 4.12, 1.25 ms = 7.5% of the cycle (bound 7%), Pair per atom
    1.6% lower: blamed by the comm test, class (7543) excluded, node0611
    passed over.
  - The replacement waited 21 s (the pool's one-minute spacing after the
    first acquisition), then node0425 (8358) was granted in 17.5 s; the
    spare-core alternative started too and was cancelled. Relaunch at the
    same 126 ranks (9.98 s). Check on matched windows: 16.61 -> 13.51 ms,
    gain 3.1 +- 0.6 ms, blame upheld. Segment medians: 16.71 -> 13.19 ms;
    Comm per host 4.17/5.44 ms with node0612, 2.13/2.28 ms with node0425
    (the slow node's delay shows in the base node's Comm too, so the
    per-host comparison sees 1.3 of the 3.5 ms it cost the step).
  - Then 126 -> 242 onto node0446 (EPYC 9654, 192 cores, 116 used), and
    242 -> 286 on its remaining cores (gain 22 s against 20 s); held at
    286 (balance estimate 268; MD busy 6.39 < GPU busy 6.75 ms, step
    6.94 ms).
  - Wall 490.3 s, plain 1,287.6 s: 2.63x; 1.51x the CPU-hours. Cost of
    the slow node 21 s (3,027 exchanges at +3.52 ms = 10.7 s, relaunch
    10.0 s). Exact replay with 02ff4e3f: 75 consults, 71 same, 4 same with
    other numbers, 0 otherwise.
  - In the paper: Section 6.6 "A slow host" and Fig. 5 (manuscript/
    README.txt, History 23 Nov later). Open: the pair-interaction branch
    (node0422, EPYC 7713P) has not run with this revision.

## Status 2026-11-22, the runs of revision 02ff4e3f (21 Nov)

Five jobs, all on 21 Nov 2026 with 02ff4e3f (the request rule of Status
2026-11-19), clean tree, every run rc 0 except the wide case's ordinary
launch. Results in `cluster/results/e3_<job>`.

| Job | Runs | Node | Result |
|---|---|---|---|
| 21547233 (`E3_PROFILES=1`) | auto, plain | node0282 | auto 485.1 s, plain 1,283.2 s: 2.65x; 1.42x the CPU-hours |
| 21546926 | auto, plain | node0373 | auto 910.0 s, plain 1,306.0 s: 1.44x; 1.25x the CPU-hours |
| 21546931 | plain_sized (242 ranks) | node0282 + node0415, node0519, nodegbf3 | 439.1 s (predicted 412 s), 8.35 ms per exchange in the MD loop |
| 21547026 | static, plain | node0415 | static 1,318.8 s, plain 1,344.8 s: -1.9% |
| 21547245 (wide) | auto, plain | node0373 | auto 1,530.9 s; plain cut by the job's limit |

- **The two automatic runs took the same path, 62 -> 190 -> 242, and
  differ in the scheduler's answer to the first request.**
  - 21547233: request at the first stationary consult of the 62-rank
    segment (25 s after the launch), a whole idle 192-core node (node0466,
    EPYC 9654) granted after 16.2 s; 190 ranks from exchange 1,376, 242
    from 2,522 (95% of the exchanges). Relaunches 3.4, 12.6 and 21.3 s.
    Steps 25.04 -> 9.30 -> 8.04 ms.
  - 21546926: request as early (no whole idle node in the pool: 128 slots
    of spare cores on node0423 and node0400); the satellite stayed pending
    ("Exceeded maximum node limit during topology allocation") for the 320
    s allowed and was cancelled; the pool then offers nothing for 300 s
    (`BACKOFF_S`, elastic.py); the next request (a whole idle node,
    node0506) was granted after 14.4 s. The run was at 62 ranks until
    exchange 26,102, 665 s. Relaunches 3.3, 12.4 and 21.6 s. Steps 25.19
    -> 9.75 -> 8.17 ms.
  - So the request rule did what the replay said (the request goes out at
    the first eligible consult), and the wall time is set by whether the
    scheduler starts the satellite: 485 s or 910 s on one afternoon.
- **The sized ordinary launch ran at its first attempt** (heterogeneous
  job; the node lists were read from `SLURM_JOB_NODELIST_HET_GROUP_<i>`;
  ssh into the three CPU nodes worked): 439.1 s, 417.3 s in the MD
  production loop (Pair 5.07, Comm 2.32 ms per exchange at 11x11x2), 21 s
  outside the loops. It waited 2,548 s in the queue against 2,173 s for job
  21546926, submitted 11 s before it (6 min 15 s longer).
  - Execution: the automatic runs took 1.10x (485 s) and 2.07x (910 s) as
    long as the launch sized from the start.
  - With the queue wait: sized 2,987 s; automatic 21546926 3,083 s (96 s
    later); the one-node ordinary launch 3,479 s.
- **mscouple at a fixed count** (21547026): the static run was 26 s
  shorter than the ordinary launch on the same node. Its MD loops took 67 s
  less (1,275.0 against 1,342.4 s) and it spent 44 s outside them (2,500
  chunks of 20 exchanges). The ordinary launch ran 1,283 to 1,345 s on the
  day's three nodes (4.8%), so the 8% of the earlier pair (19401733's
  static run against 19915644) does not hold as a cost of mscouple.
- **Wide case** (21547245): 62 -> 702 -> 1,342 -> 2,223 ranks on 36 nodes,
  1,530.9 s, 474.6 CPU-hours. The first request (702 ranks) was not granted
  in 321 s (three satellites pending for Resources); after the back-off
  640 slots came in 11 s, then 640 and 881 more in 9 s each. At 2,223
  ranks the MD busy time (5.2 ms) is below the GPU's (6.8 ms): the growth
  from 1,342 overshot the balance, re-estimated at 1,524 afterwards. The
  job was submitted with `--time=01:15:00` (the wide case needs 05:15:00),
  so the ordinary launch was cut at its limit: 22,000 exchanges 2,555 s
  after its start, about 115 ms per exchange. Over the first 20,000
  exchanges, which both ran, the automatic run took 902 s and the ordinary
  launch 2,326 s (2.6x; owner, 22 Nov: compare at that cut, no
  extrapolation). Efficiency of the MD busy time against 62 ranks: 0.82
  at 702 ranks, 0.65 at 1,342 and at 2,223.
- **Velocity profiles** (21547233, `v_md.out`, `v_dpd.out`): the automatic
  run's last segment and the ordinary launch agree in every bin. Over the
  blocks of the last four fifths the largest difference is 1.4 standard
  errors in the MD bins and 3.2 in the DPD bins (at 65 A, 0.4% of the wall
  speed; 25 bins compared); in the last block the DPD bins differ by 0.7%
  of the wall speed (rms). The flow is still developing at the run's end
  (the profile is not yet linear).
- **Paper.** Section 6 is rebuilt around 21547233 (the run followed) with
  every run of the revision in its Table 4, the velocity profiles and the
  wide case in 6.7 (`manuscript/README.txt`, History, 22 Nov; audit passed).
  The replay of 21547233 with its own code decides as the run did at all 62
  consults; in the closed loop the old request rule (`--lazy-requests`)
  takes 7.5% longer.
- **To do with these.** The wide case's
  ordinary launch needs a rerun for a measured baseline
  (`E3_RUNS="auto plain" E3_INPUTS=example_couette_wide E3_EXCHANGES=100000
  E3_BOUND_MS=150 E3_DIR=cluster/results/e3_21547245 sbatch --time=04:45:00
  cluster/job_e3.slurm` keeps the finished auto run and runs plain again).
  Two of three automatic runs lost 620 s to a first request that did not
  start: the 320 s wait and the 300 s back-off are the pool's, unchanged
  since October.

## Status 2026-11-19, after the paper's final read: the request rule and more runs

The final read of the paper (`manuscript/final_read_2026-11-19.md`: my
read and two referee reads that saw only the paper) found one run of one
case too little. The owner accepted its recommendations the same day:
add runs, let a request for slots go out without the persistence
requirement, keep the static run as the control of Section 6.4 only.

- **The request rule (`mscouple/controller.py`, `consult`).** The
  persistence requirement (the lazy gate) now gates only a move back to a
  count already measured. A count not measured yet is taken as soon as its
  gain test passes, inside the slots held (as since 2026-10-08) and now
  beyond them too.
  - Why: a request costs nothing until it is granted, the run goes on at
    the count held meanwhile, and the manager rechecks the saving when the
    slots arrive (`saving_after_acquisition`). The wait only delayed the
    request: 38 s in job 19401733 (first eligible at exchange 617, filed
    at 2,122), 2.3-16.3% of the wall time in the closed-loop replays of 19
    jobs (Status 2026-11-04), and both referees asked what it buys.
  - Of two counts taken at once, one inside the slots held goes before
    one beyond them: it takes effect now, and the request follows from the
    count it leaves the run at. The regret decided this before: job
    19401733's second growth took 242 inside the 254 slots held while 286,
    which needed another node, had accrued 2 s of its 20 s. Without this
    order the run would have waited at 190 ranks for that node.
  - `Policy.lazy_requests = True` gives the rule as it was (an ablation
    switch like `lazy`, `rollover` and `timers`; `cluster/e3_replay.py
    --lazy-requests`).
  - Replays on job 19401733, the only auto run with full records kept
    here. Exact, the new rule: the 41 lazy holds of the 62-rank segment
    become "change 62 -> 190", and every other consult decides as the run
    did (242 at the second growth, the holds at 242 against 286 and 322).
    Exact with `--lazy-requests`: 93 consults as the run, 10 the same with
    other numbers, none otherwise, as with the run's own code. Closed
    loop: 575.7 s with the new rule (the path and time of `--lazy-off`),
    624.5 s with `--lazy-requests` (the reference of the paper's Table 4);
    a/n + b in place of the timer split now ends 1.8% later (586.0 s),
    where it ended 0.6% sooner behind the old rule.
  - How much the earlier request gains on the cluster depends on when the
    scheduler starts the satellite (a backfill pass may start it no
    sooner); the replay assumes the same wait after the request.
  - Unit tests: `mscouple/tests/test_controller.py` sets
    `Policy.lazy_requests = True`, because its tests exercise the gate's
    bookkeeping through growths beyond the slots held; with the switch the
    selection is the old expression exactly. The new default is covered by
    the replays above, not by a unit test (none added, none run: owner's
    rules of 2026-10-15 and 2026-10-26).
  - `mscouple/README.md` describes the rule. The paper still describes
    revision 8f0e11af and its run until the new runs replace them; its
    Table 4 replays that revision's code (`manuscript/replay_ablations.py`
    exports it), so the audit is unaffected.

- **Runs** (commands in `cluster/README.md`, section 8, "Runs after the
  paper's final read"). All of the revision pushed for them, so the paper
  can report every run of its revision.
  - B, on three to five days: `E3_RUNS="auto plain"`, the auto run and the
    ordinary one-node launch on one node.
  - A, with each B: `cluster/job_e3_sized.slurm`, the ordinary launch at
    242 md ranks on four nodes reserved from the start (run `plain_sized`
    of `e3.sh`, `cluster/sized_hosts.py`). It replaces the predicted 412 s
    and gives the larger reservation's queue wait on the same day.
  - S, once: `E3_RUNS="static plain"`, mscouple at a fixed count against
    the ordinary launch on one node.
  - C, once: `E3_PROFILES=1` with `E3_RUNS="auto plain"`: the scripts' own
    velocity profile lines switched on in the copies the runs read
    (example_couette carries them commented out; example_couette_wide has
    had them on in every run).
  - D, once: `example_couette_wide` with `E3_RUNS="auto plain"`. Its
    ordinary launch at 62 ranks has never been measured.
- **Not validated here.** The sized launch has not run: a heterogeneous
  job has only been probed empty on Palmetto (`queue_survey.sh`). Its host
  list was checked against made-up environments, its launch options
  against the manager's line of job 19401733 (the same hostfile, prefix
  and forwarded variables), and the report on a stand-in directory. No
  smoke run and no unit test was run (owner's rules).

## Status 2026-11-17, the gap arises under the driver (job 20750317)

Job G ran as 20750317 on node0373 (code 8cd799d7, 10,000 exchanges per run,
one job, every run rc 0 and healthy). Per exchange, the runs without mscouple's
driver agree in pair time to 0.4%: plain 21.225 ms, plain_heap 21.296 (+0.3%),
lib 21.212 (-0.1%) and lib_both 21.242 (+0.1%), all from LAMMPS's breakdown.
The static run is at 20.791 ms (-2.0%), from its telemetry. LAMMPS's breakdown
of its last chunk matches that (21.21 against 21.22 ms), and the telemetry's
categories add up to its loop time.

- **Not huge pages.** The node runs THP `always` (defrag `madvise`). Every
  run held the same 4.8-4.9 GB of anonymous huge pages, and moving LAMMPS's
  arrays into the heap changed nothing (+0.3%).
- **Not the process type, nor libm.** LAMMPS through its Python module,
  without the driver, matches the executable. Both process types bind
  liblammps's log, exp, sqrt, pow and erfc to glibc's libm 2.28.
- **Not the clock.** The cores' mean clock was 3,032-3,048 MHz in every run.
- **Not the physics.** Temperature, pair and bonded energies and pressure
  agree among all five runs, by fifths of the run and over the whole.
- **The minimization argument is withdrawn.** In one job the minimization's
  pair time differs by up to 0.7% between runs without the driver (static:
  -0.5%). The 1% of the 16 Nov reading compared runs of different jobs.
- **Not chunks alone.** On the desktop the lmp executable ran an MD-only
  input as one run and as 100-step chunks (`run 100 pre no post yes`, paired,
  concurrent, cores swapped) at the same pair time: +0.46, -0.16, -0.49 and
  -0.10%.

So the gap arises under the driver. The driver's per-chunk work is rank 0
reading the manifest and control files, writing a status file and
broadcasting the decision, which leaves LAMMPS's loop alone. That leaves two
parts: the fix's telemetry (`monitor ... window 20`, on only under the
driver) and the chunked execution of the coupled run (uncoupled on the
desktop).

- **Job H, prepared and not run.** e3.sh's `variant_inputs` builds plain's
  scripts with the telemetry (`plain_monitor`), with both productions in
  chunks of 20 exchanges as the driver runs them (`plain_chunks`: a LAMMPS
  loop of `run C pre no post yes`), or both (`plain_chunks_monitor`).
  `cluster/gap_report.py` sums LAMMPS's breakdowns over chunks and sets the
  telemetry beside them where a run wrote it. Command in cluster/README.md,
  E3 (scripts only, no rebuild).
- **Paper.** 6.1 again says "for a reason we have not identified"; the 16
  Nov sentence that put the gap in the processes is withdrawn.
- **Job H = 20895727 (node0284, later on 2026-11-17).** Neither the
  telemetry nor the chunks cause the gap. Pair time per exchange:

  | Run | Pair (ms) | Note |
  | --- | --- | --- |
  | plain | 21.080 | |
  | plain_monitor | 21.069 | telemetry equals LAMMPS's own timers |
  | plain_chunks | 21.080 | 500 chunks, `post yes` |
  | plain_chunks_monitor | 21.140 | |
  | static | 20.563 | -2.5% |

  - The static run lies below a near-constant 0.5 ms in every fifth of the
    run (20.24-20.73 against 20.77-21.23 ms), with the same upward drift.
  - It is faster on every rank alike: minimum, mean and maximum alike,
    max/mean 1.077 against 1.079.
  - It does the same work: 17.23-17.29 million neighbour pairs at the end
    in all runs.
  - Only two things are left that every run under mscouple has and no
    other run has. One is the driver itself: command replay, the chunk loop
    with `post no`, the status and manifest files. The other is the manager
    pinned to CPU 63, which every other run leaves idle.
- **Job I = 20905470 (node0281, later on 2026-11-17).** The drivers alone
  carry the gap; the manager's core does not. Pair time per exchange:

  | Run | Pair (ms) | Note |
  | --- | --- | --- |
  | plain | 20.899 | |
  | plain_core63 | 20.970 | +0.3%; a process waking every 0.5 s on CPU 63 |
  | driver | 20.453 | -2.1%; drivers under mpirun, no manager |
  | driver_core63 | 20.444 | -2.2% |
  | static | 20.461 | -2.1% |

  - **It starts before the first chunk.** The MD minimization runs before
    the coupling fix exists. Its mean pair time is 1.042-1.051 s in all seven
    driver runs on record (19401733 auto and static, G, H and I) and
    1.052-1.063 s in all eleven runs without the driver (19915644, G, H, I):
    -1.0% on average, no overlap. Its bond time is 0.00457-0.00470 s
    against 0.00487-0.00501 s (-5.5%). Job G's reading ("the minimization
    argument is withdrawn") compared single pairs; over all runs the
    minimization does separate, by the driver and not by the process type
    (lib and lib_both are on the slow side).
  - Before the minimization the driver differs from `lib` (lib_md.py, one
    `file` call) in two ways: it has imported its own modules, and it issues
    the script line by line through `command`. LAMMPS receives the same
    commands. A 5% shorter bond loop, a loop of indexed loads and stores,
    points to where the arrays lie rather than to the work.
  - **Desktop.** The driver against lmp on the MD-only input (4 paired
    concurrent runs, cores swapped): pair -0.2/+0.1/-0.1/-0.0% in the
    minimization, -0.1/-0.3/-0.3/-0.1% in production, so no gap there
    (glibc 2.43, CPython 3.12, 4 ranks of ~13k atoms; the cluster has glibc
    2.28, CPython 3.10, 62 ranks of ~800). On the desktop every mode (file,
    line by line, driver imported, driver) puts x, f and v in mappings of
    their own at equal offsets modulo 4 KiB, and the integer arrays in the
    heap.
- **Job J = 20951441 (node0384, 2026-11-18).** The pair time follows where
  glibc's malloc put LAMMPS's per-atom arrays.

  | Run | Pair (ms) | Ranks with x moved | Bond, minimization |
  | --- | --- | --- | --- |
  | plain | 21.227 | not recorded | 0.00494 s |
  | lib | 21.232 (+0.0%) | 0 of 62 | 0.00490 s |
  | lib_import | 21.234 (+0.0%) | 0 of 62 | 0.00491 s |
  | lib_lines | 21.025 (-1.0%) | 25 of 62 | 0.00481 s |
  | driver_md | 20.761 (-2.2%) | 62 of 62 | 0.00463 s |
  | driver | 20.807 (-2.0%) | 62 of 62 | 0.00470 s |

  - **The placement.** LAMMPS creates the per-atom arrays for one atom and
    grows them with realloc in read_data, in the order tag, type, mask,
    image, x, v, f (each 2-D array a data block and a block of row
    pointers). Without the driver every rank gets them back to back in the
    heap: v lies 524,320 bytes past x and f 1,048,640, so f is 64 bytes past
    x modulo 4 KiB, and v 32. Under the driver, x sits about 120 KB lower
    against v and f on every rank (v - x = 643-647 KB; the molecule array
    takes the place right after x), so f lies anywhere from x modulo 4 KiB.
    f lies 32 bytes past v in every run.
  - **Not the imports; partly the line-by-line replay.** Importing the
    driver's modules first changed nothing. Issuing the script line by line
    moved x on 25 of 62 ranks, and the run gained half as much as the driver.
    The rest of the driver's Python work between commands moves it on all.
  - **Likely mechanism, not yet measured: 4K aliasing.** With f 64 bytes
    past x modulo 4 KiB, a store to f[j] and a later load of x[j+2] or x[j+3]
    share their low 12 address bits, and Intel cores hold such a load back
    until the store's full address is known. Neighbour lists run through
    consecutive atom indices, and consecutive bonds share atoms, so the pair
    loop and above all the bond loop meet it often. The same arithmetic
    makes f 32 bytes past v delay loads of v[j+1] and v[j+2] in dpd/tstat's
    loop in every run.
  - **Job K, prepared and not run.** e3.sh arms `plain_mmap` and
    `driver_mmap` (glibc's mmap threshold fixed at 256 KiB for the MD peer,
    so x, v and f each get a mapping of their own and lie at the same place
    in their first pages) and `plain_alloc` (plain with cluster/alloc_log.c
    preloaded: where the lmp executable's x, v and f lie, not recorded so
    far; plain_mmap preloads it too). E3_PROBE=1 adds cluster/proc_probe.py
    (memory maps, and LD_BLOCKS_PARTIAL.ADDRESS_ALIAS counts where perf may
    count a user's own processes). Command and the expected outcomes in
    cluster/README.md, E3.
  - **Paper.** Unchanged ("for a reason we have not identified") until a run
    without the driver reaches the driver's pair time by its placement alone.
- **Job K = 21000604 (node0398, 2026-11-18). Cause found: 4K aliasing from
  the placement of x and f.** All five runs rc 0; perf counted on all 62 MD
  processes of each run (perf_event_paranoid allows it on Palmetto 2).

  | Run | Pair (ms) | x, v, f | 4K-alias events per 1,000 user instructions |
  | --- | --- | --- | --- |
  | plain | 21.095 | (as plain_alloc) | 13.47 |
  | plain_alloc | 21.190 (+0.5%) | heap, back to back: f - x = 64, v - x = 32 on 62 of 62 | 13.42 |
  | plain_mmap | 20.718 (-1.8%) | own mappings: f - x = 0, v - x = 0 on 62 of 62 | 6.62 |
  | driver | 20.671 (-2.0%) | heap, x moved: f - x anywhere | 6.97 |
  | driver_mmap | 20.628 (-2.2%) | own mappings: f - x = 0 on 62 of 62 | 7.21 |

  - **The ordinary launch's layout.** The lmp executable holds x, v and f
    back to back in the heap on every process, as lib does (cluster/
    alloc_log.c; the preloaded logger leaves the layout and the aliasing
    count unchanged).
  - **Placement alone reproduces the gap.** Fixing only the MD processes'
    mmap threshold (no driver, same executable and commands) halves the
    4K-aliasing count and brings the pair time to within 0.2% of the
    driver's. The production bond time fell 2.6% too.
  - **Per process, inside the driver run.** The two processes whose offset
    (f - x = 80 bytes) aliases a store to f[j] with the loads of x[j+3] and
    x[j+4] counted the most, 11.7 and 14.4; the other 60 count 5.6-10.7
    (median 7.0), whether their nearest alias lies 4 to 40 atoms ahead (17,
    median 6.8), on the same atom (1, 7.8) or nowhere within 40 (42, median
    7.1). So the cost is loads of x a few atoms after a stored f, as in the
    ordinary launch's 64 bytes (x[j+2] and x[j+3]); the same atom's x, as
    in the mmap runs, costs nothing extra.
  - **f - v = 32 costs little.** driver (f - v = 32) and driver_mmap (0)
    count alike (7.0 and 7.2): dpd/tstat loads v only inside its 5 A cutoff.
  - **Size.** The ordinary launch's extra 91e9 alias events per 30 s over 62
    processes come to about 1.2 million per process per exchange, against
    0.38 ms (about 1.1 million cycles) of pair time: about one cycle each.
  - The minimization, before atoms are sorted, shows little of it (pair
    +0.3% in plain_mmap); it is a production-run effect.
  - **Paper.** Not mentioned (owner, 18 Nov: "if the gap is an accident of
    memory layout, we dont need to mention it in the manuscript"): 6.1's
    sentence on it and 6.4's "although its pair interactions ran faster" are
    removed, with their two audit checks. The paper's figures include the
    gap: like for like, the speed-up over the ordinary launch would be about
    2.06x rather than 2.10x (still 2.1), and the static run's cost at a fixed
    count about 10% rather than 8%, about 70% of it outside the loops rather
    than 91%. manuscript/README.txt, Claim boundaries, has the record. Audit
    passed, 17 pages.
  - **Not a change to mscouple.** The driver's favourable layout is chance.
    A user's ordinary LAMMPS run on glibc gains about 2% of pair time from
    `MALLOC_MMAP_THRESHOLD_=262144` on this case; LAMMPS could avoid it by
    padding its per-atom arrays. Neither is in scope here.

## Status 2026-11-16, the ordinary launch on the run's node

The plain mpirun run pinned to node0370, submitted 2026-11-09, ran as job
19915644 on 2026-11-13 after a 97.6 h queue wait (34e84e79;
`cluster/results/e3_19915644`). It finished with rc 0 in 1,285.2 s: 63
processes bound (the GPU peer on package 0 core 0), the 31x2x1 MD grid, no
dangerous builds or errors, atom counts unchanged, inputs identical to the
run's (md5). MD loops 1,281.6 s (production 1,280.3 s, 25.61 ms per
exchange), 3.6 s outside them. The automatic run (610.7 s) is 2.104x faster
(2.098x against job 19894940).

- **The nodes do not differ.** The MD pair time per exchange (LAMMPS's
  breakdown, mean over processes) is 21.590 ms here and 21.594 ms on
  node0413, and the walls differ by 0.3%. The 2026-11-09 reading that
  node0413 was 2.9% slower in pair work is withdrawn.
- **The 2.9% is between the launches.** On node0370 the ordinary launch's
  pair time is still 2.9% above the static run's (20.99 ms, telemetry mean
  weighted by exchanges, job 19401733). The instruments agree on the same
  steps: the static run's last chunk reads 21.46 ms in LAMMPS's breakdown and
  21.48 ms in the telemetry. The static run's pair time rose from 20.5 to
  21.2 ms over its run (tenths of the exchanges), below the ordinary launch's
  mean throughout. The cause is not established. Besides the chunks, mscouple
  runs LAMMPS as a library under the Python driver with telemetry on, the
  ordinary launch as the `lmp` executable of the same build. It is worth
  about 30 s of the ordinary launch's wall time and about 11 s of the
  automatic run's pair time.
- **Static against plain on one node:** +101.5 s (7.9%), of which 92.2 s
  are outside the LAMMPS loops (92.0 s of pauses between the 2,500 chunks)
  and 9.3 s inside them. Inside, that is the net of about 30 s less pair time
  and about 40 s more in the rest of the step.
- **Paper (manuscript/README.txt, History, 16 Nov):** PLAIN = 19915644;
  headline unchanged at 2.1x. 6.1 now says the baseline ran on the node the
  automatic run started on, and that its 2.9% longer pair time has a cause
  not identified and is included in the speed-ups. Table 5 shows 1285; the
  queue arms are 52 s and 43 s later in samples 1-2. Fig. 3b regenerated.
  The data statement's code link is corrected to
  github.com/MuthComp-Group/Multiscale_software (it had named a repository
  that does not exist). Audit passed; 20 pages.
- **Diagnosis (later on 2026-11-16; owner: "find the cause of 2.9% gap").**
  - *The processes carry it.* The energy minimization is the same work in
    both runs (equal energies to every digit) and runs before `fix mui`
    exists, in one command. Its mean Pair time is already longer in the
    `lmp` executable: 1.0568 s (node0370) and 1.0579 s (node0413), against
    1.0462 s (static) and 1.0448 s (auto), +1.0 to 1.3%. Bond is +6%.
  - *Not the chunks.* Over the same exchanges (303-8,142) the pair time at
    20 exchanges per chunk (static) and 35 (auto) differs by +0.2%.
  - *Binding and node load are the same.* The core binding is identical
    (coupling.log). node_load.jsonl shows 62.9 busy cores (static) and 63.0
    (plain).
  - *Desktop (THP `madvise`, glibc 2.43, CPython 3.12).* An MD-only copy of
    in.md was run in pairs at the same time on 4+4 P-cores, cores swapped.
    The `lmp` executable and LAMMPS under the Python module with mpi4py
    took the same pair time (-0.2%, +0.1%, -0.2%). Both processes keep
    LAMMPS's large arrays in mappings of their own (heap 16 and 19 MiB).
    The `lmp` executable with glibc's heap on huge pages
    (`glibc.malloc.hugetlb=1`, mmap threshold 32 MiB, 180 MiB of huge
    pages) took 0.6-1.2% less pair time in four of four pairs, and 5-25%
    less communication time.
  - *Reading.* Transparent huge pages are the leading explanation: Rocky 8
    nodes may use `always`, and the conda-based Python process may place or
    back LAMMPS's memory differently. This is not shown on the cluster yet.
    libm bindings are equal on the desktop (both glibc).
  - *Decisive job G, prepared and not run.* E3 runs `plain`, `plain_heap`
    (glibc's mmap threshold at 32 MiB), `lib` and `lib_both`
    (`cluster/lib_md.py`: in.md through LAMMPS's Python module in one `file`
    call, no driver) and `static`, at 10,000 exchanges, on any node of the
    type. env.txt now records the THP setting, glibc and the libm bindings
    of both process types. node_load.jsonl now samples the cores' clock and
    the anonymous huge pages. `cluster/gap_report.py` compares the runs.
    Command in cluster/README.md, E3.
- **Paper (manuscript/README.txt, History, "16 Nov, later").**
  - Condensed from 20 to 17 pages.
  - The best schedule is charged the run's own time outside its steady
    exchanges: 554 s, so the run took 1.10x as long, not 1.07x.
  - 6.1 states the minimization's 1% and that at least part of the gap lies
    in the processes, not in chunks or telemetry.
  - The data statement names the MIT license.
- **Deleted (owner).** `cluster/results/e3_19894940`, the node0413 launch
  (the cluster keeps its copy), and the 10 Nov Section 6 backup.
- **License.** `mscouple/` is MIT: `mscouple/LICENSE` and pyproject, on
  cluster-gate-a as f5ba1fa4. Main has `LICENSE` and a README License
  section as d4db0535. That sits on 5d84fb83, which brings main's
  `mscouple/` to the paper's revision 8f0e11af. All local and unpushed.
- **Next (owner).**
  1. Commit the cluster scripts and REALLOCATION.md.
  2. `git push origin cluster-gate-a main`.
  3. On the cluster, `git pull --ff-only`.
  4. Submit job G: `E3_RUNS="plain plain_heap lib lib_both static" E3_EXCHANGES=10000 sbatch --time=00:50:00 cluster/job_e3.slurm`.
- **main** (local, unpushed): 5d84fb83 brings `mscouple/` to 8f0e11af on top
  of 562915d4, and d4db0535 adds the MIT license. `example_couette` keeps its
  velocity output for `plot_coupled.py`.

## Status 2026-11-10, the paper checked against the records and the code

The owner asked for a fresh check of the whole paper (manuscript/README.txt,
10 Nov, lists every correction). What it found that concerns the software
and the measurements, not only the wording:

- **Wall time.** A run's wall is its first launch to its last mpirun exit
  (`segments.jsonl`); the manager's start-up before the first launch is
  stamped nowhere. From the job script's 60 s spacing of scheduler calls
  (`slurm_gap`) the automatic run's `python -m mscouple` started 1.4-2.4 s
  before its first launch (about 1.8 s; under 0.8 s for the static run,
  which ran second and found the package compiled), while the plain run's
  1,281.2 s is stamped around its whole mpirun command. Counted end to
  end the automatic run is about 2.09x faster than plain mpirun, 2.10x by
  the wall as defined; the paper now defines the wall and gives both.
  (Later the same day the paper's results section was rewritten from an
  account of the run into an analysis of it, on the owner's review request;
  it quotes speed-ups to two figures, so both read 2.1 and the paper gives
  that. The relaunch table below became Table 3. manuscript/README.txt,
  History, "10 Nov, later".)
  Not done (owner's call): a `t_start` of the manager's own process in
  `run.json`, or a stamp around the command in `cluster/lib.sh`
  `run_mscouple`, would make the next run's figure exact.
- **Relaunch cost.** `cost_s` (3.91, 14.70, 19.13 s) is the span from the
  stop to the end of the first chunk that exchanged, less that chunk's
  exchanges at the first window's mean; the paper's Table 2 had shown the
  spans (4.7, 16.1, 22.2 s) as "to the first exchange". The first chunk
  after the two-node relaunches ran 0.40 and 2.07 s longer than at the
  segment's median step (13.4 and 25.3 against 9.5 and 8.3 ms per
  exchange), which `cost_s` leaves out by construction.
- **Where a two-node relaunch goes** (seg02, seg03 `md.log` and driver
  logs): Python's imports with MPI_Init and the communicator split 5.2
  and 5.4 s (2.1 s on one node); `read_restart` 3.6 and 5.4 s, of which
  LAMMPS's special-bond lists ("Finding 1-2 1-3 1-4 neighbors") 3.5 and
  5.3 s against 0.003 s on one node; about 3 s from the coupling fix's
  command to the run (1 s stamps; MUI's interface creation is the likely
  part); the balance commands 0.01 s. The file read and the balance,
  which the paper had named, are negligible.
- **Replay.** `cluster/e3_replay.py --closed` prints its wall to the
  millisecond (was a tenth): the base replay is 624.524 s, which the
  paper's table had as 624.
- **What the paper had wrong about the code** (two independent reads of
  mscouple at 8f0e11af, each finding verified): `manager.py` is not free
  of LAMMPS (command lines, `grid.py` counts, thermo rows at the null
  relaunch, script scans), only the controller and the pool are; consults
  back off to 64 windows in a converged hold; the lazy gate also holds a
  move back to a measured count; the first admissible count at or above
  the balance joins the pool; the slow-core saving is `balanced_saving`
  once the host balance applied; the start snap, the probe, safety
  boundaries and a forced release are not verified; several constants
  besides the two 7% ones are design constants.

The plain run pinned to node0370, which the owner submitted, was still
pending on 2026-11-10; job 19894940 stays the paper's baseline until it
arrives.

## Status 2026-11-09, a plain mpirun baseline

The owner chose a plain mpirun run as the answer to the static run's
chunks (Status 2026-11-06; options were the static run at the automatic
run's window or this). `cluster/e3.sh` has a third run, `plain`
(`run_plain` in `cluster/lib.sh`), outside the default `E3_RUNS`: the
static run's mpirun line without the drivers, at the same count, with the
same executables, LAMMPS options and binding and the GPU peer first, as
`Manager.command` launches it, so every rank takes the static run's core;
the scaled scripts copied into `plain/` run their own run lines in one
launch. Its `run.json` records the wall time from mpirun's start to its
exit, as `run_wall` counts the other runs. `cluster/e3_report.py` prints
it, the static run's cost against it (mscouple at a fixed count), auto's
speed-up over it and each run's md time inside and outside its LAMMPS
loops; on job 19401733 that split is 548 + 63 s (auto) and 1,291 + 96 s
(static). Expected from job 19401733's chunk costs: about 1,200-1,280 s,
so the automatic run about 2.0-2.1x faster than plain mpirun against
2.27x against the static run.

Result, job 19894940 (34e84e79, submitted without `--nodelist`, so it ran
on node0413, the same Xeon 8358 + A100 80GB type as node0370;
`cluster/results/e3_19894940`): finished, rc 0, 1,281.2 s from mpirun's
start to its exit, 63 processes bound (the GPU peer on package 0 core 0),
the run's 31x2x1 MD grid, no dangerous builds or errors, atom counts
unchanged. MD loops 1,278.4 s (the production run 1,277.1 s, 25.54 ms per
exchange), 2.9 s outside them. The automatic run (611 s) is 2.10x faster
than it; the static run took 105.4 s (8.2%) longer: 92.9 s outside the
LAMMPS loops, of which 92.0 s are the pauses between its 2,500 chunks
(its windows' time less its production loops, 36.8 ms each), and 12.5 s
inside them. Two caveats:
- node0413 is slower in pair work: the MD pair time per exchange was
  21.59 ms against the static run's 20.99 ms (telemetry, time-weighted;
  +2.9%, about 30 s). At node0370's pair speed the plain run would take
  about 1,250 s, about 2.05x. Thermodynamics match (temperature 235.6-
  235.7, pressure -6,180 to -6,300 in both over the last 200,000 steps).
- The 6 Nov reading that each chunk boundary carries a neighbour-list
  build is wrong: time-weighted, neighbour time per exchange is the same
  at 20 and 35 exchanges per chunk (0.20/0.19 ms) and in the plain run
  (0.19 ms, 1,457 builds); the medians of 20-exchange windows, which hold
  no build or one, made it look like one build per chunk.
The paper (manuscript/README.txt, 9 Nov) now uses the plain run as the
baseline: 2.10x over the ordinary launch, 2.27x over the static run, the
static run's 105 s split as above, Table 4 and the hindsight's static arm
at 242 ranks recomputed as ordinary launches (412 s predicted from the
final segment's 8.15 ms per exchange inside the loops plus 4 s).

## Status 2026-11-06, job 19401733 (the paper's run)

E3 with 8f0e11af (the check after an acquisition), clean tree, node0370
(Xeon 8358, A100), 5 Nov 22:14-22:53.

- **Path.** 62 -> 190 -> 242, held to the end. The growth to 190 was
  decided at exchange 2,122 (persistence met: regret 33.2 s against the
  32.9 s bound; gain 751 s against 255 s required, 223 s of it deferred at
  the 360 s bound; reach 62 x 25.33 / 8.03 = 196, so 190 was the largest
  candidate). Whole idle node0528 (EPYC 9654, 192 cores) and the spare-core
  alternative both started 152 s after sbatch; the whole node was kept.
  The check after the acquisition passed unchanged (170 windows at
  25.54 ms against the 25.37 ms taken). 190 -> 242 at exchange 9,277 on the
  satellite's spare cores (286, the first count at the balance point of
  267, needed a node and had not met persistence). At 242: 286 and later
  322 predicted 0.6 and 0.9 ms faster with negative lower bounds and
  25 / 14 s gain against 44 / 47 s required: hold. Balance point about 280.
- **Times.** Steps 25.50 (62), 9.47 (190), 8.31 ms (242); MD busy 7.88 and
  GPU 6.87 ms at 242. Automatic 611 s, static 1,387 s: 2.27x; CPU-hours
  32.0 against 24.7. Best schedule from the same start 570 s (1.07x),
  static at 242 from the start 448 s. Relaunches 4.7, 16.1, 22.2 s.
  Predictions -2.3% (190) and +1.5% (242). Host test: node0528 6.4% and
  9.7% less Pair per atom than node0370, no blame; host balance gave its
  ranks 6% and 10% more atoms, Pair per exchange then 6.20/6.16 and
  4.78/4.88 ms.
- **Replays.** Exact: 103 of 103 consults as the run decided. Closed loop
  624.5 s: e3_replay.py grants every acquisition as 64-core nodes, so it
  has no spare slots for 242 and grows 190 -> 286 after a second
  acquisition (decided at 18,135, stop 33,793). Ablations: persistence off
  -7.8%, a/n + b -0.6%, no bursts -0.1%. Possible change (not made):
  replay the run's own grant sizes.
- **The static arm's chunks.** The static run's step was 26.86 ms over the
  automatic 62-rank segment's exchanges against that segment's 25.50 ms.
  The static run keeps the 20-exchange starting window (chunk), the
  automatic run re-derives about 1 s windows (35 exchanges at 62). The
  neighbour time per chunk is the same in both (6.63 against 6.64 ms) and
  so is the time per chunk outside the LAMMPS loop (about 24-25 ms);
  LAMMPS's loop time per exchange 25.62 against 24.82 ms. At the automatic
  segment's step the static run would take 1,307 s (2.14x). The same
  comparison over the earlier jobs, before their records were deleted
  (static over seg01's exchanges against seg01, both at 62): 18303645
  25.64/24.91, 18324031 25.34/25.07, 18977385 25.76/25.43, 19048966
  26.06/25.53, 19268254 25.61/25.23 (19207362 balanced its static
  launch: 26.88/26.49); so 0.3-0.7 ms before, 1.36 ms here. The paper
  states it (Sections 6.2, 6.3, 7). Fix pending owner (chunk-pause biases,
  2026-11-02): the static arm at the automatic run's window, or a plain
  mpirun static arm.
- **Paper.** manuscript/ switched to this run on 2026-11-06 (audit_tables.RUN;
  the scripts read only this run and the three queue surveys).
- **Results pruned (owner, 2026-11-06: "remove the results of runs that we
  dont put on the manuscript").** cluster/results keeps e3_19401733 and
  queue_20261021_170341, queue_20261022_181022, queue_20261027_131226
  (Table 4). Deleted locally (the cluster keeps its copies): E3 jobs
  17460600-19268254 (runs 1-20 and the wide and V100 runs), e1_17316682
  (+ .out), e1_17400913, the three e3_preflight logs. Replays of later code
  can use e3_19401733 only, unless the cluster copies are fetched again.

## Status 2026-11-05, the check after an acquisition

Owner, after job 19268254 grew to 374: "if it still grows to 374 ranks,
then the result is not what i want. the final ranks ... should be around
240". Uncommitted, in `mscouple/manager.py` and `cluster/e3_replay.py`;
no test changed, none run (owner rule).

- **Rule.** After a growth's acquisition the manager already required the
  saving at its lower bound, over the exchanges left, to repay the
  transition. That bound now loses what the windows read during the
  acquisition ran faster than the step the decision took for the count
  running (`saving_after_acquisition`: their median against
  `t_current_ms`; slower windows change nothing). Job 19268254's
  242 -> 374 rested on a 21-window regime at 10.11 ms (a slowdown on the
  GPU node, bound 1.26 ms); the 14 windows of its 17 s acquisition ran at
  8.08 ms, so the bound becomes -0.77 ms, the run holds at 242 and the
  satellite goes back.
- **Rejected first: a full re-consult after every grant** (the path a
  partial grant already took). After a long acquisition the regime is long,
  the stationarity test's halves-differ bound tightens, and the 62-rank
  segment's slow drift (25.7 against 26.1 ms) fails it: the re-consult
  holds, the pool rests 300 s, and closed-loop replays of runs 8, 10, 15,
  18 and 19 took 28-149% longer (run 19 never grew). Reverted.
- **Replay.** `e3_replay.py` calls the manager's own function when the code
  replayed has it. Exact mode lists, for each growth that acquired slots,
  what the check decides on the run's own decision record and the windows
  up to the cycle it read before placing the stop. Over runs 1-20, 38 such
  growths: 37 grow (their acquisition windows within about 3% of the step
  taken), 1 holds (job 19268254's 374). Closed loops: 0 of 40 changed
  (runs 1-20, base and `--no-bursts`, against the 739dac00 results).
  Exact replay of job 19268254 with this code: 111 consults, the same
  95/15/1 as with its own code.
- **Next (owner).** Commit, push, rebuild nothing (Python only), and run
  E3 again; the manuscript then shows that run (owner: one run, the
  latest revision, no count; done in manuscript/ on 2026-11-05 with run
  16 standing in until then).

## Status 2026-11-04, job 19268254

**First run of the z-only launch balance and of the host balance (E3 job
19268254, code 739dac00). Owner: "the result is here".**

- **Run.** Auto grew 62 -> 190 -> 242 -> 374 md ranks (at exchanges 2,851,
  4,008 and 22,730) and finished in 482 s against 1,316 s static (2.73x),
  the fastest E3 run at cadence 5. Whole idle nodes (node0461, node0478, AMD
  EPYC 9654) started 13-16 s after sbatch. Nothing failed.
- **Launch balance.** As intended. The 62-rank segments (31 x 2 x 1) ran
  no balance, and md was busy 25.2 ms per exchange (26.4 in job 19207362,
  25.5 in job 19048966). 190 (19 x 5 x 2), 242 (11 x 11 x 2) and 374 (17 x
  11 x 2) logged `balance 1.0 shift z` (LAMMPS imbalance 1.23 -> 1.09, 1.24
  -> 1.12, 1.32 -> 1.15).
- **Host balance.** It ran after the first window of all three multi-host
  launches (`balance 1.0 x ...`; the GPU node's slabs 5.2%, 7.8% and 11.7%
  narrower). The hosts' mean Pair times per exchange now agree within
  1.5%: 6.13/6.12 ms at 190, 4.76/4.72 at 242, 2.87/2.91/2.88 at 374,
  against 6.58/5.96 at 190 in job 19207362.
  - The step waits for the slowest rank. Its Pair time over the mean,
    window 0 (before the cuts) against the rest of the segment: 1.180 ->
    1.177 at 190, 1.223 -> 1.194 at 242, 1.321 -> 1.239 at 374. That is
    -0.3%, -2.4% and -6.3%, against -5.2%, -7.8% and -11.7% predicted.
    Earlier jobs' segments without the host balance move -0.2% to -2.0%
    over the same comparison.
  - Cause: the satellites' slowest rank stands further above their mean
    (1.18-1.23 per window, sd 0.02) than the GPU node's (1.14-1.15). They
    hold 120-192 ranks against its 62. Equalizing the means moved the
    slowest rank onto a satellite at about its old level.
  - Predicting from each host's maximum, scaled by its slab width, gives
    -1.2%, -5.8% and -5.2%, close to what happened. Cuts that equalize the
    maxima would have gained about 2.3%, 3.9% and 1.2% more than the means
    (replay on the first windows), comparable to that prediction's error.
- **Efficiency.** md busy per exchange and the efficiency against this
  job's 62 ranks (25.23 ms):
  - 190: 9.47 ms, 87%. This segment had 10 windows. Job 19207362's 190
    ran 9.06 ms (91%): Pair was equal, and Comm was 0.17 ms lower on both
    hosts, on another node pair.
  - 242: 7.62 ms, 85%, with the slowdown's windows left out.
  - 374: 5.37 ms, 78%.

  Interpolated through 242 and 374, md keeps the GPU's pace (6.75 ms) from
  about 275 ranks (controller: 272). That compares with 232 at full
  efficiency, about 270 in job 19207362 and 286 in job 19048966.

  What is left at 242 is about 1 ms of halo exchange per exchange, which
  barely falls with more ranks: the 12 A ghost shell holds 18.3 times a
  rank's atoms at 242 and 26.0 at 374 (grid.describe). The rest is the
  slowest rank's Pair, 1.19-1.24 times the mean.
- **374 overshoot.**
  - At 242, windows 121-139 (03:42:55-03:43:19) ran 9-22 ms against 8.0.
    The GPU node's slowest Pair rose to as much as 8.1 ms against about
    5.5, and Comm and dpd's wait rose with it. The satellite was
    unchanged.
  - The consult at window 136 found the up-change (reference 7.95 ms) and
    cut the regime to its 21 newest windows (10.1 ms). At window 140 the
    controller grew to its balance estimate of 374. The 15 windows after
    ran 7.9-8.5 ms.
  - At 374 md is busy 5.37 ms of the 6.85 ms cycle and waits 20%. The
    balance is about 272.
  - The wall time gained about 20 s: 242 at 8.0 ms for the remaining
    29,000 exchanges, against 374 at 6.85 ms after a 14 s transition. The
    controller had held at 242 for 120 windows, predicting 286 7.0%
    faster, within its noise; interpolated, 286 would have run about
    7.0 ms, 12% faster.
  - Slowdowns like this, 1.3-2.3 times the median for 10-35 windows, also
    appear in jobs 19048966 and 19207362, including their static runs,
    where growth is off and the manager makes no Slurm calls. Their cause
    is not in the logs.
- **Which efficiency.** Owner: "I am not sure if 84% is acceptable here for
  a software. I saw some papers which claim their dynamic allocation
  algorithm can make it over 98%."
  - The 84% is LAMMPS's strong scaling at the balance count, against 62
    ranks. An allocator that picks that count inherits it; only the
    decomposition changes it (76% in job 19048966).
  - Split at 242 in 62-rank equivalents (25.23 ms at 62, 29.74 at 242):
    - Pair work -2.08 ms (the Genoa cores are faster);
    - waiting for the slowest rank +1.84 ms;
    - halo transfer +2.57 ms;
    - the rest (fixes, neighbor, output) +2.17 ms.

    With no waiting at either count it would be about 90%.
  - Allocation papers' high figures usually measure something else: the
    coupled solvers' balance, the chosen allocation against the best one,
    or weak scaling.
  - In those terms:
    - At the balance (job 19048966, 286) md was busy 94% of the cycle and
      the GPU rank 92%.
    - This job's final cycle (6.85 ms at 374) is within about 1% of the
      GPU's own (6.7 ms busy).
    - End to end, 482 s against about 354 s for a static run at 374 from
      the start is 73%. The 128 s break down as 53 s at 62 ranks before
      the first growth (32 s of it the lazy gate), 48 s in four relaunches
      (3-18 s each), 29 s at 242 below the balance, and 3 s at 190, less
      7 s of start-up.
  - On several nodes a relaunch spends 2-6 s in Python imports and 1-5.5 s
    in read_restart's special-bonds build (4.0, 5.5 and 1.4 s here).
  - The two papers the owner named (read 2026-11-04) report no 98%:
    - **DMR@Jobs** (arXiv 2606.13266 v3) reports node-hours against
      Slurm4DMR, which holds the maximum node count throughout: 74% fewer
      for MPDATA, 25% and 55% for Alya (Table II's 55.15% recomputes as
      54.95%). Its CE_POLICY grows Alya until TALP's communication
      efficiency falls to 70-75%. CE peaks near 93% (Leonardo, 5 nodes)
      in Figs. 3 and 5.
    - **DPP/PSets** (Huber et al., HiPC 2025, preprint on
      martin-schreiber.info) gets its top figure from Fig. 5: 96% system
      utilization. That is the node-time allocated to any job,
      Σt_util/(Σt_util+Σt_idle), for 100-job mixes on 100 Grid5000 nodes,
      crowded queue, all jobs dynamic. EASY backfilling gets 82-85%. Its
      jobs are modelled by Amdahl's law at a static parallel efficiency E
      ~ N(0.75, 0.0049). In-place reconfiguration takes at most 4.0 s
      blocking or 1.75 s non-blocking for up to 1,800 processes, data
      redistribution excluded.
  - Evaluation measures that need no new run (owner: "search more papers
    about dynamic allocation ...", then "yes"):
    - **Relaunch cost.** From segments.jsonl, 82 relaunches in 24 jobs,
      stop to first exchange, mean +- sd: 4.7 +- 0.8 s on 1 node, 11.2
      +- 3.3 on 2, 16.2 +- 4.5 on 3, 19.2 +- 4.5 on 4. On several nodes
      it goes mostly to the script replay with read_restart (3.6-9.4 s
      mean, up to 15 s) and to Python imports (3.7-4.8 s). Writing the
      checkpoint takes at most 0.3 s.
    - **Gap to hindsight.** The reference schedule requests the final
      count at launch, takes the run's longest acquisition and its own
      last relaunch, and then runs at the final segment's mean rate.
      - Run 16: 509 s against 607 s, 1.19x. The gap breaks down as 36 s
        at 62 ranks beyond the acquisition, 25 s on the slower node,
        16 s at 126 ranks, and 23 s in the relaunches beyond one.
      - Job 19268254: 376 s against 482 s, 1.28x.
    - **Static noise floor.** The cadence-5 static runs at 62 ranks
      (same code path, five different 8358 nodes) took 1293-1346 s, sd
      about 1.5%.
    - **One-step prediction error.** On clean example_couette steps
      with the timer split it was 1.4-11.6%, mean 4.5%, over 9 steps.
      The large errors fall on the 7713P class, on the wide case's 9x
      extrapolations, and on 242 -> 374.
    - **Replays** (cluster/e3_replay.py).
      - Run 16 with its own code (7247896c): 93 of 93 consults decide
        as the run did.
      - Closed loop with the current code over 19 E3 jobs:
        - Without the persistence requirement (`--lazy-off`) every job
          finishes sooner, by 2.3-16.3% (median about 6.7%). Where every
          count was measured: 7.5% for 19048966, and 6.5% for run 16 with
          its own code.
        - a/n + b in place of the timer split (`--timers-off`) changes
          the wall time by -1% to +3%.
        - Bursts cost 0-5%.

      The persistence requirement has not paid in any E3 telemetry
      (owner decision).
    - **Manuscript.** Owner: "do as you recommend if that help review
      understand the performance of our software". manuscript/main.tex
      now carries these measures, all checked by audit_tables.py over
      runs 1-20: the run count with Table 5 (runs 15-20), the gap to
      hindsight, Table 2 (relaunch phases), Fig. 5 (prediction accuracy)
      and Table 3 (replay ablations, written by replay_ablations.py).
      manuscript/README.txt lists the changes. 16 -> 19 pages; the owner
      syncs Overleaf.
  - This run in those terms:
    - 41.2 CPU-hours, against 60.0 for holding the final 448 cores for
      the whole 482 s (31% fewer, DMR@Jobs' form).
    - 6.5% fewer CPU-hours than a static run at 374 from the start
      (44.1 CPU-hours, 354 s).
    - The allocated cores ran ranks 84% of the time. The whole-node
      satellites had 12-72 cores beyond the grid count, and the cores
      idle during relaunches.
- **Open (owner).**
  - Re-consult on the windows that arrive during the acquisition (13-17 s
    here, windows 140-153) before the relaunch. Here that would have seen
    8.0 ms again and kept 242, holding the satellite or releasing it.
    Done 2026-11-05 as a lowered saving bound, not a re-consult (Status
    2026-11-05).
  - Host costs from each host's maximum instead of its mean: 1-4% of the
    slowest rank's Pair in this job's replay, within the model's error.
  - Otherwise about 84% at the GPU's pace is what this static
    decomposition leaves: the halo exchange, and the per-rank scatter at
    130-270 atoms per rank. rcb repeated every ps gains 1-3% of Pair in
    the replay (Status 2026-11-03, job 19207362).
- **Results pruned (owner, 4 Nov: "remove previous runs that are not put
  on the manuscript").** The local copies of the cluster runs the
  manuscript does not use were deleted from `cluster/results` (1.57 GB):
  - the E3 job 17460600 (before the pre-flight review);
  - the example_couette_wide jobs 18674423, 18762665, 18769069, 18772556
    and 19021762;
  - E0 17228466, E1 17288394, the Gate A check 17356944 and the sizing
    jobs 17166672 and 17180458;
  - the pre-flight logs, `gatea.tgz` and `palmetto/` (build and check
    logs);
  - the queue surveys of 19 Oct, 20 Oct and 2 Nov.

  Kept: runs 1-20, the E1 runs 17316682 and 17400913 (the mechanism runs
  `manuscript/audit_tables.py` reads) and the three surveys of Table 4.
  The audit still passes with an unchanged report. References to the
  deleted runs elsewhere in this file are history; any copies left on
  the cluster are the only ones. The desktop workflows' results
  (`md_dpd_couette/`, `md_dpd_poiseuille/`, `sph_sph_coupling/`) were
  not touched.

## Status 2026-11-03, job 19207362

**First run of the launch balance (E3 job 19207362, code e9c4f776), whether
rcb would add to it, and the balance narrowed to non-periodic dimensions
(driver, unrun). Owner: "if rcb balancing contributes to efficiency
increasing, i'd like to make the bigger change", then "the result is
here".**

- **Run.** Auto grew 62 -> 190 md ranks at exchange 29,978 and held there:
  1,010 s against 1,368 s static (1.35x). The first satellite (spare cores
  on node0513 and nodegbf3) did not start within 321 s and was cancelled.
  The second (node0493, AMD EPYC 9654, 128 ranks) started after 89 s, too
  late for a further step to pay (286 ranks: 9 s expected gain against
  40 s). Nothing failed.
- **190 ranks.** The balance moved the z cut from 24.5 to 21.4 A (LAMMPS:
  imbalance 1.21 -> 1.09 at the launch). md was busy 9.0 ms per exchange
  against 9.5 in job 19048966, whose 190 ranks ran on other satellites.
- **62 ranks slower.** md was busy 27.0 ms per exchange in the static run
  against 26.2 in job 19048966, and 26.4 against 25.4 in auto's 62-rank
  segment. Both had balanced at or near step 0 (the static run at step 0,
  auto's seg01 at cycle 222). The starting configuration is uneven along x
  (imbalance 1.17 on the 31 x 2 x 1 grid, LAMMPS log), and the x cuts
  fitted to it stayed. At the end of the static run the neighbor pairs'
  maximum over ranks was 1.15 times their mean (Pair time 1.15), against
  1.06 (Pair 1.08) in job 19048966.
- **Replay.** For two earlier static runs' trajectories (e3_18303645, 26
  frames; e3_17936183, 51 frames; one frame per ps), every atom's
  neighbor-list pairs were computed by LAMMPS's half/bin/newton rule
  (global bins of about 6.3 A, upper half stencil, same-bin ghosts by
  coordinate) and summed per rank for each decomposition. This reproduces
  the logs:
  - 1.166 at step 0 on 31 x 2 x 1 (LAMMPS 1.1665);
  - 1.151 over the rest of the run after shifting x at step 0 (the job's
    end-of-run 1.151-1.152);
  - two groups of 69,000 and 52,000 pairs per rank at 286 (job 19048966:
    70,000 and 53,000).

  Mean over the later frames of the per-frame max/mean, at 286 ranks (13 x
  11 x 2):
  - no balance 1.27-1.29;
  - shift with LAMMPS's per-rank weights, x y z or z alone, 1.14-1.16
    (exact per-atom weights 1.12-1.14);
  - rcb fitted at a launch frame 1.14-1.19, rcb on weights averaged over 8
    frames 1.13;
  - rcb repeated every ps 1.10-1.11;
  - rcb on the evaluated frame itself (not reachable) 1.01.

  At 232 (29 x 4 x 2) and 250 (10 x 5 x 5): no balance 1.28-1.32, shift
  (per-rank weights, z) 1.14-1.17, rcb at launch 1.12-1.13, rcb every ps
  1.09. At 62, x shifted at step 0 gives 1.15, at 1 ps or later 1.05-1.07,
  and no balance 1.065.
- **What is left.** Each rank's pair work moves with the atoms by about 3%
  (sd), and every step waits for the momentarily heaviest of 200-300 ranks,
  about 3 sd above the mean. Its autocorrelation is 0.4-0.55 after 1 ps and
  near zero after 5 ps. A per-rank pattern that looks static over 25 ps
  (also about 3%) does not carry into later frames (rcb on averaged weights
  gains nothing), so it is slow motion rather than structure.
- **rcb not built.** At launch it does no better than the shift. Repeated
  every ps it would gain 1-3% of Pair time (about 0.05-0.15 ms per exchange
  at 250-286 ranks), while `comm_style tiled` exchanges halos with more
  partner ranks than the brick and forces a neighbor rebuild per balance.
  Faster repetition is not measurable from frames 1 ps apart.
- **Change** (driver.py `balance_dims`; README, Driver). The shift covers
  only the dimensions the grid splits and the box does not wrap. At 62 (31
  x 2 x 1) there is no balance and no `run 0`; at 190 and 286, z alone. In
  the replay z alone matched x y z at 190 and 286 within 0.5%. LAMMPS's
  weights are per rank; repeating the balance converges to the exact
  weights within 3 passes but gains under 1% on average, so one pass stays.
- **Host speed.** The GPU node's cores were the slowest per atom in both
  jobs:
  - 24.65 us of Pair per atom per exchange against 22.42 on node0493 at
    190 ranks;
  - 24.85 against 20.0-24.1 on the five satellites at 286 in job 19048966.

  At 190 its ranks reached 7.39 ms of Pair per exchange, the satellite's
  6.95, and every step waits for the slowest rank. Owner: "build the
  host-speed while jobs run".
- **Host balance** (driver.py `balance_hosts`, `host_speed_cuts`; manager.py
  `slow_cores`, `balanced_saving`; e3_report.py; README, Driver; unrun).
  - A new satellite has no speed until it runs, so the measurement is the
    launch's first window, which fix mui already writes per host
    (solver_by_host). A host's cost is its ranks' mean Pair time per
    exchange per atom.
  - After the launch's first chunk (one window), when the md ranks span
    two or more hosts whose costs differ beyond 1.96 errors, the driver
    sets the cuts of the periodic dimension that separates the hosts. Each
    slab's width is inversely proportional to the largest cost among the
    hosts its ranks run on. The command is `balance 1.0 x f1 ... f(p-1)`,
    which leaves the z cut of the launch balance in place, and the next
    chunk runs with `pre yes` (setup). The error of a cost comes from the
    spread of its host's ranks (their maximum over the mean, as the
    largest of n normal draws), pooled over the hosts.
  - The manager's hostfile places a host's ranks contiguously, and
    LAMMPS's default map numbers the grid with x slowest, so each host
    holds a block of x slabs; a slab shared by two hosts follows the
    slower one. Only periodic dimensions are cut this way, where a slab's
    work follows its width.
  - The controller drops a launch's first window as the post-restart
    transient, so its regime holds only windows with the new cuts.
    `fix mui`'s `init` (the only part a setup reaches) clears its
    departure stamp, so the setup is not counted as solver time.
  - The status records the outcome (`host_balance`). In a balanced segment
    the manager prices replacing a slow host by the speed it lacks
    (`balanced_saving`), since every rank's Pair time agrees and the old
    saving (the named host's Pair time over the others') would be about
    zero. On job 19048966's 286 ranks, with one satellite (21 ranks)
    made 35% slower, the saving is 1.50 ms per exchange unbalanced and
    0.11 ms balanced.
  - Replay of `host_speed_cuts` on the first windows (ranks placed as the
    hostfiles and the cart map place them): this job's 190 ranks, x slabs
    on the GPU node 4.9% narrower, the slowest ranks' Pair time predicted
    4.9% shorter; job 19048966's 190 (four hosts) 3.0%, its 286 (six
    hosts) 3.6%; one host, nothing.
- **Validation.** In the next E3 job:
  - the 62-rank segments should show no balance in md.log and run near
    25.4 ms per exchange again;
  - segments that split z should log `balance 1.0 shift z ...`;
  - segments over several hosts should log `balance 1.0 x ...` after
    their first window, with a `host_balance` line in the report;
  - their per-host Pair times per exchange should agree within a few
    percent, where the GPU node's ran about 10% above the satellites'.

## Status 2026-11-03

**Per-exchange efficiency of E3 job 19048966, and the md ranks' pair work
balanced at every launch (driver, unrun). Owner: "the coupling only needs
3.75x62=232 ranks instead of 286. The efficiency is important. You can
involke new behavior to incraese efficiency so that we dont need more
cores ... is it necessary to get the time per exchange from static run?"**

- **Efficiency.** Over the same exchanges (26,082-50,000), LAMMPS's loop
  time gives 25.50 ms per exchange for static 62 and 7.26 ms for auto at
  286. That is 3.51x at 4.61x the ranks, 76%. The GPU rank is busy 6.80 ms
  per exchange (solver 5.86, MUI 0.95), which caps the speedup at about
  3.75x at any md count. At full efficiency md would reach that pace at
  62 x 3.75 = 232 ranks.
- **Where it goes.** At 286 (13 x 11 x 2) the Pair time's maximum over
  ranks was 1.31 times its mean, against 1.08 at 62 (31 x 2 x 1). In the
  end-of-run statistics the ranks' atoms (178 on average) had one spread,
  but their neighbor pairs fell into two groups of about 70,000 and 53,000
  per rank. With `newton on`, LAMMPS's half stencil keeps the neighbors
  above, so the lower z layer stores every pair across the cut. z is
  non-periodic, so the upper layer has no cut above it to make up the
  difference.
  - Without the imbalance, md at 286 would take about 5.5 ms per
    exchange: Pair's mean of 4.19 ms plus the rest. That equals the 62-rank
    time scaled by 62/286 (5.52 ms).
  - The other losses cancel against Pair's gain from smaller sub-domains
    (-0.39 ms): the halo exchange (+0.27), the remaining fixes and output
    (+0.27) and fix mui (+0.10).
- **No static 286.** The auto run's 286 segment already is a fixed-count
  run on fixed hosts, over 23,900 exchanges. At 62, auto's segment and the
  static run agreed within 0.4% over the same exchanges. Equal times at 286
  would confirm the measurement. They would not show whether fewer ranks
  could reach the GPU's pace.
- **Change** (driver.py `balance_ranks`; README, Driver).
  - Before the first run of each launch, a peer of several ranks runs
    `run 0`, which builds the neighbor lists the balance weighs.
  - It then runs `balance 1.0 shift xyz 20 1.0 weight neigh 1.0`, which
    moves the cuts until every slab of ranks holds the same number of
    neighbor pairs.
  - It is skipped with KOKKOS, for a first run with `pre no`, and when the
    script issues `balance`, `fix balance` or `comm_style` itself.
  - The static run goes through the driver too, so it is balanced as well.
- **Expected.** This is an estimate from the histogram, not yet measured.
  - The z part of the imbalance goes. The ranks' own spread stays (the
    largest rank of the heavier group held 1.12 times its group's mean).
  - md at 286 would run about 0.6-0.7 ms per exchange faster.
  - Growth would stop near 250-260 ranks instead of 286, at the same GPU-bound
    time per exchange. The candidates the pool offers decide the exact count.
  - Removing the remaining spread needs per-rank balancing (`rcb` with
    `comm_style tiled`), repeated as the atoms move. This is not done, and
    a mid-segment rebalance must not look like drift to the controller.
- **Validation.** The next E3 job. md.log prints LAMMPS's imbalance factor
  before and after each balance.

## Status 2026-11-02

**Wide-case jobs of 2026-10-30, auto only on V100 (e3_18772556) and auto
against static on A100 (e3_18769069). Owner: "the results are not
consistent with scaling law ... maybe you can run static 468 ranks". md's
own work follows its rank count; the exchange falls short because of the
handoff through the one GPU rank. The owner then chose to have only md
rank 0 exchange with the GPU peer in mean mode ("yes implement option 1").**

- Runs: A100 62 -> 574 -> 638 md ranks, 1,622 s against 11,802 s static
  at 62 (7.28x); V100 28 -> 418 -> 468, 639 s. Both held after the small
  held-slot step "within the noise".
- Per exchange, start -> end (window medians): A100 (10.3x the ranks) Pair
  on the slowest rank 110.5 -> 10.5 ms (10.6x), md's whole step 116.3 ->
  11.5 ms (10.1x), the exchange 116.9 -> 13.8 ms (8.5x); V100 (16.7x) Pair
  16.5x, step 15.9x, exchange 297.4 -> 19.7 ms (15.1x). At 638 md ranks md
  waits 1.75 ms and the GPU rank 3.76 ms per exchange. The A100's 7.28x
  also carries auto's 1,414 exchanges at 62 ranks and 35 s of relaunches.
- Cause: in mean mode every md rank committed a timestamp to the GPU rank
  and received the GPU's sample, although only md rank 0 sends data. The
  GPU rank's receive work inside the barrier (`recv_ms`) fits
  0.6 us x n + 3.5 ns x n^2 within about 10% from 126 to 638 md ranks
  (0.07 ms at 62, 1.82 ms at 638), because MUI's `uniface::barrier`
  rescans every peer after each message it receives.
- A static run at 468 would add nothing: auto's last segment is a fresh
  launch at that count (about 19,200 exchanges), and A100 static and auto
  agreed at 62 ranks (116.9 against 115.6 ms).
- Change (`mscouple/src/fix_mui.{h,cpp}`, mean mode only): ranks other than
  0 announce `announce_send_disable` and `announce_recv_disable` at their
  first exchange, receive the peer's first commit in one barrier, and make
  no MUI call after that. Rank 0 commits, waits in the barrier, fetches the
  peer's sample and stop request and broadcasts them (one `MPI_Bcast` of
  eight doubles); every rank then applies the uniform shift as before. The
  bundled MUI wires the two announcements crosswise ("sendingDisable" stops
  the receiver's sends to the rank, "receivingDisable" its barrier's wait
  for it), so both are announced. No message is left unreceived; the
  argument is in `FixMUI::finish_opt_out`. Atom mode is unchanged, and a
  mean-mode application may face either mode.
- Telemetry: the barrier time of ranks other than 0 is now their wait for
  rank 0's broadcast, so active service (cycle less barrier) keeps its
  meaning; rank 0's fetch of the sample counts as MUI work.
  `peers_committed` reads 1 against a mean-mode peer, except in the window
  holding a process's first exchange; `recv_ms` and `bytes_sent` shrink
  with the messages. `mscouple/doc/fix_mui.rst` says so.
- Expected, not measured: the GPU rank's receive work near its 62-rank
  value at any md count, and its commit one message pair instead of one per
  md rank; roughly 7-13% shorter exchange at 638 md ranks, and a cost that
  stops growing with md ranks.
- On hold: a same-side leave-one-out misfit for multi-node growth (proposed
  after these jobs). The controller has no term for this handoff and
  overrated the last growth (574 -> 638 predicted 6.0%, about 4% measured).
- Checked: `lammps/build` rebuilt with no warning from the fix; the fix
  compiled alone with `nvcc_wrapper` (CUDA 13.4, `lammps/build_kk`'s
  flags), since `lammps/build_kk_ada89` is no longer on the desktop. No
  desktop or cluster run and no unit test (owner rule). The controller is
  unchanged, so `cluster/e3_replay.py` replays are unaffected.
- Next (owner): commit and push; on the cluster `git pull --ff-only`,
  `sbatch cluster/job_build.slurm` (both targets), then a wide-case E3 job.

**First run of the change: E3 job 18977385 (2026-11-02, 510500b0, the
owner's commit of the above), `example_couette` at 50,000 exchanges, auto
and static at 62, inputs identical to job 16's but for the fix's name. The
handshake works and the GPU rank's MUI cost no longer grows with md ranks;
the wall-time ratio fell to 1.86x because the satellites started slowly.**

- Health: both runs rc 0, no hang at a first exchange, no dangerous build.
  After each launch's first window the GPU rank's commit reaches one md
  rank (`peers_committed` 1, the md count in the first window) and sends
  270 bytes per exchange instead of 270 per md rank; md sends 270 instead
  of 270 plus 33 per other rank.
- Against job 16 at 62 / 126 / about 240 md ranks (window medians): the GPU
  rank's receive work inside the barrier 0.058 / 0.131 / 0.316 ->
  0.015 / 0.013 / 0.011 ms; its MUI work 2.60 / 2.57 / 2.79 ->
  2.52 / 2.38 / 2.36 ms; its active service at the end 8.59 -> 8.15 ms;
  md's wait at the end 1.06 -> 0.50 ms; the cycle at the final count
  9.06 ms (242) -> 8.63 ms (238), 4.7% shorter, with md (8.1 ms) and the
  GPU (8.15 ms) now at the balance. The broadcast adds 0.02 ms to md's
  barrier on one node and 0.04-0.07 ms on two, under 0.5% of the cycle.
  Job 15 agrees with job 16.
- Physics: the static runs' final velocity profiles match job 16's within
  the scatter (DPD 0.632 against 0.637 at z = 15.0, 0.413 against 0.414 at
  z = 14.0).
- Path: 62 -> 126 onto node0611 (EPYC 7543, the only whole idle node in
  the pool), whose comm excess was caught and replaced by node0445 (EPYC
  9654, blame confirmed: 14.3 against 17.7 ms), then 238 inside that node,
  held at the balance (241). Auto 705 s against static 1,309 s, 1.86x (job
  16: 607 against 1,293 s, 2.13x). The two satellites started 131 s and
  165 s after sbatch, against 10-15 s in jobs 15 and 16, so the final count
  came at exchange 18,005 instead of 9,024; the change itself is worth
  about 14 s here (0.43 ms over about 32,000 exchanges).
- At about 240 md ranks the old receive cost was 0.3 ms; the wide case,
  where it was 1.82 ms at 638 md ranks, is the test of the gain.

**The wide case on the change: E3 job 19021762 (2026-11-02, 510500b0),
`example_couette_wide` at 100,000 exchanges, auto only; the static run at
62 is job 18769069's (same inputs, 11,802 s). The run grew 62 -> 574 -> 957
md ranks, past the old run's 638, and finished in 1,190 s against that run's
1,622 s (27% shorter), about 9.9x against the static run at 62. The GPU
rank's receive work stays flat, and the final cycle is the GPU's.**

- Health: rc 0, no dangerous build, no error line. The handshake held on
  13 nodes: after each launch's first window the GPU rank's commit reaches
  one md rank and sends 270 bytes per exchange.
- Against job 18769069 (window medians, old at 574 / 638 -> new at 574 /
  957): the GPU rank's receive work inside the barrier 1.52 / 1.82 ->
  0.021 / 0.025 ms; its MUI work 3.56 / 3.77 -> 2.55 / 2.51 ms; its active
  service 10.19 / 9.93 -> 8.82 / 8.73 ms; md's wait 1.01 / 1.75 ->
  0.16 / 0.81 ms. At 574 the cycle is 13.01 ms against 14.43 (10% shorter;
  the old 574 segment held 10 windows). At 62 nothing changed: 116.71 ms
  against 115.59 (auto) and 116.86 (static); the broadcast adds 0.024 ms to
  md's barrier.
- Final count: 957 md ranks at 8.92 ms per exchange against 638 at
  13.76 ms (35% shorter). md is active 8.1 ms (the fit, 7,068/n + 0.64 ms,
  gives 8.0) and the GPU rank 8.73 ms (solver 6.22, MUI work 2.50), so md
  waits 0.81 ms and the GPU 0.18 ms. At 574 the GPU's 8.8 ms put the
  balance at 902 and capped the step at 957, the first candidate above it;
  in the old run the GPU's 10.2 ms put it at 795. Measured at 957, the
  balance is 880, and the run held there.
- Predictions: 62 -> 574 predicted 18.0 ms, measured 13.0; 574 -> 957
  predicted 9.7 ms (lower bound on the saving 24.0%), measured 8.9. The old
  run's 574 -> 638 was predicted 13.4 and measured 13.8, and its step to 828
  was refused within the noise (lower bound -5.9 ms). This run did not meet
  the hold that candidate A (on hold) was proposed for.
- Path: the pool held no whole idle node, so both satellites took spare
  cores of partly used nodes. The first took 512 slots on five EPYC 9654
  nodes and started 76 s after sbatch. The second took 383 slots on four
  Xeon 8358 and three EPYC 9654 nodes and started after 50 s. Per-host solver
  means of 6.8-7.7 ms show no slow host and no blame. Wall: 210 s at 62
  (start-up, null relaunch, 1,424 exchanges), 191 s at 574 (12,490
  exchanges), 789 s at 957 (86,086 exchanges). The step to 957 came at
  exchange 13,914, once the lazy rule had seen 957's would-be saving cover
  its transition (32.8 of 35.4 s). CPU-hours: 246.5, against the old auto
  run's 257.4.
- A static run at 957 from the start takes about 990-1,010 s: 100,000
  exchanges at the GPU's 8.72 ms or the measured 8.92 ms, plus the 116 s job
  18769069's static run spent outside its steady cycles. Auto ran about 18%
  longer without being told the count. Such a run needs 15 nodes from the
  start: the A100 node and 14 x 64 CPUs.
- Physics: the DPD final profile matches job 18769069's auto and static
  runs within the scatter (0.451 against 0.445 / 0.447 at z = 15.04; 0.207
  against 0.206 / 0.205 at z = 14.00).
- Queue survey `queue_20261102_123515`, planned from this job: k = 1 (202
  min) and k = 15 (heterogeneous, 25 min), submitted 12:37-12:38. Both were
  pending at the first read (12:40). `queue_report.py` compares time to
  solution only for an E3 directory that holds both runs. For this one it
  lists the waits, and the sums are by hand: auto = wait(1) + 1,190 s;
  static at 62 = wait(1) + 11,802 s; static on 15 nodes = wait(15) + about
  990 s.

**After job 19021762: the GPU rank's 2.5 ms of coupling work and the stop
at the balance. Owner: "Implement A, and then B if A doesnt decrease 2.5 ms.
Do change 1 and check by replay first." Uncommitted and unrun.**

- The 2.5 ms: the GPU rank's MUI work at 957 md ranks (8.73 ms active: solver
  6.22, MUI work 2.50). The same 2.36-2.57 ms in `example_couette`, whose DPD
  system is the same 117,208 atoms. MUI's own share is about 0.03 ms. The
  rest is `fix mui`'s host code on the GPU rank's one core. `in.dpd` couples
  every step (cadence 1), and each exchange made three passes over all
  local atoms, each with a virtual region match per atom: the push-region
  sum, then the receive-region sum and the shift. The monitor does not split
  push from fetch, so this is read from the code and these numbers, not
  measured.
- A (`mscouple/src/fix_mui.{h,cpp}`, mean mode): one pass finds both
  regions' atoms and sums. An atom outside a region's bounding box skips the
  match: the box is used where LAMMPS computes one (`bboxflag`: interior,
  not dynamic, not of variable shape) and the region has no open face, since
  `match()` accepts every point for an open region. The pass records the
  receive region's atoms and their velocity sums. After the barrier the
  shift goes to that list, with the same 4-double `MPI_Allreduce` as before.
  Nothing moves the atoms or changes their velocities between push and
  apply, and the additions keep their order, so the results are the same
  to the bit. Expected, unmeasured: 2.5 -> about 0.3-0.5 ms, the GPU 8.73 ->
  about 6.7 ms, the balance about 880 -> 1,170 md ranks. `fix_mui.rst`
  says that the push timer now holds the receive scan.
- B (a `fix mui/kk` doing the sums and the shift on the device) waits for
  the next wide job: only if the GPU rank's `mui_work_ms` stays near 2.5 ms.
  It would also remove the host copies the fix forces each exchange (x, v,
  mask to the host, v back: about 11 MB with ghosts, roughly 0.5-1 ms,
  unmeasured, inside the 6.22 ms solver time).
- Change 1 (`mscouple/controller.py`, `mscouple/manager.py`): growth stops at
  the balance count itself. Above the slots held the candidates step in
  whole nodes, so job 19021762's cap at a balance of 902 was 957, the first
  node's candidate above it (893 fell 9 short). The manager now also passes
  every grid-good count (`grid_counts`, `grid.candidates` without the node
  bands; a new consult keyword), and the controller adds the first of them
  at or above the balance to the pool (`_balance_count`). The cap then stops
  the growth there. It is skipped while the candidates admit no change (the
  null relaunch), beyond the trust region unless a pool count lies beyond it
  too, and for banned or unreachable counts.
  - The manager's candidate snap lets that pick through. A spare-core
    satellite asks for just those slots; whole idle nodes still come whole,
    and their extra slots stay held.
  - For the lazy gate's range of counts seen, the balance count stands for
    the count the pool would have stopped at without it. Otherwise each small
    rise of the balance estimate would make it a newly admitted count, which
    credits every exchange since the launch. The first replay of job 18772556
    grew six windows early that way.
- Exact replays, the final code (with the review's two controller fixes
  below) against 510500b0 replayed the same way:
  - job 19021762: one consult differs, seg02 window 151. The run grew 574 ->
    957 there; the new code's pick is 902 and it holds one consult longer.
    Its lazy regret, 31.8 s, has not yet covered the transition (32.9 s):
    902 saves a little less per exchange than 957 (23.2% against 24.8%),
    so the same transition takes longer to repay.
  - job 16 (18324031): at the same consult as the run, 126 -> 238 instead
    of 242 (238 is the first grid-good count at or above a balance of 225).
  - job 18772556 (V100): at the same consult as the run (window 249),
    468 -> 860, the balance count, instead of 888.
  - 18977385, 18769069, 18303645: decide as before. 18204268 and 18165333
    differ from their runs by the same consults on both codes (older code).
- Closed loops, the corrected replay tool (below), new / 510500b0, default
  and `--no-bursts`:
  - 19021762: 910 in 1,294.8 s / 957 in 1,291.3 s; 902 in 1,283.5 s / 957
    in 1,278.3 s. That is 0.3-0.4% more wall time with 47-55 fewer md ranks
    for the last 79,000 exchanges, about 10 CPU-hours.
  - 18324031: 238 in 571.2 s / 242 in 570.4 s; 553.8 / 553.7 s, a tie. An
    earlier figure here (553.8 against 570.4 s) compared a calmed
    modelled count with a measured one replayed with its bursts (seg04
    windows 67-74, 16.7 s); the tool now treats both alike.
  - 18769069: 825 in 1,597.4 s / 828 in 1,596.6 s (both modelled).
  - 18772556 and 18977385: unchanged.
  - So the stop at the balance count keeps the wall time and trims ranks;
    it does not shorten the run, since past the balance the GPU sets the
    pace.
- Replay model corrected (`cluster/e3_replay.py`, closed loop): a count the
  run never ran is the last segment's windows scaled by md(n). Below the
  template's count it used to add all of the CPU peer's extra service to
  the cycle, although at 957 md waited 0.81 ms per exchange for the GPU
  against the GPU's 0.18 ms. The extra service now first takes md's wait
  beyond the GPU's, and only the rest lengthens the cycle; a CPU-bound
  template has no such wait and replays as before. Before the correction
  the 910 path read 1,324.2 s, about 30 s from that term (0.39 ms x 78,500
  exchanges).
- Checked: `lammps/build` rebuilt, with no warning from the fix's own lines.
  `fix_mui.cpp` compiled alone with `nvcc_wrapper` (CUDA 13.4,
  `lammps/build_kk`'s flags). `py_compile` of the changed Python. Four
  `test_manager.py` tests were adapted to the new keyword (the fake
  controller takes `grid_counts`, the P1.1 comparisons name their three
  keys, the older-controller log line lists `grid_counts`). They were not
  run, and no unit test or run was (owner rule).
- Next (owner): commit and push; on the cluster `git pull --ff-only` and
  `sbatch cluster/job_build.slurm` (the fix changed, so both targets), then a
  wide-case E3 job. That job reads A from the GPU rank's `mui_work_ms`
  (2.5 ms before) and change 1 from where growth stops, with the balance
  moved by A.

**Review before the next E3 job (2026-11-02, after commit 6e9c78eb). The
owner chose `example_couette` for the next job ("much easier to finish
because it uses less nodes") and submitted the build (19044333). An
adversarial review read the change since 510500b0 through five lenses (the
fix, the controller, the manager, the replay tool and tests, the job), and
each finding went to a verifier told to refute it: 8 findings, all upheld,
none high. Fixed: three in the Python, uncommitted.**

- Partial grant (found before the review, upheld by it). After a partial
  satellite grant the manager consults again with only the counts the
  granted slots place, and accepts only n < choice <= granted. The balance
  count could lie above those, so the run would hand the granted slots back
  and hold, where before it grew onto them. The balance count now stays
  within the largest count the manager offers, which also covers the null
  relaunch (offered n). No partial grant has occurred in 18 E3 jobs.
- Pricing (three findings, one defect). The manager maps a node count for
  each candidate it passes, from the pool's plan, but not for the balance
  count. The controller then priced its transition on node_slots bands:
  - 18 nodes against the plan's 7 in job 18772556. That made the hold at 468
    a pricing artefact.
  - 12 against 13 in job 19021762, which made the step there come 8 windows
    early.
  - 4 against 3 in job 16.

  A count the mapping leaves out now takes the node count of the smallest
  mapped count at or above it: the plan for at least its slots, the step it
  shortens. The exact replays above are with this fix.
- Replay tool (two findings, both low; nothing in a run).
  - The closed loop built a modelled count from calmed windows but replayed
    a measured count with its bursts. That favoured a code ending on a
    modelled count (the job-16 figure corrected above). The template now
    keeps its bursts as a measured count does, calmed under `--no-bursts`.
    A segment's launch overhead is taken from its recorded windows, so
    `--no-bursts` no longer moves its bursts into the overhead.
  - Above the template the cycle could fall below the accelerator's own
    receive work, which before 510500b0 sat in its barrier (1.8 ms at 638).
    That work now stays. The closed loop of 18769069 reads 1,597.4 s (7.39x)
    instead of 1,541.4 s.
- Open, the owner's call (a C++ change, so a rebuild):
  - The bounding-box shortcut trusts the extent of every region with
    `bboxflag`.
  - For a union or intersect with an open sub-region, or with a sub-region
    redefined between runs, the extent does not contain what `match()`
    accepts. Atoms would be dropped, unlike 510500b0.
  - Curved regions' extents bound them only up to rounding (1-ulp points
    past a sphere's extent).
  - Every workflow's fix mui regions are plain blocks (INF-INF z slabs),
    where the result is identical, so no run so far or planned is affected.
  - The fix: use the box for blocks only (`RegBlock`, which RegBlockKokkos
    derives from).
- Provenance (upheld, low). Nothing ties an E3 job to the build of its
  commit. `lib_provenance` records source md5s and HEAD, not the libraries.
  An E3 job that starts while the build runs would measure the old fix for
  some or all segments, and its record would claim the new one. So: submit
  with `--dependency=afterok:<build>`; read `build-<B>.out` for fix_mui.cpp
  compiled in both trees; check that every segment's "GPU MUI" is below
  e3_18977385's 2.4-2.5 ms. Do not pull while an E3 job runs: each
  segment's driver loads mscouple again.
- The job (`example_couette`, auto and static at 62, 50,000 exchanges):
  - A runs on both peers: block slabs, group all, mean mode. Of the DPD
    rank's 117,208 atoms, about 6,700 still reach `match()`.
  - Expected: GPU MUI 2.4-2.5 -> about 0.2-0.5 ms, and the GPU's active
    service about 2 ms less at each md count (8.15 at 238 before). The
    static run stays MD-bound: its cycle (25.9 ms) and wall (about 1,300 s)
    are unchanged, and only its DPD barrier grows.
  - Change 1 may not fire. With the GPU near 6.0-6.5 ms the balance lies
    near 320-360 md ranks (the timer model on e3_18977385's numbers). The
    grid-good counts there are 322, 338 and 374, and the whole-node
    candidate is 374. So the stop moves only if the balance lands at or
    below 338.
  - The first step may become 62 -> 190, since the trust region reaches
    farther with a faster GPU.
  - The wide case remains the clear test of change 1.
- Queue survey: the E3 job and its satellites compete with the pending
  probes (the one-node probe for an A100 node, the 14-node part for CPU
  nodes). The survey's own rule is to run with no E3 job pending, so its
  waits may run longer than a single job's. Keep it, or cancel and redo it
  later: the owner's call.

**First run of fix A and change 1: E3 job 19048966 (2026-11-02, d433750b),
`example_couette` at 50,000 exchanges, auto and static at 62, inputs as
e3_18977385's. Auto grew 62 -> 190 -> 286 md ranks and held at the balance
(286-289): 588.7 s against 1,346.2 s static, 2.29x (job 16 2.13x,
e3_18977385 1.86x). Fix A took 1.4-1.5 ms off the GPU rank's MUI work,
which settled near 1.0 ms rather than 0.2-0.5 ms. Change 1 fired and changed
no decision. Read by a workflow of four lenses (timing, controller, wall,
health and physics), each checked by a verifier that recomputed the claims
from the raw files: 103 claims, 76 confirmed, 24 corrected, 1 refuted.
Two measurement biases present in every E3 job came to light (below).**

- Health: both runs rc 0, no error line, md 51,000 and dpd 117,208 atoms in
  every loop, dangerous builds 0 where printed (seg00-02 stop at a boundary
  and print no summary), no warning type new against e3_18977385. Each run
  made 50,000 exchanges with no gap or overlap at the three boundaries, and
  Temp and TotEng are identical across each restart. The handshake held:
  after each launch's first window the GPU rank commits to one md rank,
  270 B per exchange, and its receive work is 0.015 / 0.012 / 0.010 ms at
  62 / 190 / 286.
- Provenance: GPU MUI work lies in 0.94-1.22 ms in all 3,075 windows of the
  job, each launch's first window included, and at or above 2.32 ms in all
  9,236 windows of e3_18977385 and jobs 15 and 16. So the GPU build carried
  fix A from the first launch. For the md build the evidence is indirect:
  md's fastest-rank MUI work at 62 fell from 0.041-0.045 to 0.034-0.035 ms.
  The job had no `--dependency` on build 19044333, and its files hold no
  build record.
- Fix A, window medians, e3_18977385 -> this job: GPU MUI 2.515 / 2.483 /
  2.369 / 2.355 -> 1.025 / 1.014 / 0.978 / 0.950 ms (62 auto, 62 static,
  126 -> 190, 238 -> 286). The GPU's in-loop solver (LAMMPS loop time less
  barrier and MUI) is unchanged, 6.06 / 5.65 / 5.62 ms, so A changed
  nothing else. The remaining 1.0 ms is the one pass, about 7 ns per atom
  over 117,208 atoms. That is what one old `match()` pass cost, and what
  LAMMPS's own `set_group` passes cost on this node: the bounding box saves
  the call, not the traversal. A's saving equals the two passes it removed.
  GPU active service fell 1.35-1.38 ms at the high counts (8.15 at 238 ->
  6.80 at 286), not the expected 2 ms.
- The GPU rank's step now (from the timers and the code; no Kokkos
  profile): the DPD kernel about 1.25 ms, which shows in the Comm timer's
  fence; fix mui 0.95 ms; other fixes 4.26 ms. That last part is mostly
  data movement. In.dpd's six `group slabN dynamic ... every 10` are host
  fixes with ALL_MASK masks, so `ModifyKokkos::post_force` syncs everything
  to the host and marks it modified there on every step, although the
  groups regroup only every tenth step (about 5 ms each time, which md waits
  for near the balance). B (`fix mui/kk`) would remove the pass and fix
  mui's own round trip of v, not these copies: a ceiling of roughly
  1.5-2 ms, unmeasured. The owner's rule was B only if A did not decrease
  the 2.5 ms; A took it to 1.0 ms.
- Decisions. The exact replay with the run's code covers 152 consults: 147
  identical, 5 the same decision with other prices, 0 different.
  - Null relaunch at 62.
  - 62 -> 190 at seg01 window 50 (cycle 2,072). The trust region's reach
    (200.5) set the step, not the balance (243), as expected before the
    job. Predicted 9.47 ms, measured 9.84 (+3.9%).
  - 190 -> 286 at seg02 window 84 (cycle 16,751). Predicted 7.84 ms,
    measured 7.43 (-5.3%).
  - The verified savings, 61.1% and 24.5%, exceed their lower bounds of
    57.4% and 19.2%. The run held at 286 to the end, with md active 6.84
    and the GPU 6.80 ms.
- Change 1 fired at 6 of the 7 stationary consults at 286. The balance
  (286-289) put 322 into the pool: a grid-good count, not a node candidate.
  The growth was capped there, where 510500b0 would have picked 338. No
  decision changed: 322's expected gain fell from 6.6 to 1.9 s and never
  covered the 15.2-16.8 s required. The balance landed near 289, not
  320-360, because the GPU stayed near 6.8 ms.
  - The pricing fix changed no decision either. It priced 322 on 338's plan
    (two spare-core hosts, 8 nodes, 11.02 s), where 322's 36 extra slots
    would fit one, so it was likely one node too high.
  - The five replay differences are this price. The pool's plan is not
    logged, so the replay maps 7 nodes (9.65 s); the run itself charged
    9.65 s at its last consult.
- Wall, 588.7 s:
  - 559.0 s of exchanges: 7,847 at 62 (201.9 s), 18,235 at 190 (179.3 s),
    23,918 at 286 (177.8 s).
  - 6.1 s of start-up, 23.2 s in three transitions (3.27 null, 11.80 onto 4
    nodes, 8.27 onto 6), 0.4 s of teardown. read_restart's special-bond
    setup took 4.5 s of the 11.80; it repeats per processor grid across
    jobs (4.3-6.4 s at 190, 0.6-1.7 s at 286).
  - The two acquisitions (spare cores; the pool held no whole idle node)
    took 146.4 and 89.4 s, while the run went on at the old count. That
    cost about 114 s. With job 16's 15 s starts the run would have taken
    478-483 s (2.78-2.82x, by hand and by a patched closed loop).
- The lazy gate cost about 43 s, 7% of the wall (closed loop 593.9 s
  against 549.3 s with `--lazy-off`), and bought nothing: both moves were
  verified faster.
  - It waited on prices 2.7x and 2.1x the transitions then measured: the
    unmeasured-path bound, 32.27 s, against 11.80; and 11.80 x 6/4 =
    17.70 s against 8.27.
  - Each wait (38.5 s, 78.4 s) was shorter than the acquisition that
    followed it. A satellite requested when the move first qualified would
    have arrived after the gate passed. So the delay came from requesting
    slots only once the gate passed.
- Satellite start times: in all 22 E3 jobs with satellites, starts fall at
  1-20 s or at 46-279 s after sbatch.
  - The long ones are phase-locked to the base job's own start at k x
    187-200 s (k = 2-9). Consecutive long starts are 192.0 +- 3.1 s apart,
    while the submits behind them were 208 +- 50 s apart.
  - That period is Slurm's backfill pass: `bf_interval` 180 s plus its own
    run time. The short starts fit the main scheduler (`defer_batch`,
    `batch_sched_delay` 20).
  - So a satellite left to backfill (higher-priority jobs pending in work1)
    waits for the next pass: up to about 192 s, about 96 s on average.
  - Neither slurmctld's log nor sdiag confirms it, and the scheduler
    parameters were captured only on 11-02.
- The static run (1,346 s against 1,293-1,310 s in jobs 15 and 16 and
  e3_18977385) is not slower MD. Its LAMMPS loop time is the same as
  before: md 1,264.1 s against 1,263.2 s in e3_18977385. The excess is the
  pause between run chunks, about 78 s against 41 s (31 against 13-16 ms
  per chunk). The pause was 1.5-2x the earlier jobs' in every segment of
  both runs, with the same driver code. The cause is not in the files:
  this job ran in the afternoon, the earlier ones at night, and the
  driver's per-chunk JSON and manifest I/O goes to /project.
- Bias 1, the static baseline's chunking. A static run keeps the
  20-exchange window of a first segment for its whole run: `INITIAL_WINDOW`
  is re-derived only at a relaunch. Auto's later segments take about 1 s
  (37, 106 and 128 exchanges here). The pause is paid per chunk, so the
  static run pays it 2-6x as often per exchange: 2.6-3.2% of its wall in
  the earlier jobs, 5.8% here.
  - With auto's chunking the ratio here is about 2.21-2.22x, and job 16's
    2.13x (the paper's) about 2.10x.
  - A plain mpirun static run has no chunks; against it the estimates are
    about 2.15x here and 2.07x for job 16 (loop time plus start-up;
    unmeasured).
  - The paper's "25.7 ms over its 50,000 exchanges but 25.3 ms over those
    of the automatic 62-rank segment" is real drift (md Pair +0.65 ms, 330
    -> 344 neighbours per atom in every static run). Static's 25.3 against
    auto's 25.1 over the same exchanges is this chunking.
- Bias 2, the pause counted as solver time. `FixMUI::init()` clears the
  departure stamp ("the pause between run commands is setup, not solver
  time"). But the driver runs every chunk after the first as `run N pre no
  post no`, which skips `lmp->init()` (run.cpp:168-171). So each window's
  first exchange carries the pause, in solver time, the cycle and active
  service.
  - At 62 the GPU reads 7.94 ms (37-exchange windows) and 8.77 ms (static,
    20) against 7.09 and 7.14 in the loop.
  - Its fall with md count, 7.94 -> 6.95 -> 6.80, is about 55% this pause
    spread over longer windows and about 35% less host work per step.
  - The controller holds the GPU flat, so at 62 it read the balance as 243
    (285 with the GPU it later measured). No decision changed here: the
    trust region set the first step.
- At the balance the run waits about 0.5 ms per exchange on each side
  (cycle 7.37, md 6.84, GPU 6.80 ms). That is mostly md waiting on the
  GPU's tenth-step regroups and on the GPU's longer pause between chunks,
  not MUI: the GPU's receive work is 0.010 ms, and the broadcast adds about
  0.02 ms to md ranks other than 0.
- Physics. The static run's final DPD profile is central in the scatter of
  the six earlier runs (pooled chi-square 12.8-17.7 against 3.7-24.2). The
  auto run's is at the edge (20.1-34.8): its near-wall bins are the lowest
  of the eight at step 50,000 but inside the range at 46,000-47,000. The
  near-wall flow is still developing in every run, and the earlier auto runs
  scatter more than the static ones, as each relaunch redraws the
  thermostat's random forces. MD profiles and thermo agree. Fix A is
  equivalent by construction: the pass records exactly the atoms and sums
  that the shift used.
- CPU-hours: auto 29.1 (10.5 on the base node, 18.6 on satellites), static
  23.9, 1.22x for 2.29x. The satellites' slots were 98% used (job 16: 71%,
  with a whole 192-core node).
- The queue: the job waited 1 h 35 min for its A100 node. Survey
  `queue_20261102_123515` has not been read since 12:40.
- Open, the owner's call:
  - Bias 1 (the static baseline): derive a static run's window too, or add
    a plain mpirun static arm to E3. The paper's ratio depends on it.
  - Bias 2: clear the departure stamp at each chunk's setup and report the
    pause apart (C++, so a rebuild).
  - The lazy gate: request the satellite when a move first qualifies, or
    price unmeasured transitions from measured ones.
  - Log the planned node count of each candidate, so that the exact replay
    reproduces prices.
  - The bounding box for blocks only (open since the review).
  - The wide case remains the test of change 1 at scale. With A its GPU
    should fall from 8.73 to about 7.3 ms, and its balance rise from about
    880 to about 1,060 md ranks (md(n) = 7,068/n + 0.64 ms).

## Status 2026-10-30

**Build job 18708275 (on nodeieng) failed at the GPU build's last step:
`lmp` did not link ("libcuda.so.1, needed by liblammps.so.0, not found",
with `cuStreamGetCtx`, `cuCtxPushCurrent_v2` and `cuCtxGetDevice`
undefined). A wide-case E3 job submitted with `afterok` on it cannot start
(`DependencyNeverSatisfied`).**

- Kokkos 4.6.2 calls the CUDA driver API (`CudaInternal::initialize`), so
  liblammps.so needs libcuda.so.1, which the NVIDIA driver installs and the
  CUDA toolkit does not. CMake links liblammps.so against the toolkit's
  stub (`lib64/stubs/libcuda.so`, soname libcuda.so.1), and the `lmp` link
  then finds the library only on a node with a driver.
- Palmetto 2's CPU nodes have none. In the E3 coupling logs Open MPI 5
  could not load its CUDA component ("libcuda.so.1: cannot open shared
  object file") on every rank of 21 satellite hosts (node0422-0532,
  node0611, node0612, nodegbf2), and on none of the 18 A100 hosts of the
  base jobs (node0275-0414). The build job has asked for no GPU since
  2026-10-15; the builds before this one linked because they ran on GPU
  nodes.
- `remake_cluster.sh` now links the GPU build's `lmp` against the stub
  under its soname on every node: a `libcuda.so.1` link to the stub in
  `<build>/cuda_stub` and `CMAKE_EXE_LINKER_FLAGS_RELEASE=-Wl,-rpath-link,`
  that directory. The flag serves the link only, so at run time the GPU
  node's driver library loads. On the desktop, a link through
  `nvcc_wrapper` against a library linked to a stub reproduced the
  cluster's error without the flag and linked with it. Against the CUDA
  stub, the flag took precedence over the installed driver at link time,
  and the loader still took the driver's library. Not yet built on the
  cluster.
- Next (owner): commit and push; on the cluster `git pull --ff-only`,
  `sbatch cluster/job_build.slurm` (job B; only `lmp` should relink), then
  `scontrol update JobId=<E3> Dependency=afterok:<B>`.

**Owner, later the same day: "we dont slow_node_classes. the algorithm
should have the dynamic allocation of cpus. it could release slow node and
request more nodes again." The record of slow node classes kept between
runs (Status 2026-10-26) is removed; a blame lasts for its run.**

- Removed: `SlurmPool.remember`, `forget`, `clean_first` and
  `is_remembered`, the record file's helpers (`cluster_name`,
  `site_record_path`, `read_site_record`, `write_site_record`), the plan's
  last-resort ordering and the acquisition's `remembered_slow` field,
  `Manager.clear_remembered` with its `slow_classes_cleared` event, and the
  `remembered` field of the `comm_excess` and `replacement_check` events.
  A run neither reads nor writes `~/.cache/mscouple/slow_node_classes.json`;
  the cluster's copy (the 7713P class, recorded by job 16) can be deleted.
  `cluster/e3_report.py` still prints those fields from the retained jobs
  15 and 16.
- Unchanged, within a run: a growth that misses its predicted cycle with
  the rest of the cycle or the pair work risen blames hosts it added (by
  their ranks' own Pair or Comm times, else the class the segment before
  did not run), acquires their slots elsewhere while the run goes on, and
  relaunches the same count without them, releasing their satellite. The
  blamed class is passed over for the rest of the run; a refuted blame
  returns it.
- Consequence for `example_couette_wide`: its first growth no longer
  passes over the 7713P class, and the slow-host check cannot fire on a
  step of about 11x (Status 2026-10-29), so a slow node that acquisition
  takes stays for the run. Open decision (2), a per-host test after every
  growth that added satellites, would let any growth release a slow node
  and ask for others (done the same day, below).
- Checked: `py_compile` of `elastic.py` and `manager.py`; no code calls
  the removed functions, and no unit test used them (none edited, none
  run: owner rule). `cluster/e3_replay.py` drives the controller from the
  manager logs and imports neither the manager nor the pool, so its
  replays are unchanged. The paper's 4.4 no longer says a confirmed class
  is recorded for later runs; run 16 is unaffected, since the class it
  recorded was the one the run itself had blamed and passed over.

**Owner, then: "yes go ahead" to open decision (2). Every growth now
checks the hosts it added by their ranks' Pair time per atom, and a slow
node leaves its satellite alone.**

- Rule (`manager.slow_cores`, `Manager.slow_core_finding`,
  `Controller._slow_core_excess`): every consult, the manager passes the
  controller (`slow_hosts`) the hosts the segment's launch added whose
  ranks take at least `PAIR_WORK_RISE` (7%) longer per atom for the pair
  interactions than those of every host held before (the Pair test of
  `slow_hosts` alone; a host that ran no rank is left out), with the cycle
  their replacement saves: the named hosts' longest mean Pair time per
  cycle less the longest of the other hosts', its error from the
  window-to-window scatter (`pair_ms_se`, new in `HostSolverSum`). At the
  verification of the growth that added them, when the cycle shows no comm
  excess, the controller weighs that saving with the gate a comm excess
  uses (lower bound positive, expected gain over the exchanges left above
  the transition plus the saving the acquisition defers) and decides
  `replace` ("slow cores: ..."); the manager's blame then names the same
  hosts. The Comm test stays with a comm excess: after a growth that met
  its prediction, the faster hosts' ranks wait for the slower ones in their
  own Comm time and would be named.
- Node-level release (`SlurmPool.can_release`, `release_hosts`,
  `batch_host`; `Manager.finish_replacement`, `abandon_replacement`): one
  blamed satellite that holds other hosts gives up the blamed ones alone,
  `scontrol update JobId=<job> NodeList=<hosts kept>` at the boundary, so
  only their slots are acquired anew; its batch host must stay (written
  into the start file from `SLURMD_NODENAME`, else its first node). Slurm
  runs the batch script on the allocation's first node, the lowest-numbered,
  so a slow node that is its satellite's first node still takes the whole
  satellite with it, as before (node0422 beside EPYC 9654 nodes such as
  node0449 would). A
  refused shrink gives the replacement up: its new slots go back, the
  blamed hosts stay, the measurement stands (event `replacement_abandoned`),
  and satellites go whole from then on. Slurm lets a job's owner shrink a
  running job; whether Palmetto 2 allows it is not known. The resize
  scripts scontrol writes into the working directory are removed.
- Evidence for the 7% bar, from the per-host timers of every segment of
  jobs 15 and 16: clean hosts within 3% of the base node's Pair time per
  atom (23.3-24.7 ms per 1,000 atoms), the EPYC 9654 nodes 6-8% below it,
  the EPYC 7713P node 34% above.
- Checked: `py_compile`; exact replays of all 17 E3 jobs
  (`cluster/e3_replay.py`, which now passes the same finding, from the
  windows' per-host timers) identical to the code before (3d67a594). With
  `_comm_excess` switched off in a scratch replay of jobs 15 and 16, the
  new rule names node0422 at the same consult and decides the replacement
  (predicted saving 3.31 and 3.23 ms; the replacements saved about 3.6 and
  3.0 ms), every later decision as the run. Scratch calls covered the
  shrink (the scontrol command, the hosts kept, the slots, the resize
  scripts removed), a refused shrink, the given-up replacement and a whole
  release. No unit test edited or run (owner rule); the start-file test
  still holds, since the new field is written only when Slurm sets
  `SLURMD_NODENAME`. Not run on the cluster: the first wide E3 job is the
  first test of both, and of a shrink on Palmetto 2.

## Status 2026-10-29

**Owner: "the cpu allocation is not very close to scaling law and the
parallel efficiency is too low. we need to come out a case that uses many
cpus with high efficiency"; the enlarged case and the static sweeps of
2026-10-28 are not needed. Answer, from the timers of E3's fifteenth,
sixteenth and thirteenth jobs and E1 (17316682), no new run: the coupling
cadence sets md's efficiency at the balance, and the md atom count sets how
many CPUs that is. `example_couette_wide/` is set up for E3, unrun; an
adversarial review (six lenses, a skeptic per finding, 21 findings
confirmed and 2 refuted) corrected the predictions below.**

| md ranks (grid) | atoms per rank | MD steps per exchange | Pair share of md solver time | Pair max/avg |
|---|---|---|---|---|
| 32 (E1, 4x4x2) | 1,594 | 10 | 80% | 1.18 |
| 62 (31x2x1) | 823 | 5 | 81% | 1.09 |
| 126 (7x6x3) | 405 | 5 | 68% | 1.23 |
| 242 (11x11x2) | 211 | 5 | 62% | 1.29 |
| 506 (job 13, 23x11x2, with node0422) | 101 | 10 | 37% | 1.93 |

- Pair costs about 5 us per atom-step (4.9 at 823 atoms per rank, 5.1 at
  1,594, 4.6 at 211, where the faster EPYC 9654 ranks pull the mean down).
  The rest of md's time is mostly Comm, which holds the wait for the
  slowest rank's Pair: Pair max/avg is 1.09 without a z split and
  1.18-1.48 with one, rising as atoms per rank fall. The 506 row includes
  the EPYC 7713P node0422 (Pair per atom about 35% slower, blamed in that
  segment and not replaced); job 14's 506-rank segment without it gives
  1.48.
- The balance is where md's time per exchange meets the GPU's, 8.6 ms (5.8
  ms DPD on the A100 and 2.8 ms of MUI work on its host core, the latter
  rising from 2.6 to 3.1 ms between 62 and 506 md ranks). Fitted to runs 15
  and 16 at 62-242 ranks (within -2% to +6%), md's busy time per exchange is
  about nevery x (atoms per rank x 5.5 us + 0.5 ms), so at nevery 5 the
  balance lies near 230 atoms per rank for any system size (run 16: 211 at
  242), where Pair takes about 62%. The enlarged case (204,000 atoms at
  nevery 5) would have balanced near 900 ranks at the same load.
- At nevery 1 (with the MUI callback, 0.1-0.3 ms, now charged every step)
  the balance lies near 1,450-1,600 atoms per rank, where Pair takes about
  85-90% on one CPU type. Many CPUs at high efficiency therefore need about
  1,500 md atoms per CPU; example_couette's 51,000 atoms give about 35.

`example_couette_wide/`: `in.md` and `in.dpd` beside a link to
example_couette's data file, the scripts otherwise as written:
- `replicate 5 5 1` after `read_data`: 1,275,000 atoms, 850,000 bonds and
  425,000 angles in 502.8 x 502.8 x 51 A, the DPD box's whole 500 x 500 A
  width (the MD patch was 100 x 100 A). Every image flag in the data file is
  0 and its longest bond 1.41 A, so each molecule is copied whole. Mean mode
  exchanges one value at a fixed point, so the DPD side and the coupling
  regions are unchanged.
- `nevery 1` in `in.md` and `step 0.1/${tratio}` in `in.dpd`: a 0.1 fs
  shared period on both sides (fix_mui checks it every cycle), the DPD
  still one step per exchange. Both run lines are 10,000 exchanges (`run
  10000`), as `e3.sh`'s scaling expects.
- `processors * * 1` before `read_data`: full-height columns, the same wall
  and fluid layers on every rank. The driver re-issues it unchanged at
  every count (Pz = 1 fits any count); `grid.py` keeps the pinned factor,
  and the candidates above 62 are one per 64-slot band (126, 190, 253, ...,
  638, 702, 765, 828, 893). Without the pin LAMMPS would split z at 380,
  510 and most counts from 638 on (765: 17x15x3, ghost/owned 6.50 instead
  of 4.70).

Predicted, not measured:
- md about 110-125 ms per exchange at 62 ranks; the static run at 100,000
  exchanges (10 ps) about 3.1-3.5 h. The balance near 800-875 md ranks.
- The first growth is one acquisition to about 62 x C/G, the controller's
  zero-floor reach: about 640-830 md ranks (the GPU's time read at 62 ranks,
  where it idles most of each cycle, is 9.5-10 ms), likely one satellite job
  of three or four 192-core EPYC 9654 nodes. There md is still slightly
  slower than the GPU, Pair takes about 80% (the base node's Xeon 8358
  ranks are 6-9% slower per atom than the satellites' and set each step),
  and the step is about 10-12x shorter than at 62 (step efficiency about
  0.9).
- After it, before the owner's decision below, the controller picked the
  fastest predicted count within its trust region, not the balance: with
  the imbalance scatter calibrated, the region's edge, twice the count held,
  which over about 95,000 remaining exchanges it would likely have taken:
  about 1,280-1,340 md ranks, about 1,000 atoms per rank, step efficiency
  about 0.6. Runs 15 and 16 held at 242 only because the step to 442, the
  edge, did not repay its 25 s over about 40,000 exchanges. Since the
  decision growth stops at the balance (below).
- The auto run takes about 20-25 min in every branch if its satellites
  start promptly, about 8-10x against the static run.
- The first growth's satellites ask for the job's time left, about 305-310
  min, with a floor (`--time-min`) of the run's time left at 62 ranks, about
  3-3.5 h (E3's earlier runs asked 11-44 min); such a floor fits a backfill
  window less easily. About 230,000 CPU-minutes for the first acquisition;
  under the stop at the balance a second, made only when the first holds
  exactly its pick, asks for one or two more nodes (64-256 slots), about
  20,000-70,000 more.
- The slow-host check cannot fire on a step of about 11x: it compares the
  time outside Pair and the pair work with the segment before, and at 62
  ranks the time outside Pair (about 4 ms per step) exceeds the whole
  non-Pair part after the step. A slow host taken in the first acquisition
  stays for the run (the EPYC 7713P class is remembered and avoided; since
  2026-10-30 nothing is remembered, and the per-host check after every
  growth names such a host by its Pair time per atom: Status 2026-10-30).

Decided (owner, later 2026-10-29: "growth should stop at the balance";
item (1) of the questions put to the owner). A growth goes no farther than
the first candidate at or above the balance count of the model anchored on
the current count (the timer split's; (C - b) n / (G - b) for the a/n + b
family), and none is made once the CPU peer is the faster (balance at or
below the count running), inside the slots held as beyond them; releases,
reverts and a probe's return are not capped. Implemented in
`Controller._balance_cap` (record key `balance_cap`; a hold at the balance
reads "the balance point B ranks lies at or below the N running, so growth
stops there"), uncommitted:
- The first growth is not cut: the timer split's balance lies at or beyond
  the zero-floor reach the trust region takes, C(m) = R + W n/m + M
  (n/m)^(2/3) >= C n/m, so the cap binds only on later steps.
- An adversarial review (three lenses, a skeptic per finding) found a
  defect in the first version: with the balance at or below the count
  running and no candidate between them, the cap fell on the next count
  above it, one step past the balance (balance equal to n always). Fixed:
  a balance at or below n caps at n.
- Replayed on all 17 E3 jobs (cluster/e3_replay.py, exact and closed,
  HEAD against the working tree): every exact consult decides as before
  (the same consults differ from the runs, for older-code reasons); the
  holds of runs 15 and 16 at 242 now give the balance (214-226) as their
  reason instead of the gain gate on 442. The closed loops keep every path
  and wall time except job 13's, which takes 506 -> 946 earlier (718.7
  against 725.6 s): a count the cap newly admits is credited with the
  exchanges since the count launched, as one the trust region newly admits.
- Emulated through `consult` on synthetic wide-case telemetry (290 runs):
  the first growth to 638-765; with four 192-core nodes held (830) the run
  moves to 828 and stays (step efficiency 0.89-0.94); with exactly the pick
  held a lazy-gated second step after 17,000-43,000 exchanges ends at
  828-1,020 md ranks (1,250-1,540 atoms per rank, md 4-10% faster than the
  GPU, step efficiency 0.84-0.88) where the old rule ended at 1,276-1,530
  (0.55-0.64), in the same wall time (-0.9% to +1.4%); with a transition
  20 s dearer, 3 of 12 runs stay at the first count, md 13-15% slower than
  the GPU (as under the old rule).
- Six unit tests encoded growth past the balance and were adapted
  minimally (test_controller.py: the 63/126 trust-region test, the head-room
  test, the excess-refutes-the-scatter test, two tie tests and the
  lazy-waived test); their new assertions were mirrored on synthetic calls
  of the fixed code, and the tests were not run (owner rule).
- A rollover or flat fit (telemetry without the LAMMPS timers) computes no
  balance, so no cap; every E3 rollover fit had its minimum above G (no
  balance exists there), and production telemetry carries the timers.
- The Gate B simulator's monotone rows were judged against use-all; where
  use-all lies past the balance the rule now gives up that head room by
  design (a2: 0.62% predicted at 506); the simulator was not re-run.
- The paper describes the stop since the same day (owner): the abstract,
  the introduction, 4.3 (n_b), 4.4, Algorithm 1 and 6.4 (replayed under it,
  run 16 makes the same moves and never weighs 442). Later that day the
  owner asked for a precise, concise paper led by the software and the
  visualized performance; it was condensed from 20 to 16 pages, reviewed,
  and the table audit passes (manuscript/README.txt, History).

Open, for the owner: (2) a per-host slow-host test after every growth that
added satellites (done 2026-10-30, Status 2026-10-30); (3) a floor for the
satellites' time from the pick's predicted time rather than the time left
at the count held.

E3 settings (cluster/README.md, section 8): commit and push
`example_couette_wide/` and the cluster/ changes; on the cluster pull and
rebuild both targets (the 2026-10-28 rename has no alias), then
`sbatch --dependency=afterok:<B> --time=05:15:00
--export=ALL,E3_INPUTS=example_couette_wide,E3_EXCHANGES=100000,E3_BOUND_MS=150
cluster/job_e3.slurm`. The time covers the auto run and the static run's
bound (4 h 20 min). The pre-flight runs with `SBATCH_TIMELIMIT=05:15:00`;
its printed hints are example_couette's, and section 8 adds a hand test of
the first growth's shape. `e3_report.py` names the inputs directory in its
first line; the copy-back also leaves out restart files (about 221 MB per
md.restart).

Removed: `cluster/sweep.sh`, `job_sweep.slurm`, `job_sweep_v100.slurm`,
`sweep_report.py` and cluster/README.md's section 9. The owner deleted
`example_couette_large/` (commit 7add12eb); its notes in `e3.sh`,
`job_e3.slurm` and cluster/README.md now describe the wide case. Also
corrected in cluster/README.md: the baseline's 21 min (it said 43, the
cadence-10 figure) and the line on `main`.

## Status 2026-10-28

**Owner's question: 3.9x the md ranks gave 2.13x in wall time, against a
reference LAMMPS-MUI study (`reference/`, same 51,000-atom water MD,
DPD of 5,693 particles on one CPU rank, MD on 8-256 ranks) that "cut wall
time half with 2 times cpu ranks". Answer, from both data sets
(scaling-vs-reference workflow, three skeptic verifications): our md
scales like the reference's; the reference halves only from 8 to 32 ranks;
at our counts neither halves.**

| Doubling | Reference wall | Our md busy | Our coupled step |
|---|---|---|---|
| 8 -> 16 -> 32 | 1.94x, 1.94x | not run (32 -> 62 within one node: 2.00x across jobs E1 17316682 and E3, 1.73-1.84x within E1) | |
| 64 -> 128 vs 62 -> 126 | 1.83x | 1.74x (Comm rose: 31x2x1 -> 7x6x3, two nodes) | 1.73x |
| 128 -> 256 vs 126 -> 242 | 0.91x (slower; its CPU DPD rank's MUI work grew with md ranks and passed md at 256) | 1.74-1.82x | 1.62-1.73x |

- Per md step at matched counts the two md codes take about the same
  time (5.09 vs 5.41 ms at 62/64, 2.93 vs 2.96 at 126/128, ours lower at
  242/256); on like-for-like timers (Pair+Neigh+Comm) the 4x speed-up is
  3.23-3.30 against the reference's 3.25. Over the matched 4x of ranks
  the reference's wall time fell 1.67x; run 16's 2.13x includes its ramp
  and relaunches.
- A constant GPU time does not matter while md is the slower peer (every
  cadence-10 run, up to 286 clean and 506 with slow hosts, and cadence 5
  at 62 and 126), and sets the step from the balance on: cadence 5 moved
  the balance to about 208-236 ranks, and run 16's 242 sat just past it
  (GPU slower in 95% of windows, 43 s of md waiting).
- Run 16 decomposed: 3.90x ranks -> 3.21x md busy (the loss booked in
  LAMMPS Comm; grid change and node crossing, not ghost volume, are the
  candidates) -> 2.83x step (GPU at 242) -> 2.79x for a static run at 242
  from the start -> 2.13x wall (89 s at lower counts, 39 s relaunches,
  start-up and a 16 s transient).
- Paper: one sentence in 6.2 states the bound (no md count makes the step
  shorter than the GPU's 8.6 ms; at most about 2.9x from 62; the run
  reached 2.77). Still 20 pages, audit passed.
- `example_couette_large/` (new, unrun; dropped and deleted 2026-10-29,
  Status 2026-10-29): `replicate 2 2 1` in in.md
  (204,000 atoms), in.dpd unchanged; predicted balance about 900 md ranks,
  baseline about 80 minutes, step ceiling about 11x. `e3.sh` takes
  `E3_BOUND_MS` (default 75; 120 for this case) and the job needs
  `--time=03:45:00` (cluster/README.md, E3).
- Owner (later 2026-10-28): the reference paper is the owner's own
  unpublished trial (manual allocation; optimum about 128-140 md ranks); the
  manuscript is to show md's scaling law with a static sweep, on one node
  (8-62 md ranks) and across nodes as the reference did. Prepared, unrun
  (dropped and deleted 2026-10-29, Status 2026-10-29): `cluster/sweep.sh`, `job_sweep.slurm`, `sweep_report.py` (cluster/README.md,
  section 9): one static mscouple run per count of example_couette at 2,000
  exchanges on one A100 node (8, 16, 32, 62), and at 5,000 on four A100 nodes
  of one type (62, 126, 190, 242; one A100 plus CPU-only nodes would need a
  heterogeneous job, which mscouple's allocation does not read), mpirun over
  a hostfile that keeps the manager's core free. The report uses the
  paper's definitions; replayed on runs 15 and 16's static runs it gives
  their audited values (25.66 ms step, 25.62 md busy, 9.64 GPU at 62).
  LAMMPS's grids at 8, 16 and 32 split z in two (2x2x2, 2x4x2, 4x4x2), as
  E1's 32 did; the report prints atoms max/avg per count.
- Owner (later 2026-10-28): four A100 nodes are not to be had; the
  multi-node sweep moves to the 40-core V100 nodes (`job_sweep_v100.slurm`;
  dropped with the sweep 2026-10-29),
  the whole series on one CPU type: 2, 4, 8, 16, 32 md ranks on one node at
  2,000 exchanges, then 32, 64, 128 on four at 5,000 (grids 2x1x1 to 8x4x4,
  no slab). Needs the Volta build (`job_build.slurm` with
  `KOKKOS_ARCH=VOLTA70`) and one `chip_type_` for both jobs; the A100 node
  keeps 8-62. The per-count bound is now 75 + 6000/n ms per exchange (the
  old 2000/n was about 1.1x the expected time at 2 ranks), and the report
  prints each directory's GPU and CPU and notes mixed hardware. The V100
  series is other hardware than run 16's node: md's busy time is the scaling
  law there, its GPU time is not run 16's.
- Owner (later 2026-10-28): `fix mui/multiscale` is now `fix mui` (class
  `FixMUI`; `mscouple/src/fix_mui.{h,cpp}`, `mscouple/doc/fix_mui.rst` and
  their links in `lammps/src` and `lammps/doc/src`). Every input, test fake
  and document here uses the new name. There is no alias: a build made
  before the rename stops at the inputs' fix line (unrecognized fix style
  'mui') until it is rebuilt, and `cluster/check_build.sh` fails on it. Logs
  of earlier runs keep the old name; the MUI field tags keep their `mui_ms`
  prefix.

## Status 2026-10-27

**The third queue sample (sized for job 16): the one-node probe waited
3 h 50 min, the four-node probe 6 h 08 min, 2 h 18 min longer and on
another A100 node; queue-inclusive, job 16 finished 1.57x sooner than the
static four-node job at its final count (predicted) and 1.05x sooner than
the one-node static job.** In samples 1 and 2 the four-node probe started
on the one-node probe's A100 node 2.4-2.6 min after it; this time the GPU
node was not what held the four-node job. `queue_survey.sh` on
`cluster/results/e3_18324031` from the login node at 13:12 on 2026-10-27,
with no mscouple job queued (`cluster/results/queue_20261027_131226/`;
sacct read 23:06). The probes asked what job 16's model gives (1483/n +
1.97 ms, GPU 8.59 ms), 32 and 18 min, where samples 1 and 2 asked 53-57
and 25-26 min:

| Probe | md ranks | Limit | Submitted | Started | Wait | Nodes |
|---|---|---|---|---|---|---|
| 18376222, one node | 62 | 32 min | 13:14:26 | 17:04:12 | 3:49:46 | node0370 (work1) |
| 18376242, four nodes, heterogeneous | 254 | 18 min | 13:15:26 | 19:23:37 | 6:08:11 | node0292 + nodegbf3, nodelm[07-08] (work1+interact) |

| Run | Wait | Run | Time to solution | CPU-hours |
|---|---|---|---|---|
| auto, job 16 (measured) | 3:49:46 | 607 s | 3:59:53 | 42.4 |
| static, one node, 62 (measured) | 3:49:46 | 1,293 s | 4:11:19 | 23.0 |
| static, four nodes, 242 (predicted at job 16's final step, 9.06 ms) | 6:08:11 | 463 s | 6:15:54 | 32.9 |

`queue_report.py` predicts the static four-node job at 254 ranks from the
model (8.6 ms, 440 s, 6:15:31); the paper and the audit run it at 242, the
count auto found, at its measured step. Job 16's own wait was 43 min.
- **Paper (owner's choice, 2026-10-27).** All three samples in Table 2
  instead of replacing the two old ones with this one: the text gives
  1.04-1.21x against one node and 1.00-1.57x against four nodes, keeps the
  time-limit caveat for samples 1 and 2, and the limitations say the
  samples disagree on the four-node wait. `manuscript/audit_tables.py`
  SURVEYS holds all three; audit passed, 20 pages.

**E3's sixteenth job, the first run of the replacement verdict on the whole
segment and of the growth's wait for the scheduler's minute (7247896c):
62 -> 126 -> (replacement) 126 -> 242, then held at the balance point to
the end; 607 s against 1,293 s static at 62, 2.13x (25.66 / 9.06 = 2.83x
at the final rate). Every rule acted as designed: the per-host Pair time
named the EPYC 7713P node alone, the replacement waited out the
scheduler's minute, its check confirmed the blame at the replacement's
first stationary consult (14.24 against 17.87 ms, gain 3.62 +- 0.37 ms),
and the growth to 242 waited 28 s for the minute instead of retrying. The
owner's condition (a clean rerun) is met: it is the paper's featured
run.**
- **Job (18324031, commit 7247896c, clean tree; waited 43 min).**
  node0399 (Xeon 8358, one A100 80GB PCIe); results in
  `cluster/results/e3_18324031/`. Both runs rc 0, no failed or retried
  segment, atom counts unchanged, no dangerous builds where printed (seg04,
  static), 50,000 exchanges on both peers. **Auto 607 s against 1,293 s
  static at 62 (25.7 ms): 2.13x** (42.4 against 23.0 CPU-hours). Pool: 56
  whole idle nodes, 179 spare-core nodes; the cross-run record was empty
  at the start (job 15's refutation had emptied it). 75% of the wall time
  at the final rate, 6.4% in four transitions (38.6 s). A static run at
  242 from the start: about 463 s predicted, on four nodes.

  | seg | md | hosts | cycle ms | Pair (max) | Comm | outcome |
  |---|---|---|---|---|---|---|
  | 00 | 62 | node0399 | 26.4 | 20.0 (22.6) | 4.0 | null relaunch at exchange 242 |
  | 01 | 62 | node0399 | 25.1 | 20.2 (22.0) | 3.4 | 62 -> 126 decided at exchange 2,218 (window 52) after the lazy wait from window 11 (25.5 of the 25.9 s transition at window 51); expected gain 558 s against 194 s required (168 s of it the saving the 360 s acquisition bound defers); balance pick 197, the step 126 (trust region); whole idle node0422 (EPYC 7713P, 64) started 13.2 s after sbatch |
  | 02 | 126 | + node0422 64 | 18.2 | 11.3 (15.6) | 5.0 | predicted 13.33 ms, measured 17.87 at the check (window 9, exchange 3,541): rest 4.78 -> 6.66 ms (10.5% of the cycle), pair work +11.4%; Pair per 1,000 atoms node0399 23.5, node0422 31.6 ms (+35%): node0422 named alone (`attribution: pair`), its class blamed and remembered; the replacement waited 22 s for the scheduler's minute, node0427 (Xeon 8358) started 14.2 s after sbatch |
  | 03 | 126 | node0422 -> node0427 64 | 14.3 | 9.6 (11.8) | 3.5 | Pair per host 9.74 (base) and 9.44 ms: clean; replacement check at window 9 (exchange 6,222): 14.24 against 17.87 ms, gain 3.62 +- 0.37 ms -> blame stands (no burst this time); the same consult decided 126 -> 242 (expected gain 236 s against 19 s required); the acquisition waited 28 s for the minute, whole idle node0452 (EPYC 9654, 192) started 10.1 s after sbatch |
  | 04 | 242 | + node0452 116 | 9.06 | 4.9 (6.3) | 2.4 | predicted 8.86 ms (2.3% optimistic); MD busy 7.99 ms against the GPU's 8.59: the GPU sets the pace; held to the end (442 predicted 15-18 s of gain against 25-26 s required, less as the run ends) |

- **What it shows.** The three behaviours the owner wants a user to see,
  in one run without a defect: growth into whole idle nodes that started
  in 10-14 s; a slower node named by its own ranks' Pair time, released at
  the next boundary for a clean one, and the blame confirmed against it;
  and growth stopping at the balance point, the CPU application no longer
  the slower one. Timer-split prediction errors: 62 -> 126 +34% onto the
  slow node (+6.8% against its clean replacement), 126 -> 242 +2.3%.
- **Same path as job 15.** node0422 again for the first step (the first
  64-slot whole idle node; job 15's refutation had emptied the record that
  would have passed it over), node0427 again as its replacement, and a
  whole EPYC 9654 node for 242. The record kept the 7713P class to the end
  of this run (no `forget`), so the cluster's
  `~/.cache/mscouple/slow_node_classes.json` should now hold it, and a next
  job takes that class only when nothing else fills a request (the record
  was removed on 2026-10-30: Status 2026-10-30).
- **Replay.** Exact replay with the run's code: 93 consults, 76 as run, 17
  the same with other numbers (at 242 the replay prices the 442 candidate's
  transition beyond the slots held at 31.2 s against the run's 24.9 s),
  none otherwise.
- **Paper (owner 2026-10-27).** Job 16 replaces run 13 as the featured
  run; the paper now describes the code it ran (the timer split, the
  per-host blame, the cross-run record, the verdict on the whole segment).
  Queue context: the owner chose to reuse the two queue samples of
  2026-10-21/22 with a caveat, since their probes asked for 53-57 min (one
  node) and 25-26 min (four nodes), sized for the earlier cadence, where
  this workload's static arms would ask about 32 and 18 min. Later that day a third
  sample sized for this run joined them (third queue sample, above).

**E3's fifteenth job, the first run of the slow-host rules (e7770fe2) and of
the new cadence (MD every 5 steps, 7156bc37): 62 -> 126 -> (replacement)
126 -> 242, then held at the balance point to the end; 597 s against 1,301
s static at 62, 2.18x (ceiling about 2.9x). The per-host Pair time named
the EPYC 7713P node alone and its replacement ran clean, but the
replacement check, taken during a 20 s burst, read the replacement as no
faster and refuted the blame, which also dropped the class from the
cross-run record.**
- **Job (18303645, commit 7156bc37, clean tree; waited 2 h 37 min).**
  node0370 (Xeon 8358, one A100 80GB PCIe); results in
  `cluster/results/e3_18303645/`. Both runs rc 0, no failed or retried
  segment, atom counts unchanged, no dangerous builds where printed (seg04,
  static), 50,000 exchanges on both peers (MD 250,000 steps, DPD 50,000 at
  the halved step). **Auto 597 s against 1,301 s static at 62 (25.7 ms):
  2.18x** (41.2 against 23.1 CPU-hours). Pool: 58 whole idle nodes, 203
  spare-core nodes. 75% of the wall time at the final rate, 6.4% in four
  transitions (38 s). A static run at 242 from the start: about 469 s
  predicted, on four nodes.

  | seg | md | hosts | cycle ms | Pair (max) | Comm | outcome |
  |---|---|---|---|---|---|---|
  | 00 | 62 | node0370 | 26.1 | 20.1 (22.7) | 4.0 | null relaunch at exchange 220 |
  | 01 | 62 | node0370 | 24.9 | 20.3 (21.8) | 3.1 | 62 -> 126 decided at exchange 2,238 after the lazy wait from 566 (26.1 s against 25.9 s); whole idle node0422 (EPYC 7713P, 64) started 14.2 s after sbatch |
  | 02 | 126 | + node0422 64 | 18.3 | 11.3 (15.8) | 5.1 | predicted 13.35 ms, measured 17.99 at the check: excess at window 9 (rest 4.14 -> 6.82 ms, 14.9% of the cycle; pair work +11.4%); Pair per 1,000 atoms node0370 23.7, node0422 31.6 ms (+34%): node0422 named alone (`attribution: pair`), its class blamed and remembered; replacement waited 23 s for the scheduler's minute, node0427 (Xeon 8358) started 15.2 s after sbatch |
  | 03 | 126 | node0422 -> node0427 64 | 15.0 | 9.7 (13.8) | 4.2 | Pair per host equal (9.45 against 9.78 ms on the base node): clean; windows 5-14 burst to 21-40 ms (Comm and Modify on both hosts, Pair unchanged; the DPD peer waiting for MD up to 31 ms); the replacement check at window 9: 21.41 ms against 17.99 (gain -3.4 +- 5.1 ms) -> blame refuted, node0422 and the 7713P class returned to the pool and forgotten; 126 -> 242 decided at 7,579 after the acquisition spacing (18 consults found the pool within its minute); whole idle node0449 (EPYC 9654, 192) started 12.2 s after sbatch |
  | 04 | 242 | + node0449 116 | 9.0 | 4.9 (6.4) | 2.4 | predicted 8.8 ms (2% optimistic); MD busy 8.0 ms against the GPU's 8.6: the GPU sets the pace; held to the end (442 predicted 1.8 s of gain against 24 s) |

- **What it shows.** The three behaviours the owner wants a user to see in
  one run: growth into whole idle nodes that started in 12-15 s; a slower
  node identified by its own ranks' timers (the first such attribution;
  the class rule would have blamed the same node here, the only one added)
  and released at the next boundary for a clean one; and growth stopping
  at the balance point, the CPU application no longer the slower one. The
  timer split predicted the step onto the balance within 2%; onto the
  slow node it missed by 35% (13.35 against 17.99), onto its clean
  replacement by 12% (15.0).
- **The refutation.** The replacement ran 15.0 ms over its 48 windows,
  17% faster than the blamed 18.0 ms, but the check came at the segment's
  first stationary consult, window 9, inside a burst of about 20 s that
  raised Comm and Modify on both hosts while Pair stayed flat (cause not
  identified; it began 5 windows after the launch). The rule (owner,
  2026-10-23) refutes a blame unless the replacement is significantly
  faster, so an inconclusive comparison (-3.4 +- 5.1 ms) refuted it.
  Consequences: node0422 and its class returned to the pool (not taken
  again: the 242 step took node0449), and `forget` emptied the cross-run
  record (`~/.cache/mscouple/slow_node_classes.json` on the cluster is
  `{"clusters": {}}`), so the next job starts without the 7713P class.
- **Smaller defect.** A growth decided within a minute of the last
  acquisition found the pool refusing (`Pool.acquire` returns 0 inside its
  minute): 18 consults logged `grow: ... gained 0 slots` and the step waited
  the 21 s until the minute passed. The replacement waits out that minute
  (`spacing_left`); a growth does not.
- **Replay.** Exact replay with the run's code: 111 consults, 81 as run, 30
  the same with other numbers, none otherwise.
- **Owner decision 2026-10-27 ("do as you recommend"): (1) and (2), then
  one more E3 run, featured in the paper if clean (implemented the same
  day, uncommitted, not yet run).**
  - *Replacement verdict on the whole segment* (`controller._replacement_check`,
    `_replacement_due_check`, `_replacement_verdict`). The blame stands as
    soon as the replacement is significantly faster than the blamed segment
    (unchanged). Otherwise the comparison stays pending
    (`replacement_due`, carried in every controller record so a reload
    restores it) and is made again at each later consult of the
    replacement segment over its current regime, without holding the
    consult's decision; once that segment ends (its drained windows, or its
    monitor files after a reload) or its windows fill the statistics span,
    the point estimate decides: faster, the blame stands; not, refuted. A
    refutation returns a slower node to the pool and ends blaming for the
    run, so it rests on the whole segment; a first version that also
    refuted at once on a significantly slower replacement still refuted
    job 15 at window 14 (21.8 +- 2.0 ms inside the burst) and was dropped.
    The manager needs no change: it settles whichever consult carries the
    verdict.
  - *Growth waits out the scheduler's minute* (`Manager.secure_slots`), as
    the replacement does: one log line (`grow: the acquisition for N md
    ranks waits S s ...`), the stop condition ends the wait without a grow
    record.
  - *Replays.* Exact replays of all 16 job directories with the committed
    code (7156bc37) and the new code: identical decisions everywhere (the
    verdict changes records, not counts). Verdicts: job 15 pending at
    seg03 window 9, confirmed at window 31 (14.68 ms against 17.99, gain
    3.31 +- 0.38 ms, 12 windows of the regime after the burst), the
    consult that also decided 126 -> 242, so node0422 stays blacklisted and
    the 7713P class stays in the cross-run record; job 11 confirmed at its
    first check as before; job 8's replacement (no faster than the hosts
    it replaced) pending to the end of its final segment instead of
    refuted, with the same decisions. The spacing wait was exercised with
    the test suite's fake Slurm in the scratchpad (waited the 25 s left,
    then acquired; a stop returns without acquiring). Unit tests not run.
  - *Next.* Commit and push, `git pull` on the cluster (no rebuild: Python
    only), `sbatch cluster/job_e3.slurm`. The cross-run record on the
    cluster is empty (job 15's refutation emptied it), so the next job
    learns the slow classes again.

## Status 2026-10-26

**E3's fourteenth job, the first run of the timer split (7bb7386c, on top
of the replacement-spacing fix 9a8dec23): 62 -> 286 -> 506; at 506 the host
check blamed the EPYC 7713P node and two clean node classes with it, the
replacement drew the two EPYC 7543 nodes, and the run reverted to 286 and
held there to the end; 825 s against 2,558 s static at 62, 3.10x, the
second-fastest E3 run (job 13: 3.55x). The split predicted the first step
within 2% (job 13's prior: 29.5%). All three 506-rank segments E3 has
measured ran on a slower node.**
- **Job (18204268, commit 7bb7386c, clean tree; waited 19 s).** node0399
  (Xeon 8358, one A100 80GB PCIe); results in `cluster/results/e3_18204268/`.
  Both runs rc 0, no failed or retried segment, atom counts unchanged, no
  dangerous builds where LAMMPS printed them (seg00, seg05, static), DPD on
  `pair dpd/kk` with a `kokkos_device` list. **Auto 825 s against 2,558 s
  static at 62 (51.0 ms): 3.10x** (71.6 against 45.5 CPU-hours, +57%).
  Pool: seven whole idle nodes (node0443 Genoa 9654, node0423 Xeon 8360Y,
  node0422 EPYC 7713P, node0427 Xeon 8358, node0611 and node0612 EPYC 7543,
  nodegbf2 Xeon 6348G), 270 spare-core nodes. 85% of the wall time at the
  final rate (286 ranks), 6.9% in five transitions (57 s).

  | seg | md | hosts | cycle ms | Pair (max) | Comm | outcome |
  |---|---|---|---|---|---|---|
  | 00 | 62 | node0399 | 52.2 | 40.2 (45.9) | 8.1 | null relaunch decided at exchange 220 |
  | 01 | 62 | node0399 | 49.7 | 40.5 (43.7) | 6.4 | 62 -> 286 decided at exchange 1,155 after the lazy wait from 433 (regret 42.4 s against the 41.9 s transition); whole idle node0443 (Genoa, 192) + nodegbf2 (6348G, 56) started 12.3 s after sbatch |
  | 02 | 286 | + node0443 192, nodegbf2 32 | 13.8 | 8.0 (11.0) | 4.4 | predicted 13.56 ms, measured 13.8 (1.8% optimistic); 286 -> 506 decided at 7,918 after the lazy wait from 2,146 (25.7 s against 25.4 s); whole idle node0422 (7713P, 64) + node0423 (8360Y, 72) + node0427 (8358, 64) started 13.4 s after sbatch |
  | 03 | 506 | + node0422 64, node0423 72, node0427 60, nodegbf2 56 | 12.5 | 4.6 (8.3) | 4.4 | predicted 9.77 ms, measured 12.68 at the check: excess at window 9 (rest 5.83 -> 8.05 ms, 17.5% of the cycle; pair work +2.3%, signal rest); node0422, node0423, node0427 and their three classes blamed (node0425, node0426 passed over); replacement predicted 23.0% faster (lower bound 17.2%), expected gain 116.7 s against 17.5 s; it waited 18 s for the scheduler's spacing and started 14.4 s after sbatch |
  | 04 | 506 | node0422/0423/0427 -> node0611 64, node0612 64 (7543, whole), node0532 68 (Genoa, spare) | 15.3 | 4.2 (6.3) | 6.5 | 11.0% slower than 286 at window 9 (bound 5.7%): reverted to 286, every count from 506 up banned |
  | 05 | 286 | node0399 62, node0443 192, nodegbf2 32 | 14.1 | 8.3 (11.3) | 4.4 | held to the end (36,310 exchanges): 374 predicted 17-19% faster, lower bound -7.0 to -8.1 ms |

- **The split on the cluster.** Every stationary record carries
  `floor_source "timers"`, and the exact replay with the committed code
  reproduces the run (217 consults: 188 as run, 29 the same with other
  numbers, the deferral in its sixth digit, none otherwise). First step:
  13.56 ms predicted, 13.8 measured, 1.8% optimistic, as job 13's replay
  had it (13.5 against 13.8; job 13's a/n + b prior predicted 10.8, 29.5%).
  Second step: 9.77 ms predicted, 12.68 measured, 29.8% optimistic (job
  13's fit through 62 and 286 predicted 10.3 for its 506, 19%). From 286 to
  506 neither of the terms the split extrapolates held: Comm stayed at 4.4
  ms where the surface law gives 3.0 (job 13: 4.35 -> 4.62), Modify doubled
  (0.31 -> 0.64 ms; job 13's 506 0.69, seg04 0.67), and LAMMPS's untimed
  Other rose from 1.0 to 2.2 ms. All three 506-rank segments measured in
  E3 (job 13's, seg03, seg04) ran on a slower node, so how much of this is
  the wait for the slow node and how much is the split's surface law and
  held rest cannot be separated yet.
- **The slow host and the blame.** Pair max/mean per atom (Pair max/mean
  over atoms max/mean) was 1.47 in seg03, against 1.19-1.22 in seg02,
  seg04 and seg05, and 1.61 in job 13's 506 with node0422. In seg04, without
  node0422, the slowest rank's Pair (6.28 ms) is what 286's (10.96 ms)
  scales to at 506 (6.19 ms). The excess was therefore most likely
  node0422's slower cores again; the rest test caught it where the pair
  work could not (+2.3%: 64 slower ranks among 506, 192 of them on faster
  Genoa cores). The processes synchronize every step, so the hosts' solver
  times agree (11.9-12.2 ms) and cannot name the slow host, and the class
  rule blamed every class the segment before had not run: the 7713P,
  rightly, and the 8360Y and the CPU-only 8358 classes, never found slow in
  jobs 1-13 (node0426 was job 8's clean replacement); node0425 and node0426
  were passed over with them.
- **The replacement and the revert.** With those classes passed over, the
  only whole idle nodes left were node0611 and node0612 (EPYC 7543), the
  class that raised Comm in every segment it joined in jobs 5, 6, 8, 11
  and 12; this run had not met it, and the pool keeps nothing between runs.
  On them 506 ran 15.3 ms (Comm 6.5 against 4.4 ms; Pair per atom 1.22,
  clean). The verification of the growth compared that segment with 286,
  found it 11.0% slower, reverted, banned every count from 506 up and kept
  its measurement as 506's; the replacement check against the blamed
  segment (12.68 ms) runs only when the change stands, so it was not made.
  node0422 stays blacklisted; the 7543 nodes were released unblamed.
- **The hold at 286.** With 506 and above banned, 374 was the only larger
  candidate: predicted 17.2-19.1% faster, expected gain 78-126 s against
  25 s required, but a standard error of 4.9-5.5 ms on the saving (lower
  bound -7.0 to -8.1 ms at quantile 2.0-2.5). The error is the split's
  leave-one-out misfit, 0.42-0.49, between 286 and seg04's 506 point (506
  from 286 +56%, 286 from 506 -42%); seg04's hosts were not blamed, so
  that pair stayed in the misfit. Had 374 been tried, the whole idle nodes
  first in line were again node0611 and node0612.
- **Cost.** Against job 13, which held 506 from exchange 7,627 at 12.6 ms
  (730 s), the run lost about 95 s: 36,310 exchanges at 14.1-14.4 ms
  instead of 12.5 (about 67 s), the two extra transitions (27 s) and
  seg04. Keeping the blamed hosts would have finished in about 730 s
  (3.50x: seg03's 12.53 ms from exchange 9,032 to the end, plus its
  transition, against the 623 s the run spent from there). The closed
  loop (`cluster/e3_replay.py --closed`, which refuses the replacement)
  grows 62 -> 286 -> 506 and stays there: 752 s, 3.40x (its second
  boundary at 9,737, 700 exchanges later than the run's); with
  `--timers-off` 750 s, 3.41x, the same path.
- **Owner decision 2026-10-26: all three, and the paper shows only the
  best run (implemented the same day, uncommitted, not yet run).**
  - *A failed replacement is blamed* (`controller._replacement_excess`,
    `_verify`, `Manager.settle_replacement`). When a replacement measures
    slower than the count the growth left, it is also compared with the
    blamed segment at the same count: significantly slower (Z), with the
    rest of the cycle outside Pair risen against the blamed segment's by
    COMM_EXCESS_SHARE of the cycle or the pair work by PAIR_WORK_RISE, its
    own hosts slowed it. The growth is then undone without the ban a
    slower count earns, the consult returns the revert at once (its fits
    still hold the replacement's point), the segment is set aside
    (`tainted_dir`, as `replace_hosts` does), the record carries
    `replacement_excess`, and the manager blames the replacement's added
    hosts (`lay_blame`, a `comm_excess` event with `replacement: true`); the
    first blame stands. The blamed segment's rest and Pair time, with their
    errors (new `_comm_excess` keys `se_rest_after_ms`, `se_pair_after_ms`;
    older records lend the rise's and the pair work's), travel in the
    replacement's pending verification (`blamed_numbers`).
  - *Per-host Pair and Comm times* (fix, `manager.slow_hosts`, `lay_blame`).
    The fix gathers four values per rank (solver time, atoms, Pair and Comm
    timer means) and writes `pair_ms_mean/max`, `comm_ms_mean/max` per host
    in `solver_by_host` when every rank has timers (doc updated);
    `HostSolverSum` carries them. A blame first tests the suspects (hosts
    the boundary added) against the hosts measured before: Pair time per
    atom (pair_ms_mean x ranks / atoms; the Pair timer holds no waiting) at
    least PAIR_WORK_RISE above every reference host's names slower cores,
    else ranks' mean Comm at least COMM_EXCESS_SHARE of the cycle above
    every reference host's names a slower network path; only the named
    hosts are blamed (their class too when the segment before did not run
    it), the others spared. Without the per-host timers (an older build) or
    when neither test names a host, the class rule decides as before. The
    two bars are the existing constants; whether per-host Pair per atom
    varies across a decomposition by more than 7% on clean hosts is not
    measured yet (the first run with the new build shows it: the report's
    `comm excess:` line lists the per-host numbers).
  - *Slow classes remembered between runs* (removed 2026-10-30, Status
    2026-10-30; `elastic.SlurmPool.remember`,
    `forget`, `clean_first`, `plan`). Per cluster (`scontrol show config`
    ClusterName, else SLURM_CLUSTER_NAME) in
    `$XDG_CACHE_HOME/mscouple/slow_node_classes.json` (else
    `~/.cache/...`), read afresh and replaced atomically at each change.
    Remembered: classes a blame named on specific evidence (a host's own
    Pair or Comm time, a replacement slower than the hosts it replaced) and
    the classes of a blame a replacement confirmed; not the classes the
    class rule blamed only for being new. A remembered class is a last
    resort, not an exclusion: `plan` leaves its nodes out while the other
    offers, whole and spare, hold the slots (the spare-core alternative
    never takes them), and `acquire` logs when it has to take one. A class
    leaves the record when a blame of it is refuted or a growth onto one of
    its nodes verifies with no excess (`Manager.clear_remembered`, event
    `slow_classes_cleared`). No pool without a cluster name and a cache
    directory remembers anything (the unit tests' fake environment has
    neither). `mscouple/README.md` tells users about the file.
  - *Replays.* Exact replays of all 15 E3 job directories with the
    committed code (7bb7386c, exported to the scratchpad) and with the new
    code: identical outputs for the 14 jobs before job 14 (no other job
    has a replacement that verified slower than the count it left). Job
    14: seg04 window 9 reverts as the run did, now "the replacement at 506
    ran 2.67 ms slower than the hosts it replaced (15.36 against 12.68 ms)
    with the rest of the cycle 8.05 -> 11.14 ms ...: its hosts slowed it,
    the count is not banned"; in seg05 the controller, without the ban and
    without seg04's point, waits out the lazy gate (16.7 s transition) and
    proposes 286 -> 506 at exchange 18,110 (predicted 35.6% faster, lower
    bound 34.7%), where the run held to the end. The new hosts it would
    get (spare cores, the blamed classes passed over) are not in the
    telemetry, so no closed-loop wall time is claimed. The per-host test
    and the record need the new fix build and a cluster run; they were
    exercised only in the scratchpad (function calls on constructed
    per-host numbers and the test suite's fake Slurm: a +40% Pair-per-atom
    host named alone, a +2.3 ms Comm host named, a remembered class left
    out of a plan the others fill and taken when they cannot, forgotten
    after a clean growth). Unit tests not run (owner rule); both desktop
    builds (`lammps/build`, `lammps/build_kk_ada89`) compile with the fix.
  - *Paper.* manuscript/main.tex now reports run 13 alone: the scaling
    section and Fig. 2 from its own segments (49.8 -> 14.0 ms from 62 to
    286 ranks, efficiency 0.77, a/n + b through the two clean counts 2836/n
    + 4.1 ms, its 506 segment 30% above it with the blamed node), no other
    run and no count of runs (owner, 2026-10-26: a user runs the software
    once on their own cluster; the paper shows what it does in such a
    run); the limitations say the evaluation is one run. The paper
    describes the rules run 13 ran (b1de99fd: a/n + b, class blame), not
    this code, and run 13 blamed its slow node but did not replace it.
    Job 17460600 (749b3dea, 1.33x against a static 60, before the
    pre-flight review) is not counted by any document.
  - *E3 workload (owner, 2026-10-26: "acquiring almost 1000 cpus is a
    little too much for the current simulation size").* example_couette's
    MD now exchanges every 5 steps (in.md `nevery` 10 -> 5, `run` 100000 ->
    50000), and the DPD time step is halved to keep the shared coupling
    period equal on both sides (in.dpd `step` 1.0 -> 0.5 / tratio: 0.5 fs
    = 5 x 0.1 fs x 1 = 1 x 1e-4 x 5000); each script still runs 10,000
    exchanges, as e3.sh and e1.sh assume, so E3's 50,000 exchanges now
    simulate 25 ps instead of 50. Expected (from the pooled clean medians
    at every 10, halved, plus the MD's MUI work per exchange, about 0.3
    ms, which does not halve): 62 ranks 25.6 ms, 126 14.8, 190 10.1, 242
    8.6, 286 7.2 ms per exchange, against the GPU application's 8.7-8.9 ms,
    which does not change (one DPD step per exchange either way): balance
    near 230 ranks instead of 600-1,000, the static run about 21 min, and a
    ceiling of about 2.9x (static at 62 against the GPU's step), so the
    controller should stop growing at the balance point, two to four nodes.
    Jobs from here on are not comparable with jobs 1-14.

## Status 2026-10-25

**Timer-split CPU model (owner, 2026-10-25, the recommendation of a survey
of other allocators' scaling models; implemented, uncommitted, not yet
run).** At a count not measured, the CPU peer's service is now split by the
LAMMPS Timer categories the monitor already records: the work (Pair +
Neigh) scales as 1/n, Comm as the sub-domain surface n^(-2/3) with its own
value once a segment spans several nodes (the one-node value until then),
and the rest of the service is held. Nothing is fitted
(`controller._fit_timers`); a/n + b remains for telemetry without the
timers, and `Policy.timers` switches the split off for an ablation.
- **Why.** The survey (workflow wf_e71eb446-6f6, about 80 allocators, each
  entry re-read against its source): allocators that resize during a run
  use a/n + b or simpler and refit it each run (DynRM 2025, Wang et al.
  2023, Ko et al. 2010, DS2); richer models take their extra terms from
  per-phase timers (CESMTuner: component errors from up to 46% to about
  10%; Ding et al. 2019: a N/P + b plus halo and log2 P terms from two
  counts, within 16%) or from offline probes at 5-12 counts, which this
  tool does not run. None fits more free parameters to the 2-4 counts one
  run measures.
- **Prediction error on the real telemetry of the 14 E3 runs.** The
  controller's own code at each run's decision points (exact replay),
  predicting the next count the run measured: on clean hosts (15 steps)
  5.7% mean error, bias -1.2%, at most -13% and +21% (job 7's 242, where 62
  and 126 carried 6 ms of rest that 242 did not), against 13.3%, bias
  -3.7%, at most -22% and +26% for a/n + b (the b = 0 prior: -13% to -22%
  at one count; fits through two counts read the step off the first node
  as a floor: up to +26%). Job 13's first step: 13.5 ms predicted, 13.8
  measured (a/n + b: 10.8). Every later measured count from every decision
  point (29 predictions on clean hosts): 6.6% against 16.9%. Both miss the
  13 slow-host steps (the split by -24% on average, at most -35%), which
  the host check takes up. Pair x n falls 8-11% from 62 to 506 (the
  satellites' Genoa and Xeon cores are faster than the base node's);
  Modify stays near 0.3 ms and is kept with the rest; Comm x n^(2/3) is
  1.7-2.3 times its one-node value on two to six nodes. The ghost volume
  of the exact LAMMPS grid and of a cube predicted no better (6.5% and
  7.0%); the surface law needs no geometry and has no jumps between
  neighbouring candidates.
- **Error and slow hosts.** Its model error is the misfit of
  leave-one-out predictions among the measured counts (none that needs a
  Comm only the left-out count measured), zero until such a pair exists.
  Each count carries the CPU peer's hosts (the windows' `solver_by_host`)
  and its node count from them, and the controller reads the hosts the
  manager blamed for a comm excess (`comm_excess` events in
  segments.jsonl; none once a replacement refuted the blame). A
  prediction from the count running to a larger one keeps the hosts it
  runs on, so its misfit leaves out the pairs that straddle the blamed
  hosts (one count on them, one off: they measure those hosts) and keeps
  pairs of counts both on them; every other prediction takes the misfit
  of every pair. Two simpler variants failed in the closed loop: leaving
  the blamed count out of every misfit released 722 or 782 -> 442 (jobs
  12 and 5) on a prediction from 286 that the blamed count's own miss
  contradicted, and undid it; leaving it only out of growth predictions
  from itself grew past blames laid on modelled counts in jobs 5, 6 and
  12 (2-3% slower).
- **Closed-loop replays** (`cluster/e3_replay.py --closed`, the split
  against `--timers-off`, same tool). Job 13: 62 -> 286 -> 506 -> 946,
  3.57x against 3.48x. The hold at 506 is gone: it came from the a/n + b
  line through the slow 506 point (floor 5.9 +- 1.9 ms, within two
  standard errors of the GPU's 9.0 ms: "CPU-bound at any allocation", and
  946's saving within the noise), the rollover term used only in the
  first consults at 506; the split, from 506's own measurement, predicts
  946 20.5% faster and grows once the lazy gate's regret repays the 44 s
  transition, at exchange 26,319. On job 13's own telemetry (exact mode)
  the same code grows 506 -> 946 at window 136, where the run held. Jobs
  5, 6 and 12 hold at the count on blamed hosts, 2.19x, 2.44x and 2.14x
  against 2.15x, 2.40x and 2.11x; job 8 2.37x against 2.31x. Job 7: the
  same path 62 -> 242 -> 434, 3.38x against 3.41x (the first step waits
  10 windows longer: the split's 64% predicted saving, against the
  prior's 73.5% and 69% measured, accrues the lazy regret more slowly).
  Jobs 0-4 and 9-11 within 1%. Counts no run measured are modelled from
  that run's own a/n + b, so the closed-loop walls beyond the measured
  counts are model estimates.
- **Review.** An adversarial review of the change (4 reviewers, 13
  findings each checked by a skeptic; 12 upheld) found: a replacement
  segment whose check refuted or cleared the blame was itself treated as
  blamed (job 8's exact replay then grew 242 -> 1914 with no model error);
  a reload restored replaced segments' measurements that the live
  controller had set aside; the current count's node side came only from
  the segment's transition event (missing on a continuation's or a
  retry's first segment) and a count's side from the manager's per-count
  node map alone (missing without a pool); a current count without both
  peers' service raised out of consult; the balance bisected at
  non-integer counts the node map does not hold; the docstring's figures
  mislabelled. All fixed as described above; a reload now rebuilds the
  live controller's observations and blamed hosts (checked on jobs 8, 10,
  11 and 13).
- **Replay tool.** Modelled telemetry now scales Pair and Neigh by the
  template's count over n and gives Comm what md(n) leaves beside the
  template's rest, and the CPU peer waits at the barrier when md(n) falls
  below the accelerator's busy time (before, its active service stayed at
  the accelerator's). The closed loop blames the hosts a boundary added
  (a `comm_excess` event, as the manager writes) and refuses their
  replacement, as job 13's manager did; the exact mode reveals a
  segment's `comm_excess` event to the consults after it (before, only
  events up to the segment's transition); `--timers-off` replays a/n + b
  (ignored for code without the split). 433 unit tests and the
  acceptance test pass; no test changed (none writes the timers, so the
  split never engages in them).
- **Open.** No cluster run yet; the next E3 job would run it beside the
  replacement-spacing fix. The lazy gate is unchanged: in job 13's replay
  it holds a 2.5 ms saving behind a 44 s transition for 17,000 exchanges.
  The paper (manuscript/main.tex) still describes a/n + b, the model of
  the featured run 13.

**E3's thirteenth job, the first run of the expected-gain rules (b1de99fd):
62 -> 286 -> 506 in two steps, 730 s against 2,591 s static at 62, 3.55x,
the fastest E3 run. At 506 the host check caught the EPYC 7713P node
(the rest of the cycle +16.1% of it), but the replacement was dropped: its
acquisition came 33 s after the growth's, and `Pool.acquire`, which calls
the scheduler at most once a minute, returned no slots, which
`replacement_ready` read as the pool's refusal. Fixed the same day (the
replacement waits out the minute; uncommitted), and the replay tool's
exact mode now prices multi-node steps as the manager did.**
- **Job (18165333, commit b1de99fd; waited 30 min 3 s).** node0391 (Xeon
  8358, one A100 80GB PCIe); results in `cluster/results/e3_18165333/`.
  Both runs rc 0, no failed or retried segment, atom counts unchanged, no
  dangerous builds where LAMMPS printed them (seg03, static), DPD on
  `pair dpd/kk` with a `kokkos_device` list. **Auto 730 s against 2,591 s
  static at 62 (51.5 ms): 3.55x** (97.1 against 46.1 CPU-hours, +111%).
  Pool: 59 whole idle nodes, 227 spare-core nodes. 86.0% of the wall time
  at the final rate, 8.7% at slower counts, 4.1% in transitions.

  | seg | md | hosts | cycle ms | Pair (max) | Comm | outcome |
  |---|---|---|---|---|---|---|
  | 00 | 62 | node0391 | 52.4 | 40.4 | 8.2 | null relaunch at exchange 222 |
  | 01 | 62 | node0391 | 49.8 | 40.7 (43.7) | 6.3 | 62 -> 286 decided at exchange 1,077 after the lazy wait from 393 (41.7 of 42.2 s); whole idle node0441 (Genoa 9654, 192) + nodegbf2 (Xeon 6348G, 56) started 16.2 s after sbatch |
  | 02 | 286 | + node0441 192, nodegbf2 32 | 14.0 | 8.0 (11.0) | 4.3 | predicted 10.8 ms (zero-floor prior over a 4.6x step), measured 13.8 at the check: no excess (rest 8.74 -> 5.91 ms, pair work -10.1%); 286 -> 506 decided at 7,071 after the lazy wait from 2,287 (20.9 of 21.1 s); whole idle node0422 (EPYC 7713P, 64) + node0442 (Genoa, 192) started 6.1 s after sbatch |
  | 03 | 506 | + node0422 64, node0442 132, nodegbf2 56 | 12.6 | 4.4 (8.6) | 4.6 | predicted 10.3 ms (fit through 62 and 286: floor 3.7 ms), measured 12.26 at the check: excess at window 9 (rest 5.95 -> 7.92 ms, 16.1% of the cycle; pair work -3.9%, signal rest); node0422 and its class blamed, node0442 spared; replacement predicted 16.0% faster (lower bound 10.0%), expected gain 81.5 s against 16.6 s; dropped (below); held to the end |

  The 23x11x2 grid at 506 holds 81-121 atoms per rank against 3,478 ghosts.
  Pair max/mean per atom (Pair max/mean over atoms max/mean) was 1.62 at
  506, against 1.12-1.22 in every clean segment of jobs 1-13 at 126-286
  ranks (1.29 once, job 4's 242) and 1.26-1.35 in the segments that held
  node0422: the excess was most likely node0422's slower cores, which the
  other hosts wait for in Comm and in LAMMPS's untimed "Other" (the
  per-step neighbor decision's allreduce: Other 0.97 -> 2.13 ms). The pair
  work fell (-3.9%) because the Genoa cores, 64% of the ranks, are faster
  than the base node's: the pair-work test cannot see slower cores beside
  faster ones, the rest test did.
- **The dropped replacement.** The excess was found at 15:07:31, 33 s
  after the 286 -> 506 acquisition began (15:06:58). `Pool.acquire`
  returns 0 without asking Slurm when the last acquisition began less than
  SLURM_POLL_S = 60 s ago; `replacement_ready` took that as a pool that
  could not grant the 256 slots, called `replacement_refused`, and the
  measurement stood (manager.log: "the pool gave 0 of the 256 slots ...
  the measurement stands"). A growth in the same position is proposed
  again at the next consult; a replacement was not. Estimated cost: the
  controller's expected gain, 81.5 s, less the 13.8 s transition and the
  deferral, about 60 s (about 3.9x instead of 3.55x), if the replacement
  had restored the predicted 10.3 ms. **Fix (2026-10-25, uncommitted):**
  `SlurmPool.spacing_left()` (seconds before the next scheduler call is
  allowed), and `replacement_ready` waits that long before acquiring (the
  run goes on; `stop()` ends the wait), logging `grow: the replacement of
  ... waits N s`. Checked in the scratchpad with test_elastic's fake Slurm
  and a stub manager: the committed code reproduces the run's two log lines
  and refusal; the fixed code waits 27 s and acquires the replacement. 433
  unit tests and the acceptance test pass; no new tests.
- **Growth.** The expected-gain rule made two steps where jobs 1-12 made
  two or three: the first went straight to 286 (the zero-floor balance
  estimate 62 x 49.8 / 10.1 = 305, snapped to the grid; the trust region
  alone allows 124), the second to 506 (twice 286 = 572, the largest
  admissible count predicted faster). Both acquisitions were whole idle
  nodes (16.2 and 6.1 s to start; job 7's 7 and 21 s; most satellites of
  jobs 8-12 took 140-175 s). Predictions: first step 29.5% optimistic (10.8 against 13.8 ms; the
  zero-floor prior over a 4.6x step), second 19% (10.3 against 12.3,
  node0422 included). Persistence waits: 684 and 4,784 exchanges.
- **Hold at 506.** Pick 494 (another grid at nearly the same count,
  predicted 0.0% faster) to window 136, then 946 predicted 15.7-15.9%
  faster with lower bound at Z -2.5 to -2.6 ms (se 2.35 ms) and expected
  gain 52 s against 25 s: the three-count fit (a 2733 +- 385 ms, b 5.9 +-
  1.9 ms, rollover c 0.28 +- 0.04, through the slow 506 point) extrapolated
  1.9x; "CPU-bound at any allocation" because that fit's minimum lies above
  the GPU's 9.0 ms. At 506 md was busy 101% of the cycle, the GPU peer 72%
  (static: 20%).
- **Replay tool.** The exact mode passed the segment's node count plus one
  per node_slots for counts beyond the slots held; the manager (since
  871708ae) passes a per-count mapping from the pool's plan, here 5 nodes
  for 506 (two whole nodes of 64 and 192) where the replay assumed 7, so
  the replay priced the step at 29.6 s instead of 21.1 s and held 286.
  `e3_replay.py` exact now reads the satellites the log records
  (`grow: satellite ... running on`, releases at a replacement boundary)
  and passes the manager's mapping: held hosts at their sizes, the next
  grant's nodes for a count it covers, the old rule beyond (the plan is
  not logged); a refused replacement calls `replacement_refused`. Exact
  replays on each job's own code (decide as run + same with other numbers
  / decide otherwise): job 13 118+12/0 (was 85+43/2), job 7 154+55/0 (was
  107+95/7), job 10 97+2/0 (was 96+3/0), jobs 4-6, 8, 9, 11, 12
  unchanged.
- **Open.** The next E3 job runs the fix (commit and push first). The
  paper features run 13 since this revision (manuscript/main.tex; its
  Sections 4 and 6 now describe the expected-gain rules); scaling at 506
  is measured once, with node0422.

**E3's eleventh and twelfth jobs, the first runs of the replacement
comparison (30062198): job 11 caught both slow node kinds and replaced
them, 1.94x; job 12's EPYC 7713P node passed the 7% test by 0.003 ms and
the run finished 1.73x. Both held 242 ranks; with job 7 they showed that
the 97.5% bound at the drift quantile stops growth far from the balance
point. Owner decision 2026-10-25: growth decided on its expected gain with
steps up to the zero-floor balance estimate, a pair-work test for slower
cores, no warm start of a and b (implemented below; not yet run).**
- **Eleventh job (18017279, commit 30062198; waited 4 min 38 s).** node0385
  (Xeon 8358, one A100); results in `cluster/results/e3_18017279/`. Both
  runs rc 0, no failed or retried segment, atom counts unchanged. **Auto
  1,325 s against 2,578 s static at 62: 1.94x** (70.0 against 45.8
  CPU-hours). Pool: four whole idle nodes (node0422, node0427, node0611,
  node0612; three of them the known slow ones), 246 spare-core nodes.

  | seg | md | hosts added | cycle ms | Pair | Comm | outcome |
  |---|---|---|---|---|---|---|
  | 01 | 62 | (base node0385) | 50.0 | 41.2 | 6.2 | 62 -> 126 decided at exchange 1,058 (lazy gate); satellite 147 s |
  | 02 | 126 | node0422 (EPYC 7713P, whole) | 37.4 | 23.1 | 10.8 | excess at window 11: rest 8.6 -> 14.2 ms (15%); node0422 and its class blamed; replacement in 167 s |
  | 03 | 126 | node0427 (Xeon 8358, whole) | 29.6 | 19.6 | 7.7 | replacement check 29.6 against 37.0 ms (7.4 +- 2.0 faster): blame stands; 126 -> 242 decided at 9,239 |
  | 04 | 242 | node0611, node0612 (EPYC 7543, whole) | 26.9 | 10.1 | 11.2 | excess at window 9: rest 10.4 -> 16.9 ms; both and their class blamed; replacement in 157 s |
  | 05 | 242 | node0441, node0448 (Genoa 9654, spare cores) | 17.0 | 9.6 | 5.4 | replacement check 16.8 against 26.8 ms (10.0 +- 1.2 faster): stands; held to the end (below) |

  At 242 on clean hosts 442 was predicted 4.5-4.8 ms faster with a positive
  lower bound (no same-count pair: quantile Z), but the gain at the lower
  bound over 28,173 exchanges (50.9 s) fell 0.2 s short of the 51.1 s
  required, the lazy wait then accrued 10 s of the 32.5 s transition before
  a regime change reset the regime, and by the next stationary consult 7,509
  exchanges were left. The two replacements and four 145-175 s acquisitions
  put 64% of the wall time at the final rate and 5.0% in transitions.
- **Twelfth job (18020872, commit 30062198; waited 9 min 12 s).** node0381
  (Xeon 8358); results in `cluster/results/e3_18020872/`. Both runs rc 0,
  atom counts unchanged. **Auto 1,473 s against 2,555 s: 1.73x** (87.5
  against 45.4 CPU-hours). Pool: the same four whole idle nodes.

  | seg | md | hosts added | cycle ms | Pair | Comm | outcome |
  |---|---|---|---|---|---|---|
  | 01 | 62 | (base node0381) | 51.0 | 40.9 | 7.0 | 62 -> 126 decided at exchange 1,039; satellite 140 s |
  | 02 | 126 | node0422 (EPYC 7713P, whole) | 36.7 | 23.0 | 10.3 | **not blamed**: miss 10.42 +- 1.16 ms, rest 10.37 -> 12.86 ms, a rise of 2.4855 ms = 6.99% of 35.55 ms against the 2.4887 ms the 7% bound needs; 126 -> 242 decided at 5,815, predicted 29.9 ms by a fit through this slow segment |
  | 03 | 242 | node0427, node0611 (EPYC 7543) | 24.5 | 11.2 | 9.2 | no miss (24.6 measured, 29.9 predicted), so no check; held to the end: 442 predicted 15-17% faster, lower bound -2.3 to -10.6 ms |

- **What jobs 7, 11 and 12 show.** (1) The replacement path with the
  comparison works (job 11: two node kinds caught, both replacements
  confirmed). (2) The rest test misses slower cores when the other hosts'
  wait lands in the Pair timer (job 12: 6.99% against 15% for the same node
  in job 11). (3) Growth stops far from balance: jobs 7 and 12 held 242 with
  434 or 442 predicted 29% and 16% faster at about three standard errors,
  because the lower bound multiplies the error by the Student-t quantile of
  a drift that one same-count pair (the null relaunch) estimates; in job 7
  it rose from 5.5 to 11.3 as the segment lengthened (the within-segment
  error shrinks, the effective degrees of freedom fall to one). Job 11 had
  no same-count pair (dof 0, quantile Z) and a positive bound, but late.
  The balance point lies at 700-1,100 ranks (pooled fit 2788/n + 6.2 ms
  against the GPU's 8.7-10.1 ms). (An apparent units mix-up in the drift
  statistic, reported to the owner the same day, was a false alarm: the
  operating points' standard errors are relative, as the drift is.)
- **The change (owner, 2026-10-25), as implemented.**
  - *Growth on its expected gain.* For m > n the saving is resolved at Z,
    not at the drift quantile, and the gain is the expected positive part
    E+ = E[max(saving, 0)] of the saving's normal distribution over the
    exchanges left (`expected_positive`: a slower outcome is measured and
    undone), against the transition, the saving the acquisition defers
    (acquisition x E+ / cycle) and the transition back weighted by the
    chance the step is not faster (`undo_s`); records carry
    `expected_gain`. Releases keep the lower bound at the drift quantile;
    the lazy gate is unchanged. A replacement relaunch is judged the same
    way (Z, expected gain): it is compared with the blamed segment and
    undone when refuted.
  - *Steps toward balance.* The trust region reaches the larger of
    TRUST_FACTOR x the largest count observed and the zero-floor balance
    estimate n C/G (`_reach`, recorded as `reach` when it extends the
    region): under a/n + b with b >= 0 the balance count lies at or beyond
    it, so a step there cannot overshoot the balance point (job 7 at 62
    ranks, 54.1 ms against the GPU's 13.7: 245).
  - *Slower cores.* `_comm_excess` also compares the pair work (ranks x mean
    Pair time) over the same matched windows, with the earlier segment's own
    ranks; excess when the miss is significant and either the rest rose by
    at least 7% of the cycle or the pair work rose significantly by at least
    PAIR_WORK_RISE = 7% (`signal` "rest" or "pair work"). Over the matched
    windows of all twelve jobs the pair work rose +10.5% to +12.4% at the
    five steps onto node0422 and at most -0.3% at the 25 other growth steps
    and replacements (clean hosts and the EPYC 7543 nodes); job 12's first
    step: +11.5% (standard error 0.36%). The manager's `comm_excess` event
    carries the pair-work fields and the signal; `e3_report.py` prints them.
  - *No warm start.* a and b are refitted in every run (online fits on
    clean hosts a = 2,721-3,175 ms, b = 3.8-6.5 ms; with a slow node in the
    fit b = 7.9-18.9 ms).
- **Checks.** 433 unit tests pass; 8 expectations adapted to the wider step
  (first steps from 63 to the balance estimates 127, 143, 158 or 185 instead
  of 126; 254 or the reachable 255 and 1023 instead of 222 and 252; the trust
  edge 37 instead of 14; the required gain with the expected deferral and the
  undo term), no new tests; the acceptance test passes. Exact replay of job
  7: the first consult off the run's path is at cycle 1,014, `change 62 ->
  242` (expected gain 1,949 s against 39.6 s plus the deferral at the 360 s
  bound). Closed-loop replays (`cluster/e3_replay.py --closed`; measured
  counts replay their windows, counts never run are modelled from the run's
  last fit, the cycle never below the GPU's busy time; the modelled windows
  now scale the Pair timer with the count, without which the pair-work test
  misfired on them):

  | job | ran | closed loop, new rules | x |
  |---|---|---|---|
  | 1 | 62 -> 126, 1.34x | 62 -> 286 -> 598 | 2.82 |
  | 2 | 62 -> 126 -> 190, 2.05x | 62 -> 286 -> 506 | 3.18 |
  | 3 | 62 -> 126 -> 190 -> 286, 2.56x | 62 -> 286 -> 506 | 3.21 |
  | 4 | 62 -> 126 -> 190 -> 242, 2.22x | 62 -> 286 -> 506 | 3.08 |
  | 5 | slow node, 1.66x | 62 -> 286 | 1.95 |
  | 6 | slow node, 1.88x | 62 -> 286 | 2.11 |
  | 7 | 62 -> 126 -> 242, 2.60x | 62 -> 242 -> 434 | 3.41 |
  | 8 | slow nodes, 1.68x | 62 -> 286 | 1.97 |
  | 9 | slow node, 1.87x | 62 -> 286 | 2.15 |
  | 10 | 62 -> 126 -> 242, 2.07x | 62 -> 286 -> 506 | 2.96 |
  | 11 | 62 -> 126 -> 242, 1.94x | 62 -> 286 -> 506 | 2.96 |
  | 12 | slow nodes, 1.73x | 62 -> 286 | 1.98 |

  These are model estimates: 434, 506 and 598 were never measured and 286
  only once (job 3: 14.0 ms, 14% below the pooled fit); the closed loop
  grants every satellite at the run's own acquisition times, whole nodes of
  any number; the slow-node jobs replay their slow segments without
  replacement and fit models the slow nodes inflated. The Gate B simulator
  of 2026-10-08, whose point-estimate gate chased model error near an
  optimum, is no longer on this machine; the new rule keeps a lower bound
  for growth (at Z), so it does not act on a saving within the noise.
- **Open.** E3 runs of this code (the owner's repeats, one job at a time);
  the paper's Sections 4.3, 4.4 and 6 describe run 7's rules and need
  revising once such a run exists; scaling beyond 286 ranks is unmeasured.

## Status 2026-10-23

**E3's tenth job, the first run of the 7% test (3393d33e): the EPYC 7713P
node came back and was caught and replaced, and the run grew to 242 ranks
on clean nodes at 16.9 ms, 2.07x. Its re-check then misread the clean
replacement as a recurring excess; owner decision the same day: a
replacement is judged against the blamed segment at the same count, and a
refuted blame is undone (implemented below; not yet run).**
- **Tenth job (17971324, commit 3393d33e; submitted 01:50, waited 12 min
  52 s).** node0387 (Xeon 8358, one A100), the same inputs and baseline;
  results in `cluster/results/e3_17971324/`. Both runs rc 0, no failed or
  retried segment, no error lines, atom counts unchanged; exact replay 96
  of 99 consults as run, 3 with other numbers. **Auto 1,235 s against
  2,552 s static at 62: 2.07x** (73.9 against 45.4 CPU-hours). Pool at the
  start: the same six whole idle nodes as job 9 (node0423, node0422,
  node0427, node0611, node0612, nodegbf2), 241 spare-core nodes.

  | seg | md | hosts added | cycle ms | Pair mean/max | Comm | outcome |
  |---|---|---|---|---|---|---|
  | 01 | 62 | (base node0387) | 49.3 | 40.7/43.5 | 6.2 | 62 -> 126 decided at exchange 1,042; boundary 4,284 (satellite started 155 s after sbatch) |
  | 02 | 126 | node0422 (EPYC 7713P, whole) | 38.2 | 23.0/33.0 | 11.0 | 7% test at window 11: miss 12.31 ms, rise 6.10 ms = 16.5% of the cycle; node0422 and its class blamed (no other node of it seen); replacement acquired in 169 s |
  | 03 | 126 | node0427 (Xeon 8358, whole) | 30.1 | 19.5/25.0 | 8.0 | re-check: rise 2.79 ms = 9.2% -> `comm_excess_again`, blame refuted for the run; 126 -> 242 decided at exchange 9,431 |
  | 04 | 242 | node0483 (Genoa 9654, whole 192-core node, 116 ranks) | 16.9 | 9.9/12.8 | 5.0 | the fastest 242 measured (jobs 4 and 7: 17.0, 17.5); held: 442 lower bound -5.0 ms (quantile 4.8) |

  The share-of-the-miss test of P6/P7 would have scored the first step
  0.495 and missed node0422 a third time. node0422's three 126-rank
  segments (jobs 8, 9, 10) lie within 0.4 ms (37.87, 37.97, 38.21). The
  replacement and the second step each waited for a later scheduling pass
  (169 and 174 s), as did the first, so 68% of the wall time was at the
  final rate, the lowest share of the ten jobs; run 7 (spare cores starting
  in 7-21 s) reached 86%.
- **The re-check was wrong.** P6 verified a replacement against the
  segment before the change with the same excess test; at 7% that test
  read the clean replacement's 9.2% as a recurrence. node0427 at 126 ran
  30.1 ms (clean median 29.3; job 6: 29.3 with it) while the 62-rank rest
  of this base node was low (8.24 ms against 8.4-13.1 elsewhere), and the
  replacement was 6.6 ms faster than the blamed hosts. The refutation cost
  nothing here (the 242 step met no slow node), but it disables further
  blame, and a first-step false alarm at 7% would exclude a whole node
  class with no way back. The clean record is now: 14 of 15 clean checks at
  or below 3.3% of the cycle, one at 9.2%; slow hosts from 13.9%.
- **The change (owner, 2026-10-23), as implemented.** Controller:
  `_comm_excess` also returns `se_measured_ms`; a replacement's pending
  verification carries the blamed segment's `blamed_ms` and
  `se_blamed_ms`; `_replacement_check` compares the replacement's median
  with the blamed one (difference against Z times the root sum of both
  errors and the relaunch drift): significantly faster -> the blame
  stands (`replacement_clean`), else refuted (`comm_excess_again`, now
  holding the check, and `_blame_refuted`); `replacement_check` is a new
  record key. Manager: `self.blame` (hosts and classes a blame marked)
  becomes `self.refutable` at `finish_replacement`; `settle_replacement`,
  called after every consult, reads the verdict, and on a refutation
  returns the hosts and classes to the pool (`Pool.unmark`), logs it and
  records a `replacement_check` event; `e3_report.py` prints it. The 7%
  bound stays (its comment now gives the 9.2% case and the undo as the
  reason a false alarm is affordable).
- **Checks.** 433 unit tests pass unchanged. Replayed with the new
  controller (scratch `ab_check.py`, wrapping `_replacement_check`): job
  8's first replacement 38.30 -> 28.40 ms (9.9 +- 1.2 faster, stands), its
  second 23.39 -> 26.04 ms (refuted), job 10's 37.04 -> 30.41 ms (6.6 +-
  0.9 faster, stands; the run refuted it); exact replays unchanged (job 8
  108 + 2 of 110, job 10 96 + 3 of 99; the verdict changes a record, not
  an action). An ad-hoc run of blame, replacement and verdict through the
  real `Manager` and `SlurmPool` with job 8's node records: refuted ->
  node0611 and the EPYC 7543 class (node0612) are offered again;
  confirmed -> both stay out.
- **Docs and paper.** `cluster/README.md` section 8 and the `job_e3.slurm`
  header name job 10 and the comparison; the manuscript adds run 10 (P8)
  to its pooled tables and Appendix B and describes the comparison as the
  final, not yet run, rule (below).

**E3's ninth job (the class rule, ba92e208): the EPYC 7713P node came back
and passed the slow-host check at 47% of the miss outside Pair against the
50% required, so nothing was blamed or replaced and the class rule never
acted; 1.87x. Owner decision the same day: the check tests the size of the
rise (at least 7% of the new cycle) instead of its share of the miss
(implemented below; not yet run).**
- **Ninth job (17964555, commit ba92e208; submitted 23:19 on 2026-10-22,
  waited 25 min 50 s).** node0374 (Xeon 8358, one A100), the same inputs
  and baseline; results in `cluster/results/e3_17964555/` (the copy landed
  flat in `cluster/results/` and was moved into its directory). Both runs
  rc 0, no failed or retried segment, no error lines, atom counts
  unchanged. **Auto 1,400 s against 2,624 s static at 62: 1.87x** (81.6
  against 46.6 CPU-hours). Pool at the start: six whole idle nodes
  (node0423, node0422, node0427, node0611, node0612, nodegbf2), 225
  spare-core nodes.

  | seg | md | hosts added | cycle ms | Pair mean/max | Comm | outcome |
  |---|---|---|---|---|---|---|
  | 01 | 62 | (base node0374) | 50.4 | 41.6/44.3 | 6.2 | 62 -> 126 at cycle 3,967, 25.3 ms predicted |
  | 02 | 126 | node0422 (EPYC 7713P, whole; started 145 s after sbatch) | 38.0 | 23.2/32.8 | 10.9 | check: miss 12.05 ms, rise 5.71 ms = 0.47 of it, no excess; 126 -> 242 at cycle 8,769, 32.7 ms predicted |
  | 03 | 242 | node0423 (Xeon 8360Y, 72) + nodegbf2 (Xeon 6348G, 44 of 56), one satellite, 10 s | 23.2 | 11.5/17.4 | 7.2 | held to the end: 442 predicted 19% faster, lower bound -7.4 ms |

  node0422 reproduced job 8's segment to within 0.2 ms in every timer
  (37.97 against 37.87 ms, Pair 23.16/32.84 against 23.03/32.82). At 242
  its slower cores still set the step (Pair max 17.4 against 12.9 ms in
  job 7's clean 242, cycle 23.2 against 17.5 ms). The second step's
  prediction (32.7 ms) came from a floor fitted through the slow 126
  point; the three-count fit then could not reconcile 62, 126 and 242 and
  kept 442's lower bound below zero for 1,329 windows. Counted against
  clean cycles (seg03 of job 8 at 126, job 7 at 242), node0422 cost about
  280 s: about 1,120 s (2.3x) on clean hosts, a model estimate.
- **Why the check missed.** The P6 test asked for a rise of the rest of
  the cycle (beyond Pair) of at least half the miss, on the premise that
  per-rank Pair time is the same on every node type. A host with slower
  cores breaks it: its ranks lengthen the step and the other hosts' ranks
  wait outside Pair, so a slow-compute host holding a share f of the ranks
  puts about (1 - f) of its own slowdown outside Pair, and the first
  step's prior miss (in the compute) dilutes it further. At 64 of 126
  ranks that lands on one half: job 8 fired at 0.54, job 9 not at 0.47.
- **What separates clean from slow steps.** Replayed with the controller of
  the time (scratch `excess_ratios.py`, wrapping `_comm_excess` in the
  exact replay) over the 20 verifications of jobs 1-9 (18 growth steps and
  job 8's two replacements): the rise of the rest was at most +3.3% of the
  cycle measured in the 13 onto clean hosts (job 4's 190 -> 242; job 3's
  62 -> 126 +3.1%, job 6's +2.8%, job 8's clean replacement +2.1%) and at
  least +13.9% in the 6 onto a slow host (job 6's 126 -> 242; job 5 22.0%,
  job 8 18.7% and 14.6%, job 9 15.3%, job 8's second replacement 23.6%);
  the twentieth (job 9's 126 -> 242) kept node0422 on both sides and fell
  20%. The share of the miss separated less well: clean up to 0.27 (job
  3), slow from 0.47.
- **The change (owner, 2026-10-23), as implemented.** `controller.py`:
  `COMM_EXCESS_SHARE = 0.07`, documented as an empirical bound (the
  geometric middle of 3.3% and 13.9%, a factor two from either);
  `_comm_excess` declares an excess when the miss is significant, the rise
  is significant, and the rise is at least `COMM_EXCESS_SHARE` of the cycle
  measured at the new count (was: at least half of the miss). The replace
  decision's reason now reads "the rest of the cycle outside the pair
  compute rose X ms (before -> after, P% of the cycle)". Docstrings in
  `controller.py` and `manager.py` and `cluster/README.md` section 8
  updated; the class rule and the refutation are unchanged.
- **Checks.** 433 unit tests pass unchanged. The excess verdict at every
  verification of jobs 1-8 is the same as before; job 9's first step now
  fires. Exact replays: jobs 4, 7 and 8 unchanged (342, 209 and 110
  consults decide as before the change); job 9 with the code it ran
  (ba92e208, a scratch worktree, removed) decides as the run did at all 159
  consults (5 with other numbers), and with the new code first differs at
  seg02 window 14 (cycle 4,527): `replace`, gain 247 s against 29.6 s
  required (transition 8.3 s plus 21.3 s deferred). The class rule would
  then have excluded node0422's class; the best fit's next 64-slot node
  was node0427 (8358).
- **Recurring idle nodes.** The whole idle nodes offered at the start of
  jobs 8 and 9 overlap (node0422, node0427, node0611, node0612), and three
  of them are the slow ones, so each run without memory across runs
  rediscovers them at the cost of one slow segment; the pool keeps no
  state between runs (by design so far).
- **Manuscript (`manuscript/`, gitignored), now nine runs.** The owner's
  23 October restructuring (file `mscouple.tex`, strong-scaling model and
  busy-time wording, Algorithm 1, policy table in Section 4) is kept;
  `audit_tables.py` and `make_figures.py` read run 9 (policy P7); the
  slow-host pool has eight segments (node0422 in runs 8 and 9); the policy
  table lists P7; Section 4.4 and the discussion describe P8 (the 7% test)
  as not yet run; the replay sentence now covers run 9 (all 159 consults,
  5 with other numbers). The pooled fit is unchanged (2801/n + 6.1 ms over
  30 clean points). Audit passes; PDF 28 pages.

## Status 2026-10-22

**The second queue sample (after job 8): both probes waited about 4 h 22 min,
again within 2.6 min of each other on one A100 node; queue-inclusive, auto
trailed the hindsight four-node static job by 8 min (3%) and beat the
one-node static job 1.06x.** `queue_survey.sh` on `cluster/results/e3_17936183`
from the login node at 18:10 on 2026-10-22, with no mscouple job queued
(`cluster/results/queue_20261022_181022/`; sacct read 23:12; the copy had
landed flat in `cluster/results/` and was moved into its directory). The
probes asked what job 8's model gives (2660/n + 7.94 ms, 18.4 ms at 254):

| Probe | md ranks | Limit | Submitted | Started | Wait | Nodes |
|---|---|---|---|---|---|---|
| 17945649, one node | 62 | 53 min | 18:12:22 | 22:34:15 | 4:21:53 | node0290 (work1) |
| 17945655, four nodes, heterogeneous | 254 | 26 min | 18:13:22 | 22:37:50 | 4:24:28 | node0290 + node[0385,0398,0410] (work1+interact) |

| Run | Wait | Run | Time to solution | CPU-hours |
|---|---|---|---|---|
| auto, job 8 (measured) | 4:21:53 | 1,568 s | 4:48:01 | 87.1 |
| static, one node, 62 (measured) | 4:21:53 | 2,634 s | 5:05:47 | 46.8 |
| static, four nodes, 254 (predicted) | 4:24:28 | 934 s | 4:40:02 | 66.4 |

- The pattern of the first sample repeated: the one-node probe started
  first, the four-node probe 3 min 35 s later on the same A100 node after
  the first had left it, so the GPU node bound both waits and the three
  CPU nodes did not; the extra wait of the four-node job (2 min 35 s) is
  again under one backfill interval (180 s).
- Job 8 itself had waited 1 min 21 s two hours earlier (16:10): the wait
  for one A100 node moved from about one minute to over four hours within
  the afternoon.
- Queue-inclusive, auto trailed the predicted static four-node job by
  7 min 59 s (2.8%) at 31% more CPU-hours, because job 8's execution
  carried its slow hosts (1,568 s) while the static prediction assumes the
  model's 18.4 ms at 254. Against job 7's clean run the same probes give a
  tie again (4:38:52 against 4:38:51; `queue_report.py` on
  `e3_17836576`). Against the one-node static job auto was 1.06x faster:
  with a 4 h 22 min wait the execution is 10% of the time to solution.
- The manuscript's queue table (Table 7) now has both samples, a Run
  column, and the text says "within 3%" over two samples; `audit_tables.py`
  reads `SURVEYS` (survey directory, run) pairs; the audit passes.

**E3's eighth job: the replacement path ran twice; the first replacement
restored the clean cycle, the second took a node of the same kind and the
excess recurred. Owner decision the same day: a comm excess blames the
node class, not the host (implemented below; not yet run).**
- **Eighth job (17936183, commit 38844835: the `mscouple` code of dcb513fc,
  policy P6; submitted 16:10, waited 1 min 21 s).** node0280 (Xeon 8358,
  one A100), the same inputs and baseline; results in
  `cluster/results/e3_17936183/`. Both runs rc 0, no failed or retried
  segment, no error lines, atom counts unchanged. **Auto 1,568 s against
  2,634 s static at 62: 1.68x** (87.1 against 46.8 CPU-hours, 1.36 against
  0.73 node-hours). The pool held five whole idle nodes at the start
  (node0422, node0426, node0427, node0611, node0612) and 218 spare-core
  nodes. Every satellite started 151-171 s after sbatch (job 7: 7-21 s),
  the whole-node plan and its spare-core alternative in the same scheduler
  pass each time, the whole node kept.

  | seg | md | hosts added | cycle ms | Pair mean/max | Comm | outcome |
  |---|---|---|---|---|---|---|
  | 01 | 62 | (base node0280) | 49.7 | 41.0/43.9 | 6.3 | 62 -> 126 at cycle 4,144, 24.9 ms predicted |
  | 02 | 126 | node0422 (EPYC 7713P, whole) | 37.9 | 23.0/32.8 | 10.7 | comm excess at window 9: replaced |
  | 03 | 126 | node0426 (Xeon 8358, whole) | 29.0 | 19.4/24.4 | 7.4 | replacement clean; 126 -> 242 at cycle 15,176, 17.8 ms predicted |
  | 04 | 242 | node0427 (8358) + node0611 (EPYC 7543), one satellite | 23.5 | 10.0/12.5 | 8.9 | comm excess at window 9: both replaced |
  | 05 | 242 | node0612 (EPYC 7543, whole) + node0451 (Genoa, 64 spare) | 26.4 | 9.8/12.8 | 9.9 | excess again: blame refuted, held to the end |

  Job 7's clean 242 ran at 17.5 ms (Pair 9.8/12.9, Comm 4.5). The two
  excesses: 38.30 ms measured against 24.88 ms predicted with the rest of
  the cycle 8.45 -> 15.63 ms (7.18 of the 13.42 ms miss outside Pair),
  gain 478 s against 10.7 s transition plus 41.8 s deferred; 23.39 against
  17.82 ms, rest 10.15 -> 13.55 ms (3.41 of 5.56 ms), gain 132 s against
  27.4 + 28.3 s. The replacement acquisitions took 167 and 157 s. The
  verification of the second replacement found 26.04 ms against the same
  17.82 ms prediction, rest 10.15 -> 16.31 ms (`comm_excess_again`), so the
  controller set `_blame_refuted` (the rule: the same excess on other hosts
  means the hosts were not the cause) and kept the measurement; the fit
  through a slow 242 then picked 190-196 with a gain of 12-17 s against the
  27.4 s transition and held for 600 windows. One 17 s stall near cycle
  31,000 hit every host's windows (the periodic node event of earlier
  jobs; the static run shows one 26 min later). Transitions 3.3, 10.7,
  11.9, 27.4 and 19.7 s (73 s, 4.7% of the wall; 32 s of it the two
  replacements).
- **What it shows.** The mechanism works end to end on the cluster: the
  blame, the acquisition while the run goes on, the relaunch of the same
  count on the replacement, the blamed satellite cancelled at the
  boundary, the segment set aside and the count verified again. The first
  replacement paid: 126 ranks from 37.9 to 29.0 ms (job 6's clean 126:
  29.3), about 55 s saved over the 6,190 exchanges 126 ranks ran after it
  for an 11.9 s transition. The second did not: the pool's best fit took
  node0612, the other EPYC 7543 node of the same procurement
  (`sphase2024b`) as node0611, and the excess recurred. Blame by host
  cannot see that, and the refutation rule then reads the recurrence as
  the count's fault. The blame also took node0427, a clean 8358 whose
  class ran in the segment before, because it shared node0611's
  satellite.
- **The slow hosts so far.** node0611 (EPYC 7543): every segment it was in,
  jobs 5, 6 and 8 (Comm +3.7 to +4.8 ms against the clean median at the
  count, Pair within 0.8 ms). node0612 (EPYC 7543, same features): its one
  segment, Comm +4.7 ms (shared with node0451, a Genoa node; job 7's Genoa
  node0468 ran clean, 14 ranks). node0422 (EPYC 7713P): a different
  signature, Pair max 32.8 against 24.4 ms clean (slower cores; the rest of
  the cycle rises as the others wait). Every Xeon 8358/8360Y node so far
  ran clean. The 7543 cause is still unknown (transport not logged).
  Counted against clean cycles at the same counts (seg03's 29.0 at 126,
  job 7's 17.5 at 242), the slow segments cost about 330 s and the two
  replacements 32 s of transitions: about 1,200 s (2.2x) had every host
  been clean, a model estimate.
- **The class rule (owner, 2026-10-22), as implemented.** `elastic.py`:
  `node_class(fields)` = core layout plus the node's active features
  (`2x32x1:chip_type_7543,...,sphase2024b`); every scan records the class
  of every node it reads (the base job's too); `Pool.mark_class` excludes a
  class from every later offer and names the other nodes of it the scans
  saw; `Pool.class_text` describes a class by its layout and the features
  the reference classes do not all carry. `manager.replacement_ready`: of
  the hosts the boundary added, those whose class no host of the segment
  before carries (base nodes and the satellites `previous_launched_on`
  names) are blamed with their class; the others are spared, unmarked;
  when no added host brings a new class, every added host is blamed as a
  host (the rule before). Satellites holding a blamed host are released at
  the boundary (a spared host leaves with its satellite, may be offered
  again later); satellites with only spared hosts are kept, so the
  replacement asks only for the blamed satellites' slots. Records:
  `comm_excess` now carries `blamed_hosts`, `spared_hosts`, `classes`,
  `class_nodes`; `e3_report.py` prints them (older records print as
  before). The controller is unchanged (its refutation stays: an excess
  that recurs on other classes still refutes the blame for the run).
  Generic: a site without node features gets classes by core layout, so a
  host of the base node's layout falls back to host blame. Limits: a
  refuted blame leaves its classes excluded; a boundary that adds two new
  classes blames both.
- **Checks.** 433 unit tests pass unchanged (no new tests, owner rule). An
  ad-hoc run of job 8's two blames through the real `Manager` and
  `SlurmPool`, with `scontrol -o show node` built from the job's
  `satellite_nodes.txt` (scratchpad script, not kept): seg02 blames node0422
  and its class (`chip_manufacturer_amd, chip_type_7713p, cpu_gen_milan,
  sphase2022a` against the base); seg04 blames node0611 and its class,
  passes over node0612, spares node0427, releases the shared satellite and
  offers node0427 again after the release. `e3_replay.py` did not know
  replacement records (a consult line logged twice, a `replaced` record
  without a consult); fixed: job 8 replays exactly, 110 consults, 108 as
  the run decided and 2 with other numbers, both replacements and the
  refutation included; jobs 4 and 7 replay as before (job 7 202/209). The
  replay covers the controller only, so it cannot show the class rule.
- **What job 8 would have done under the class rule.** At seg04 the
  replacement would have excluded node0612 (class 7543) and node0422
  (class 7713P, blamed at seg02), leaving no whole idle node: spare cores
  of other nodes (the plan's alternative was node0460 and node0447). Their
  cycle is not known.
- **Docs.** `cluster/README.md` section 8 and the `e3.sh` header name job 8
  and the class rule; the manuscript (gitignored) has run 8 (below).
- **Manuscript (`manuscript/`, 2026-10-22 evening): eight runs.**
  `audit_tables.py` and `make_figures.py` read run 8 (P6, revision
  38844835); the slow-host pool is now node0611, node0612 and node0422 (six
  segments, runs 5, 6 and 8); a replacement's acquisition is not counted as
  a growth's. Pooled clean fit 2801/n + 6.1 ms (was 2808/n + 6.0), within
  5% from 62 to 242, 14% high at 286; balance 700-1,100 ranks; transitions
  0.6-4.7% of the wall; first steps onto a slow host 44-52% optimistic;
  the discussion describes the replacement path as run and the class rule
  as not yet run. All six typeset tables pass the audit; the PDF builds
  (27 pages).

**The static jobs' queue wait, first measured: in one sample the static
four-node job tied auto in time to solution (1:01:42 against 1:01:52), and
auto beat the one-node static job 1.44x (1:01:52 against 1:28:59).** The
survey ran on the login node at 17:03 on 2026-10-21, after E3's seventh job
and with no E3 job queued (`queue_survey.sh` on `cluster/results/e3_17836576`,
the heterogeneous form of 628dc89f; `cluster/results/queue_20261021_170341/`;
the report read sacct at 00:32 on 2026-10-22). Its two probes asked what the
static jobs would and exited as soon as they started:

| Probe | md ranks | Limit | Wait | Nodes (partition) |
|---|---|---|---|---|
| 17856456, one node | 62 | 57 min | 0:44:53 | node0377 (work1) |
| 17857113, four nodes, heterogeneous | 254 | 25 min | 0:47:19 | node0377 + node[0461,0463,0467] (work1+interact) |

The one-node probe stands for the auto job (whose limit must hold the run
should it never grow) and the one-node static job alike. Time to solution,
wait plus run, of E3's 50,000 exchanges, with job 7's measured runs and the
four-node run predicted from job 7's fit (md(n) = 3175/n + 4.51 ms, 17.0 ms
at 254 ranks, plus the 13 s outside the static run's steady cycles):

| Run | Wait | Run | Time to solution | Allocated CPU-hours |
|---|---|---|---|---|
| auto, 62 -> 126 -> 242 (measured) | 0:44:53 | 1,019 s | 1:01:52 | 61.5 |
| static, one node, 62 (measured) | 0:44:53 | 2,646 s | 1:28:59 | 47.0 |
| static, four nodes, 254 (predicted) | 0:47:19 | 863 s | 1:01:42 | 61.4 |

- **The queue charged the four-node job 2 min 26 s more than the one-node
  job**, less than one backfill interval (`bf_interval=180` in
  `scheduler.txt`; Slurm starts a heterogeneous job only in a backfill
  cycle). Both probes started on the same A100 node, node0377: the one-node
  probe at about 17:50:34, the four-node probe at about 17:54:00, 3 min 26 s
  later, after the first had exited. The start order indicates that the A100
  node bound both waits and the 3 x 64 cores of the CPU part did not;
  without the one-node probe competing for that node the four-node job
  might have started sooner. Palmetto's submit filter put the CPU part in
  `interact`: the same nodes and priority tier, its partition factor worth
  at most 1,000 priority points against fair share's 300,000, so it waited
  about as it would in `work1` (cluster/README.md).
- **The static job finishes 10 s sooner: a tie.** The 10 s equal the fit's
  miss at the neighbouring count (17.63 ms predicted at 242 where job 7
  measured 17.45, 0.18 ms or 9 s over the run). The cost is equal too: 4 x
  64 cores for 863 s is 61.4 CPU-hours against auto's 61.5. In this sample
  growth won no time over the static job at the count it reached, which a
  user would have had to name in advance; it won 27 min over the one-node
  job a user submits without that knowledge.
- **What one sample does not settle.**
  - The time of day. Job 7 waited 1 h 55 min for the same node type
    earlier the same day (its 2 h 45 min limit holds two runs), and jobs 1-4
    waited 3 h 54 min to 8 h 40 min. At job 7's start the satellite pool held
    no whole idle node and no node with 64 spare cores (largest 59); the pool
    leaves out nodes with a free GPU and nodes off either of the base job's
    fabrics, which a static job may use, so whether a static four-node job
    could have started then is not known.
  - Larger static jobs. Only four nodes were probed. The fit makes larger
    static jobs faster still (446 md ranks on seven nodes about 11.6 ms; the
    GPU's 10.26 ms near nine nodes), so if their waits also stay near the
    one-node wait the best static job beats auto by several minutes; those
    run times extrapolate the fit 1.8-2.4x beyond its largest count, the step
    the controller itself declined at 434 (Status 2026-10-21).
  - The static run time. No static run beyond one node has been measured;
    863 s is the fit's prediction at a count the runs never used. A measured
    static four-node run would close the comparison the manuscript names as
    missing (its Discussion). It must be a heterogeneous job, and
    `mscouple/allocation.py` reads only the plain Slurm variables, not a
    heterogeneous job's `_HET_GROUP_` ones, so it needs that support or a
    launch outside `mscouple`.
- **The manuscript (updated later the same day, below)** said no queue measurement exists for
  the static reservation; one now does, and it shows no queue-inclusive
  advantage over the static job at the count reached. What the evidence
  supports: auto reached the static four-node job's time to solution at the
  same allocated CPU-hours without being told the count, and finished 1.44x
  sooner than the one-node static job queue-inclusive, in one queue sample.
- Run 7's satellites (17843613 and 17843849) ran in `work1` (sacct's
  Partition, read 2026-10-22), so their starts 7 and 21 s after sbatch owe
  nothing to `interact`'s partition factor; the submit filter moves only
  the later, script-less parts of a heterogeneous job.
- **Manuscript updated (2026-10-22, `manuscript/`, gitignored) to the
  seven runs, the slow host and the P6 check, and the queue survey.**
  `audit_tables.py` now reads runs 1-7, pools the three slow-host segments
  (host node0611, runs 5 and 6) separately (Table 3 of the paper: Comm
  4.1-4.8 ms above the clean median at the same count, Pair within 0.8 ms),
  fits a/n + b over the clean production points (2808/n + 6.0 ms, within 5%
  from 62 to 242, 13% high at 286) and audits the queue table against the
  survey's `probes.tsv` and `sacct.txt` through `cluster/queue_report.py`;
  `make_figures.py` draws the seven runs with open markers for the
  slow-host segments. Headline numbers: 1.34-2.60x over seven runs, 70-92%
  of wall time at the final rate, CPU-hours -3% to +92%, clean first steps
  12-18% optimistic, fitted-floor steps within 5% on clean whole nodes and
  -8%, +28%, -18% in runs 5-7 (a two-point floor inherits whatever
  distinguished the two segments' hosts), run 7's 434 step declined at the
  identification limit of three counts; the replacement path and a measured
  static multi-node execution are named as unrun. Three citation keys the
  manual bibliography rename had missed (`trott2022kokkos`,
  `lin2011rightsizing`, `e2007`) now match `references.bib`.

## Status 2026-10-21

**E3's fifth and sixth jobs, one slow node, and the rule it leads to
(owner, 2026-10-21): a host whose segment shows a comm excess is
blacklisted and replaced. Implemented; all 433 unit tests pass; replayed
on the five jobs; run on the cluster as the seventh job (below): no slow
node was offered, the rule stayed silent, and the run finished 2.60x
faster, the fastest E3 run so far.**
- **Fifth job (17788096, commit 493c2fac: job 4's controller and manager;
  submitted before 871708ae).** node0373 (Xeon 8358, one A100), the same
  inputs and baseline; results in `cluster/results/e3_17788096/`. Both runs
  rc 0, no failed or retried segment, no error lines, atom counts unchanged;
  the job waited 16 min in the queue. **Auto 1,555 s against 2,582 s static
  at 62: 1.66x** (81.0 against 45.9 CPU-hours). 62 (50.0 ms) -> 126 at cycle
  1,461 (35.9 ms; node0611, a whole idle node, started 18 s after sbatch)
  -> 190 at cycle 4,583 (28.7 ms; node0423, 5 s), then held for 45,400
  exchanges: 256 predicted 9.6% faster with a negative lower bound
  (quantile 3.88 at two between-segment degrees of freedom; the between
  scatter is 0.008 ms, so the bound is the extrapolation term).
- **Sixth job (17804470, commit 871708ae: the first cluster run of the
  multi-node step).** node0372; results in `cluster/results/e3_17804470/`;
  both runs healthy as above; the job waited 1 h 20 min. **Auto 1,366 s
  against 2,575 s: 1.88x** (87.8 against 45.8 CPU-hours). 62 -> 126 at
  cycle 1,174 (29.3 ms; node0427) -> 242 at cycle 3,976 (24.8 ms): the
  boundary took two whole idle nodes in one acquisition (node0611 64 and
  nodegbf2 56 slots, started 13.2 s after sbatch; the 116-slot spare-core
  alternative cancelled), which is what the commit was for. Held at 242 for
  884 windows: measured 24.8 ms against 19.4 ms predicted, the three-count
  fit took the miss as rollover (a/n + b + c h(n), c = 1.12, se 0.18) and
  picked 209-238 within the noise; 434 was never a pick.
- **Diagnosis: node0611 (AMD EPYC 7543 Milan, 512 GB) slows every segment
  it is in, in the Comm timer.** At 126: 28.6-29.3 ms on two Icelake nodes
  (jobs 4 and 6; Comm 7.2-7.3, Pair 19.2-19.4 ms) against 36.0 ms with
  node0611 (job 5; Comm 12.2, Pair 19.2). At 190: 20.3 ms (job 4; Comm 5.6,
  Pair 12.5) against 28.7 ms with it (job 5; Comm 9.8, Pair 13.2). At 242:
  17.0 ms (job 4; Comm 6.0, Pair 9.0) against 24.8 ms with it and nodegbf2
  (job 6; Comm 9.3, Pair 10.2). The per-rank Pair time is the same on every
  node type, so it is not the node's compute; the per-host solver means are
  uniform (the steps synchronize), so the host cannot be read from them;
  the processor grids are the same (7x6x3, 19x5x2, 11x11x2); no MPI, UCX
  or launch warning in any log, and the transport is not logged.
  Hypothesis, not verified: the traffic to node0611 takes a slower path
  (TCP over 25 GbE rather than HDR), or its HCA differs. Both jobs lower
  the cycle at every step, but their counts lie 29-44% above the pooled
  fit 2809/n + 5.6 ms (the manuscript's clean counts are within 10%);
  neither job is in the manuscript, which reports four runs.
- **The rule, as implemented.** Controller: each monitor window carries
  the Pair and Comm timers (P0.10) into the regime, and `previous_regime`
  keeps them. At the verification of a growth that stood (`_verify`),
  `_comm_excess` compares the cycle at the new count with the cycle the
  decision predicted (`t_pick_ms`, carried into the pending verification
  with the saving's error) and the rest of the cycle (cycle minus Pair)
  over the matched windows before and after the change: an excess is a
  significant miss, a significant rise of the rest, and a rise of at least
  half the miss (clean steps: the rest moves by at most 2.5% at the 1 -> 2
  node step, 6% of that step's prior miss; jobs 5 and 6: 69-83%). The
  count is then relaunched on other hosts (action `replace`, the choice
  the count running) when the miss, at its lower bound over the exchanges
  left, repays the transition and the acquisition's deferred saving (the
  gain gate without the lazy wait: the verification's matched windows
  were run at the slow cycle already); otherwise the measurement stands,
  recorded (`comm_excess`, replacement "does not pay"). Once the manager
  has replaced the hosts (`replace_hosts`), the segment's observations and
  closed regimes leave the model at the next consult, no window of it is
  paired across a boundary (a same-count pair with it would read as
  drift), and the count is measured again on the replacement, verified
  against the segment before the change as the change itself was; the
  same excess there refutes the blame for the run (`comm_excess_again`:
  the measurement stands, no further replacement), a clean one is recorded
  (`replacement_clean`). Manager: on `replace`, `replacement_ready` blames
  the satellites this boundary added (`launched_on` less the previous
  segment's; the hosts held before were measured in the segment before),
  marks their hosts in the pool (`Pool.mark`: never offered again),
  acquires the same number of slots anew (whole idle nodes by best fit,
  else spare cores) while the run goes on, and places the stop;
  `finish_replacement` at the boundary cancels the blamed satellites
  (`Pool.blacklist`, now worded for either cause) and relaunches the count
  on the replacement. With no satellite added at the boundary, or fewer
  slots granted than the blamed hosts held, the measurement stands
  (`replacement_refused`; the hosts stay marked). Events `comm_excess`,
  `grow` (replacement true, the slots replaced) and `replaced` in
  segments.jsonl; `e3_report.py` prints them. One existing test adapted:
  none (433 pass unchanged).
- **Replayed (`e3_replay.py`, exact mode).** Jobs 2-4 decide at every
  consult as 871708ae does (no line of difference), so the rule is silent
  on clean runs. Job 5: at seg02 window 13 (cycle 1,941, 480 cycles into
  the segment) `replace`: 62 -> 126 measured 35.43 ms against 25.02 ms
  predicted, 7.78 of the 10.40 ms miss outside the pair compute. Job 6: at
  seg03 window 9 (cycle 4,444, 470 cycles in) `replace`: 126 -> 242
  measured 23.82 ms against 19.40 ms, 3.30 of 4.42 ms outside. The replay
  cannot confirm a replacement (its manager acquires nothing), so after
  the first `replace` it keeps deciding `replace` to the segment's end.
  Not measured: a replacement end to end on the cluster (the acquisition,
  the relaunch, the second verification); the rerun tests it if a slow
  node is offered again, else the multi-node step on clean nodes.
- **Seventh job (17836576, commit dcb513fc: the rule above, the owner's
  rerun).** node0287 (Xeon 8358, one A100), the same inputs and baseline;
  results in `cluster/results/e3_17836576/`. Both runs rc 0, no failed or
  retried segment, no error lines, atom counts unchanged; the job waited
  1 h 55 min. **Auto 1,019 s against 2,646 s static at 62: 2.60x** (61.5
  against 47.0 CPU-hours, 0.96 against 0.73 node-hours), the fastest E3 run
  so far (job 3: 997 s, 2.56x). No whole idle node existed, so both steps
  took spare cores: 62 (54.1 ms) -> 126 at cycle 1,250 (31.8 ms; 64 slots
  on node0283 50 and node0468 14, a 192-core Genoa node, started 7 s after
  sbatch) -> 242 at cycle 4,471 (17.5 ms; 116 slots on node0290 50,
  node0404 50 and node0407 16 in one acquisition, 21 s): the multi-node
  step over spare cores of three nodes, six hosts in all. node0611 was not
  offered. The rule evaluated both verifications and declined: 62 -> 126
  missed its prediction by 3.9 ms (30.95 against 27.05 ms, the zero-floor
  prior's first step) with the rest of the cycle unchanged (12.46 -> 12.40
  ms; Comm 6.18 -> 6.26), and 126 -> 242 came in 3.7 ms faster than
  predicted (17.45 against 21.19) with the rest down 5.5 ms (Comm 6.82 ->
  4.48); no host blamed, nothing replaced. A real-run check that the
  attribution is silent on clean steps, the first step's prior miss
  included, which lies entirely in the compute.
- **Held at 242 for 963 windows: 434 at the edge of the gate.** 434 was
  predicted 29% faster (12.7 against 17.8 ms) throughout. With one
  between-segment degree of freedom (the null pair) the quantile was
  5.5-11.3 and the lower bound -3.6 to -13.7 ms (windows 11-201); a regime
  change up at window 212 (17.26 -> 17.9 ms, +3.6%: the spare cores share
  their nodes with other users' jobs) closed a 200-window regime, gave the
  pool its second degree of freedom (quantile 2.7-2.9) and the lower bound
  +1.1-1.3 ms (gain 36-45 s against 32 s required), so the lazy regret
  accrued, 15.4 -> 21.2 s of the 30.4 s transition by window 289; the
  later consults put the bound back below zero (-0.8 to -0.9 ms at
  windows 896-944) and the run ended at 242. The three-count fit (a 3175
  +- 284, b 4.5 +- 2.3 ms, c -0.75 +- 0.17) extrapolated 1.8x beyond the
  largest count carries about 2 ms of error at 434, 12% of the cycle,
  against a 5.1 ms predicted saving: the identification limit of three
  points under the measured drift, not the slow-node effect. The
  closed-loop replay of jobs 2-4 (Status 2026-10-20), which modelled 242
  and 434 without a rollover term or drift, predicted the 434 step; the
  first real run with clean nodes did not take it.
- The base node ran 3% slower than the other jobs' (static 52.7 against
  50.6-51.5 ms at 62, the accelerator 10.7 against 9.6-9.8 ms; no foreign
  load inside the job), so the within-job comparison stands while the
  absolute cycles are 3% high; at 242 the Pair time was 10% above job 4's
  (spare cores of nodes other users' jobs share) and the Comm time 25%
  below it (4.5 against 6.0 ms).
- Exact replay with the code it ran: 202 of 209 consults as the run
  decided (107 exactly, 95 with other numbers); the seven others are
  seg02 windows 60-66, where the replay's transition cost (23.5 s) lets
  the lazy gate open seven windows before the run's measured 26.2 s did.
  No `replace` in the replay. E3 stands at seven runs, 1.34-2.60x; the
  manuscript reports four. The replacement path (the acquisition, the
  relaunch, the second verification) is still unrun on the cluster: it
  needs a slow node to be offered.

## Status 2026-10-20

**Owner, 2026-10-20: growth may take several nodes in one boundary; the
lazy gate stays; the two smaller defects of Status 2026-10-19 are fixed.**
Implemented on the desktop; all 433 unit tests pass (one test, which
encoded the one-node rule, adapted: it now expects the three-node step
126 -> 222 inside the trust region), as does the Couette acceptance test.
Not yet run on the cluster.
- **Multi-node steps.** `controller._pool` no longer keeps only the first
  candidate above the slots held (nor, without candidates, held +
  node_slots): every whole node's candidate inside the trust region (from
  n_min / 2 to twice the largest count measured) competes, and the pick is
  the fastest eligible count as before, priced as a launch onto its own node
  count and passing the same gain and lazy gates. The grid already offers
  one count per node band above the slots held, and the pool's acquire
  already plans several nodes (whole idle nodes by best fit, else spare
  cores); the manager asks for the pick less the slots held, as before.
- **Node counts per candidate (fixes the held-node sizing).** The manager
  passes `new_nodes` as a {count: node count} mapping (`manager.nodes_for`):
  a count the slots held place runs on the first held nodes it fills, in
  the hostfile's order and at their own sizes; a count beyond them adds the
  hosts the pool's plan for the rest would take now. The controller prices
  both cases from it (`mapped_nodes`), so job 3's 190 -> 286 onto the
  192-core satellite already held is a 3-node launch, not the 5-node one
  `held_nodes_for` assumed (27.1 s priced, 10.4 s measured). An integer
  `new_nodes` (an older manager, the test fakes) keeps its old meaning,
  extended by a node per further band.
- **CUSUM scale robust to bursts.** When the CUSUM arms, its scale and the
  autocorrelation behind its span come from the regime with each window
  farther than CUSUM_H robust scatters from the median put at the median
  (`_without_bursts`): the clip at CUSUM_H / 2 already treats such a window
  as an excursion. At job 3's arming point (seg04, window 140, the burst in
  the regime) the scale is 0.447 ms instead of 22.8 ms; 122 of the 136
  retained E0/E3 segments have no window that far out and are unchanged,
  the other 14 are the node bursts (and four E0 segments with 1-7 such
  windows).
- **`cluster/e3_replay.py`**, the replay kept as a tool (owner: keep it if
  it serves this step). Exact mode replays every consult of a run's
  manager.log through a given code and compares each decision; with the
  code each run ran, job 4 decides as it did at all 342 consults (51
  records) and job 3 at 116 of 120, the other four holds with numbers that
  differ in the third digit (the consult saw a window more or less). The
  closed loop, with job 4's own code, reproduces its path, its decisions at
  the same windows and 1,155.0 s against the 1,156 s measured.
- **What the new rules would do (closed loop on each job's telemetry; 242
  and 434 modelled where the job never ran them, from its last a/n + b fit
  and the accelerator's busy time as a floor; acquisitions the job's own,
  then their median; grants the slots asked, on whole nodes).** Jobs 2, 3
  and 4 all go 62 -> 126 -> 242 -> 434, three boundaries, 434 reached at
  cycle 17,700-24,300: about 978 s (2.66x, against 2.05x as run), 924 s
  (2.76x, against 2.56x) and 965 s (2.66x, against 2.22x; 957 s without the
  node burst). Exact replays on the new code show where: each run would
  have left its path at 126, moving to 242 at window 49 (job 4) and 33 (job
  3), where the runs went to 190 at windows 52 and 34. From 242 the trust
  region (484) admits 286, 338 and 434, and the model predicts 434 the
  fastest (balance point about 790), so the step skips the 374 the owner
  named for one node per boundary. Not measured: md at 434 on seven nodes
  (the z split, mixed CPU types), and whether multi-node acquisitions start
  as promptly as the one-node ones did.

## Status 2026-10-19

**E3, fourth job (17626096, commit 29be61d2: the start-up segment out of the
drift pool; clean checkout).** node0291 (64-core Xeon 8358, one A100), same
inputs and baseline; results in `cluster/results/e3_17626096/`. Both runs rc
0, no failed or retried segment, no error lines, atom counts unchanged; no
dangerous builds where LAMMPS printed its neighbor summary, which the auto
run's seg00-seg03 do not (a segment stopped at a boundary prints none; the
reports now say so). The job waited 4 h 06 min in the queue.
- **Auto 1,156 s against 2,568 s static at 62: 2.22x faster** (59.9 against
  45.6 CPU-hours). Segments: 62 to cycle 3,744 (50.5 ms), 126 to 9,908
  (28.6 ms; node0425, a whole idle node), 190 to 18,088 (20.2 ms; 64 spare
  cores of node0511, a 192-core EPYC 9654), 242 to the end (17.0 ms; 52 spare
  cores of node0110, a 96-core EPYC 9475F). Transitions 4.0, 10.0, 17.8 and
  15.8 s; acquisitions 132.9 s (the whole node and its spare-core
  alternative started the same second), 116.3 s and 13.2 s.
- **The drift change did not engage.** It leaves the start-up segment out
  of the drift pool only when the null relaunch measures a step beyond the
  matched windows' noise; here the step was -0.5% against a bound of 3.1%
  (the null relaunch came at cycle 262, after most of the start-up
  transient; jobs 2 and 3: -3.4% and -3.0% against 1.1% and 2.0%, which it
  would have dropped). The controller before the change (171565ec) replays
  all 51 of this job's decision records identically. So the quantile at 242
  was low, 2.0-3.7 over all consults (8.7-12.5 in job 3 at 286), because
  this start-up was clean, not because of the change. On job 3's telemetry
  the current controller moves 286 -> 374 at seg04 window 140 (replay).
- **Why it ended at 242.** An offline replay of the real controller on this
  job's telemetry reproduced all 51 decision records field for field and
  all 341 consult reasons in manager.log; the analysis below rests on it
  and on the records, each number checked by a second, adversarial pass.
  The pool before the run had one whole idle node (node0425) and spare
  cores elsewhere, so each spare-core grant was exactly the slots asked
  (held = pick), every step lay beyond the slots held, and each paid an
  acquisition and the lazy gate. Growth goes one node band (64 slots) per
  step (`grid.py` keeps one count per band above the held count;
  `controller.py` offers only the first). The lazy gate waits about
  transition / saving exchanges at the count, so the wait grows as the
  steps' savings shrink: 1,060, 2,028 and 7,473 exchanges, of which 620,
  1,599 and 7,003 came after the first eligible consult (the last 143 s of
  wall at 190). 242 started at cycle 18,088; the step to 286 (+44 ranks, model
  saving 1.75 ms) needed both its lazy regret (19.7 s, about 11,300
  exchanges) and its gain gate (lower-bound saving over the exchanges left
  above 19.7 s plus the deferred saving), which together need at least
  about 32,350 exchanges at 242, and 31,912 were left. Job 3's pool had two
  192-core idle nodes: its second satellite gave 192 slots, so 190 -> 286
  lay inside the slots held, the lazy gate was waived and no acquisition
  was needed. Both jobs reached 190's first eligible consult about 413 s
  into the run; the whole 159 s difference comes after it.
- **Where the 1,156 s went.** 847.8 s is 50,000 exchanges at 242's
  16.96 ms; 224.5 s is the exchanges run at 62, 126 and 190 before 242
  (valued against 242: acquisitions 137.8 s, lazy waits 62.5 s, start-up
  and verification 21.6 s, stop placement 2.7 s); 47.7 s transitions;
  27.5 s above the segments' medians; about 7 s start-up.
- **A node-local 30-minute event.** Windows 101-107 of seg04 (cycles
  24,048-24,460) ran 1.35-5.4x slower on all four hosts, 16.6 s in all.
  Job 3's seg04 had a burst of the same shape at the same minute and second
  past the hour, six hours apart; node0425 is the only node the two runs
  share, and both times it was a whole node with every core running md.
  Every base node shows its own event every 30 minutes at a fixed phase
  (13-26 s long; 5-6.6 s lost per event in the static runs, about 1.6 s on
  a node with three idle cores). Not mscouple's doing; what it is (a health
  check, a monitoring agent) is not in the record, since the load sampler
  covers only the base node. It changed no decision here. In job 3 the
  burst fell into an unarmed CUSUM backoff, entered the regime and raised
  the CUSUM's scale from about 0.5 ms to 23.1 ms (45-50x), so the detector
  stayed blind for the rest of that segment.
- **Counterfactuals** (the replay's closed loop: recorded telemetry for the
  counts the run measured, the a/n + b model for the others; everything
  after the first counterfactual move is a model estimate). Lazy gate off:
  62 -> 126 -> 190 -> 242 -> 286 -> 338 in about 1,018-1,052 s
  (2.44-2.52x), still short of 374: 338 -> 374 is predicted 0.71 ms (5%)
  faster, 23.8 s over the exchanges left against at least 25.7 s required.
  Every step at its first eligibility, path unchanged: 1,093 s (2.35x).
  Without the event: 1,139 s (2.25x). A static run at 242 from the start
  would take about 855-859 s on four nodes (3.0x), if they came without a
  wait. Job 3 with the lazy gate off would have gone 190 -> 374 directly
  (the gated 374 beats the free 286), about 880-980 s (2.6-2.9x; 374 never
  measured).
- **What reaching 374 within 50,000 exchanges needs.** Under the present
  rules it depends on the pool: a whole idle node larger than one band, as
  in job 3. Options for the owner (on 2026-10-20 the owner chose (a) and
  kept the lazy gate; Status 2026-10-20): (a) a growth step that
  spans several node bands in one acquisition when the gain gate passes for
  the larger count (the trust region caps a pick at twice the largest
  measured count); (b) a lighter lazy gate for growth beyond the slots
  held; the replay cannot show its cost, early moves on young telemetry
  that fail verification (126 measured 12.6% slower than predicted); (c)
  charging the acquisitions' measured central time instead of the slowest
  (132.9 s): in the replay, the median (116 s) or mean (87 s) changes no
  decision here; only a charge below about 70 s would have moved 242 -> 286,
  near cycle 29,500, for roughly 10 s (model). The satellites' start times
  do not follow their kind: whole and spare-core satellites asked together
  started in the same second each time.
- **Smaller findings** (the first two fixed 2026-10-20). `held_nodes_for` sizes held nodes at node_slots
  each, so a move onto a large satellite already held is priced as a launch
  onto more nodes than it uses (job 3: 190 -> 286 priced as a 5-node launch,
  27.1 s; it stayed on 3 nodes and took 10.4 s); it overprices, and changed
  no decision. A burst during a CUSUM backoff blinds the detector (above).
  The node-load sampler does not run on satellites.
- **The four jobs side by side** (each against a static run on its own
  node; the cluster's state differed each time):

  | Job | Code | Path | Auto | Static | Speedup | Queue wait |
  | --- | --- | --- | --- | --- | --- | --- |
  | 17472144 | c25ceb2b | 62 -> 126 (two whole nodes pending, then spare cores) | 2,150 s | 2,877 s at 60 | 1.34x (about 1.2x against 62) | 8 h 40 min |
  | 17525601 | 8ec587f6 | 62 -> 126 -> 190 (spare cores, no whole idle node) | 1,264 s | 2,597 s at 62 | 2.05x | 7 h 16 min |
  | 17600944 | 171565ec | 62 -> 126 -> 190 -> 286 (whole nodes, one of 192 cores) | 997 s | 2,550 s at 62 | 2.56x | 3 h 54 min |
  | 17626096 | 29be61d2 | 62 -> 126 -> 190 -> 242 (one whole node, then spare cores) | 1,156 s | 2,568 s at 62 | 2.22x | 4 h 06 min |

**Queue survey, first attempt (2026-10-19 13:07, login node).** It
submitted nothing: Palmetto refuses a QOS the user names ("A user-specified
QOS is not currently supported on Palmetto2"), and Slurm 26.05.4 refuses
`--gpus` below the node count ("--gpus < -N"; a job that is not
heterogeneous gets at least one GPU on every node). No single Slurm job
holds one GPU across k nodes; a heterogeneous job does: the GPU node, and
k - 1 CPU nodes started with it. `queue_survey.sh` now passes no QOS,
submits the k > 1 probes as heterogeneous jobs (the CPU part on the A100
node's InfiniBand, `interconnect_hdr`, since the site's own fabric
constraint applies to each part separately), asks by default for 1 and the
nodes a static run at the auto run's last count needs, and keeps the
scheduler's settings; `queue_report.py` reads a heterogeneous probe's parts
as one. Slurm starts a heterogeneous job only in a backfill cycle, all
parts at once (by default at most one attempt per cycle, at its end,
skipped when a state change cut the cycle short unless bf_continue is set;
`scheduler.txt` keeps the site's settings), so its wait may run longer
than a single job's would, a request Slurm cannot express. Palmetto 2 runs Slurm 26.05.4 (`scontrol show node` of the
satellites); its documentation neither describes nor forbids
heterogeneous jobs. A review of the rewrite (Slurm semantics against the
26.05.4 source, the report on synthetic sacct records, the reports on
every retained result; each finding reproduced by a second agent) found no
blocker or major defect; its minor findings are fixed: a probe still
pending is removed exactly 24 h after its submission (Slurm removes a job
once it could no longer end by its deadline, so the deadline adds the
probe's time limit); a probe sacct has not listed shows an unknown wait,
not a bound; waits across a daylight-saving change count their real
length; `--cancel` asks slurmctld (`scancel --state=PENDING`), not a saved
state; each part's partition and every part's pending reason show; a
repeated node count is probed once; and the reports' dangerous-build
coverage now keys on the summary of a segment's last run (E0's seg00 had
counted as checked through its uncoupled runs' summaries; its coupled run
stopped at the boundary). Whether Palmetto's job_submit treats the CPU
part, which reaches it without a batch script, as a batch job is not
known until a probe runs; a reroute would show in the report's partition
column.

## Status 2026-10-18

**E3, third job (17600944, commit 171565ec: the deferred-saving gate, the
whole-plus-spare requests and the three review rounds; clean checkout).**
node0275 (64-core Xeon 8358, one A100), same inputs and baseline; results
in `cluster/results/e3_17600944/`. Both runs rc 0, no failed or retried
segment, no dangerous builds, no error lines, atom counts unchanged.
- **Auto 997 s against 2,550 s static at 62: 2.56x faster** (64.7 against
  45.3 CPU-hours). Segments: 62 to cycle 3,864 (49.7 ms), 126 to 10,066
  (28.9 ms, two hosts), 190 to 10,596 (19.6 ms, three hosts), 286 to the end
  (14.0 ms, predicted 14.5; 62 + 64 on two Xeon 8358 nodes, 160 on a 192-core
  EPYC 9654 node). Transitions 3.7, 6.7, 16.3 and 10.4 s. md's solver time
  was equal on every host and the GPU peer active 8.8-10.2 ms, so md stayed
  the bottleneck.
- **Both acquisitions asked for a whole idle node and the spare-core
  alternative at once** (the scan found three whole idle nodes). Both times
  Slurm started the two in the same scheduling pass (sacct: the same start
  second), 135 and 138 s after sbatch; the whole node was kept and the
  alternative cancelled 2-3 s after it started, as the tie rule says
  (node0425, 64 cores, the node that stayed pending in the first job; then
  node0474, 192 cores, best fit's only cover). The ssh check took 1.6 s.
  Palmetto accepted `--time-min` again (42 and 22 min); no satellite pended
  or ended early, so neither the expected-start log nor an expiry boundary
  was exercised.
- **The gate.** 62 -> 126 was charged 26.3 s of transition plus 172 s of
  saving its 360 s bound defers (198 s required against 1,173 s). At 126
  the step to 190 required 26-31 s (16-21 s deferred of the measured 138 s)
  against 145-199 s predicted, so it was eligible at every consult and taken
  once the lazy regret reached the 10 s transition, at cycle 5,224; the old
  gate would have required 148 s, more than the 145 s predicted at that
  consult. 190 -> 286 needed no acquisition (node0474's 192 slots already
  held it) and was taken at the first stationary consult, 9 windows into
  the segment.
- **Why it held at 286.** The step to 374 was predicted 2.2-2.3 ms (16%)
  faster, but with a quantile of 10.6-12.3 its lower bound stayed between
  -1.3 and 0.13 ms ("within the noise"). The quantile is the drift-aware
  one: the between-segment variance has one degree of freedom (the null
  relaunch pair) for the whole run, since no other same-count relaunch
  happens. At the point estimate the step would have gained about 2.2 ms
  over some 35,000 exchanges against a 22 s transition, roughly 50 s (5%).
- **The z split again.** 286 = 13x11x2: Pair max/avg 1.36 (0.056 / 0.041 s
  per chunk), against 1.08 at 62 = 31x2x1; part of it may be the mixed CPU
  types on one decomposition.
- **The three jobs side by side** (each against a static run on its own
  node; the cluster's state differed each time):

  | Job | Code | Path | Auto | Static | Speedup |
  | --- | --- | --- | --- | --- | --- |
  | 17472144 | c25ceb2b | 62 -> 126 (two whole nodes pending, then spare cores) | 2,150 s | 2,877 s at 60 | 1.34x (about 1.2x against 62) |
  | 17525601 | 8ec587f6 | 62 -> 126 -> 190 (spare cores, no whole idle node) | 1,264 s | 2,597 s at 62 | 2.05x |
  | 17600944 | 171565ec | 62 -> 126 -> 190 -> 286 (whole nodes) | 997 s | 2,550 s at 62 | 2.56x |

  The third job's gain over the second has two parts: the new gate took
  190 early (the old one would have held it, as in the second job), and a
  192-core whole node made 286 free of any acquisition.

**Owner, 2026-10-18: the run should reach 374.** The hold at 286 came from
the start-up segment, an open E0 finding ("First segment slower"): seg00
builds the system in-process and runs slower than any relaunch at the same
count (E3: the null relaunch's matched windows measured -5.4%, -3.4% and
-3.0% in the three jobs, z = 1.9, 6.1 and 3.0 against their own noise). Its
pair with the null relaunch was the run's only same-count pair, so the
between-segment drift (2.4% relative sd) rested on that start-up step at one
degree of freedom, and its t quantile (10-12) widened every lower bound for
the rest of the run. Change (controller.py `_between`): the start-up segment
and the regimes closed in it are left out of the drift pool once its null
relaunch measured a step beyond the matched windows' noise (|change| > Z x
its error); without such a step the pair stays a drift sample, so a run
whose seg00 shows none (the desktop integration case at 2 ranks) keeps its
drift measurement and the features that wait for one (ban expiry, a count
measured faster revisited). Offline replay of the real controller on this
job's telemetry (seg04 truncated at 9-330 windows): as run, quantile
10.2-11.6 and the lower bound on 374's saving -0.98 to -0.49 ms, a hold
throughout; with the change, quantile 1.96, lower bound 1.35-1.40 ms (9.8%),
374 eligible from cycle 12,666 (gain 51 s against 36 s required), and the
change 286 -> 374 decided at cycle 20,946 once the lazy regret reached the
21.7 s transition (gain 39.7 s against 35.3 s, 29,054 exchanges left);
after about cycle 24,000 it would no longer pay. With a ~140 s acquisition
the boundary would come near cycle 31,000, for a predicted net of about
20 s (2%) in this run: 374 is the last step that pays at 50,000 exchanges,
and only just. All 433 tests pass unchanged.

**Owner, 2026-10-18: E3's comparison made publication-grade.** Three items:
a fair static baseline, the queue wait of the equivalent static k-node job
(option A: the wait measured, the run time taken from E3's measured
cycles), and repeats. The first two are done; repeats come later.
- **The one-launch baseline was already fair.** The plan was to restart the
  static run once at auto's null-relaunch cycle, on the reading that the
  start-up segment's slower cycle (above, and E0's "First segment slower")
  lasts the whole of a single launch. The static runs' own windows refute
  that for E3. At 62 md ranks the single launch runs its first ~300 cycles
  at 51-53 ms against 49.6-50.5 ms afterwards, window for window the
  transient auto's first segment shows, and the null relaunch shows none
  (second and third jobs). E0's launch effect, the GPU rank's MUI work flat
  high through segment 0, does not appear: the GPU peer's MUI work is
  2.56-2.65 ms per exchange in the single launch and in auto's first two
  segments alike. The transient costs either run under a second, while a
  restart would charge the baseline a ~4 s transition a user never pays, so
  the baseline stays one launch (`e3.sh` unchanged, its comment says why; a
  desktop smoke of the restart variant ran and was set aside). Over the
  rest of the run md drifts slowly in the static run: 49.6 -> 50.6 ms
  (third job) and 50.4 -> 51.8 ms (second) from cycle 1,000 to 50,000,
  2-3%, the drift the controller's lower bound allows for.
- **Queue wait (option A).** `e3_report.py` now prints the job's own wait
  (scontrol.txt; the third job waited 3 h 54 min for one 64-core A100 node
  with a 2:45 limit covering both runs) and a static run at auto's final
  count from the start: 286 md ranks, about 721 s (auto's last cycle,
  14.0 ms, over 50,000 exchanges plus the baseline's 21 s outside its
  steady cycles), which needs 5 nodes of 64 CPUs. `cluster/queue_survey.sh`
  (login node, after an E3 job, refused while an E3 job or satellite is
  queued) submits one probe per k = 1..6 nodes (superseded 2026-10-19: no
  QOS, by default 1 and the auto run's final k, k > 1 as heterogeneous
  jobs; Status 2026-10-19): `job_e3.slurm`'s request on
  k nodes with one A100 in all, the E3 job's account and QOS, and the time
  the static run at k x 64 - 2 md ranks needs (the auto run's fitted md(n)
  = a/n + b with the GPU's time per exchange as a floor) plus 10 minutes. A
  probe exits as soon as it starts, and Slurm removes one still pending
  after 24 h. k = 1 is also the auto job's own request, whose limit must
  hold the run should it never grow. `cluster/queue_report.py` reads sacct
  into the survey directory and prints each probe's wait and the time to
  solution, wait plus run, of auto against static on each k. Three choices
  favour the static jobs: the model leaves out the cycle's ~1% excess over
  the slower peer, a static job may take idle GPU nodes as CPU nodes, and it
  needs one shared fabric where a satellite needs every fabric of the base
  node. Checked on the desktop with stub sbatch and squeue and a synthetic
  sacct record; not yet run on the cluster.

**E3, second job (17525601, commit 8ec587f6: the time floor and expiry
boundary, before the deferred-saving gate and the whole-plus-spare
requests; clean checkout).** node0414 (64-core Xeon 8358, one A100),
`example_couette` at 50,000 exchanges, static baseline at the derived 62;
results in `cluster/results/e3_17525601/`. Both runs rc 0, no failed or
retried segment, no dangerous builds, no error lines, atom counts unchanged.
- **Auto 1,264 s against 2,597 s static at 62: 2.05x faster** (53.7 against
  46.2 CPU-hours). Segments: 62 ranks to cycle 3,796 (50.3 ms), 126 to
  16,838 (28.3 ms, three hosts), 190 to the end (20.0 ms, five hosts;
  predicted 20.8 ms). Transitions 3.6, 8.1 and 14.3 s onto one, three and
  five hosts. md's solver time was equal on every host. The GPU peer was
  active 8.9-10.0 ms throughout, so md stayed the bottleneck.
- **Both satellites started at the first request**, on spare cores of
  partly used Xeon 8358 nodes (node0267 57 + node0398 7, then node0373 53 +
  node0411 11), 134 s and 147 s after sbatch. The scan before the run found
  no whole idle node (252 nodes with spare cores), so no whole node was
  asked for and none could pend as in the first job. Palmetto accepted
  `--time-min` (41 and 19 min asked); whether backfill cut a limit to the
  floor is not recorded (no satellite boundary was needed), and no pending
  satellite occurred, so the expected-start log was not exercised.
- **The old gate cost about 50 s at 126 and held 190 to the end.** It
  charged each acquisition in full (135 s, then 147 s measured). At 126
  the step to 190 was predicted to gain 116-155 s against 149 s required
  from cycle 4,236, so it stayed ineligible at most consults and the lazy
  regret, which accrues only while a move is eligible, reached the 13.4 s
  transition at cycle 11,636. The deferred-saving gate (Status 2026-10-17,
  item 4, in the working tree, not in this job) would have required 27-44 s
  there: eligible at every consult, the regret would have reached the
  transition after about 1,750 exchanges, so the decision would have come
  near cycle 6,000 and the boundary near 11,200 instead of 16,838; about
  5,600 exchanges at 20.0 instead of 28.3 ms, roughly 47 s. At 190 the step
  to 242 was predicted to gain 94 s (32,730 exchanges left, lower bound
  2.86 ms of 20.1 ms) against 167 s required; the new gate would have
  required about 41 s. It would then have waited for the 20 s transition's
  regret at about 3.1 ms per exchange (6,400 exchanges), with the predicted
  gain falling as the run measured more at 190 (38 s against 32 s with
  23,610 left), so a step to 242 around cycle 24,000 for a predicted net of
  a few tens of seconds. Together roughly 2.1-2.2x instead of 2.05x; these
  are estimates from the records, not runs.
- **Scaling.** 62 -> 126 -> 190 gave 50.3 -> 28.3 -> 20.0 ms. Over (126,
  190), md = 3,105/n + 3.7 ms, which predicts 16.5 ms at 242 (16% faster).
  The z split costs again: 190 = 19x5x2 has Pair max/avg 1.28 (0.702 /
  0.547 s) against 1.08 at 62 = 31x2x1 in the static run (E3's first job:
  1.36 at 126 = 7x6x3).
- **Against the first job:** that job asked for two whole idle nodes that
  stayed pending and lost 1,270 s before taking spare cores; here there was
  no whole idle node and the spare cores came at once. The difference is
  the cluster's state at the time, not the code. The comparison is also
  fairer now (static at 62).

## Status 2026-10-17

**E3 (job 17472144, code c25ceb2b, clean checkout, Open MPI 5.0.1).**
node0373 (64-core Xeon 8358, one A100 80GB PCIe), `example_couette` at
50,000 exchanges (only the run lines scaled, `inputs.diff`): first the
user's `-np auto` line with growth on, then 60 md ranks static on the same
node; results in `cluster/results/e3_17472144/`. Both runs rc 0, no failed
or retried segment, no dangerous builds, no lost atoms, no error lines; the
warnings are the known Kokkos host-sort and exchange fallbacks and
read_restart's processor-count notice.
- **Auto 2,150 s against 2,877 s static at 60 (1.34x), 49.7 CPU-hours
  against 51.2.** The run started at the derived 62 (31x2x1), null-relaunched
  at cycle 262 (3.6 s), held 62 to cycle 29,144 at a 51.3 ms cycle, then ran
  126 md ranks on three nodes (62 on node0373, 62 on node0455, 2 on
  node0514) to the end at 30.2 ms (E1: 29.6 ms at 126 on two nodes). The
  transition onto three nodes took 9.4 s. md's solver time was the same on
  all three hosts (30.0 ms), the base node's Xeon 8358 and the satellites'
  EPYC 9654 alike. The GPU peer was busy 30% of the cycle at 126 (active
  8.9 ms, MUI 2.6 ms); at 62 the controller put the balance point at 311-329
  ranks.
- **The expectation (374 ranks, 2.7-3.0x) assumed startable whole idle
  nodes; there were none.** The pool scan before the run found no whole idle
  node and 238 nodes with spare cores. The controller asked for 126 at
  cycle 1,062, the 39th consult after the null relaunch, once 31 lazy-gate
  holds (windows 9-39) had accrued the 26.2 s transition (gain 1,161 s
  against 366 s required). Best fit asked for node0463 (192-core EPYC 9654, idle by
  then), which stayed PENDING (Priority) for the whole 320 s wait; after the
  300 s backoff, whole idle node0425 (where E1's satellite started in 10 s)
  did the same. Both were cancelled and passed over, as the pre-flight
  review priced (about 620 s each). The third request, 21 min after the
  first, took spare cores of two EPYC 9654 nodes running other jobs (node0455
  62, node0514 2); Slurm started it 171 s after sbatch, and the ssh check
  took 1.1 s. The two failed requests kept the run at 62 for 1,270 s. Had
  the third request come first, the run would have ended in about 1,630 s
  (1.77x), and with about 44,000 exchanges left at 126, the step to 190
  (lower bound 6.6 ms faster) would also have passed the gate.
- **Why the idle nodes did not start is not recorded.** A satellite asks
  for the parent's time left as `--time` (about 160 and 150 min here), while
  the run needed about 42 and 31 more minutes at 62 ranks. Slurm starts a
  lower-priority job on an idle node it holds for a higher-priority pending
  job only by backfill, and only when the job ends before that job's planned
  start; a request near the run's remaining time might have started. The
  manager logs the pending reason but not Slurm's planned start (`squeue
  --start`), so this is a hypothesis.
- **Growth stopped at 126 under P1.1's rule.** After the move 20,476
  exchanges were left. The step to 190 was predicted to save 134 s against
  188 s required: the measured acquisition, 172.4 s, plus the transition.
  If the acquisition counted as the saving it defers (Status 2026-10-16:
  about 16 s of transition plus 172 s x 0.22 = 38 s deferred, 54 s
  required against 134 s predicted), the step would have been taken, for a
  predicted net of about 80 s (4% of the run). This is a prediction;
  190 = 19x5x2 is unmeasured.
- **The static baseline at 60 is about 11% slower than 62 on the same
  node, so 1.34x overstates what growth bought.** 60 = 5x4x3 ran at 57.4 ms
  (E1: 53.8-55.7 ms); 62 = 31x2x1 ran at 51.3-52.7 ms. With `boundary p p f`
  and the solid wall below z = 10, a z split leaves the ranks unequal: at 60,
  Nlocal 719-950 and Pair max/avg 1.28 (1.089/0.848 s); at 126 = 7x6x3, Pair
  max/avg 1.36 (0.852/0.627 s), with Comm, where the wait shows, at 29% of
  the loop. 62 does not split z. Against a static run at 62 (about 2,580 s
  from seg01's cycle) auto is about 1.2x faster. The manager's grid ranking
  (ghost/owned 9.34 for 60, 11.41 for 62) orders the two the other way: it
  does not see the imbalance of a split across a non-periodic, inhomogeneous
  dimension. LAMMPS chooses the grid (the script pins no `processors`); how
  fast 126 would run without a z split is unmeasured.
E3's plan also compares a static k-node job; not run. One run on a busy
cluster: whether growth finds startable nodes depends on the queue at the
time.

**Changes after E3 (2026-10-17, owner: the three proposals in order; not
yet run on the cluster).**
1. A satellite that does not start is logged with the start Slurm expected
   for it (squeue `%S`, read in the same call as the state and reason) and
   the time limit asked, and both go into the grow record (`pending`,
   `time_limit`, `time_min`); `e3_report.py` prints them.
2. A satellite asks `--time` = the job's time left as before, plus
   `--time-min` = the run's time left at the count held (the exchanges a
   change can pay over times the current cycle) plus the transition and
   the checkpoint reserve, derived, no option. Growth only shortens the
   run, so the floor covers it. The backfill scheduler may then start the
   satellite with a limit cut down to the floor on nodes it holds for a
   later job. Each satellite writes its own end (`SLURM_JOB_END_TIME`) to
   its start file; without it, the floor after sbatch stands in. One whose
   end comes before the run's final deadline (the job's end less the
   reserve and a minute of rounding) is left at a boundary of its own,
   placed like the final boundary so its checkpoint completes inside the
   reserve before the satellite's end. The run continues at the best
   candidate the remaining slots place, recorded in the controller's
   history as a forced release (not verified or reverted; the run may
   grow again through a new satellite). The segment record names the
   satellites left (`expired_satellites`). Checked on the fakes (433
   existing tests pass, two stubs adapted for the new argument and the
   start file's fourth field) and by an ad-hoc fake-cluster run: 7 -> 40
   over a satellite that ends 1.5 s later, the boundary placed before its
   end, then 7 on the job's node.
3. E3's static run defaults to the derived start, the count `-np auto`
   launches at (62 on a 64-core node), instead of 60; `E3_STATIC` still
   sets another count. A desktop smoke of `e3.sh` at 200 exchanges passed.
The pre-flight adds two `--test-only` forms of the whole-node satellite
(`--time=160 --time-min=45` as the pool now sends it, and `--time=45`),
which show whether Palmetto accepts `--time-min` and whether a shorter
limit moves the expected start.

**Owner decisions of 2026-10-17, after the first three changes.** The
satellite wait costs no wall time itself: the run goes on at the count
held, so a wait of A seconds costs the saving it defers, A x the relative
saving (E3: the 1,270 s of failed whole-node requests and backoffs cost
about 520 s, the 172 s acquisition that granted about 70 s). Two changes
follow, implemented the same day, not yet run on the cluster:
4. The growth gate (P1.1) charges an acquisition the saving it defers at
   the lower bound, acquisition x LCB / cycle (`deferred_s` in the decision
   record), instead of the acquisition itself: required gain = transition +
   deferred. In E3 the step 126 -> 190 (134 s predicted against 188 s
   required) would have been taken: 16 + 172 x 0.22 = 54 s required. An
   acquisition that grants nothing costs nothing. The lazy gate still waits
   for the transition alone. Two controller tests that pinned the old sum
   were adapted to the new one.
5. When whole idle nodes cover the slots alone, spare cores for all of them
   are asked for in the same acquisition as an alternative; the wait ends
   when one of the two has started, the run keeps it (the whole nodes when
   both have, so the 2026-10-14 preference stands), and the other is
   cancelled without its nodes being passed over (it was not given its
   whole wait), unless a limit held it back. A limit ends growth only when
   it holds back every option asked for, or a part of the option kept. In
   E3 the spare cores started 171 s after they were asked for, 21 min
   after the first whole-node request; asked for with it, they would have
   saved about 520 s. One elastic test that pinned "no spare-core
   satellite" now checks that the alternative is cancelled and the whole
   node kept. Ad-hoc fake-Slurm scenarios (whole pending with spare
   started, both started with and without start files, whole started with
   spare pending, neither, a limit on one or both, spare too small for an
   alternative) behaved as described. The spare-core log text "spare spare
   cores" is fixed.

**Review of the 2026-10-17 changes (one workflow: four lenses, each with an
adversarial verifier; 21 findings upheld, 3 major), fixed the same day,
not yet run on the cluster.** The job pending at the time runs commit
8ec587f6 (items 1-3); none of the major defects can act in it (a single
run, its satellites' floor covers it, its time limit far beyond the runs).
- Major (item 4 made it reachable): a satellite wait blocks the manager's
  poll loop for up to 320 s, so near the job's end the final boundary, a
  satellite's expiry boundary or a signal could fall due inside it and the
  final checkpoint miss the job's end; the cheaper gate grows with as
  little as A + c/rel of run left (243 s at E3's values, 848 s before). The
  wait now ends at growth_deadline: the earlier of the job's and a
  satellite's end, less the reserve, the stop lead (three windows and two
  cycles), a poll and a first ssh check; no acquisition starts past it, and
  a signal ends the wait too. Fake-cluster check: a satellite asked for
  2.5 s before the job's end was given up at 1.8 s, and the final
  checkpoint landed 0.24 s before the end.
- Major (item 5): on a near-tie the whole-node satellite was kept on
  squeue's RUNNING while its node could still be in its prolog; the first
  ssh check then ran at once, and a denial turns growth off for the run;
  its end was unknown. A satellite Slurm reports started (RUNNING or
  CONFIGURING) without its start file, in an option preferred to the first
  one complete, is given up to SSH_CHECK_S (20 s) more for its file before
  the choice; squeue also reports `%e`, the end of a satellite seen
  running. Fake check: both allocated at 10 s, the spare cores' file at
  11 s, the whole node's at 15 s: the whole node is kept at 15 s with its
  end.
- Major (item 2, an older rounding): `--time` was the job's time left
  rounded down, so a satellite given all of it could end up to a minute
  before the job, after the final stop's deadline, and satellite_deadline
  left out every satellite ending in the job's last minute plus the
  reserve. `--time` is now rounded up (the parent's limit is whole
  minutes, so it never exceeds it), and satellite_deadline takes every
  satellite ending before the job; a boundary after which no relaunch fits
  is the final one. Fake check: a satellite ending 0.5 s before the job got
  its own boundary, and the run went on without it to its final stop.
- After a grant the manager rechecks, from the decision record, that the
  saving over the exchanges left now (at its lower bound) still repays the
  transition, since a wait may outlast the acquisition the gate charged;
  else it holds and returns the new slots at once.
- A relaunch (a decided boundary or a retry) is not put onto a satellite
  that ends before the segment could reach a stop (leave_expiring: the
  transition, two windows and two cycles and the reserve); it is dropped and
  the count lowered as at an expiry boundary, recorded as a forced release.
- Nodes are passed over only after a satellite's whole wait, or when a
  limit held it back; not when the other option ended the wait or stop()
  cut it short. The log gives the time waited.
- A scheduled count's wait (wait_s, the developer's fixed schedule) ends
  early only when the plan has started; a started alternative is the
  fallback at its end, so the whole-node preference holds there.
- The alternative now also accompanies a plan whose whole nodes cover only
  part of the slots (spare cores for all of them on nodes the plan does not
  name), and an option all of whose satellites started is preferred to a
  partial grant of another.
- A site that refuses `--time-min` gets each satellite again without it,
  and no later satellite of the run asks for one.
- Reports and pre-flight: the manager's own changes (a forced release at a
  satellite's end, a start snap, a probe) are printed as carried out, the
  grow lines show the time limits, the alternative and the satellites
  cancelled for it (e1_report.acquisition_text, shared), and the pre-flight
  shows each growth step's alternative and tests its first spare node.
- Text: the counterfactual numbers above (54 s required, about 80 s net),
  the README's section 8 and the E3 harness headers, the decision log, the
  evidence register (the cluster runs) and the P0.4 row.
A second review of these fixes (three lenses, each with a verifier; 17
findings upheld, 2 major) was fixed the same day:
- Major: leave_expiring lowered the count after the loop had copied it, so
  a later safety or scheduled boundary relaunched the old count onto the
  slots that remained (Open MPI refuses, the count is banned, the boundary's
  one relaunch spent). It now runs first in the loop body, and also at the
  boundary before the trim (so a newer satellite that still places the count
  is kept while the older one ending soon goes).
- Major: its forced record copied the previous segment's operating point
  under a count that never ran, which the controller took as a measurement
  at that count. It records none now.
- A partial grant is decided again by the controller among the counts the
  slots then place (no acquisition left to charge); when it holds, the slots
  stay held so a later consult can add the rest of the pick rather than ask
  for all of it again.
- A wait that another option or stop() ended early sets no backoff; only a
  whole wait without a start does.
- A refused sbatch carrying --time-min drops the floor for the rest of that
  acquisition only (a transient error no longer removes it for the run);
  the floor is recorded per satellite.
- An option that lost a part to sbatch can only be a partial grant, never
  the complete option that ends the wait or beats a full alternative.
- Pass-over uses the time the satellites were last seen (not the end of the
  late-file wait), and the late-file wait stops once a preferred option has
  announced itself.
- acquisition_bound_s includes the late-file wait (SSH_CHECK_S): 120 s on
  Slurm's defaults (the controller's mirror ACQUISITION_BOUND_S 120), 360 s
  on Palmetto 2 before the first ssh check.
- Texts: a scheduled count's announcement, no squeue reason for a started
  satellite, the plan named by the parts submitted, a started satellite
  whose slots could not be read named as such; the E3 report pairs a
  decided boundary with the controller's record rather than a forced one,
  and lists leave_expiring's log line; the pre-flight skips growth steps the
  held slots already cover; the limit rule's second clause in the README
  and the decision log; the consult count of E3's first growth request.
A third review, of the second round's fixes (three lenses, each with a
verifier; 15 findings, none major after verification), was fixed the same
day:
- The consult after a partial grant prices its counts as a launch onto the
  new satellite (the held ceiling as before the grant, the hosts held now,
  the satellite path, nothing left to acquire) instead of the current path;
  when it holds, the new slots go back and the pool rests 300 s, so no
  unused satellite lingers and a later pick of the whole count asks again.
  Its guard is (n, granted], as stated.
- An expiry boundary (and growth_deadline) only concerns satellites the
  running segment was launched over; an unused one that ends is dropped
  before the next launch.
- A count lowered by a satellite's end (an expiry boundary or
  leave_expiring) is marked forced: a start-up failure of that segment
  retries the same count and bans nothing. When the boundary's
  leave_expiring lowers the count, the next window is re-derived and the
  verified entry in run.json names the count launched.
- The wait for satellites also ends once every satellite submitted has
  announced itself (an option that lost a part to sbatch no longer blocks
  the whole grace period); a complete option still seen by squeue alone
  yields to a later one that has announced every satellite; the late-file
  wait ignores options that lost a part; an acquisition whose satellite
  started but could not be read backs off.
- Texts: the announcement and the cancel lines follow the actual outcome
  (an option that lost a part, an option kept), the E3 report prints a
  verification the manager carried into the next segment as such (not a
  start snap), the P1.1 row and the constants paragraph give the 120 s
  bound and the deferred-saving gate, the README's backoff sentence and
  the README's and pre-flight's note that ssh into spare-core CPU nodes
  already worked in E3.
Not changed: the pushed commit's subject (AGENTS.md asks for a scoped,
imperative subject; the next commit follows it). Tests: the 433 existing
tests pass. Adapted minimally over the day: for items 1-3 the start-file
test (its fourth field) and two stub pools' acquire signature; then two
controller tests (the deferred sum) and two elastic tests (the alternative
cancelled when the whole node is kept; 61 minutes for 60.5 left); after
the second review the acquisition-bound test (the late-file wait) and the
partial-grant test's fake controller (it now caps its pick at the counts
offered, as the real one does).

## Status 2026-10-16

**E1 grow run (job 17400913, code 70403fd1, Open MPI 5.0.1).** node0288
(64-core Xeon 8358, one A100), `example_couette` as written, schedule 60 ->
126 -> 60 md ranks at cycles 3333 and 6666; results in
`cluster/results/e1_17400913/`. The rebuilt stack had passed the Gate A
checks before (check job reported passed by the owner; its directory was
not copied). The checkout differed from its commit only by a deleted
`build.sh`, an old desktop helper the runs do not use.
- **The satellite path works on Palmetto, end to end.** The pool offered one
  whole idle node (node0425, 64 cores, the same Xeon 8358) and many
  spare-core nodes; best fit took node0425. sbatch accepted the request (no
  `--constraint`, `--mem-per-cpu=1024`); Slurm started it 10 s after
  submission (sacct), the manager saw its start file at 15.1 s, the ssh
  check (pam_slurm_adopt) took 1.5 s and found the locked-memory limit
  unlimited; the acquisition took 16.7 s in all, against an allowance of
  320 s. At the second boundary the satellite was cancelled (sacct: 4 min
  35 s held).
- **Growth pays as predicted, and more.** Segment 1 ran 126 md ranks, 62 on
  node0288 and 64 on node0425, launched over ssh (PRRTE), at a 29.6 ms
  cycle against 55.7 ms at 60 ranks in segment 2 (53.8 in segment 0): 1.88x
  faster for 2.1x the ranks, below the 33 ms the two-point fit of E1's
  fixed run predicted. md's solver time is the same on both hosts (29.4 and
  29.5 ms mean), md stays the bottleneck (active 29.5 ms against the GPU
  peer's 9.6), and the GPU peer's MUI work is unchanged (2.6 ms). Over (60,
  126) md = 2990/n + 5.9 ms, so the balance count lies far beyond 126.
- **Transitions.** 8.9 s onto the two nodes (the first launch over ssh) and
  4.8 s back to one; on one node under Open MPI 4.1.6 they were 2.2-3.2 s
  (E1's fixed run), so 5.0.1's same-node relaunch may be about 2 s slower
  (one sample each). Wall time of the three segments: 183, 108 and 189 s.
- **Consequence for E3: at 10,000 exchanges the controller would not grow.**
  A move beyond the slots held is eligible only when the LCB of the saving
  over the exchanges left exceeds the transition cost plus the acquisition
  (P1.1). Until a run has measured an acquisition, that is the pool's bound,
  the grace period plus the ssh check: 340 s on Palmetto (bf_interval +
  bf_max_time = 300 s). At the first decision of a 10,000-exchange run,
  after the null relaunch, about 9,500 exchanges remain; growth to 126 saves
  22-26 ms each, 210-250 s in all, against about 27 s (the unmeasured
  transition bound) + 340 s required. The bound overstates the cost twice
  over: the satellite here took 17 s, and the run goes on during an
  acquisition, so a wait of A seconds loses only the saving it defers, A
  times the relative saving (0.4-0.47 here), not A. Two ways out, for the
  owner: a longer E3 run (the present rule needs about 15,000-17,000
  exchanges left at the first decision, so E3 at 20,000 or more), or
  counting the acquisition as the saving it defers (c + A x relative
  saving, about 160 s here), which lets a 10,000-exchange run grow at its
  first decision. Either is a change to decision 5 or to P1.1's rule.

**E3 (owner, 2026-10-16): 50,000 exchanges, the rule unchanged.** E3 is to
show the optimum the controller reaches, growing one node at a time while
the next node's predicted saving over the rest of the run repays its cost,
with the balance point (md = DPD, about 808 ranks by E1's fit) as the cap;
neither 126 (E1's schedule) nor about 105 (the desktop's -O0 estimate of
2026-10-14) is a target. A simulation driving the real controller with E1's
calibration (md = 2990/n + 5.9 ms, GPU peer 9.6 ms, E1's measured costs, idle
nodes always free, the box's real grid candidates 126, 190, 242, 286, 374,
442, 506, 638, ...) gives: at 10,000 exchanges no growth (the 340 s bound);
at 20,000, 60 -> 126 -> 190 -> 242, 2.4x faster than 60 static; at 50,000,
on to 286 -> 374 -> 442, 863 s against 2,787 s (3.2x); at 100,000, on to
506 -> 638 (4.0x). If md flattens (a per-rank cost c added through E1's two
points, 100,000 exchanges), the controller stops at the fastest count or one
step short of it: c = 0.01 ms per rank -> 442 (fastest 506), 0.02 -> 374
(374), 0.04 -> 286 (286). Scaling past 126 is unmeasured: 51,000 atoms
leave about 200 per rank at 250 ranks, and past 126 ranks every candidate on
E3's path needs 2-4 ghost exchanges in x or y with the 12 A ghost cutoff
(190 = 19x5x2 needs 3 in x), as does the `-np auto` start, 62 = 31x2x1 (4
in x); E1's 60 = 5x4x3 and 126 = 7x6x3 need one, and only 256 = 8x8x4, not a
candidate, keeps one. E3's first step past E1's measurements therefore
crosses that change, and its path is whatever md's measured scaling allows.
The job: `cluster/job_e3.slurm` (`e3.sh`, `e3_report.py`), first the user's
own `-np auto` line with growth on, then 60 md ranks static on the node as
the baseline; inputs copied with only the run lines scaled (`inputs.diff`).

**E3 pre-flight review (2026-10-16).** One workflow, four lenses
(controller, satellite pool, harness and report, site) with a verifier
each, on code 749b3dea. No blocker. What to expect, corrected: the figures
above drove the controller alone. Driven by the real manager (the real
Manager, Controller and grid on fake drivers, E1's calibration and costs),
the run starts at the derived 62, not 60 (the start snap does not pay), and
grows one node at a time, 62 -> 126 -> 190 -> 242 -> 286 -> 374, in 926-1,023
s against 2,787 s static (2.7-3.0x); the step to 442 fails its gate (31.0 s
predicted over the 25,884 exchanges left against 31.75 s required), so 442
is not reached at 50,000 exchanges. With E1's start-up drift (md 10% slower
over the first ~5,000 exchanges) 3 of 5 emulated runs held at 242 to the end
(1,095-1,136 s, 2.45-2.55x): the null relaunch pairs two points taken on the
trend, the drift quantile comes out at 3.0-4.3, and the lower bound on the
next step's saving stays below its cost. A hold whose reason reads "does
not exceed the transition cost" with a record quantile of 3 or more is that
drift-aware bound at work, not md flattening. One acquisition of 150 s stops
growth at 190 (1,209 s); one satellite that does not start costs about 620
s at the count held (its 320 s wait and the 300 s backoff). No safety
boundary or probe can act in E3 (a safety boundary needs 1,800 s held and
more than an hour of work exposed; the whole run at 62 ranks is 2,787 s).
Beyond the whole idle nodes (E1's scan offered one, against 192 nodes with
spare cores), growth takes spare cores of other users' GPU nodes, up to two
nodes per step, often of another CPU type (node2087-2120 are Xeon Gold
6258R; the GPU peer ran about 1.5x slower there in the sizing jobs); md's
static decomposition then runs at the slowest host's pace. Satellites on
GPU nodes have never been submitted. Transitions onto more hosts will cost
more than E1's 8.9 s (read_restart's special-bonds pass took 1.0 s on two
nodes against 0.003-0.006 s on one; imports 3.6 s at 126 ranks against 2.2
s at 60). Fixed after the review (no new unit tests; one existing test
adapted, the pending satellite's node no longer offered again):
- controller: a failed replacement of a revert that lies between the
  count the first change left (home) and the failed count bans its own
  count alone. Before, its region ban covered home, so the run was
  trapped at the slower count with the extra node (emulated: 182 ranks on
  three nodes for 44,875 exchanges at 32.4 ms against 29.7 ms at 126);
- manager: the failure rule skips Open MPI's component-load notices,
  which end in "(ignored)" and name every rank's node on a node without a
  GPU (256 lines from node0425 in E1's seg01); before, any failure early
  in a launch over a CPU-only satellite blamed and blacklisted every such
  satellite;
- manager: every launch over satellites that stalls or fails naming a
  host before its first coupled window is a strike, also after the path
  worked, so the second turns growth off. Before, once one launch had
  coupled, a node class whose launches fail at start-up was tried node
  after node without bound. Once a launch over satellites has worked, the
  second strike keeps the satellites held (the retry runs at the count
  that ran) and only stops adding more; before any has worked it still
  returns them all. Owner-relevant: two independent node faults before
  coupling now end growth for the run;
- pool: a satellite pending on a limit (a reason such as
  QOSMaxCpuPerUserLimit or AssocGrpCpuLimit) ends growth for the run;
  before, it was retried about every 10 minutes, each time blocking the
  manager 320 s. Any other satellite that does not start within its wait
  has its nodes passed over for the rest of the run; before, best fit asked
  for the same nodes after every backoff, so one blocked first-choice node
  (a reservation within the satellite's ~160 min, a job planned there)
  stopped all growth. Owner-relevant: a passed-over node is not retried
  even when it frees later;
- harness: settings are checked before the input copy rewrites `inputs/`
  (a refused resubmission left the kept runs' scripts at the refused
  length); after the auto run, satellites of this job still in the queue
  are cancelled before the static run;
- report: decisions are the boundaries the manager placed (its "stop at
  cycle" lines, the null relaunch marked), each with the controller's
  prediction and the cycle measured at the count launched; proposals not
  carried out are listed as such; each segment's last hold line, the last
  stationary hold record (pick, gain against required, lower bound on the
  saving, quantile) and the last decision say why the run held; the
  speedup is printed only when both runs finished with rc 0; the pool
  snapshot and satellite records come from the job that ran auto when a
  resubmission kept it; CPU-hours (satellites by AllocCPUS x Elapsed)
  replace node-hours by host count; Health flags a change of either
  peer's atom count (in.dpd ignores lost atoms) and auto and static runs
  of different scripts (run.json identity).
Not changed: a hang or a failure naming no host still returns every
satellite (retry_segment's documented design; keeping the old satellites
would make an old satellite's fault end the run). For the owner, not done:
preferring the base node's CPU type among spare-core offers, taking every
spare core of a node named, and ranking offers by preemption exposure
(nodes of owner partitions can preempt work1 jobs a whole node at a time;
E1 was preempt-eligible from its start, and E3 has `--no-requeue`); each
changes the 2026-10-14 rule (most spare cores first, only the slots still
needed). The site checks the review proposed run as `cluster/e3_preflight.sh`
on the login node before submitting (README section 8).

## Status 2026-10-15

**E1 rerun (job 17316682, code e4141fad).** node0414 (64-core Xeon 8358,
one A100), `example_couette` as written, 10,000 exchanges, boundaries 3333
and 6666; results in `cluster/results/e1_17316682/`.
- **fixed (60 -> 32 -> 60): finished, rc 0, no dangerous builds or error
  lines.** Cycle 55.3 ms at 60 (segment 0), 101.6 ms at 32, 58.7 ms at 60
  (segment 2); md's active service is the whole cycle in every segment, the
  GPU peer's 9.7-10.7 ms (MUI work 2.6 ms). Transitions 2.2 and 3.2 s. From
  32 to 60 ranks md speeds up 1.73x (92% of linear against segment 2); the
  two-point fit over (32, 60) is md = 2942/n + 9.7 ms, which predicts about
  33 ms at 126 ranks before any cost of crossing nodes. No first-segment
  effect: the GPU peer's MUI work is the same in segments 0 and 2 (0.997),
  and segment 0's cycle is 6% faster than segment 2's because md's cost
  rises over the run (the per-rank atom imbalance grows), as the review
  predicted.
- **grow: finished at 60 -> 60 -> 60, rc 0.** The pool chose node0422 by
  best fit (idle: 72, 64, 64, 64, 64 and 56 cores), and sbatch refused the
  satellite: "Requested Features: interconnect_25ge&interconnect_hdr ...
  Job Rejected: Multiple interconnect types are not allowed". Fixed: the
  request passes no `--constraint` (the scan already admits only nodes
  carrying every base fabric, and the satellite names its node). The
  boundary count was snapped 62 -> 60 after the scheduled wait, and the
  report flagged that the run never reached a satellite.
- **Palmetto's backfill timing.** The pool's start window came out at
  320 s, so bf_interval + bf_max_time = 300 s there. A closed-loop
  acquisition may block the manager up to 340 s with the ssh check (P0.1c);
  the scheduled wait of a fixed schedule ends at mpirun's exit anyway.
- **Blocker for growth on Palmetto: no ssh launcher.** The run's `env.txt`
  lists the Open MPI 4.1.6 module's launchers as `plm: isolated, slurm`,
  with no `rsh` (the site also sets
  `OMPI_MCA_plm_slurm_args=--external-launcher`). With the Slurm variables
  removed, as for a launch over satellites, mpirun has no way to start
  remote daemons; with them, srun starts daemons only inside the base job's
  allocation, while a satellite's node belongs to another job. So even a
  granted satellite would fail at its first launch (and the run would go on
  at 60 with growth turned off). Inter-node transport would be UCX (pml ucx,
  system UCX 1.18, NIC mlx5_0; `ulimit -l` unlimited in the job). The ways
  out, for the owner to choose after a check of what Palmetto offers:
  - an MPI whose launcher can start remote daemons: openmpi/5.0.1 if its
    PRRTE has `plm ssh`, an MPICH or Intel MPI module (Hydra), or a private
    Open MPI 4.1.6 build with `rsh`; each needs both LAMMPS builds and
    mpi4py rebuilt against it;
  - with such a launcher, the remote daemons can be started by ssh (needs
    pam_slurm_adopt, untested) or by an agent script that runs `srun
    --jobid=<satellite> --nodelist=<host> --overlap` per host, which needs
    no ssh at all;
  - the site's Open MPI with `plm slurm` can reach a satellite only through
    an srun into that one satellite job, which covers a single satellite
    and depends on the daemons' numbering in Open MPI: not pursued.
- **Checks on the login node and the decision (owner, 2026-10-15): Open MPI
  5.0.1.** openmpi/4.1.6 lists `plm: isolated, slurm`; openmpi/5.0.1's PRRTE
  (3.0.9, newer than the one 5.0.1 bundles, so presumably an external PRRTE)
  lists `plm: slurm, ssh` and `pml: ucx`; intel-oneapi-mpi/2021.11.0 and
  mpich/4.2.3 also exist. `ssh -o BatchMode=yes node0422 true` from the login
  node accepted the key and was refused only by pam_slurm_adopt ("you have no
  active jobs on this node"), so ssh into a satellite's node is admitted
  while the satellite holds it. Changes: `cluster/env.sh` loads gcc/12.3.0
  cuda/12.3.0 openmpi/5.0.1 by default; E1 asks for `--display bind` under
  Open MPI 5; the provenance records `prte_info`'s launchers. (A fallback
  in `elastic.mpi_prefix` to the prted on PATH, for an external PRRTE, was
  dropped again: check job 17356944 showed Palmetto's prted inside
  openmpi/5.0.1's own prefix, where mpi_prefix already looks, and the
  fallback made a unit test depend on the PATH.) The build
  job asks for no GPU (owner: a GPU request only lengthens the wait; it
  names `KOKKOS_ARCH=AMPERE80` and compiles on 32 cores with 128 GB), and the
  check job test-runs the GPU build first on its A100. Next: move the 4.1.6
  builds and venv aside, rebuild and re-run the Gate A checks on 5.0.1, then
  E1's grow run alone (`E1_RUNS=grow`).
- **Check job 17356944 (node0286, code c8dabe14): 58 of 59 pass, on a
  mixed MPI.** mpirun was openmpi/5.0.1, but `lmp` and the venv's mpi4py
  ran on Open MPI 4.1.6 (`lmp -h`, `ldd`): the builds and the venv had not
  been remade against 5.0.1. On one node the mix works, since PMIx connects
  across versions, so the fixed, static, auto and resume checks all pass;
  it is not a supported setup and says nothing about 5.0.1. The one failure
  was the PATH-dependent mpi_prefix test above. `cluster/check_build.sh` now
  stops a build or check whose `lmp` or mpi4py runs on another Open MPI
  than the mpirun. The checks are to be repeated after the rebuild. The
  rebuild that followed put the CPU build on 5.0.1 but kept the venv's
  mpi4py on 4.1.6 (the venv had not been moved aside); the guard, then read
  from an environment variable the launched process need not see, let it
  pass, and now takes the mpirun's version as an argument. E0 and E1's fixed run
  used 4.1.6, so a baseline for E3 is rerun on 5.0.1.

## Status 2026-10-14

**E1 first attempt (job 17288394, code 3714db74).** One 64-core A100 node
(node0289), `example_couette` as written, 10,000 exchanges, boundaries at
cycles 3333 and 6666; results in `cluster/results/e1_17288394/`.
- **Both runs stopped at the first boundary.** The manager compared the
  peers' manifests exactly: md's shared time 33330 x 0.1 x 1 = 3333 against
  the DPD's 3333 x 0.0002 x 5000 = 3333.0000000000005. Segment 0 was healthy
  in both runs (both peers checkpointed at cycle 3333, no dangerous builds).
  Fixed: shared time and coupling period agree within the fix's own
  tolerance, 1e-8 of a coupling period (`manager.manifest_values_agree`);
  cycles and exchanges stay exact. Desktop runs had not hit it because
  their boundaries gave exact products.
- **md-bound, as the goal needs.** At 60 md ranks segment 0 ran at a 54.6 ms
  cycle, all of it md's active service, against 9.8 ms for the GPU peer
  (MUI work 2.5 ms): 60 -> 126 should pay if md scales. The 32- and
  126-rank segments did not run.
- **The satellite was refused.** The pool scanned work1 (5 whole idle
  nodes, many with spare cores) and asked sbatch for node0422, which refused
  without a logged reason: `run_cmd` drops stderr. On the login node
  `sbatch --test-only` gave it: "Specifying --mem=0 is not permitted on
  Palmetto 2". Also found: `AllocNodes=ALL` on work1 (submission from
  compute nodes is allowed), and node0289 and node0422 both carry
  interconnect_hdr and interconnect_25ge, while the pool had chosen
  interconnect_25ge, the first of the job's features the base node
  carries, which admits Ethernet-only nodes.
- **Fixed on the desktop the same evening, before a rerun**, then
  reviewed (4 lenses: Slurm, the launch across nodes, the manager's
  boundaries, the E1 harness; an adversarial verifier each; no blocker,
  several confirmed defects that would have left a rerun without its
  causes):
  - whole-node satellites ask for the base job's memory per CPU (1024 MB on
    E1's job), and every offer is capped by free memory at that rate, less
    the site's MemSpecLimit;
  - satellites must carry every feature of the job's matching-OR
    constraint the base nodes carry (interconnect_25ge and
    interconnect_hdr on Palmetto), checked by the node scan; the request
    passes no `--constraint` (the rerun showed Palmetto refuses one naming
    both: "Multiple interconnect types are not allowed");
  - sbatch's and ssh's messages are logged (the ssh check runs with
    LogLevel=INFO, which keeps the text PAM sends before it closes the
    connection, e.g. pam_slurm_adopt's denial, and reads `ok` from the
    command's own last line, after any rc-file output); squeue is read with
    `|` between fields (a pending job's node list is empty, and a reason may
    hold spaces, so the pending reason was lost); the ssh check reports the
    locked-memory limit on the satellite;
  - the grace period adds the site's bf_max_time to bf_interval (a job
    submitted during a backfill cycle waits for the next): 80 s with
    Slurm's defaults, and `controller.ACQUISITION_BOUND_S` 70 -> 100 s;
  - a fixed schedule's scheduled count is acquired at the first poll with a
    measured cycle and may wait until shortly before its boundary (E1:
    about 2 minutes, against the grace period), or until the segment's
    mpirun exits; the controller path keeps the grace period (P0.1c), also
    ended by mpirun's exit; the boundary count is snapped to a grid
    candidate even when the wait outlasts the segment (the geometry is read
    after the poll loop too: without that, a wait past segment 0 with no
    grant launched E1's segment 1 at 62 = 31x2x1);
  - a running satellite whose start file is not seen takes its slots from
    `scontrol show job -d`, and the run directory is listed before each
    look (NFS negative lookups);
  - until a relaunch is measured, a launch over satellites gets a startup
    watchdog from the first segment's own start (E1 has no null relaunch,
    so a stall there had no limit but e1.sh's 1500 s);
  - a launch over satellites that fails or stalls before its first coupled
    window, naming no host, while no such launch has worked in the run,
    turns growth off and bans nothing (before, a hang was retried at every
    decision); so does the run's second launch over satellites that stalls
    before its first coupled window, or fails there naming a host on such
    an unproven path (the first named host is only blacklisted), which
    bounds a broken path the closed loop would otherwise retry node after
    node; Open MPI's "Remote daemon: ... on node X" and "target node: X"
    lines now blame X;
  - the satellite launch keeps PMIX_MCA_* and, when the environment sets
    OMPI_MCA_mca_base_env_list (which Open MPI refuses to combine with
    -x), adds the forwarded names to it instead;
  - the E1 harness records `--report-bindings`, the MPI's transports, the
    locked-memory limit, the satellites' node types and `sacct` of the
    satellites; its report says why a run or segment failed and flags a grow
    run that never reached a satellite.

  A second review (the same four lenses on the fixes, a verifier each)
  found no blocker; its confirmed findings are folded into the items above
  (the ssh log level and rc-file output, the wait ended by mpirun's exit,
  the geometry read, the strike rule, the report's failure lines and the
  grow run's own nodes, stale statements in these documents). No unit
  tests were added for these fixes (owner, 2026-10-15: no more unit tests
  for this project); the 433 existing ones, adapted where the behaviour
  changed (squeue's columns, the grace, no `--mem=0`, the fabric list, the
  lost daemon's node), pass. Still open: UCX_* settings are not forwarded to satellite
  ranks (the module's settings are unknown), the remote check does not
  start orted or import mpi4py, a satellite rank's error line can blame its
  host for a failure elsewhere, and a count fault at the first launch over
  satellites (no host named) is taken for a path fault, which turns growth
  off rather than banning the count.

**E0 results (array job 17228466, code a4f10215).** Three seeds ran on
node0399 (twice) and node0411, all 64 cores and one A100 80 GB each: 30
runs, every one finished with rc 0, no dangerous builds or error lines, no
load from other jobs. `python3 cluster/e0_report.py
cluster/results/e0_17228466` gives the full report.
- **Operating points.** md act = 3956/n + 34.8 ms and GPU act = 179.1 +
  0.473 n ms per exchange over the shape-chosen counts; balance 25.3 md
  ranks. Between seeds the run medians agree within 0.2-1.4%.
- **The cycle is flat past the balance.** 203.7 ms at 28 (the oracle
  static), 204-207 ms from 30 to 62. Use-all and static-at-start (62) are
  1.6% slower (se 0.1%). Below the balance it climbs steeply: +3.6% at 24,
  +45% at 15, +111% at 10. On this workload, releasing ranks in a static
  reservation is worth about 2%; the gain is in adding ranks when md is the
  bottleneck, as decision 2 below says.
- **The slabs cost md little here.** md's residual is -1.0% at 46 = 2x23x1
  and -5.5% at 62 = 2x31x1. The controller's two-point fit over (62, 46)
  gives a balance of 25.2, the same as the full fit.
- **Noise.**
  - Window scatter is 0.5-1.3%, lag-1 autocorrelation 0.15-0.37 and tau
    1.3-2.2.
  - Replayed, the controller's stationarity test passes at the 8th steady
    window in every count (16-37 s); 8 tau would be 11-18 windows.
  - Drift over a 1.5 h task is 0.1-1.5% (se up to 6%), so none is seen.
  - Same-count transitions cost 2.0 s (median), from 1.6 s at 10 ranks to
    3.6 s at 62.
- **First segment slower (open, found by E0).** Segment 0 builds the
  system in-process (`create_atoms`, equilibration); later segments start
  from a restart. After the first relaunch, at the same count, the cycle
  drops by 0.2% at 10-24 ranks, 5.7% at 28-30, 11% at 46-48, 15.5% at 60
  and 18.3% at 62. The drop is in the GPU rank's MUI work (98 against 68 ms
  at 60 ranks; its MPI receive time 2.7 against 0.7 ms per exchange), with
  the same bytes and peers. It is flat inside segment 0, so it is a property
  of the launch, not of the physics.
  - Without segment 0 the between-segment sd is 0.4-1.6% per count (8.2% at
    30, one seed's run) and 2.7% pooled for the cycle (0.53% for the GPU
    peer), against 5.3% with it.
  - E3 (2026-10-18, md-bound `example_couette` at 62): not this effect.
    The GPU peer's MUI work is the same in a single launch and in every
    relaunch (2.56-2.65 ms); what the first segment shows there is an md
    transient over the first ~300 cycles of a fresh launch, which the
    single-launch static run shares window for window.
  - Consequences: a single-launch static job at 62 runs about 245 ms per
    exchange, not 207; the controller's first operating point, before the
    null relaunch, overstates G at GPU-bound counts. E2's baselines must
    run the same launch path as the controller, or the cause must be found
    first. The cause is not known; the per-md-rank size of the drop (about
    0.6 ms per rank) suggests the per-peer sends of atom mode.
- **CUSUM false alarms (open).** 7 alarms in 1433 watched windows, about 17
  times the design rate of one per 3600. Most come 3-8 windows after the
  CUSUM arms, which suggests the scale it standardizes with, estimated from
  a short regime, is too small. An alarm only restarts the regime; P1.4
  takes it up.

**Growth takes whole idle nodes first, then spare cores (owner, 2026-10-14).**
The owner's picture from the start: the run starts on one node and takes
spare CPUs of other nodes. `elastic.py` took only whole idle nodes (`sinfo
-t idle`), while Palmetto's GPU nodes often have both GPUs in use and 20-55
cores idle. Decided: prefer whole idle nodes, then spare cores. Implemented
on the desktop (P0.4, partly), after an adversarial review (three lenses, a
verifier each):
- **Offers.** The pool reads the partition's nodes with `scontrol -o show
  node`, at most once a minute (an acquisition plans on that scan; the
  rescan of offers older than the grace period was dropped in E1's review,
  since it could break the minute spacing). A node is offered only in state IDLE or
  MIXED without any flag (drained, planned for a pending job, reserved,
  powered down, ...), and never when a GPU of it is free, idle or partly
  used, so CPU ranks do not strand a GPU. Cores a site keeps for GPU jobs
  (`RestrictedCoresPerGPU`) are not counted. Slots are physical cores over
  the job's CPUs per task.
- **Fabric.** Palmetto adds a matching-OR constraint over its interconnects
  to every job (`Features=[interconnect_10ge|...|interconnect_ndr]`), which
  a separate satellite job does not inherit. The pool reads the base job's
  constraint, keeps to every one of its fabrics the base node carries (E1:
  interconnect_hdr and interconnect_25ge) and offers only nodes carrying
  them, so one MPI job never spans two fabrics. A satellite names its nodes
  and passes no `--constraint`: Palmetto refuses one naming several
  interconnects, and adds its own matching-OR, which the named nodes
  satisfy. (Until E1 the pool kept to the first such feature,
  interconnect_25ge, which admitted Ethernet-only nodes, and passed it as
  `--constraint`; E1's rerun found `a&b` refused.)
- **Requests.** One acquisition covers the slots with at most two
  satellites, each naming its nodes (`--nodelist`), so Slurm cannot place
  one on a node the scan did not offer (the first version asked for whole
  nodes by count, which Slurm could have met with an idle GPU node): whole
  idle nodes first, every slot, then the slots still needed from spare
  cores, both at the base job's memory per CPU (the first version asked
  `--mem=0` for whole nodes, which Palmetto refuses: E1). Whole nodes are
  taken by best fit (owner, 2026-10-15): the smallest node that covers the
  slots still needed, the largest while no single node does. The first
  version took the largest first, which on the idle list of 2026-10-15
  would have held a 192-core Genoa node (node0463) for E1's 64 ranks; best
  fit takes the 64-core node0422, and the run grows into further nodes when
  it needs them. Satellites are not requeued, and their time limit comes
  from the manager's job end.
- **Start window.** A satellite may take GRACE_S (20 s) plus the site's
  bf_max_time and bf_interval (`scontrol show config`; Slurm's defaults
  30 s each): in a busy partition the main scheduler stops at the first
  pending job it cannot start, so a low-priority satellite usually starts
  in a backfill cycle, and one submitted while a cycle runs waits for the
  next (the first version allowed one bf_interval: E1's review). A
  satellite that does not start is cancelled with its pending reason
  logged. The acquisition bound passed to the controller is the pool's
  grace period plus 20 s for the first ssh check until one is measured
  (100 s with Slurm's defaults, which `controller.ACQUISITION_BOUND_S`
  mirrors as its fallback; 70 s before).
- **Holding.** A satellite lets go only after three empty answers in a row
  about its parent, a minute apart, so a scheduler timeout does not end it.
  Its start file carries tasks and CPUs per node (with SMT the slots are the
  cores allocated).
- **Launch.** Open MPI launches over satellites get `--prefix` of the mpirun
  in use when its remote daemon lives there (not with an Open MPI 5 built
  on an external PRRTE) and no tree spawn.
- **Manager.** A release keeps the manager's slot on the first node (the
  hostfile could otherwise come out one slot short, which Open MPI refuses);
  the controller is told how many hosts a growth would add (several for a
  spare-core split); a retry records every host a blacklisting gave up.
- **Tests.** 21 new fake-Slurm tests; the full suite (433 tests) passes. Not
  yet run on a cluster: E1's grow run tests it.
- **Still open in P0.4:** `sbatch --test-only` before submitting, a manager
  heartbeat for satellites, the CPU partition of the base node type (the
  job's partition is used). P0.1c (asynchronous acquisition) stays open: an
  acquisition blocks the manager for up to its grace period (plus 20 s for
  the first ssh check) while the simulation runs on.
- During that review a reviewer's test appended a synthetic line to
  `cluster/results/e0_17228466/seed0/n48/segments.jsonl` through a symlink;
  the line was removed and the file is byte-identical to the original again
  (6367 bytes, 8 lines, mtime restored). No other result file changed.

E1 drops the static two-node reservation (owner, 2026-10-14): one job runs
`example_couette` with a fixed schedule 60 -> 32 -> 60 md ranks on its node,
then 60 -> 126 -> 60 growing through satellites (`cluster/job_e1.slurm`).

**Run length for the validation runs (owner, 2026-10-14; decision 5).**
`example_couette` runs 10,000 exchanges: MD `run 100000` (every 10 steps)
and DPD `run 10000` (every step), its only change. A validation run should
take 10-20 min. E1 measures how long it takes at 32, 60 and 126 md ranks.

**E0 sizing: widening keeps the example's balance count inside one node.**
`cluster/job_size.slurm` (code 3eb1570d) ran twice:
- job 17180458 on 40 cores and one A100 40 GB of node2096 (56-core type,
  Xeon Gold 6258R);
- job 17166672 on all 64 cores and two A100 80 GB of node0410 (64-core type,
  Xeon Platinum 8358), the type of the Gate A check node0284.

Every run finished with rc 0. Results:

| | 56-core, 40 cores | 64-core, 64 cores |
| --- | --- | --- |
| md counts | 36, 18, 9 | 60, 30, 15 |
| balance count at width 1, 4, 10 | 9.4, 17.0, 18.9 | 15.0, 23.8, 26.8 |
| limit as the width grows | about 19 | about 27 |
| per unit of area k (k 16 to 100): a, b, g0, g1 (ms) | 186.4, 1.764, 10.19, 0.06272 | 175.2, 1.097, 6.86, 0.02241 |
| GPU active at width 10 | 1266.9 ms at 36 ranks | 827.8-845.6 ms at 60 ranks |
| of which the reservoir's host-side styles (DPD alone) | 674.6 ms | 362.9 ms |
| device floor (DPD alone, bare) | 51.6 ms | 39.7 ms |
| MUI work at width 10, 9-36 or 15-60 ranks | 256-341 ms | 233-336 ms |
| GPU active in mode mean at width 10 | 973.3 ms | 539.8 ms |

- Widening by area k scales a, b, g0 and g1 together, so the balance count
  levels off: about 19 and 27 md ranks, below one node's ceiling (38 and
  62). Two or more nodes are not reached by widening.
- Most of the GPU peer's time is host work, so its speed follows the host
  core: the 64-core type's GPU peer is about 1.5x faster on the same input.
  The two styles without a Kokkos version (the reservoir's dynamic group and
  its atom-style addforce) take 53% of it at width 10 on the 56-core type,
  MUI work 27%, the device 4%.
- In atom mode the GPU rank sends its whole push frame (3.8 MB at width 10)
  to every md rank, which is half of g1; the other half is contention.
- The levers the job priced would raise the balance count at width 10 to
  42-51 (without the reservoir's host-side styles), 23-41 (mode mean), or 33
  (the DPD solver on two GPUs, not supported by mscouple). The owner
  rejected them (below).

**Owner decisions 2026-10-13 and 2026-10-14.**
1. E0 runs the package example widened 5x through its own input variables
   (2026-10-13).
2. No experiment changes the user's MD or DPD scripts or their setup
   (2026-10-13): no moved ownership split, no reservoir removed or replaced
   by Kokkos-resident styles, no switch to mode mean. "User has already
   specified atoms, geometry, and everything"; mscouple must solve the
   problem as written. Experiments set only a script's own index variables
   (size, run length, seed, profile output). Growth is shown where md is the
   bottleneck for the problem as given: a job that starts below the balance
   count grows into idle nodes. The lever runs are not pursued.
3. Final goal (2026-10-14): a simulation like `example_couette` starts on
   one 64-core node with one A100, the algorithm takes idle nodes, and the
   run ends on more than 100 cores, about 105 md ranks. E3's workload is
   therefore `example_couette` (no longer a smoke case only), and E0 runs on
   the same node type and allocation.

**E0 job.** `cluster/job_e0.slurm`, `cluster/e0.sh`, `cluster/lib.sh` and
`cluster/e0_report.py`, an array of three seeds:
- Each task holds all 64 cores and one A100 of a 64-core node: 62 md slots,
  one for the GPU peer, one for the manager.
- It runs the example widened 5x (370,000 md atoms, 330,000 DPD particles)
  at md counts 60, 48, 30, 28, 24, 15 and 10, chosen by grid shape: for
  targets of 1, 3/4, 1/2, 9/20, 3/8, 1/4 and 1/6 of the ceiling, the grid
  candidate nearest the target among those whose shape factor is within
  `grid.GRID_TOLERANCE` of the best within `grid.NEARBY_FRACTION` of it. The
  predicted balance count, 25-28, falls among 24, 28 and 30.
- Two baseline-only counts also run:
  - the ceiling, 62, for use-all and static-at-start;
  - 46, the controller's first release probe from that start
    (`_probe_pick`: the largest candidate at or below 62 x 0.87/1.13).

  Their grids are slabs that `grid.candidates` admits because they need one
  ghost swap per dimension: 2x31x1 (shape factor 1.70) and 2x23x1 (1.46),
  against 0.80 for 60 = 5x6x2. The fits leave them out, so their residuals
  are the slabs' md active-service excess. The report also fits the pair
  alone, as the controller first would. At 62 the GPU peer sets the cycle
  (about 101 against 232 ms predicted), so the start's wall-time cost is the
  static-at-start gap.
- Run orders are descending (seed 0), ascending (seed 1) and shuffled (seed
  2). Each task ends with its first count again, which measures the drift
  over the task.
- Each count is one static run (`--no-grow`) of 2000 exchanges in four
  same-count segments, with 10-exchange windows and the profile fix sampling
  once. A task takes about 1.5-2 h.
- `e0_report.py` uses the controller's own statistics: window scatter, lag-1
  autocorrelation, and the variance between segments and between seeds.
- It replays each segment's windows through `controller.SegmentTelemetry`
  for the window at which the stationarity test first passes, and for the
  CUSUM alarms over the windows it watched, false ones on a static run. The
  CUSUM arms only after 26 tau steady windows, so E0 watches about 2000
  windows: it can show a gross excess over the design rate of one in 3600,
  not measure the rate.
- It also gives:
  - the drift, with its standard error;
  - the transition cost;
  - md's grid and shape factor;
  - the a/n + b and g0 + g1 n fits with the balance count;
  - the oracle static, use-all and static-at-start baselines as per-seed
    ratios with standard errors.

  It flags a seed whose jobs ran different code, and a pair split across a
  resubmission.
- The P1.7 A/B is left out while owner decision 2 of Status 2026-10-13 is
  open.
- An adversarial review (three lenses, a verifier per lens) found that the
  first design's counts 62, 46, 31 and 23 were slabs (2x31x1, 2x23x1,
  1x31x1, 1x23x1), which would have biased b and the balance count. It also
  found smaller defects, all fixed:
  - Slurm calls closer than 60 s between runs: the manager polls squeue
    until it exits;
  - a report trap that could not run under Slurm;
  - provenance overwritten by a resubmission;
  - a wait column that was not the controller's;
  - baseline gaps from mixed seed sets;
  - no flag for retried segments.
- A second review checked those fixes (three lenses, a verifier per lens).
  It confirmed them and found smaller defects, all fixed:
  - a CUSUM rate counted over windows the CUSUM never watched;
  - the controller's probe count 46 not run;
  - the resubmission check skipped after a job that died before writing
    its settings;
  - drift and baseline pairs split across a resubmission not marked;
  - a code change between a seed's jobs not flagged.
- **Open (owner):** `grid.candidates` admits any grid that needs one ghost
  swap per dimension, whatever its shape. On the E0 box that includes 62 =
  2x31x1, the derived start on a 64-core node, and 46 = 2x23x1, the first
  release probe from it. So the controller's first fit there rests on two
  slabs; E0 measures what they cost. Whether candidates should also pass
  the shape test is a P0.6b question, decided after E0.
- Desktop smoke tests (`lammps/build_kk_ada89`, width 1, 400 exchanges in
  two segments) passed:
  - a run at given counts, and one at derived counts (6, 5, 3, 2 and 1, the
    ceiling 7 as baseline, shuffled, then 3 again), each with rc 0 and a
    full report;
  - a resubmission into the same directory kept every run;
  - one with changed settings stopped before running and put the earlier
    job's files back, and a matching one after it was accepted.

  Their timings are no measurement: other work ran on the desktop at the
  same time.

**What the final goal still needs.**
- **`example_couette`'s balance count on Palmetto.** 105 is the desktop's
  b = 0 pick from one count (7 ranks) with the -O0 GPU build; n* was 108.7,
  171 and 427 at b = 0, 5 and 10 ms. The -O3 GPU peer is faster, which
  raises the balance count. The strong-scaling floor lowers it: 51,000 atoms
  with a 12 Å ghost cutoff leave about 490 atoms per rank at 105 ranks. E1's
  fixed schedules measure md at 32, 60 and 126 ranks on one and two nodes.
- **Whole-node growth.** With 62 md slots on the GPU node, the candidates
  above the held slots are one per added 64-slot node: 126, 189, 252
  (`grid.candidates` for `example_couette`'s box). 62 itself is not a grid
  candidate for that box; 60 is the largest up to 62. After one satellite
  the controller picks the wall-time optimum inside the 126 held slots.
- **Run length (owner decision 5, decided above: 10,000 exchanges).** As written, `example_couette`
  runs 5000 exchanges (MD `run 50000` at every 10, DPD `run 5000` at every
  1), about 2 min at 60 ranks. That is too short for growth to pay: idle
  nodes are polled 60 s apart, a satellite has 20 s to start, and the
  controller needs windows at each count. The run length is in the scripts,
  so under decision 2 the owner sets it for E3, as a user would for a
  production run. The 5 ps run developed the Couette profile only within
  about 25 Å of the moving wall.
- **Gate C.** P0.1c (asynchronous acquisition) and P0.4 (the satellite
  path: idle CPU-only nodes, `--prefix`, slots per node, partition, `sbatch
  --test-only`) are not implemented. `elastic.py`'s 2026-10-13 fixes (no
  `--exclusive`, 60 s spacing) have not run on a cluster. E1's satellite
  step tests them.

Order: E0 now; Gate C on the desktop (fake SLURM); E1 on `example_couette`;
then E3 at the owner's run length.

## Status 2026-10-13

**The desktop GPU build compiled its host code at -O0.** `lammps/build_kk`
was configured on 2026-07-09 with an empty `CMAKE_CXX_FLAGS_RELEASE` (a
failed first configure keeps it empty). nvcc_wrapper then passes no -O to the
host compiler, so all host code ran unoptimized: MUI (header-only, compiled
into the coupling fix), the fix itself, LAMMPS's host-side fixes, the KOKKOS
package's host code and kokkoscore. Device kernels were optimized (the ptxas
default). The desktop GPU-path runs used this build: the Gate A and Gate B
desktop runs, `autotune_verify_20260805` and the `example_couette` runs. No
run records its build flags, but the build tree dates from 2026-07-09 and
every retained GPU run's MUI fetch (15-22 ms per exchange) matches the -O0
build, not the -O3 one (about 1 ms). The CPU build `lammps/build`, the SPH build
`lammps/build_gpu` and both Palmetto builds are -O3 (`remake_cluster.sh`
pins the flag). An adversarial review found it while checking the E0 sizing
job, and its measurements were re-checked the same day:

- **A new desktop build.** `lammps/build_kk_ada89` (`SKIP_CPU=1 bash
  remake_cluster.sh`, host -O3) passed `cluster/check_build.sh`;
  `cluster/check.sh` and `cluster/size.sh` select it. `lammps/build_kk` stays
  only to reproduce older runs. AGENTS.md and `mscouple/README.md` now say to
  pin the flag.
- **The size of the effect.** These numbers are for the package example,
  profiles off, from the sizing script's desktop test on both builds.
  - At width 1, the GPU peer's active service is 12.4-12.5 ms at -O3 against
    30.4-30.5 ms at -O0, and its MUI work is 1.0-1.1 ms against 18.0-18.2 ms.
  - At twice the width (4x the area) the active service is 30.1 ms against
    107.1-107.8 ms, and the MUI work 4.5-4.6 ms against 79.4-79.6 ms.
  - The retained same-case runs agree: the DPD peer's MUI fetch is 15.19 ms per
    exchange on the GPU at -O0 (`segments_null_continuous`) and 0.97 ms on
    the -O3 CPU build (`segments_det_continuous`).
  - On Palmetto at -O3 and width 1 it is 2.1-2.5 of 15.1-17.4 ms, on a
    slower core.
  - With an optimized GPU peer the desktop is MD-bound at width 1: md's a/n + b
    (a 73 ms·ranks, b 6.0 ms) meets 12.4 ms at about 11 md ranks, above the
    7-rank ceiling.
- **P1.7's 14% gap.** It was the -O0 build. The review's desktop A/B found
  MUI fetch 15.0 ms in a statically linked -O0 executable against 18.0 ms in
  the shared library: unoptimized code calls through the PLT. With the MUI
  code at -O3, the fetch was 1.00, 1.00 and 0.99 ms static, shared and through
  the driver. On `lammps/build_kk_ada89` the same pair (width 1, 3 md ranks,
  100 exchanges, two repeats each) gives:
  - MUI fetch 0.98-0.99 ms per exchange as plain executables against
    0.99-1.00 ms through mscouple;
  - coupled loops of 29.8-30.0 against 30.2 ms per 10 steps.
- **What remains of the GPU peer's time is mostly host-device copies.** With
  the MUI code at -O3, compiling the host-only LAMMPS files at -O3 as well
  moved its solver part by 4% (12.44 to 11.97 ms). The rest is device-host
  synchronization that non-Kokkos styles in the user script force: the
  reservoir's dynamic group and its addforce with an atom-style variable.
  - The desktop -O0 build's Nsight trace shows about 19 cudaMemcpy per step.
  - Alone at twice the width (`cluster/size_dpd.in`), the DPD peer takes
    24.7 ms per 10 steps. 17.0 ms of that is those two styles; the device
    floor without them is 6.3 ms.
- **Affected, marked "host -O0" where they stand:**
  - the host-service figures and their consequences: item 3 of the Summary,
    the desktop testbed (MUI fetch 15.3 ms, the 27 ms
    floor, zero headroom, the 2x ceiling) and Step 4's ceiling argument;
  - the evidence register rows for the testbed, the accelerator's MUI slope,
    the product-path gap and `example_couette`;
  - the structural caution about g1 (the desktop slope is 8-10x Palmetto's
    0.008-0.012 ms/rank);
  - the desktop balance point and the Gate B desktop g1 fits and
    percentages (Desktop v5 and 10-08, the Claim);
  - the research question's host-service regime, the P2 receive-side item,
    and "Hardware venue".
- **Unaffected:**
  - the mechanism evidence (stop agreement, null relaunch, replay, restart,
    continuation, transition costs);
  - everything measured on the CPU build, including the CPU-DPD runs and the
    md-side fits;
  - the physics and acceptance results (device code was optimized, and the
    host -O level does not change the dynamics);
  - all Palmetto results.
- **Owner decisions open (not applied):**
  1. The research question's "regime where the accelerator's cycle is
     dominated by host-side coupling service". It is seen only on the -O0
     build; at -O3 MUI work is 8-15% of this workload's GPU cycle. Keep it
     with another workload, rephrase it as transfer-bound service, or drop it.
  2. P1.7: close it on the A/B above, and drop E0's 63-rank
     product-versus-executable A/B, or keep one confirmation run on the
     cluster.
  3. The P2 receive-side item and the 2x ceiling: retire them, or motivate
     them from -O3 shares.
  4. Desktop loop percentages (the Claim, Gate B desktop runs): re-run one
     GPU closed loop on `lammps/build_kk_ada89` before citing any. The
     desktop is MD-bound there up to its ceiling, so those decisions happened
     in a regime only the -O0 build produced.

**Growth on Palmetto 2 (`elastic.py`).** The two defects the Gate A checks
exposed (Status 2026-10-12) are fixed; neither change has run on a cluster
yet, so E1's satellite step tests them:
- A satellite asks for every slot of its idle nodes and no longer passes
  `--exclusive`, which Palmetto 2 refuses. The full task count keeps other
  jobs off the nodes' cores.
- Repeated scheduler queries are at least `SLURM_POLL_S` (60 s) apart. The
  idle-node list is cached that long, acquisitions begin no sooner after the
  previous one, and each satellite checks its parent job once a minute.
- A started satellite writes its node list to `satellite.<job>.nodes` in the
  run directory, so the manager waits on the file instead of calling squeue
  every second. If no file appears within the 20 s grace period, one squeue
  decides.
- 6 new fake-SLURM tests cover the pacing, the start file, its fallback and
  the script under `sh`; 412 tests pass.

`md_dpd_couette/job_autotune.slurm`, the offline harness's job, still asks
for `--exclusive`.

**E0 sizing job.** `cluster/job_size.slurm`, with `cluster/size.sh`,
`size_dpd.in` and `size_report.py`, was reviewed before submission. Widening
the package example raises both peers' work with the particle count, so its
balance count tends to a limit. The review predicts 25-50 md ranks on
Palmetto, below one node, and the desktop -O3 test levels off near 16 within
its 7-rank ceiling. So the job also prices the levers in the same allocation:
- the DPD peer alone, with and without the reservoir's host-side styles and
  the profile fix, on one and two GPUs;
- one coupled run in mode mean.

In the desktop test, removing the reservoir's host-side styles would raise
the balance count at twice the width from 15 to about 59, and with mode mean
to about 195 (estimates that add the parts). Which E0 workload to run (the
widened example, Kokkos-resident replacements for those two styles, a
two-GPU accelerator peer, mode mean, or a heavier MD side) is for the owner
to decide from the job's report. Decided 2026-10-14: the widened example as
written (Status 2026-10-14).

## Status 2026-10-12

**Gate A cluster checks on Palmetto 2: passed on one node.** The code is
branch `cluster-gate-a` at commit fd624277; the commits after it, up to
14a82479, change only the venv setup and its runbook. `cluster/check.sh` ran in two jobs on partition
work1, with the order and expected values in `cluster/README.md`. Each
`cluster/check_report.py` report has 59 of 59 checks passed, no WARN and no
SKIP:

- job 17118097: all of node0284 (64 cores, Xeon Platinum 8358, A100 80GB
  PCIe). 64 slots, ceiling and start 62, manager core 63.
- job 17119969: 16 of the 56 cores of node2103 (Xeon Gold 6258R, A100 40GB
  PCIe). 16 slots, ceiling and start 14, manager core 30, the last allowed
  core. Whole A100 nodes were slow to come free, so this quarter-node job
  ran alongside.

The build came from `remake_cluster.sh` in job 17074987 on node2118:
- toolchain GCC 12.3.0, Open MPI 4.1.6, CUDA 12.3 and Kokkos 4.6.2;
- outputs `lammps/build` and `lammps/build_kk_ampere80`, each passed by
  `cluster/check_build.sh`;
- Python 3.10.14 from the miniforge3 module, with mpi4py 4.1.2 built
  against the module MPI.

The checksums of the cluster's `mscouple/`, fix sources, `remake_cluster.sh`
and check scripts equal the desktop's. Only `env.sh`, `setup_venv.sh` and
`job_build.slurm` differ, by those later commits. The plan rows P0.1b, P0.5, P0.7, P0.8,
P0.9 and P0.10 record what each check established. The runs also showed:

- **Transition cost.** A boundary on the cluster costs 1.2-3.2 s, against
  0.5-0.75 s on the desktop. The difference is start-up time, and it grows
  with the rank count. The span from interpreter start to imports done
  includes mpi4py's `MPI_Init`, which waits for every rank to start Python
  from the shared filesystem: 0.3-0.5 s at 8-16 ranks and 1.3-1.9 s at
  45-62. Opening `liblammps` takes 0.2-0.4 s and the mpirun teardown
  0.2-0.4 s, while `write_restart` and `read_restart` take hundredths of a
  second. The cost key, node count and launch path, does not separate rank
  counts.
- **The example is GPU-bound on both node types.** On node0284 at 45 ranks
  the cycle is 16.8 ms, with GPU active service 16.6 ms and CPU 6.5 ms;
  `auto` released 62 -> 45 through the probe at its safety boundary. On
  node2103 at 14 ranks the cycle is 24.1 ms, with GPU 24.0 ms and CPU
  17.5 ms; `auto` held at 14. For the same input, the GPU peer's active
  service depends on the node type, not on the MD rank count: 15.2-16.7 ms
  at 16-62 ranks on node0284, and 23.4-24.4 ms at 4-14 ranks on node2103.
  So E0 pins one type (Hardware venue).
- **Growth defects on Palmetto 2.** Neither has run yet: every check run had
  `--no-grow`. Both must be fixed before any growth run (E1's satellite step,
  E3). Fixed in `elastic.py` on 2026-10-13 (Status 2026-10-13), except
  `job_autotune.slurm`.
  - `elastic.py` submits satellites with `--exclusive`, which Palmetto 2's
    submit filter refuses ("The --exclusive/--oversubscribe flags are not
    permitted"). `md_dpd_couette/job_autotune.slurm` requires it too.
  - `elastic.py` polls Slurm faster than the site's rule of at least 60 s
    between calls. The sinfo cache lasts 30 s, the satellite's squeue loop
    sleeps 30 s, and squeue runs every second for 20 s after a submission.
- **Not checked on the cluster:** a multi-node allocation; multi-host
  transition costs and `solver_by_host`; a job end reached at the time
  limit; a retry; preemption. Owner jobs preempt work1 jobs, so the check
  jobs use `--no-requeue`.

## Status 2026-10-09

**Final review of v5 and its fixes (v6).** A last review workflow (83
agents: finders for the v5 code, its tests, the documents and the numbers,
two refutation lenses per finding, a completeness critic) upheld 38 of 39
findings (8 medium, 30 low) and the critic added one (medium); the one
refuted asked for a limit this file already lists. Fixed the same day:

- A probe segment that failed after its telemetry was steady (medium, two
  findings). v5 kept such a segment in the regime history, so the retry
  paired across the failure and the documents' "feeds nothing" held only
  for an early failure. The manager now tells the controller of every
  retry (`Controller.forget_segment`; a reload reads the manager's `retry`
  events in `segments.jsonl`): the boundary to the retry forms no pair,
  also when the failed segment died before the controller read it, and a
  change the failed segment decided, never launched, is not verified (the
  last two from the check of v6, below). What the failed segment measured
  before it failed stays: an operating point it reached and a pair across
  its own first boundary. So a probe segment that fails before its first
  stationary consult leaves no measurement, and the probe may be named
  again; a later failure keeps what the probe measured (the probe count's
  operating point and the probe's own boundary pair), which ends probing.
- The record of a probe (critic, medium). `probe_pick` as a key of the
  record state rewrote every hold that alternated with a non-stationary
  one, which defeated the geometric record rate while a probe was named. A
  hold that names a probe is now written as an event when the record
  written before it named none (first the first such hold of each segment,
  which after a regime change lost the hold a probe rests on: the check of
  v6), and the key is no state.
- Documents (medium and low): the c2 light and h_c_gpu light accounts and
  the flat rows' drift below (they were wrong in the first v5 text); the
  desktop runs' mechanism (a regime change at window 99, not the halves
  dropped at window 39) and their log claims (dangerous builds are printed
  only by the first segment's uncoupled setup runs and the last segment's
  final chunk); the G1 contract (the count a probe left is offered only
  while unbanned and reachable); the start snap (a return to the count a
  probe left re-arms it, and the controller may return to a start the snap
  left when a probe left it too); the README's Start bullet (the
  safety-checkpoint move needs the count predicted no slower), its grid
  section (two exceptions to grid-good moves: a revert and the probe's
  return) and its Probe bullet (the failure path above; a run or job
  shorter than about an hour never probes; a probe folded on a boundary
  that turns final carries into the next job's restart without its
  boundary pair, which is documented, not changed).
- Tests: 402 in `mscouple/tests` (396 before; controller 136, manager 131)
  and 4 in `md_dpd_couette/test_acceptance.py`: `ReviewThreeTests` (a
  stationary probe segment that failed, with the paired control; a
  same-count retry against a failed segment, early and late; the probe's
  home banned or out of reach; the first hold naming a probe written
  without rewriting alternating holds; the line's error held below
  acc_low), `ReviewThreeManagerTests` (a retry calls `forget_segment`),
  `LoopSummaryTests` (the results page counts the manager's records
  apart), and three log-wording assertions made exact; a vacuous assertion
  was removed. Each of eight mutants that revert one fix (the forget gate,
  the manager's call, the probe event, the probe key back in the state,
  the ban and reachability guards, the line's error, the results page's
  exclusion) fails its test.
- Simulator (v6): on the final v6 code (after the check below) the
  fixed-charge matrix (main 190, drift none and strong 380, no safety
  boundaries 190, constant gap 50, elastic stress 30, pinned start 36)
  matches v5 run for run in its final count, decision boundaries,
  boundaries, wall time and consults. `decisions.jsonl` shrank in the 210
  matrix runs that name a probe and grew in none, 142.0 -> 123.7 MB in
  all, most where a probe is named for long (the runs without safety
  boundaries, which never take it: 0.42 -> 0.17 MB). The simulator has no
  failures, so `forget_segment` and the retry paths rest on their unit
  tests.

**Check of v6** (evidence register). A compact review workflow (32
agents: finders for the v6 code and tests and for the documents and their
numbers, two refutation lenses per finding) upheld all 15 findings it
raised (5 medium, 10 low). Fixed the same day: a change the failed
segment decided was still verified at the retry, against that segment
(medium: now skipped, also after a reload); a failed segment the
controller never read still let the retry pair with the segment before
it (now no pair across any retry boundary); writing only each segment's
first hold that names a probe lost the hold a safety boundary's probe
rests on after a regime change (medium: now any such hold after a record
that named none); a forced release onto a banned count called it "the
largest allowed count" (now "the largest count the slots place, since no
allowed count is left", and the G1 contract states the exception); the
documents (the probe's own pair survives a late failure; the c2 light
seed 4 account; "once per run unless its segment fails" qualified; the
h_c_gpu move's cost as the drift-free 0.46%, 0.27-0.43% under the run's
drift; the dangerous-build statements of five run notes; the flat rows'
strong-drift figures; three run notes' load sampling, about every 11 s;
the v5 register row); and one log assertion made exact. 406 unit tests in
`mscouple/tests` pass (controller 140, manager 131) and 4 in
`md_dpd_couette/test_acceptance.py`; each of eight more mutants that
revert one of these fixes fails its test.

**Second review and its fixes (v5).** A second review workflow (102
agents: a finder per fix of the first review, then the completeness pass
the first review had not finished, every finding through refutation
lenses) upheld 32 findings and refuted none: 6 medium and 26 low (tests a
mutation passes 8, documents and claims 8, new paths 6, harness, records
and simulator 4, fix correctness 3, completeness 3; journal of workflow
`wf_13b8df35-16a` in the session directory). Each is addressed in the
code, its tests or the documents (`controller.py`, `manager.py`,
`md_dpd_couette/figures.py`, the README, the tests; no C++, no
user-facing parameter):

- A failed probe segment (medium). The manager retries a failed segment at
  the count it left, so the run did not stay at the probe count as
  documented, and a pair formed from the failed segment's unsteady windows
  could end probing or drive a release. A segment now enters the
  controller's regime history (the previous regime that the accelerator
  pair and the relaunch pair are matched against, `_change_due`,
  `_relaunch_due`) only once it reached stationarity, so a segment that
  failed before then feeds nothing, and the retry at the count left names
  the probe again (a later failure is v6's: above). Documented: a job end
  that cuts the probe segment leaves the run at the probe count, predicted
  no slower; a run or job shorter than about an hour has no safety
  boundary and never probes.
- The count a probe left (low). It stays a return target (`probe_home`,
  rebuilt from `decisions.jsonl` on reload), grid candidate or not, so a
  probe measured slower can be undone under the ordinary rule even with no
  candidate between the two counts. The move back is marked
  `probe_return` in its record, and the manager launches it without its
  grid snap, as it does a revert (contract G1 now lists it beside the
  count running and the count a failed change left). The mark came from
  the first v5 simulator run: without it the manager snapped the
  controller's 62 to 60, and where no candidate lies between it would have
  held.
- Manager (low). A retry restarts the safety clock, so it is not given an
  overdue boundary at its count before its first consult. Under
  `--safety-interval` the start log no longer promises an exposure bound
  that a pending verification can exceed; with `--boundaries` it says the
  option has no effect, and `run.json` does not record it. "Same-count" is
  gone from the module docstring and the safety-boundary log line.
- Records and results page (low). `probe_pick` joined RECORD_STATE_KEYS,
  so the hold that names a probe is written (v6 writes it as an event
  instead: above); `figures.py` no longer counts the manager's own records
  (start snap, probe) as controller proposals or consults and reports them
  as `manager_moves` and `probes`.
- Documents (medium and low): the tie rule in the controller module
  docstring; the ProbeTests docstrings; the README's Start, Safety
  checkpoints and Probe bullets; in this file the Gate B misses (not all
  structural), the desktop run on the fixed code (its accelerator floor
  was lifted in segment 2; its `run-config.txt` corrected), the v4
  simulator statements and the P0.2 row's account of the h_c_gpu miss.
- Tests (medium and low): 396 in `mscouple/tests` pass (384 before;
  controller 131, manager 130, driver 77, elastic 36, grid 15, monitor 7):
  `ReviewTwoTests` in `test_controller.py` (a tie beyond the slots held; a
  close count below that alone excludes the probe; the accelerator line
  held one step below the smallest count measured, from a run above it; a
  failed probe segment that feeds nothing and a probe named again; the
  return target with its `probe_return` mark and a reload; a replacement
  reason that names the count running), `ReviewTwoManagerTests` in
  `test_manager.py` (each fold only on the latest successful consult of
  the segment, through `consult_controller`, the start snap's with a
  record that predicts it no slower; a retry restarts the safety clock;
  the override with a fixed schedule; the log line) and a manager test
  that launches a `probe_return` off the grid. The retry's clock, the
  start-snap fold's freshness and the off-grid launch were each checked to
  fail with their fix reverted. 3 in `md_dpd_couette/test_acceptance.py`.

**Simulator (v5).** The simulator charged each consult's real CPU time to
its virtual clock, so a run's safety boundaries moved by milliseconds with
the host's load and a worker's warm-up, enough to flip a near tie (c2
light seed 2: 4 or 5 decision boundaries from identical code). It now
charges a fixed 3 ms per consult (the median measured, `GBSIM_CONSULT_S`);
an isolated re-run then matched the full matrix in 15 of 15 runs. v3 (main
matrix), v4 and v5 (the full set each: main 190, drift none and strong
380, no safety boundaries 190, constant gap 50, elastic stress 30, pinned
start 36) were re-run with it: no crash or controller error. v5 matches v4
in its decisions except in the flat-accelerator null rows g and i3. With
light transitions 3 of 5 seeds under mild drift (2 of 5 under strong
drift) return from the probe count 45 to 62 at no gain: +0.03 points
against the best static run, inside the 0.06% noise, and one more decision
boundary in each returning seed (median 0 -> 1). With heavy ones the
return is predicted but not taken, so three seeds consult more (321 -> 423
and 475 -> 602 consults under mild drift, 818 -> 824 under strong drift)
and one of them runs 0.76 s longer on the same trajectory (a declined
safety stop re-issued); in the pinned-start set one g light seed returns
from 44 to 62. Under mild drift the accelerator measured at 62 in the
first half hour, before it drifted about 5% slower (the count running
measured 4.8-5.2% slower at the returns), refutes the flat line anchored
at 45 by more than the measured between-segment drift, so 62 is predicted
4.6-4.9% faster (lower bounds 0.2-0.5%) and passes its lazy gate; under
strong drift the two returns follow 9.9% and 12.0% of drift, with 62
predicted 9.0% and 10.7% faster. The drift allowance does not grow with a
measurement's age; that holds for any measured count, and the return
target exposed it here (v4 never offered 62, which is not a candidate).

Decision-only targets, v5 main matrix (38 rows, i5 included): decision
boundaries ≤ 4 in 37 (c2 light 5, as v3 and v4 under the fixed charge; its
seed 2 gives 4 or 5 depending on the consult time charged, so the row sits
on the edge, and 4 was recorded for v3 on 2026-10-08); no transition to a
banned count in 38; monotone rows within 1% of use-all in 11 of 12 (a2
heavy 2.30); static at start not exceeded beyond the noise in 36 of 38 (b3
+0.50 / +0.08); elastic stress 7 of 8 (h_c_gpu light). **Gate B is not met
as stated.** Two misses are structural: a2 heavy pays three heavy
transitions climbing from the first node's share, b3 the one failed growth
the prior predicts from one count (Status 2026-10-08). Two are the rule's.
In c2 light, after the climb 62 -> 121 -> 140, releases inside the slots
held to counts not measured yet, taken without the lazy wait (owner
decision (b)) on predicted savings of 0.2-1.8% with lower bounds of
0.1-0.2%, add the boundaries: 140 -> 130 in seeds 1, 2 and 4, each
measured no faster and reverted, and 140 -> 136, kept in seeds 1 and 2; in
seed 4 it came first, and a growth back to the measured 140 (predicted
4.3%, lower bound 0.3%), which passed its lazy gate, undid it before the
140 -> 130 release was reverted, so seed 4 ends at 140 (decision
boundaries per seed 3, 5, 5, 2 and 6). The lazy gate acts on none of the
releases. In one h_c_gpu light seed a move back to the measured count 104
near balance (100 -> 104, predicted 5.9% faster, lower bound 1.2%), which
passed its lazy gate, is 0.46% slower in the simulator's drift-free model
(0.27-0.43% under the run's drift); the controller's matched windows
measured the two counts equal (-0.2%, se 1.0%), and the next decision
released to 98. The elastic-stress check flags it because it compares
whole-segment medians (18.4 -> 19.5 ms), which the segment's drift
confounds.

**Desktop (v5).** (Host -O0 GPU build: its accelerator figures and g1 fit are
inflated, Status 2026-10-13.) `results/gateB1009_auto_gpu_v5` repeats
`gateB1008_auto_gpu_fix` (derived start 7, the ceiling, `--safety-interval
120`) on the v5 code: an end-to-end pass of the manager's run loop, which
the simulator copies rather than runs. The v5 start log line; the null
relaunch at stop 222; the probe 7 -> 5 at the first safety boundary, not
verified; g1 2.22 ms/rank (se 0.24) accepted from its boundary pair and
separated, so 4 ranks were predicted 6.6-7.1% faster, first inside the
noise (the bound fell further when the stationarity check dropped the
segment's oldest quarter at window 39) and then, once a regime change
detected at window 99 had given the drift estimate a third degree of
freedom (t quantile 4.10 -> 3.16, relative SD 6.4% -> 5.2%), with a lower
bound of 0.7%: 5 -> 4 at window 103, marked `lazy_waived`, verified -2.75%
(se 1.26%) over matched windows, then held to the end. Median cycles: 32.2
ms at 7 before its host-side step and 36.1 ms after, 33.8 ms at 5, 33.5 ms
at 4 (about 7% faster than 7 after its step). rc 0, 10000 exchanges on
both peers, clean logs, no foreign load, package at 100 C. Every segment
reached stationarity, so the v5 gating did not act. The v4 run with the
same command dropped its oldest quarter too (lower bound -2.6 to -5.4 ms)
but saw no regime change before its second safety boundary, so its drift
estimate kept 2 degrees of freedom and it stayed at 5: the move to 4
follows the drift sample, not the code.

**Still open**: everything under Status 2026-10-08 and 2026-09-26 for the
cluster (the Gate A cluster checks, Gate C, E0-E4), P1.x and the residual
items of the Gate B rows; restated or new: the probe waits for the first
safety boundary (30 min), a run or job shorter than about an hour never
probes, and a probe folded on a boundary that turns final carries into the
next job's restart without its boundary pair; the drift allowance between
two measured counts does not grow with the older measurement's age;
releases near balance to counts not measured yet, taken without the lazy
wait inside the slots held, add decision boundaries (c2 light); a
near-balance move to a measured count can be slower by a fraction of a
percent that its verification cannot resolve (h_c_gpu light);
`decisions.jsonl` still credits the consults a segment left unwritten to
the next segment's first record.

## Status 2026-10-08

**Owner decisions** (decision log, 2026-10-08), the answers to the two open
Gate B questions and to design limit O1:

- (a) **Gate B target definition.** Gate B is judged on the controller's
  own decisions: decision boundaries (the null relaunch and the safety
  boundaries do not count) and the controller-attributable wall time (wall
  time less the null-relaunch and safety-boundary transitions). The
  structural cost is reported apart: 0.1-0.4% of the best static run with
  light transitions and 0.8-1.2% with heavy ones in the simulator. E2 still
  reports total wall time with every transition.
- (b) **Inside the slots held, no lazy wait.** Adopted as "the point
  estimate, no lazy wait": a change inside the slots held made when its
  predicted saving over the horizon repays its transition. The simulator
  refuted the point-estimate half the same day (below), so what is
  implemented keeps the lower bound everywhere and waives the lazy gate
  inside the slots held for a count not measured yet; a move back to a
  count already measured still waits for its regret.
- (c) **Design limit O1: probe the release direction.** A run that holds a
  count no measurement lies below (typically a start at the ceiling, which
  on one node is the derived start) relaunches at its next safety boundary,
  paid for anyway, at a count the model predicts no slower; the ordinary
  rule decides from the count measured there. This bends owner decision 1
  (ranks are released only when predicted faster): the probe is predicted
  no slower, not faster.

**What changed** (`controller.py`, `manager.py`, `launch.py`; no C++, no
user-facing parameter; backup of the code before the change in
`review-state-2026-09-25/backup-before-2026-10-08/`):

- Lazy gate scope (P0.2, P1.4). The lazy-capacity-provisioning gate now
  applies to a growth beyond the slots held and to a move to a count
  already measured; a change inside the slots held to a count not measured
  yet is taken as soon as its lower-bound gain repays the transition, and a
  gated move does not hold up one that is not gated, though on an exact tie
  a measured count inside the slots held that passed its gate wins. A
  change the gate waived says so in its record (`lazy_waived`, with
  `lazy_pick` naming the gated count whose regret the record carries). The
  lower-bound gate is unchanged.
- Probe (O1). In a converged hold the controller's record names
  `probe_pick`: the largest allowed count inside the trust region whose
  pair with the count running spans MIN_RELATIVE_SPREAD (the spread that
  identifies a fit; 7 -> 5 on the desktop, 62 -> 45 on a 64-core node),
  when the model predicts it no slower, no count below was measured, the
  CPU model is not "flat", and neither the observed counts nor a boundary
  pair span MIN_RELATIVE_SPREAD (so a close start snap, 7 -> 6, does not
  end it). The manager's safety boundary relaunches there (`fold_probe`),
  only on the controller's latest successful result for that segment,
  writing a `probe` record that the controller neither verifies nor
  reverts; an unpinned start snap is replaced by the probe, which lands on
  a candidate, and a start that breaks pinned factors snaps first. Its own
  boundary pair spans the spread and ends probing (a probe segment that
  fails before its telemetry is steady does not: Status 2026-10-09). The
  Couette harness's command line names no probe (it has no safety
  boundaries).
- Accelerator floor. G is no longer floored at the smallest accelerator
  service measured when g1 was accepted from boundary pairs spanning
  MIN_RELATIVE_SPREAD and is conditioned (SE(g1) ≤ CONDITIONING·g1:
  `separated` in the fit); it is then extrapolated one identification step
  below the smallest count measured (to n_min(1-r)/(1+r), r =
  MIN_RELATIVE_SPREAD) and held there below it, never below zero, so after
  a probe the ordinary rule follows the g1 it measured one measured step at
  a time (one pair cannot tell a slope from a knee).
- Developer option `--safety-interval SECONDS` (`launch.py` TEST_OPTIONS),
  which replaces the derived 30-60 min safety interval and the exposure
  bound at the run's and the job's end, for desktop tests of what rides on
  a safety boundary; a pending verification still holds a boundary off up
  to the derived bound; the option is logged at start and recorded in
  `run.json`.
- 384 unit tests in `mscouple/tests` pass (368 before; tests changed to the
  new rule, the lazy-gate tests now mostly beyond the slots held), and 3 in
  `md_dpd_couette/test_acceptance.py`.
- The tie rule, the record keys, the probe exclusions as stated, the
  one-step accelerator line, the fold on the latest successful result and
  the verification wait under the override are the fixes of the
  adversarial review below; the rest was implemented first (v3).

**Simulator, 2026-10-08** (the Gate B matrix of 2026-09-26, same seeds,
plus four single-node scenarios that start at the ceiling of 62: i, the
accelerator growing as G = 10 + 0.08 n (optimum 24); i2, G = 10 + 0.03 n
(optimum 29); i3, a flat accelerator (the probe's null case); i4,
CPU-bound at the ceiling; evidence register). Three variants of (b) were
run on the main matrix (mild drift, light and heavy transitions, 5 seeds):

- v1, as adopted (point estimate and no lazy wait inside the slots held):
  the rollover rows got much worse (controller-attributable loss against
  the best static run: b2 heavy +2.72 -> +11.93 points, b1 heavy +2.47 ->
  +5.07; 11-22 decision boundaries with repeated reverts), because the
  point estimate chased the rollover model's error near the optimum; a2,
  the case the owner question named, ended no better than with the lower
  bound kept.
- v2 (lower bound kept, lazy wait beyond the slots held only): c2 light
  moved between 136 and 140 up to seven times in a run (5 decision
  boundaries median): the predicted order of two measured counts near
  balance flips with drift and the imbalance calibration, and the lazy
  wait is the hysteresis that damps it.
- v3, implemented (lazy wait beyond the slots held and for a move back to
  a measured count).

Controller-attributable loss against the best static run, % (medians over
5 seeds; base = the repaired Gate B code of 2026-09-26):

| Row | Heavy: base | v1 | v3 | Light: base | v1 | v3 | v3 decision boundaries (heavy / light) | v3 structural (heavy / light) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| a | +1.47 | +0.95 | +0.95 | +0.44 | +0.51 | +0.38 | 2 / 2 | 0.94 / 0.21 |
| a2 | +3.72 | +2.30 | +2.30 | +1.20 | +1.01 | +0.87 | 3 / 4 | 0.93 / 0.42 |
| b1 | +2.47 | +5.07 | +1.37 | +0.56 | +1.13 | +0.34 | 3 / 3 | 0.95 / 0.21 |
| b2 | +2.72 | +11.93 | +2.73 | +1.57 | +2.70 | +0.78 | 4 / 4 | 0.81 / 0.25 |
| b3 | +1.01 | +1.04 | +1.04 | +0.60 | +0.61 | +0.61 | 2 / 2 | 0.91 / 0.12 |
| c | +1.38 | +1.33 | +0.71 | +0.25 | +0.88 | +0.22 | 2 / 2 | 0.77 / 0.15 |
| c2 | +1.37 | +1.45 | +0.81 | +0.32 | +0.47 | +0.40 | 2 / 4 (5 under a fixed consult charge) | 0.86 / 0.13 |
| d | +1.76 | +1.24 | +1.24 | +0.61 | +0.69 | +0.69 | 2 / 2 | 0.99 / 0.21 |
| e1 | +1.52 | +0.86 | +0.85 | +0.31 | +0.29 | +0.29 | 2 / 2 | 1.01 / 0.23 |
| e2 | +1.65 | +0.89 | +0.90 | +0.34 | +0.35 | +0.31 | 2 / 2 | 1.17 / 0.27 |
| e3 | +1.50 | +0.91 | +0.89 | +0.34 | +0.48 | +0.31 | 2 / 2 | 0.96 / 0.22 |
| e4 | +1.46 | +1.36 | +0.85 | +0.31 | +0.40 | +0.34 | 2 / 3 | 0.98 / 0.26 |
| g | -0.01 | +0.34 | -0.01 | -0.01 | +0.03 | -0.01 | 0 / 0 | 0.84 / 0.12 |
| h | +1.71 | +1.71 | +1.75 | +0.62 | +0.61 | +0.61 | 2 / 2 | 1.01 / 0.23 |
| i | +24.60 | +5.07 | +5.07 | +24.60 | +5.07 | +4.93 | 1 / 1 | 0.76 / 0.10 |
| i2 | +8.93 | +2.60 | +2.46 | +8.93 | +2.12 | +2.08 | 1 / 2 | 0.81 / 0.10 |
| i3 | -0.01 | +0.34 | -0.01 | -0.01 | +0.03 | -0.01 | 0 / 0 | 0.84 / 0.11 |
| i4 | +0.00 | +0.00 | +0.00 | +0.01 | +0.01 | +0.01 | 0 / 0 | 0.87 / 0.12 |

(v1 also carried the first form of the probe, which in g, i3 chained probe after probe toward the balance point: +0.34 points heavy; the probe now ends after one boundary pair. g and i3 differ only in the node count, 4 and 1: the derived start is 62 in both.)

Decision-only targets (owner decision (a)), main matrix: decision
boundaries ≤ 4 in 36 of 36 rows as recorded (the base met it in its 28; c2
light's 4 depends on the consult time the simulator charged: 5 under a
fixed 3 ms charge, so 35 of 36: Status 2026-10-09); no transition to a
banned count (36 of 36); monotone rows within 1% of use-all in 11 of 12
(base 5 of 12): a2 heavy misses at 2.30%; static at start not exceeded
beyond the 0.06% noise in 34 of 36: b3 misses at +0.50% heavy and +0.08%
light (base +0.47%, +0.07%); elastic stress 7 of 8 (base 8 of 8): in
h_c_gpu light one of five seeds made one growth inside the slots held near
balance (100 -> 104) that the harness's segment-median check flags as
slower (about 0.3-0.5% slower in the simulator's model, measured equal:
Status 2026-10-09); the growth onto the new node, crash-free runs and the
wall time against static at start (-31%) pass. **Gate B is therefore still
not met as stated.** Two misses are structural rather than the rule's, and
two are the rule's (the elastic h_c_gpu light seed, and c2 light at 5
decision boundaries: Status 2026-10-09): a2 heavy pays three heavy
transitions (22-54 s) climbing from one node of an 8-node reservation to
442 ranks while use-all (511) is optimal, which no rule that starts at the
first node's share and steps within the trust region avoids; b3 pays the
one failed growth the prior predicts from one count, which any rule that
explores growth from one count pays. Literal numbers (every boundary,
whole wall time): monotone rows +0.5-0.6% against use-all with light
transitions (a2 +1.2%) and +1.8-2.1% with heavy ones (a2 +3.2%); base
+0.5-0.7% (a2 +1.6%) and +2.4-2.5% (a2 +4.7%).

Start at the ceiling: i +24.6% -> +5.1% against the best static run (-15.7%
against use-all, which here is static at start); i2 +8.9% -> +2.1 to
+2.5%; i3 (flat) and i4 (CPU-bound) unchanged (no loss: the probe moves
62 -> 45 at no cost in i3, and i4 proposes no probe). Most of what i still
loses is the first 30 minutes at 62 before the first safety boundary; a
probe on a boundary of its own cannot be justified from the priors, which
predict no gain (owner decision (c) rides on a boundary paid anyway).
Without safety boundaries (the ablation) there is no probe and i stays
at 62. Under strong drift the heavy rows improve (b1 +3.25 -> +1.37, d
+4.85 -> +1.17, c +2.01 -> +0.72) and the light rows take more
exploratory moves (b2 light: 7 decision boundaries, 7 reverts; e4 light
+0.32 -> +0.46).

**Adversarial review, 2026-10-08** (evidence register). A review workflow
(six dimension finders, three refutation lenses per finding: code tracing,
reproduction, design intent) raised 24 findings on v3; all were upheld and
reproduced, one medium after verification (the lifted accelerator floor
extrapolated a one-pair g1 below every measurement: in the flat rows i3
and g a ramp-biased pair predicted 45 -> 24 faster, reverted) and the rest
low (a close start snap ended probing; a fold on a stale controller result
after a failed consult or at a retry; `--safety-interval` also dropped the
verification wait; manager docstrings that named the smallest count
predicted no slower; the tie rule; the record of a waived change; vacuous
or misplaced tests; harness records that named a probe). All but one were
fixed the same day (v4); the probe segment that ends before stationarity,
which then forms no accelerator pair, is documented instead. A second
review of the fixes and the completeness pass the first one did not finish
followed (102 agents): it upheld further findings, among them that a
failed probe segment is retried at the count it left, so the run does not
stay at the probe count and can probe again, while a pair formed from the
failed segment's unsteady windows can feed the model; that the elastic
h_c_gpu light miss and, for the fixed code, c2 light's 5 decision
boundaries are the rule's, not structural; and that in the fixed-code
desktop run the floor was lifted in segment 2. Its fixes are in Status
2026-10-09 (journal of workflow `wf_13b8df35-16a` in the session
directory). The simulator re-run of v4 matches v3 within about 0.2 points
in every row (i2 heavy 0.21): i +5.27 / +4.95% heavy / light (v3 +5.07 /
+4.93%), i2 +2.67 / +2.25% (+2.46 / +2.08%: each release below the
measured counts is now its own measured step, and near balance a few are
reverted), the flat rows' false release gone under no drift, and a new
knee scenario i5 (accelerator flat at 12 ms up to 50 ranks, +0.25 ms per
rank above: 15 ms at 62) +25.0% -> +5.0 to +5.3% (one wrong step below the
knee, at equal speed, reverted). c2 light sat at 4 or 5 decision
boundaries between re-runs: the simulator charged each consult's real CPU
time to its clock (a fixed charge since 2026-10-09 gives 5 in v3, v4 and
v5).

**Desktop** (evidence register; host -O0 GPU build, so its accelerator
figures and g1 fits are inflated, Status 2026-10-13). `results/gateB1008_auto_gpu` (derived
start 7, the ceiling, with `--safety-interval 120`): after the null
relaunch every stationary consult named the probe 5; the first safety
boundary relaunched 7 -> 5 and wrote the `probe` record, which was not
verified; the accelerator pair across it measured -6.4% (g1 1.16 ± 0.33
ms/rank, accepted and separated). The 7-rank segment had stepped from 33.4
to 37.1 ms (the host-side step of every larger-count desktop run), and 5
ranks ran at 34.6-35.9 ms, 3-7% faster; 4 ranks were then predicted
3.3-3.4% faster but within the noise (the between-segment variance carries
the 7-rank step as drift, quantile 4.1), so the run stayed at 5.
`results/gateB1008_auto_gpu_from2` (explicit `-np 2`): 2 -> 4 at the first
stationary consult after the null relaunch, with no lazy wait, verified
-26.6% against a predicted 27.8%; it then held at 4, which ran at
34.6-34.9 ms after its own host-side step, where the 2026-09-26 code had
moved 2 -> 3 after a lazy wait and ended at 3 (31.8-32.2 ms): from 2 ranks
the prior predicts 3 and 4 within a few tenths of a millisecond near
balance, and a step that comes tens of seconds into the larger load is not
visible to one boundary pair. Both rc 0, clean logs, 10000 exchanges on
both peers, no foreign load, package at 100 C. Both ran the v3 code;
`results/gateB1008_auto_gpu_fix` repeats the first on the fixed code (its
`run-config.txt` first said the floor was kept; corrected 2026-10-09 from
the records): the override is logged and recorded, the probe 7 -> 5 rode
the first safety boundary again, 5 ranks ran at 33.5 ms against 36.4 ms at
7 after its step (8% faster), g1 1.90 ms/rank was conditioned (se 0.21)
after the probe, so the floor was lifted and 4 ranks were predicted 6%
faster, held off only by the drift-inflated lower bound; after the second
relaunch pair its se rose to 0.49, the floor applied and the prediction
fell to 0.4-2.5%. `results/gateB1008_auto_gpu_from2_fix` repeats the
second on the fixed code and took the same path (2 -> 4, verified -27.2%,
held at 4 at 33.1 ms), its change record marked `lazy_waived`.

**Still open**: everything listed under Status 2026-09-26 for the cluster
(the Gate A cluster checks, Gate C, E0-E4), P1.x, the residual items of the
Gate B rows below; and new: the probe waits for the first safety boundary
(30 min) and is made once per run unless its segment fails before its
telemetry is steady (Status 2026-10-09); a near-balance move back to a
measured count can be slower by less than its verification resolves
(h_c_gpu light).

## Status 2026-09-26

The state before the owner decisions of 2026-10-08; superseded where
Status 2026-10-08 says so.

**What works, on the desktop only** (8 performance cores plus efficiency
cores, one GPU):

- **Mechanism.** Same-rank relaunches reproduce the thermodynamic row at the
  boundary step on both peers, exchange counts add up, and the retained
  stage (a)-(e) runs have no dangerous builds, lost atoms or NaNs. A boundary
  costs 0.50 s (`auto_cpu_from2`), 0.64 s (`auto_gpu_from2`) and 0.63-0.90 s
  (`auto_cpu_resource`) from checkpoint to checkpoint. The pre-Gate-A
  manager recorded 0.37-0.51 s, startup time only, labelled `cost_source:
  "prior"` although it was measured. The Gate A code (P0.7, verified on the
  desktop) measures the boundary from the drivers' phase stamps, from the
  first peer at the stop cycle to the last peer past its first exchange,
  less the first chunk's compute, and labels it "measured": 0.673 s
  (`gateA_fixed_gpu`), 0.749 s (`gateA_auto_gpu`), 0.679 and 0.707 s
  (`gateA_two_boundary_gpu`); 0.47-0.55 s on two CPU two-boundary
  schedules (session scratch, not retained). The repaired Gate B code
  measures 0.67-0.73 s on the GPU path (the current `gateB_*` runs;
  0.666-0.744 s before the repair), and every Gate B boundary is a stop
  both fixes agreed through the coupling (P0.1b).
- **Loop.** The product GPU path went 2 -> 2 (null relaunch) -> 3 ranks and
  held, first with the pre-package code (`auto_gpu_from2`, archived) and
  again with the Gate B code before the repair (the round-3
  `gateB_auto_gpu_from2`, archived: 2 -> 3 predicted 29.5% faster,
  verified -26.4% over matched windows, then held at 3). With the repaired
  code (`gateB_auto_gpu_from2`) it went 2 -> 3 (predicted 28.9%, verified
  -26.1%), then 3 -> 6 on the head room the new cycle-gap model predicts
  (3.5%, lower bound 1.5%; measured -0.6% ± 0.49%, not significant, so the
  move stood), and after a host-side step at 6 ranks (31.45 -> 34.38 ms)
  released 6 -> 3 (predicted 7.3%, verified -5.8%), ending at 3, the count
  measured fastest. Its balance point is 3, not the harness's 4,
  because the product path's accelerator floor is 30.8-31.5 ms against the
  harness's 27.2-27.8 ms, mostly MUI work (+3 ms); the cause was the host -O0
  build (P1.7, Status 2026-10-13).
  The product path converged to 3 at 31.9 ms (31.83-31.96 ms in the
  repaired Gate B run); the harness converges to 4 at
  27.8 ms. The online floor fit engaged after the first change at desktop
  counts (`auto_cpu_from2`: b = 5.2-5.5 ms; `auto_gpu_from2`: b = 4.7-4.9 ms;
  `gateB_auto_gpu_from2`: b = 4.69-4.95 ms (SE 0.20-0.24 ms) from the 2-
  and 3-rank segments, 5.25-5.47 ms once 6 ranks were measured); the
  2 -> 3 decisions themselves used the b = 0 prior. A start at the ceiling
  (`gateB_auto_gpu`, 7 ranks) holds at 7 at 35.6 ms after the host-side
  step, although 3 ranks ran at 31.8-32.2 ms minutes earlier (design limit
  O1, Gate B below).
- **Product surface.** Unmodified user scripts run under the driver; the
  `python -m mscouple` command line with `-np auto`; SLURM/PBS allocation
  detection and satellite growth exist and pass unit tests against fakes.
  Gate B added the collective stop, grid-aware candidates, the in-process
  controller, and job-end, watchdog, retry and continuation handling,
  exercised on the desktop with real LAMMPS in session scratch (evidence
  register); its repair added a start that honours pinned `processors`
  factors read from the script text before launch. None of it has run on
  a cluster.

**What blocks a cluster run** (details in Plan):

- **Gate A** (before the calibration sweep E0 and the mechanism smoke test
  E1): **verified on the desktop 2026-09-25**; cluster checks open. It
  addressed these defects: every SLURM job armed satellite growth with no
  way to turn it off, and the fixed-schedule path could not acquire slots
  (P0.8); slot detection could not be inspected (P0.9); the stop cycle came
  from a cycle read before blocking on the controller and on satellite
  acquisition, so the first successful growth, or a late decision in a long
  run, very likely aborted the job (C1, P0.1a), and a new segment's first
  window could crash on an empty status list (M13); replay dropped the
  user's `processors` command (P0.6a); the transition cost was
  under-measured (P0.7); receive time inside the barrier and per-window
  solver timers were not recorded (P0.10). A defect older than Gate A is
  also repaired: a scheduled stop inside the first chunk of a resumed
  segment aborted the job, because the driver read the control file only
  after a chunk (a two-boundary schedule such as E1's failed at its second
  boundary); the driver now reads it before each chunk as well, a resumed
  segment counts cycles from its checkpoint until the fix writes a
  manifest, and the manager refuses boundaries that do not increase
  (`results/gateA_two_boundary_gpu`).
  Done, with the verification recorded in the plan table: P0.1a, P0.6a and
  P0.7; P0.8 and P0.10 on the desktop. Implemented but not done: P0.9, whose
  verification is on the cluster. Evidence: 127 unit tests in
  `mscouple/tests` and 3 in `md_dpd_couette/test_acceptance.py`, all
  passing; the retained product runs `results/gateA_fixed_gpu` and
  `results/gateA_auto_gpu` (integration round 3, final code) and
  `results/gateA_two_boundary_gpu` (repair round, reproduced in round 3);
  CPU and GPU workflow smoke runs, `processors` replay runs and simulator
  scenario h3 in session scratch (evidence register). Both builds were
  rebuilt 2026-09-25 15:04 and the sources stayed unchanged through every
  verification run.
  Still open, cluster only: P0.9's printed values against `scontrol show
  job -d` on the target partition; the `remake_cluster.sh` rebuild P0.10
  needs; `--no-grow` inside a real SLURM job (tested against a fake SLURM
  only); transition cost per node count and launch path, imports from the
  shared filesystem included (E1), with the clock offset between hosts in
  the phase stamps (each peer's rank 0 stamps its own clock); a multi-host
  `solver_by_host`.
  Still open, minor (the item-specific ones are in the plan rows): the
  `sph_sph_coupling/build.sh` executable still carries the old fix and
  `md_dpd_poiseuille` was not smoke-tested on the new binaries;
  `Manager.check_peer_consistency` runs only when a poll lands while a
  segment has a window, so a short seg00 can skip it (older than Gate A;
  `verify_boundary` still compares the coupling period; fixed in Gate B,
  which also runs it at the boundary when no poll caught a window);
  `example_couette/job_mscouple.slurm` gained a commented-out dry-run
  block with no effect (the repository's example job script, not a user's;
  keep or remove); AGENTS.md asks for `FIELDS=both`, but
  `md_dpd_couette/run.sh` has no `FIELDS` variable, so the GPU smoke runs
  used scratch copies of `couple_*.in`.
  Deferred to later gates: the collective stop (P0.1b, Gate B; done on the
  desktop), asynchronous
  acquisition (P0.1c, Gate C), pick tolerance 0 under the wall-time
  objective (P0.2, Gate B; implemented in Gate B, which removed
  `--tolerance` and `--min-improvement` in favour of derived bounds), the
  constant-cost controller and the next
  window from the predicted cycle (P0.3, m4; done on the desktop in Gate
  B), `recv_ms` as active service
  (P1.2).
- **Gate B** (before any closed-loop comparison, E2): **implemented
  2026-09-25 and verified on the desktop 2026-09-26 (integration round 3,
  simulator round 3 and a final verifier); repaired and verified again the
  same morning (repair integration round 3, a re-run of the round-3
  simulator matrix against the repaired code and a final verifier); not
  done as a gate.** The repair verifier's verdict: the repair works for
  most of the defects the first verifier left open and nothing regressed,
  but Gate B still does not meet its simulator targets.
  Done on the desktop, verified 2026-09-26 (cluster checks open): P0.1b (the
  collective stop, agreed at every retained boundary, in atom and mean mode,
  on the CPU and Kokkos builds, a declined stop re-issued), P0.5
  (job end, watchdog, retry, safety boundaries, retention, continuation)
  and, after the repair, P0.3 (constant cost; the start snap; the
  decision-record rate). Done except one corner: P0.6b (the grid replica
  matches every grid real LAMMPS built, and the start honours pinned
  `processors` factors read from the script before launch; pins known only
  late, at the ceiling, stay substituted). Implemented and unit-tested,
  with E0 and the ablation open: P1.3 and P1.4. Not done: P0.2, whose
  simulator targets are still missed. Evidence: 368 unit tests in
  `mscouple/tests` and 3 in `md_dpd_couette/test_acceptance.py`, all
  passing; the retained desktop product runs `results/gateB_auto_gpu_from2`,
  `results/gateB_auto_gpu` and `results/gateB_fixed_gpu` (repair
  integration round 3, 07:23-08:01, repaired code); the repair round's
  desktop checks, the simulator re-run and the repair verifier's own checks
  in session scratch (evidence register). The repair changed
  `controller.py`, `manager.py`, `driver.py`, `elastic.py`, `allocation.py`
  (docstring only), `mscouple/README.md` and the tests; `launch.py`,
  `grid.py`, `monitor.py` and the C++ are unchanged, and both builds of
  2026-09-25 18:10 are current.
  Closed by the repair, confirmed by the repair verifier (D-numbers are the
  first verifier's defects):
  - **Floor-fit identification (P0.2, D1).** Counts closer than
    MIN_RELATIVE_SPREAD are pooled into one observation (`pool_counts`);
    a fit, slope and floor or "flat", is used only when it is identified,
    that is conditioned or over counts whose raw span reaches
    MIN_RELATIVE_SPREAD; `floor_near_g` no longer accepts a fit. An
    unidentified fit falls back to the prior, unless the service rises with
    the count beyond the noise or a growth failed its verification. With
    the real Controller, after a 62/62 null pair and 60, the run grows in
    40 of 40 random trials (8 of 40 on the pre-repair code). In the
    simulator the worst slow-satellite seed went from +34.4% / +36.5%
    (light / heavy) to +10.6% / +12.5% against the best static run; what
    remains is four failed 20 s satellite acquisitions, not the fit.
  - **Owner decision 2 at the start (P0.3, P0.6b, D2).**
    `driver.script_processors` reads the pinned factors from the script
    text before launch (include files, `if` branches, `-var` values and
    index-style variables; "unknown" for an equal-style variable or
    `$(...)`), without loading LAMMPS or mpi4py. `Manager.pinned_start`
    moves a derived start that breaks them to the largest compatible count
    at or below it before seg00, logs it and records a `start` event. On
    the desktop `processors 2 * *` under `-np auto` starts at 6 on a 2x1x3
    grid with no substitution, `-np 3` is kept with the substitution logged
    in `manager.log` each segment, an equal-style variable is left to the
    late snap, and a `-var` value snaps before launch.
  - **The start snap (P0.3, D3).** The start moves only for a pinned
    incompatibility, or when the controller's fastest predicted count is
    the snap target and its saving over the horizon exceeds the cost of a
    boundary; otherwise it rides a safety boundary when the target is
    predicted no slower, and it never moves while the controller wants more
    ranks. The simulator made no manager snap in its main matrix (20
    before); g now has no decision boundary and a controller-attributable
    loss of -0.01 points. On the desktop an accelerator-bound start that is
    not a candidate was not snapped (`nc_auto`).
  - **Lazy regret per move (P0.2, P1.4, D5).** One regret per move,
    accrued at the best eligible count's saving and reset on a change of
    side or when no count is predicted faster. b1 heavy seed 3 now releases
    242 -> 182: +7.25% -> +2.93% against the best static run.
  - **Decision-record rate (P0.3, D9).** A hold that repeats the state is
    written at a geometric rate with a `consults` count; events and each
    segment's first stationary record are always written. Simulator: median
    1488 -> 332 bytes per consult, largest file 3.24 -> 0.31 MB. Retained
    runs: 39 records for 109 consults (47.5 kB) and 12 records for 44
    consults (8.1 kB).
  Implemented by the repair, confirmed as specified, but without the
  intended effect yet (each in its plan row):
  - **Imbalance-dependent cycle gap (P0.2, D4).** `_Model.calibrate`
    inverts Clark's E[max] for a per-cycle scatter at the count nearest
    balance whose cycle excess is significant, caps it from counts that
    contradict it, carries a model-form error and moves its error at the
    current and the candidate count together. It now predicts head room
    (a2: 0.62% faster at 506 against a true 0.46%; 0.0% before), but no
    simulator outcome changes, because the lower-bound gain does not repay
    the transition. On the desktop it was overconfident once:
    `gateB_auto_gpu_from2` moved 3 -> 6 on a predicted 3.5% (lower bound
    1.5%) and measured 0.6% ± 0.49%, 1.8 standard errors below the bound.
  - **Inconclusive growth (P0.2, D6).** A growth measured slower but inside
    the bound is reverted on its point estimate once no matched windows
    remain, and only that count is banned. The revert has no gain gate, so
    it adds reverts when transitions are expensive: b1 heavy has 3 reverts
    instead of 1, its median rose from +2.88% to +3.31% against the best
    static run, and its worst seed fell from +7.25% to +3.83%.
  - **Cost of a boundary onto new nodes (P1.1, D7).** The cost is measured
    per (node count, launch path), else extrapolated from the same path at
    fewer nodes, else a declared bound (the largest measured cost + 10 s +
    0.1 s per rank). A satellite acquisition is measured (grants only) or
    bounded by 40 s and added to the growth gate. Every source is labelled.
    The bounds delay the first growth in the simulator (h light 22 -> 58 s,
    h heavy 52 -> 97 s) and cost 0.03-0.56 points in the in-reservation
    rows; an ablation without the in-reservation pricing restores the
    round-3 values exactly. The simulator's transition cost does not depend
    on the node count, so whether the pricing pays needs E1.
  Open, from the repair verifier (each also in its plan row):
  - **Simulator targets (P0.2), missed, literally and on the controller's
    decisions alone.** Literally: median boundaries are ≤ 4 in 3 of 34
    rows (light 4-7, heavy 4-6) once P0.5's safety boundaries count; 5 of
    the 12 monotone rows are within about 1% of use-all (light a +0.66%
    and e1-e4 +0.54 to +0.62%), while a2 light ends +1.63% and the heavy
    rows +2.41 to +4.67%; static at start is exceeded beyond the 0.06%
    noise by g (+0.12% light, +0.91% heavy) and b3 (+0.19%, +1.17%). On
    decisions alone: decision boundaries are 0-4 in every row and no
    transition goes to a banned count, but the controller loses 1.46-1.65
    points in the heavy a and e1-e4 rows, 3.72 in a2 heavy and 1.20 in a2
    light, and 0.47 (heavy) and 0.07 (light) against static at start in
    b3. The structural cost (null relaunch plus safety boundaries) is
    0.12-0.42% light and 0.62-1.08% heavy (0.72-1.08% in the heavy
    monotone rows), so the literal boundary target cannot be met while
    safety boundaries count, and about 1% of use-all is out of reach with
    heavy transitions. The lazy wait is the largest
    controller share (with the lazy gate off the heavy a, e1-e4 and h rows
    lose 0.86-0.96 points). In b3 the one-count b = 0 prior tries 62 -> 72
    in every seed, the growth reverts, and the pooled 62/72 pair never
    predicts a release toward the optimum 55. Against round 3 the monotone
    rows are 0.03-0.56 points worse, g 0.04-0.20 better and h 0.28-0.37
    worse.
  - **Owner question (P0.2).** Inside the held slots the growth gate uses
    the lower-bound saving, although owner decision 1 says predicted speed
    is never given up there: a2 holds at 442 where 506 is predicted 0.62%
    faster (with the lazy gate off, 2 of 5 light seeds reach 506).
    Answered 2026-10-08 (Status 2026-10-08): the lower bound stays, the
    lazy wait goes for a count not measured yet.
  - **Minor.** Pins known only late (an equal-style variable, a command
    inside an `if`) are never snapped while the controller wants more
    ranks, so at the ceiling every segment keeps the `*` substitution
    although a compatible count exists (P0.6b). A fit can be identified on
    pooled observations closer than the declared spread (counts 60, 72 and
    80 pass on the raw span 0.143 while their pooled observations are 0.100
    apart). Holds skipped at a run's end are never written
    (`gateB_auto_gpu`: 12 records stand for 44 of 61 consults), and the
    figures and page of 00:37 were not regenerated after the repair. D8, a
    per-node step in the accelerator model (optional), is not done; the
    simulator's d scenario is bimodal under strong drift. G1 is deviated
    from as documented: a hold or a revert may return a non-candidate
    count. MIN_RELATIVE_SPREAD's justification rests partly on retained
    desktop fits. The example job script names its run directory after the
    job, so it never continues a run.
  - **Design limit O1.** A start at the ceiling never explores a release:
    `gateB_auto_gpu` holds at 7 at 35.6 ms while 3 ranks ran at
    31.8-32.2 ms minutes earlier, because one observed count and the
    g1 = 0 prior predict no release faster, and owner decision 1 releases
    only on a predicted and verified gain.
    Addressed 2026-10-08 by the probe at a safety boundary (Status
    2026-10-08).
  - **Cluster.** The `remake_cluster.sh` rebuild with the collective-stop
    fix (both peers need it), squeue job end, multi-node relaunch cost and
    launch paths (they also calibrate D7's bounds), an accelerator peer
    with more than one rank, PBS time limits (not read).
  The first verifier's recommendations before E2 (fix the fit
  identification and the pinned-factor start, update the evidence
  register) are done.
  The defects Gate B addressed, as the review found
  them: the floor fit never
  engages for starts at 13 or more ranks (M2). Growth is an unbounded
  extrapolation of a/n+b, with a confidence bound that covers timing noise
  only and exact-count bans that end adaptation after one failed jump (C2).
  A revert can bounce back to a banned count (M3). Decisions rest on two
  ~1 s windows whose noise (1.8%) sits inside the 2% threshold, and the noise
  model cannot see variation between segments (M4). The retained
  `example_couette` seg01 windows have lag-1 autocorrelation 0.854, a
  two-window pstdev 4.4x smaller than the whole segment's, and a 15% step
  about 70 s after launch whose cause is unknown (a PL2 -> PL1 power-limit
  change is only a hypothesis). A fitted floor at or above G freezes the
  controller at an arbitrary count (M15). The 2% pick tolerance costs about
  2% wall time in monotone regimes (simulation). Controller cost grows to
  1.26 s per call after 2 h from the log alone, plus a pick enumeration that
  grows with the balance point (M7; review row 9). Candidates ignore the
  processor grid (M8). The peers do not agree on the stop (M14). There is no
  time-limit, watchdog or continuation handling (M12). Restarts accumulate
  with no retention (review row 14).
- **Gate C** (before elastic growth, E3). Acquisition blocks the manager
  (C1, proper fix); satellite launch lacks `--prefix`, counts hardware
  threads as slots, searches the GPU partition and exits on one transient
  squeue failure (M5, M6, M11).

**Decision log**

| Date | Decision | Consequence |
| --- | --- | --- |
| 2026-10-29 | Owner: "growth should stop at the balance". A growth goes no farther than the first candidate at or above the balance count of the model anchored on the current count (the timer split's, else (C - b) n / (G - b)), and none is made once the CPU peer is the faster, inside the slots held as beyond them; releases, reverts and a probe's return are not capped; a rollover or flat fit (no timers) gives no balance and so no cap. With the imbalance scatter calibrated the fastest predicted count lay at the trust region's edge, about twice the CPUs for a few percent of the cycle. Qualifies decision (1) of 2026-09-25: past the balance the controller now gives up predicted speed. | `controller._balance_cap`, record key `balance_cap`, hold text "growth stops there"; Status 2026-10-29. |
| 2026-10-25 | Owner, after a survey of other allocators' scaling models: the CPU service at a count not measured is split by the LAMMPS timers (work as 1/n, Comm as the sub-domain surface with its own value on several nodes, the rest held), nothing fitted; a/n + b stays for telemetry without timers. | `controller._fit_timers`, `Policy.timers`; `e3_replay.py --timers-off`; Status 2026-10-25, timer split. |
| 2026-10-20 | Owner: a growth step may take several whole nodes in one boundary, as many as the trust region (2x the largest count measured) admits; the lazy gate stays as it is; held nodes are sized as they are (per-candidate node counts from the manager) and the CUSUM's scale ignores bursts. The replay is kept as `cluster/e3_replay.py`. | `controller._pool`, `mapped_nodes`, `_without_bursts`; `manager.nodes_for`, `growth_boundary`; Status 2026-10-20. |
| 2026-10-18 | Owner: E3's comparison adds the queue wait of the equivalent static k-node job, option A: probe jobs asking what each static job would measure the wait, and the run time comes from E3's measured cycles. The static baseline stays one launch: its start-up transient is the one auto's first segment shows, and E0's launch effect does not appear in E3. | `cluster/queue_survey.sh`, `cluster/queue_report.py`, `e3_report.py` comparison; Status 2026-10-18. |
| 2026-10-18 | Owner: E3 should reach 374. The start-up segment (seg00) leaves the between-segment drift pool once its null relaunch measured a step beyond the matched windows' noise (E0's open finding "First segment slower"; E3: -3.0 to -5.4%); its pair with the null relaunch measures that step, not drift. | `controller.py` `_between`, `_startup_step`; Status 2026-10-18. |
| 2026-10-17 | Owner, after E3's first job: the satellite wait costs only the saving it defers. The P1.1 gain gate charges an acquisition acquisition x LCB / cycle instead of the acquisition itself (the acquisition term of the 2026-09-25 rule); whole idle nodes and spare cores for the same slots are asked for at once, the first to start kept and the whole nodes when both have (the sequence of the 2026-10-14 rule; its preference stands); a limit ends growth only when it holds back every option asked for, or a part of the option kept, and nodes are passed over only after a satellite's whole wait (the 2026-10-16 rules). A review of these changes and of the time floor (8 agents, 21 findings upheld, 3 major) was fixed the same day. | Status 2026-10-17 items 4-5 and its review; `controller.py` gain gate, `elastic.py` `acquire`, `alternative`; `manager.py` `growth_deadline`, `leave_expiring`. |
| 2026-10-17 | Owner, after E3's first job, the three proposals in order: a satellite that does not start is logged with Slurm's expected start; satellites ask `--time-min`, the run's time left at the count held, and a satellite that ends before the run is left at a boundary of its own; E3's static baseline is the count `-np auto` starts at (62). | Commit 8ec587f6; Status 2026-10-17 items 1-3. |
| 2026-10-16 | E3 pre-flight review fixes: a failed replacement between home and the failed count bans its count alone; Open MPI's "(ignored)" notices blame no host; any pre-coupled failure over satellites is a strike; a satellite pending on a limit ends growth, one that does not start otherwise has its nodes passed over; the E3 report shows launched decisions, holds and CPU-hours. | Status 2026-10-16; owner-relevant: the strike and passed-over rules; open for the owner: CPU type and preemption in the choice of offers. |
| 2026-10-16 | Owner: E3 runs `example_couette` at 50,000 exchanges, its scripts copied with only their run lines scaled; the goal is the wall-time optimum the controller reaches by growing one node at a time, not a fixed count. | `cluster/job_e3.slurm`, `e3.sh`, `e3_report.py` (Status 2026-10-16). |
| 2026-10-15 | Owner: no more unit tests for this project; existing ones are adapted minimally when a change breaks them. The build job asks for no GPU (compiling needs none); the check job test-runs the GPU build. Palmetto's stack moves to Open MPI 5.0.1, whose PRRTE has an ssh launcher. Whole idle nodes are taken by best fit. | Status 2026-10-15; the tests added while fixing E1 were removed. |
| 2026-10-09 | Fixes of the check of v6 (32 agents; 15 findings upheld, 5 medium): no verification of a change a failed segment decided (also after a reload, from the manager's retry events); no pair across any retry boundary; a hold naming a probe written whenever the record before it named none; a forced release onto a banned count says so; documents and run notes corrected. | 406 + 4 unit tests pass (each of eight more mutants fails its test); the final code's simulator matrix matches v5 run for run in its decisions, wall time and consults, with 13% smaller decision records. Gate B unchanged: not met (five rows of four scenarios). |
| 2026-10-09 | Fixes of the final review of v5 (83 agents; 38 of 39 findings upheld, 8 medium, and one medium from the completeness critic): the manager tells the controller of every retry (`forget_segment`), so nothing is paired across the retry boundary, stationary or not (and, after the check of v6, no change the failed segment decided is verified); the first hold naming a probe is written as an event instead of `probe_pick` being a key of the record state, which defeated the record rate; documents corrected (the c2 light and h_c_gpu accounts, the flat rows' drift, the desktop runs' mechanism, the G1 contract, the start snap, the README's Start, grid and Probe passages). | 402 + 4 unit tests pass (each of eight mutants reverting one fix fails its test); the v6 simulator matches v5 run for run in its decisions, wall time and consults, with 14% smaller decision records. Gate B still not met: five rows of four scenarios (a2 heavy, b3 structural; c2 light, one h_c_gpu light seed the rule's). |
| 2026-10-09 | Fixes of the second review of the 2026-10-08 change (32 findings upheld, none refuted; 6 medium): a segment feeds the controller's regime history only once stationary, so a probe segment that failed before then, retried at the count it left, feeds nothing and the probe may be named again (a later failure: the row above); the count a probe left stays a return target (`probe_home`), grid candidate or not, and the move back is marked `probe_return`, which the manager launches without its grid snap (contract G1); a retry restarts the safety clock; `--safety-interval` with `--boundaries` has no effect and says so; `probe_pick` in RECORD_STATE_KEYS; the results page no longer counts the manager's records as controller proposals; documents corrected (probe once unless its segment fails, jobs under about an hour never probe, a continuation carries no probe; Gate B misses not all structural; the desktop fixed-code run lifted the floor in segment 2). The simulator now charges a fixed consult time, so its runs repeat exactly. | 396 + 3 unit tests pass (12 new); the simulator re-run of v3, v4 and v5 with the fixed charge: v5 equals v4 except the flat null rows (g, i3 light: 2-3 of 5 seeds return 45 -> 62 at no gain, +0.03 points, inside the noise; heavy: more consults); c2 light has 5 decision boundaries in v3, v4 and v5 under the fixed charge (4 or 5 with the consult time charged, so 4 was first recorded for v3); a desktop run on the v5 code (`results/gateB1009_auto_gpu_v5`: the probe 7 -> 5, then 5 -> 4 verified -2.75%). Gate B still not met: a2 heavy and b3 structural, c2 light and one h_c_gpu light seed the rule's. |
| 2026-10-08 | Implementation of the owner decisions of the same day, refined on simulator evidence: the lazy gate applies beyond the slots held and to a move back to a count already measured, and a change inside the slots held to a count not measured yet is taken once its lower-bound gain repays the transition (the point-estimate gate as adopted was run first and refuted: b2 heavy +2.72 -> +11.93 and b1 heavy +2.47 -> +5.07 points, 11-22 decision boundaries; dropping the lazy gate for every count inside the slots held let c2 light move between 136 and 140 up to seven times); the probe of the release direction at a safety boundary (the largest count spanning MIN_RELATIVE_SPREAD below the count running and predicted no slower, once per run unless the probe segment fails (2026-10-09), recorded as `probe` and neither verified nor reverted); the accelerator floor lifted for a g1 accepted from boundary pairs that span MIN_RELATIVE_SPREAD; the developer option `--safety-interval`. Checked by 378 + 3 unit tests, the simulator matrix of 2026-09-26 with four start-at-the-ceiling scenarios added (1236 runs in all, persisted outside the repository), two desktop runs (`results/gateB1008_auto_gpu`, `results/gateB1008_auto_gpu_from2`) and an adversarial review (a workflow of six finders, three refutation lenses per finding: 24 findings, all upheld, 1 medium after verification for the lifted accelerator floor, the rest low; fixed the same day: the floor lifted only for a conditioned g1 and only one identification step below the smallest count measured, the probe gated on counts or a boundary pair spanning MIN_RELATIVE_SPREAD so a close start snap no longer ends it, ties to a measured count, `lazy_waived`/`lazy_pick` in the record of a waived change, folds only on the latest successful consult of the segment, a verification still holding a safety boundary off under `--safety-interval`, which is now logged and recorded, no probe named by the harness command line, docstrings and tests corrected; 384 + 3 unit tests pass; the simulator re-run (v4) matches v3 within about 0.2 points (i2 heavy 0.21), with i +5.3 / +5.0, i2 +2.7 / +2.3 and a new knee scenario i5 +25.0% -> +5.0-5.3%; the completeness critic was stopped unfinished when the usage limit was reached; `sim-2026-10-08/` holds the code simulated, v3 `snap-new/`, v4 `snap-fix/` and v5 `snap-v5/`, with `out/v3_*`, `out/v4_*`, `out/v5_*` and the fixed-charge `out/v3d_*`, `out/v4d_*`, `out/v5d_*`). | Gate B decision-only targets met except a2 heavy (2.30% against use-all: three heavy transitions climbing from the first node's share), b3 (+0.50% heavy, +0.08% light against static at start: one failed growth from one count), one near-balance growth inside the slots held measured slower in one elastic-stress seed, and c2 light's 5 decision boundaries (found 2026-10-09: the 4 recorded for v3 was the simulator's timing noise); heavy monotone rows within 1% of use-all for the first time; design limit O1 addressed in simulation (i: +24.6% -> +5.1% against the best static run). Gate B still not met as stated; P0.2 row updated. |
| 2026-10-08 | Owner decisions on the questions the Gate B repair left open, adopting the recommendation put to the owner: (a) Gate B is judged on the controller's own decisions (decision boundaries; wall time less the null-relaunch and safety-boundary transitions), the structural cost reported apart; (b) inside the slots held no lazy wait, as "the point estimate and no lazy wait" (owner decision 1: held slots are free); (c) design limit O1: a run that holds a count no measurement lies below probes the release direction at a safety boundary, at a count predicted no slower, and the ordinary rule decides from there (this bends owner decision 1: the probe is predicted no slower, not faster). E0 on the cluster follows. | Implemented the same day (row above); (b) as implemented differs from the adopted wording on the simulator's evidence. |
| 2026-09-26 | Gate B repair after the final verifier (three repair rounds, code of 01:25-06:35; D1-D9 are that verifier's defects). The floor fit is used only when identified, by conditioning or by the raw span of the counts, with counts closer than MIN_RELATIVE_SPREAD pooled into one observation (D1). Pinned `processors` factors are read from the script text before launch, and a derived start that breaks them moves to a compatible count before seg00 (D2). The start snap happens only for pins or when predicted to pay; otherwise it is folded into a safety boundary when the target is predicted no slower, and never while the controller wants more ranks (D3). A per-cycle imbalance scatter is inverted from the measured cycle excess, capped by contradicting counts, and its error moves both counts (D4). There is one lazy regret per move (D5). An inconclusive growth that is slower on its point estimate is reverted once no matched windows remain, and only that count is banned (D6). Boundaries onto new nodes are priced measured, extrapolated or at a declared bound; a satellite acquisition is measured or bounded and added to the growth gate; the manager passes node count, launch path and acquisition time (D7). Hold records are written at a geometric rate with a `consults` count (D9). D8, the per-node accelerator step, is not done. The repair was verified by repair integration round 3 (no source change in that round), a re-run of the round-3 simulator matrix against the repaired code (1186 runs) and a final verifier. The repair-round-2 `results/gateB_*` runs are archived and replaced. | D1, D2, D3, D5 and D9 fixed; D4, D6 and D7 implemented without their intended effect yet. P0.3 done on the desktop; P0.6b done except pins known only late at the ceiling. P0.2 not done: the simulator targets are missed literally and on the controller's decisions alone, so Gate B is not done and E2 stays blocked. Owner question raised: the growth gate inside held slots uses the lower-bound saving. 368 + 3 unit tests pass. No C++ change and no new user-facing parameter. The `figures.py` and `report_page.py` outputs were not regenerated. |
| 2026-09-26 | Gate B verified on the desktop (integration round 3, simulator round 3 with 1010 runs driving the real manager and controller, final verifier). The one source change in the round only corrects a label: `Controller._fit_cpu` labels a run "CPU-bound at any allocation" only when, in addition, no observed count's CPU service lies significantly below G. The fit's acceptance is unchanged, and replays of the three Gate B telemetry sets give identical choices. The round-2 `results/gateB_*` runs are archived and replaced by the round-3 runs. `figures.py` and `report_page.py` were regenerated. | P0.1b and P0.5 done on the desktop. P0.3 and P0.6b done except the start (snap timing, pinned factors). P1.3 and P1.4 implemented, with E0 and the ablation open. P0.2 not done: simulator targets missed, floor-fit identification defect, constant-gap model. Gate B as a whole is therefore not done and E2 stays blocked. 308 + 3 unit tests pass. No C++ change. |
| 2026-09-25 | Second Gate B repair round after the round-2 simulator and verifier reports: the lazy regret accrues at the predicted saving and survives a single ineligible consult (reset only when the count is no longer predicted faster); ban expiry at the Student-t quantile of the drift's degrees of freedom; every lower bound through max(C, G) by adverse shifts at the Welch t quantile of the between-segment variance; the current count's prediction carries its own error only; g1 from the accelerator's matched windows across count-changing boundaries (operating points only in the harness); a flat model anchored on the current count; no rollover over counts spanning less than MIN_RELATIVE_SPREAD; a revert replaced only by a count significantly faster than the count left; the start snap kept armed for a revert to the derived start; a safety boundary skipped when the run ends within the exposure bound. | P0.2 row status; 307 + 3 unit tests; retained Gate B desktop telemetry replays with the same decisions. No C++ change. |
| 2026-09-25 | Gate B repair round after the simulator and verifier reports: lazy regret per candidate carried across regime changes and same-count relaunches; closed regimes pooled into the between-segment variance (drift); the accelerator anchored at the current measurement and floored at its smallest measurement, g1 accepted only when conditioned or well separated; ban expiry only for a regime shift beyond the measured drift; verification noise from matched windows across same-count boundaries, inconclusive growth verifications kept pending; the manager's start snap recorded but not verified (owner decision 2); manager records taken in process; geometry and node size passed to the controller, rollover shape `grid.cube_ghost_ratio`; decision records rounded. | Simulator status in the P0.2 row; unit tests 298 + 3. No C++ change. |
| 2026-09-25 | Owner decisions for Gate B. (1) Wall time is the objective in every mode, with pick tolerance 0 and no node-hour or billing objective or knob. Slots already held are free, so inside them the controller never gives up predicted speed to save ranks. Growth beyond the held slots needs a predicted gain that is significant against the measured noise and repays transition and acquisition over the horizon. Ranks are released only when the run is predicted, and then verified, to be faster with fewer (strong-scaling rollover), never to save resources; the `resource` objective is obsolete. (2) Candidate counts respect a user's pinned `processors` factors where possible. The driver's `*` substitution is the fallback only when no compatible count exists, and every substitution appears in `manager.log`. | Implemented in Gate B (P0.2, P0.6b, P1.1); the `resource` objective is removed from product and harness. Decision 2 is met except at the start under `-np auto` (Status, Gate B); since the 2026-09-26 repair only pins known late, at the ceiling, remain (that row). |
| 2026-09-25 | Gate A verified on the desktop (integration round 3 and final verifier, no source change in that round): P0.1a, P0.6a and P0.7 done; P0.8 and P0.10 done on the desktop; P0.9 implemented, its verification on the cluster. | Retained `results/gateA_fixed_gpu` and `results/gateA_auto_gpu` replaced by the round-3 runs; 127 + 3 unit tests pass. The desktop side of E0 and E1 is unblocked; the cluster checks and the minor items stay open (Status). |
| 2026-09-25 | Gate A repair round after verification: the transition cost is kept per (node count, launch path), with picks above the slots held charged the worst path; the first chunk's compute comes from the peer with the smaller first-window cycle time; a passed `--transition-cost-s` ranks above the harness's segment estimate (contract D as written); per-host solver time is recorded (`solver_by_host`) rather than deferred; the simulator gained the real `plan_stop`; the two Gate A product runs were rerun on the final code. | Both builds rebuilt 15:04; the cluster rebuild and cluster checks stay open (Status). |
| 2026-09-25 | Owner: the controller's objective is wall time in every mode, static reservation and elastic growth ("the simulation should finish asap"). | In a static reservation node-hours are nodes x wall, so minimizing wall time also minimizes node-hours, and using fewer ranks inside held nodes saves nothing. In elastic mode growth continues while predicted wall time falls and spends more node-hours to do so: in the simulated scenario h, a 3-node allocation cuts wall time from 4.05 h (one node) to 2.00 h and raises node-hours from 4.05 to 6.00; the controller growing from one node, with the stale-cycle bug fixed (h2), reached about 2.07 h at 6.20 node-h. There is no node-hour or billing objective and no knob for one; node-hours are reported, not optimized. Mode is derived, not chosen: growth is considered only when the satellite pool is active (inside a SLURM job whose node list matches its task counts and where `sinfo` answers, which P0.9's dry run prints; the first satellite's ssh check disables growth if it fails) and an idle node's predicted wall-time saving over the horizon exceeds acquisition plus transition cost; otherwise the run behaves as a static reservation. The P0.8 developer option forces static behaviour for E0, the E2 arms and the baselines. The pick tolerance becomes 0 (P0.2), and P1.1 reduces to this rule. |
| 2026-09-25 | Adopt the verified review. Stage the fixes by the experiment they unblock (Gates A, B, C, then P1), and calibrate Gate B on E0 rather than on desktop noise. | This document rewritten; evidence register added. |
| 2026-09-25 | Gate A implementation started. | No Gate A item is done until its verification is recorded here. |
| 2026-09-24 | Packaged as `mscouple/`; batch-system allocation; growth into idle nodes through satellite jobs. | Package run on the desktop (`example_couette/results_mscouple`); batch allocation and satellite growth unit-tested only. |
| 2026-09-23 | Product direction: fully automatic, no probes, no user tuning parameters, no edits to user scripts. | Driver and manager (Steps 6-7). |
| 2026-09-22 | Exchange lag removed after measurement. | Step 4. |
| 2026-09-21 | Closed loop through the experiment launcher's hooks. | Steps 2-3. |

## Summary

The goal is a framework feature, not a one-off: a MUI-coupled pair of
solvers (MD, DPD, SPH, FEM, CFD) that runs for hours starts at a derived CPU
allocation, reaches the allocation with the shortest predicted wall time up
to the balance point (growth stops at the first candidate at or above it;
owner, 2026-10-29) in a few segment boundaries, using the production run itself as the probe,
then holds, with the physics checked across every transition. The workloads
of interest are Couette channels at large particle counts. Their load is
steady; the one regime change in most runs is the switch from uncoupled
equilibration to coupled production (`example_couette` has no uncoupled
stage). Five facts shape the plan:

1. **The idea is published.** Runtime processor reallocation between the
   halves of a coupled CFD-MD Couette run by checkpoint/relaunch (Ko et al.
   2010), runtime reallocation between coupled components (MMCT), an online
   two-sample fit with an overhead gate (Wang et al. 2023), ensemble
   consistency testing across core counts (POP-ECT) and satellite-job growth
   (DMRv2) all exist. No runtime rank reallocation of one peer of a
   concurrent CPU/GPU particle coupling was found. That gap is a systems
   contribution, qualified "to our knowledge" until the missing search
   angles are covered.
2. **The payoff is bounded.** In simulation, on a steady workload with
   monotone scaling inside a fixed reservation, using every allocated rank
   is optimal and the pre-Gate-B controller can only lose (3.3-8.9% slower;
   the repaired Gate B controller ends 0.5-0.7% slower with light
   transitions (a2 1.6%) and 2.4-2.5% with heavy ones (a2 4.7%), P0.2;
   after the owner decisions of 2026-10-08, 0.5-0.6% (a2 1.2%) and
   1.8-2.1% (a2 3.2%), every boundary and transition counted).
   Malleability beats both use-all and a static run at the start count only
   when strong-scaling rollover lies inside the ceiling or the accelerator
   peer's cost visibly grows with the CPU rank count (and, by 0.8 points,
   with decomposition and node penalties, scenario d). Under the wall-time
   objective, elastic growth buys wall time with node-hours; its advantages
   over a correctly sized static multi-node job are not having to know the
   size in advance and a possibly shorter queue wait, neither measured.
3. **One-sided malleability is what the heterogeneous setting forces.** The
   accelerator peer's rank count is fixed by the device count; only the CPU
   peer can change. Host-service dominance (on the desktop about 25 of the
   27 ms accelerator cycle, host -O0: with an -O3 build MUI work is 1.0-1.1
   of 12.4 ms, Status 2026-10-13) is a motivating regime to demonstrate, not
   a defining property: `example_couette` spends 2.4 of 12.8 ms in MUI work
   (host -O0).
4. **The product has no user knobs** (direction set 2026-09-23). Users bring
   two LAMMPS scripts with one coupling fix each and run their ordinary MPMD
   mpirun line with `python -m mscouple` in place of `mpirun` and `-np auto`
   for the CPU peer. No offline probes, no edits to user scripts or job
   scripts, everything derived; developer options follow the `TEST_OPTIONS`
   precedent in `launch.py`. Gate B replaced the hand-set constants (3x
   cost factor, 2% thresholds, 2 windows) with one declared false-decision
   rate and documented bounds (Step 3, Constants). "No tuning parameters"
   is still not claimed: the P1.4 ablation is open, and MIN_RELATIVE_SPREAD
   is justified in part by retained desktop fits.
5. **Continuity is statistical.** A LAMMPS restart at a different rank count
   is not bitwise reproducible because random streams are per processor
   (`fix_langevin.rst` lines 164-168), reduction order changes and the
   dynamics are chaotic, not because stochastic thermostats as such forbid
   it; counter-based RNGs remove the first cause. Statistical acceptance of
   non-bitwise runs across core counts is published offline (the ECT
   family). What remains is its in-run, per-transition use with rollback.

The plan therefore reuses the published mechanism behind a solver-adapter
contract, claims the system and a measured regime map, and treats the
decision rule and the in-run physics guard as claims that depend on fixes
(P0.2, P1.4, P1.5).

## What exists and what is missing

| Capability | Verified implementation (code as of 2026-09-24, before Gate A) | After Gates A and B (desktop, 2026-09-26) |
| --- | --- | --- |
| Fixed CPU allocation offline | `autotune.py` (`--model`: three probes and a fit). Comparison baseline only; the loop takes nothing from it. | Unchanged. |
| Windowed telemetry | `fix mui` `monitor` windows and `mscouple/monitor.py`. MUI receive work inside the barrier is booked as waiting (M9); the minima of barrier, cycle and `mui_work` are reduced but not written (m1). | Gate A: `recv_ms`, `peers_committed`, bytes sent, the minima, per-window Timer deltas and `solver_by_host` are written (P0.10); receive time is recorded but not counted as active service (P1.2). Gate B: the controller tails the files by byte offset and keeps each segment's first window apart as the post-restart transient. |
| Decide on the allocation | `mscouple/controller.py`, run by the manager as a subprocess at every window; it re-parses its whole decision history each call (M7). | Gate B: one `Controller` held by the manager and consulted in process after each window, backing off to 64 windows once converged; about 5 ms per consult with flat memory over 10,800 windows (P0.3). Wall-time objective, tolerance 0 (P0.2, not done). |
| Change CPU ranks and continue the same simulation | Product: `mscouple/manager.py` with `mscouple/driver.py`. Harness: `md_dpd_couette/run.sh` segments (`SEGMENT_CYCLES`, `SEGMENT_MD_RANKS`, `SEGMENT_DECIDER`). | Gate B: every stop is agreed by both fixes through the coupling (P0.1b); a failed or hung segment is retried once from the last verified pair (P0.5). Harness unchanged; its decider now needs segments of at least MIN_EFFECTIVE x tau steady windows (Step 3). |
| Coupled restart state and MUI epoch | `fix mui` `manifest` and `resume`; fresh MUI interfaces continue the integer cycle timeline; the manager checks both manifests at every boundary. | Gate B: the fix pushes its stop request under `mui_ms_stop`, and the manifest adds `stop_request`, `stop_peer` and `stop_agreed`. |
| CPU cost-model floor | Fitted online once two rank counts have been observed; `--b-ms` is a prior, default 0. The acceptance gate is an absolute 1/n spread of 0.08, so no pair of counts at 13 or more ranks qualifies (M2). | Gate B: b = 0 prior from one count; the fit is accepted by conditioning (SE(b) ≤ 0.255·(G - b̂)) or a relative spread ≥ 0.13; rollover term from three counts (P1.3). The pre-repair defect (an unidentified close-count fit accepted through `floor_near_g`, or declared flat) is fixed: counts closer than 0.13 are pooled into one observation and a fit is used only when identified, else the prior (repair, verified 2026-09-26; P0.2). |
| Accelerator cost as a function of CPU ranks | Not modelled: g1 is hard-wired to 0 (the manager never passes `--g1-ms-per-rank`). | Gate B: g1 fitted from the accelerator's matched windows across count-changing boundaries and used when significant and conditioned; prior 0; linear, so a per-node step is not represented (P0.2 row). |
| Topology | Desktop: SMT-capable core count minus the accelerator peer's ranks (ceiling 7). SLURM/PBS: a slot count. No socket or NUMA term and no placement (M10). | Gate B: grid-aware candidates from a replica of LAMMPS's `procmap` (`grid.py`, P0.6b), whole-node steps above the slots held; one core reserved and pinned for the manager unless the first node has a core beyond its slots (desktop: an E-core, no slot reserved). Still no socket or NUMA term and no placement (P1.6). |
| Physics acceptance test | `md_dpd_couette/acceptance.py` through the harness's `SEGMENT_ACCEPT`, with rollback. Not a mode of the manager; its reference ensemble is deleted; every segment replays the same seeds. | Unchanged (P1.5). |
| Run unmodified user scripts | `mscouple/driver.py` (Step 6). Replay drops the user's `processors` command (M8). | Gate A: `processors` re-issued on replay and fitted to the count (P0.6a). Gate B: the status carries the box, the grid LAMMPS built, the ghost cutoff, the pinned factors and every `processors` substitution, which the manager copies into `manager.log`; an `unfix` of the coupling fix is tracked. |
| Derive ceiling, window, start and boundaries | `mscouple/manager.py`: start at the first node's share of the ceiling; window from the pre-change cycle time (m4); a boundary only when the controller proposes a change, plus one null relaunch after about three windows. | Gate B: start = first node's slots - fixed peer - reserved manager core; since the repair moved before launch to the largest count that keeps pinned `processors` factors read from the script, and otherwise to a grid candidate only when the controller predicts the move to pay, or at a safety boundary when it predicts it no slower (recorded, not verified; P0.3, P0.6b); window from the predicted cycle at the new count; null relaunch at the first stationary consult; further boundaries for safety while holding, at the job's end and for retries (P0.5). |
| Acquire or release scheduler resources | `mscouple/elastic.py`: one satellite `sbatch` for whole idle nodes, ssh launch from a hostfile, cancel on release. Armed in every SLURM job; a successful acquisition very likely crashes the run (C1). Unit-tested against a fake SLURM only. | Gate A: `--no-grow` leaves the pool unset, and the stop is placed from a cycle read after acquisition (P0.8, P0.1a). Gate B: a hang no longer blacklists a satellite; hosts named in a crash are blacklisted. Acquisition still blocks (P0.1c, Gate C); unit-tested against a fake SLURM only. |
| Time limits, continuation, watchdog | Missing (M12). | Gate B (P0.5): job end from squeue, final boundary, SIGTERM/SIGUSR1 to the manager, watchdog, one retry, safety boundaries, the last two verified restart pairs kept, continuation under an identity-hashed run directory. Desktop only; PBS time limits are not read. |
| Decide inside uncoupled equilibration | Missing (M16). | Still missing (M16, P1.8). Resumed segments run uncoupled `run` commands in chunks (`--uncoupled-chunk`) so the watchdog sees progress; no decision is taken there. |

## Evidence register

Every claim in this document that rests on a run, with the retained
directory, what produced it and its status. Paths are relative to the
repository root; `results/` means `md_dpd_couette/results/`. Runs marked
"pre-package code" were produced on 2026-09-23 by `lammps_driver.py` and
`coupled_manager.py`, since moved into `mscouple/driver.py` and
`mscouple/manager.py`; the spec-file start counts they used no longer exist.

On 2026-09-25, before Gate B, the out-of-date runs were moved out of `results/` to `../demo_archive/md_dpd_couette_results_2026-09-25/` (outside the repository; its `README.txt` says how to restore or delete them): `smoke_manager`, `plain_*`, `auto_*`, `smoke_exec_cpu`, `smoke_driver_cpu`, `revert_demo`, `rollback_test` and `figures`. They were produced by code that no longer exists (pre-package driver and manager, deleted `autotune_controller.py`), by the resource objective the product no longer uses, or from runs deleted earlier. Rows that cite them are marked "Archived"; their claims are to be re-established on current code by the Gate B runs or E0. During Gate B the superseded product runs of each integration round went to the same archive: the round-1 `gateB_*` runs (20:01-20:45) to `gateB_round1/` at 22:20, and the round-2 runs (22:39-22:55, code of 22:06-22:09) to `gateB_round2/` at 23:54. The round-3 runs (00:09-00:22, the code the first final verifier checked) went to `gateB_round3/` at 03:06 on 2026-09-26, when the Gate B repair began. The repair's own superseded runs went to `gateB_repair1/` (repair round 1, 03:26-03:39, archived 04:48) and `gateB_repair2/` (repair round 2, 05:03-05:28, archived 06:58), because `gateB_round3/` already held directories of the same names; the archive's `README.txt` has a dated line for each move. The `gateB_*` directories now in `results/` are the repair-round-3 runs of the repaired code (07:23-08:01). The `gateA_*` runs are kept as Gate A mechanism evidence. Their decisions come from the pre-Gate-B controller (2% minimum improvement), so they are no evidence for the Gate B decision rule. Whether the owner counts them as out of date is open; `results/figures/report.html` still cites `gateA_auto_gpu`.

| Claim | Retained run | Produced by | Status |
| --- | --- | --- | --- |
| Desktop testbed table; optimum 4-5 ranks; MUI fetch 15.3 ms; 8-rank cliff; uncoupled optimum about 8 ("co-resident solver-balance ranks: 8" in its `report.md`) | `results/autotune_verify_20260805` | `autotune.py`, 2026-08-05 | Backed for the CPU peer; the accelerator figures (the ~27 ms floor, MUI fetch 15.3 ms, the GPU side of the 8-rank cliff) are host -O0 (Status 2026-10-13). |
| Testbed table with 16 ranks and optimum 4 | `results/autotune_reference` | `autotune.py` | No backing run (deleted); replaced by the row above. |
| 6 -> 5 shrink at `DPD_EVERY=2` about 10% slower | none (every retained `run-config` has `dpd_every=10`) | `results/autotune_*` probes | No backing run; dropped from the argument. |
| Launcher same-rank continuation bit-identical at the boundary, aligned profile blocks | `results/segments_det_continuous`, `results/segments_det_segmented` (4, 4 ranks) | `run.sh`, 2026-09-18 | Backed. |
| Launcher 2 -> 4 rank change bit-identical at the boundary | none | `run.sh` | No backing run in the launcher; the driver equivalent (4 -> 2) is `results/plain_relaunch_2`. Archived 2026-09-25 (out of date). |
| 0.5 s non-loop time per boundary, 3.6 MB restarts, GPU, 600 cycles as 200/200/200 | `results/segments_null_continuous`, `results/segments_null_segmented` | `run.sh`, `segments_report.py`, 2026-09-18 (`acceptance.json` added 2026-09-21) | Backed (harness, not product path). |
| Step 0 start at 2 -> 4 at the first boundary; hold at 6 (time); 6 -> 5 stepwise (resource) | `converge_from2_full`, `converge_from6_time`, `converge_from6_resource_step` | `run.sh` + deleted `autotune_controller.py` | No backing run (deleted). |
| Over-release 6 -> 3, slower than predicted, reverted and banned | `results/revert_demo` | deleted `autotune_controller.py --b-ms 5.0 --objective resource --allowed-slowdown 0.05 --release-step 3` | Retained; produced by other code and a 5% slowdown, not the stated 2%. Archived 2026-09-25 (out of date). |
| Forced rejection, rerun from the previous checkpoint, count banned | `results/rollback_test` | `run.sh`; decider `autotune_controller.py` (deleted); reject hook in another session's `/tmp` | Retained; hook not retained. Archived 2026-09-25 (out of date). |
| Secant floor drift (4.70, 3.16, 1.45 ms for n = 2-3, 3-4, 4-6) and power-law fit 79.4·n^-0.891 (29.65 against 29.96 ms at 3 ranks); accelerator MUI-work slope +0.064 to +0.082 ms/rank at n = 2-6 (host -O0; Palmetto at -O3: 0.008-0.012 ms/rank, Status 2026-10-13) | `results/rollback_test` (n = 2), `results/revert_demo` (3, 6), `results/segments_null_*` (4) | `run.sh` GPU launcher | Backed (review re-derivation from the retained per-segment medians). Archived 2026-09-25 (out of date). |
| Two-window decision scatter 0.017-0.117 ms at every retained product transition, against 0.1-0.4 ms real window scatter | `results/auto_cpu_from2`, `results/auto_gpu_from2`, `results/auto_cpu_resource` (`t_scatter_ms` in `decisions.jsonl`) | pre-package code | Backed (review re-derivation). Archived 2026-09-25 (out of date). |
| Acceptance: 8 leave-one-out references and null segmented runs pass | `results/ens_seed*` (references), `results/segments_null_segmented/acceptance.json` | `acceptance.py` | Reference ensemble deleted: no backing run for the leave-one-out result; the null verdict cannot be re-evaluated. |
| Acceptance: a 20% wall-velocity change fails | `results/negative_wall08` | `acceptance.py` | Retained; MD z_shift (-3.0, -4.4, -3.1) passes the 5.02 limit, DPD (-45.0, -37.9, -30.1) fails. A steady change, not a transition defect. |
| Exchange lag leaves the cycle time unchanged | `results/lag_*` | fix keyword `lag`, removed 2026-09-22 | No backing run (removed intentionally). |
| Stage (a): driver reproduces the executables | `results/smoke_exec_cpu`, `results/smoke_driver_cpu` | `run.sh` with `LAUNCHER=driver` | Backed. Archived 2026-09-25 (out of date). |
| Stage (b): same-rank and 4 -> 2 relaunch of the plain scripts | `results/plain_continuous`, `results/plain_relaunch_same`, `results/plain_relaunch_2` | pre-package code | Backed. Archived 2026-09-25 (out of date). |
| Stage (c): CPU loop 2 -> 2 (null) -> 3, floor fit b = 5.2-5.5 ms; window 20 -> 23 at 42.6 ms | `results/auto_cpu_from2` | pre-package code, spec start 2 | Backed; transition 0.50 s checkpoint to checkpoint (0.37-0.39 s recorded). Archived 2026-09-25 (out of date). |
| Stage (c): resource objective 7 -> 6 -> 5, then hold; window 20 -> 28 -> 29 at 35 ms | `results/auto_cpu_resource` | pre-package code | Backed; the resource objective is not used by the product. Archived 2026-09-25 (out of date). |
| Stage (d): GPU peer through the Kokkos library; loop 2 -> 2 (null) -> 3 at 31.9 ms; floor fit b = 4.7-4.9 ms; window 20 -> 23 | `results/plain_gpu_continuous`, `results/plain_gpu_relaunch_2`, `results/auto_gpu_from2` | pre-package code | Backed. Archived 2026-09-25 (out of date). |
| Product-path accelerator floor 14% above the harness | `results/plain_gpu_*`, `results/auto_gpu_from2` vs `results/segments_null_continuous`, `results/rollback_test`, `results/revert_demo` | both paths | Backed; explained by the host -O0 build: no gap at -O3 (P1.7, Status 2026-10-13). Archived 2026-09-25 (out of date). |
| Fixed-schedule 4 -> 2 through the manager | `results/smoke_manager` | pre-package code | Backed. Archived 2026-09-25 (out of date). |
| Stage (e): `example_couette` unmodified under the driver; relaunch refused by the period check | `example_couette/results_driver` | pre-package code | Backed. |
| `example_couette` under `mscouple`: MD at 7 ranks 206.0 ms per exchange, picks 94-112, hold; GPU `mui_work` 2.4 of 12.8 ms (host -O0); seg01 verification-geometry SD 1.8%, lag-1 autocorrelation 0.854, 15% step about 70 s after launch; n* 108.7/171/427 at b = 0/5/10 (computed) | `example_couette/results_mscouple` | `mscouple` 2026-09-24, run on example inputs edited after `results_driver` (see Step 6 stage (e)) | Backed but stale: predates the current code (no `balance_pick` field). |
| 2026-09-24 package runs of `mscouple/examples/couette` (a CPU fixed schedule and an automatic GPU run) | none | `mscouple` | No backing run; the results formerly quoted from these runs are withdrawn and must not be cited. |
| Gate A product path, fixed schedule 7 -> 2 at cycle 10 (GPU): boundary verified (both checkpoints at cycle 10, timestep 100, manifests agree), 10 + 10 exchanges; contract-A phase and host stamps, with each peer's `t_exit` before `t_mpirun_exit`; a transition of 0.673 s (stop to first exchange 1.089 s, less the 0.415 s LAMMPS loop time of dpd's 10-exchange first chunk, `first_chunk_basis` "loop-time"; md's 0.451 s holds its wait for dpd), 1 node, local launch; 38-key monitor windows (contract-C calibration keys, `recv_mpi_ms_*`, `solver_by_host`) and per-host segment records | `results/gateA_fixed_gpu` | `mscouple` code of 2026-09-25 13:59-15:49, builds of 15:04 (`run-config.txt` lists the file times) | Backed (desktop mechanism test), verified by the final verifier; integration round 3 of 15:57, which replaces the round-2 run of 15:21. |
| Gate A repair, fixed schedule 7 -> 2 at cycle 10 -> 5 at cycle 20 (GPU): the stop at 20 falls inside the first chunk of seg01 (resumed at 10, derived window 30), which now ends at the stop (100-step first run on both peers); both boundaries verified, 10 + 10 + 40 exchanges; transitions 0.679 s (loop-time basis) and 0.707 s (window basis) | `results/gateA_two_boundary_gpu` | `mscouple` code of 2026-09-25 15:48-15:49 (driver and manager repaired) | Backed (desktop mechanism test). The same command aborted before the repair ("overshot the requested stop cycle 20"), also with the pre-Gate-A package. Round 3 reproduced 0.68 and 0.71 s in scratch; the retained run was kept. |
| Gate A product path, automatic loop (GPU): 7 -> 7 null relaunch, stop at cycle 102 (fresh cycle 60 + 2 x 20 + margin 2), thermo rows at step 1020 identical on both peers (`null_relaunch` passed); measured transition 0.749 s (stop to first exchange 1.725 s, less 30 x 32.54 ms of dpd's first window; the CPU peer's first window, 33.97 ms, would give 0.706 s) with `cost_source` "measured", `cost_key` [1, "local"]; hold at 7 for 261 decisions (pick 6 predicted 1.2-1.7% faster, below the 2% minimum; `balance_pick` 4; floor from the prior); 102 + 7898 = 8000 exchanges; 38-key windows; per-host solver time in the segment records; md busy 52%, dpd busy 98% | `results/gateA_auto_gpu` | `mscouple` code of 2026-09-25 13:59-15:49, builds of 15:04 | Backed (desktop only), verified by the final verifier; integration round 3 of 15:59-16:04, which replaces the round-2 run of 15:23. Not a Gate B result; its holds rest on the measured-versus-modelled gap (P0.2). Its decisions come from the pre-Gate-B controller (2% minimum improvement; 261 records, the first picking 6 at a predicted 1.6% improvement, "below the minimum; holding"); in Gate B step 2, before the repair rounds, the Gate B controller replayed on this telemetry held at 7 in all 262 consults. |
| Gate B product path from an explicit -np 2 (GPU), repaired code: seg00 at 2 stationary at window 11, then the null relaunch with the stop at 262 agreed by both fixes (`stop_agreed` 262 in both manifests), thermo rows at step 2620 identical, transition 0.67 s; 2 -> 3 at seg01 window 12 ("predicted saving 28.9% (lower bound 28.0%)", b = 0 prior), stop 586 agreed; verified 43.14 -> 31.86 ms over matched windows [9, 9], change -26.1% (se 0.26%, bound 0.50%); floor fitted online from 2 and 3 ranks, b 4.69-4.95 ms (SE 0.20-0.24 ms); cycle excess over max(active) 0.06% at 2 ranks and 3.4-3.6% at 3, giving an imbalance scatter of 0.074 (se 0.019, model-form error included) calibrated at 3; a lazy wait (seg02 windows 12-16: "6 ranks would have saved 0.41 ... 0.55 s of the 0.68 s transition"), then 3 -> 6 at window 24 ("predicted saving 3.5% (lower bound 1.5%)", predicted cycle 30.67 ms), stop 1446 agreed; verified 31.65 -> 31.46 ms over [8, 8], change -0.6% (se 0.49%, bound 0.96%): not significantly faster, and a growth fails only when significantly slower, so it stands, and the 6-rank excess (1.48%) then capped the scatter at 0.047; at seg03 windows 25-26 the cycle stepped from 31.0-31.6 to 34.0-34.6 ms (the host-side step of the larger-count desktop runs: dpd `mui_work` 18.4 -> 20.7 ms, md solver 15.7 -> 17.6 ms); g1 fitted online (0.177 ms/rank from 2 boundary pairs); release 6 -> 3 at window 47 ("predicted saving 7.3% (lower bound 5.6%)"), stop 3065 agreed; verified 34.19 -> 32.20 ms, change -5.8% (se 0.19%), stands; then holds at 3 ("pick equals the current allocation") to the end; next window 23 -> 33 cycles from the predicted 30.7 ms; transitions 0.67, 0.68, 0.72 and 0.69 s; 262 + 324 + 860 + 1619 + 6935 = 10000 exchanges on both peers; measured cycle 42.93 / 43.16 ms at 2 ranks, 31.83 / 31.96 ms at 3, 31.45 ms at 6 before the step and 34.38 ms after; 39 records standing for 109 consults, 47.5 kB; manager CPU 0.39 s over 340 s, RSS 22.1 MB; a window-by-window replay of this telemetry through the current Controller gives the same 2 -> 3 -> 6 -> 3 path | `results/gateB_auto_gpu_from2` | `mscouple` repaired code (`controller.py` 2026-09-26 06:35, `manager.py` 02:19, `allocation.py` 01:33, `elastic.py` 01:27, `driver.py` 01:25; fix 2026-09-25 18:09), builds 18:10, nothing to rebuild (`run-config.txt` lists the file times); repair integration round 3, 2026-09-26 07:49-07:55 | Backed (desktop only), checked directly by the repair verifier; replaces the repair-round-2 run (archived), which took the same path (6 predicted 3.4% faster, measured -0.9%). No foreign load, 100 C package maximum. Three earlier attempts were set aside in scratch: one ran under another session's simulator batch (2 -> 4 -> 7; the growth to 7 measured +8.8% and was reverted to 4: evidence for the revert path only); two ran while the dpd host core was held at 4.5 GHz (dpd service 35.5-35.8 ms; 2 -> 3 verified -16.7% and -16.2%, then held at 3 on "predicted saving 1.2% at 6 ranks is within the noise"), decisions consistent with that state. The 3 -> 6 move is D4's overconfidence (P0.2). |
| Gate B product path at the derived start 7 = ceiling (GPU), repaired code: seg00 stationary at window 11, then the null relaunch with the stop at 262 agreed by both fixes, thermo rows at step 2620 identical, transition 0.72 s; seg01: 61 consult lines, all hold; the 16 stationary ones say "pick equals the current allocation" (prior, balance point 4, one observed count): no growth past the ceiling, no release; the cycle stepped from 31.1-32.2 to 35.5-36.0 ms at seg01 windows 37-38 (host-side step: dpd `mui_work` 18.5 -> 21.8 ms), seg01 median 35.62 ms, md busy 49%, dpd 98%; the half test caught the step and consults re-armed; 262 + 9738 = 10000 exchanges on both peers; 12 records standing for 44 consults (the 17 holds after the last written record are not written), 8.1 kB; manager CPU 0.39 s over 355 s, RSS 22.0 MB | `results/gateB_auto_gpu` | as above; 2026-09-26 07:55-08:01 | Backed (desktop only), checked directly by the repair verifier; replaces the repair-round-2 run (archived). An earlier quiet attempt with the dpd host core at 4.5 GHz made the same decisions (scratch `auto_attempt1_run`). Design limit O1: 3 ranks ran at 31.8-32.2 ms in `gateB_auto_gpu_from2`, but one observed count predicts no release faster. |
| Gate B fixed schedule 7 -> 2 -> 5 (GPU, `--boundaries 10,30 --ranks-at 10=2,30=5 --window 5`), repaired code: both stops agreed through the coupling (manifests `stop_request` = `stop_peer` = `stop_agreed` = 10 and 30); the stop at 30 falls inside seg01's first chunk, which ends there; transitions 0.704 s (loop-time basis) and 0.733 s; 10 + 20 + 70 = 100 exchanges on both peers; no controller and no null relaunch (developer schedule); both scheduled counts are grid candidates on this box, so nothing is snapped | `results/gateB_fixed_gpu` | as above; 2026-09-26 07:23 | Backed (desktop only, mechanism), checked directly by the repair verifier; replaces the repair-round-2 run (archived). Made while the dpd host core was held at 4.5 GHz; timings only set the windows. The G4 agreement on the Kokkos build in mean mode rests on the pre-repair scratch runs `kk_mean_fixed` and `auto_mean` (verifier row below); no C++ changed since. |
| Gate B round-3 product runs, pre-repair code: from an explicit -np 2, the null relaunch (stop 282 agreed), 2 -> 3 predicted 29.5% (lower bound 27.0%, b = 0 prior), verified 43.29 -> 31.87 ms (-26.4%), floor b 4.75 ± 0.62 ms, then held at 3 on "predicted saving 0.0% at 4 ranks is within the noise" with a 3.19% cycle excess over max(active) at 3 ranks against 0.06% at 2 (the constant-gap defect, D4), 45 records, 47.1 kB; at the ceiling 7, held at 7 (null relaunch at 302, median 35.97 ms after a host-side step; 60 records, 46.1 kB); fixed schedule 7 -> 2 -> 5 with both stops agreed (transitions 0.666 and 0.698 s) | `../demo_archive/md_dpd_couette_results_2026-09-25/gateB_round3/` (`gateB_auto_gpu_from2`, `gateB_auto_gpu`, `gateB_fixed_gpu`) | `mscouple` code of 2026-09-25 18:09 to 2026-09-26 00:08, builds 18:10; integration round 3, 2026-09-26 00:09-00:22 | Archived 2026-09-26 03:06 (out of date: the code the repair changed); verified by the first final verifier. Cited for the pre-repair behaviour only (Status, P0.2 row). The repair's intermediate runs are in `gateB_repair1/` and `gateB_repair2/`. |
| Gate A unit tests: 127 in `mscouple/tests` (among them manager-loop tests with a fake mpirun for a slow consult, a slow satellite acquisition, a status gap, an exhaustive no-read-past-stop sweep, fixed-schedule acquisition and a short grant; `plan_stop`; transition arithmetic; `--no-grow`; the dry run against the Manager; `processors` fitting and replay order; phase stamps; transition-cost precedence) and 3 in `md_dpd_couette/test_acceptance.py`; `py_compile` clean on `mscouple/*.py`, `mscouple/tests/*.py` and `md_dpd_couette/{plot,figures,report_page,acceptance}.py` | `mscouple/tests/`, `md_dpd_couette/test_acceptance.py` | `~/wenv/bin/python -m unittest discover -s mscouple/tests`; `~/wenv/bin/python -m unittest md_dpd_couette/test_acceptance.py`; run by integration round 3 and re-run by the verifier, 2026-09-25 | Pass (unit tests against fakes). |
| Gate A desktop checks outside the retained runs: `md_dpd_couette/run.sh` CPU atom with `EQUIL_CYCLES`, CPU mean and atom with `PROFILES=no` and warmup, GPU velocity-and-force and force-only in atom and mean modes, GPU atom through `LAUNCHER=driver` (exchange counts as configured, dangerous builds 0, every new key present, `pair dpd/kk` on a `kokkos_device` list); `processors 2 * *` replayed 7 -> 3 under `-np auto` (fitted to `* * *`) and 4 -> 3 -> 6 under `-np 4` (issued unchanged at 4 and 6, fitted at 3); `--no-grow`; the E0 recipe (`--no-grow --boundaries 100000 -np 3`, CPU: one segment, no decisions, 20 exchanges); a CPU two-boundary schedule with non-aligned stops (7, 19; 7 + 12 + 11 exchanges; transitions 0.467 and 0.507 s); simulator scenario h3 with the final `plan_stop` (5 seeds, 0 crashes) | session scratch `scratchpad/gateA/integration-r3/` (`cpu_*`, `gpu_*`, `procs/run_auto`, `procs/run_np4`, `nogrow_gpu`) and `scratchpad/gateA/verifier/r3-independent/` (`e0_recipe`, `two_cpu`, `harness_mean`, `sim`), outside the repository | `run.sh`, `mscouple`, `mssim.py`, 2026-09-25 | Checked by integration round 3 and the verifier; not retained, so not a reference run. Copy a `processors` replay run into `results/` before citing P0.6a beyond this plan. |
| Gate B unit tests: 368 in `mscouple/tests` since the repair (308 before it; by file controller 115, manager 118, driver 77, elastic 36, grid 15, monitor 7). Gate B (controller: 63, 126 and 252 ranks, revert of a revert, partial grant, b ≥ G, region bans and their expiry, stationarity, derived thresholds, the constant gap, lazy provisioning, between-segment noise, the accelerator slope, one-node growth, short non-stationary segments, a forced release below the ceiling, the accelerator-bound label; grid: LAMMPS's grids, pinned factors, swaps, candidates; driver: the collective stop against a fake and `LammpsStopTests` against the real fix on the CPU build, status geometry, the `processors` notice, a vanishing control file, `unfix`; manager: backoff, null-relaunch placement, candidates, declined-stop re-issue, job end, watchdog phases, retry and fallback, retention, continuation and locking, the reserved core; elastic: the blacklist). The repair added (controller, among them `RepairRoundThreeTests`): close counts pooled and a fit identified only on conditioning or the raw span, a close pair after a start snap falling back to the prior, a slow close count passing no conditioning test; the imbalance scatter, its error at both counts, its refutation and caps, no calibration from a large excess far from balance; one regret per move; the revert of an inconclusive growth; failed acquisitions not counted as measurements; a continuation recovering the holds left unwritten; the geometric record rate, also for a waiting verification. Manager: the pinned start (literal, `-var`, index variable, variable-valued with the late snap, explicit `-np`, no compatible count, continuation), `start_snap_due`, `wants_more_ranks`, the safety-boundary fold only when the snap target is predicted no slower, no snap at the ceiling, the consult keywords with and without a pool, measured against bound acquisition. Driver: the script scanner. Elastic: the acquisition bound. And 3 in `md_dpd_couette/test_acceptance.py`; `py_compile` clean on `mscouple/*.py` and `mscouple/tests/*.py` | `mscouple/tests/`, `md_dpd_couette/test_acceptance.py` | the Gate A commands; run by repair integration round 3 (368, 73 s) and re-run by the repair verifier, 2026-09-26 (308 in Gate B's integration round 3) | Pass (unit tests against fakes; `LammpsStopTests` run the real fix and are skipped without the CPU build; none was skipped in the repair runs). A mutation check (the old label criterion restored) fails the round-3 test. The repair verifier found the old tests it changed adapted to the new behaviour (per-move regret, the cost key, pooled close pairs), none weakened without a reason. |
| Gate B desktop checks outside the retained runs (integration round 3, pre-repair code): the `run.sh` smoke suite of 12 cases (CPU atom with `EQUIL_CYCLES`, CPU mean and atom with `PROFILES=no`, CPU segments 2 -> 3, GPU velocity-and-force and force-only in atom and mean modes, GPU atom through `LAUNCHER=driver`, GPU segments 4 -> 2, the harness decider `controller.py --b-ms 6.9` over 3 x 200 cycles: 2 -> 4, then "telemetry not stationary" on the short segment, the documented requirement), all exit 0 and clean over 16 segment directories; a pinned `processors 2 * *` under `-np auto` (candidates 2, 4, 6; every substitution in `manager.log`; 7 moved to 6 at the first stationary hold after the null relaunch), under `-np 3` (kept, with a note) and in a fixed schedule (3 used as 2, 5 as 4; grids [2,1,3], [2,1,1], [2,1,2]); a declined stop (md declined 342, the manager re-issued 384, both agreed); watchdog and retry (a killed dpd driver, a stopped dpd driver, one of 7 md ranks killed, a failure right after 7 -> 3 retried at 7 with 3 recorded as failed); continuation (SIGTERM, then SIGKILL of everything, then completion from seg01 without repeating the null relaunch, then a finished run not reused); restart retention over four boundaries; the Kokkos + mean collective stop; the P0.9 dry run on the desktop and against a fake SLURM | session scratch `scratchpad/gateB/integration-r3/` (`cpu_*`, `gpu_*`, `procs_*`, `declined`, `wd_*`, `ex_cont`, `retention`, `kk_mean_fixed`, `dryrun_*`), outside the repository | `run.sh`, `mscouple`, 2026-09-26 | Checked by integration round 3, consistent with the verifier's own runs; not retained, so not a reference run. Copy a `processors` run and a continuation run into `results/` before citing them beyond this plan. |
| Gate B repair desktop checks outside the retained runs (repair integration round 3, repaired code): a pinned `processors 2 * *` under `-np auto` (`manager.log`: "the derived 7 md ranks cannot keep the pinned processors factors 2 * * of in.md; starting at 6 ... (read from the script before launch)"; a `start` event with derived 7, ranks 6, source script; seg00 on a 2x1x3 grid; no substitution; candidates 2, 4, 6; null relaunch passed, then holds at 6), under `-np 3` (kept as asked; each segment logs "issued 'processors * * *' for 3 ranks in place of 'processors 2 * *' (Px 2 -> *)"), a variable-valued pin (`variable px equal 2`: unknown from the text, seg00 and seg01 at 7 with `*` substituted and logged, moved to 6 at the first stationary hold after the null relaunch) and a `-var` pin (read from the text, starts at 6, no substitution); an accelerator-bound start that is not a candidate (`comm_modify cutoff 6.0`: 7 = 1x1x7 excluded, candidates 1-6, md busy 49%, dpd 98%; no snap in two segments, every consult "pick equals the current allocation"); a live heavy-MD fixed schedule 4 \| 4 \| 5 replayed through the current Controller (the 4/5 pair pooled and "not identified", the prior proposes 5 -> 7 at a predicted 32-36%, lower bound 31.7-36.4%, until the horizon is too short; on round 2's `pair_fixed` telemetry the pre-round-3 controller stalls "within the noise (lower bound -1.808 ms)" where the current one proposes 5 -> 6, lower bound 5.8%); the harness `SEGMENT_DECIDER` command line (`controller.py`, rc 0, a valid count and a record); three from2 attempts and one start-at-7 attempt set aside for the machine state (`gateB_auto_gpu_from2` row); every run rc 0 with clean logs; both builds current and the md5 of the sources and libraries unchanged from 06:57 to the end | session scratch `scratchpad/gateB-repair/integration-r3/` (`procs_auto`, `procs_np3`, `late_auto`, `var_auto`, `nc_auto`, `pair_up` with `replay_*.txt`, `harness_decider`, `from2_attempt{1,2,3}_run`, `auto_attempt1_run`, `replay_from2_final.txt`, `unittest_*.txt`, `md5_*.txt`), outside the repository | `mscouple`, `run.sh`, 2026-09-26 06:58-08:01 | Checked by repair integration round 3 and consistent with the repair verifier's own checks; not retained, so not a reference run. Copy a pinned-`processors` run into `results/` before citing D2 beyond this plan. |
| Gate B verifier's own checks (first final verifier, pre-repair code): the grid replica against real LAMMPS (`mpirun --oversubscribe` on the 100.56 x 100.56 x 51 box at n = 6, 12, 16, 18, 24, 30, and `processors 2 * *` on 20 x 20 x 40 at n = 4, 6: every grid matched, tie order included); a consult benchmark (10,800 one-window consults at n = 2000, n* about 3333, 2210 candidates: median 4.94 ms, p99 5.26 ms, maximum 12.8 ms, RSS 15.4-16.1 MB, largest record 1.46 kB, 15.7 MB of records); the floor-fit defect reproduced with the real Controller (counts 62 and 60: fit accepted with SE(b) 14.2 ms at a relative spread of 0.016, then "flat" after 3% drift); product runs `fixed_gpu` and `auto_mean`; a re-run of five simulator cells, which reproduced the simulator's numbers within 0.02 points | session scratch `scratchpad/gateB/verifier-r3/` (`bench/cost.py`, `bench/floor_near_g.py`, `sim/`), outside the repository | final verifier, 2026-09-26 | Checked; not retained. |
| Gate B repair verifier's own checks: diffs against the pre-repair backup (`controller.py` about 1200 lines, `manager.py` about 400, `driver.py` +141, `elastic.py`, the `allocation.py` docstring, `README.md`, the tests; `launch.py`, `grid.py`, `monitor.py` and `src/` unchanged; no new argparse option, environment variable or Policy field; new constants stated as bounds); D1 reproduced with the real Controller (true CPU service 1470/n + 3 ms, G 13 ms, a 62-rank null pair, the manager's start-snap record, then 60, held 62, reachable 254, 64-slot nodes: the current code pools [60, 62] as unidentified, uses the prior and grows 60 -> 120 after 32-42 windows; 40 of 40 random trials grow, against 8 of 40 on the pre-repair code, which holds at 60 for 800 windows on "flat"); `script_processors` probes (literal, map, part, continuation line, comment, index variable, `-var`, equal-style variable, `if` branch, 2d, all pinned); `import mscouple.manager` and `driver` load neither lammps nor mpi4py; the retained runs' manifests, exchange counts and logs; single-seed simulator re-runs against the live repository (b3 heavy seed 0: 62 -> 72 -> 62, +1.08% against static at start; g heavy seed 0: +0.92% with no decision boundary; b1 heavy seeds 0-2; b1 heavy seed 3: 62 -> 121 -> 242 -> 182; a2 light seed 0: 442, +1.59% against use-all; h_slow_sat light seed 4); the pooled-spread case (60, 72, 80) | session scratch `scratchpad/gateB-repair/verifier-r3/` (`d1_repro.py`, `d1_current.txt`, `d1_before.txt`, `*.diff`, `pins/`, `sim/`, `ut_*.txt`), outside the repository | repair verifier, 2026-09-26 | Checked; not retained. |
| Gate B simulator (round 3, pre-repair code): 1010 runs driving the real manager methods, the real Controller and `elastic.SlurmPool` on a fake SLURM against ground-truth cost models (64-core nodes, box 100.56 x 100.56 x 51, derived start 62, 2 h), with a 1.2%/3.6% cycle gap, 3% per-cycle imbalance scatter, mild drift, a 10% chance per peer of a 0-3 s control-file lag, and light (1 s + 0.02 s/rank) or heavy (10 s + 0.1 s/rank) transitions: a main matrix of 14 scenarios x 2 transition costs x 5 seeds, ablations (no safety boundaries, no lazy gate, constant gap, drift none/strong, static) and 30 elastic stress runs; noise of the wall-time metric 0.06% (70 static runs); results in the P0.2 row and the regime table | session scratch `scratchpad/gateB/sim-r3/` (`gbsim.py`, `run_gb.py`, `h_stress.py`, `main.json`, `nosafety.json`, `nolazy.json`, `nolazy_nosafety.json`, `constgap.json`, `drift.json`, `static.json`, `h_stress.json`, `log_*.txt`), outside the repository | simulator agent, 2026-09-26; repository md5 unchanged | Simulation, not a run; a regression harness, not validation. Not simulated: failures, the watchdog, retries, continuation, job end, the driver's chunking of uncoupled runs. |
| Gate B simulator re-run after the repair: the round-3 matrix and seeds (above) driving the repaired manager methods and Controller (a snapshot md5-identical to the repository: `controller.py` 281d0be7, `manager.py` 172011c5, `driver.py` 9d097079), with the repair's glue (pins, the start-snap fold at safety boundaries, structural and controller columns, `ban_counts`); 1186 runs: main 140 (14 scenarios x light/heavy transitions x 5 seeds), no safety boundaries 140, static 70, drift none and strong 280, no lazy gate 140, neither 140, constant gap 40, elastic stress 30 plus 30 in detail, the pinned start 36 (the real `Manager.pinned_start` on a script text) and an ablation without the in-reservation pricing 140; no crash, controller error or transition to a banned count; static noise 0.056% at most. **Targets, literal (every boundary, the whole wall time): not met.** Median boundaries ≤ 4 in 3 of 34 rows; within about 1% of use-all in 5 of 12 monotone rows; static at start exceeded beyond noise by g (+0.12% light, +0.91% heavy) and b3 (+0.19%, +1.17%). **Targets on the controller's decisions alone (decision boundaries, loss beyond the null relaunch and safety boundaries): not met.** Decision boundaries 0-4 in every row and no banned transition (met); controller loss 1.46-1.65 points in the heavy a and e1-e4 rows, 3.72 in a2 heavy and 1.20 in a2 light; b3 0.47 (heavy) and 0.07 (light) points against static at start. The elastic criterion (growth while wall time falls, no crash) is met in all 40 elastic runs. Numbers in the P0.2 row | session scratch `scratchpad/gateB-repair/sim-r3/` (`gbsim.py`, `run_gb.py`, `h_stress.py`, `pin_check.py`, `main.json`, `nosafety.json`, `static.json`, `drift.json`, `nolazy.json`, `nolazy_nosafety.json`, `constgap.json`, `h_stress.json`, `h_detail.json`, `pin_check.json`, `abl_noHeld.json`, `table_final.json`, `analyze.py`, `final_table.py`, `log_*.txt`; the round-3 inputs in `r3/`), outside the repository | simulator agent, 2026-09-26; repository md5 unchanged before and after | Simulation, not a run; a regression harness, not validation: outside evidence for the decision rule. Its transition cost does not depend on the node count, so it cannot reward D7's node-aware pricing (E1). Under 24- to 28-way parallel load it is not fully deterministic (single-seed medians moved between runs; low-load reruns were identical). Not simulated: failures, the watchdog, retries, continuation, job end, the driver's chunking of uncoupled runs. |
| Owner-decision round product path at the derived start 7 = ceiling (GPU), with `--safety-interval 120`: null relaunch at stop 222 (thermo rows at step 2220 identical, transition 0.77 s); every stationary consult at 7 named probe 5 ("a safety boundary may probe 5 ranks, predicted no slower"); the first safety boundary (16:36:25, held 2 min) relaunched 7 -> 5 with a `probe` record (segment 1, release, source manager) and no verification of it; accelerator pair 7 -> 5 over matched windows -6.4% (36.32 -> 34.0 ms), g1 1.16 ms/rank (se 0.33) accepted from one boundary pair and `separated`; then "predicted saving 3.3-3.4% at 4 ranks is within the noise" (lower bound -3.8 to -0.12 ms; the between-segment variance, dof 2, carries the 7-rank host-side step as drift) and at the end "does not exceed the transition cost"; a second safety boundary at the same count (relaunch pair -3.2%); median cycle at 7 33.4 ms before the step and 37.1 ms after, at 5 34.6-35.9 ms; 222 + 3412 + 3431 + 2935 = 10000 exchanges on both peers; transitions 0.77, 0.73, 0.75 s; 22 records, 23.5 kB | `results/gateB1008_auto_gpu` | `mscouple` code of 2026-10-08 (`controller.py` 16:19, md5 30f73e13; `manager.py` 15:55, ae8fbde9; `launch.py` 15:47, 59d2647e; the rest unchanged), builds of 2026-09-25 18:10 (no C++ change); 2026-10-08 16:34-16:40 | Backed (desktop only, mechanism and decision test). No foreign load; package at 100 C. |
| Owner-decision round product path from an explicit -np 2 (GPU), default safety interval: null relaunch at stop 222 (thermo rows identical, transition 0.69 s); 2 -> 4 at the first stationary consult after it ("predicted saving 27.8% (lower bound 20.1%)", b = 0 prior; 4 not measured, so no lazy wait), stop 477; verified 44.12 -> 32.40 ms over matched windows [8, 8], change -26.6% (se 2.8%, bound 5.5%), stands; accelerator pair -0.4% (g1 not accepted), floor fitted online from 2 and 4, imbalance scatter used; then held at 4 to the end on "predicted saving 1.2-1.4% at 7 ranks is within the noise"; median cycle at 4 34.55 / 34.86 ms (first / second half, after the 4-rank host-side step); 222 + 255 + 9523 = 10000 exchanges; transitions 0.69, 0.71 s; 18 records, 19.1 kB | `results/gateB1008_auto_gpu_from2` | as above; 2026-10-08 16:40-16:46 | Backed (desktop only). Ended at 4, where `gateB_auto_gpu_from2` (2026-09-26 code: 2 -> 3 after a lazy wait, then 3 -> 6 -> 3) ended at 3 at 31.8-32.2 ms: the first pick differed between two counts the one-count prior predicts within a few tenths of a millisecond, and the 4-rank step comes after the boundary's matched windows. Not a reference for the desktop optimum. No foreign load; package at 100 C. |
| Owner-decision round product path at the derived start 7 on the fixed code, with `--safety-interval 120`: "safety boundaries every 120 s (developer option --safety-interval)" logged and `safety_s` 120 in run.json's job entry; null relaunch at stop 242; probe 7 -> 5 at the first safety boundary ("the count held 120 s (interval 120 s); stop at cycle 3764"), not verified; accelerator pair -10.7%, g1 1.90 ms/rank (se 0.21) accepted and conditioned, so `separated` and the floor lifted: "predicted saving 5.7-6.0% at 4 ranks is within the noise" through segment 2; after the second relaunch pair se 0.49, not separated, the floor applied, 0.4-2.5% predicted (corrected 2026-10-09 from the records; first written as se 0.49 throughout and the floor kept); median cycle at 7 31.36 ms, 32.09 then 36.37 ms across the host-side step, at 5 33.50 and 33.46 ms; 242 + 3522 + 3614 + 2622 = 10000 exchanges; 23 records | `results/gateB1008_auto_gpu_fix` | `mscouple` after the review's fixes (`controller.py` c736913e, `manager.py` 494ec926, `launch.py` a785de97, 2026-10-08 17:43), builds of 2026-09-25; 2026-10-08 19:01-19:07 | Backed (desktop only). Supersedes `results/gateB1008_auto_gpu` (v3 code) as the probe's desktop evidence; no foreign load; package at 100 C. |
| Owner-decision round product path from an explicit -np 2 on the fixed code: null relaunch at stop 222; 2 -> 4 at the first stationary consult after it ("predicted saving 28.4% (lower bound 21.7%)"; the record carries `lazy_waived`), verified -27.2% (se 1.8%), then held at 4 on "predicted saving 1.4% at 7 ranks is within the noise"; median cycle at 4 33.06 ms; 222 + 301 + 9477 = 10000 exchanges; 18 records | `results/gateB1008_auto_gpu_from2_fix` | as the row above; 2026-10-08 19:09-19:14 | Backed (desktop only); the same path as `results/gateB1008_auto_gpu_from2` (v3 code). |
| Adversarial review of the 2026-10-08 change: six dimension finders (lazy gate, probe in controller and manager, accelerator floor, safety option and launch, tests and docs) over the diff against the 2026-09-26 backup, three refutation lenses per finding (code tracing, reproduction, design intent), 24 findings, all upheld and reproduced (severities after verification: 1 medium, 23 low); the completeness critic was stopped unfinished at a usage limit | session workflow `wf_d761dfa0-8d6` (journal in the session directory, outside the repository) | review workflow, 2026-10-08 | Checked; fixes in the code (Status 2026-10-08). |
| Owner-decision round unit tests, 2026-10-08: 384 in `mscouple/tests` after the review's fixes (378 with v3; 368 before the round; controller 125, manager 124): `ProbeTests` in both files (the probe proposal and each exclusion alone, a close pair that does not exclude it, a probe measured and not verified, the manager's `probe_target`, `fold_probe` on the latest successful result only, the probe replacing an unpinned start snap and a pinned start snapping first, `--safety-interval` parsing, validation, exposure bound, verification wait, log line and run.json), `ReviewRoundTests` (the accelerator line held one identification step below the counts measured, `separated` only for conditioned pairs, the tie to a measured count, `lazy_waived`/`lazy_pick`, the command line naming no probe), a change inside the slots held not waiting for a gated one beyond them, the regret-side rule on a second consult; the lazy-gate tests now run beyond the slots held through a measured boundary onto a second node; and 3 in `md_dpd_couette/test_acceptance.py` | `mscouple/tests/` | `~/wenv/bin/python -m unittest discover -s mscouple/tests`, 2026-10-08 | Pass (unit tests against fakes; `LammpsStopTests` ran against the CPU build). |
| Owner-decision round simulator, 2026-10-08: the Gate B simulator of 2026-09-26 (same harness, matrix and seeds) driving the changed manager and Controller, with the probe folded into the safety-boundary branch as `Manager._run` does and four scenarios added (one 64-core node, ceiling and derived start 62: i, A = 200 ms·rank, b = 3, G = 10 + 0.08 n; i2, G = 10 + 0.03 n; i3, G = 13; i4, A = 1470, G = 13); main matrix 180 runs per variant (v1 point estimate, v2 lazy gate beyond the slots held only, v3 implemented), drift none and strong 360, no safety boundaries 180, constant gap 50, elastic stress 30, pinned start 36, and the pre-change code on the i rows 40; no crash or controller error; results in Status 2026-10-08 | `review-state-2026-09-25/sim-2026-10-08/` (outside the repository: `gbsim.py`, `run_gb.py`, `scenarios.py`, `compare_v3.py`, `out/*.json`, `out/log_*.txt`, `out/compare_v3.txt`, `snap-new/` the code simulated, md5 in `out/snap_new_md5.txt`; the pre-change results in `base/`) | simulator, 2026-10-08 | Simulation, not a run; a regression harness, not validation. v1 and v2 code states are described, not kept (only v3 is in `snap-new/`). Not simulated: failures, the watchdog, retries, continuation, job end, uncoupled chunks. After the review the fixed code was re-run as v4 (main 190 runs with the knee scenario i5 added, drift none and strong 380, no safety 190, constant gap 50, elastic stress 30, pinned start 36, the pre-change code on i5 30); its code is `snap-fix/` (md5 in `out/snap_fix_md5.txt`, identical to the repository's on 2026-10-08), results in `out/v4_*.json`. |
| Second review of the 2026-10-08 change and its fixes: a finder per first-review fix, then the completeness pass the first review had not finished, refutation lenses per finding (102 agents); 32 findings upheld, none refuted (6 medium, 26 low) | session workflow `wf_13b8df35-16a` (its findings in `review-state-2026-09-25/review2-2026-10-08/review2.json`, outside the repository) | review workflow, 2026-10-08/09 | Checked; fixes in the code (Status 2026-10-09). |
| v5 unit tests, 2026-10-09: 396 in `mscouple/tests` (384 before; controller 131, manager 130, driver 77, elastic 36, grid 15, monitor 7): `ReviewTwoTests` (controller, 6), `ReviewTwoManagerTests` (manager, 5) and a manager test of a `probe_return` launched off the grid; three checked to fail with their fix reverted (the retry's safety clock, the start-snap fold's freshness, the off-grid launch); 3 in `md_dpd_couette/test_acceptance.py`; `py_compile` clean | `mscouple/tests/` | `~/wenv/bin/python -m unittest discover -s mscouple/tests`, 2026-10-09 | Pass (unit tests against fakes). |
| v5 simulator, 2026-10-09: the 2026-10-08 harness with a fixed 3 ms consult charge (`GBSIM_CONSULT_S`; an isolated re-run matched the matrix in 15 of 15 runs) and the manager's `probe_return` exception; v3 main 190; v4 and v5 each main 190, drift none and strong 380, no safety boundaries 190, constant gap 50, elastic stress 30, pinned start 36; also v5 with the real-time charge after the `probe_return` mark (the matrix before the mark, which showed 62 snapped to 60, was overwritten; its traced seed is kept in `runs-kept/v5-before-mark_g_small_system_1_light_mild/`, and the h_c_gpu and c2 light traces the Status cites in `runs-kept/`); no crash or controller error | `review-state-2026-09-25/sim-2026-10-08/` (`run_det.sh`, `run_v5.sh`, `compare_v5d.py`, `out/v3d_*`, `out/v4d_*`, `out/v5d_*`, `out/v5_*`, `out/compare_v5d.txt`; `snap-v5/` the code, md5 in `out/snap_v5_md5.txt`; the repository's `controller.py` differed from it only by a docstring rewrap until the v6 changes of 2026-10-09) | simulator, 2026-10-09 | Simulation, not a run; a regression harness, not validation. Not simulated: failures, retries, continuation, job end. |
| v5 product path at the derived start 7 = ceiling (GPU), with `--safety-interval 120`: the v5 start log line; null relaunch at stop 222 (thermo rows identical, transition 0.75 s); probe 7 -> 5 at the first safety boundary (00:35:25, held 120 s), not verified; g1 2.22 ms/rank (se 0.24) accepted from one boundary pair and separated; 4 predicted 6.6-7.1% faster, inside the noise until a regime change inside the segment added a degree of freedom to the drift estimate (quantile 4.10 -> 3.16), then "change 5 -> 4: predicted saving 6.6% (lower bound 0.7%), gain 0.78 s over 3404 exchanges exceeds the transition cost 0.75 s" (`lazy_waived`), verified 34.17 -> 33.23 ms over matched windows [8, 8] (-2.75%, se 1.26%); held at 4 to the end; median cycle 32.23 ms at 7 (36.14 ms after its step), 33.82 ms at 5, 33.54 ms at 4; 222 + 3490 + 2942 + 3346 = 10000 exchanges on both peers; 24 records | `results/gateB1009_auto_gpu_v5` | `python -m mscouple` as in its `run-config.txt`; 2026-10-09 00:33-00:39 | Backed (desktop only, mechanism and decision); the v4 run with the same command stayed at 5 (the drift sample; `run-config.txt`). |
| v6 unit tests, 2026-10-09: 406 in `mscouple/tests` after the check of v6 (402 before it, 396 before v6; controller 140, manager 131, driver 77, elastic 36, grid 15, monitor 7): `ReviewThreeTests` (9), `ReviewThreeManagerTests` (1), three log-wording assertions made exact, a vacuous assertion removed; 4 in `md_dpd_couette/test_acceptance.py` (`LoopSummaryTests` added); sixteen mutants that each revert one v6 fix or guard fail their test | `mscouple/tests/`, `md_dpd_couette/test_acceptance.py` | `~/wenv/bin/python -m unittest discover -s mscouple/tests`, 2026-10-09; mutants in session scratch | Pass (unit tests against fakes). |
| Final review of v5: finders for the code, its tests, the documents and the numbers, two refutation lenses per finding, a completeness critic (83 agents); 38 of 39 findings upheld (8 medium, 30 low), one more from the critic (medium) | session workflow `wf_30f2e028-6d8` (its result in `review-state-2026-09-25/review3-2026-10-09/result.json`, outside the repository) | review workflow, 2026-10-09 | Checked; fixes in the code (Status 2026-10-09). |
| Check of v6: finders for the v6 code and tests and for the documents and their numbers, two refutation lenses per finding (32 agents); 15 findings upheld, none refuted (5 medium, 10 low) | session workflow `wf_4bddeb14-51a` (its result in `review-state-2026-09-25/review4-2026-10-09/result.json`, outside the repository) | review workflow, 2026-10-09 | Checked; fixes in the code (Status 2026-10-09). |
| v6 simulator, 2026-10-09: the fixed-charge matrix (`run_det.sh`) on the v6 code before (`snap-v6/`) and after (`snap-v6b/`) the check of v6: main 190, drift none and strong 380, no safety boundaries 190, constant gap 50, elastic stress 30, pinned start 36 each; against v5 every run equal in final count, decision boundaries, boundaries, wall time and consults; `decisions.jsonl` smaller in the 210 matrix runs that name a probe and larger in none (142.0 -> 121.7 MB before the check, 123.7 MB after it, which writes a hold naming a probe after any record that named none) | `review-state-2026-09-25/sim-2026-10-08/` (`out/v6d_*`, `out/v6bd_*`, `compare_v6b.py`; md5 in `out/snap_v6_md5.txt` and `out/snap_v6b_md5.txt`; the repository's code is identical to `snap-v6b/`, its README edited after the runs) | simulator, 2026-10-09 | Simulation, not a run. No failures are simulated, so `forget_segment` and the retry paths rest on their unit tests. |
| Satellite acquisition, launch and release | `mscouple/tests/test_elastic.py`; `cluster/results/e1_17400913`, `cluster/results/e3_17472144` | unit tests against a fake SLURM; E1's grow run (whole-node satellite) and E3 (spare-core satellite over two nodes) on Palmetto 2 | Backed for the 2026-10-16 code; the 2026-10-17 changes (time floor, expiry boundary, alternatives, deferred-saving gate) are not yet run on a cluster. |
| Gate A cluster checks: 59/59 on a whole 64-core node and on 16 cores of a 56-core node | `cluster/results/palmetto/` | `cluster/job_check.slurm`, jobs 17118097 and 17119969, 2026-10-12 | Backed (Status 2026-10-12; Open MPI 4.1.6). |
| Sizing: the package example's balance levels off at about 19 (56-core) and 27 (64-core) md ranks | `cluster/results/size_17180458`, `cluster/results/size_17166672` | `cluster/job_size.slurm`, 2026-10-13 | Backed (Status 2026-10-14). |
| E0: balance 25.3 md ranks, cycle flat from 28 to 62 | `cluster/results/e0_17228466` | `cluster/job_e0.slurm`, array 17228466, 2026-10-14 | Backed (Status 2026-10-14). |
| E1: 60 -> 126 -> 60 over a whole-node satellite, 1.88x at 126 | `cluster/results/e1_17400913` | `cluster/job_e1.slurm`, job 17400913, Open MPI 5.0.1, 2026-10-16 | Backed (Status 2026-10-16). |
| E3: 62 -> 126 over spare cores of two nodes, 1.34x against 60 static; whole-node satellites pending; z-split imbalance at 60 and 126 | `cluster/results/e3_17472144` | `cluster/job_e3.slurm`, job 17472144, code c25ceb2b, 2026-10-17 | Backed (Status 2026-10-17). |
| E3, second job: 62 -> 126 -> 190 over spare cores of four Xeon 8358 nodes, 2.05x against 62 static; the old gate held 190 for about 7,400 exchanges and refused 242 | `cluster/results/e3_17525601` | `cluster/job_e3.slurm`, job 17525601, code 8ec587f6, 2026-10-17 | Backed (Status 2026-10-18). |
| E3, third job: 62 -> 126 -> 190 -> 286 over two whole idle nodes (the spare-core alternative cancelled at each tie), 2.56x against 62 static; 374 held by the drift-aware lower bound | `cluster/results/e3_17600944` | `cluster/job_e3.slurm`, job 17600944, code 171565ec, 2026-10-18 | Backed (Status 2026-10-18). |
| E3, fourth job: 62 -> 126 -> 190 -> 242 (one whole idle node, then spare cores one band per step), 2.22x against 62 static; 286 infeasible at 242 under the lazy and gain gates (needs about 32,350 exchanges, 31,912 left); an offline replay of the real controller reproduces all 51 decision records (the pre-change controller too: the drift change did not engage); a node-local 30-minute event cost 16.6 s | `cluster/results/e3_17626096` | `cluster/job_e3.slurm`, job 17626096, code 29be61d2, 2026-10-19; the replay and its counterfactual engine, since 2026-10-20 `cluster/e3_replay.py` | Backed for the measured values; the counterfactual walls are model estimates (Status 2026-10-19). |
| `cluster/e3_replay.py` reproduces the runs: job 4 at all 342 consults with its code (29be61d2), job 3 at 116 of 120 (the other four holds, numbers in the third digit); the closed loop on job 4's code gives its path and 1,155.0 s (1,156 s measured). On the 2026-10-20 code, jobs 2-4 go 62 -> 126 -> 242 -> 434 in about 924-978 s (2.66-2.76x; 242 and 434 modelled where unmeasured) | `cluster/results/e3_17525601`, `e3_17600944`, `e3_17626096` | `cluster/e3_replay.py`, 2026-10-20 | Backed for the replays; the closed-loop walls of the new rules are model estimates (Status 2026-10-20). |
| E3's single-launch static run shares the start-up transient of auto's first segment (~300 cycles, up to 6% slower) and shows no launch effect on the GPU peer's MUI work (2.56-2.65 ms in both); md drifts 2-3% over 50,000 cycles at 62 | `cluster/results/e3_17525601`, `cluster/results/e3_17600944` (`static/seg00`, `auto/seg00`, `auto/seg01` monitor windows) | jobs 17525601 and 17600944 | Backed (Status 2026-10-18). |
| Regime map in simulation (Plan, "Where malleability pays") | `review-state-2026-09-25/` (outside the repository) for the pre-Gate-B column; `scratchpad/gateB/sim-r3/` for the Gate B column; `scratchpad/gateB-repair/sim-r3/` for the post-repair values under the table | emulator driving the real controller (the Gate B simulator also drives the real manager methods) | Simulation, not a run; a regression harness, not validation. The two harnesses differ in fidelity (the Gate B one adds the cycle gap, drift, control-file lag and safety boundaries). |
| Long physical Couette reference (no reallocation) | `results/couette_long` | `run.sh`, 2026-07-31 | Backed; physics only. |
| Figures and HTML page | `results/figures` (5 SVGs and `report.html`) | `figures.py`, `report_page.py`, repaired in Gate B (runs found from `segments.jsonl`; applied changes counted from segment records and controller proposals from `decisions.jsonl` after the null relaunch, per run; each acceptance criterion with its own verdict; a figure without data is skipped); regenerated 2026-09-26 00:37 | Stale since the Gate B repair: drawn from the round-3 `gateB_*` runs, now archived (`gateB_round3/`), and not regenerated from the repaired runs now in `results/`. `figures.py` (changed 2026-09-26 06:16) sums each record's `consults` field, but holds skipped at a run's end are never written, so its consult counts stay low (P0.3). The recorded acceptance verdicts rest on the deleted 8-seed ensemble and cannot be re-evaluated, which the page states. The pre-Gate-B `figures` directory was archived 2026-09-25. |

## Bounds on the payoff

### Desktop testbed

From `md_dpd_couette/results/autotune_verify_20260805` (2026-08-05,
development workstation, one GPU rank). Milliseconds per exchange; active
service is coupled loop time minus MUI barrier wait.

| MD ranks | coupled median | CPU active | accelerator active |
| ---: | ---: | ---: | ---: |
| 1 | 76.9 | 76.7 | 27.4 |
| 2 | 42.1 | 42.1 | 27.2 |
| 3 | 29.6 | 29.4 | 27.1 |
| 4 | 28.6 (min 27.3) | 24.5 | 28.2 |
| 5 | 27.6 | 20.1 | 27.3 |
| 8 | 41.6 | 12.6 | 41.0 |

The optimum is 4-5 ranks: 5 has the lower median (27.60 against 28.60 ms),
4 the lower minimum (27.28 ms). The accelerator peer's ~27 ms is about
2.7 ms of DPD pair work and the rest host service, of which MUI fetch alone
is 15.3 ms. At 8 ranks the accelerator's cycle inflates to 41 ms because CPU
ranks plus the accelerator host rank oversubscribe the performance cores, a
property of this workstation, not of the coupling. These are harness-path
numbers; the product path's accelerator floor is about 31 ms (P1.7).
All accelerator figures here come from the desktop GPU build with host code
at -O0 (Status 2026-10-13). With an -O3 build the accelerator's cycle at this
width is 12.4-12.5 ms, of which MUI work is 1.0-1.1 ms, and md is the slower
peer up to the desktop's 7-rank ceiling.

Consequences on the desktop:

- At the balance point a rank change cannot take the coupled cycle below the
  accelerator's host-service floor; headroom is zero once converged (host
  -O0 figures, Status 2026-10-13).
- Removing or parallelizing the host service has roughly a 2x ceiling (host
  -O0; an -O3 build alone cuts the accelerator's cycle 2.4x at this width);
  overlapping it with device work hides at most the 2.7 ms of device time
  (Step 4, P2).
- Steady Couette and Poiseuille runs have no load change, so after
  convergence the controller should hold and idle.

### Where malleability pays (simulation)

The emulator runs the real controller with the manager's arguments against
ground-truth cost models: 64-core nodes, start at 63 ranks, 2 h horizon,
5 seeds, medians. Wall time relative to the best static allocation. The
pre-Gate-B column is the review's emulator. The Gate B column is the
round-3 simulator (derived start 62, 1.2%/3.6% cycle gap, mild drift,
control-file lag, P0.5's safety boundaries; light 1 s + 0.02 s/rank, heavy
10 s + 0.1 s/rank transitions), so the two columns are not strictly
comparable.

| Regime | Pre-Gate-B controller | Gate B controller, light / heavy transitions | Static at start (63) | Use-all | Verdict |
| --- | --- | --- | --- | --- | --- |
| Monotone scaling, constant G (a, a2, e1-e4) | +3.3 to +8.9% (a2: 34 boundaries) | +0.53 to +0.63% (a2 +1.53%) / +2.27 to +2.42% (a2 +4.11%); 5-7 boundaries | +100 to +149% | +0.00% | Use-all optimal; the controller can only lose. |
| Same, 10 s + 0.1 s/rank transitions (a, a2) | +5.1%, +26.0% | a +2.35%, a2 +4.11% (heavy column above) | as above | +0.00% | Loss grows with the boundary count. |
| Past rollover (b3, optimum 55) | +0.98% | +0.53% / +1.74% (against static at start -0.00% / +1.20%; every seed explores 62 -> 72-80 and reverts) | +0.73% | +112.4% | Gain comes from the start count. |
| Balance below the first node's share (g) | +0.03% | +0.16% / +1.11% (the null relaunch, the start snap 62 -> 60, safety boundaries; the controller holds) | +0.00% | +0.00% | No gain from reallocation. |
| Rollover inside the ceiling (b1 / b2) | +2.85% / +4.90% | b1 +0.77% / +2.88% (one heavy seed +7.25%); b2 +1.38% / +3.55% (beats use-all light, loses heavy) | +46.3% / +61.2% | +6.79% / +2.79% | b1 a genuine win; b2 loses to use-all (with the Gate B controller only under heavy transitions). |
| Accelerator cost grows with n (c / c2) | +3.04% / +0.18% | c +0.40% / +2.06%; c2 +0.54% / +2.07% | +44.8% / +85.3% | +67.1% / +24.2% | Win, but optimistic: the simulator books g1 as visible active service, and the desktop shows g1 near 0 up to 6 ranks. |
| Decomposition and node penalties (d) | +2.75% | +0.88% / +2.56% (one heavy seed +5.83%: onto a 4th node) | +97.6% | +3.56% | Marginal win (0.8 points). |
| Elastic, job holds only the GPU node (h, as coded) | crashes at first growth | +0.56% / +2.36% (62 -> 126 -> 190, one node per step; no crash in 30 runs) | +102.6% (4.05 h, 4.05 node-h) | n/a | Broken as coded before Gate A (C1); the Gate B code grows one node per step and holds past balance. |
| Elastic, stale-cycle bug fixed (h2) | +3.54%, 6.20 node-h | n/a (h above is the Gate B elastic case); slow satellites: worst seed +34.4% / +36.5% (floor-fit defect) | +102.6%, 4.05 node-h | n/a | 1.96x faster than one node; worse than a correctly sized static 3-node job (+0.00%, 2.00 h, 6.00 node-h) on both counts. |

After the Gate B repair (2026-09-26) the same simulator matrix gives, light
/ heavy transitions against use-all: a +0.66 / +2.45%, e1-e4 +0.54 to
+0.62 / +2.41 to +2.54%, a2 +1.63 / +4.67%; b3 against static at start
+0.19 / +1.17% (each seed still explores 62 -> 72 and reverts); g +0.12 /
+0.91% against static at start, all structural (no start snap); against the
best static run b1 +0.78 / +3.31%, b2 +1.84 / +3.83%, c +0.41 / +2.12%, c2
+0.51 / +2.21%, d +0.84 / +2.80%, h +0.84 / +2.73% (the slow-satellite
worst seed +10.6 / +12.5% instead of +34.4 / +36.5%); median boundaries
4-7. The monotone and h rows are slightly worse than in the table,
because the repair prices boundaries onto more nodes conservatively (P0.2
and P1.1 rows; evidence register).

In the pre-Gate-B controller the 2% pick tolerance is a large share of the
monotone-regime loss: with no per-cycle jitter the controller still ends
+2.7%, and its final count alone costs +2.2%. Gate B removed it (tolerance
0); its heavy-transition loss in the monotone cases is the null relaunch,
safety boundaries, the growth steps and the lazy wait (P0.2 row). Growing 63 -> 127 in the example breaks even after about
2,650-3,090 cycles (1-1.5 min) even at a 30 s transition, so the cost of one
transition barely matters over hours; the number of boundaries and reverts
does; in the Gate B simulator the safety boundaries alone add 1-3
boundaries per 2 h run. Two simulations remain to run: c/c2 with g1 hidden
in the barrier, as the real fix books it, and a start-policy study.

Open evidence items: the cause of the 15% step in
`example_couette/results_mscouple/seg01` (a PL2 -> PL1 power-limit change is
a hypothesis); whether the E0 workload is host-service dominated
(`example_couette` is not: 2.4 of 12.8 ms at host -O0; on Palmetto at -O3 the
package example's MUI work is 12-15% of the GPU peer's cycle at width 1); the simulator's unclosed
fidelity gaps (the review's emulator lacked the 1.2%/3.6% cycle gap, load
drift and heavy transitions, which the Gate B simulator adds; neither books
g1 inside the barrier or models failures, the watchdog or continuation),
so real boundary and revert counts may be higher than the table shows; the cause of the 14% product-path gap
(P1.7; the host -O0 build, Status 2026-10-13).

## Prior art and what it leaves open

Citations and overlap levels are those of the verified review (strong:
pre-empts the element or a core part of it; partial: covers part or a
generic form; weak: context).

| Work | Already covers | Leaves open / overlap |
| --- | --- | --- |
| Ko, Kim, Kim, Thota, Jha, "Efficient Runtime Environment for Coupled Multi-physics Simulations: Dynamic Resource Allocation and Load-Balancing," CCGrid 2010, https://doi.org/10.1109/CCGRID.2010.107 | Hybrid CFD-MD Couette run in 5-25 launch/relaunch stages from checkpoints; re-splits a fixed total as P_CFD = W_CFD/(W_CFD+W_MD)·P_TOT from measured time between exchanges (32/32 -> 12/52, loop 153 -> 107 s, ~13 s per stage); BigJob pilot jobs. Growth through a second pilot job is not confirmed: the 2026-10-14 sweep could not open the full text, and the secondary sources describe re-dividing held resources. | Strong for N1's mechanism, N2's equal-time rule (weak for the cost and horizon terms) and N5. Two-sided, CPU only; no floor, no transition-cost test, no continuity check. |
| Malleable Model Coupling Toolkit (Kim, Larson, Chiu, 2011-2012) | Runtime PE reallocation across coupled components; donor-to-recipient manager; spline prediction of component times. | Strong for generic runtime reallocation. Assumes every component is resizable; deterministic components; no physics acceptance. |
| Kim, Larson, Chiu, "Automatic Performance Prediction for Load-Balancing Coupled Models," CCGrid 2013, https://doi.org/10.1109/CCGrid.2013.72 | Automatically generated predictors for run-time balancing of coupled models. | Partial; weakens "online model, no offline probes". |
| Wang, Dorier, Subedi, Davis, Parashar, "Adaptive elasticity policies for staging-based in situ visualization," FGCS 142:75-89, 2023, https://doi.org/10.1016/j.future.2022.12.010 | One-sided resizing of a staging component; online least-squares fit y = a·x^b after two rescalings, stepping by 1 before; rescale only if O < N x W; fixed-total variant max(Tc',Tp')+O < max(Tc,Tp). | Strong for N2's gate and online fit. O is set manually (adaptive O named as future work); point estimate, no LCB, no revert, no floor; one-way CPU consumer. |
| DMRv2 / DMR@Jobs: Sandås, Iserte, Houzeaux, Peña, "Dynamic Resource Management in Production HPC Clusters," arXiv:2606.13266 (v1 and v3; v2 of July 2026 was titled "Seamless Execution of Malleable Applications in Controlled and Production HPC Environments"), 2026, https://arxiv.org/abs/2606.13266 | `elastic.py`'s design in production on Leonardo and MareNostrum 5 under vanilla Slurm: expander jobs sized to the parent's remaining wallclock, application runs while the request is pending, SSH bootstrap (PRRTE), spawn or checkpoint/restart, cancel-to-shrink. Alya started at 5 nodes and settled at 11-14; a GPU code (MPDATA) ran over 2-16 nodes. | Strong for N5. Adopt its pending-request semantics (P0.1c) or reuse it. Growth is driven by an efficiency or round-robin policy, not by detecting idle nodes; its queue- and idle-aware policy needs the customized Slurm4DMR; applications call the DMR API (sweep of 2026-10-14). |
| DMR/DMRlib; malleable GROMACS (Sandås et al., arXiv 2605.14655, 2026, https://arxiv.org/abs/2605.14655); LAMMPS resizing (Sudarsan, Ribbens, Farkas, ICCS 2009, https://doi.org/10.1007/978-3-642-01970-8_18, ReSHAPE with minor LAMMPS extensions) | Changing MD process count at runtime with the code's native checkpoint/restart. Malleable GROMACS grew from 1 to 12 nodes when communication efficiency exceeded 95% (11 stop-restart reconfigurations, 8% overhead; makespan 2236 s against 2652 s static at 12 nodes), but under the customized Slurm4DMR on a reserved 32-node MareNostrum 5 pool, not through DMR@Jobs (corrected 2026-10-14). | Two coupled peers with a jointly consistent state; MUI epoch and cycle origin. |
| POP-ECT: Baker et al., "Evaluating statistical consistency in the ocean model component of CESM (pyCECT v2.0)," GMD 9:2391-2406, 2016, https://gmd.copernicus.org/articles/9/2391/2016/ | Per-grid-point Z-score against an ensemble (tolZ = 3.0), passing rate and RMSZ, across 48-384 core layouts; `acceptance.py`'s outlier count and z_rms are this statistic. | Strong for N3's statistic. Offline and whole-run. |
| ECT family: Baker et al., GMD 8:2829, 2015, https://gmd.copernicus.org/articles/8/2829/2015/; Milroy et al., GMD 11:697, 2018, https://gmd.copernicus.org/articles/11/697/2018/; Price-Broncucia et al., GMD 18:2349, 2025, https://gmd.copernicus.org/articles/18/2349/2025/; Keller et al., GMD 18:10221, 2025, https://gmd.copernicus.org/articles/18/10221/2025/ | Statistical acceptance of non-bitwise runs; short windows suffice; PCA decorrelation; failure rules over several runs (Keller: 20 members resolve ~0.35 SD at ~9% combined false-positive rate). | Partial. Method for the P1.5 fixes. |
| Kalavri et al., "Three steps is all you need," OSDI 2018 (DS2), https://www.usenix.org/conference/osdi18/presentation/kalavri | Useful time excluding input/output waits (= active service); one-shot inversion to optimal per-operator parallelism, "at most three steps"; savepoint-halt-redeploy rescaling; warm-up suppression after a change. | Strong-partial for N2 by one reader. **Single-source, pending a second reader.** |
| Qiao et al., Pollux, OSDI 2021, https://www.usenix.org/conference/osdi21/presentation/qiao | Online per-job throughput model with priors; checkpoint-restart re-allocation (15-120 s) penalized through an estimated delay. | Partial for N2 by one reader. **Single-source, pending a second reader.** |
| Jin et al., SC13, https://doi.org/10.1145/2503210.2503301 | Minimizes analysis resources M subject to T_sim(N)+T_send = T_intransit(M)+T_recv, online at every step; free actuation. | Partial (N1, N2). |
| DYFLOW (Singhal et al., ICPP Workshops 2021), https://doi.org/10.1145/3458744.3474037 | ADDCPU/RMCPU by stop/restart, dependent tasks restarted; an in situ analysis grew 20 -> 40 -> 60 processes at 36-107 s per reconfiguration. | Partial; strong for the generic mechanism. User-written XML thresholds; only analysis tasks resized. |
| Sudarsan & Ribbens, ReSHAPE, ICPP 2007, https://arxiv.org/abs/cs/0703137 | Expands while the last expansion helped, shrinks back when it did not; profiles per-size iteration and redistribution times online. | Partial; pre-empts revert-on-failed-transition and online reconfiguration cost. |
| Almaaitah, Singh, Özden, Carretero, J. Supercomput. 80, 2024, https://doi.org/10.1007/s11227-023-05882-0 | Scalability model, overhead model, remaining-time feasibility test. | Partial (N2). |
| Iserte et al., ParEfficiency, Euro-Par 2024 Workshops, https://doi.org/10.1007/978-3-031-90200-0_24; FGCS 178:108305, 2026 (arXiv:2604.26576, https://arxiv.org/abs/2604.26576) | Efficiency thresholds plus an inhibitor driven by a measured table of reconfiguration times. | Partial (N2); hard-coded constants like mscouple's 3x and 2%. Baseline for E2. |
| Klocke et al., "Computing the Full Earth System at 1km Resolution," SC '25, https://doi.org/10.1145/3712285.3771789; Bishnoi et al., ICON on modular supercomputing, GMD 17:261-273, 2024, https://doi.org/10.5194/gmd-17-261-2024 | Static CPU-against-GPU sizing of coupled components; SC '25 observes that over-resourcing the CPU ocean slows the GPU atmosphere through a shared GH200 power budget. | Partial (N1). Static; pre-empts "first to observe allocation-dependent fixed-peer cost" in general, not the MUI-service mechanism. |
| BSC DLB trio: Houzeaux et al., "Dynamic load balance applied to particle transport in fluids," IJCFD 30(6):408-418, 2016, https://doi.org/10.1080/10618562.2016.1227070 (partial-weak: DLB thread lending in fluid-particle coupling); Houzeaux et al., "Parallel Multiphysics Coupling: Algorithmic and Computational Performances," IJCFD 34(7-8):486-507, 2020, https://doi.org/10.1080/10618562.2020.1783440 (partial: node overloading plus a DLB barrier); Houzeaux et al., PASC '24, https://doi.org/10.1145/3659914.3659930 | "How to distribute the cores among the coupled codes," answered by oversubscription plus a non-spinning DLB barrier (~2x); CPU, within a node. | Partial. Rival answer and required baseline. |
| Houzeaux et al., "Dynamic resource allocation for efficient parallel CFD simulations," Computers & Fluids 245:105577, 2022, https://doi.org/10.1016/j.compfluid.2022.105577 | Elastic Alya by checkpoint/restart, decided automatically from communication efficiency: one run started on one node (15 cores) and grew to 116 cores in three steps, COMPSs obtaining the nodes through Slurm's job-expansion feature. | Partial (N4, N5). That Slurm feature (`--dependency=expand`, Slurm 2.3) was removed in 21.08, so stock Slurm now grows a job only through separate jobs, as DMR@Jobs and `elastic.py` do. |
| LUCIA (Maisonnave & Caubel 2014, https://cerfacs.fr/wp-content/uploads/2018/10/GLOBC_TR_Maisonnave_lucia_arnaud_2014.pdf; Maisonnave et al. 2020, https://cnrs.hal.science/hal-04738464); MUSCLE3, ICCS 2020, https://doi.org/10.1007/978-3-030-50433-5_33 | Compute/wait decomposition per coupling event (active service = cycle - barrier), offline. | Partial (N2's metric). |
| Acosta, Palomas, Tourigny, "Balancing EC-Earth3 ... by Minimizing the Coupling Cost," Earth and Space Science 10, 2023, https://doi.org/10.1029/2023EA002912 | Allocation metrics that include coupling cost and waiting. | Partial; relevant to any "allocation-dependent coupling cost" wording. |
| Totounferoush et al. (IPDPSW 2019; J. Comput. Sci. 2021) | Regression model of each solver's time vs cores and an optimization for the core split, offline. | The offline mode of `autotune.py`. Nothing left to claim. |
| EC-Earth automatic load balancing (GMD 2025) | Offline core split for coupled Earth-system models. | Same as above. |
| Zhu, Chang, Xu, Ge, "A dynamic load balancing algorithm for CFD-DEM simulation with CPU-GPU heterogeneous computing," Powder Technol. 428:118782, 2023, https://doi.org/10.1016/j.powtec.2023.118782 | Per title and abstract (full text unread): dynamic load balancing in a CPU-CFD/GPU-DEM code up to ~300 M particles. | None for rank reallocation; falsifies "no load balancing study of a CPU/GPU coupled particle simulation". |
| MaMiCo: Das Sharma et al., ICCS 2025, https://doi.org/10.1007/978-3-031-97632-2_17; SSRN 5869934 (Dec 2025), published as "Static load balanced molecular-continuum flow simulation ...," J. Comput. Sci. 100:102943, 2026, https://doi.org/10.1016/j.jocs.2026.102943 | Balancing inside MD, continuum solver on one rank; heterogeneity is AMD versus ARM nodes. The journal abstract describes static balancing and an analytical runtime model; the SSRN preprint reports initial efforts towards checkpoint-based dynamic load balancing (text unread; no speedup figure until read). | None (ICCS), partial (SSRN/JoCS). The review found GPU support not listed as future work; to be re-checked against the ICCS 2025 paper: an earlier reading (2026-09-18) recorded GPU support as future work. |
| Jafari, Wittmer, Neumann, HPC Asia 2022, https://doi.org/10.1145/3492805.3492812 | MaMiCo adds or removes MD instances at run time to hold statistical error. | Partial; error-triggered, no GPU. |
| Rocco et al., IEEE QCE 2025, https://arxiv.org/abs/2508.04217; Cipollini et al., "Three ways to share a QPU," FGCS 185, art. 108699, 2026, arXiv:2604.14955, https://arxiv.org/abs/2604.14955 | DMR shrinks the classical MPI side while a fixed QPU works. | Partial; alternating phases, not concurrent coupled peers. |
| Colza, IPDPS 2022, https://doi.org/10.1109/IPDPS53621.2022.00059, and JPDC 177:106-116, 2023, https://doi.org/10.1016/j.jpdc.2023.02.014; Ju et al., EuroMPI 2024, https://doi.org/10.1007/978-3-031-73370-3_7 | Elastic resizing of an analysis side against a simulation that keeps its resources (Ju through MPI Sessions). | Partial (Ju partial-weak; trigger policy unverified). |
| Marincic, Vishwanath, Hoffmann, SeeSAw, IPDPS 2020, https://doi.org/10.1109/IPDPS47924.2020.00086 | Online balancing of LAMMPS against its analysis, with power as the actuator. | Partial. |
| Lin, Wierman, Andrew, Thereska, "Dynamic right-sizing," IEEE/ACM ToN 2013, https://doi.org/10.1109/TNET.2012.2226216 | Switching-cost theory; lazy capacity provisioning (3-competitive). | Theory frame; the rule to adopt in place of the constant 3 (P1.4). |
| PDPA (Corbalán et al., TPDS 2005), https://doi.org/10.1109/TPDS.2005.85; El Maghraoui et al., CCPE 2008, https://doi.org/10.1002/cpe.1362; Gajjar & Vaidya, "Elastic execution of checkpointed MPI applications," arXiv:2005.07543, 2020, https://arxiv.org/abs/2005.07543; Raveendran et al., IPDPSW 2011, https://doi.org/10.1109/ipdps.2011.240 | Allocation without human intervention; middleware-triggered malleability; checkpoint-based rank change agnostic to user code; restart at a new instance count when iteration time leaves a band. | Partial (N4); target-efficiency rules to credit. |
| Rescale, US 11018950B2 (priority 2016-08-11), https://patents.google.com/patent/US11018950B2/en | Decides during a run when a resource change is warranted, restarts from saved state on a newly provisioned cluster against time or cost goals; single application, no GPU. | Partial (N4). **Single-source, pending a second reader.** |
| Murugavel (Sundari), Vadhiyar, Nanjundiah, "Adaptive Executions of Multi-Physics Coupled Applications on Batch Grids" (Morco), J. Grid Computing 9(4):455-478, 2011, https://doi.org/10.1007/s10723-011-9197-9; Takemiya et al., SC 2006, https://doi.org/10.1109/SC.2006.59 | Morco submits the coupled CCSM to several batch queues, then checkpoints and remaps its components onto allocations as they start (one real expansion onto two queues at once); a coupled MD/QM run across 6 grid sites. | Partial (N5): the closest coupled MPMD precedent for growing onto newly started allocations; its benefit came mostly from longer availability, not more processors. |
| Xu et al., EnergyUCB, WWW '26, arXiv:2410.11855, https://arxiv.org/abs/2410.11855 | Online, probe-free controller that accounts for switching cost. | Partial; weakens "no probes, cost-aware". |
| Qilin, MICRO-42 2009, https://doi.org/10.1145/1669112.1669121; LAMMPS GPU package `split -1` (Brown et al., CPC 2011, https://doi.org/10.1016/j.cpc.2010.12.021) | Online CPU/GPU balance point inside one code; `split -1` recomputes it every 25 steps. | Partial. |
| Extra-P, SC13, https://doi.org/10.1145/2503210.2503277 | Model family that contains a/n+b. | Context: the model form is not a contribution. |
| Merz & Shirts, PLOS ONE 2018, https://journals.plos.org/plosone/article?id=10.1371%2Fjournal.pone.0202764 | Ensemble-free physical validity checks with LAMMPS support. | Partial; basis for the ensemble-free guard (P1.5). |
| Counter-based RNG: Salmon et al., SC11, https://doi.org/10.1145/2063384.2063405; Phillips et al., JCP 2011, https://doi.org/10.1016/j.jcp.2011.05.021; Afshar et al., CPC 2013, https://doi.org/10.1016/j.cpc.2012.12.003 | Decomposition-independent random streams. | Premise: decomposition-dependent noise is an implementation choice. |
| Method references: Mahajan et al., PASC '19, https://doi.org/10.1145/3324989.3325724; Chodera, JCTC 12:1799-1805, 2016, https://doi.org/10.1021/acs.jctc.5b00784 | Multivariate tests with power analysis; effective sample size for a block test (not verified by a reviewer). | Tools for P1.5, not overlaps. |
| Flex-MPI (Parallel Computing 2015) | Performance-aware runtime reconfiguration, monitoring, prediction, redistribution for SPMD codes. | Coupled peers; accelerator-side cost. |
| OASIS3-MCT `LAG` | Lagged explicit exchange as a configuration option. | Measured here (Step 4): no cycle-time gain, not pursued. |
| MUI (J. Comput. Phys. 2015) | Asynchronous non-blocking send, blocking receive, smart sending. | The blocking barrier and fetch schedule are this repository's choice. |
| LAMMPS `fix balance`; `read_restart` with a different processor count | Intra-solver balancing; single-solver restart building block. | Neither changes peer rank counts or restarts two coupled peers. |
| Huber et al., "Dynamic Resource Management in HPC Systems Using Dynamic Processes with PSets" (DynRM), IEEE HiPC 2025, https://doi.org/10.1109/HiPC66333.2025.00036 | Jobs scale out into free nodes, sized by an online least-squares fit of t = ts + tp/P, the a/n + b form of `controller.py`, and a steepest-ascent optimizer. | Partial (N2, N5): inside a static 100-node OAR allocation managed by the authors' own resource manager. |
| IBM Spectrum LSF autoresizable jobs (`bsub -n min,max -ar`), LSF documentation | The one stock production scheduler found that grows a running job automatically into slots as they free up; the application must use the new hosts when notified. | Context for N5 (not Slurm). |
| Background: Tarraf et al., "Malleability in Modern HPC Systems," IEEE TPDS 35(9), 2024, https://doi.org/10.1109/TPDS.2024.3406764; Aliaga et al., "A Survey on Malleability Solutions for High-Performance Distributed Computing," Applied Sciences 12(10):5231, 2022, https://doi.org/10.3390/app12105231 | Malleability surveys: starting small and expanding into free resources is long published (ReSHAPE 2007, Flex-MPI, Elastic MPI and Chadha's Slurm, DMR, Charm++ on Torque/Maui), nearly always with a modified resource manager and application API changes; production schedulers do not exploit it. | Background citation. |

This table is a working boundary, not a review. A submission needs a full
review. Missing search angles and open items:

- **Elastic scaling outside HPC:** stream-processing autoscalers (DS2,
  Dhalion, the Flink autoscaler), elastic deep-learning schedulers (the
  Pollux line) and cloud autoscaling with switching costs. Two N2 overlaps
  turned up there within a few queries.
- **Patents:** none of the review's roughly 200 queries covered them. The
  Rescale family has further titles, "Dynamic optimization of simulation
  resources" (US 10187265, 10193762, 10333795), seen by title only.
- **Forward citations** of Wang 2023, DYFLOW and Kim 2013. Wang names
  adaptive overhead estimation as future work; a follow-up would remove N2's
  remaining residue.
- **Search depth:** four of the five literature verifiers worked without web
  search. Every "first" or "no source" statement stays qualified.
- **Single-source works:** DS2, Pollux and the Rescale patent need a second
  reader.
- **Unread details:** MaMiCo SSRN 5869934 full text (the dynamic prototype,
  whether rank counts change, the speedup figure) and the ICCS 2025 future
  work section; Zhu 2023's method; Raveendran's Grid 2011 cost modelling;
  Milroy ICCS 2016's ensemble sizes; Ju 2024's trigger policy.

## Novelty position, element by element

No element is novel as an idea. What remains is the N1 system in a narrow
form and, once fixed, the N3 in-run guard. N2 is defensible only as a
combination whose effect an ablation measures.

**N1. One-sided malleability of the CPU peer against a fixed accelerator
peer.**
- Closest prior art: Ko 2010 (strong: same flow problem, two-sided, CPU);
  MMCT (strong, generic); Wang 2023, DYFLOW, Colza, Jin SC13 and Ju 2024
  (one-sided resizing of an in situ consumer, CPU); Rocco 2025 / Cipollini
  2026 (alternating phases); SC '25 ICON and ICON MSA (static CPU/GPU);
  PASC '24 DLB (oversubscription); MaMiCo and Jafari 2022 (inside MD).
- What remains: online, process-level (MPI rank) malleability of only the
  CPU peer of a concurrent, two-way, per-cycle coupled particle simulation
  against a fixed accelerator peer, by coordinated checkpoint/relaunch of
  both stateful, stochastic peers. Host-service dominance is a motivating
  regime, not part of the claim.
- Claim: "One-sided malleability for heterogeneous concurrent coupling":
  the system and its evaluation, "to our knowledge". Cite Ko 2010 and MMCT,
  Wang, Colza, DYFLOW and SeeSAw, SC '25 ICON and ICON MSA as precedents;
  compare against PASC '24.

**N2. Decision rule** (a/n+b CPU model; balance point n* = A/(G-b); change
only if LCB x horizon > 3 x transition cost; online floor; null relaunch
before the first change; revert-and-ban; topology ceiling).
- Closest prior art: Wang 2023 (strong: online fit, overhead gate); Ko 2010
  (n* = A/(G-b) is its equal-time rule with a serial floor and one fixed
  peer); DS2 (single-source: wait-excluded rate, one-shot inversion; the
  b = 0 first pick is DS2's inversion against the accelerator's rate);
  Pollux (single-source); ReSHAPE (revert on failed expansion); ParEfficiency
  and Pollux (reconfiguration cost measured or penalized); Kim 2013;
  Almaaitah 2024; Jin SC13; LUCIA and MUSCLE3 (metric); Lin et al. (switching
  cost); Extra-P (model form).
- Self-inflicted weaknesses (before Gate B): g1 = 0 is hard-wired although
  the plan claimed allocation-dependent coupling cost; 3x, 2% and 2 windows
  are hand-set; the SLURM ceiling is a slot count. As coded the rule was
  Ko's balance point plus Wang's gate, with DS2's first step. Gate B fits g1
  from boundary pairs (linear; recv_ms is still not active service, P1.2),
  derives the thresholds from one false-decision rate, and replaces the 3x
  with lazy capacity provisioning; the ceiling is still a slot count. The
  repair of 2026-09-26 fixed the floor fit's identification and added an
  imbalance-dependent cycle gap; the missed simulator targets keep P0.2
  open. Since 2026-10-29 growth stops at the first candidate at or above
  the balance point (owner), so the rule's growth target is again Ko's
  equal-time count; what it adds over Ko is when and whether to move (the
  expected-gain and lower-bound gates, persistence, verification, the trust
  region), not where growth ends.
- Structural caution about g1: the observed growth of the accelerator
  peer's MUI work with n (+0.064 to +0.082 ms/rank at n = 2-6 on the host -O0
  desktop build; 0.008-0.012 ms/rank on Palmetto at -O3) comes from
  every MD rank committing to and receiving from the GPU rank. In mean mode
  a rank-0-only exchange makes it O(1), so a reviewer can answer "fix the
  coupling, do not model it". g1 is defensible only where the cost is
  inherent, for example atom mode with many interface ranks.
- What remains, specific to mscouple: the same-count null relaunch as the
  first transition-cost measurement; fitting the floor against a fixed
  accelerator peer. Region bans, grid-aware candidates and an
  uncertainty-aware gate are implemented in Gate B (P0.2, P0.6b) and
  verified on the desktop and in simulation, but P0.2 is not done (its
  simulator targets are missed) and no ablation exists yet.
- Claim: "A self-calibrating, uncertainty-aware transition gate for a
  malleable CPU peer against a fixed accelerator peer", only after P0.2 and
  P1.4, with an ablation against a Wang-style point-estimate gate, a Ko/MMCT
  equal-time rule, a DS2-style one-shot inversion and a ParEfficiency
  threshold policy that shows what the floor fit and the LCB add over DS2.
  Derived constants are adopted from Lin et al., PDPA and ParEfficiency and
  credited to them. Keep the coupling-cost wording only if a fitted g1
  changes a decision (P1.2).

**N3. Statistical-continuity acceptance test.**
- Closest prior art: POP-ECT (strong for the statistic, offline, whole run);
  the ECT family; Merz & Shirts (ensemble-free); counter-based RNGs (premise).
- Repository problems: the driver and `run.sh` replay the same seeds in
  every segment (`fix_gle.rst` lines 111-114 and `fix_ffl.rst` warn that
  reusing a seed on restart "might lead to stochastic synchronization"); the
  only negative control is a steady wall-velocity change, not a transition
  defect; the reference ensemble is deleted; the manager does not run it.
- What remains: none of the malleability papers checked (arXiv 2605.14655,
  2606.13266, 2604.26576) reports a physical or statistical check after a
  resize; no source uses an ECT-style test online, once per reconfiguration
  inside one run, with rollback and a ban, for coupled stochastic peers.
- Claim: "Ensemble-consistency testing as an in-run transition guard for
  malleable coupled stochastic simulations", credible only after P1.5
  (decorrelation, multiple-testing control, a power analysis with 20 or more
  members, an ensemble-free product variant, seed replay fixed). The
  strongest research element once narrowed.

**N4. Zero-configuration automation.**
- Closest prior art: Gajjar & Vaidya 2020, El Maghraoui 2008, PDPA 2005,
  Raveendran 2011, Houzeaux C&F 2022, Kim 2013, EnergyUCB, and the Rescale
  patent (single-source).
- What remains: replay of unmodified LAMMPS scripts for two coupled peers
  from a shared cycle origin, with no API integration, in contrast with DMR's
  API, DYFLOW's XML policies and Wang's hand-set overhead.
- Claim: engineering and usability, not research. Write "no tuning
  parameters" only after P1.4.

**N5. Growth into idle nodes through satellite jobs.**
- Closest prior art: DMRv2 / DMR@Jobs (strong, in production, expander
  jobs under vanilla Slurm); Houzeaux C&F 2022 (one node to 116 cores,
  through Slurm job expansion, removed in 21.08); Morco (Sundari 2011,
  coupled CCSM onto newly started allocations); Ko 2010 (pilot jobs; growth
  unconfirmed); Takemiya 2006; malleable GROMACS (customized Slurm4DMR);
  DynRM (HiPC 2025, own resource manager); LSF autoresizable jobs.
- Not found by the web sweep of 2026-10-14 (five angles, each checked by a
  skeptic against the sources): growth of only the CPU peer of a coupled
  CPU/GPU pair, unmodified input scripts, or growth gated on detecting idle
  nodes on a stock scheduler (DMR's queue-aware policy needs Slurm4DMR).
- Claim: engineering; cite DMRv2, Houzeaux 2022 and Morco by name; adopt
  DMR's pending-request semantics or reuse DMR@Jobs.

**Do not claim:**

- novelty of runtime reallocation between coupled codes;
- novelty of the balance rule, the overhead gate, the compute/wait metric,
  online measurement of reconfiguration cost, or the a/n+b form;
- few-step convergence as a property of the rule (DS2 publishes "at most
  three steps");
- derived constants as a contribution; they are adopted from Lin et al.,
  PDPA and ParEfficiency;
- "first on GPU", or an unqualified "first";
- "no tuning parameters" before P1.4;
- "allocation-dependent coupling cost" before P1.2;
- "converges in one or two boundaries" outside the desktop;
- gains from the start count as gains from reallocation.

## Research question

In a concurrently coupled CPU/GPU particle simulation, the accelerator
peer's rank count is fixed by the device count. When, and by how much, does
online malleability of the CPU peer's MPI rank count reduce time to
solution, and at what node-hour cost, compared with the best static
allocation, a static run at the start count, and simply using every
allocated rank?

The malleability is performed by coordinated checkpoint/relaunch of both
stochastic peers. It is gated by a transition rule calibrated from the run's
own telemetry and guarded by an in-run ensemble-consistency test.

The question covers MD-bound, accelerator-bound and strong-scaling-rollover
regimes, including the regime where the accelerator's cycle is dominated by
host-side coupling service (seen so far only on the host -O0 desktop build;
an owner decision is open, Status 2026-10-13). It covers static reservations and growth into
idle nodes, with no offline probes and no user-set parameters.

This is the review's revised question with one adaptation to the
2026-09-25 objective decision: node-hours are reported, not optimized. It
asks when the method pays rather than whether it converges in two
boundaries; it adds the use-all and static-at-start baselines; host-service
dominance is a regime to demonstrate; it drops "allocation-dependent
coupling service and host topology" unless P1.2 and P1.6 land, and keeps the
equilibration switch only if P1.8 lands.

## Plan

### Execution order

Fixes are staged by the experiment they unblock. Gate A takes days and
unblocks the calibration sweep (E0) and the mechanism smoke test (E1). Gate
B is calibrated on E0's measured noise, b and G(n) and unblocks the
closed-loop comparison (E2); setting its thresholds before E0 would tune
them on desktop noise. Gate C unblocks elastic growth (E3). Every change
respects the product constraints: where a change adds a constant, it is
derived from measured noise or site data at a declared false-decision rate,
or it is a documented internal safety bound. Developer options follow
`TEST_OPTIONS` (`launch.py:32`) and are not user parameters. Gate A was
verified on the desktop on 2026-09-25 and Gate B on 2026-09-26; each Gate A
and Gate B row's Verification cell states what is done and what stays open.
Gate B was implemented before E0, so its declared rates and bounds are
still to be checked against E0's measured noise, autocorrelation and
between-segment variance; that check is part of E0.

| ID | Change | File:function | Covers | Gate | Verification |
| --- | --- | --- | --- | --- | --- |
| P0.8 | Developer option (e.g. `--no-grow`) that leaves the pool unset; the fixed-schedule branch acquires slots before a boundary whose count exceeds the held slots. Cluster runs pass it until Gate C is verified; afterwards growth follows the wall-time rule (P1.1) and the option stays for static baselines. | `launch.py` (`TEST_OPTIONS`); `manager.py:Manager._run` (fixed branch), `Manager.secure_slots` | review row 2 (critic-found) | A | **Done on the desktop, verified 2026-09-25, and in a real SLURM job on Palmetto 2, 2026-10-12.** Fake-SLURM test: the option leaves the pool untouched; a fixed-schedule growth acquires a satellite. A schedule of several boundaries (E1's 63 -> 126 -> 63 shape) passes a stop that falls inside a resumed segment's first chunk: the driver reads the control file before each chunk (repaired 2026-09-25; manager-loop test and `results/gateA_two_boundary_gpu` on the desktop), and the manager refuses boundaries that do not increase. Recorded: `--no-grow` is a `TEST_FLAGS` switch in `launch.py`, absent from `usage()` and `--help`; `Manager(grow=False)` leaves the pool unset inside SLURM and logs 'growth off (--no-grow)'; `plan_fixed_count` and `fixed_growth` acquire while the segment before the boundary runs, lower the count to the slots held on a short grant and never launch a batch allocation above what it holds (`test_no_grow_leaves_the_pool_unset_inside_slurm`, `test_fixed_schedule_acquires_slots_while_the_segment_runs`, `test_short_grant_lowers_the_scheduled_count_to_the_slots_held`); the E0 recipe (`--no-grow --boundaries 100000 -np 3`, CPU) ran one 3-rank segment with no decisions and 20 exchanges, and a `--no-grow` fixed schedule on the GPU matched `results/gateA_fixed_gpu` (both session scratch); `results/gateA_two_boundary_gpu` (10 + 10 + 40 exchanges). Palmetto 2 (Status 2026-10-12): every check run logged 'growth off (--no-grow)' inside SLURM, while the dry run without it found an active pool (64 slots held, 2328 reachable). The fixed schedule ran 16 -> 8 -> 45 on 64 slots, where the manager moved 46 to the grid candidate 45, and 4 -> 2 -> 10 on 16 slots, with stops agreed at cycles 10 and 30. Open: a fixed-schedule growth on the cluster (E1); the satellite fixes it needed (no `--exclusive`, Slurm polled at most once a minute) are in `elastic.py` since 2026-10-13, tested against the fake SLURM only; outside a batch system a developer `--ranks-at` count above the derived ceiling is launched as asked, with a log line. |
| P0.9 | Slot-detection dry run printing `allocation.detect()`, `pool.active`, `idle_nodes()` and the held slots (the SLURM fallback `SLURM_JOB_CPUS_PER_NODE` counts logical CPUs). | `allocation.py:detect`; `elastic.py:SlurmPool` | critic-found | A | **Done for one node on Palmetto 2, 2026-10-12.** Printed values match `scontrol show job -d` on the target partition. Desktop, verified 2026-09-25: `python -m mscouple.allocation [--fixed-ranks N] [--no-grow]` prints JSON with what `detect()` found, the scheduler variables it read, hostname, logical CPUs and SMT-core count, whether the pool would be active and why not, and when active the idle nodes and held and reachable slots, plus the derived ceiling, start, held ceiling and reachable ceiling; `allocation.derive` is the Manager's own formula, and `DryRunTests` match the report to the Manager with and without a pool; on the desktop: node topology, 8 slots, ceiling 7, start 7, 'not inside a SLURM job'. Gate B added `--np auto` or `--np M` (an explicit `-np N` start shown as the Manager applies it), `node_slots`, `manager_core` and `job_end` to the report. Integration round 3: on the desktop 8 slots, ceiling 7, start 7 (auto), 3 (`--np 3`), and 12 with ceiling 12 (`--np 12`), reserve 0 (CPU 31); on a fake SLURM with 2 x 64 slots and `--np 40`, ceiling 127, start 40, reserve 1. Palmetto 2, partition work1 (Status 2026-10-12): the source was slurm. On a whole node, 64 slots on 1 node equalled `SLURM_TASKS_PER_NODE` and scontrol (NumTasks 64, NumNodes 1, 64 CPU_IDs on 64 cores): ceiling and start 62, manager core 63. On 16 cores of a 56-core node, 16 slots, 16 CPU_IDs and 16 allowed cores: ceiling and start 14, manager core 30 (the last allowed). Without `--no-grow` the pool was active, with 64 and 16 slots held and 2328 and 2208 reachable. Open: a multi-node allocation; without `scontrol` the pool reason reads 'SLURM_JOB_NODELIST does not match the per-node task counts', misleading only on a machine without `scontrol`. |
| P0.1a | Re-read statuses after the consult and after `secure_slots`; `stop_at` = fresh max cycle + 2 windows + a margin from the measured consult latency; refuse a `stop_at` at or below any reported cycle; skip empty statuses; read windows before statuses. | `manager.py:Manager._run` | C1 (minimum), M13 | A | **Done, verified 2026-09-25.** Manager-loop test with a fake pool that sleeps longer than 2 windows; M13 poll-gap test; simulator scenario h with the real code: no crash. Simulator: `mssim.py` takes `use_plan_stop` (statuses re-read after the consult and acquisition, then `manager.plan_stop`); scenario h3 (h with it): 0 of 5 seeds crash, median 6 boundaries, 2.07 h and 6.20 node-h, the same as the h2 patch under the same controller (`review-state-2026-09-25/scratch/sim/results_h3_plan_stop.json`). Recorded: `fresh_stop` re-reads the statuses after the consult and after `secure_slots`, and `plan_stop` places the stop at fresh cycle + 2 windows + ceil(latency / cycle) + 1, refusing a stop at or below the latest peer cycle + 1 window or past the current run; the loop reads windows before statuses and skips an iteration with no status (M13). Tests: a slow consult of 10 windows, a slow satellite acquisition of 15 windows, a status gap, an exhaustive no-read-past-stop sweep; the backup manager fails the first two as the review predicted (overshoot abort; `min()` of an empty list). Retained `results/gateA_auto_gpu`: stop 102 = fresh cycle 60 + 2 x 20 + margin 2. The verifier re-ran h3 against the final `manager.plan_stop`: 5 seeds, 0 crashes, final counts 142-146. Deferred: after a long acquisition the margin counts its latency a second time, so the boundary lands later than needed (P0.1c). |
| P0.6a | Re-issue the user's `processors` command before `read_restart` on replay. Until P0.6b, choose grid-good fixed-schedule counts by hand (32 not 31, 126 not 127). | `driver.py:Driver.dispatch` (`BOX_DEFINING`) | M8 (part) | A | **Done, verified 2026-09-25 on the desktop (runs in session scratch, not retained).** Desktop replay shows `processors` restored. Recorded: `processors` left `BOX_DEFINING`, is deferred to the first system creator and issued before `read_restart` on replay, fitted to the count by `fit_processors` on rank 0 and broadcast. `processors 2 * *` under `-np 4`, 4 -> 3 -> 6 ranks: issued unchanged at 4 (2x1x2) and 6 (after `read_restart`, 'different 3d processor grid', 2x1x3), fitted to `processors * * *` at 3 (1x1x3); under `-np auto`, 7 -> 3: fitted at both (1x1x7, 1x1x3), with LAMMPS's 'Restart file used different # of processors' warning (`integration-r3/procs/run_np4`, `run_auto`); `ProcessorsTests` (7). Open: the fitting goes beyond re-issuing: on every launch, seg00 included, it rewrites a command the count cannot form (pinned factors become `*`, infeasible `grid twolevel`/`custom`/`numa` keywords are dropped) and says so only in `<peer>.driver.log`, not in `manager.log` (Gate B: the driver reports every substitution in its status, the manager copies it into `manager.log` each segment, and P0.6b's candidates honour pinned factors where a compatible count exists); retain a replay run. |
| P0.7 | Full transition cost: timestamp process exit from a waiting thread; per-phase driver timestamps (interpreter start, imports, stop seen, `write_restart`, LAMMPS open, `read_restart`, first exchange); keep the maximum per (node count, launch path); label "measured". As implemented: a pick the held slots place is charged the largest cost of the current segment's (node count, launch path), a pick above them (`--held-ranks`, hidden) the largest of all paths, recorded as `cost_key`; the first chunk's compute is taken from the peer with the smaller first-window cycle time, so the start skew between the peers stays in the cost; a passed `--transition-cost-s` ranks above the harness's segment estimate (contract D). Contract B deviates from its wording in three documented ways, recorded per event: `first_chunk_compute_s` uses the first window of the peer with the smaller cycle time (`first_chunk_peer`), not always the CPU peer's; a segment that writes no window uses its first run's LAMMPS loop time (`first_chunk_basis` "loop-time" instead of "window"); and the cycles subtracted are capped at the resumed first chunk (`first_chunk_cycles`). The choice is conservative, since the start skew stays in the cost: in `gateA_auto_gpu` the CPU peer's window would give 0.706 s instead of 0.749 s. | `manager.py`; `driver.py`; `controller.py:measured_transition_cost` | m2, D6 | A | **Done on the desktop, verified 2026-09-25.** Recorded costs match the retained checkpoint-to-checkpoint times (0.50, 0.64, 0.63-0.90 s). Recorded: the driver stamps `T_START` before its other imports, `t_imports`, `t_lammps_open`, `t_replay_done` and `t_first_exchange` in every status write, and `t_stop_reached`, `t_restart_written` and `t_exit` (after `lmp.close` and Kokkos finalize, written atomically) in the checkpoint; mpirun is waited on in a thread (`wait_in_thread`); each transition event carries nodes, launch path and all 8 phase stamps per peer. Recorded costs: 0.673 s (`results/gateA_fixed_gpu`, loop-time basis), 0.749 s (`results/gateA_auto_gpu`, window basis), 0.679 and 0.707 s (`results/gateA_two_boundary_gpu`), recomputed from the stamps by the verifier; on the CPU 0.47-0.55 s over two two-boundary schedules (scratch). They are comparable with the retained checkpoint-to-checkpoint times: GPU 0.67-0.75 s against 0.64 s (`auto_gpu_from2`), CPU 0.47-0.55 s against 0.50 s (`auto_cpu_from2`) and 0.63-0.90 s (`auto_cpu_resource`). All 261 decisions of `results/gateA_auto_gpu` use `cost_source` "measured", `cost_key` [1, "local"]; replaying the pre-Gate-A and current controllers on that telemetry gives the same choice, pick and reason, only the cost fields differ. Palmetto 2, one node, batch launch path, venv on `/home` and run directories on `/project` (Status 2026-10-12): 1.23-3.15 s over 12 boundaries, against 0.5-0.75 s on the desktop. Most of it is start-up that grows with the rank count. Interpreter start to imports done, which includes mpi4py's `MPI_Init`, takes 0.27-0.53 s at 8-16 ranks and 1.34-1.93 s at 45-62. Opening liblammps takes 0.22-0.42 s and the mpirun teardown 0.20-0.44 s, while `write_restart` takes 0.02-0.09 s and the replay with `read_restart` 0.03-0.24 s. The cost key (node count, launch path) does not separate rank counts. Open: multi-node costs (E1); the clock offset between hosts enters a multi-node cost, since each peer's rank 0 stamps its own clock; a path not yet measured is charged the largest measured cost, with no extra penalty for an unmeasured host; readers of contract B must use `first_chunk_peer`, not assume the CPU peer. |
| P0.10 | Calibration telemetry: `recv_ms` (time in `acquire()` inside the barrier), peer count from `commit()`, bytes sent, minima of barrier, cycle and `mui_work`, per-window Timer deltas (PAIR, NEIGH, COMM, MODIFY; max and mean); hostnames and per-node solver time per segment. As implemented: each monitor window ends with `solver_by_host` (per processor name: ranks, mean and maximum of the ranks' solver means, group atoms; one gather to rank 0 per window), and each segment record carries the cycle-weighted steady-window values per peer and host. | `mscouple/src/fix_mui.cpp`; `manager.py` | M9, m1 (telemetry parts) | A | **Done on the desktop, verified 2026-09-25; `remake_cluster.sh` done on Palmetto 2, 2026-10-12.** Rebuild `lammps/build` and `lammps/build_kk`, then `remake_cluster.sh`; desktop CPU and GPU smoke in mean and atom modes with the fields present and exchange counts unchanged. Recorded: both builds rebuilt 15:04 and current (the fix sources reach them through the `lammps/src` symlinks; the site-packages `liblammps.so` is identical to the build). The 15 contract keys follow `monitor_overhead_ms` with the original 20 keys in order, then `recv_mpi_ms_max/mean` and `solver_by_host` (38 keys); `recv_ms` comes from a forwarding decorator (`TimedComm`) around MUI's own `comm_mpi_smart` endpoint, with MUI's sources unmodified; Timer deltas skip each run's first exchange. CPU atom with `EQUIL_CYCLES`, CPU mean and atom with `PROFILES=no` and warmup, GPU velocity-and-force and force-only in atom and mean modes: exchange counts as configured, dangerous builds 0, no MUI error or NaN, GPU on `pair dpd/kk` with a `kokkos_device` list (scratch). In the first seg01 window of `results/gateA_auto_gpu` md waits (barrier 18.9 ms, receive 0.034 ms) while dpd's barrier is receive work (0.489 of 0.491 ms); `peers_committed` equals the remote rank count; the Timer categories sum to 32.9 ms against a 33.97 ms cycle. Palmetto 2 (Status 2026-10-12): `remake_cluster.sh` built `lammps/build` and `lammps/build_kk_ampere80` in a job (GCC 12.3.0, Open MPI 4.1.6, CUDA 12.3), and both passed `cluster/check_build.sh`. The monitor windows of every check run carry the 38 keys, and the GPU peer is on `pair dpd/kk` with a `kokkos_device` list. Open: a multi-host `solver_by_host`; `TimedComm` relies on `comm_mpi_smart` internals (message tag 0, `domain_remote_`, `mpi://` mapped to `comm_mpi_smart`) with no guard, so a MUI upgrade that changes the tag would hang in the extra `MPI_Probe` (documented in the rst; Gate B guards it: the probe uses `MPI_ANY_TAG`, a `static_assert` checks `domain_remote_`, and the fix warns once on an unexpected tag); the probe's overhead was not measured against pre-change binaries; a chunk run with `pre no` counts the pause before its first exchange as solver time, so a segment's first window can show `cycle_ms_mean` below `cycle_ms_min` (30.60 against 32.06 ms in a GPU driver run; documented, values unchanged by contract): skip that window in the controller or detect run starts (Gate B: the controller keeps each segment's first window apart as the post-restart transient). |
| P0.2 | Decision rule as one change: floor-fit acceptance by conditioning, SE(b) = σ·√(n1²+n2²)/\|n2-n1\| small against G-b̂, with a relative-spread fallback (n_max-n_min)/(n_max+n_min) ≥ 0.13, both at a stated false-decision rate; pick tolerance 0 (owner decision); between-segment variance from the null relaunch fed into SE(b), the LCB and verification, and the null relaunch moved after the stationarity minimum (seg00 is about 5 windows today); trust region min(2 x largest observed count, n + one node), snapped to the candidate set (P0.6b); region bans (after a failed growth ban counts at or above the failed one, or halve the step) that expire on a detected regime change, then the next-best feasible count; revert records tagged, never re-verified, never to a banned count; prediction LCB with fit residuals and a penalty growing with m/n_max_observed, also on release; stationarity gate (half-versus-half medians, CUSUM, matched window counts; span from E0's autocorrelation); compare model with model: the saving must set the modelled T at the current count against the modelled T at the pick (or carry the measured-minus-model gap into every prediction), with ties broken toward the current count, because `gateA_auto_gpu` holds at 7 only through the 2% minimum improvement: each of its 261 decisions compares the measured T(7) with the modelled T(6) = G (the first: 32.42 against 31.92 ms; 1.2-1.7% "faster") although the model predicts G at 7 as well, and at tolerance 0 the pick falls to the balance count 4, so the constant cycle gap alone (3.6% near balance in the review) would release 7 -> 4; "CPU-bound at any allocation" label when b̂ ≥ G - 2·SE(b), then choose by the objective instead of holding with the misleading reason "CPU active service below the floor" (`controller.py:277-279` in the pre-Gate-A code); pass `--applied-ranks`. | `controller.py:fit_floor`, `controller.py:main`; `monitor.py:_balance_ranks`; `manager.py:consult_controller` | C2, M2, M3, M4, M15, review row 7, D5, D12 | B | Unit tests at 63, 126, 252 ranks; revert of a revert; partial grant; b ≥ G; a constant measured-over-model gap at the current count changes nothing (the `gateA_auto_gpu` telemetry replayed holds at 7). Simulator reruns of a, a2, b1, b2, b3, c, d, e2, g with the 1.2% cycle gap, heavy transitions and the static-at-start baseline. Target: median ≤ 4 boundaries, no transition to a banned count, within about 1% of use-all in the monotone cases, never worse than static at start beyond noise. **Not done (repair verifier, 2026-09-26): implemented, unit-tested and repaired, but the simulator targets are missed, literally and when only the controller's decisions are counted.** Verified in Gate B: the parts are present: conditioning CONDITIONING = (1 - 1/TRUST_FACTOR)/Z = 0.255 with the MIN_RELATIVE_SPREAD 0.13 fallback; between-segment variance pooled from null and closed-regime pairs, with Welch/Student-t quantiles; region bans that expire against the measured drift; revert records tagged `reverted_from`, never verified, never to a banned count; an LCB with misfit, a log2 extrapolation penalty and the release branch; stationarity from half-versus-half medians, MIN_EFFECTIVE x tau and CUSUM; `applied_ranks` as the verification target; tolerance 0, with TIE = 1e-9 as floating-point equality only; a release stands only if measured no slower. The unit tests above exist, plus the accelerator-bound label, and pass. The three retained Gate B telemetry sets replay with identical decisions before and after the round-3 label fix. Repair, confirmed by the repair verifier (D-numbers from the first verifier): (D1, fixed) counts closer than MIN_RELATIVE_SPREAD are pooled into one observation (`pool_counts`); a fit, slope and floor or "flat", is used only when identified, by conditioning or by a raw span (n_max - n_min)/(n_max + n_min) of at least MIN_RELATIVE_SPREAD; `floor_near_g` no longer accepts a fit; an unidentified fit falls back to the prior, extrapolated from the pooled observation, unless the service rises with the count beyond the noise or a growth failed its verification; the rollover term is fitted on pooled counts. With the real Controller, after a 62/62 null pair and 60, the run grows in 40 of 40 random trials (8 of 40 before). (D5, fixed) one lazy regret per move, accrued at the best eligible count's saving, reset on a change of side or when no count is predicted faster, kept at the reachable ceiling while the balance point lies beyond it. (D4, implemented) `_Model.calibrate` inverts Clark's E[max] for a per-cycle imbalance scatter at the count nearest balance whose excess is significant (ranked by \|ln(C/G)\|, so the filter is not circular), pools compatible counts, caps the scatter from contradicting counts, drops inversions that reach IMBALANCE_MAX, sets a model-form error of at least CONDITIONING·s for a single inversion and moves the scatter's error at the current and the candidate count together; records carry an `imbalance` status. (D6, implemented) a growth measured slower but inside the bound is reverted on its point estimate once no matched windows remain; only that count is banned (`ban_counts`), and the prior is not refuted by it; an observed count's own accelerator measurement stands against the anchored line beyond the measured drift (`_gpu_refutations`, which the retained 6 -> 3 release used). (D7, in P1.1.) Simulator re-run against the repaired code (evidence register; the round-3 matrix and seeds, 1186 runs including ablations, elastic stress and the pinned start): 0 crashes, controller errors or transitions to a banned count. Targets, literal (every boundary, whole wall time): not met. Median boundaries ≤ 4 in 3 of 34 rows (light 4-7, heavy 4-6); within about 1% of use-all in 5 of 12 monotone rows: light a +0.66% and e1-e4 +0.54 to +0.62% meet it, a2 light +1.63%, heavy a +2.45%, e1-e4 +2.41 to +2.54% and a2 +4.67% do not; static at start (noise 0.06%) is exceeded by g (+0.12% light, +0.91% heavy) and b3 (+0.19%, +1.17%). Targets on the controller's decisions alone (decision boundaries, loss beyond the null relaunch and safety boundaries): not met. Decision boundaries are 0-4 in every row and no transition goes to a banned count (met), but the controller loses 1.46-1.65 points in the heavy a and e1-e4 rows, 3.72 in a2 heavy and 1.20 in a2 light, and 0.47 (heavy) and 0.07 (light) points against static at start in b3, where g's controller share is -0.01. Structural loss (null relaunch plus safety boundaries) 0.12-0.42% light and 0.62-1.08% heavy of the best static wall (0.72-1.08% in the heavy monotone rows). With the lazy gate off the heavy a, e1-e4 and h rows lose 0.86-0.96 points to the controller (a2 2.31). Against the best static run, light / heavy: b1 +0.78 / +3.31% (3 heavy reverts; worst heavy seed +3.83%), b2 +1.84 / +3.83%, c +0.41 / +2.12%, c2 +0.51 / +2.21%, d +0.84 / +2.80% (worst heavy seed +4.95%; under strong drift the heavy median is +5.48%, bimodal, 3 of 5 seeds past the 3-node step); elastic h +0.84 / +2.73%, growth measured faster and no crash in all 40 elastic runs; slow satellites +4.57 / +6.47% (worst seed +10.58 / +12.47%, four failed 20 s acquisitions, not the fit). Against round 3 (same matrix): monotone rows 0.03-0.56 points worse, through the in-reservation pricing of D7 and the lazy gate (the ablation without it restores round 3 exactly); g 0.04-0.20 better; h 0.28-0.37 worse (first growth later: light 22 -> 58 s, heavy 52 -> 97 s); the slow-satellite worst seed 24 points better; b1 heavy strong drift +7.19 -> +3.84%. Consult p99 at most 12.6 ms (one 39.7 ms maximum under 28-way load); `decisions.jsonl` median 332 bytes per consult (1488 before), largest file 0.31 MB. Before the repair (simulator round 3, 1010 runs): boundaries 5-7 (2-4 without safety boundaries); monotone light a +0.63%, e1-e4 +0.53 to +0.57%, a2 +1.53%; heavy a +2.35%, e1-e4 +2.27 to +2.42%, a2 +4.11%; heavy a decomposed as null relaunch 0.21 + safety boundaries 0.74 + changes 0.66 + the lazy wait 0.55 + final count 0.11 points; static at start b3 light -0.00%, g light +0.16%, g heavy +1.11%, b3 heavy +1.20%; best static b1 +0.77 / +2.88% (heavy seed 3 +7.25%), b2 +1.38 / +3.55%, c +0.40 / +2.06%, c2 +0.54 / +2.07%, d +0.88 / +2.56%, h +0.56 / +2.36%; consult median 2.3 ms, p99 at most 11.2 ms, `decisions.jsonl` at most 3.2 MB per 2 h run. Open (repair verifier and simulator): (1) the simulator targets above. The literal boundary target cannot be met while P0.5's safety boundaries count, and about 1% of use-all is out of reach with heavy transitions under these rules (structural loss 0.72-1.08% in the heavy monotone rows); the lazy wait is the largest controller share in the heavy monotone rows. (2) b3: the one-count b = 0 prior carries no variance, so every seed tries 62 -> 72 and reverts, and the pooled 62/72 pair (7.5% apart, below MIN_RELATIVE_SPREAD) never predicts a release toward the optimum 55 (0.47 points heavy). (3) D4 half done: head room is now predicted (a2: 0.62% at 506 against a true 0.46%) but no simulator outcome changes, because the gain gate uses the lower bound; on the desktop it was overconfident once (`gateB_auto_gpu_from2`: 3 -> 6 predicted 3.5%, lower bound 1.5%, measured 0.6% ± 0.49%, 1.8 standard errors below the bound; with 10-25 s cluster transitions a 4.14 s gain like this one would not pass the gate). (4) D6's reverts have no gain gate: with heavy transitions a coin-flip slowdown between nearly equal counts costs a certain boundary (b1 heavy: 1 -> 3 reverts, median +2.88 -> +3.31%); two of those three reverts failed marginally on the significant branch (0.510% against a bound of 0.506%, 0.758% against 0.747%) where the truth is 0.1% faster, which suggests the verification noise understates mild drift; reverts also rose under strong drift (b1 light 0 -> 4, b2 light 1 -> 3, c2 light 3 -> 5). (5) A fit can be identified on pooled observations closer than the declared spread: counts 60, 72 and 80 pass on the raw span 0.143 while the pooled observations [60, 72] and [80] are 0.100 apart (noise amplification about 7.1 against the declared 5.5); the docstring's claim that pooled observations span MIN_RELATIVE_SPREAD is not exact. (6) Owner question: inside the held slots the growth gate uses the lower-bound saving, although owner decision 1 says predicted speed is never given up there (a2 holds at 442 of 511; with the lazy gate off 2 of 5 light seeds reach 506). (7) The linear g1 cannot represent a per-node step (D8, optional, not done; d is bimodal under strong drift). (8) Not addressed by the repair: late micro-releases predicted 0.4-0.6% faster fail verification, because the lower bound has no misspecification term between measured counts; under strong drift (±10%) a between-segment SD of about 5% blocks predicted 6-9% savings (the accelerator's same-window service as a common-mode drift reference is not implemented). **2026-10-08 (owner decisions, Status 2026-10-08):** (6) answered: the lower bound stays inside the slots held (a point-estimate gate there was simulated and chased the rollover model's error: b2 heavy +11.93 points, b1 heavy +5.07), and the lazy wait there is waived for a count not measured yet; (1) re-run on the decision-only definition: decision boundaries ≤ 4 in every row but c2 light (5 under a fixed consult charge, 4 or 5 with the consult time charged; first recorded as 4), no banned transition, monotone rows within 1% of use-all in 11 of 12 (the heavy a and e1-e4 rows now 0.85-0.95 points; a2 heavy 2.30 misses on its climb from the first node's share), b3 still +0.50 / +0.08 points against static at start (item (2), unchanged); the structural loss is reported apart (0.8-1.2% heavy, 0.1-0.4% light). Design limit O1 is addressed by the probe at a safety boundary (i: +24.6% -> +5.1% against the best static run, +5.3% after the review's fixes), and the accelerator floor is lifted one identification step below the counts measured for a conditioned g1 accepted from boundary pairs spanning MIN_RELATIVE_SPREAD. Still open: (2), (4), (5), (7), (8); new: a near-balance move inside the slots held back to a measured count, which passed its lazy gate, can be slower by less than its verification resolves (h_c_gpu light, one seed: 100 -> 104, 0.46% slower in the drift-free model and 0.27-0.43% under the run's drift, measured equal), releases near balance to counts not measured yet, taken without the lazy wait, add decision boundaries (c2 light: 140 -> 130 reverted in 3 of 5 seeds; 5 decision boundaries), the drift allowance does not grow with a measurement's age (2026-10-09: the flat rows' return to the probe's home), and the probe waits for the first safety boundary. |
| P0.3 | Constant-cost controller: in-process with incremental per-count statistics; compact hold records; tail monitor files by offset; closed-form pick (smallest n with A/n+b ≤ max(G, best) at tolerance 0) or enumerate only to `max_ranks`; backoff after convergence, re-armed by drift; next window from the predicted cycle at the new count; one reserved, pinned manager core with the start snapped to the candidate set (60 = 4x5x3, not 62 = 31x2x1). | `controller.py:main`; `manager.py:Manager.windows` and window derivation; `monitor.py:_rank_pick` | M7, m4, review row 9, D10 | B | Benchmark at 10,800 windows with n* in the thousands under 50 ms per call with flat RSS; retained `example_couette` telemetry replays with identical decisions. **Done on the desktop, verified 2026-09-26: the constant cost in Gate B; the start snap and the record rate in the repair.** Verified in Gate B: the manager holds one `Controller` (G1; it reloads its history from `decisions.jsonl`), consults it in process after each window, and backs off 2 -> 64 windows once it reports converged and stationary, re-armed by non-stationarity (round-3 `gateB_auto_gpu_from2`, windows 200 and 263; the repaired `gateB_auto_gpu` backs off 2, 4, ... 64 windows and re-arms at its host-side step). The controller tails the monitor files by byte offset (`monitor.JsonlTail`), keeps at most STATS_SPAN windows and evaluates at most MAX_EVALUATED = 512 counts. Records are compact, without per-window arrays. The next window comes from the predicted cycle ("23 -> 33 cycles (30.7 ms per exchange predicted at 3 ranks)" in the repaired `gateB_auto_gpu_from2`; 30.5 ms in round 3). The manager pins itself to one core (desktop: CPU 31, an E-core, so no slot is reserved; a fake SLURM with 2 x 64 slots reserves one). Verifier benchmark (10,800 one-window consults, n = 2000, n* about 3333, 2210 candidates): median 4.94 ms, p99 5.26 ms, maximum 12.8 ms, 4.49 and 4.95 ms over the first and last 1000 calls; RSS flat at 15.4-16.1 MB. Replay: the retained `example_couette` telemetry holds at 7 in all 489 consults (controller step 2; the step-1 controller matched the old one in 488 of 488 choices). Repair, confirmed by the repair verifier: (start snap, D3) `start_snap_due` moves the derived start only for a pinned incompatibility or when `snap_pays` (the controller's fastest predicted count is the snap target and its saving over the horizon exceeds `required_gain_s`); `fold_start_snap` rides a safety boundary only when the target is predicted no slower (`snap_not_slower`); `wants_more_ranks` (the choice needs slots, a record pick above n, or a balance point above n) blocks both; the CPU-bound label is no snap reason. Pinned factors read from the script move the start before seg00 (P0.6b). Simulator: no manager snap in the main matrix (20 in round 3); g heavy against static at start +1.11 -> +0.91%, all structural (controller share -0.01). Desktop: an accelerator-bound start that is not a candidate was not snapped (`nc_auto`). This deliberately weakens the row's "start snapped to the candidate set": under owner decision 1 a non-candidate start (62 = 2x31x1) stays unless the controller predicts the move to pay, or, at a safety boundary, no slower. (Record rate, D9) a hold that repeats RECORD_STATE_KEYS is written after 1, 2, 4, ... unchanged consults and at least once every STATS_SPAN consults, carrying `consults`; actions, events and each segment's first stationary record are always written, and a verification waiting for windows is no event; a continuation recovers the exchanges of unwritten holds from the monitor files. Retained runs: 39 records for 109 consults (47.5 kB) and 12 records for 44 consults (8.1 kB); manager CPU 0.39 s over 340 and 355 s, RSS 22 MB (round 3: 45 records, 47.1 kB, and 60 records, 46.1 kB; 0.34 and 0.38 s over 335 and 362 s). Simulator: median 332 bytes per consult (1488 before), largest file 0.31 MB (3.24 MB before); consult p99 at most 12.6 ms (round 3: median 2.3 ms, p99 at most 11.2 ms). Open (minor): holds skipped at a run's end are never written (`gateB_auto_gpu`: 12 records stand for 44 of 61 consults), so `decisions.jsonl` covers fewer consults than ran, a reload takes a segment's first stationary operating point measured over fewer windows, and `figures.py`'s consult counts stay low; pins known only late at the ceiling (P0.6b). |
| P0.6b | Grid-aware candidates from the manifest box, ghost cutoff and LAMMPS's minimum-surface rule (replica of `procmap.cpp`); keep one-swap-per-dimension counts or ghost/owned within ~10% of the best nearby, aligned to whole nodes; snap the model optimum, the start and fixed-schedule counts; when held slots fall short of the pick, take the best candidate at or below the held count (never `min(choice, held)`). | `monitor.py:_rank_pick`; `controller.py:main` | M8 | B | On the example box 96 (4x6x4) and 126 (6x7x3) kept; 97, 127, 191 rejected. **Done on the desktop, verified 2026-09-26: the grid replica and candidates against real LAMMPS in Gate B; the start with pinned factors in the repair. Open: pins known only late while the controller wants more ranks.** Verified: `grid.procmap` mirrors `ProcMap::factor`, `cull_user` and `best_factors`. The verifier launched real LAMMPS on the 100.56 x 100.56 x 51 box at n = 6, 12, 16, 18, 24 and 30 (2x3x1, 3x2x2, 4x2x2, 3x3x2, 3x4x2, 3x5x2) and with `processors 2 * *` on 20 x 20 x 40 at n = 4 and 6 (2x1x2, 2x1x3); the replica matched every grid, tie order included. LAMMPS's floating-point tie-break puts the larger factor on x, so on the exact box 96 is 6x4x4 and 126 is 7x6x3: the review's grids up to the x/y order. `candidates()` keeps 96 and 126 and rejects 97, 127 and 191; 62 = 2x31x1 (ghost ratio 17.2) against 60 = 4x5x3 (9.3). It honours pinned factors (2, 4, 6 for a pin of 2 up to 7) and falls back to the unpinned set. Every retained status carries the box, dimension, `procgrid`, `ghost_cutoff` (read with `info communication`, since the library interface has no accessor), `processors_pinned` and `processors_notice`, and `procgrid` matched the replica in every run. Integration round 3 (scratch): every `processors` substitution is copied into `manager.log` each segment; a fixed schedule used 3 as 2 and 5 as 4; an explicit `-np 3` was kept as asked, with a note; a revert may return to the count left, off the grid. Repair, confirmed by the repair verifier (D2): `driver.script_processors` reads the pinned factors from the script text before launch. It follows `include` files and `if` branches up to the first system creator, fills in `-var` values and index, world, universe, uloop, string and getenv variables, counts a `grid custom` file as pins, and returns "unknown" for an equal-style variable, `$(...)`, a `processors`, `dimension` or `include` command inside an `if`, or an unreadable file (SCRIPT_SCAN_MAX_FILES 64); importing the driver loads neither lammps nor mpi4py. `Manager.pinned_start` (at start, not on a continuation) moves a derived start that breaks known pins to the largest compatible count at or below it, else the smallest within the held slots, else leaves the driver's `*` fallback; the move is logged and written as a `start` event, and an explicit `-np N` is kept with a note. The late snap covers only pins the text could not show. Desktop (repair integration round 3, scratch): `processors 2 * *` under `-np auto` starts at 6 on a 2x1x3 grid with no substitution (candidates 2, 4, 6); under `-np 3` the count is kept and each segment's substitution is in `manager.log`; `variable px equal 2` is unknown from the text, so seg00 and seg01 run at 7 with `*` substituted and logged, and the manager moves to 6 at the first stationary hold after the null relaunch; a `-var` pin starts at 6. The verifier's probes of `script_processors` (literal, map, part, continuation line, comment, index variable, `-var`, equal-style variable, `if` branch, 2d, all pinned) return the expected pins or "unknown". In the simulator (the real `Manager.pinned_start`), pins `3 * *` and `4 * *` start the derived 62 at 60 and `2 * *` at 62, and none of 36 runs had a segment that breaks the pins. Open (minor): pins known only late (an equal-style variable, a command inside an `if`) are never snapped while the controller wants more ranks (`start_snap_due` and `fold_start_snap` test `wants_more_ranks` first), so a run holding at the ceiling keeps the `*` substitution in every segment although a compatible count exists, against owner decision 2; pins read before launch are applied even when the compatible count is predicted slower, so the two owner decisions are applied in a different order for early and late pins (an owner question). The P0.9 dry run (`allocation.report`) prints the start derived from the slots, not the pin-adjusted one (documented in its docstring). Before launch the box is unknown, so the early move settles only the pins; a start that keeps them but is not grid-good waits for the start-snap rules (P0.3). The replica covers the one-level grid of an orthogonal box only (no `twolevel`, `numa`, `custom` or triclinic). |
| P0.1b | Collective stop through the coupling (contract G4, replacing the earlier `MPI_Sendrecv` plan): the driver hands the manager's stop S to its fix between chunks; every cycle each fix pushes its stop request (0 when none) under a `mui_ms` tag at one fixed point and, after that cycle's barrier, rank 0 fetches the peer's value and broadcasts it inside the peer; the stop is agreed when both requested S at a cycle <= S - 1; the driver clips a chunk to end at S and stops there only if agreed, else continues and reports `stop.state` "declined", and the manager issues a fresh stop. The manifest records `stop_agreed`. | `driver.py`; `mscouple/src/fix_mui.cpp`; `manager.py` (`stop_declined`, `reissue_stop`) | M14 | B | A control write that lands between the two peers' checks does not hang. **Done on the desktop, verified 2026-09-26, and on one Palmetto 2 node, 2026-10-12.** Verified (code): rank 0 of each fix pushes `mui_ms_stop` at the fixed shared origin on every exchange and, after the barrier, fetches the peer's value and broadcasts it with `MPI_Bcast`. The stop is agreed when both requests equal S at an exchange c ≤ S, the same as a hand-over at a chunk boundary at or before S-1. The driver-internal `fix_modify ID stop C` refuses to change an agreed stop that is still ahead, and every new fix starts at 0. The manifest carries `stop_request`, `stop_peer` and `stop_agreed`. The driver clips chunks to S and stops only if the stop was agreed; otherwise it reports "declined" and withdraws its request. A build without the keyword gives a clear error. The driver treats a vanishing control file as no stop and tracks `unfix` of the coupling fix. Evidence: `LammpsStopTests` (the real fix on the CPU build: in atom mode at the fix level, the S versus S+1 edge and a one-sided request; in mean mode through the driver, a late control ends with neither peer stopped and no hang, and one handed over at S-1 stops both at S). Every boundary of the retained runs was agreed in both manifests (282 and 537, 302, 10 and 30), including the stop inside seg01's first resumed chunk. Kokkos in mean mode: the verifier's run (262 and 576) and the round-3 `kk_mean_fixed` run. A declined stop: md declined 342 and withdrew it, the manager re-issued 384, and both fixes agreed. The simulator re-issued 119 declined stops in 1010 runs and dropped none. Palmetto 2 (Status 2026-10-12): `LammpsStopTests` 3 of 3 on the cluster's CPU build, and both manifests agreed every boundary of the 8 check runs (fixed 10 and 30 in both jobs; auto 222 and 7224, and 242 and 5244; resume 242 and 1140, and 262, 473, 904 and 1164). Open: an accelerator peer with more than one rank; multi-node runs; the per-exchange cost of the extra sample, fetch and broadcast against pre-change binaries (it is counted in the push and fetch phase timers). |
| P0.5 | Time limits and failures without editing the job script: job end from squeue `%e`/`%L` with a final checkpoint ahead of it (SIGUSR1/SIGTERM when sent); horizon = min(remaining run, time to job end - reserve); watchdog (no progress for max(30 s, 20 windows)); one retry on base nodes with host blacklist; safety checkpoints every 30-60 min while holding; keep the last two verified restart pairs; continuation from a verified pair under a derived, stable run-directory name. | `manager.py`; `launch.py:main` | M12, review row 14 | B | Time-limit and kill-and-continue tests with `FakeLammps`; a real two-segment desktop run. **Done on the desktop, verified 2026-09-26; on Palmetto 2, 2026-10-12, the job end, SIGUSR1 and a continuation.** Verified. Job end from squeue `%L`/`%e` (`allocation.JobEnd`, polled at most once a minute; `SLURM_JOB_END_TIME` before the first answer). Horizon = min(exchanges left, deadline cycle - current cycle); the deadline is the job end less a reserve of max(30 s, 3 x the slowest measured checkpoint). A final boundary lands ahead of it (run.json "checkpointed", exit 0). SIGTERM or SIGUSR1 to the manager places a final stop. A watchdog at max(30 s, 20 windows) that knows whether the peers are inside a coupled run, at the stop, or outside one; resumed segments get `--uncoupled-chunk`, so uncoupled runs report progress. The startup limit is keyed by launch path and node count. One retry from the last verified pair. When the first segment at a new count fails, the retry runs at the previous count, and the failed count is banned when it failed before its first coupled window or failed twice. Hosts named in a crash are blacklisted; none after a hang. Since E1's review: a blamed host, a hang over satellites, or an unproven launch path (a launch over satellites failing before its first coupled window naming no host while none has reached one) bans nothing, and growth is turned off for such a path and at the second stalled or named-host failure of a launch over satellites before its first coupled window. A segment whose peers both checkpointed at the stop is kept despite a non-zero exit at teardown. Safety boundaries while holding, every max(30 min, measured transition cost / 1%) (the prior capped at 60 min), deferred while a verification is pending and skipped near the end. The restarts of the last two verified boundaries are kept. Continuation under `mscouple-<peer>-<peer>-<identity>[-N]`, where the identity hashes the scripts, their options, the input files they name and the `getenv` values they read, with an `flock` on `manager.lock`. Evidence: unit tests with fake peers, a fake SLURM and a fake job end. Integration round 3 with real LAMMPS on the desktop (scratch): a killed dpd driver; a stopped dpd driver ("no progress for 30.0 s", terminated, retried); one of 7 md ranks killed; a failure right after 7 -> 3 retried at 7 (`failed_counts` {3: 1}); SIGTERM to the manager (final boundary at cycle 441), then SIGKILL of everything, then completion from seg01 without repeating the passed null relaunch (222 + 219 + 2559 = 3000 exchanges); a finished run not reused; retention over four boundaries. The retained runs have two and three segments. Palmetto 2 (Status 2026-10-12): the job end came from squeue `%L` (7197 s and 3597 s left at the start). In a real job, a SIGUSR1 to the manager alone ended the first launch at a checkpoint (run.json "checkpointed", exit 0). The same command then continued the run from the last pair (segment 1 at cycle 1140, segment 3 at cycle 1164) to 3000 exchanges. Both auto runs placed a safety boundary (developer `--safety-interval 120`). Open: a job end reached at the time limit, a retry and preemption on the cluster. PBS time limits are not read. `driver.py` does not ignore SIGUSR1, so a job-wide SIGUSR1 kills the drivers; only a signal to the `mscouple` process is promised. In a fixed schedule the job end is honoured only after the last scheduled boundary. seg00's setup and uncoupled equilibration are not timed, and a long non-`run` command after the coupled phase of a later segment can exceed the watchdog allowance. On a filesystem without `flock` the run proceeds unlocked. The repository's example job script names its run directory after the job, so it never continues a run. Safety boundaries cost 0.6-0.9% of wall time in heavy simulated runs (P0.2). |
| P0.1c | Asynchronous acquisition with DMR@Jobs semantics: submit and record a pending growth; a pending growth freezes proposals and does not count toward `held_ceiling`; cancel if the pick drops or the grace period expires; place the boundary only after squeue reports RUNNING and ssh is verified. | `manager.py:Manager.secure_slots`; `elastic.py:SlurmPool.acquire` | C1 (proper fix), D7 | C | Tests for double acquisition, a pick that drops while pending, a partial grant. |
| P0.4 | Satellite path: `--prefix` from `which mpirun`; no tree spawn, or a pre-flight launch on new hosts; one launch path once growth is possible; slots = sockets x cores / cpus_per_task; whole idle nodes without GPU GRES first, then spare cores of partly used nodes whose GPUs are all in use (owner decision 2026-10-14; since 2026-10-17 spare cores for all the slots are asked for alongside a plan with whole idle nodes, and the first to start is kept, the whole nodes when both have started); the base job's memory per CPU and `--hint=nomultithread` on satellite `sbatch` lines only (Palmetto refuses `--mem=0`); CPU partition of the base node type from `scontrol`/`sinfo`; `sbatch --test-only` first; hold on a manager heartbeat plus repeated `scontrol show job`. | `elastic.py:SlurmPool.launch`, `idle_nodes`, `acquire`, `satellite_script`; `tests/test_elastic.py` | M5, M6, M11 | C | A fake-SLURM case for each item (SMT, GRES, planned and powered-down nodes, partitions); on the cluster, fixed-schedule growth 60 -> 126 through one satellite (needs P0.8) before any closed-loop elastic run. **Partly done on the desktop 2026-10-14:** node scan (`scontrol -o show node`), whole nodes first then spare cores in one acquisition, every satellite naming its nodes, GPU, state, fabric and restricted-core rules, physical-core slots, base memory per CPU, `--hint=nomultithread`, `--no-requeue`, a backfill-aware grace period, `--prefix` and no tree spawn, each with a fake-SLURM test (21 tests, 433 in all pass). **E1 first attempt 2026-10-14:** sbatch refused the whole-node satellite's `--mem=0`; fixed with the review's findings the same evening (Status 2026-10-14, E1: memory per CPU, every base fabric, sbatch's and ssh's messages, squeue's pending reason, bf_max_time in the grace period, the scheduled count's longer wait, `scontrol show job -d` for a late start file, a startup watchdog and a path rule for the first launch over satellites; no new tests, the 433 existing ones pass). Open: `sbatch --test-only`, the satellite heartbeat and the CPU partition of the base node type; the cluster runs passed (E1 grow 2026-10-16, E3 2026-10-17). |
| P1.1 | Objective, decided 2026-09-25: wall time in every mode. Static and elastic both minimize predicted wall time; elastic grows while predicted wall time falls, that is, while the LCB of the saving over the horizon exceeds the transition cost plus the saving the acquisition defers (owner, 2026-10-17: the run goes on while a satellite starts, so the wait costs acquisition x LCB / cycle, not the acquisition itself; before, acquisition plus transition cost); candidates in whole-node steps beyond the held node (never `min(choice, held)` on a partial node); release only when predicted wall time falls (past rollover, needs P1.3), by whole satellites, replacing `release_step=1`; the balance point caps useful ranks; tolerance 0 (P0.2). Record satellite start, end and node-seconds in `segments.jsonl` (reported, not optimized). The `resource` objective is removed from the code (neither the product nor the harness uses it). Mode is derived, not chosen: growth is considered only when the pool is active (a SLURM job whose node list matches its task counts, with `sinfo` answering, as P0.9 prints; the first satellite's ssh check disables growth if it fails, and since E1's review so does an unproven or twice-failing launch path over satellites) and an idle node's predicted wall-time saving over the horizon exceeds the transition cost plus the saving the acquisition defers; otherwise the run behaves as a static reservation. The P0.8 developer option forces static behaviour for E0, the E2 arms and the baselines. | `controller.py:main`; `manager.py:consult_controller`, `secure_slots`; `elastic.py:SlurmPool.release` | M1, m5, D11 | decided; controller side in B; the rest before C | Simulator h2 wall time and node-hours; E3. **Controller side implemented in Gate B, verified 2026-09-26 on the desktop and in simulation; the rest open.** Verified: wall time is the only objective. The `resource` objective and `--objective`, `--allowed-slowdown` and `--release-step` are gone from product and harness. Tolerance is 0 and held slots are free. The trust region is 2x inside the held slots and one node above them. Every change needs LCB > 0, H·LCB above the transition cost, and a lazy regret at least that cost. A release stands only if measured no slower, and a failed release bans at and below the released count. Simulator round 3, elastic h (30 runs, drift none, mild and strong): 62 -> 126 -> 190, one node per step, with the cycle falling at each growth, then holding past balance; +0.56% (light) and +2.36% (heavy) against the best static run. Repair, confirmed by the repair verifier (D7): a boundary onto a node count not yet reached is priced "measured" (that node count and launch path), "extrapolated" (an affine bound from the nearest measured node count on the same path, also for more of the held nodes than the segment runs on) or "bound" (the largest measured cost + UNMEASURED_PATH_S 10 s + 0.1 s per rank, the review's heavy transition); a satellite acquisition is the slowest granted one ("measured") or ACQUISITION_BOUND_S ("bound": 40 s at the repair, 100 s since E1's review, the 80 s grace with Slurm's defaults plus the 20 s ssh check, and 120 s since 2026-10-17 with the 20 s wait for a late start file; mirroring `elastic.acquisition_bound_s()`, tied by a unit test); a growth beyond the held slots must repay transition plus acquisition (since 2026-10-17: its transition plus the saving the acquisition defers), while the lazy gate waits for the transition alone. The manager passes `new_nodes`, `launch_path` and `acquisition_s`, times each `pool.acquire`, writes `acquisition_s` only for grants (`blocked_s` otherwise), reloads it on a continuation and falls back for a controller without the keywords. After the repair elastic h is +0.84% (light) and +2.73% (heavy), growth measured faster and no crash in all 40 elastic runs, first growth later (light 22 -> 58 s, heavy 52 -> 97 s); the slow-satellite worst seed went from +34-36% to +11-12% (the floor-fit fix and the start-snap rule, P0.2, P0.3). Open: satellite end and node-seconds are not recorded in `segments.jsonl` (each satellite's start latency after sbatch is, in the grow event, since E1's review); release by whole satellites is not verified; D7's declared bounds are conservative against the simulator's truth (21.4 s extrapolated against 15.4 s measured for 62 -> 121; 24.7 s + 40 s for a satellite against about 3.5 s + 2-8 s), cost 0.03-0.56 points in the in-reservation rows and are to be calibrated on E1; a satellite that starts later than the grace (20 s in that simulator; 80 s with Slurm's defaults since E1's review) is cancelled and retried about every 330 s without a grant (the slow-satellite seed 4 spends 1440 s at 62 ranks); E3. |
| P1.2 | Fixed peer's cost dependence: mean mode commits and fetches on rank 0 only, then `MPI_Bcast` of the mean (keeps the MPI-wide mean semantics); atom mode announces each rank's subdomain ∩ region as its span; count `recv_ms` as active service; fit G(n) = g0 + g1·n with P0.2's conditioning and use `_balance_ranks`' quadratic root. | `mscouple/src/fix_mui.cpp`; `monitor.py:active_service_ms`; `controller.py:main` | M9, D2 | after E0 | `mui_work` and `recv_ms` at 7, 63, 126, 252 ranks; an ablation in which the fitted g1 changes a decision, otherwise drop the wording. |
| P1.3 | Rollover term: once three counts exist, fit T = a/n + b + c·h(n), h the per-rank ghost count of the chosen grid; pick the minimum of max(T_cpu, G(n)) at tolerance 0. | `controller.py` | C2 item 5, m1 | after E0 | E0 telemetry predicts the measured optimum within the noise. **Implemented in Gate B, verified 2026-09-26 (unit tests, simulator); E0 open.** The manager passes the box, ghost cutoff and pinned factors; h is `grid.cube_ghost_ratio` (the smooth ghost/owned ratio of a cube of the per-rank volume: the exact grid's ratio jumps between neighbouring candidates, 9.4 at 88 against 12.9 at 100 on the review box, and a c fitted on three counts turned those jumps into reverted releases in the simulator). c's significance uses the drift-aware between-segment variance, which removed the spurious rollovers of the monotone drift scenarios (median share of stationary consults on the rollover model 0). In simulator round 3, b1 light ends at 160-182 around the optimum 171 (+0.77% against the best static run); on b2, whose true curve is flat within 1.4% over 242-442, it explores 242 -> 442 and then releases or reverts. |
| P1.4 | Replace hand-set constants: improvement thresholds = k·SE of autocorrelation-corrected scatter including the between-segment term, at a declared false-revert rate; cost factor = lazy capacity provisioning adopted from Lin et al.; minimum windows from the stationarity test. | `controller.py:main` (`--cost-factor`, `--min-improvement`, `--scatter-k`, `--min-windows`) | N2, N4 | after E0 | Ablation, derived gate against 3x/2%, in the simulator and in E2. **Implemented in Gate B (Step 3, Constants), verified 2026-09-26; the ablation against 3x/2% open.** The lazy gate accumulates each eligible count's regret at its predicted saving between consults, keeps it through consults where the count is not eligible but still predicted faster, drops it once the count is no longer predicted faster, and carries it across regime changes and same-count relaunches. The review-round version reset it at every CUSUM alarm and segment; the first repair round still reset it on any single ineligible consult and accrued at the lower bound, which under strong drift held h at 126 and a2 at 242 for whole 2 h runs (+14.7% and +18.4%); after the second repair round h heavy strong-drift is +2.32% and a2 +4.43%. Round 3 found a stall of another kind: kept per count, the regret is split across a flat optimum (b1, P0.2). The repair keeps one regret per move (verified 2026-09-26; b1 heavy seed 3 +7.25 -> +2.93%). Bounds that rest on the between-segment variance take the Student-t quantile at its Welch degrees of freedom (`drift_quantile`), a derived value, not a tuning one. Open (verifier): MIN_RELATIVE_SPREAD = 0.13 is justified in part by keeping the retained desktop fits (2/3, 3/4, 4/7) and accepting 63/126, which reads as calibration, not as a bound from the declared rate; in simulator round 3 the lazy wait costs 0.4-0.9 points in the heavy monotone cases, and after the repair 0.5-1.4 points, because the costs it waits for are priced higher (D7, P1.1). **2026-10-08:** the lazy gate now applies beyond the slots held and to a move back to a count already measured; a change inside the slots held to a count not measured yet does not wait (owner decision (b) as implemented). The heavy monotone rows' controller loss falls from 1.46-1.65 to 0.85-0.95 points (a2 heavy 3.72 -> 2.30); without the gate for measured counts too, c2 light moved between 136 and 140 up to seven times, so the gate stays as the hysteresis between measured alternatives. |
| P1.5 | Make N3 real: segment-derived seed offset on replay for stochastic styles (classifier list: `pair_style dpd`, `dpd/tstat`, `/kk` variants, `fix langevin`, `temp/csvr`, `gld`, ...), changing the replayed command, not the file; move `acceptance.py` into `mscouple/` with PCA decorrelation, multiple-testing control and a power analysis; ensemble-free pre/post block test with effective-sample-size correction plus physical-validity checks, run by the manager after every accepted transition with rollback. | `driver.py:Driver.dispatch`; new module in `mscouple/`; `manager.py` | D9, seed replay, ECT fixes | after E0 | Injected faults caught (dropped per-atom fix state, wrong restart, replayed seeds, perturbed thermostat); false-alarm rate on ≥ 20 null relaunches; ensemble ≥ 20 members. |
| P1.6 | Placement: rankfile from hwloc or `nvidia-smi topo` (DPD host rank on a GPU-local core, L3/NUMA neighbours free); the null relaunch doubles as a placement relaunch, keeping the placement with the lower G. | `manager.py:command`; `allocation.py:detect` | M10 | after E0 | G with GPU-local placement against the default at 63 ranks on the cluster; otherwise drop "host topology". |
| P1.7 | Product versus harness accelerator floor: A/B inside E0 at 63 ranks; same-day desktop A/B (executable vs driver, template vs plain inputs, current vs older build). On CPU the driver matches the executable (31.95 vs 31.97 ms), so the A/B targets the GPU path: the 09-23 shared-library rebuild and the Kokkos library loaded through Python are the untested candidates. | runs only | M17, D3 | E0 | The 14% difference is attributed or removed. **Status 2026-10-13: explained by the desktop GPU build's host -O0 code (calls through the shared library in unoptimized code); on `lammps/build_kk_ada89` MUI fetch is 0.98-0.99 ms as plain executables against 0.99-1.00 ms through mscouple. Whether E0 keeps the A/B is an owner decision.** |
| P1.8 | Equilibration-phase decisions: uncoupled chunk of ~1 s; phase-tagged chunk timing; stop inside a phase (checkpoint without manifest); MD-only a/n+b fit carried into production as the prior. | `manager.py`; `driver.py` | M16 | only if claimed | Desktop run with the switch; the prior equals the production fit within SE. |
| P1.9 | Baselines (use-all, static-at-start, Ko/MMCT equal-time, Wang O<NxW point estimate, DS2-style one-shot inversion, ParEfficiency threshold) behind a developer-only policy option in the manager/driver path, not `run.sh`; keep the evidence register; re-run the deleted ensemble and `converge_*` cases through the current manager or drop them; fix `figures.py:93-99` and `report_page.py:44-46,152,160`. | `manager.py`; `controller.py`; `md_dpd_couette/figures.py`, `report_page.py` | D1 | before E2 | Simulator screen, then E2. **Figures and page repaired in Gate B and regenerated 2026-09-26 from the retained runs (evidence register): runs are found from `segments.jsonl`, and applied changes and proposals are counted separately. The baselines, the ensemble and the `converge_*` reruns are open.** |

Under the wall-time decision P1.1 reduces to one rule for both modes: static
and elastic minimize predicted wall time, elastic grows while predicted wall
time falls, growth stops at the first candidate at or above the balance
point (owner, 2026-10-29), and below it the tolerance is 0 (P0.2). Below the
balance, fewer ranks than the wall-time optimum are never chosen to save
cost; past it the few percent of the cycle that about twice the CPUs would
still save are not bought. Operationally, cluster runs pass the P0.8 developer option until
Gate C is verified.

P2, later:

- Persistent fixed peer (spawn or connect/accept through a PRRTE DVM, with a
  reconnect step in the fix); first put the fixed peer's restart on
  node-local `$TMPDIR` or `/dev/shm`. Matters for N1 positioning and for
  removing the DPD discontinuity from N3, not for time.
- Distributed restarts (`write_restart ... nfile`) once MD reaches millions
  of atoms.
- Horizon over later `run` commands: pre-scan the script and tag windows
  with a run index.
- Lease satellites of 30-60 min with renew/shrink boundaries, or reuse
  DMR@Jobs.
- Parallel or cheaper receive-side service on the accelerator peer: the 2x
  ceiling of Step 4 and the only route to a large gain at the desktop
  balance point (host -O0 figures; an owner decision is open, Status
  2026-10-13) (fetch the peer's point cloud once and interpolate in a
  threaded loop, give the accelerator peer several host ranks, or use mean
  mode where the physics allows; P1.2's rank-0 mean-mode exchange is one
  route).
- Poiseuille and SPH resume paths; solver adapters beyond LAMMPS.

### Minimum cluster experiments

These replace the former Step 5 table.

| ID | Experiment | Establishes | Prerequisites |
| --- | --- | --- | --- |
| E0 | **Done 2026-10-14, array job 17228466 (Status 2026-10-14).** Static calibration sweep on one node (owner decisions 2026-10-13 and 2026-10-14): the package example widened 5x through its own input variables, all 64 cores and one A100 of a 64-core A100 node, md counts 60, 48, 30, 28, 24, 15 and 10 chosen by grid shape, plus two baseline-only counts, the ceiling (62 = 2x31x1, a slab) for use-all and static-at-start and the controller's first release probe from it (46 = 2x23x1); 3 seeds with descending, ascending and shuffled orders, each task ending with its first count again; each count 2000 exchanges in four same-count segments, profile fix sampling once, `--no-grow`; `cluster/job_e0.slurm`. The sizing jobs put this workload's balance count near 25-28 md ranks on this type, so one node spans both sides of it; widening keeps it inside one node (Status 2026-10-14). The P1.7 A/B is left out while owner decision 2 of Status 2026-10-13 is open. | b, G(n), g1, `recv_ms`, rollover, window noise, autocorrelation and between-segment variance; drift over a task; the controller's stationarity wait, and a gross excess of CUSUM false alarms on static runs if there is one; the slabs' md excess at the start and the probe; the oracle static, use-all and static-at-start baselines. | Gate A (P0.8, P0.9, P0.1a, P0.6a, P0.7, P0.10) |
| E1 | Mechanism smoke on the cluster, `example_couette` (E3's workload): on one 64-core A100 node with its scripts as written (10,000 exchanges): a fixed schedule 60 -> 32 -> 60 without growth, then 60 -> 126 -> 60 growing through satellites (whole idle nodes first, then spare cores, owner 2026-10-14; the static 2-node reservation dropped), `cluster/job_e1.slurm`; later, 20 or more satellite submissions at different times. | Relaunch correctness across nodes and launch paths; transition cost per node count including imports; satellite start latency; `example_couette`'s md time at 32, 60 and 126 ranks on one and two nodes, so its balance count before E3. | Gate A; P0.4 and P0.1c for the satellite step |
| E2 | Closed loop against baselines in static reservations. First screen in the simulator, calibrated on E0 and E1 with the fidelity gaps added (constant cycle gap, drift, g1 inside the barrier, measured transition costs). Then on the cluster: fixed controller vs use-all vs static-at-start vs oracle static, plus the one or two strongest published policies from the screen. Two regimes: MD-bound (large MD) and past rollover or accelerator-bound (small MD). 3 seeds, 2-4 h each. No "current controller" arm: the simulator predicts it and it carries the C1 crash. | Wall time, boundaries, reverts and false changes; the gate ablation (derived vs 3x/2%, LCB vs point estimate). The full 7-policy x 2-regime x 3-seed design would cost about 170-670 node-h, hence the screen. | Gate B, P1.4, P1.9 |
| E3 | **First run 2026-10-17, job 17472144 (Status 2026-10-17): 62 -> 126 on three nodes, 1.34x against 60 static. Second run 2026-10-17/18, job 17525601 (Status 2026-10-18): 62 -> 126 -> 190 on five hosts, 2.05x against 62 static. Third run 2026-10-18, job 17600944, new gate and whole-plus-spare requests: 62 -> 126 -> 190 -> 286, 2.56x. Fourth run 2026-10-19, job 17626096, start-up segment out of the drift pool: 62 -> 126 -> 190 -> 242, 2.22x (Status 2026-10-19). Fifth run 2026-10-20, job 17788096 (job 4's code): 62 -> 126 -> 190, 1.66x, slowed by node0611. Sixth run 2026-10-21, job 17804470 (871708ae, the multi-node step): 62 -> 126 -> 242, two nodes in one boundary, 1.88x, slowed by node0611 again. Seventh run 2026-10-21, job 17836576 (dcb513fc, the comm-excess rule): 62 -> 126 -> 242 over spare cores of five nodes, 2.60x, the rule silent on clean nodes, 434 at the edge of the gate (Status 2026-10-21). Eighth run 2026-10-22, job 17936183 (38844835, same code): 62 -> 126 -> 242, the replacement path ran twice (a slow EPYC 7713P node replaced, 37.9 -> 29.0 ms at 126; node0611 replaced by node0612 of the same kind, excess again, blame refuted), 1.68x; the class rule followed (Status 2026-10-22). Ninth run 2026-10-23, job 17964555 (ba92e208, the class rule): 62 -> 126 -> 242, the EPYC 7713P node passed the check at 47% of the miss outside Pair (half required), held at 242, 1.87x; the size-of-rise test (7% of the cycle) followed (Status 2026-10-23). Tenth run 2026-10-23, job 17971324 (3393d33e, the 7% test): the EPYC 7713P node caught at 16.5% of the cycle and replaced, 62 -> 126 -> 242 at 16.9 ms on clean nodes, 2.07x; the replacement's re-check misfired (clean 9.2%), and the replacement-against-blamed comparison with undo followed (Status 2026-10-23). Eleventh run 2026-10-23, job 18017279 (30062198, the comparison): both slow node kinds caught and replaced, both replacements confirmed, 62 -> 126 -> 242, 1.94x. Twelfth run 2026-10-23, job 18020872 (same code): the EPYC 7713P node passed the 7% test by 0.003 ms, 62 -> 126 -> 242 on slow nodes, 1.73x; expected-gain growth with steps to the balance estimate and the pair-work test followed (Status 2026-10-25).** Elastic growth on `example_couette` (owner, 2026-10-14) at the run length the owner sets (decision 5, Status 2026-10-14): the reservation holds all 64 cores and one A100 of one GPU node, idle CPU nodes available; the owner expects the run to end on more than 100 cores, about 105 md ranks. Fixed controller vs a static 1-node job vs a static k-node job at the optimum E1 measures. | Wall time (the objective), node-hours spent at the site's accounting, queue wait of the equivalent static k-node job (`queue_survey.sh`, option A, 2026-10-18; first attempt refused 2026-10-19, rewritten as heterogeneous-job probes; first measured 2026-10-21: the four-node static job waited 2.5 min longer than the one-node job and tied auto in time to solution; second sample 2026-10-22 after run 8: waits 4 h 22 min, the four-node job 2.6 min longer, auto 3% behind it, Status 2026-10-22), acquisition failures and latency. | Gate C; objective decided 2026-09-25 (P1.1) |
| E4 | Physics guard: reference ensemble of 20 or more members at one configuration; 20 or more null relaunches (false-alarm rate); 4 injected transition faults (detection rate); the guard's outcome on every accepted transition in E2 and E3. | N3's claim. | P1.5 |
| E5 (optional) | Equilibration-to-production switch. | Only if claimed. | P1.8 |
| E6 (optional) | Placement ablation. | Only if claimed. | P1.6 |
| E7 (optional) | A second cluster or GPU type. | Generality. | E2 |

Report total wall time including transitions, node-hours spent, change
count, false changes, recovery time, telemetry cost and the guard outcome of
every transition. Keep physical parameters, integration cadence and the
coupling schedule fixed when comparing policies.

## Step history and design

Steps are numbered by dependency. Their status lines are historical; the
current status is at the top of this document.

### Step 0. Reference workloads

The load of interest is steady, so the controller is tested on convergence
and holding, plus the one regime change most runs contain.

1. **Deliberate mis-allocation.** Start production below and above the
   optimum; the controller must reach the optimum and hold, every accepted
   transition passing the guard.
2. **Equilibration to production.** Uncoupled equilibration has no coupling
   tax, so its optimum differs from the coupled stage (about 8 versus 4-5 on
   the desktop). The driver executes the user's `run` commands itself but
   executes the equilibration `run` as a single call, so nothing is timed
   and no decision is taken there (M16, P1.8).
3. **Heavy Couette on the cluster.** Now E0 and E2.

Not allowed as load variation: moving the MD ownership boundary for
performance (a physics decision), or changing DPD density or exchange
cadence as a stand-in for a production workload.

Item 1 results (2026-09-21, desktop, launcher, deleted
`autotune_controller.py`): 2 -> 4 at the first boundary, then hold (2 -> 4
on a predicted 5.7 s gain, cycle 42.4 -> 27.9 ms against a 27.7 ms
single-launch baseline at 4); hold at 6 under the time objective (predicted
1.3%, below the 2% minimum); 6 -> 5 stepwise under the resource objective;
6 -> 3 ran 8.6% slower than predicted and was reverted; a forced rejection
reran from the previous checkpoint, the rejected attempt kept as
`seg01.rejected1`. Only `revert_demo` and `rollback_test`
survive, produced with other settings (evidence register): history, not
current evidence.

### Step 1. Mechanism

Segmented checkpoint/relaunch inside a maximum CPU allocation with a fixed
accelerator rank count, the route of DMR with GROMACS; reallocation between
segments, not in-place communicator resizing. Engineering, not a claim.

(1) Both peers finish the same shared cycle, including its exchange and
received updates. (2) Each writes its LAMMPS restart and a manifest (local
timesteps, shared time and cycle, maps, coupling settings, completed
sampling blocks, physical controls); a partial pair is not resumable.
(3) Both relaunch with the selected CPU ranks and rebuild the MUI interfaces
with a fresh epoch and a common cycle origin, so no cycle is replayed,
skipped or fetched stale. (4) Driving and sampling resume at the correct
time with distinct segment outputs; nothing is regenerated or
re-equilibrated. (5) The cycle time is checked and, where enabled, the
continuity test runs, with rollback to the latest consistent checkpoint.

Status (2026-09-18, launcher, desktop): items 1-4 implemented. Boundaries
fall on exchange steps and profile block boundaries; the launcher checks
equal cycles, exchange counts and periods and both restarts; the relaunched
fix asserts the restored cycle so the next exchange is C+1. Same-rank
continuation resumes with bit-identical thermodynamic state at the boundary
step (`segments_det_*`); the launcher's 2 -> 4 change has no retained run,
the driver's 4 -> 2 does (`plain_relaunch_2`). On a 4-rank GPU run of 600
cycles split 200/200/200 (`segments_null_*`): 0.5 s non-loop time per
boundary, 3.6 MB of restarts, a post-restart transient confined to the first
20-exchange window (about 2 ms per exchange). The fixed GPU peer is
relaunched at every boundary (m6).

### Solver adapter contract

The telemetry, manifest protocol, decision rule, continuity test and
orchestration live at the coupling layer and are solver-agnostic. Each
solver enters through an adapter that provides four things: (1) stop at a
coupling cycle, after the exchange has been applied; (2) checkpoint its own
restart there; (3) relaunch with a different rank count and read the
restart with the new decomposition (native in LAMMPS; mesh codes usually
need a re-decomposition whose cost the framework measures per solver);
(4) resume at the manifest's cycle so the next exchange is C+1.

The continuity test is generic in form (post-transition observables against
reference bands) and solver-specific only in which observables it reads;
deterministic peers can demand agreement to roundoff. LAMMPS is the first
adapter, provided by the driver (Step 6) for any script without modifying
it; the Couette template inputs remain the harness.

### Step 2. Statistical-continuity test

Continuity is defined statistically, not bitwise. Design: a reference
ensemble of unreconfigured runs with independent seeds; per-block bands for
received velocity per receive slab, temperature and density per slab and
the raw profile bins; after a transition the next W blocks must fall inside
the bands; a same-rank segmented run must pass (null test); failure triggers
rollback. Bands, W and level are fixed before the controller experiments.

Implementation (2026-09-21): `md_dpd_couette/acceptance.py` compares raw
`fix ave/chunk` blocks of a segment against references generated with
`SEED=1..N` (per peer, block and observable: z-scores against the ensemble
mean and SD with a Student-t factor; pass on RMS z, mean z and outlier
count). The launcher runs it through `SEGMENT_ACCEPT`, moving a failed
segment aside and rerunning it from the previous checkpoint at most
`SEGMENT_RETRIES` times.

Role. The planned role is an in-run transition guard (P1.5, claim item 4):
an ensemble-free pre/post block test plus physical-validity checks run by
the manager after every accepted transition, with the ensemble-based ECT
form as the research validation (E4). Until P1.5 lands the test is a
harness-only validation instrument, is not a mode of the manager, and is
not claimed. Its current weaknesses: the reference ensemble is deleted,
every segment replays the same seeds, no decorrelation or multiple-testing
control, no power analysis, and the only negative control is a steady
wall-velocity change; its only false-alarm estimate is synthetic (iid Monte
Carlo rejects 1 run in 40), and correlated bins make the real rate unknown
(E4). The same-rank null relaunch the manager performs
checks that the script can be resumed; it is not a continuity test.

### Step 3. Decision rule

Target model. With solver service C and coupling/host service M kept
separate, the synchronized cycle for action a (change CPU ranks to m, or do
nothing) is

```text
T(a, x) = max(C_cpu(a, x) + M_cpu(a, x),
              C_gpu(a, x) + M_gpu(a, x))
```

and a change is proposed only when

```text
H * lower_confidence_bound(T(current, x) - T(a, x))
    > upper_transition_cost(current, a) + safety_margin
```

with H the exchanges remaining before completion or the next regime change,
and the transition cost covering both peers' checkpoint I/O, shutdown,
launch, redistribution, MUI initialization and the post-restart transient.
If H or T(a, x) lacks measured support, abstain or budget a bounded
exploration counted in total runtime (P0.2's trust region); persistence,
cooldown and rollback supplement the inequality but do not replace a
credible prediction; estimates are updated after every change; grow and
shrink are both handled.

What is implemented (Gate B, `mscouple/controller.py`, held by the manager
and consulted in process after each window; the module docstring is the
full statement): the objective is wall time, pick tolerance 0 below the
balance point; since 2026-10-29 (owner) a growth goes no farther than the
first candidate at or above the balance count of the model anchored on the
current count, and none is made once the CPU peer is the faster
(`_balance_cap`), because past it a larger count only trims the expected
maximum of the two services, a few percent of the cycle for about twice
the CPUs. Each
measured count keeps its stationary operating point (median cycle and each
peer's active service, autocorrelation-corrected standard errors); the
between-segment variance pools same-count segments and the regimes a
detected change closed, so it carries the run's drift. An unmeasured count
is predicted from the nearest measured one: CPU service a/n + b (prior b =
0 from one count; the fit accepted by conditioning or relative spread,
and since the repair used only when so identified, with counts closer
than the relative spread pooled into one observation, else the prior;
"flat", anchored on the current count, when the measurements show no
scaling), plus c·h(n) from three counts spanning the relative spread, h
the smooth ghost ratio of the CPU peer's box (P1.3); accelerator service
G(n_current) + g1 (m - n_current), g1 fitted from the accelerator's
service over matched windows across count-changing boundaries (operating
points minutes apart read drift as a slope), accepted when significant
and conditioned, floored at the smallest G measured; the cycle as Clark's
E[max] of the two, model against model, with (since the repair) a
per-cycle imbalance scatter inverted from the measured cycle excess near
balance, capped by counts that contradict it. A change needs LCB > 0,
H·LCB > transition cost (plus, for a growth beyond the held slots, the
saving the acquisition defers, acquisition x LCB / cycle, since 2026-10-17;
the acquisition time itself before; a boundary onto new nodes is priced measured,
extrapolated or at a declared bound), and a lazy-capacity-provisioning
regret (the time the move would have saved at the best eligible count's
predicted saving, kept while some count is still predicted faster on the
same side, carried across regime changes and same-count relaunches; kept
per count before the repair) at least the transition cost. The LCB's error takes each error's adverse shift through
max(C, G), a prediction anchored on the current count carries only that
segment's own error, and its quantile is the Student-t one at the Welch
degrees of freedom of the between-segment variance (12.7 at one
same-count pair, 2.78 at four), since that variance is pooled from few
pairs early in a run. Trust
region: inside the slots held, from n_min/2 to 2 x the largest count
observed (held slots are free, so the review's "n + one node" bound is
applied only above them, where one whole node per boundary was the limit
until 2026-10-20; since then the factor alone applies there too; a 4-node
reservation can step 121 -> 242 in one boundary; since 2026-10-25 it also
reaches the zero-floor balance estimate n C/G when that lies farther, and
since 2026-10-29 growth inside it ends at the first candidate at or above
the balance count). Verification
over matched windows with the relaunch variance measured across
same-count boundaries: a growth fails when significantly slower (an
inconclusive slowdown waits for more windows), a release unless no
slower; region bans that expire only on a regime shift beyond the
measured drift (at the t quantile of its degrees of freedom); after a
failed change another count replaces the revert only when predicted
significantly faster than the count left; revert records never
verified. An inconclusive growth waits for more windows; since the
repair it is reverted on a slower point estimate once the matched windows
are used up, banning only that count (before, it stood). The
"CPU-bound at any allocation" label requires b̂ ≥ G - Z·SE(b) and, since
round 3, no observed count whose CPU service lies significantly below G;
it feeds only the reason text and the result. The manager's start snap
onto the candidate set is recorded but not verified; since the repair the
start moves before launch for pinned factors read from the script, and
otherwise only when the controller predicts the snap to pay, or at a
safety boundary when it predicts the target no slower. Not implemented:
M_gpu as a function of the allocation beyond the linear g1 (P1.2), a
topology term on the batch path (P1.6).

Limits of the model, replacing the earlier "conservative in both
directions" text. The first five items describe the pre-Gate-B controller
the review measured; each says what Gate B changed. The limits that remain
after Gate B follow the history item.

- The b = 0 prior overestimates the balance point when starting above it
  (the desktop case) but underestimates it when growing: from 63 ranks the
  pick undershoots and convergence is geometric at rate b/G, giving median
  boundary counts of 4-34 in simulation (b = 0.5-9 ms). For
  `example_couette`, n* is 108.7 at b = 0, 171 at b = 5 and 427 at b = 10.
  Gate B: the b = 0 prior is used only from one observed count, the floor
  is fitted online from two, and growth is bounded by the trust region.
- The absolute 1/n spread gate disables the floor fit at 13 or more ranks
  (M2); adjacent-count fits at desktop counts are ill-conditioned (7 and 6,
  then 5-7, in `auto_cpu_resource`). Gate B replaced the gate with the
  conditioning rule and a relative-spread fallback (P0.2); its
  identification defect, found by the first final verifier, is fixed by
  the repair (below).
- a/n + b is misspecified: the retained secant floors drift 4.70, 3.16 and
  1.45 ms for n = 2-3, 3-4 and 4-6, and a power law (79.4·n^-0.891)
  predicts 29.65 ms at 3 ranks against 29.96 measured where the secant b
  gives 27.3 ms. The over-release seen in `revert_demo` is this
  misspecification, not an empirical direction bias. Gate B adds the fit's
  misfit and a log2 extrapolation penalty to the LCB from three counts, and
  the rollover term (P1.3).
- Growth extrapolates without support: `example_couette` picks 94-112 ranks
  (median 107) from one operating point at 7 ranks, about 14x, at 100%
  predicted efficiency, into the strong-scaling region the model cannot
  represent. Gate B's trust region (2x the largest observed count inside
  the held slots, one node above them) and P1.3's rollover term address
  it.
- The confidence bound covers two-window timing noise only (scatter
  0.017-0.117 ms against a real 0.1-0.4 ms) and cannot see between-segment
  variance. Gate B uses autocorrelation-corrected standard errors and the
  pooled between-segment variance at its Student-t quantile.
- History (no backing run; the `converge_*` runs are deleted): replayed with
  a zero prior, `converge_from2_full` reproduced 2 -> 4 and then fitted
  b = 4.3 ms, a = 76 ms (offline fits b 4.7-5.5, a 71-75); the
  adjacent-count 6/5 fit of `converge_from6_resource_step` gave b < 0 and
  was rejected, which, with the `auto_cpu_resource` fits, led to the spread
  gate. On synthetic telemetry the controller recovers b exactly at the
  second boundary (`mscouple/tests/test_controller.py`).

Limits that remain after Gate B (final verifier and simulator round 3,
2026-09-26, updated after the repair verifier and the simulator re-run the
same day; the P0.2 row gives the evidence):

- Floor-fit identification: fixed by the repair (close counts pooled, a
  fit used only when identified). A residual: a fit can be identified on
  the raw span while its pooled observations are closer than the declared
  spread (60, 72, 80: 0.143 raw, 0.100 pooled).
- The cycle excess: the repair inverts a per-cycle imbalance scatter from
  the measured excess, so head room past balance is predicted (a2: 0.62%
  at 506 against a true 0.46%), but the lower-bound gain gate still holds
  in the simulator, and on the desktop the one head-room move (3 -> 6)
  measured 0.6% against a predicted 3.5% (lower bound 1.5%).
- The one-count b = 0 prior carries no variance, and the extrapolation
  penalty needs three counts, so the first growth from one count is
  predicted with an overconfident lower bound (b3: every seed tries 62 ->
  72, reverts, and the pooled pair never predicts the release to 55).
- The revert of an inconclusive growth has no gain gate, so with heavy
  transitions it can cost a boundary between nearly equal counts (b1).
- Boundaries onto more nodes are priced by declared bounds until
  measured, which delays growth in the simulator (P1.1); the lazy wait was
  the largest controller share of the heavy monotone loss until
  2026-10-08, when it was waived inside the slots held for a count not
  measured yet (Status 2026-10-08).
- Between measured counts the lower bound has no misspecification term
  (late micro-releases reverted), and g1 is linear, with no per-node step
  (d; D8 not done).
- A start at the ceiling never explored a release (design limit O1). Since
  2026-10-08 it probes the release direction at its first safety boundary
  (Status 2026-10-08), once unless the probe segment fails before its
  telemetry is steady, which on a 2 h run leaves the first 30 minutes at
  the start; a run or job shorter than about an hour never probes, and a
  probe folded on a boundary that turns final carries into the next job's
  restart without its boundary pair (Status 2026-10-09); the probe's own
  decisions rest on one boundary pair.
- Inside the slots held a release to a count not measured yet waits for no
  lazy regret (owner decision (b)), so near balance, where the predicted
  saving is within the model's error, such releases add boundaries and
  some are reverted (c2 light, Status 2026-10-09).
- The drift allowance between two measured counts does not grow with the
  older measurement's age, so a count measured long before can look
  faster after a slow drift (the flat rows' return to the probe's home,
  Status 2026-10-09).
- `decisions.jsonl` credits the consults a segment left unwritten to the
  next segment's first record, so per-segment consult counts are off.

Constants (Gate B). The hand-set `--cost-factor`, `--scatter-k`,
`--tolerance`, `--min-improvement`, `--min-windows` and
`--allowed-slowdown` are gone. What remains is one declared
false-decision rate (FALSE_DECISION_RATE 2.5%, one-sided, giving Z and
Z_TWO_SIDED), from which CONDITIONING, the stationarity half test, the
CUSUM decision interval (ARL0 one hour of windows), ARM_EFFECTIVE and every
LCB and verification bound follow, and documented bounds: TRUST_FACTOR 2,
MIN_RELATIVE_SPREAD 0.13, MIN_EFFECTIVE 8, STATS_SPAN 1024 windows,
MAX_CLOSED_REGIMES 32, MAX_EVALUATED 512 and RECORD_DIGITS 7 (see
`controller.py`). The cost factor is the adopted lazy-capacity-provisioning
rule (Lin et al.). TIE = 1e-9 is floating-point equality, not a tolerance.
The repair added only constants stated as bounds, which its verifier
confirmed: IMBALANCE_MAX 1.0 (the largest per-cycle scatter the excess is
inverted for; an inversion that reaches it is no estimate),
EXCESS_RESOLUTION 1e-6 (the rounding of two values stored to
RECORD_DIGITS digits), UNMEASURED_PATH_S 10 s and UNMEASURED_PATH_PER_RANK_S
0.1 s (the review's heavy transition, for a launch path never measured),
ACQUISITION_BOUND_S (40 s at the repair; 100 s since E1's review: GRACE_S
plus Slurm's default bf_interval and bf_max_time plus SSH_TIMEOUT_S + 5 s;
120 s since 2026-10-17, with the 20 s wait for a late start file; a
mirror of `elastic.acquisition_bound_s()`, tied by a unit test) and the driver's
SCRIPT_SCAN_MAX_FILES 64 (include cycles).
The final verifier found no new user-facing parameter: `launch.py` still
has only `--boundaries`, `--ranks-at`, `--window` and `--no-grow`, the
controller's command line keeps only the harness priors `--b-ms` and
`--g1-ms-per-rank` plus hidden manager flags, and no new environment
variable is read; the repair verifier found the same after the repair (no
new argparse option, environment variable or Policy field). One caveat is
open: MIN_RELATIVE_SPREAD is justified in part by
keeping the retained desktop fits, which reads as calibration (P1.4). The
manager's P0.3 and P0.5 constants are commented as bounds or declared
rates: BACKOFF_MAX_WINDOWS 64, WATCHDOG_MIN_S 30, WATCHDOG_WINDOWS 20,
KILL_WAIT_S 10, RESERVE_FACTOR 3, CHECKPOINT_PRIOR_S 60, SAFETY_OVERHEAD
1%, SAFETY_MIN_S 1800, SAFETY_MAX_S 3600, RETAINED_BOUNDARIES 2, and
`allocation.JOB_END_POLL_S` 60.

The `run.sh` harness (`SEGMENT_DECIDER` calling `controller.py` once per
segment) still works, but each segment now needs at least MIN_EFFECTIVE x
tau steady windows to become stationary: at least 9 windows even with
independent windows. The old example of 200-cycle segments at
`MONITOR_WINDOW=20` (10 windows) often holds with "telemetry not
stationary", keeping a pending verification until a later segment
completes it. Forty windows per segment (for example `MONITOR_WINDOW=5`)
absorb a tau up to 4.8 (module docstring). The earlier harness experiments
(Step 0: 2 -> 4 convergence, the over-release revert) need such settings
when they are rerun (P1.9).

Shrinking. Under the wall-time objective a release is chosen only when it
lowers predicted wall time, which needs the rollover term or a significant
accelerator slope, and it stands only if measured no slower; releasing
ranks to save cost is not an objective. Two moves bypass this: the
manager's start snap onto the candidate set (recorded, not verified; since
the repair made only for pinned factors, or when the controller predicts
it to pay, or at a safety boundary when it predicts the target no slower;
P0.3), and a forced release when the reachable ceiling falls below the
running count. Since the repair an inconclusive growth that is slower on
its point estimate is also reverted, with only that count banned. Fewer active ranks in a fixed reservation
do not release the reservation. The `resource` objective (allowed slowdown,
one rank per boundary) is removed from the code, the harness included.

### Step 4. Exchange lag: measured and removed

The fix's cycle is push, `commit(t)`, `barrier(t)`, fetch at `t`,
`forget(t-2)`. A lagged variant (barrier and fetch at `t - l*period`,
l = 1, 2) was measured on the desktop at 2, 4 and 6 MD ranks on 2026-09-21.
It did not shorten the cycle: the cycle is the longer peer's serial chain,
and on the MD peer the barrier time is message reception inside the barrier
call, not waiting. The delayed feedback stayed accurate and stable: the
lagged runs passed every acceptance criterion against the seed ensemble, and
VRELAX=1 showed no instability at l = 1 or 2. The keyword, launcher control, inputs, runs and figures were removed on
2026-09-22; no run backs the measurement. It stands for the ceiling
argument: the accelerator chain is about 2.7 ms of device work and about
25 ms of host-side coupling service (host -O0, Status 2026-10-13), so the 2x gain needs cheaper or
parallel receive-side service (P2). A delayed fetch returns only as part of
that asynchronous service.

### Step 6. Driver: run unmodified user scripts

Requirement (2026-09-23): the user supplies two LAMMPS scripts, each with
one `fix mui` line; no resume branch, include, launcher-sized
`run` or `write_restart` in the script. A driver process per peer runs the
script through the LAMMPS library interface:

1. **Execution and chunking**: commands are issued line by line (`include`
   followed, `variable` and `if` passed through); every `run N` executes in
   chunks of one coupling window once the coupling fix exists, so the driver
   can stop after any exchange; before the coupling fix exists, a `run` is
   issued as one LAMMPS call: it cannot be stopped and no chunk timing is
   recorded (`--uncoupled-chunk` defaults to 0; since Gate B the manager
   passes window x cadence to resumed segments once it knows the cadence,
   so the watchdog sees progress, but no decision is taken there; M16,
   P1.8).
2. **Stop, checkpoint, exit** at the cycle the manager requests, with the
   solver restart and the coupling manifest (Step 1 protocol).
3. **Relaunch and replay**: the script is replayed from the top, issuing
   `read_restart` in place of state-creating commands (`read_data`,
   `create_box`, `create_atoms`, `lattice`, `mass`, `velocity`,
   `displace_atoms`, `delete_atoms`, `change_box`, `reset_timestep`, `set`),
   skipping or shortening `run` commands up to the restored timestep, and
   re-issuing what the restart does not store (regions, fixes, computes,
   dynamic groups, `timestep`, `thermo`, `neighbor`); the coupling fix gets
   `resume C`. `processors` was dropped with the box-defining commands;
   since Gate A it is re-issued before `read_restart` and fitted to the
   count (P0.6a), and since Gate B every substitution reaches `manager.log`.
   Stochastic styles are replayed with the same seeds (P1.5). Since Gate B
   the driver also hands the manager's stop to its fix for the collective
   agreement (P0.1b) and tracks `unfix` of the coupling fix.
4. **Null relaunch as the script check**: at the first boundary the manager
   relaunches at the same count and compares manifests, exchange counts and
   the thermodynamic row at the boundary step; virial columns may differ
   when stochastic pair forces are redrawn. Telemetry flows through status
   files and the monitor JSONL.

Verification (2026-09-23, desktop, pre-package code; directories in the
evidence register):

| Stage | Outcome |
| --- | --- |
| (a) template inputs, no segments | All 22 common thermo rows identical on both peers against the executables, velocity blocks byte-identical, 5 exchanges each. |
| (b) same-rank relaunch; 4 -> 2 | Boundary at cycle 10; manifests at cycles 10 and 20, 10 exchanges each; LAMMPS notes the processor-count change on `read_restart`. Boundary thermo row identical in the continuous run and both segments; per-atom fix state restored; static groups skipped, dynamic group re-declared, completed run skipped, straddling run shortened. |
| (c) CPU loop from 2 | Null relaunch verified at cycle 100; 2 -> 3 at cycle 215 on a predicted 3.6 s gain against a recorded 0.37 s cost (0.50 s checkpoint to checkpoint); held; floor fit b = 5.2-5.5 ms. CPU DPD peer at 34 ms, balance 3. |
| (c) resource objective from 7 | 7 -> 6 -> 5 at -0.2% cycle time each, then hold. Adjacent-count fits ill-conditioned. Not the product objective. |
| (d) GPU peer through the Kokkos library | `pair dpd/kk` with a `kokkos_device` neighbor list in every segment; loop 2 -> 2 (null) -> 3, converged at 31.9 ms. The harness converges to 4 at 27.8 ms; the A/B is open (P1.7). |
| (e) `example_couette` under the driver | Ran unmodified in `results_driver`: data file resolved from the script directory, outputs in the segment directory, both peers stopped at cycle 1000 with 1000 exchanges. The relaunch was refused because the two legacy scripts declared different shared coupling periods (1.0: MD dt 0.1 every 10, against 0.1: DPD dt 2e-5 every 1 with time scale 5000; the experiment launcher refuses the same pair); the manager now checks this at the first window. The later `results_mscouple` run used edited example inputs: `step 1.0/tratio`, `run 5000` / `run 50000`, `thermo 100`, `ave/chunk 100 10 1000`. |

Every segment above has zero dangerous builds, no errors, lost atoms or
NaNs, and exchange counts that sum to the run's cycles. The one exception
is a Kokkos::Cuda finalize error at exit in `plain_gpu_continuous` and
`plain_gpu_relaunch_2`, which predate the driver calling the library's
Kokkos finalizer at exit (the executable's `main()` does this; the library
leaves it to the caller); `auto_gpu_from2` and later runs are clean. The
stage (e) run
caught a wrong file-resolution rule; resolution is now limited to
file-reading commands (`read_data`, `read_restart`, `read_dump`, `molecule`,
the `*_coeff` commands, `variable ... file`), with a unit test.

Known limits: `jump` loops and `run ... every` are refused; a `run` inside
an `if` branch is chunked, because the driver dispatches branch commands
itself; a coupling fix
defined before the system exists cannot be resumed; a state-creating command
missing from the classifier lists would run twice, which the null relaunch
is there to catch.

### Step 7. Derivation of the parameter surface

| Launcher parameter | In the software (2026-09-26) |
| --- | --- |
| `MD_RANKS` (start) | The first node's share of the ceiling: on the desktop the ceiling itself (7); under SLURM/PBS the first node's slots minus the fixed peer, minus one core reserved for the manager unless the node has a core beyond its slots (62 on a fully slotted 64-core node). Since the Gate B repair it is moved before launch to the largest count that keeps pinned `processors` factors read from the script, and otherwise to a grid candidate (60) only when the controller predicts the move to pay, or at a safety boundary when it predicts it no slower (P0.3, P0.6b). An explicit `-np N` is kept, with a log note. The wall-time objective releases only when fewer ranks are predicted, then verified, faster; from a single observed count nothing predicts that, so a start above the balance point holds (design limit O1, `gateB_auto_gpu`). The start policy is to be decided from the start-policy simulation (not yet run) and E0, gated on the `recv_ms` telemetry (P0.10) (P1.1); starting at use-all is not adopted, because a failed release there costs +6.8 to +112% in simulation. |
| `DECIDER_MAX_MD_RANKS` (ceiling) | Desktop: SMT-capable cores minus the accelerator peer's ranks (8 - 1 = 7). SLURM/PBS: all held slots minus the fixed peer, plus the slots of idle partition nodes while the pool is armed. No socket or NUMA term (P1.6). |
| `MONITOR_WINDOW` | Derived from the measured cycle: about 1 s of wall time, at least 10 cycles (desktop: 20 -> 23 at 42.6 ms; 20 -> 28 -> 29 at 35 ms). Before Gate B it was derived from the pre-change cycle, so after a k-fold speedup windows spanned about 1/k s (m4); since Gate B it comes from the controller's predicted cycle at the new count (`gateB_auto_gpu_from2`: 23 -> 33 at a predicted 30.7 ms), or from the latest measured cycle after a partial grant or a same-count relaunch (P0.3). |
| `SEGMENT_CYCLES` | Removed: a boundary is placed for the null relaunch (at the first stationary consult), when the controller proposes a change, and, since Gate B, for safety while the count holds, ahead of the job's end and for a retry (P0.5). |
| `SEGMENT_DECIDER`, `SEGMENT_ACCEPT`, `SEGMENT_RETRIES` | Removed from the product: the controller is built in; the continuity test is not wired (P1.5); since Gate B a failed or hung segment is retried once from the last verified pair (P0.5). The harness keeps `SEGMENT_DECIDER` with `controller.py` as a thin command-line wrapper (segment length requirement in Step 3). |
| `--b-ms` | Fitted online, prior 0 (limits in Step 3). |
| `DPD_RANKS` | The fixed peer's `-np`: the device count, not a tuning parameter. |
| `MONITOR`, `PROFILES`, `OUTPUT_DIR`, physical variables | Telemetry always on; profiles and physics belong to the user's script; the output directory is the run directory. |

Package (2026-09-24). `mscouple/` sits next to LAMMPS like MUI: the coupling
fix (symlinked into `lammps/src` by `mscouple/install.py`) and the Python
runtime, run as `python -m mscouple <mpirun line>` with `-np auto`; each
peer loads the `liblammps.so` beside its executable. The developer options
`--boundaries`, `--ranks-at` and `--window` give fixed schedules. No run
directory of the 2026-09-24 `mscouple/examples/couette` verification (a CPU
fixed schedule and an automatic GPU run) is retained;
`example_couette/results_mscouple` is the one retained package run.

Batch systems (2026-09-24). `mscouple/allocation.py` takes the ceiling from
the SLURM or PBS allocation, the fixed peer launches first so it lands on
the first node, and the CPU peer starts at the first node's share. Growth
was chosen as the starting direction because starting at hundreds of ranks
could leave MD past rollover; growth itself is limited by the same missing
rollover term (Step 3), which P0.2's trust region and P1.3 address. The
controller reports a pick clipped by the ceiling as `balance_pick`, and the
manager ends with each peer's busy and waiting fractions.
`example_couette/results_mscouple` (desktop, pre-`balance_pick` code): MD at
7 ranks 206.0 ms per exchange (seg00 172.7 ms), DPD about 13 ms busy; picks
of 94-112 ranks, clipped to the ceiling of 7, so it held. The 94-112 figure
is the b = 0 value, a lower bound only within a/n+b, and ignores rollover.
`example_couette` is too short (about 2 min at 63 ranks) for performance
evidence: a mechanism smoke case on the cluster (E1); E0 carries performance.

Elastic growth (2026-09-24). `mscouple/elastic.py` offers the controller the
held slots plus the idle nodes of the job's partition; a pick above the held
slots submits one satellite job for whole idle nodes that must run within
20 s or is cancelled (5-minute backoff); the next segment launches from a
hostfile over ssh with the SLURM environment removed; released ranks cancel
satellites at the boundary. It needs ssh into nodes of one's own jobs
(pam_slurm_adopt). This is DMR's expand/shrink against the scheduler, done
from outside the application, as in DMRv2: engineering, not a claim. The
manager blocks for up to about 40 s during acquisition (squeue polled up to
20 s, then an ssh check of up to 20 s) and then writes a stop cycle computed
before the block, so a successful acquisition very likely aborts the run
(C1); P0.1a is
the minimum fix and P0.1c makes acquisition asynchronous, after which the
acquisition latency is off the critical path. `job_mscouple.slurm` reserves
one GPU node. Unit-tested against a fake SLURM (`mscouple/tests/test_elastic.py`);
never run on a cluster (since run on Palmetto 2: E1 2026-10-16, E3 2026-10-17).

## Hardware venue

Development and mechanism work happen on the desktop workstation (8
performance cores plus efficiency cores, one GPU). Publication runs happen
on the Clemson cluster. Between them:

- The performance-core cliff disappears; SLURM slot counts prevent the
  desktop's oversubscription. The topology question becomes cores per GPU
  node, socket and NUMA placement of the accelerator host rank, and whether
  MD shares the GPU node (P1.6).
- The host-service floor moves (on the desktop it was mostly host code built
  at -O0, Status 2026-10-13): MUI fetch scales with the particle count in
  the receive region, and peers on different nodes pay interconnect latency
  in the barrier and fetch.
- Slurm controls placement and binding. `md_dpd_couette/job_autotune.slurm`,
  `example_couette/job_couette.slurm` and `example_couette/job_mscouple.slurm`
  are the starting points; site-specific module paths and partitions stay
  documented overrides. Use `PROFILES=no` and explicit binding for timing;
  the same 4-rank probe has measured very differently bound and unbound.

Measure on the cluster before any efficiency claim (E0, E1): b and G(n)
with `mui_work` and in-barrier receive time at grid-good counts; transition
cost per (node count, launch path), including imports of Python, mpi4py and
the 212 MB Kokkos `liblammps.so` of `lammps/build_kk` from a shared
filesystem; satellite start latency
and the queue wait of an equivalent static job; window noise, its
autocorrelation and between-segment variance; product against harness G;
slot detection under the site's SMT settings; per-node solver time
(`solver_by_host`), since satellites of different speed confound the
cross-segment fit of b.

Palmetto 2 (Clemson) partition work1 has A100 nodes of several types, so
E0 pins one type with a constraint or node list and keeps the others out of
a timing series. The types are:
- 64 cores with 2x A100: node0261-0293 and node0370-0421, the bulk;
- 56 cores with 2x A100: node2087-2120;
- 64 cores with 4x A100: node0497;
- 128 cores with 8x A100: nodeau01-02.

GPUs are the scarce resource: whole-node jobs wait while cores sit idle. The
GPU peer's active service on the same input was 15-17 ms on a 64-core node
and 23-24 ms on a 56-core node (Status 2026-10-12), and about 1.5x apart at
16-100x the area (the sizing jobs, Status 2026-10-14): it is mostly host
work. E0 and the elastic runs use the 64-core type, all 64 cores and one
A100 (owner, 2026-10-14). The site refuses
`--exclusive`, and it asks for at least 60 s between Slurm calls.

Desktop results stay valid as motivating examples (the host-service floor,
the 14% product-path gap; both are figures of the desktop GPU build with host
code at -O0, Status 2026-10-13), not as the publication's performance numbers.

## Physical reporting rules

Retain raw velocity blocks and thermodynamic logs for matched physical times
in named `results/` directories. Plot selected blocks directly with the bin
averages LAMMPS already wrote. Use particle and state continuity, exchange
counts and the statistical continuity test for restart correctness; visual
agreement alone is not proof, and bitwise agreement is not the stochastic
target.

## Claim

**What the current evidence supports (desktop only).** For the Couette
workflow on one desktop, the repository runs two unmodified LAMMPS scripts
as a coupled CPU/GPU pair, verifies once by a same-rank relaunch that they
survive checkpoint and replay, moves the CPU peer between rank counts at
0.50-0.90 s per boundary checkpoint to checkpoint (0.67-0.75 s measured
from the drivers' phase stamps with the Gate A and B code), and on the
product GPU path went from 2 ranks to its balance point of 3 (a balance point
of the host -O0 desktop GPU build, Status 2026-10-13) at the first
proposed change. With the Gate B code that change was verified over
matched windows (-26.1% with the repaired code); the repaired code then
tried 6 ranks on predicted head room (a move past the balance that the
rule of 2026-10-29 no longer makes), measured no significant gain, and
after a host-side step at 6 released to 3, verified faster, ending on the
count measured fastest; every boundary was a stop both fixes agreed (Steps
1, 6, 7; evidence register). Failure, time-limit and continuation handling
ran on the desktop in session scratch only. With the owner decisions of
2026-10-08 a start at the ceiling probed the release direction at its
first safety boundary on the desktop (7 -> 5, 3-7% faster than 7 after the
host-side step), the probe's boundary pair fitted the accelerator's slope,
and a start at 2 moved to 4 at once and was verified -26.6% (Status
2026-10-08); on the code after the second review's fixes the same start at
the ceiling went on from the probe count 5 to 4 by a verified release
(-2.75%; Status 2026-10-09). The Gate B decision rule meets its
decision-only simulator targets except in five rows of four scenarios: a2
heavy and b3 (heavy and light), where the start count or one exploratory
growth makes the loss structural, and two of the rule's own near balance
(c2 light's 5 decision boundaries from releases to counts not measured
yet, one elastic-stress seed about 0.3-0.5% slower; P0.2, Status 2026-10-09). The
statistical continuity test exists in the harness only, its reference
ensemble is deleted, and it is not a mode of the manager. Nothing has run
on a cluster, and the cluster path has the open Gate A-C items listed at
the top.

**Claim to aim for** (the review's section 5; each item conditional as
stated):

1. **System.** mscouple is, to our knowledge (pending the missing search
   angles), the first tool to perform process-level malleability of only the
   CPU peer in a concurrent, two-way CPU/GPU particle coupling: it runs the
   user's unmodified LAMMPS scripts, restarts both stochastic peers at a
   shared coupling cycle, and, after Gate C and E3, grows into idle nodes
   through satellite jobs (engineering, following DMRv2). Cite Ko 2010 and MMCT (two-sided, CPU),
   Wang 2023, DYFLOW and Colza (in situ), and SC '25 ICON (static CPU/GPU).
2. **Decision rule (after P0.2 and P1.4).** A combination of known pieces:
   online-measured transition cost with a same-count null relaunch, a
   prediction-variance LCB, region bans, grid-aware candidates and, since
   2026-10-29, Ko's equal-time balance point as the end of growth, with
   constants adopted from lazy capacity provisioning. An ablation on the same
   runs shows it avoids the false or futile moves of a Wang-style
   point-estimate gate, a Ko/MMCT equal-time rule that moves to the balance
   point at once, a DS2-style one-shot inversion and a ParEfficiency
   threshold policy.
3. **Regime map, measured on the cluster.** Where malleability pays over
   both static at start and use-all (rollover inside the ceiling, a fixed-peer
   cost that grows with n); what it costs elsewhere (target within about 1%
   of use-all in the monotone regime); what elastic growth buys in wall time
   and costs in node-hours, with the queue wait of the equivalent static job.
4. **Physics guard (after P1.5).** An ECT-style test used in-run as a
   transition guard that catches injected transition faults at a measured
   false-alarm rate, with the seed-replay hazard removed.

The "Do not claim" list in the novelty section applies to every write-up.
