#!/usr/bin/env bash
# Gate A cluster checks on every core of one GPU node (cluster/check.sh says
# what each step verifies). Results go to cluster/results/check_<job id>/,
# ending with report.txt (PASS/FAIL per check). About 20-30 minutes; the limit
# leaves room for a first run on unfamiliar hardware. If the job ends before
# report.txt (time limit, preemption), run cluster/check_report.py on that
# directory.
#
# Submit from the repository root, after cluster/job_build.slurm:
#   sbatch cluster/job_check.slurm
#   sbatch --dependency=afterok:<build job id> cluster/job_check.slurm
# A subset:  sbatch --export=ALL,CHECK_ONLY="alloc unit fixed" cluster/job_check.slurm
#
# The values below are Palmetto 2's; the partition, account and GPU syntax are
# site-specific, and options given to sbatch on its command line override
# them. Comments stay on their own lines: a #SBATCH line holds the option alone.
#
#SBATCH --job-name=mscouple-check
#SBATCH --nodes=1
# Every core of the node: mscouple derives its rank counts from these slots.
# Palmetto 2 A100 nodes have 64 (check: sinfo -p work1 -N -o '%N %c %G' | grep a100).
#SBATCH --ntasks-per-node=64
#SBATCH --cpus-per-task=1
# The GPU type job_build.slurm built for (Palmetto 2 A100: AMPERE80).
#SBATCH --gpus-per-node=a100:1
# Palmetto 2 refuses --exclusive (its submit checks); on a 64-core node the 64
# tasks hold every core anyway. The check uses a few GB: 62 small MD ranks, the
# GPU rank and the unit tests.
#SBATCH --mem=64G
#SBATCH --time=02:00:00
# Owner jobs preempt work1 jobs, which Slurm requeues by default; a requeued
# job keeps its id and would rerun into the same check directory.
#SBATCH --no-requeue
#SBATCH --output=check-%j.out
# Palmetto 2's general partition (the sbatch default). Set --account only if
# you are in more than one Palmetto 2 allocation.
#SBATCH --partition=work1
##SBATCH --account=CHANGE_ME

set -euo pipefail

cd "${SLURM_SUBMIT_DIR:-.}"
[[ -f cluster/check.sh && -d mscouple ]] || { echo "submit from the repository root" >&2; exit 1; }
source cluster/env.sh
bash cluster/check.sh
