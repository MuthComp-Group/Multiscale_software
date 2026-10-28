#!/usr/bin/env bash
#SBATCH --job-name=couette-mscouple
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=64     # the GPU node's cores: DPD takes 1, mscouple 1, MD the other 62
#SBATCH --cpus-per-task=1
#SBATCH --gres=gpu:1             # the DPD peer's GPU. Add a type on a mixed cluster, e.g. gpu:a100:1
#SBATCH --time=04:00:00
#SBATCH --output=slurm-%j.out
#
# Runs the unmodified example_couette scripts under mscouple. The job reserves
# only the GPU node. MD starts on 62 of its cores (one stays with mscouple);
# when the model says more ranks shorten the run, mscouple takes whole idle
# nodes of this partition, then spare cores of partly used nodes whose GPUs
# are all in use, through extra jobs that must start within the site's
# backfill time, and cancels them when the ranks are released
# (mscouple/README.md, "Growing into idle nodes"). This
# needs ssh into nodes of your own jobs (pam_slurm_adopt); without it the run
# stays on this node. Nothing below is a tuning parameter: the SBATCH lines
# are the reservation, and the last line is the ordinary MPMD mpirun command
# with `python -m mscouple` in front and `-np auto` for MD.
#
# NOTE: partition/account/gres syntax and module names are site-specific.
#SBATCH --partition=CHANGE_ME
##SBATCH --account=CHANGE_ME

set -euo pipefail

# --- site environment (names vary by cluster) --------------------------------
# module load cuda openmpi
# source ~/venv/bin/activate      # the Python with mpi4py and the lammps module

# Submit from this directory: cd example_couette && sbatch job_mscouple.slurm
cd "${SLURM_SUBMIT_DIR:-.}"
[[ -f in.md && -f in.dpd ]] || { echo "submit from example_couette/" >&2; exit 1; }
repo_root="$(cd .. && pwd)"
export OMP_NUM_THREADS=1

# --- the Kokkos build for this node's GPU, one per arch (mscouple/README.md, Install)
case "$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader | head -1 | tr -d ' ')" in
    7.0) arch=volta70 ;;   7.5) arch=turing75 ;;
    8.0) arch=ampere80 ;;  8.6) arch=ampere86 ;;
    8.9) arch=ada89 ;;     9.0) arch=hopper90 ;;
    *)   echo "no Kokkos build mapping for this GPU" >&2; exit 1 ;;
esac
gpu_lmp="${repo_root}/lammps/build_kk_${arch}/lmp"
[[ -x "${gpu_lmp}" ]] || gpu_lmp="${repo_root}/lammps/build_kk/lmp"   # single-arch build

# Dry run: print the slots, the SLURM growth pool and the MD rank ceiling and
# start mscouple would derive in this job, without launching or submitting
# anything; compare with `scontrol show job -d`. Uncomment to check a new site:
# PYTHONPATH="${repo_root}" python -m mscouple.allocation --fixed-ranks 1

# The run directory must be on a filesystem every node sees (the submit
# directory normally is): restarts written by one launch are read by the next.
# `python -m mscouple` after `pip install ./mscouple`; the path form needs no install.
python "${repo_root}/mscouple" --run-dir "results_mscouple_${SLURM_JOB_ID}" --bind-to core --map-by slot \
    -np auto "${repo_root}/lammps/build/lmp" -in in.md : \
    -np 1 "${gpu_lmp}" -k on g 1 t 1 -sf kk -pk kokkos newton on neigh half -in in.dpd
