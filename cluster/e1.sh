#!/usr/bin/env bash
# E1 (REALLOCATION.md, Minimum cluster experiments): mechanism smoke of the
# owner's target workload, example_couette, its scripts as written (10,000
# exchanges, owner decision 2026-10-14), from one 64-core A100 node:
#
#   fixed  fixed schedule 60 -> 32 -> 60 md ranks on the job's node
#          (--no-grow): relaunches at another count and back, and md's time
#          at 60 and 32 ranks. Segment 0 against segment 2, both at 60,
#          shows whether the first-segment slowdown E0 found reaches this
#          workload.
#   grow   the schedule 60 -> 126 -> 60 with growth on: as soon as the first
#          segment runs, the pool acquires the slots 126 md ranks need, whole
#          idle nodes first, then spare cores of partly used nodes without a
#          free GPU, and holds them idle until the first boundary; at the
#          second the satellites are cancelled. It tests the satellite path
#          (node scan, sbatch, start file, ssh, launch over ssh with Open
#          MPI's prefix) and gives md's time across nodes. A scheduled
#          count lets the satellite take until shortly before its boundary
#          to start, not only the pool's grace period.
#
# Both runs add the binding report to the launch line (each rank's cores in
# coupling.log; --report-bindings, or --display bind with Open MPI 5). After the grow run, the satellites' nodes (scontrol show
# node: CPU type, memory) and Slurm's account of the satellite jobs (sacct:
# submit, start, end, state) are kept beside the runs.
#
# The counts: 60 is the largest grid candidate at or below the ceiling of 62
# for example_couette's box (100.6 x 100.6 x 51 A with a 12 A ghost cutoff:
# lj/cut/coul/cut 10 plus skin 2; 62 = 31x2x1 is not a candidate), 32 about
# half of it, 126 one 64-slot node more (the band candidate above the slots
# held). The manager moves a scheduled count that is not a candidate to one,
# and launches the slots it secured when growth gives fewer than asked.
# Boundaries fall at a third and two thirds of the run. The 2026-10-14 owner
# decision dropped the static two-node reservation from E1.
#
# Environment: E1_DIR (default cluster/results/e1_<job id>), E1_COUNTS
# ("start low high", default "60 32 126"), E1_RUNS (default "fixed grow"),
# E1_EXCHANGES (default 10000, example_couette's run lines: MD run 100000 at
# every 10, DPD run 10000 at every 1) and E1_INPUTS (the directory holding
# in.md and in.dpd, default example_couette; a desktop test points it at a
# shortened copy). The grow run needs a Slurm job; outside one it is
# skipped. A run an earlier job with the same E1_DIR finished is kept when
# the settings match (lib_guard_settings, as in e0.sh); each run is bounded
# at 1500 s, so both fit the job's hour.
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

read -r md_start md_low md_high <<< "${E1_COUNTS:-60 32 126}"   # not lib_ceiling's start
runs="${E1_RUNS:-fixed grow}"
exchanges="${E1_EXCHANGES:-10000}"
for value in "${md_start}" "${md_low}" "${md_high}" "${exchanges}"; do
    [[ "${value}" =~ ^[0-9]+$ ]] || { echo "e1.sh: '${value}' is not a whole number (E1_* settings)" >&2; exit 1; }
done
stamp="${SLURM_JOB_ID:-local_$(date +%Y%m%d_%H%M%S)}"
lib_init "${E1_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/results/e1_${stamp}}" e1
run_from="$(cd "${E1_INPUTS:-${repo_root}/example_couette}" && pwd)"
[[ -f "${run_from}/in.md" && -f "${run_from}/in.dpd" ]] || { log "no in.md and in.dpd in ${run_from}"; exit 1; }
(( exchanges >= 30 )) || { log "E1_EXCHANGES ${exchanges}: too few for two boundaries"; exit 1; }

job_files=(env.txt code_md5.txt git_diff.txt slurm_env.txt scontrol.txt alloc_nogrow.json alloc_grow.json
           settings.json report.txt satellite_nodes.txt satellites.txt)
