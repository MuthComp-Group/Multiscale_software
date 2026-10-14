#!/usr/bin/env bash
# E0, the static calibration sweep (cluster/e0.sh): the package example
# widened 5x in x and y, at md rank counts chosen by grid shape from the job's
# ceiling down to about a sixth of it (60 48 30 28 24 15 10 here), plus the
# ceiling itself (62, the use-all and static-at-start baseline) and the
# controller's first release probe from it (46), each a static mscouple run
# of 2000 exchanges in four same-count segments, with the DPD peer on one
# A100; then the task's first count again, for its drift.
# One seed per array task (run orders descending, ascending and shuffled);
# the three tasks go to cluster/results/e0_<array job id>/seed0..2. About
# 1.5-2 h per task once it starts. Needs the builds of job_build.slurm.
#
# Afterwards, on the copy: python3 cluster/e0_report.py cluster/results/e0_<A>
# (all seeds together; each seed's own report.txt covers that seed only, and a
# task ended by its time limit or a preemption writes none). A preempted task
# is resubmitted into the same directory, keeping its finished runs:
#   sbatch --array=<task> --export=ALL,E0_DIR=cluster/results/e0_<A> cluster/job_e0.slurm
#
# Submit from the repository root. The values below are Palmetto 2's; options
# given to sbatch override them. Comments stay on their own lines: a #SBATCH
# line holds the option alone.
#
#SBATCH --job-name=mscouple-e0
#SBATCH --array=0-2
#SBATCH --nodes=1
# Every core of a 64-core node, the start the elastic runs will have (owner,
# 2026-10-14): one slot for the GPU peer, one for the manager, 62 for md. No
# other job fits beside it; each task still records the node's load outside
# its cores (node_load.jsonl), which shows that.
#SBATCH --ntasks-per-node=64
#SBATCH --cpus-per-task=1
#SBATCH --gpus-per-node=a100:1
#SBATCH --mem=64G
#SBATCH --time=03:30:00
# Owner jobs preempt work1 jobs, which Slurm requeues by default.
#SBATCH --no-requeue
#SBATCH --output=e0-%A_%a.out
#SBATCH --partition=work1
# Palmetto 2: the 64-core 2x A100 type (node0261-0293 and node0370-0421, Xeon
# Platinum 8358, A100 80 GB), where the sizing job 17166672 and the Gate A
# check ran; E0 pins one type (REALLOCATION.md, Hardware venue). The list
# leaves out the 56-core type and the 4x and 8x A100 nodes. Site-specific,
# like the partition; a --nodelist or --exclude on the sbatch command line
# overrides it.
#SBATCH --exclude=node[2087-2120,0497],nodeau[01-02]
##SBATCH --account=CHANGE_ME

set -euo pipefail

cd "${SLURM_SUBMIT_DIR:-.}"
[[ -f cluster/e0.sh && -d mscouple ]] || { echo "submit from the repository root" >&2; exit 1; }
source cluster/env.sh
bash cluster/e0.sh
