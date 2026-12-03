#!/usr/bin/env bash
# E0 sizing (REALLOCATION.md, E0): how each peer's per-exchange work grows
# when the package example's Couette channel is widened, on one GPU node, and
# what the GPU peer's work is made of. job_size.slurm runs this inside its
# job; it also runs on the desktop with small widths and counts as a test of
# this script.
#
# The channel is widened in x and y by a factor s on both peers (MD box
# 20s x 20s, DPD box 10s x 10s in its own units, so the shared frame still
# matches); z, the ownership split, the MUI regions and every physical setting
# stay as the example has them, so the area and both particle counts grow by
# s^2. Each (s, n) is one static mscouple run (the E0 recipe: --no-grow,
# --boundaries past the end) with n md ranks, a fixed number of coupled
# exchanges, and the profile fix sampling only once, at the first production
# step (E0 times the same setting). size_report.py fits md's active service
# to a/n + b and the GPU peer's to g0 + g1 n per width, and prints the
# balance count and its limit as the width grows. Widening raises both peers'
# work with the particle count, so that limit may lie below one node; the
# lever runs price what could raise it, in the same allocation:
#
#   dpd_w<s>_g<G>_<variant>  the DPD peer alone (cluster/size_dpd.in, plain
#       mpirun, no coupling) on G GPUs: "full" as coupled (buffer reservoir,
#       profile fix as above), "nobuffer" without the reservoir's dynamic
#       group and atom-style addforce (the host-side styles with no Kokkos
#       version), "bare" without either, "profiles" with the example's own
#       profile sampling; at the widest and second width, 2 GPUs at the widest
#       when the job has two
#   w<s>_n<n>_mean  the coupled run in mode mean on both peers, widest width
#
# Order: the widest width, the second, the lever runs, then the rest, so a job
# cut short keeps what the extrapolation and the levers need (width 1 is
# close to the Gate A check). Each run has a wall bound of about three times
# its expected length; inside a job, mscouple starts (each queries squeue
# once) are kept 60 s apart, as Palmetto asks of repeated Slurm calls.
#
# Environment: SIZE_DIR (default cluster/results/size_<job id or date>),
# SIZE_WIDTHS (lateral factors s, widest first, default "10 4 1"),
# SIZE_COUNTS (md ranks; default: the job's md ceiling, about half and about a
# quarter of it, each moved down to a grid candidate of every width's box, so
# 60 30 15 on a 64-core node and 36 18 9 on 40 cores),
# SIZE_EXCHANGES (coupled exchanges per run, default 300), SIZE_LEVERS (0
# skips the lever runs).
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${repo_root}"

stamp="${SLURM_JOB_ID:-local_$(date +%Y%m%d_%H%M%S)}"
size_dir="${SIZE_DIR:-${repo_root}/cluster/results/size_${stamp}}"
mkdir -p "${size_dir}"
size_dir="$(cd "${size_dir}" && pwd)"
read -r -a widths <<< "${SIZE_WIDTHS:-10 4 1}"
exchanges="${SIZE_EXCHANGES:-300}"
levers="${SIZE_LEVERS:-1}"
export PYTHONPATH="${repo_root}${PYTHONPATH:+:${PYTHONPATH}}"
export OMP_NUM_THREADS=1
log() { echo "[size $(date +%H:%M:%S)] $*" | tee -a "${size_dir}/size.log"; }
# A time limit or preemption still leaves a report of the runs that finished
# (best effort: Slurm kills the job shortly after its SIGTERM).
trap 'python "${repo_root}/cluster/size_report.py" "${size_dir}" > "${size_dir}/report.txt" 2>&1; exit 143' TERM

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
# GPUs this job may use: Slurm names them in CUDA_VISIBLE_DEVICES
if [[ -n "${CUDA_VISIBLE_DEVICES:-}" ]]; then
    IFS=, read -r -a visible <<< "${CUDA_VISIBLE_DEVICES}"; n_gpus="${#visible[@]}"
else
    n_gpus="$(nvidia-smi --list-gpus 2>/dev/null | wc -l)"
fi
gpu_opts=(-k on g 1 t 1 -sf kk -pk kokkos newton on neigh half)
mpi_opts=(--bind-to core --map-by slot)
log "size directory ${size_dir}; widths ${widths[*]}; ${exchanges} exchanges each; ${n_gpus} GPU(s)"
log "cpu ${cpu_lmp}; gpu ${gpu_lmp}"