lib_keep_earlier "${job_files[@]}"
lib_provenance mscouple/*.py mscouple/src/* "${run_from#"${repo_root}/"}"/in.* cluster/env.sh cluster/lib.sh \
    cluster/e1.sh cluster/e1_report.py cluster/e0_report.py cluster/size_report.py cluster/job_e1.slurm
lib_load_sampler
trap lib_stop_sampler EXIT
lib_ceiling
e1_start="$(date +%Y-%m-%dT%H:%M:%S)"     # sacct's window for the satellites

b1=$(( exchanges / 3 ))
b2=$(( 2 * exchanges / 3 ))
python -c 'import json, sys; json.dump(dict(zip(("inputs", "exchanges", "boundaries", "counts", "runs"), (sys.argv[1], int(sys.argv[2]), [int(sys.argv[3]), int(sys.argv[4])], [int(v) for v in sys.argv[5].split()], sys.argv[6].split()))), open(sys.argv[7], "w"), indent=1)' \
    "${run_from}" "${exchanges}" "${b1}" "${b2}" "${md_start} ${md_low} ${md_high}" "${runs}" "${out_dir}/settings.json"
lib_guard_settings "fixed grow" "${job_files[@]}"
log "E1: inputs ${run_from}; ${exchanges} exchanges, boundaries ${b1},${b2}; md ranks ${md_start} -> ${md_low} ->" \
    "${md_start} (fixed) and ${md_start} -> ${md_high} -> ${md_start} (grow); md rank ceiling ${ceiling}, derived" \
    "start ${start} on this job"
log "cpu ${cpu_lmp}; gpu ${gpu_lmp}"
# each rank's cores in coupling.log, the md ranks on a satellite included (Open MPI 5
# replaced --report-bindings with --display bind)
case "$(mpirun --version 2>/dev/null | head -1)" in
    *"Open MPI) 4."*) bindings=(--report-bindings) ;;
    *"Open MPI)"*)    bindings=(--display bind) ;;
    *)                bindings=() ;;
esac
launch=("${mpi_opts[@]}" "${bindings[@]}" -np "${md_start}" "${cpu_lmp}" -in in.md
        : -np 1 "${gpu_lmp}" "${gpu_opts[@]}" -in in.dpd)

# satellite_record: after the grow run, the nodes its hostfiles named beyond this job's
# (CPU type, memory) and Slurm's account of its satellite jobs (submit, start, end, state;
# sacct's Reason leaves out Priority and Resources, so a satellite that pended on those shows
# None there: its pending reason is the manager's squeue line in the report)
satellite_record() {
    [[ -d "${out_dir}/grow" ]] || return 0
    local hosts
    hosts="$(cat "${out_dir}"/grow/hosts.seg* 2>/dev/null | awk '{print $1}' | sort -u |
             grep -vxF -f <(scontrol show hostnames "${SLURM_JOB_NODELIST}" 2>/dev/null) | paste -sd, - || true)"
    if [[ -n "${hosts}" ]]; then
        slurm_gap
        scontrol show node "${hosts}" > "${out_dir}/satellite_nodes.txt" 2>&1 || true
    fi
    slurm_gap
    sacct -X -P --name="mscouple-${SLURM_JOB_ID}" -S "${e1_start}" \
        -o JobID,State,Submit,Start,End,Elapsed,NodeList,AllocCPUS,Reason > "${out_dir}/satellites.txt" 2>&1 || true
}

for run in ${runs}; do
    case "${run}" in
        fixed)
            run_mscouple fixed 1500 --no-grow --boundaries "${b1},${b2}" --ranks-at "${b1}=${md_low},${b2}=${md_start}" \
                "${launch[@]}" ;;
        grow)
            if [[ -z "${SLURM_JOB_ID:-}" ]]; then
                log "grow: skipped outside a Slurm job (satellites need the scheduler)"
                continue
            fi
            # a grow run an earlier job finished is kept (run_mscouple); its snapshot and
            # satellite records belong to that job, so none is taken here
            fresh=1
            if [[ "$(cat "${out_dir}/grow.rc" 2>/dev/null)" == 0 ]] && run_finished "${out_dir}/grow"; then
                fresh=0
            fi
            if (( fresh )); then
                # what the pool offers right before the run: whole idle nodes and spare cores
                slurm_gap
                python -m mscouple.allocation --fixed-ranks 1 > "${out_dir}/alloc_grow.json" || true
            fi
            run_mscouple grow 1500 --boundaries "${b1},${b2}" --ranks-at "${b1}=${md_high},${b2}=${md_start}" \
                "${launch[@]}"
            if (( fresh )); then
                satellite_record
            fi ;;
        *)
            log "unknown run '${run}' in E1_RUNS" ;;
    esac
done

lib_stop_sampler
python cluster/e1_report.py "${out_dir}" | tee "${out_dir}/report.txt"
