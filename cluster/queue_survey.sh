#!/usr/bin/env bash
# The queue wait of the static jobs E3's growth stands in for (README section
# 8; owner, 2026-10-18, option A: the wait is measured, the run time is taken
# from E3's measured cycles). On the login node, after an E3 job and while no
# E3 job or satellite is pending or running (the probes would compete with
# them):
#
#   bash cluster/queue_survey.sh cluster/results/e3_<J>
#
# One probe job per node count k (QUEUE_NODES, default "1 2 3 4 5 6": six
# 64-core nodes hold 374 md ranks): job_e3.slurm's request (its #SBATCH
# lines: partition, excluded node types, tasks per node, CPUs per task,
# memory per node, no requeue) with the E3 job's account and QOS (its
# scontrol.txt), on k nodes with one A100 in all, asking the time the static
# run at k x 64 - 2 md ranks needs plus e3.sh's 10 minutes, and running
# nothing: it exits as soon as it starts. That run time is E3's exchanges at
# the cycle the auto run's controller model gives the count (md(n) = a/n + b
# fitted to the counts it measured, the GPU's time per exchange as a floor).
# k = 1 is the request of an auto job, whose limit must hold the run should
# it never grow, and of the one-node static run alike. Each k-node probe has
# the scheduler gather k nodes, as the static job would, and holds them for
# a moment. Slurm removes a probe still pending after QUEUE_HOURS (default
# 24; --deadline), and queue_report.py counts its wait as at least that
# long. One Slurm call a minute, as Palmetto asks of a script. QUEUE_SBATCH
# adds sbatch options to every probe.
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
nodes="${QUEUE_NODES:-1 2 3 4 5 6}"
hours="${QUEUE_HOURS:-24}"
for value in ${nodes} "${hours}"; do
    [[ "${value}" =~ ^[1-9][0-9]*$ ]] || { echo "queue_survey.sh: '${value}' is not a positive whole number (QUEUE_*)" >&2; exit 1; }
done

last=0
gap() {   # at least 60 s between Slurm calls
    local wait=$(( last + 60 - $(date +%s) ))
    (( wait <= 0 )) || sleep "${wait}"
    last="$(date +%s)"
}

# the E3 job's account, QOS and CPUs per node, and per k: md ranks, predicted run (s), time limit (min)
plan="$("${python}" - "${e3_dir}" "${nodes}" <<'PY'
import json, math, pathlib, re, sys
d, nodes = pathlib.Path(sys.argv[1]), [int(k) for k in sys.argv[2].split()]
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
print(job.get("Account") or "-", job.get("QOS") or "-", per_node, exchanges, fit["a_ms"], fit["b_ms"], gpu)
for k in nodes:
    ranks = k * per_node - 2
    run_s = exchanges * max(fit["a_ms"] / ranks + fit["b_ms"], gpu) / 1000.0
    print(k, ranks, round(run_s), math.ceil((run_s + 600) / 60))
PY
)"
read -r account qos per_node exchanges fit_a fit_b gpu_ms <<< "$(head -1 <<< "${plan}")"

# job_e3.slurm's request, less what each probe sets itself; one A100 in all
request=()
gpu=""
while read -r option; do
    case "${option}" in
        --job-name=*|--nodes=*|--time=*|--output=*|--account=*|--qos=*) ;;
        --gpus-per-node=*) gpu="${option#--gpus-per-node=}" ;;
        *) request+=("${option}") ;;
    esac
done < <(sed -n 's/^#SBATCH \(--[^[:space:]]*\)[[:space:]]*$/\1/p' cluster/job_e3.slurm)
[[ -n "${gpu}" ]] || { echo "queue_survey.sh: no --gpus-per-node line in cluster/job_e3.slurm" >&2; exit 1; }
[[ "${account}" == - ]] || request+=(--account="${account}")
[[ "${qos}" == - ]] || request+=(--qos="${qos}")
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
echo "request: ${request[*]} ${extra[*]}"
echo "mscouple jobs pending or running at the start: ${mine:-none}"

printf '# k\tmd_ranks\tpredicted_run_s\ttime_limit_min\tjob\tsubmitted\n' > "${out}/probes.tsv"
while read -r k ranks run_s limit; do
    if (( k == 1 )); then gpus=(--gpus-per-node="${gpu}"); else gpus=(--gpus="${gpu}"); fi
    args=(sbatch --parsable --job-name="mscouple-queue-${stamp}" "${request[@]}" --nodes="${k}" "${gpus[@]}"
          --time="${limit}" --deadline="now+${hours}hours" --output=/dev/null "${extra[@]}" --wrap=true)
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
