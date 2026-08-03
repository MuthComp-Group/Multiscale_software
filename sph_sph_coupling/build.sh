#!/usr/bin/env bash

set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "${script_dir}/.." && pwd)"

# The default targets the RTX 4090 available on the development machine.
# Override GPU_ARCH for other NVIDIA generations (for example, sm_80).
gpu_arch="${GPU_ARCH:-sm_89}"
jobs="${JOBS:-$(nproc)}"
build_dir="${LAMMPS_GPU_BUILD_DIR:-${repo_root}/lammps/build_gpu}"

cmake -S "${repo_root}/lammps/cmake" -B "${build_dir}" \
    -D PKG_SPH=on \
    -D PKG_DPD-SMOOTH=on \
    -D PKG_GPU=on \
    -D GPU_API=cuda \
    -D GPU_ARCH="${gpu_arch}" \
    -D CUDA_BUILD_MULTIARCH=off \
    -D GPU_PREC=mixed \
    -D PKG_MOLECULE=on \
    -D CMAKE_BUILD_TYPE=Release \
    -D CMAKE_CXX_COMPILER=mpicxx

cmake --build "${build_dir}" -j "${jobs}"

