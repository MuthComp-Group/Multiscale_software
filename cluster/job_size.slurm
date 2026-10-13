#!/usr/bin/env bash
# E0 sizing (cluster/size.sh): the package example's Couette channel widened
# 10x, 4x and 1x in x and y, each width at three md rank counts derived from
# the slots (60, 30 and 15 on a whole 64-core node) with the DPD peer on one
# GPU, as static mscouple runs, plus the lever runs (the DPD peer alone with
# and without its host-side styles; on two GPUs too when the job has two; one
# coupled run in mode mean). size_report.py turns the result into the balance
# count per width, its limit as the width grows, and what each lever would do
# to it. Needs the builds of job_build.slurm.
#
# If the job ends before writing results/size_<job id>/report.txt (time limit,
# preemption), run  python3 cluster/size_report.py cluster/results/size_<job id>
# on a copy; it needs only the standard library.
#
# Submit from the repository root. The values below are Palmetto 2's, as in
# job_check.slurm; options given to sbatch override them. Comments stay on
# their own lines: a #SBATCH line holds the option alone.
#
#SBATCH --job-name=mscouple-size
#SBATCH --nodes=1
# Every core of a 64-core node (Palmetto 2 refuses --exclusive): one slot for
# the GPU peer, one for the manager, the rest for md. When whole nodes are
# scarce, fewer work: sbatch --ntasks-per-node=40 --mem=32G ... (md counts
# 36, 18 and 9; the node may then be shared and may be the 56-core type).
#SBATCH --ntasks-per-node=64
#SBATCH --cpus-per-task=1
# One A100 for the coupled runs. Two free GPUs on one node are much rarer
# than one; sbatch --gpus-per-node=a100:2 ... adds the 2-GPU lever runs.
#SBATCH --gpus-per-node=a100:1
#SBATCH --mem=64G
# about 1 h of runs (the widest first); each run has its own bound in size.sh
#SBATCH --time=02:00:00
# Owner jobs preempt work1 jobs, which Slurm requeues by default.
#SBATCH --no-requeue
#SBATCH --output=size-%j.out
#SBATCH --partition=work1
# Palmetto 2: stay on the 64-core 2x A100 node type E0 uses. node0497 has
# 4 A100s and nodeau01-02 have 8 with 128 cores; the 56-core type cannot take
# 64 tasks. Site-specific, like the partition; a --nodelist or --exclude on
# the sbatch command line overrides it.
#SBATCH --exclude=node0497,nodeau01,nodeau02
##SBATCH --account=CHANGE_ME

set -euo pipefail

cd "${SLURM_SUBMIT_DIR:-.}"
[[ -f cluster/size.sh && -d mscouple ]] || { echo "submit from the repository root" >&2; exit 1; }
source cluster/env.sh
bash cluster/size.sh