# Slurm calls (scontrol, squeue at each mscouple start) at least 60 s apart in a job
last_slurm=0
slurm_gap() {
    if [[ -n "${SLURM_JOB_ID:-}" ]]; then
        local wait=$(( last_slurm + 60 - $(date +%s) ))
        (( wait <= 0 )) || sleep "${wait}"
    fi
    last_slurm="$(date +%s)"
}

# --- provenance, as check.sh records it, plus the GPU placement and the flags ---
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
    for exe in "${cpu_lmp}" "${gpu_lmp}"; do
        echo "flags:   $(dirname "${exe}") $(grep -h '^CMAKE_CXX_FLAGS_RELEASE:' "$(dirname "${exe}")/CMakeCache.txt" 2>/dev/null)"
    done
    echo "CUDA_VISIBLE_DEVICES=${CUDA_VISIBLE_DEVICES:-unset}"
    nvidia-smi --query-gpu=name,compute_cap,driver_version --format=csv,noheader
    nvidia-smi --query-gpu=index,pci.bus_id --format=csv,noheader
    nvidia-smi topo -m
    lscpu | grep -E '^(Model name|Socket\(s\)|Core\(s\) per socket|Thread\(s\) per core|CPU\(s\)|NUMA node)'
    python -c "import lammps, mpi4py; mpi4py.rc.initialize = False; mpi4py.rc.finalize = False; from mpi4py import MPI; print('lammps module:', lammps.__file__); print('mpi4py:', MPI.Get_library_version().splitlines()[0])"
} > "${size_dir}/env.txt" 2>&1 || true
# A desktop test on a build without host optimization is a test of the scripts only.
if ! grep -q -- '-O[1-3s]' <(grep -h '^CMAKE_CXX_FLAGS_RELEASE:' "$(dirname "${gpu_lmp}")/CMakeCache.txt" 2>/dev/null); then
    log "warning: $(dirname "${gpu_lmp}") has no -O in CMAKE_CXX_FLAGS_RELEASE (host code -O0): its GPU-peer timings are not representative"
