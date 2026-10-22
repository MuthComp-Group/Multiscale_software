#!/usr/bin/env bash
# The queue wait of the static jobs E3's growth stands in for (README section
# 8; owner, 2026-10-18, option A: the wait is measured, the run time is taken
# from E3's measured cycles). On the login node, after an E3 job and while no
# E3 job or satellite is pending or running (the probes would compete with
# them):
#
#   bash cluster/queue_survey.sh cluster/results/e3_<J>
#
# One probe job per node count k (QUEUE_NODES; by default 1 and the k a
# static run at the count the auto run ended at needs, k x 64 >= count + 2),
# each asking what that static job would and running nothing: it exits as
# soon as it starts. k = 1 is job_e3.slurm's request (its #SBATCH lines:
# partition, excluded node types, tasks per node, CPUs per task, memory per
# node, no requeue, one A100) with the E3 job's account; it is the request of
# an auto job, whose limit must hold the run should it never grow, and of
# the one-node static run alike. k > 1 is a heterogeneous job: that same
# GPU node, and k - 1 nodes of the same tasks and memory without a GPU on
# the A100 node's InfiniBand (QUEUE_FABRIC, default interconnect_hdr; empty
# for none), all started together. No single Slurm job holds one GPU across
# k nodes (sbatch refuses --gpus below the node count: "--gpus < -N", the
# first survey of 2026-10-19), and Palmetto refuses a QOS the user names, so
# none is passed. Each probe asks the time the static run at k x 64 - 2 md
# ranks needs plus e3.sh's 10 minutes: E3's exchanges at the cycle the auto
# run's controller model gives the count (md(n) = a/n + b fitted to the
# counts it measured, the GPU's time per exchange as a floor). Slurm starts a
# heterogeneous job only in a backfill cycle, all its parts at once; the
# scheduler's settings (scontrol show config) are kept in scheduler.txt.
# Palmetto's submit filter moves the CPU part to the interact partition
# whatever it asks for ("1: Setting partition to interact": a later part
# carries no script, so it passes for an interactive job; survey of
# 2026-10-21); the GPU part stays in work1, and queue_report.py shows the
# pair's partitions as work1+interact. interact is the same nodes in the
# same priority tier with a 12-hour limit, and its partition factor is
# worth at most 1,000 priority points against fair share's 300,000, so the
# CPU part waits about as it would in work1 (2026-10-22). The
# probes compete with one another for the A100 nodes, as two jobs of one
# user would. Slurm removes a probe still pending QUEUE_HOURS (default 24)
# after its submission (--deadline, which Slurm applies as soon as the job
# could no longer end by it, is set that far plus the probe's time limit),
# and queue_report.py counts its wait as at least that long. One Slurm call a minute, as Palmetto asks
# of a script. QUEUE_SBATCH adds sbatch options to every probe (to its GPU
# part).
#
# Then on the login node, at any time and once more when every probe has
# started or been removed (python: the venv's, as below):
#
#   python cluster/queue_report.py cluster/results/queue_<date> cluster/results/e3_<J>
#
# It saves sacct's account of the probes in the survey directory
# (sacct.txt) and prints each one's wait and the time to solution of auto
# against each static job. Copy cluster/results/queue_<date>/ back with the
# E3 results; the report reads the saved sacct.txt on the copy.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[[ $# -eq 1 && -d "$1" ]] || { echo "usage: bash cluster/queue_survey.sh cluster/results/e3_<J>" >&2; exit 2; }
e3_dir="$(cd "$1" && pwd)"
cd "${repo_root}"
[[ -z "${SLURM_JOB_ID:-}" ]] || { echo "queue_survey.sh: run it on the login node, not in a job" >&2; exit 1; }
python="${MSC_VENV:-${HOME}/venvs/mscouple}/bin/python"
[[ -x "${python}" ]] || python=python3
nodes="${QUEUE_NODES:-}"
hours="${QUEUE_HOURS:-24}"
fabric="${QUEUE_FABRIC-interconnect_hdr}"
for value in ${nodes} "${hours}"; do
    [[ "${value}" =~ ^[1-9][0-9]*$ ]] || { echo "queue_survey.sh: '${value}' is not a positive whole number (QUEUE_*)" >&2; exit 1; }
done

last=0
gap() {   # at least 60 s between Slurm calls
    local wait=$(( last + 60 - $(date +%s) ))
    (( wait <= 0 )) || sleep "${wait}"
    last="$(date +%s)"
}

# the E3 job's account and CPUs per node, and per k: md ranks, predicted run (s), time limit (min)
plan="$("${python}" - "${e3_dir}" "${nodes}" <<'PY'
import json, math, pathlib, re, sys
d, nodes = pathlib.Path(sys.argv[1]), sorted({int(k) for k in sys.argv[2].split()})
def need(path):
    if not path.is_file():
        sys.exit("queue_survey.sh: {} is missing".format(path))
    return path.read_text()
exchanges = json.loads(need(d / "settings.json"))["exchanges"]
job = dict(re.findall(r"(\w+)=(\S+)", need(d / "scontrol.txt")))
per_node = int(job["NumCPUs"]) // int(re.match(r"\d+", job["NumNodes"]).group())
fit = gpu = None
for line in need(d / "auto" / "decisions.jsonl").splitlines():
    r = json.loads(line) if line.strip() else {}
    if (r.get("floor_fit") or {}).get("a_ms") is not None and r.get("gpu_active_ms"):
        fit, gpu = r["floor_fit"], r["gpu_active_ms"]
if fit is None:
    sys.exit("queue_survey.sh: the auto run's controller fitted no model (it measured one count): "
             "no run time for other counts")
