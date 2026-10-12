#!/usr/bin/env bash

set -euo pipefail

export OMP_NUM_THREADS="${OMP_NUM_THREADS:-1}"
export OMP_PROC_BIND="${OMP_PROC_BIND:-spread}"
export OMP_PLACES="${OMP_PLACES:-threads}"

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "${script_dir}/.." && pwd)"
cd "${script_dir}"

cpu_bin="${repo_root}/lammps/build/lmp"
kokkos_bin="${repo_root}/lammps/build_kk/lmp"

nevery="${NEVERY:-5}"
profile_samples="${PROFILE_SAMPLES:-1000}"
profile_frequency="${PROFILE_FREQUENCY:-5000}"
dpd_particle_density="${DPD_PARTICLE_DENSITY:-1.0}"
md_particle_density="${MD_PARTICLE_DENSITY:-0.2}"

visible_gpus="$(nvidia-smi --list-gpus | wc -l)"
dpd_ranks="${DPD_RANKS:-${visible_gpus}}"
md_ranks="${MD_RANKS:-$((visible_gpus * 20))}"

dpd_common_args=(
    -var dpd_every "${nevery}"
    -var profile_samples "${profile_samples}"
    -var profile_frequency "${profile_frequency}"
    -var particle_density "${dpd_particle_density}"
)
if [[ "${dpd_ranks}" ]]; then
    dpd_args=(
        -np "${dpd_ranks}" "${kokkos_bin}"
        -k on g "${dpd_ranks}" t "${OMP_NUM_THREADS}" -sf kk
        -pk kokkos newton on neigh half
        -var run_style_name verlet/kk
        "${dpd_common_args[@]}"
        -log dpd.log -in in.dpd
    )
else
    dpd_args=(
        -np "${dpd_ranks}" "${cpu_bin}"
        -var run_style_name verlet
        "${dpd_common_args[@]}"
        -log dpd.log -in in.dpd
    )
fi

md_args=(
    -np "${md_ranks}" "${cpu_bin}"
    -var md_every "${nevery}"
    -var profile_samples "${profile_samples}"
    -var profile_frequency "${profile_frequency}"
    -var particle_density "${md_particle_density}"
    -var run_style_name verlet
    -log md.log -in in.md
)

mpirun --bind-to core --map-by slot "${md_args[@]}" : "${dpd_args[@]}" > coupling.log

