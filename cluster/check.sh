#!/usr/bin/env bash
# Gate A cluster checks (REALLOCATION.md, Plan): what the desktop could not
# verify, on one GPU node of the cluster. job_check.slurm runs this inside its
# job; it also runs on the desktop (without the scontrol comparison) as a test
# of this script. Every result goes to CHECK_DIR, and check_report.py turns it
# into PASS/FAIL lines at the end.
#
#   env     tool versions and the md5 of the code that runs (provenance)
#   alloc   P0.9: python -m mscouple.allocation against scontrol show job -d
#   unit    the unit tests, LammpsStopTests on this cluster's CPU build (P0.1b)
#   fixed   P0.8 + P0.1b: --no-grow fixed schedule n1 -> n2 -> n3, both stops
#           agreed through the coupling, transition costs (P0.7) on this node
#   static  the E0 recipe: --no-grow, --boundaries past the end, one segment
#   auto    the product loop under --no-grow: derived start, null relaunch,
#           controller, a probe at a 120 s safety boundary
#   resume  P0.5: SIGUSR1 to the manager once md reaches cycle 1000 of 3000,
#           then the same command again continues the run from its last
#           verified checkpoint
#
# Environment: CHECK_DIR (default cluster/results/check_<job id or date>),
# CHECK_ONLY (a space-separated subset of the steps above), RESUME_WAIT_S (the
# longest wait in seconds for md cycle 1000 before the resume step signals
# anyway, default 900). Developer options of mscouple are used here on
# purpose; none is a user setting.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${repo_root}"

stamp="${SLURM_JOB_ID:-local_$(date +%Y%m%d_%H%M%S)}"
check_dir="${CHECK_DIR:-${repo_root}/cluster/results/check_${stamp}}"
mkdir -p "${check_dir}"
check_dir="$(cd "${check_dir}" && pwd)"
steps="${CHECK_ONLY:-env alloc unit fixed static auto resume}"
want() { [[ " ${steps} " == *" $1 "* ]]; }
export PYTHONPATH="${repo_root}${PYTHONPATH:+:${PYTHONPATH}}"
export OMP_NUM_THREADS=1
log() { echo "[check $(date +%H:%M:%S)] $*" | tee -a "${check_dir}/check.log"; }

# --- the two executables: CPU build, and the Kokkos build for this GPU -------
cpu_lmp="${repo_root}/lammps/build/lmp"
case "$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>/dev/null | head -1 | tr -d ' ' || true)" in
    6.0) arch=pascal60 ;;   6.1) arch=pascal61 ;;
    7.0) arch=volta70 ;;   7.5) arch=turing75 ;;
    8.0) arch=ampere80 ;;  8.6) arch=ampere86 ;;
    8.9) arch=ada89 ;;     9.0) arch=hopper90 ;;
    *)   arch=none ;;
esac
gpu_lmp="${repo_root}/lammps/build_kk_${arch}/lmp"
[[ -x "${gpu_lmp}" || -n "${SLURM_JOB_ID:-}" ]] || gpu_lmp="${repo_root}/lammps/build_kk/lmp"   # desktop single-arch build; never inside a job
for exe in "${cpu_lmp}" "${gpu_lmp}"; do
    [[ -x "${exe}" ]] || { log "missing executable ${exe}: build first (cluster/job_build.slurm)"; exit 1; }
done
gpu_opts=(-k on g 1 t 1 -sf kk -pk kokkos newton on neigh half)
mpi_opts=(--bind-to core --map-by slot)
log "check directory ${check_dir}; steps: ${steps}"
log "cpu ${cpu_lmp}; gpu ${gpu_lmp}"
# job_build.slurm compiles on a node without a GPU, so the GPU build is test-run here
# first: a driver or architecture mismatch shows before any coupled run
if [[ "${arch}" != none ]]; then
    bash cluster/check_build.sh "$(dirname "${gpu_lmp}")" -k on g 1 t 1 -sf kk 2>&1 | tee -a "${check_dir}/check.log"
fi

