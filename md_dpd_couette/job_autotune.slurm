#!/usr/bin/env bash
#SBATCH --job-name=autotune-couette
#SBATCH --nodes=1
#SBATCH --ntasks=100              # MAX total ranks any probe may use (CPU MD + DPD).
                                 # Must be >= the largest rank count you want probed,
                                 # plus 1 for the DPD peer. 25 => probes up to 24 MD ranks.
#SBATCH --cpus-per-task=1
#SBATCH --gres=gpu:1             # site-specific; add a type on heterogeneous clusters,
                                 # e.g. --gres=gpu:a100:1
#SBATCH --exclusive              # REQUIRED. This job measures wall time per MUI exchange;
                                 # a shared node makes every number meaningless.
#SBATCH --time=04:00:00
#SBATCH --output=autotune-%j.out
#
# NOTE: partition/account/gres syntax and module names are site-specific.
# Adjust them for your cluster; nothing here is portable.
#
#SBATCH --partition=CHANGE_ME
##SBATCH --account=CHANGE_ME
#
# ---------------------------------------------------------------------------
# Runs autotune.py on md_dpd_couette inside a single GPU node allocation.
#
#   sbatch job_autotune.slurm                            # model-based pick (~6 probes)
#   TUNE_MODE=sweep sbatch job_autotune.slurm            # full measured sweep
#   TUNE_MODE=sweep RANKS=1,2,4,8,16,24 sbatch job_autotune.slurm
#
# sbatch exports your environment by default, so case knobs set before
# submitting reach the job unchanged:
#
#   DPD_NUMBER_DENSITY=0.3 sbatch job_autotune.slurm                  # 1/10 DPD particles
#   MD_XHI=80 MD_YHI=50 DPD_XHI=40 DPD_YHI=25 sbatch job_autotune.slurm   # 10x system
#   DPD_EVERY=2 DPD_TIMESTEP=0.0125 sbatch job_autotune.slurm         # 1/5 DPD steps
# ---------------------------------------------------------------------------

set -euo pipefail

# --- site modules (names vary by cluster) ----------------------------------
# module load cuda openmpi cmake

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "${script_dir}/.." && pwd)"
cd "${repo_root}"

# --- knobs -----------------------------------------------------------------
TUNE_MODE="${TUNE_MODE:-model}"             # model | sweep. NOT "MODE" --
                                            # run.sh already uses MODE for the
                                            # coupling mode (atom|mean).
RANKS="${RANKS:-auto}"                      # sweep only; 'auto' = adaptive search
CYCLES="${CYCLES:-300}"                     # measured coupled exchanges per probe
EQUIL_CYCLES="${EQUIL_CYCLES:-200}"         # uncoupled equilibration per probe
REPETITIONS="${REPETITIONS:-2}"
SCOUT_RANKS="${SCOUT_RANKS:-4}"
export DPD_RANKS="${DPD_RANKS:-1}"          # one DPD rank per GPU
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-1}"

# --- pick the Kokkos binary matching the GPU this job was allocated ---------
compute_cap="$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader | head -1 | tr -d ' ')"
case "${compute_cap}" in
    7.0) arch=volta70 ;;   7.5) arch=turing75 ;;
    8.0) arch=ampere80 ;;  8.6) arch=ampere86 ;;
    8.9) arch=ada89 ;;     9.0) arch=hopper90 ;;
    *)   echo "no build mapping for compute capability ${compute_cap}" >&2; exit 1 ;;
esac

export CPU_BIN="${CPU_BIN:-${repo_root}/lammps/build/lmp}"
if [[ -x "${repo_root}/lammps/build_kk_${arch}/lmp" ]]; then
    export KOKKOS_BIN="${repo_root}/lammps/build_kk_${arch}/lmp"
elif [[ -x "${repo_root}/lammps/build_kk/lmp" ]]; then
    export KOKKOS_BIN="${repo_root}/lammps/build_kk/lmp"   # single-arch build
else
    echo "missing Kokkos binary for ${arch}; build it with:" >&2
    echo "  KOKKOS_ARCH=${arch^^} SKIP_CPU=1 bash ${repo_root}/remake_cluster.sh" >&2
    exit 1
fi
[[ -x "${CPU_BIN}" ]] || { echo "missing CPU binary ${CPU_BIN}" >&2; exit 1; }

# --- rank binding ----------------------------------------------------------
# Binding is not a detail: measured locally, unbound ranks ran ~98x slower than
# bound ones. Default lets OpenMPI bind, which is correct when mpirun owns the
# allocation. If your site's mpirun defers to SLURM for placement, instead use
#   export MPIRUN_ARGS="--bind-to none"
# and confirm with the preflight below that the number is sane.
export MPIRUN_ARGS="${MPIRUN_ARGS:---bind-to core --map-by slot}"

# --- rank budget -----------------------------------------------------------
# autotune's own default is 32, which counts logical CPUs and will plan probes
# that mpirun cannot launch ("not enough slots"). Take it from the allocation.
max_total_ranks="${SLURM_NTASKS:-$(nproc)}"

out="${repo_root}/md_dpd_couette/results/autotune_${SLURM_JOB_ID:-manual}"

echo "=============================================================="
echo " node          : $(hostname)"
echo " gpu           : ${compute_cap} -> ${arch}"
echo " cpu binary    : ${CPU_BIN}"
echo " kokkos binary : ${KOKKOS_BIN}"
echo " mpirun args   : ${MPIRUN_ARGS}"
echo " rank budget   : ${max_total_ranks} (CPU + DPD)"
echo " mode          : ${TUNE_MODE}"
echo " output        : ${out}"
echo "=============================================================="

# --- preflight: catch a broken binding before burning the allocation -------
# A 4-rank, 30-exchange coupled probe. Compare the printed ms/exchange against
# what you get interactively; an order-of-magnitude gap means binding is wrong.
echo "--- preflight ---"
pf="${out}/preflight"
pf_exchanges=30
CYCLES="${pf_exchanges}" EQUIL_CYCLES=0 WARMUP_CYCLES=0 PROFILES=no \
MONITOR=no THERMO_CYCLES=1000000 MD_RANKS=4 OUTPUT_DIR="${pf}" \
    bash "${script_dir}/run.sh" > /dev/null
# "Loop time of <s> on <p> procs for <n> steps with <a> atoms" -- take the last
# section that actually ran steps, so this does not depend on MD_EVERY.
awk -v ex="${pf_exchanges}" '
    /Loop time of/ && $9 > 0 { t=$4; procs=$6; atoms=$12 }
    END {
        if (t == 0) { print "  preflight: could not parse md.log"; exit 1 }
        printf "  preflight: %.2f ms/exchange on %d MD ranks (%d atoms)\n", t*1000/ex, procs, atoms
    }' "${pf}/md.log"
echo "--- preflight done ---"
echo

# --- the tuning run --------------------------------------------------------
args=(--case md_dpd_couette
      --cycles "${CYCLES}"
      --equil-cycles "${EQUIL_CYCLES}"
      --repetitions "${REPETITIONS}"
      --gpu-ranks "${DPD_RANKS}"
      --max-total-ranks "${max_total_ranks}"
      --output "${out}")

if [[ "${TUNE_MODE}" == model ]]; then
    args+=(--model --scout-ranks "${SCOUT_RANKS}")
else
    args+=(--ranks "${RANKS}")
fi

python3 autotune.py "${args[@]}"

echo
echo "report: ${out}/report.md"
