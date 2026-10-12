#!/usr/bin/env bash
# One-time: create the Python environment named in cluster/env.sh, with
# mpi4py compiled against the MPI that env.sh loads (a binary wheel would
# bring its own MPI and break the coupled launch). job_build.slurm runs this
# when the venv is missing. By hand, run it only inside an salloc job, never
# on a login node (RCD terminates compiles and package installs there), from
# the repository root: bash cluster/setup_venv.sh
#
# The venv's Python: MSC_PYTHON when set; else the python3 on PATH when it is
# 3.8 or newer with its headers; else the python3 of the first module of
# MSC_PYTHON_MODULES (cluster/env.sh) that provides one, which on Palmetto 2
# (python3 3.6) is miniforge3's.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MSC_SETUP=1 source "${repo_root}/cluster/env.sh"

mpicc_path="$(command -v mpicc || true)"   # before a Python module can change PATH
if [[ -z "${mpicc_path}" ]]; then
    echo "setup_venv.sh: no mpicc on PATH: the MPI module of MSC_MODULES (cluster/env.sh) provides it" >&2
    exit 1
fi

# python_ok PYTHON: true for a Python >= 3.8 with its headers (mpi4py compiles against them)
python_ok() {
    [[ -n "$1" ]] && "$1" - 2>/dev/null <<'PY'
import os, sys, sysconfig
include = sysconfig.get_paths().get("include") or ""
sys.exit(0 if sys.version_info >= (3, 8) and os.path.isfile(os.path.join(include, "Python.h")) else 1)
PY
}

python_bin="${MSC_PYTHON:-}"
if [[ -z "${python_bin}" ]]; then
    python_bin="$(command -v python3 || true)"
    if ! python_ok "${python_bin}"; then
        python_bin=""
        set +u   # module functions need not be nounset-clean
        for mod in ${MSC_PYTHON_MODULES:-}; do
            if module load "${mod}" >/dev/null 2>&1 && python_ok "$(command -v python3 || true)"; then
                python_bin="$(command -v python3)"
                echo "setup_venv.sh: python3 of module ${mod}"
                break
            fi
        done
        set -u
    fi
fi
if [[ -n "${MSC_PYTHON:-}" ]] && ! python_ok "${python_bin}"; then
    echo "setup_venv.sh: MSC_PYTHON=${MSC_PYTHON} is not a Python >= 3.8 with its headers (Python.h)" >&2
    exit 1
elif ! python_ok "${python_bin}"; then
    echo "setup_venv.sh: no Python >= 3.8 with its headers (Python.h) on PATH or in the modules" \
         "'${MSC_PYTHON_MODULES:-}' (cluster/env.sh). Set MSC_PYTHON to the full path of one, or" \
         "MSC_PYTHON_MODULES to a module that has one (module spider python)" >&2
    exit 1
fi

if [[ ! -f "${MSC_VENV}/bin/activate" ]]; then
    "${python_bin}" -m venv "${MSC_VENV}"
fi
# shellcheck disable=SC1091
source "${MSC_VENV}/bin/activate"
python -m pip install --upgrade pip
MPICC="${mpicc_path}" python -m pip install --no-cache-dir --no-binary=mpi4py "mpi4py>=4,<5"   # lammps/python/lammps/core.py accepts mpi4py 2-4

python - <<'EOF'
import sys
import mpi4py; mpi4py.rc.initialize = False; mpi4py.rc.finalize = False
from mpi4py import MPI
print("python", sys.version.split()[0], sys.executable, "from", sys.base_prefix)
print("mpi4py", MPI.Get_library_version().splitlines()[0])
EOF
echo "venv ready: ${MSC_VENV}"
