#!/usr/bin/env bash
#
# Cluster build for the MD(CPU) + DPD(GPU) MPMD pair used by example_couette.
#
# The MPMD launch needs BOTH binaries:
#   lammps/build/lmp             -> CPU/MPI, runs in.md
#   lammps/build_kk_<arch>/lmp   -> Kokkos/CUDA, runs in.dpd
#
# Kokkos fixes ONE CUDA architecture at configure time (the bundled Kokkos
# 4.6.2 fatal-errors on multiple Kokkos_ARCH_* GPU flags), so a cluster with
# several GPU types needs this script run once per GPU type. The CPU build is
# arch-independent and only needs to be done once.
#
# Everything machine-specific is an environment override, nothing is baked in:
#   KOKKOS_ARCH   Kokkos GPU arch name (e.g. AMPERE80). Default: autodetected
#                 from the first visible GPU. Autodetection requires a GPU to
#                 be visible, so either run this inside a GPU job or set
#                 KOKKOS_ARCH explicitly on a compute node without one (never
#                 a login node: sites such as Palmetto 2 forbid compiling
#                 there); the GPU build is then not test-run.
#   BUILD_JOBS    parallel compile jobs (default: nproc)
#   CPU_CXX       compiler for the CPU build (default: mpicxx)
#   SKIP_CPU=1    skip the CPU build (already done for this cluster)
#   SKIP_GPU=1    skip the Kokkos/CUDA build
#
# Run after `source cluster/env.sh` (the site modules, and the venv that runs
# `python -m mscouple`, with mpi4py built against this MPI); job_build.slurm
# does this. Both builds are shared libraries (BUILD_SHARED_LIBS=on): under
# mscouple each peer loads the liblammps.so beside its lmp, and the lammps
# Python package is put on the venv's path from lammps/python. Each build is
# then checked with cluster/check_build.sh.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${repo_root}"

build_jobs="${BUILD_JOBS:-$(nproc)}"
cpu_cxx="${CPU_CXX:-mpicxx}"


# --- link fix mui from mscouple/ into lammps/src (idempotent) --------------
python3 mscouple/install.py lammps > /dev/null

# --- resolve the Kokkos GPU architecture -----------------------------------
# Same compute-capability table as the job scripts' binary selection, so the
# directory built here is the one they look for.
if [[ -z "${KOKKOS_ARCH:-}" && "${SKIP_GPU:-0}" != "1" ]]; then
    compute_cap="$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>/dev/null \
                   | head -1 | tr -d ' ' || true)"
    case "${compute_cap}" in
        6.0) KOKKOS_ARCH=PASCAL60 ;;   6.1) KOKKOS_ARCH=PASCAL61 ;;
        7.0) KOKKOS_ARCH=VOLTA70 ;;   7.5) KOKKOS_ARCH=TURING75 ;;
        8.0) KOKKOS_ARCH=AMPERE80 ;;  8.6) KOKKOS_ARCH=AMPERE86 ;;
        8.9) KOKKOS_ARCH=ADA89 ;;     9.0) KOKKOS_ARCH=HOPPER90 ;;
        "")  echo "no GPU visible: run inside a GPU job or set KOKKOS_ARCH (e.g. AMPERE80)" >&2
             exit 1 ;;
        *)   echo "no Kokkos arch for compute capability ${compute_cap}: set KOKKOS_ARCH" >&2
             exit 1 ;;
    esac
fi
KOKKOS_ARCH="${KOKKOS_ARCH:-}"

arch_lc="$(echo "${KOKKOS_ARCH}" | tr '[:upper:]' '[:lower:]')"
kk_build="lammps/build_kk_${arch_lc}"

# --- CPU / MPI build (runs in.md; arch-independent, build once) -------------
# Both configures pin CMAKE_CXX_FLAGS_RELEASE: a cache whose first configure
# failed keeps it empty, and nvcc then compiles host code at -O0.
if [[ "${SKIP_CPU:-0}" != "1" ]]; then
    echo "=== configuring CPU build -> lammps/build ==="
    cmake -S lammps/cmake -B lammps/build \
        -D PKG_MOLECULE=on \
        -D PKG_DPD-BASIC=on \
        -D LAMMPS_EXCEPTIONS=on \
        -D BUILD_SHARED_LIBS=on \
        -D Python_EXECUTABLE="$(command -v python3)" \
        -D CMAKE_BUILD_TYPE=Release \
        -D "CMAKE_CXX_FLAGS_RELEASE=-O3 -DNDEBUG" \
        -D CMAKE_CXX_COMPILER="${cpu_cxx}"
    cmake --build lammps/build -j "${build_jobs}"
