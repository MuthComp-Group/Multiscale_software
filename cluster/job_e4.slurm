#!/usr/bin/env bash
# E4 (cluster/e4.sh): GPU-node growth. example_couette with MD on the GPUs of
# one V100 node (Kokkos, one rank per GPU) and DPD on its cores; the auto run
# grows MD by whole idle GPU nodes like this one, whose cores go to DPD
# (mscouple/README.md, "Growing a GPU peer over GPU nodes"). The job holds
# every core and every GPU of its node: a satellite is a node like it, and the
# device indices are then the same on every node.
#
# First job, the sizing (default E4_RUNS=plain, 10,000 exchanges): the
# ordinary launch on this node. Its md.log and dpd.log give each peer's time
# per exchange; growth has something to gain only when MD is the slower one.
#
#   sbatch --export=ALL,SKIP_CPU=1,KOKKOS_ARCH=VOLTA70 cluster/job_build.slurm   # lammps/build_kk_volta70, once
#   sbatch cluster/job_e4.slurm                                                  # plain (sizing)
#   sbatch --export=ALL,E4_RUNS="auto plain" cluster/job_e4.slurm                # the experiment
#
# Afterwards, on the copy: cluster/results/e4_<job id>/ (e4.log, gpus.txt, plain/, auto/manager.log).
#
# Submit from the repository root. The values below are Palmetto 2's and must
# be checked against the V100 nodes first (login node):
#   sinfo -p work1 -N -h -o '%N %c %G %t %f' | grep -i v100
# cores per node (--ntasks-per-node), GPUs per node and their gres type
# (--gpus-per-node=<type>:<count>, every GPU of the node), and one CPU type
# among them (--constraint, or --exclude the other kinds). Comments stay on
# their own lines: a #SBATCH line holds the option alone.
#
#SBATCH --job-name=mscouple-e4
#SBATCH --nodes=1
# Every core and every GPU of a 40-core node with two V100s: one core per GPU
# rank, one for the manager, the rest for DPD.
#SBATCH --ntasks-per-node=40
#SBATCH --cpus-per-task=1
#SBATCH --gpus-per-node=v100:2
#SBATCH --mem=64G
# plain at 10,000 exchanges is bounded at 100 ms per exchange plus 10 min
# (E4_BOUND_MS); "auto plain" at 10,000 needs two such bounds.
#SBATCH --time=01:00:00
# Owner jobs preempt work1 jobs, which Slurm requeues by default.
#SBATCH --no-requeue
#SBATCH --output=e4-%j.out
# Satellites are submitted to this job's partition.
#SBATCH --partition=work1
##SBATCH --constraint=CHANGE_ME
##SBATCH --account=CHANGE_ME

set -euo pipefail

cd "${SLURM_SUBMIT_DIR:-.}"
[[ -f cluster/e4.sh && -d mscouple ]] || { echo "submit from the repository root" >&2; exit 1; }
source cluster/env.sh
bash cluster/e4.sh
