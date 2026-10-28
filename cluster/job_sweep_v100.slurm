#!/usr/bin/env bash
# The static strong-scaling sweep (cluster/sweep.sh) on Palmetto 2's 40-core
# V100 nodes (owner, 2026-10-28: four A100 nodes are seldom free at once):
# example_couette at 2,000 exchanges, one static mscouple run per md rank
# count, by default 2, 4, 8, 16 and 32 on this one node (about an hour by
# estimate, 2 ranks about half of it). The GPU peer runs on one V100, from the
# Kokkos build lammps/build_kk_volta70; build it once first (no GPU needed):
#
#   sbatch --export=ALL,SKIP_CPU=1,KOKKOS_ARCH=VOLTA70 cluster/job_build.slurm
#
# Past one node, this file on four nodes (158 md slots: 39 on the first, whose
# last core stays the manager's, and 40 on each other), with 32 again to join
# the two jobs:
#
#   sbatch --nodes=4 --time=00:45:00 \
#       --export=ALL,SWEEP_COUNTS="32 64 128",SWEEP_EXCHANGES=5000 cluster/job_sweep_v100.slurm
#
# Give both the same --constraint=chip_type_<type>, so the curve has one CPU
# type (cluster/README.md, section 9, lists the V100 nodes' types with sinfo).
# Results in cluster/results/sweep_<job id>/, report.txt there.
#
# Afterwards, on the copy:
#   python3 cluster/sweep_report.py cluster/results/sweep_<J1> cluster/results/sweep_<J4>
#
# Submit from the repository root. The values below are Palmetto 2's; options
# given to sbatch override them. Comments stay on their own lines: a #SBATCH
# line holds the option alone.
#
#SBATCH --job-name=mscouple-sweep
#SBATCH --nodes=1
# Every core of a 40-core V100 node: one slot for the GPU peer, one for the
# manager, up to 38 for md.
#SBATCH --ntasks-per-node=40
#SBATCH --cpus-per-task=1
#SBATCH --gpus-per-node=v100:1
#SBATCH --mem=64G
# The default counts take about an hour (an estimate: V100 nodes have not run
# this workload); each is bounded at 2,000 exchanges x (75 + 6000 / n) ms plus
# 10 min (sweep.sh).
#SBATCH --time=02:00:00
# Owner jobs preempt work1 jobs, which Slurm requeues by default.
#SBATCH --no-requeue
#SBATCH --output=sweep-%j.out
#SBATCH --partition=work1
##SBATCH --account=CHANGE_ME

set -euo pipefail

cd "${SLURM_SUBMIT_DIR:-.}"
[[ -f cluster/sweep.sh && -d mscouple ]] || { echo "submit from the repository root" >&2; exit 1; }
source cluster/env.sh
export SWEEP_COUNTS="${SWEEP_COUNTS:-2 4 8 16 32}"
bash cluster/sweep.sh
