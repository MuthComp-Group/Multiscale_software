#!/usr/bin/env bash
# One-time: create the Python environment named in cluster/env.sh, with
# mpi4py compiled against the MPI that env.sh loads (a binary wheel would
# bring its own MPI and break the coupled launch). job_build.slurm runs this
# when the venv is missing. By hand, run it only inside an salloc job, never
# on a login node (RCD terminates compiles and package installs there), from
# the repository root: bash cluster/setup_venv.sh
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MSC_SETUP=1 source "${repo_root}/cluster/env.sh"

python_bin="${MSC_PYTHON:-python3}"   # a Python >= 3.8 with venv support and headers
if ! "${python_bin}" - <<'PY'
import os, sys, sysconfig
include = sysconfig.get_paths().get("include") or ""
sys.exit(0 if sys.version_info >= (3, 8) and os.path.isfile(os.path.join(include, "Python.h")) else 1)
PY
then
    echo "setup_venv.sh: ${python_bin} is not a Python >= 3.8 with its headers (Python.h). Set MSC_PYTHON" \
         "to the full path of one, e.g. the python3 of module miniforge3/24.3.0-0 or anaconda3/2023.09-0" \
         "on Palmetto 2 (cluster/env.sh)" >&2
    exit 1
fi
mpicc_path="$(command -v mpicc || true)"
if [[ -z "${mpicc_path}" ]]; then
    echo "setup_venv.sh: no mpicc on PATH: the MPI module of MSC_MODULES (cluster/env.sh) provides it" >&2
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
print("python", sys.version.split()[0], sys.executable)
print("mpi4py", MPI.Get_library_version().splitlines()[0])
EOF
echo "next: sbatch cluster/job_build.slurm"
