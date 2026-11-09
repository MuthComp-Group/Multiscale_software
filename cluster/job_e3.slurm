#!/usr/bin/env bash
# E3, the final goal (cluster/e3.sh): example_couette at 50,000 exchanges
# (its scripts with only the run lines scaled), first as the user runs it,
# -np auto with growth on, the controller choosing every count and growing
# into idle nodes while it pays; then the count -np auto starts at (62) on
# this node for the whole run as the one-node baseline. Results in
# cluster/results/e3_<job id>/, report.txt there. E3_RUNS=plain runs only
# the baseline's line under mpirun alone, without mscouple (since
# 2026-11-09; cluster/README.md, E3). The baseline takes about
# 21 min (43 min before 2026-10-26, when MD exchanged every 10 steps; it now
# exchanges every 5, the DPD time step halved to match). The auto run starts at the derived 62 md ranks and may take
# several nodes in one boundary (since 2026-10-20); replayed on the
# telemetry of E3's second to fourth jobs (cluster/e3_replay.py --closed,
# 242 and 434 modelled) it goes 62 -> 126 -> 242 -> 434 in about 920-980 s.
# The four jobs before ran one node per boundary: 126, 190, 286, 242; the
# fifth and sixth (2026-10-20/21) were slowed by one node, node0611, and
# since 2026-10-21 a host whose segment shows a comm excess (the cycle
# misses its prediction and the time outside the Pair timer rises) is blacklisted and
# the count relaunched on other hosts; the seventh (2026-10-21, spare cores
# of five nodes, no slow node) went 62 -> 126 -> 242 at 2.60x (REALLOCATION.md,
# Status 2026-10-21); the eighth (2026-10-22) replaced hosts twice, the second
# time onto a node of the same kind, at 1.68x, and since then the blame falls
# on the node class (Status 2026-10-22); the ninth (2026-10-23) kept a node
# with slower cores the check passed, at 1.87x, and since then the check
# tests the size of the rise (Status 2026-10-23); the tenth caught and
# replaced that node, at 2.07x, and since then a replacement is judged
# against the hosts it replaced (Status 2026-10-23); the eleventh replaced
# both slow node kinds, at 1.94x, and the twelfth kept the 7713P node, at
# 1.73x; since then growth is decided on its expected gain, a step may reach
# the zero-floor balance estimate, and the pair work tests slower cores
# (Status 2026-10-25); the thirteenth, the first run of that, went 62 -> 286
# -> 506 on two whole idle nodes per step at 3.55x, and since then a
# replacement waits out the scheduler's once-a-minute spacing that dropped
# its replacement of the 7713P node, and the md service is split by the
# LAMMPS timers (Status 2026-10-25); the fourteenth, the first run of both,
# went 62 -> 286 -> 506, replaced the 7713P node onto the two 7543 nodes,
# reverted to 286 and held there, at 3.10x, and since then a blame reads each
# host's own Pair and Comm times (rebuild with job_build.slurm), a slower
# replacement is blamed in turn, and slow node classes are remembered
# between jobs in ~/.cache/mscouple, and MD exchanges every 5 steps (Status
# 2026-10-26); the fifteenth, the first run of these, replaced the 7713P node
# named by its own Pair time and stopped at the balance, 242 ranks, at 2.18x
# (Status 2026-10-27), and since then a replacement is judged on its whole
# segment and a growth waits out the scheduler's minute; the sixteenth, the
# first run of these, took the same path with the blame confirmed, at 2.13x
# (Status 2026-10-27, job 16). Since 2026-10-30 nothing is remembered
# between jobs: each run finds its slow nodes anew, every growth checks the
# hosts it added by their Pair time per atom, and a slow node leaves its
# satellite alone unless it runs the satellite's script. The satellites are extra
# jobs the run submits and cancels itself. Needs the
# builds of job_build.slurm (Open MPI 5.0.1) and ssh into the nodes of one's
# own jobs (pam_slurm_adopt). cluster/e3_preflight.sh on the login node
# checks the site first (optional; its sbatch --test-only lines show whether
# Palmetto accepts the satellites' --time-min).
#
# Afterwards, on the copy: python3 cluster/e3_report.py cluster/results/e3_<J>
#
# Submit from the repository root. The values below are Palmetto 2's; options
# given to sbatch override them. Comments stay on their own lines: a #SBATCH
# line holds the option alone.
#
#SBATCH --job-name=mscouple-e3
#SBATCH --nodes=1
# Every core of a 64-core node and one A100, the start the elastic runs have
# (owner, 2026-10-14): one slot for the GPU peer, one for the manager, 62 for
# md.
#SBATCH --ntasks-per-node=64
#SBATCH --cpus-per-task=1
#SBATCH --gpus-per-node=a100:1
#SBATCH --mem=64G
# Both runs at their bound (75 ms per exchange plus 10 min each) still fit.
# example_couette_wide (E3_EXCHANGES=100000, E3_BOUND_MS=150) needs
# --time=05:15:00 on sbatch's line, the auto run and the static run's bound
# (cluster/README.md, E3). E3_RUNS=plain alone fits in --time=01:30:00;
# E3_RUNS="auto static plain" needs --time=03:45:00.
#SBATCH --time=02:45:00
# Owner jobs preempt work1 jobs, which Slurm requeues by default.
#SBATCH --no-requeue
#SBATCH --output=e3-%j.out
# Satellites are submitted to this job's partition.
#SBATCH --partition=work1
# Palmetto 2: the 64-core 2x A100 type, as E0 and E1 (REALLOCATION.md,
# Hardware venue). Site-specific, like the partition.
#SBATCH --exclude=node[2087-2120,0497],nodeau[01-02]
##SBATCH --account=CHANGE_ME

set -euo pipefail

cd "${SLURM_SUBMIT_DIR:-.}"
[[ -f cluster/e3.sh && -d mscouple ]] || { echo "submit from the repository root" >&2; exit 1; }
source cluster/env.sh
bash cluster/e3.sh
