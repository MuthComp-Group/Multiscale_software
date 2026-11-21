#!/usr/bin/env bash
# E3's sized ordinary launch (cluster/e3.sh, run plain_sized; 2026-11-19):
# example_couette at 50,000 exchanges under mpirun alone, without mscouple,
# at 242 md ranks from the start, the count the paper's auto run (job
# 19401733) ended at, on a static reservation that holds them: the GPU node
# of job_e3.slurm and three CPU nodes. It is the launch of a user who knows
# the count and reserves its nodes, which the paper predicted until now (412
# s) and whose queue wait cluster/queue_survey.sh probed with empty jobs.
# Submitted together with an auto job (sbatch cluster/job_e3.slurm), it gives
# the larger reservation's wait and run time on the same day: both jobs'
# waits are in their scontrol.txt, both reports print them.
#
# The request is the survey's for four nodes, a heterogeneous job (no single
# Slurm job holds one GPU across several nodes: sbatch refuses --gpus below
# the node count): job_e3.slurm's GPU node, and after the `hetjob` line three
# nodes of the same tasks and memory without a GPU, on the A100 nodes'
# InfiniBand. Slurm starts its parts together, in a backfill cycle.
# Palmetto's submit filter may move the CPU part to the interact partition
# (the same nodes and priority tier, a 12-hour limit; survey of 2026-10-21).
# The script runs on the GPU node; mpirun starts the ranks of the other
# nodes over ssh from a hostfile, as mscouple starts a segment over
# satellites (needs ssh into the nodes of one's own jobs, pam_slurm_adopt,
# as every growth run does). The time limit is the run's bound (15 ms per
# exchange plus 5 minutes) with room for the records before and after it;
# the run itself is expected to take about 7 minutes.
#
# Another count or case: E3_SIZED=<md ranks> with --nodes on the CPU part to
# match (k nodes of 64 hold 64 k - 2 md ranks), E3_INPUTS and E3_EXCHANGES as
# for job_e3.slurm, E3_SIZED_BOUND_MS and --time for a longer run
# (cluster/README.md, E3).
#
# Afterwards, on the copy: python3 cluster/e3_report.py cluster/results/e3_<J>
#
# Submit from the repository root. The values below are Palmetto 2's; options
# given to sbatch override those of the first part. Comments stay on their
# own lines: a #SBATCH line holds the option alone.
#
#SBATCH --job-name=mscouple-e3-sized
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=64
#SBATCH --cpus-per-task=1
#SBATCH --gpus-per-node=a100:1
#SBATCH --mem=64G
#SBATCH --time=00:25:00
#SBATCH --no-requeue
#SBATCH --output=e3-sized-%j.out
#SBATCH --partition=work1
#SBATCH --exclude=node[2087-2120,0497],nodeau[01-02]
##SBATCH --account=CHANGE_ME
#SBATCH hetjob
#SBATCH --nodes=3
#SBATCH --ntasks-per-node=64
#SBATCH --cpus-per-task=1
#SBATCH --mem=64G
#SBATCH --no-requeue
#SBATCH --partition=work1
#SBATCH --exclude=node[2087-2120,0497],nodeau[01-02]
#SBATCH --constraint=interconnect_hdr

set -euo pipefail

cd "${SLURM_SUBMIT_DIR:-.}"
[[ -f cluster/e3.sh && -d mscouple ]] || { echo "submit from the repository root" >&2; exit 1; }
source cluster/env.sh
E3_RUNS="${E3_RUNS:-plain_sized}" bash cluster/e3.sh
