# shellcheck shell=bash
# Site environment of the cluster jobs in this directory. job_build.slurm,
# job_check.slurm and setup_venv.sh source it, so the module names and the
# Python live in one place. The defaults are Palmetto 2's (Clemson); set the
# variables below in the environment for another site.
#
# MSC_MODULES  the modules that provide a C++ compiler, MPI (mpicxx, mpirun),
#              CUDA (nvcc) and, where the system cmake is missing or older
#              than 3.20, CMake; set but empty (MSC_MODULES=) on a machine
#              without modules, such as a desktop. Use one MPI for
#              everything: the LAMMPS builds, mpi4py and the mpirun that
#              mscouple starts. Open MPI: check.sh and the job scripts pass
#              its --bind-to core --map-by slot, and `srun` cannot launch the
#              pair (no MPI_APPNUM).
# MSC_VENV     a Python virtual environment on a filesystem every node sees:
#              mscouple starts each peer with this Python. setup_venv.sh
#              creates it with mpi4py built against the MPI loaded here, and
#              remake_cluster.sh puts the lammps package (lammps/python) on
#              its path.
# MSC_PYTHON_MODULES  modules that setup_venv.sh (the first job_build.slurm
#              only) tries in order for a Python >= 3.8 with headers to make
#              the venv from, when the python3 on PATH is older: Palmetto 2 is
#              Rocky Linux 8, whose python3 is 3.6. The jobs never load them;
#              the venv's Python runs without its module.
# MSC_PYTHON   optional: the full path of that Python, in place of the search.
#
# Each can be set for a job with sbatch --export=ALL,NAME=value; give the
# build and the check job the same MSC_MODULES. The order on a new cluster
# (pre-flight on the login node, build job, check job) is in cluster/README.md.
# Nothing that compiles, installs or tests runs on a login node: Palmetto's RCD
# terminates such processes there, and bars AI assistants such as Claude Code.

# Palmetto 2 per the RCD docs, compiler first; `module list` must keep all
# three. Open MPI 5.0.1, not 4.1.6: growth into satellite jobs needs an mpirun
# that starts daemons on another job's nodes over ssh, and Palmetto's 4.1.6
# has no such launcher (ompi_info: plm isolated and slurm only), while 5.0.1's
# PRRTE has plm ssh (E1 rerun, 2026-10-15). LAMMPS and mpi4py must be built
# against the MPI loaded here. Add a cmake module only if cmake on a compute
# node is missing or older than 3.20.
MSC_MODULES="${MSC_MODULES-gcc/12.3.0 cuda/12.3.0 openmpi/5.0.1}"
MSC_VENV="${MSC_VENV:-${HOME}/venvs/mscouple}"
# RCD documents miniforge3/24.3.0-0 (Python 3.10) and anaconda3/2023.09-0
# (3.11); the unversioned names are each module's default.
MSC_PYTHON_MODULES="${MSC_PYTHON_MODULES-miniforge3/24.3.0-0 miniforge3 anaconda3/2023.09-0 anaconda3}"

if [[ -n "${MSC_MODULES}" ]]; then
    _msc_nounset=0
    if [[ $- == *u* ]]; then _msc_nounset=1; set +u; fi   # site init scripts need not be nounset-clean
    if ! command -v module >/dev/null 2>&1; then   # a non-login batch shell may lack it
        for init in /etc/profile.d/lmod.sh /etc/profile.d/z00_lmod.sh /etc/profile.d/modules.sh \
                    /usr/share/lmod/lmod/init/bash; do
            # shellcheck disable=SC1090
            [[ -f "${init}" ]] && source "${init}" && break
        done
    fi
    if ! command -v module >/dev/null 2>&1; then
        echo "cluster/env.sh: no module command in this shell (no Lmod init script found)" >&2
        return 1 2>/dev/null || exit 1
    fi
    # shellcheck disable=SC2086
    module load ${MSC_MODULES}
    if (( _msc_nounset )); then set -u; fi
fi
# The Kokkos build links libcudart.so dynamically, and CMake leaves the CUDA
# library directory out of the RUNPATH (it is one of nvcc's implicit link
# directories), so the loader finds it only through LD_LIBRARY_PATH, which a
# CUDA module need not set.
if command -v nvcc >/dev/null 2>&1; then
    _msc_cuda_lib="$(cd "$(dirname "$(command -v nvcc)")/../lib64" 2>/dev/null && pwd || true)"
    if [[ -n "${_msc_cuda_lib}" && ":${LD_LIBRARY_PATH:-}:" != *":${_msc_cuda_lib}:"* ]]; then
        export LD_LIBRARY_PATH="${_msc_cuda_lib}${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"
    fi
fi
# The same for the module compiler's libstdc++: a GCC 12 build of LAMMPS needs
# GLIBCXX versions that an older system libstdc++ (Rocky Linux 8: GCC 8) lacks.
# The system compiler's own directory (under /usr/lib) is left out.
if command -v g++ >/dev/null 2>&1; then
    _msc_cxx_lib="$(dirname "$(g++ -print-file-name=libstdc++.so)")"
    if [[ "${_msc_cxx_lib}" != "." && "${_msc_cxx_lib}" != /usr/lib* \
          && ":${LD_LIBRARY_PATH:-}:" != *":${_msc_cxx_lib}:"* ]]; then
        export LD_LIBRARY_PATH="${_msc_cxx_lib}${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"
    fi
fi
if [[ -f "${MSC_VENV}/bin/activate" ]]; then
    # shellcheck disable=SC1091
    source "${MSC_VENV}/bin/activate"
elif [[ "${MSC_SETUP:-0}" != "1" ]]; then
    echo "cluster/env.sh: no virtual environment at ${MSC_VENV}; sbatch cluster/job_build.slurm creates it (cluster/setup_venv.sh)" >&2
    return 1 2>/dev/null || exit 1
fi
export OMP_NUM_THREADS=1
