#!/usr/bin/env bash
# Verify one LAMMPS build the way mscouple uses it; run from the repository root.
#   bash cluster/check_build.sh lammps/build
#   bash cluster/check_build.sh lammps/build_kk_<arch> -k on g 1 t 1 -sf kk   (on a node of that GPU type)
# Fails on an unresolved shared library, a fix older than the collective stop,
# an executable that cannot start, or a library that cannot be opened by path
# through the lammps module and mpi4py with the styles the example inputs use.
# With -k on g 1 it also initializes the GPU: a driver or architecture mismatch
# shows here instead of in the first coupled run.
set -euo pipefail
dir="${1:?usage: check_build.sh BUILD_DIR [LAMMPS options]}"; shift
lib="${dir}/liblammps.so"
[[ -x "${dir}/lmp" && -f "${lib}" ]] || { echo "${dir}: no lmp or liblammps.so" >&2; exit 1; }
echo "== ${dir}"
if ldd "${dir}/lmp" "${lib}" | grep 'not found'; then
    echo "${dir}: unresolved shared libraries (module environment: cluster/env.sh)" >&2; exit 1
fi
ldd "${lib}" | grep -E 'libstdc\+\+|libmpi\.|libcudart|libgomp' | sed 's/ (0x.*//' | sort -u
# grep -c, not grep -q: under pipefail an early-exiting grep -q makes nm die of SIGPIPE (status 141)
nm -DC "${lib}" | grep -c 'FixMUIMultiscale::push_stop_request' > /dev/null \
    || { echo "${lib}: fix mui/multiscale predates the collective stop (python3 mscouple/install.py lammps, rebuild)" >&2; exit 1; }
mpirun -np 1 "${dir}/lmp" -h > "${dir}/lmp-help.txt"
grep -E '^(Compiler:|MPI v|KOKKOS package API|Kokkos library version)' "${dir}/lmp-help.txt"
mpirun -np 1 python3 - "${lib}" "$@" <<'PY'
import sys
from mpi4py import MPI
from mscouple.driver import open_lammps
lib, opts = sys.argv[1], sys.argv[2:]
lmp = open_lammps(lib, ["-log", "none", "-screen", "none"] + opts, MPI.COMM_WORLD)
need = [("fix", "mui/multiscale"), ("pair", "lj/cut"), ("pair", "dpd"), ("pair", "dpd/tstat"),
        ("atom", "full"), ("bond", "harmonic"), ("angle", "harmonic")]
if "kk" in opts:
    need += [("pair", "dpd/kk"), ("fix", "nve/kk"), ("fix", "setforce/kk"), ("fix", "wall/reflect/kk")]
missing = [f"{c} {n}" for c, n in need if not lmp.has_style(c, n)]
print(lib, lmp.version(), " ".join(lmp.installed_packages), lmp.accelerator_config["KOKKOS"])
print("mpi4py:", MPI.Get_library_version().splitlines()[0])
lmp.close()
lmp.lib.lammps_kokkos_finalize()   # as driver.py does: release the device before exit
sys.exit(f"{lib}: missing styles {missing}" if missing else 0)
PY
