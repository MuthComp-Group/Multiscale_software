#!/usr/bin/env bash
# Builds both LAMMPS targets on any compute node, with no GPU: the CPU/MPI
# build (lammps/build, once per cluster) and the Kokkos/CUDA build for the GPU
# the runs use (lammps/build_kk_<arch>), named by KOKKOS_ARCH since compiling
# needs no GPU and asking for one only lengthens the wait in the queue. It
# links the fix from mscouple/ into lammps/src, puts the lammps package on
# the path of the venv of cluster/env.sh, and checks the CPU build with
# cluster/check_build.sh; job_check.slurm test-runs the GPU build first, on
# its A100. For a second GPU type, submit again with
# --export=ALL,SKIP_CPU=1,KOKKOS_ARCH=<its arch>.
#
# The first submission also creates that venv, with mpi4py built here against
# the cluster's MPI (cluster/setup_venv.sh). Its Python comes from the
# miniforge3 module on Palmetto 2 (MSC_PYTHON_MODULES in cluster/env.sh), or
# from MSC_PYTHON:  sbatch --export=ALL,MSC_PYTHON=/path/to/python3 ...
#
# Submit from the repository root. The values below are Palmetto 2's; the
# partition, account and GPU syntax are site-specific, and options given to
# sbatch on its command line override them. Comments stay on their own lines:
# a #SBATCH line holds the option alone.
#
#SBATCH --job-name=mscouple-build
#SBATCH --nodes=1
#SBATCH --ntasks=1
# parallel compile jobs: the several hundred sources compile about this many at
# a time; past 32-48 the largest Kokkos files and the links set the time
#SBATCH --cpus-per-task=32
# nvcc on the Kokkos sources needs a few GB per compile job (about 4 GB each)
#SBATCH --mem=128G
#SBATCH --time=02:00:00
# Owner jobs preempt work1 jobs, which Slurm requeues by default.
#SBATCH --no-requeue
#SBATCH --output=build-%j.out
# Palmetto 2's general partition (the sbatch default). Set --account only if
# you are in more than one Palmetto 2 allocation.
#SBATCH --partition=work1
##SBATCH --account=CHANGE_ME

set -euo pipefail

# The Kokkos target: the GPU the runs use (Palmetto 2's A100, compute
# capability 8.0). Another type: --export=ALL,KOKKOS_ARCH=<arch> (PASCAL60,
# VOLTA70, TURING75, AMPERE86, ADA89, HOPPER90).
export KOKKOS_ARCH="${KOKKOS_ARCH:-AMPERE80}"

cd "${SLURM_SUBMIT_DIR:-.}"
[[ -f remake_cluster.sh && -d mscouple ]] || { echo "submit from the repository root" >&2; exit 1; }
# first build: the venv and mpi4py are made here, not on a login node
[[ -f "${MSC_VENV:-${HOME}/venvs/mscouple}/bin/activate" ]] || bash cluster/setup_venv.sh
source cluster/env.sh

echo "host $(hostname), Kokkos target ${KOKKOS_ARCH}$(command -v nvidia-smi >/dev/null 2>&1 &&
      nvidia-smi --query-gpu=name,compute_cap --format=csv,noheader 2>/dev/null | head -1 | sed 's/^/, GPU /')"
echo "mpicxx: $(command -v mpicxx)"; mpicxx --version | head -1
echo "nvcc:   $(command -v nvcc)";   nvcc --version | tail -1
echo "cmake:  $(command -v cmake) $(cmake --version | head -1)"
echo "python: $(command -v python3) $(python3 --version 2>&1)"
echo "g++:    $(command -v g++)"; g++ --version | head -1

BUILD_JOBS="${SLURM_CPUS_PER_TASK:-16}" bash remake_cluster.sh
