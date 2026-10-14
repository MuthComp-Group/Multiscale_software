#!/usr/bin/env bash
# E1, the mechanism smoke (cluster/e1.sh) on the owner's target workload,
# example_couette as written (10,000 exchanges): a fixed schedule 60 -> 32 ->
# 60 md ranks on this node, then 60 -> 126 -> 60 growing through satellite
# jobs (whole idle nodes first, else spare cores of partly used nodes without
# a free GPU). Results in cluster/results/e1_<job id>/, report.txt there.
# About 25 min once it starts; the satellites are extra jobs of a few minutes
# that the run submits and cancels itself. Needs the builds of
# job_build.slurm and ssh into the nodes of one's own jobs (pam_slurm_adopt).
#
# Afterwards, on the copy: python3 cluster/e1_report.py cluster/results/e1_<J>
#
# Submit from the repository root. The values below are Palmetto 2's; options
# given to sbatch override them. Comments stay on their own lines: a #SBATCH
# line holds the option alone.
#
#SBATCH --job-name=mscouple-e1
#SBATCH --nodes=1
# Every core of a 64-core node and one A100, the start the elastic runs have
# (owner, 2026-10-14): one slot for the GPU peer, one for the manager, 62 for
# md.
#SBATCH --ntasks-per-node=64
#SBATCH --cpus-per-task=1
#SBATCH --gpus-per-node=a100:1
#SBATCH --mem=64G
#SBATCH --time=01:00:00
# Owner jobs preempt work1 jobs, which Slurm requeues by default.
#SBATCH --no-requeue
#SBATCH --output=e1-%j.out
# Satellites are submitted to this job's partition.
#SBATCH --partition=work1
# Palmetto 2: the 64-core 2x A100 type, as E0 (REALLOCATION.md, Hardware
# venue). Site-specific, like the partition.
#SBATCH --exclude=node[2087-2120,0497],nodeau[01-02]
##SBATCH --account=CHANGE_ME

set -euo pipefail

cd "${SLURM_SUBMIT_DIR:-.}"
[[ -f cluster/e1.sh && -d mscouple ]] || { echo "submit from the repository root" >&2; exit 1; }
source cluster/env.sh
bash cluster/e1.sh