fi

# --- Kokkos / CUDA build (runs in.dpd; one directory per GPU arch) ----------
# Kokkos calls the CUDA driver API, so liblammps.so needs libcuda.so.1, which
# comes with the NVIDIA driver, not with the toolkit; nodes without a GPU may
# lack it (Palmetto 2's CPU nodes do: build job 18708275). liblammps.so links
# against the toolkit's stub, but linking lmp looks the library up by its
# soname, libcuda.so.1, a name no file in the stub directory has, so that
# link fails on such a node. lmp therefore links against the stub under that
# name, on every node (-rpath-link serves the link only); at run time the GPU
# node's driver library loads.
if [[ "${SKIP_GPU:-0}" != "1" ]]; then
    echo "=== configuring CUDA build (${KOKKOS_ARCH}) -> ${kk_build} ==="
    exe_link=""
    cuda_stubs="$(cd "$(dirname "$(command -v nvcc)")/../lib64/stubs" 2>/dev/null && pwd || true)"
    if [[ -n "${cuda_stubs}" && -f "${cuda_stubs}/libcuda.so" ]]; then
        mkdir -p "${kk_build}/cuda_stub"
        ln -sf "${cuda_stubs}/libcuda.so" "${kk_build}/cuda_stub/libcuda.so.1"
        exe_link="-Wl,-rpath-link,${repo_root}/${kk_build}/cuda_stub"
        echo "lmp links libcuda.so.1 against the stub ${cuda_stubs}/libcuda.so"
    fi
    cmake -S lammps/cmake -B "${kk_build}" \
        -D PKG_KOKKOS=on \
        -D PKG_MOLECULE=on \
        -D PKG_DPD-BASIC=on \
        -D LAMMPS_EXCEPTIONS=on \
        -D BUILD_SHARED_LIBS=on \
        -D CMAKE_BUILD_TYPE=Release \
        -D "CMAKE_CXX_FLAGS_RELEASE=-O3 -DNDEBUG" \
        -D "CMAKE_EXE_LINKER_FLAGS_RELEASE=${exe_link}" \
        -D Kokkos_ENABLE_CUDA=ON \
        -D "Kokkos_ARCH_${KOKKOS_ARCH}=ON" \
        -D Kokkos_ENABLE_OPENMP=ON \
        -D CMAKE_CXX_COMPILER="${repo_root}/lammps/lib/kokkos/bin/nvcc_wrapper"
    cmake --build "${kk_build}" -j "${build_jobs}"
fi

# --- lammps Python module (last: nothing above depends on it) ---------------
# mscouple and its tests open each peer's liblammps.so by path, so the module
# needs no copy of a library: register the source package in the active venv.
# Unlike `--target install-python` this needs no PyPI access on the build node
# (that target pip-installs pip/build/wheel/setuptools into a fresh venv) and
# never goes stale after a rebuild. A lammps wheel already installed in the
# venv (as on the desktop) stays and takes precedence over this path.
if [[ "${SKIP_CPU:-0}" != "1" ]]; then
    [[ -n "${VIRTUAL_ENV:-}" ]] || { echo "no active venv: source cluster/env.sh" >&2; exit 1; }
    site_dir="$(python3 -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
    echo "${repo_root}/lammps/python" > "${site_dir}/lammps-source.pth"
fi

# --- check each build the way mscouple uses it --------------------------------
# The GPU build is test-run only on a node whose GPU set its arch above.
[[ "${SKIP_CPU:-0}" == "1" ]] || bash cluster/check_build.sh lammps/build
if [[ "${SKIP_GPU:-0}" != "1" && -n "${compute_cap:-}" ]]; then
    bash cluster/check_build.sh "${kk_build}" -k on g 1 t 1 -sf kk
fi

echo
echo "done."
echo "  CPU binary: ${repo_root}/lammps/build/lmp"
[[ -n "${KOKKOS_ARCH}" ]] && echo "  GPU binary: ${repo_root}/${kk_build}/lmp"
echo "  check with: sbatch cluster/job_check.slurm"
python3 -c "import lammps, mpi4py" 2>/dev/null \
    || echo "  note: $(command -v python3) cannot import lammps and mpi4py (bash cluster/setup_venv.sh)"
