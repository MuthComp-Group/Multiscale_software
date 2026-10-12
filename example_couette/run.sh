#!/usr/bin/env bash

set -euo pipefail

export OMP_NUM_THREADS="${OMP_NUM_THREADS:-1}"
export OMP_PROC_BIND="${OMP_PROC_BIND:-spread}"
export OMP_PLACES="${OMP_PLACES:-threads}"

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "${script_dir}/.." && pwd)"
cd "${script_dir}"

cpu_bin="${CPU_BIN:-${repo_root}/lammps/build/lmp}"
# Kokkos fixes one CUDA arch at configure time, so heterogeneous clusters have
# one build_kk_<arch> per GPU type; point KOKKOS_BIN at the one matching the
# GPUs this job was allocated. Defaults to the single-machine build_kk.
kokkos_bin="${KOKKOS_BIN:-${repo_root}/lammps/build_kk/lmp}"

visible_gpus="$(nvidia-smi --list-gpus | wc -l)"
dpd_ranks="${DPD_RANKS:-${visible_gpus}}"
md_ranks="${MD_RANKS:-$((visible_gpus * 10))}"

gpu_run="${GPU_RUN:-1}"

if [[ "${gpu_run}" != "0" ]]; then
    dpd_args=(
        -np "${dpd_ranks}" "${kokkos_bin}"
        -k on g "${dpd_ranks}" t "${OMP_NUM_THREADS}" -sf kk
        -pk kokkos newton on neigh half
        -var run_style_name verlet/kk
        -log dpd.log -in in.dpd
    )
else
    dpd_args=(
        -np "${dpd_ranks}" "${cpu_bin}"
        -var run_style_name verlet
        -log dpd.log -in in.dpd
    )
fi

md_args=(
    -np "${md_ranks}" "${cpu_bin}"
    -var run_style_name verlet
    -log md.log -in in.md
)

# Binding flags are site-specific: some schedulers/MPI stacks reject or
# conflict with --bind-to/--map-by. Override MPIRUN_ARGS to suit the cluster
# (e.g. MPIRUN_ARGS="--bind-to none", or empty to let SLURM do the placement).
read -r -a mpirun_args <<< "${MPIRUN_ARGS:---bind-to core --map-by slot}"

mpirun "${mpirun_args[@]}" "${md_args[@]}" : "${dpd_args[@]}" > coupling.log

