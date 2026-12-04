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
#   sbatch --time=01:20:00 --constraint="chip_type_6148g&gpu_interconnect_pcie" \
#       --export=ALL,E4_RUNS="auto plain",E4_EXCHANGES=50000,E4_BOUND_MS=40 cluster/job_e4.slurm   # the experiment
#
# The experiment needs E3's 50,000 exchanges: a growth must repay the time the
# satellite acquisition may take, about 6 min on Palmetto 2 until a run has
# measured one (the scheduler's grace period and the ssh checks), and at the
# scripts' 10,000 exchanges the whole run lasts about 4 min (job 22036826
# held at 2 GPUs at every consult; growth needs about 16,800 exchanges).
#
# The wide case (owner, 2026-12-03; cluster/README.md, section 9): 1,275,000
# MD atoms, an exchange every MD step, 20,000 exchanges (the length the paper
# compares E3's wide runs over). The ordinary launch takes 84 ms per exchange
# on two V100s (job 22092456, 28 min). E4_BOUND_MS=150 bounds each run at
# 3,600 s. Growth to 16 GPUs needs seven idle two-GPU nodes besides this one
# (job 22102926 had them: 2 -> 4 -> 8 -> 16 GPUs, 458 s against 1,674 s).
#
#   sbatch --time=02:10:00 --constraint=gpu_interconnect_pcie \
#       --export=ALL,E4_INPUTS=example_couette_wide,E4_RUNS="auto plain",E4_EXCHANGES=20000,E4_BOUND_MS=150 cluster/job_e4.slurm
#
# When no V100 node is idle, the same case on the two-GPU P100 nodes (28
# cores; cluster/README.md, section 9): the options on the command line
# replace the V100 values below, and the Pascal build is made once, on any
# node. Both jobs there so far, 22095741 (node0005) and 22098545 (node0039),
# measured nothing: CUDA did not start on the node (the end of gpus.txt has
# the record; cluster/job_gpu_probe.slurm probes a node). Not before that
# is resolved.
#
#   sbatch --export=ALL,SKIP_CPU=1,KOKKOS_ARCH=PASCAL60 cluster/job_build.slurm   # lammps/build_kk_pascal60
#   sbatch --gpus-per-node=p100:2 --ntasks-per-node=28 --time=02:50:00 \
#       --export=ALL,E4_INPUTS=example_couette_wide,E4_RUNS="auto plain",E4_EXCHANGES=20000,E4_BOUND_MS=200 cluster/job_e4.slurm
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
# (E4_BOUND_MS) and takes about 4 min (24.4 ms per exchange on two V100s).
# The experiment at 50,000 exchanges with E4_BOUND_MS=40 bounds each run at
# 2,600 s and takes 36-46 min; its worst case (setup, auto at its bound plus
# the 2 min kill-after, the satellites' record, plain) is about 76 min, hence
# --time=01:20:00 on its line.
#SBATCH --time=01:00:00
# Owner jobs preempt work1 jobs, which Slurm requeues by default.
#SBATCH --no-requeue
#SBATCH --output=e4-%j.out
# Satellites are submitted to this job's partition.
#SBATCH --partition=work1
# One node class: both E4 base nodes so far (node0026, node0125) were Xeon
# 6148G nodes with two V100-PCIE-16GB (phases 13b and 13c). Without a pin the
# gres request also fits the 6248 / V100-32GB nodes and the 4-, 8- and 16-GPU
# V100 nodes. Palmetto 2 refuses phase features ("Phases cannot be requested"),
# so the pin names the CPU and the GPU link: chip_type_6148g alone also admits
# the 4-GPU NVLink nodes of phase 13a. Given on the experiment's sbatch line;
# without it, auto and plain still share one base node, and satellites still
# come from the base node's class first.
##SBATCH --constraint=chip_type_6148g&gpu_interconnect_pcie
##SBATCH --account=CHANGE_ME

set -euo pipefail

cd "${SLURM_SUBMIT_DIR:-.}"
[[ -f cluster/e4.sh && -d mscouple ]] || { echo "submit from the repository root" >&2; exit 1; }
source cluster/env.sh
bash cluster/e4.sh