# --- env: versions and code provenance --------------------------------------
if want env; then
    {
        echo "date:    $(date -Is)"
        echo "host:    $(hostname)"
        echo "job:     ${SLURM_JOB_ID:-none}"
        echo "repo:    ${repo_root}"
        echo "git:     $(git -C "${repo_root}" rev-parse HEAD 2>/dev/null || echo none)"
        echo "dirty:   $(git -C "${repo_root}" status --porcelain --untracked-files=no 2>/dev/null | wc -l) tracked files modified"
        echo "python:  $(command -v python) $(python --version 2>&1)"
        echo "mpirun:  $(command -v mpirun)"
        mpirun --version 2>&1 | head -1
        echo "cpu lmp: ${cpu_lmp}"
        echo "gpu lmp: ${gpu_lmp}"
        nvidia-smi --query-gpu=name,compute_cap,driver_version --format=csv,noheader
        lscpu | grep -E '^(Model name|Socket\(s\)|Core\(s\) per socket|Thread\(s\) per core|CPU\(s\)|NUMA node\(s\))'
        python -c "import lammps, mpi4py; mpi4py.rc.initialize = False; mpi4py.rc.finalize = False; from mpi4py import MPI; print('lammps module:', lammps.__file__); print('mpi4py:', MPI.Get_library_version().splitlines()[0])"
    } > "${check_dir}/env.txt" 2>&1 || true
    md5sum mscouple/*.py mscouple/src/* lammps/src/fix_mui.* \
        remake_cluster.sh cluster/*.sh cluster/*.slurm cluster/*.py > "${check_dir}/code_md5.txt"
    git -C "${repo_root}" diff > "${check_dir}/git_diff.txt" 2>/dev/null || true
    log "env recorded"
fi

# --- alloc: what mscouple derives, and what SLURM says it granted ------------
python -m mscouple.allocation --fixed-ranks 1 --no-grow > "${check_dir}/alloc_nogrow.json"
if [[ -n "${SLURM_JOB_ID:-}" ]]; then   # every step: it also tells check_report.py the check ran in a job
    env | grep '^SLURM_' | sort > "${check_dir}/slurm_env.txt"
fi
if want alloc; then
    python -m mscouple.allocation --fixed-ranks 1 > "${check_dir}/alloc_grow.json" 2> "${check_dir}/alloc_grow.err" || true
    if [[ -n "${SLURM_JOB_ID:-}" ]]; then
        scontrol show job -d "${SLURM_JOB_ID}" > "${check_dir}/scontrol.txt" 2>&1 || true
    fi
    log "allocation dry runs written"
fi
read -r ceiling start < <(python -c "import json, sys; d = json.load(open(sys.argv[1])); print(d['ceiling'], d['start'])" \
                          "${check_dir}/alloc_nogrow.json")
# Fixed-schedule counts from the ceiling: the largest power of two at most half
# of it, its half, then about three quarters of the ceiling (62 -> 16, 8, 46;
# 7 -> 2, 1, 5). The manager moves a scheduled count that is not a grid
# candidate of the box to the one below it and logs it (46 -> 45 on the
# example's box); check_report.py expects the count it logs.
n1=1; while (( n1 * 2 <= ceiling / 2 )); do n1=$(( n1 * 2 )); done
(( n1 >= 2 )) || n1=2
n2=$(( n1 / 2 ))
n3=$(( ceiling * 3 / 4 )); (( n3 > n1 )) || n3=$(( n1 + 1 < ceiling ? n1 + 1 : ceiling ))
log "ceiling ${ceiling}, derived start ${start}; fixed schedule ${n1} -> ${n2} -> ${n3}"
printf '{"ceiling": %d, "start": %d, "n1": %d, "n2": %d, "n3": %d}\n' \
    "${ceiling}" "${start}" "${n1}" "${n2}" "${n3}" > "${check_dir}/counts.json"

# --- unit: the suite, with the real fix in LammpsStopTests --------------------
if want unit; then
    log "unit tests"
    rc=0
    python -m unittest discover -s mscouple/tests -v > "${check_dir}/unittest.txt" 2>&1 || rc=$?
    echo "${rc}" > "${check_dir}/unittest.rc"
    log "unit tests rc ${rc}: $(tail -1 "${check_dir}/unittest.txt")"
fi

# --- the mscouple runs, on the package example -------------------------------
cd "${repo_root}/mscouple/examples/couette"

# run NAME STEPS [mscouple options...]: one mscouple launch of the example pair
# with production_steps STEPS (empty: the scripts' default), into CHECK_DIR/NAME.
run() {
    local name="$1" steps_var="$2"; shift 2
    local vars=()
    [[ -n "${steps_var}" ]] && vars=(-var production_steps "${steps_var}")
    local rc=0
    python -m mscouple --run-dir "${check_dir}/${name}" "$@" "${mpi_opts[@]}" \
        -np "${np_md}" "${cpu_lmp}" -in in.md "${vars[@]}" : \
        -np 1 "${gpu_lmp}" "${gpu_opts[@]}" -in in.dpd "${vars[@]}" \
        >> "${check_dir}/${name}.out" 2>&1 || rc=$?
    echo "${rc}" >> "${check_dir}/${name}.rc"
    return 0
}

if want fixed; then
    log "fixed: ${n1} -> ${n2} at cycle 10 -> ${n3} at cycle 30, 100 exchanges"
    np_md="${n1}" run fixed 1000 --no-grow --boundaries 10,30 --ranks-at "10=${n2},30=${n3}" --window 5
    log "fixed rc $(tail -1 "${check_dir}/fixed.rc")"
fi

if want static; then
    log "static: -np auto, --boundaries past the end (one segment), 600 exchanges"
    np_md=auto run static "" --no-grow --boundaries 100000
    log "static rc $(tail -1 "${check_dir}/static.rc")"
fi

if want auto; then
    log "auto: -np auto, controller on, safety boundaries every 120 s, 10000 exchanges"
    np_md=auto run auto 100000 --no-grow --safety-interval 120
    log "auto rc $(tail -1 "${check_dir}/auto.rc")"
fi

# md_cycle: the largest cycle the md peer of the resume run has reported in its
# segments' status files (a file that cannot be read counts as 0).
md_cycle() {
    python -c 'import glob, json, sys
cycles = [0]
for path in glob.glob(sys.argv[1] + "/seg*/md.status.json"):
    try:
        cycles.append(int(json.load(open(path)).get("cycle") or 0))
    except Exception:
        pass
