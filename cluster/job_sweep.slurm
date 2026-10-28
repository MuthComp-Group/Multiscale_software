#!/usr/bin/env bash
# The static strong-scaling sweep (cluster/sweep.sh): example_couette at
# 2,000 exchanges, one static mscouple run per md rank count, by default 8,
# 16, 32 and 62 on this one node (about 15 minutes, 8 ranks the longest at
# about 6). Results in cluster/results/sweep_<job id>/, report.txt there.
#
# Past one node (cluster/README.md, section 9): job_sweep_v100.slurm, the
# same script on 40-core V100 nodes, since four A100 nodes are seldom free
# at once.
#
# Afterwards, on the copy: python3 cluster/sweep_report.py cluster/results/sweep_<J>
#
# Submit from the repository root. The values below are Palmetto 2's; options
# given to sbatch override them. Comments stay on their own lines: a #SBATCH
# line holds the option alone.
#
#SBATCH --job-name=mscouple-sweep
#SBATCH --nodes=1
# Every core of a 64-core node and one A100, as E3: one slot for the GPU peer,
# one for the manager, up to 62 for md.
#SBATCH --ntasks-per-node=64
#SBATCH --cpus-per-task=1
#SBATCH --gpus-per-node=a100:1
#SBATCH --mem=64G
# The default counts take about 15 minutes; each is bounded at 2,000
# exchanges x (75 + 6000 / n) ms plus 10 min (sweep.sh).
#SBATCH --time=01:15:00
# Owner jobs preempt work1 jobs, which Slurm requeues by default.
#SBATCH --no-requeue
#SBATCH --output=sweep-%j.out
#SBATCH --partition=work1
# Palmetto 2: the 64-core 2x A100 type, as E3 (REALLOCATION.md, Hardware
# venue). Site-specific, like the partition.
#SBATCH --exclude=node[2087-2120,0497],nodeau[01-02]
##SBATCH --account=CHANGE_ME

set -euo pipefail

cd "${SLURM_SUBMIT_DIR:-.}"
[[ -f cluster/sweep.sh && -d mscouple ]] || { echo "submit from the repository root" >&2; exit 1; }
source cluster/env.sh
bash cluster/sweep.sh
