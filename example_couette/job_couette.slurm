#!/usr/bin/env bash
#SBATCH --job-name=couette
#SBATCH --nodes=1
#SBATCH --ntasks=21              # 20 MD ranks + 1 DPD rank; must match MD_RANKS+DPD_RANKS below
#SBATCH --cpus-per-task=1
#SBATCH --gres=gpu:1             # site-specific; add a type if the cluster is
                                 # heterogeneous, e.g. --gres=gpu:a100:1
#SBATCH --time=24:00:00
#SBATCH --output=slurm-%j.out
#
# NOTE: partition/account/gres syntax and module names below are site-specific.
# Adjust them for your cluster; nothing here should be treated as portable.
#
#SBATCH --partition=CHANGE_ME
##SBATCH --account=CHANGE_ME

set -euo pipefail

# --- site modules (names vary by cluster) ---
# module load cuda openmpi cmake

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "${script_dir}/.." && pwd)"

# --- pick the Kokkos binary matching the GPU this job was allocated ---------
compute_cap="$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader | head -1 | tr -d ' ')"
case "${compute_cap}" in
    7.0)  arch=volta70 ;;
    7.5)  arch=turing75 ;;
    8.0)  arch=ampere80 ;;
    8.6)  arch=ampere86 ;;
    8.9)  arch=ada89 ;;
    9.0)  arch=hopper90 ;;
    *)    echo "no build for compute capability ${compute_cap}" >&2; exit 1 ;;
esac

export KOKKOS_BIN="${repo_root}/lammps/build_kk_${arch}/lmp"
if [[ ! -x "${KOKKOS_BIN}" ]]; then
    echo "missing ${KOKKOS_BIN}: build it as mscouple/README.md (Install) shows," >&2
    echo "  with -D Kokkos_ARCH_${arch^^}=on into lammps/build_kk_${arch}" >&2
    exit 1
fi

# --- rank layout: 1 DPD rank per GPU, the rest as CPU MD ranks --------------
export DPD_RANKS="${DPD_RANKS:-1}"
export MD_RANKS="${MD_RANKS:-20}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-1}"

# SLURM already pins tasks to cores; extra OpenMPI binding often conflicts.
export MPIRUN_ARGS="${MPIRUN_ARGS:---bind-to none}"

bash "${script_dir}/trun.sh"
