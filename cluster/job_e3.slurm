#!/usr/bin/env bash
# E3, the final goal (cluster/e3.sh): example_couette at 50,000 exchanges
# (its scripts with only the run lines scaled), first as the user runs it,
# -np auto with growth on, the controller choosing every count and growing
# into idle nodes while it pays; then the count -np auto starts at (62) on
# this node for the whole run as the one-node baseline. Results in
# cluster/results/e3_<job id>/, report.txt there. The baseline takes about
# 43 min. The auto run starts at the derived 62 md ranks; emulated with
# E1's calibration and prompt satellites (2026-10-16) it reached 374 in
# about 16 min, or stopped at 242 when md drifted early as in E1; the first
# job (17472144), whose whole idle nodes never started, grew to 126. The
# satellites are extra jobs the run submits and cancels itself. Needs the
# builds of job_build.slurm (Open MPI 5.0.1) and ssh into the nodes of one's
# own jobs (pam_slurm_adopt). cluster/e3_preflight.sh on the login node
# checks the site first (optional; its sbatch --test-only lines show whether
# Palmetto accepts the satellites' --time-min).
#
# Afterwards, on the copy: python3 cluster/e3_report.py cluster/results/e3_<J>
#
# Submit from the repository root. The values below are Palmetto 2's; options
# given to sbatch override them. Comments stay on their own lines: a #SBATCH
# line holds the option alone.
#
#SBATCH --job-name=mscouple-e3
#SBATCH --nodes=1
# Every core of a 64-core node and one A100, the start the elastic runs have
# (owner, 2026-10-14): one slot for the GPU peer, one for the manager, 62 for
# md.
#SBATCH --ntasks-per-node=64
#SBATCH --cpus-per-task=1
#SBATCH --gpus-per-node=a100:1
#SBATCH --mem=64G
# Both runs at their bound (75 ms per exchange plus 10 min each) still fit.
#SBATCH --time=02:45:00
# Owner jobs preempt work1 jobs, which Slurm requeues by default.
#SBATCH --no-requeue
#SBATCH --output=e3-%j.out
# Satellites are submitted to this job's partition.
#SBATCH --partition=work1
# Palmetto 2: the 64-core 2x A100 type, as E0 and E1 (REALLOCATION.md,
# Hardware venue). Site-specific, like the partition.
#SBATCH --exclude=node[2087-2120,0497],nodeau[01-02]
##SBATCH --account=CHANGE_ME

set -euo pipefail

cd "${SLURM_SUBMIT_DIR:-.}"
[[ -f cluster/e3.sh && -d mscouple ]] || { echo "submit from the repository root" >&2; exit 1; }
source cluster/env.sh
bash cluster/e3.sh