fi
md5sum mscouple/*.py mscouple/src/* mscouple/examples/couette/in.* cluster/env.sh cluster/size* \
    cluster/job_size.slurm > "${size_dir}/code_md5.txt"
git -C "${repo_root}" diff > "${size_dir}/git_diff.txt" 2>/dev/null || true
slurm_gap
if [[ -n "${SLURM_JOB_ID:-}" ]]; then
    env | grep '^SLURM_' | sort > "${size_dir}/slurm_env.txt"
    scontrol show job -d "${SLURM_JOB_ID}" > "${size_dir}/scontrol.txt" 2>&1 || true
fi
python -m mscouple.allocation --fixed-ranks 1 --no-grow > "${size_dir}/alloc_nogrow.json"
read -r ceiling < <(python -c "import json, sys; print(json.load(open(sys.argv[1]))['ceiling'])" \
                    "${size_dir}/alloc_nogrow.json")
if [[ -n "${SIZE_COUNTS:-}" ]]; then
    read -r -a counts <<< "${SIZE_COUNTS}"
else
    # md's box is 20s x 20s x 40 with ghost cutoff 2.8 (lj/cut 2.5 plus skin 0.3)
    read -r -a counts < <(python -c '
import sys
from mscouple import grid
ceiling, widths = int(sys.argv[1]), [int(w) for w in sys.argv[2:]]
good = set(range(1, ceiling + 1))
for s in widths:
    good &= set(grid.candidates(ceiling, (20.0 * s, 20.0 * s, 40.0), 2.8, node_slots=ceiling + 2))
picks = []
for target in (ceiling, ceiling / 2, ceiling / 4):
    below = [c for c in good if c <= target]
    if below and max(below) not in picks:
        picks.append(max(below))
print(" ".join(map(str, picks)))' "${ceiling}" "${widths[@]}")
fi
log "md rank ceiling ${ceiling}; md ranks ${counts[*]}"

# --- the runs ------------------------------------------------------------------
steps=$(( exchanges * 10 ))   # md_every = dpd_every = 10 in the example
# The profile fix samples once, at the first production step, and never again
# (Nfreq beyond the run); E0 times the same setting.
profile_vars=(-var profile_samples 1 -var profile_frequency 100000000)

# coupled NAME S N [extra -var pairs for both peers...]: one static mscouple run
coupled() {
    local name="$1" s="$2" n="$3"; shift 3
    if (( n > ceiling )); then
        log "${name}: skipped, ${n} md ranks is above the ceiling ${ceiling}"
        return 0
    fi
    # expected seconds: setup plus both peers' work, which grows with s^2
    # (md's in proportion to s^2/n); the bound allows three times that
    local expect=$(( 20 + s * s * (3 * n + 140) / (2 * n) ))
    local bound=$(( 300 + 3 * expect ))
    log "${name}: md box $(( 20 * s )) x $(( 20 * s )) x 40, dpd box $(( 10 * s )) x $(( 10 * s )) x 45," \
        "${n} md ranks${*:+, $*}; bound ${bound} s"
    slurm_gap
    local rc=0
    ( cd "${repo_root}/mscouple/examples/couette" &&
      timeout --kill-after=120 "${bound}" \
        python -m mscouple --run-dir "${size_dir}/${name}" --no-grow --boundaries 100000000 "${mpi_opts[@]}" \
            -np "${n}" "${cpu_lmp}" -in in.md -var production_steps "${steps}" "${profile_vars[@]}" "$@" \
                -var md_xhi $(( 20 * s )) -var md_yhi $(( 20 * s )) : \
            -np 1 "${gpu_lmp}" "${gpu_opts[@]}" -in in.dpd -var production_steps "${steps}" "${profile_vars[@]}" "$@" \
                -var dpd_xhi $(( 10 * s )) -var dpd_yhi $(( 10 * s )) ) \
        > "${size_dir}/${name}.out" 2>&1 || rc=$?
    echo "${rc}" > "${size_dir}/${name}.rc"
    log "${name} rc ${rc}$( (( rc != 124 )) || echo ": ended at its bound")"
}

# dpd_only NAME S GPUS [-var pairs...]: the DPD peer alone, plain mpirun
dpd_only() {
    local name="$1" s="$2" g="$3"; shift 3
    local place=(--bind-to core --map-by slot)      # the coupled runs' placement: core 0
    (( g == 1 )) || place=(--bind-to core --map-by ppr:1:socket)
    mkdir -p "${size_dir}/${name}"
    log "${name}: dpd box $(( 10 * s )) x $(( 10 * s )) x 45 alone on ${g} GPU(s)${*:+, $*}"
    local rc=0
    ( cd "${size_dir}/${name}" &&
      timeout --kill-after=60 900 \
        mpirun "${place[@]}" -np "${g}" "${gpu_lmp}" -k on g "${g}" t 1 -sf kk -pk kokkos newton on neigh half \
            -in "${repo_root}/cluster/size_dpd.in" -log log.lammps \
            -var dpd_xhi $(( 10 * s )) -var dpd_yhi $(( 10 * s )) "$@" ) \
        > "${size_dir}/${name}.out" 2>&1 || rc=$?
    echo "${rc}" > "${size_dir}/${name}.rc"
    log "${name} rc ${rc}"
}

lever_runs() {
    local wide="${widths[0]}" second="${widths[1]:-}" s
    for s in ${wide} ${second}; do
        dpd_only "dpd_w${s}_g1_full" "${s}" 1 "${profile_vars[@]}"
        dpd_only "dpd_w${s}_g1_nobuffer" "${s}" 1 -var buffer_on 0 "${profile_vars[@]}"
        dpd_only "dpd_w${s}_g1_bare" "${s}" 1 -var buffer_on 0 -var profile_on 0
    done
    dpd_only "dpd_w${wide}_g1_profiles" "${wide}" 1
    if (( n_gpus >= 2 )); then
        dpd_only "dpd_w${wide}_g2_full" "${wide}" 2 "${profile_vars[@]}"
        dpd_only "dpd_w${wide}_g2_bare" "${wide}" 2 -var buffer_on 0 -var profile_on 0
    else
        log "2-GPU runs skipped: ${n_gpus} GPU visible"
    fi
    coupled "w${wide}_n${counts[0]}_mean" "${wide}" "${counts[0]}" -var coupling_mode mean
}

for i in "${!widths[@]}"; do
    for n in "${counts[@]}"; do
        coupled "w${widths[i]}_n${n}" "${widths[i]}" "${n}"
    done
    if (( levers )) && (( i == 1 || ${#widths[@]} == 1 )); then
        lever_runs
    fi
done

trap - TERM
python cluster/size_report.py "${size_dir}" | tee "${size_dir}/report.txt"
