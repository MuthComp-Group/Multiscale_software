#!/usr/bin/env bash
# Does CUDA start on this GPU node, and at which layer does it stop if not?
# One node per job, a few minutes. E4 job 22095741 landed on node0005 (two
# P100s): nvidia-smi listed both GPUs, and the ordinary launch and mscouple
# alike failed in Kokkos's first CUDA call (cudaGetDeviceCount: unknown
# error). The record tells a fault of the node (the driver library alone
# fails) from one of this stack on the node type (the driver passes, Kokkos
# fails), and probing several nodes tells one node from its whole type:
#
#   for n in node0005 node0009 node0017; do sbatch --nodelist=$n cluster/job_gpu_probe.slurm; done
#   sbatch --gpus-per-node=v100:2 cluster/job_gpu_probe.slurm    # a control on a type that runs; may wait for free GPUs
#
# Each job writes cluster/results/gpu_probe/<node>_<job id>.txt: lib_cuda_probe
# (cluster/lib.sh: the GPUs' modes, device files, the kernel's device numbers
# and modules, the driver library alone, the toolkit runtime, the driver
# library after MPI_Init), then Kokkos through the library as mscouple opens
# it (cluster/check_build.sh) and the executable with one rank per GPU on an
# empty input, as the ordinary launch starts it. When the driver library
# fails, <node>_<job id>.strace beside the record is the system-call trace of
# that start. The last line is the result, with each test's CUDA return code,
# repeated in gpuprobe.log:
#
#   cat cluster/results/gpu_probe/gpuprobe.log
#
# gres_used_<job id>.txt lists the GPUs in use on every GPU node of the
# partition at that time: how many partly used nodes have every GPU free.
#
# Submit from the repository root, after the Kokkos build for the node's GPU
# (cluster/job_build.slurm). The values below are Palmetto 2's two-GPU P100
# nodes; options on the sbatch line replace them. Comments stay on their own
# lines: a #SBATCH line holds the option alone.
#
#SBATCH --job-name=mscouple-gpuprobe
#SBATCH --nodes=1
# one core per GPU rank of the last test
#SBATCH --ntasks-per-node=2
#SBATCH --cpus-per-task=1
#SBATCH --gpus-per-node=p100:2
#SBATCH --mem=8G
#SBATCH --time=00:10:00
#SBATCH --no-requeue
#SBATCH --output=gpuprobe-%j.out
#SBATCH --partition=work1
##SBATCH --account=CHANGE_ME

set -euo pipefail

cd "${SLURM_SUBMIT_DIR:-.}"
[[ -f cluster/lib.sh && -d mscouple ]] || { echo "submit from the repository root" >&2; exit 1; }
source cluster/env.sh
source cluster/lib.sh
lib_init cluster/results/gpu_probe gpuprobe
host="$(hostname -s)"
record="${out_dir}/${host}_${SLURM_JOB_ID:-local}.txt"
build="$(dirname "${gpu_lmp}")"

failed=()
{
    echo "# $(date -Is) job ${SLURM_JOB_ID:-none} on ${host}; build ${build};" \
         "git $(git -C "${repo_root}" rev-parse --short HEAD 2>/dev/null || echo none)"
    nvidia-smi --query-gpu=name,compute_cap,driver_version --format=csv,noheader 2>&1 || true
    lib_cuda_probe "${record%.txt}.strace" || failed+=("the driver or the runtime")
    echo "## Kokkos through the library, as mscouple opens it, on one GPU (cluster/check_build.sh)"
    timeout 300 bash cluster/check_build.sh "${build}" -k on g 1 t 1 -sf kk || failed+=("Kokkos through the library")
    echo "## the executable as the ordinary launch starts it: one rank per GPU, an empty input"
    timeout 300 mpirun "${mpi_opts[@]}" -np "${n_gpus}" "${gpu_lmp}" -k on g "${n_gpus}" t 1 -sf kk \
        -log none -in /dev/null || failed+=("the executable on ${n_gpus} GPU(s)")
    if (( ${#failed[@]} )); then
        echo "result: FAILED on ${host}: $(IFS=,; echo "${failed[*]}") [$(lib_cuda_probe_results "${record}")]"
    else
        echo "result: CUDA starts on ${host}: every test passed"
    fi
} > "${record}" 2>&1
log "$(tail -n 1 "${record}") ($(basename "${record}"))"

if [[ -n "${SLURM_JOB_PARTITION:-}" ]]; then
    sinfo -p "${SLURM_JOB_PARTITION}" -N -h -O 'NodeList:14,StateCompact:12,CPUsState:16,Memory:10,Gres:32,GresUsed:48' \
        2>/dev/null | grep -i gpu > "${out_dir}/gres_used_${SLURM_JOB_ID}.txt" || true
fi
(( ${#failed[@]} == 0 ))
