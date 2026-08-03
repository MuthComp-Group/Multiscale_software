#!/usr/bin/env bash

set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "${script_dir}/.." && pwd)"
output_dir="${OUTPUT_DIR:-${script_dir}/results/test}"
cpu_ranks="${CPU_RANKS:-4}"
gpu_ranks="${GPU_RANKS:-1}"
lammps_bin="${LAMMPS_GPU_BIN:-${repo_root}/lammps/build_gpu/lmp}"

for value in "${cpu_ranks}" "${gpu_ranks}"; do
    [[ "${value}" =~ ^[1-9][0-9]*$ ]] || {
        echo "CPU_RANKS and GPU_RANKS must be positive integers" >&2
        exit 2
    }
done

if [[ "${output_dir}" != /* ]]; then
    output_dir="${script_dir}/${output_dir}"
fi
mkdir -p "${output_dir}"
output_dir="$(cd "${output_dir}" && pwd)"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-1}"


printf "CPU-SPH/GPU-SPH ideal Couette run -> %s\n" "${output_dir}"
mpirun --bind-to core --map-by slot \
    -np "${cpu_ranks}" "${lammps_bin}" \
        -var dump_file "${output_dir}/velocity_cpu.dump" \
        -log "${output_dir}/cpu.log" -in "${script_dir}/in.cpu" : \
    -np "${gpu_ranks}" "${lammps_bin}" -pk gpu "${gpu_ranks}" neigh yes \
        -var dump_file "${output_dir}/velocity_gpu.dump" \
        -log "${output_dir}/gpu.log" -in "${script_dir}/in.gpu" \
    > "${output_dir}/coupling.log"


printf "Completed. Run artifacts are in %s\n" "${output_dir}"