print(max(cycles))' "${check_dir}/resume" 2>/dev/null || echo 0
}

if want resume; then
    resume_wait="${RESUME_WAIT_S:-900}"
    log "resume: -np ${n1}, SIGUSR1 to the manager at md cycle 1000 (waiting at most ${resume_wait} s)," \
        "then the same command again"
    np_md="${n1}" run resume 30000 --no-grow &
    # The manager is the python process started by run(); signal it alone (a
    # signal to the whole process group would also reach mpirun and the peers).
    manager_pid=""
    for _ in $(seq 20); do
        manager_pid="$(pgrep -n -f -- "-m mscouple --run-dir ${check_dir}/resume" || true)"
        [[ -n "${manager_pid}" ]] && break
        sleep 0.5
    done
    echo "${manager_pid}" > "${check_dir}/resume.pid"
    # Signal on progress, not after a fixed time: the manager acts on the signal
    # only after the segment's first window, and a run that reaches its end
    # before a stop fits finishes instead of checkpointing.
    cycle=0
    for _ in $(seq "${resume_wait}"); do
        [[ -n "${manager_pid}" ]] && kill -0 "${manager_pid}" 2>/dev/null || break
        cycle="$(md_cycle)"
        (( cycle < 1000 )) || break
        sleep 1
    done
    if [[ -n "${manager_pid}" ]] && kill -USR1 "${manager_pid}" 2>/dev/null; then
        log "resume: SIGUSR1 sent to ${manager_pid} at md cycle ${cycle}"
    else
        log "resume: no manager to signal (it ended before md cycle 1000, or was not found); continuation not tested"
    fi
    wait
    cp "${check_dir}/resume/run.json" "${check_dir}/resume.run1.json" 2>/dev/null || true
    log "resume: first launch rc $(tail -1 "${check_dir}/resume.rc"); continuing"
    np_md="${n1}" run resume 30000 --no-grow
    log "resume: second launch rc $(tail -1 "${check_dir}/resume.rc")"
fi

cd "${repo_root}"
python cluster/check_report.py "${check_dir}" | tee "${check_dir}/report.txt"