if not nodes:
    # 1 and the nodes a static run at the auto run's last count needs (the GPU peer and the
    # manager's slot besides its md ranks, as on the job's node)
    final = [r["ranks"]["md"] for r in map(json.loads, filter(str.strip, need(d / "auto" / "segments.jsonl")
             .splitlines())) if not r.get("event") and isinstance((r.get("ranks") or {}).get("md"), int)]
    if not final:
        sys.exit("queue_survey.sh: no segment of the auto run recorded its md ranks")
    nodes = sorted({1, -(-(final[-1] + 2) // per_node)})
print(job.get("Account") or "-", per_node, exchanges, fit["a_ms"], fit["b_ms"], gpu)
for k in nodes:
    ranks = k * per_node - 2
    run_s = exchanges * max(fit["a_ms"] / ranks + fit["b_ms"], gpu) / 1000.0
    print(k, ranks, round(run_s), math.ceil((run_s + 600) / 60))
PY
)"
read -r account per_node exchanges fit_a fit_b gpu_ms <<< "$(head -1 <<< "${plan}")"

# job_e3.slurm's request, less what each probe sets itself: the GPU node, and the options the
# CPU part of a heterogeneous job states itself (--exclude and --mem would carry over from the
# GPU part; stating them again changes nothing)
request=()
cpu_part=()
gpu=""
while read -r option; do
    case "${option}" in
        --job-name=*|--nodes=*|--time=*|--output=*|--account=*|--qos=*) ;;
        --gpus-per-node=*) gpu="${option#--gpus-per-node=}" ;;
        --partition=*|--exclude=*|--ntasks-per-node=*|--cpus-per-task=*|--mem=*)
            request+=("${option}")
            cpu_part+=("${option}") ;;
        *) request+=("${option}") ;;
    esac
done < <(sed -n 's/^#SBATCH \(--[^[:space:]]*\)[[:space:]]*$/\1/p' cluster/job_e3.slurm)
[[ -n "${gpu}" ]] || { echo "queue_survey.sh: no --gpus-per-node line in cluster/job_e3.slurm" >&2; exit 1; }
[[ "${account}" == - ]] || request+=(--account="${account}")
[[ -z "${fabric}" ]] || cpu_part+=(--constraint="${fabric}")
# shellcheck disable=SC2206
extra=(${QUEUE_SBATCH:-})

gap
mine="$(squeue -u "${USER}" -h -o '%i %j %T' | awk '$2 ~ /^mscouple-/' || true)"
if [[ -n "${mine}" && "${QUEUE_FORCE:-0}" != 1 ]]; then
    echo "queue_survey.sh: these mscouple jobs are pending or running, and the probes would compete with them" \
         "(QUEUE_FORCE=1 submits anyway):" >&2
    echo "${mine}" >&2
    exit 1
fi

stamp="$(date +%Y%m%d_%H%M%S)"
out="cluster/results/queue_${stamp}"
mkdir -p "${out}"
exec > >(tee "${out}/survey.txt") 2>&1
echo "queue survey ${stamp} on $(hostname -s) for ${e3_dir}: ${exchanges} exchanges, ${per_node} CPUs per node," \
     "model md(n) = ${fit_a}/n + ${fit_b} ms, GPU ${gpu_ms} ms per exchange; probes removed after ${hours} h"
echo "GPU node: ${request[*]} --nodes=1 --gpus-per-node=${gpu} ${extra[*]}"
echo "CPU nodes (k > 1): ${cpu_part[*]}"
echo "mscouple jobs pending or running at the start: ${mine:-none}"
gap
# how the scheduler starts heterogeneous jobs (bf_hetjob_immediate, bf_hetjob_prio, bf_continue, ...)
scontrol show config 2>&1 | grep -E '^(SLURM_VERSION|SchedulerType|SchedulerParameters|PriorityType|PriorityWeight[A-Za-z]*|PriorityFavorSmall|PriorityMaxAge) ' \
    > "${out}/scheduler.txt" || true

printf '# k\tmd_ranks\tpredicted_run_s\ttime_limit_min\tjob\tsubmitted\n' > "${out}/probes.tsv"
while read -r k ranks run_s limit; do
    args=(sbatch --parsable --job-name="mscouple-queue-${stamp}" "${request[@]}" --nodes=1 --gpus-per-node="${gpu}"
          --time="${limit}" --deadline="now+$(( hours * 60 + limit ))minutes" --output=/dev/null "${extra[@]}")
    if (( k > 1 )); then
        args+=(: "${cpu_part[@]}" --nodes="$(( k - 1 ))")
    fi
    args+=(--wrap=true)
    gap
    echo "k=${k}: ${ranks} md ranks, static run about ${run_s} s, time limit ${limit} min"
    echo "  \$ ${args[*]}"
    if id="$("${args[@]}")" && [[ "${id}" =~ ^[0-9]+ ]]; then
        id="${id%%;*}"
        echo "  job ${id}"
        printf '%s\t%s\t%s\t%s\t%s\t%s\n' "${k}" "${ranks}" "${run_s}" "${limit}" "${id}" \
            "$(date +%Y-%m-%dT%H:%M:%S)" >> "${out}/probes.tsv"
    else
        echo "  sbatch refused it: ${id:-no job id}"
    fi
done < <(tail -n +2 <<< "${plan}")

echo "submitted: ${out}/probes.tsv; cancel the rest with: scancel --name=mscouple-queue-${stamp}"
echo "report:    ${python} cluster/queue_report.py ${out} ${e3_dir#"${repo_root}/"}"
