#!/usr/bin/env bash
# Static strong-scaling sweep (owner, 2026-10-28): the scripts of SWEEP_INPUTS
# (default example_couette, the workload of E3) as written except their run
# length, SWEEP_EXCHANGES coupled exchanges (default 2000), run by mscouple
# without growth (--no-grow, one segment, as E3's static run) once per md
# rank count of SWEEP_COUNTS (default "8 16 32 62": one 64-core A100 node).
# It measures md's strong scaling with the GPU peer fixed: each count's step,
# md and GPU busy time per exchange (sweep_report.py), the curve the
# controller's model follows during an E3 run.
#
# Counts past one node run in a job of k nodes of the same type (README,
# section 9), each with a GPU (one GPU for the GPU peer and k - 1 CPU-only
# nodes would need a heterogeneous job, which mscouple's allocation does not
# read); A100 nodes are seldom free four at a time, so that job runs on V100
# nodes (job_sweep_v100.slurm). There mpirun places by slot over a hostfile
# of the job's nodes that keeps the first node's last core free for the
# manager (one slot fewer on the first node), as the elastic runs' hostfiles
# do; without it a count spilling past the first node fills that node and
# the manager shares a core with an md rank. Each node's CPU type goes to
# nodes.txt.
#
# Each count is bounded at SWEEP_EXCHANGES x (75 + 6000 / n) ms plus 10
# minutes, three times and more its expected time down to 2 md ranks on the
# V100 nodes' slower cores.
#
# Environment: SWEEP_DIR (default cluster/results/sweep_<job id>),
# SWEEP_COUNTS, SWEEP_EXCHANGES (a multiple of the scripts' run lines over
# their 10,000 exchanges that gives whole steps), SWEEP_INPUTS. A count an
# earlier job with the same SWEEP_DIR finished is kept when the settings
# match (lib_guard_settings, as in e3.sh).
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

exchanges="${SWEEP_EXCHANGES:-2000}"
read -r -a counts <<< "${SWEEP_COUNTS:-8 16 32 62}"
for value in "${exchanges}" "${counts[@]}"; do
    [[ "${value}" =~ ^[0-9]+$ ]] || { echo "sweep.sh: '${value}' is not a whole number (SWEEP_* settings)" >&2; exit 1; }
done
stamp="${SLURM_JOB_ID:-local_$(date +%Y%m%d_%H%M%S)}"
lib_init "${SWEEP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/results/sweep_${stamp}}" sweep
source_dir="$(cd "${SWEEP_INPUTS:-${repo_root}/example_couette}" && pwd)"
[[ -f "${source_dir}/in.md" && -f "${source_dir}/in.dpd" ]] || { log "no in.md and in.dpd in ${source_dir}"; exit 1; }

job_files=(env.txt code_md5.txt git_diff.txt slurm_env.txt scontrol.txt settings.json report.txt nodes.txt
           hostfile inputs.diff)
lib_keep_earlier "${job_files[@]}"
python -c 'import json, sys; json.dump(dict(inputs=sys.argv[1], exchanges=int(sys.argv[2]), counts=[int(c) for c in sys.argv[3:]]), open("'"${out_dir}"'/settings.json", "w"), indent=1)' \
    "${source_dir}" "${exchanges}" "${counts[@]}"
lib_guard_settings "n*" "${job_files[@]}"

# The scripts as written, run for SWEEP_EXCHANGES: each one's single production run line
# scaled from the 10,000 exchanges example_couette runs, the files they read linked (as e3.sh).
run_from="${out_dir}/inputs"
python - "${source_dir}" "${run_from}" "${exchanges}" "${out_dir}/inputs.diff" <<'PY'
import difflib, os, pathlib, re, sys
src, dst, exchanges, diff_path = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
SOURCE_EXCHANGES = 10000
dst.mkdir(parents=True, exist_ok=True)
diff, needed = [], set()
for name in ("in.md", "in.dpd"):
    text = (src / name).read_text()
    runs = list(re.finditer(r"(?m)^(\s*run\s+)(\d+)(\s*)$", text))
    if len(runs) != 1:
        sys.exit(f"sweep.sh: {src / name} has {len(runs)} run lines; expected its one production run")
    steps = int(runs[0].group(2))
    if steps * exchanges % SOURCE_EXCHANGES:
        sys.exit(f"sweep.sh: {name}: run {steps} does not scale to {exchanges} exchanges")
    new = text[:runs[0].start(2)] + str(steps * exchanges // SOURCE_EXCHANGES) + text[runs[0].end(2):]
    (dst / name).write_text(new)
    diff += difflib.unified_diff(text.splitlines(True), new.splitlines(True), str(src / name), str(dst / name))
    for m in re.finditer(r"(?m)^\s*(?:read_data|read_restart|include|molecule\s+\S+)\s+(\S+)", text):
        needed.add(m.group(1))
for name in sorted(needed):
    if "$" in name or "/" in name:
        sys.exit(f"sweep.sh: input '{name}' is not a plain file name beside the scripts; link it by hand")
    if not (src / name).exists():
        sys.exit(f"sweep.sh: {src / name}, read by the scripts, is missing")
    link = dst / name
    if link.is_symlink() or link.exists():
        link.unlink()
    os.symlink(src / name, link)
pathlib.Path(diff_path).write_text("".join(diff))
PY

lib_provenance mscouple/*.py mscouple/src/* "${source_dir#"${repo_root}/"}"/in.* "${run_from}"/in.* cluster/env.sh \
    cluster/lib.sh cluster/sweep.sh cluster/sweep_report.py cluster/e0_report.py cluster/size_report.py \
    cluster/job_sweep.slurm cluster/job_sweep_v100.slurm
lib_load_sampler
trap lib_stop_sampler EXIT

# More than one node: the job's nodes with their slots, one fewer on the first (the manager's core)
host_opts=()
if [[ -n "${SLURM_JOB_NODELIST:-}" ]] && (( $(scontrol show hostnames "${SLURM_JOB_NODELIST}" | wc -l) > 1 )); then
    python - "${out_dir}/hostfile" <<'PY'
import os, subprocess, sys
from mscouple import allocation
names = subprocess.run(["scontrol", "show", "hostnames", os.environ["SLURM_JOB_NODELIST"]],
                       capture_output=True, text=True, check=True).stdout.split()
slots = allocation.batch_nodes()
if len(slots) != len(names):
    sys.exit(f"sweep.sh: {len(names)} nodes but slots for {len(slots)} ({slots})")
pairs = list(zip(names, slots))
# this node (the batch host: the GPU peer's GPU and the manager's core) first, where mpirun starts filling
here = [k for k, (h, _) in enumerate(pairs) if h == os.uname().nodename.split(".")[0]]
if here:
    pairs.insert(0, pairs.pop(here[0]))
pairs[0] = (pairs[0][0], pairs[0][1] - 1)
with open(sys.argv[1], "w") as f:
    f.write("".join(f"{h} slots={n}\n" for h, n in pairs))
PY
    host_opts=(--hostfile "${out_dir}/hostfile")
    slurm_gap
    scontrol show node "${SLURM_JOB_NODELIST}" > "${out_dir}/nodes.txt" 2>&1 || true
elif [[ -n "${SLURM_JOB_NODELIST:-}" ]]; then
    slurm_gap
    scontrol show node "${SLURM_JOB_NODELIST}" > "${out_dir}/nodes.txt" 2>&1 || true
fi

log "sweep: inputs ${source_dir} at ${exchanges} exchanges (inputs.diff); md ranks ${counts[*]}" \
    "${host_opts[*]:+over ${out_dir}/hostfile}"
log "cpu ${cpu_lmp}; gpu ${gpu_lmp}"
# each rank's cores in coupling.log (Open MPI 5 replaced --report-bindings with --display bind)
case "$(mpirun --version 2>/dev/null | head -1)" in
    *"Open MPI) 4."*) bindings=(--report-bindings) ;;
    *"Open MPI)"*)    bindings=(--display bind) ;;
    *)                bindings=() ;;
esac
peers=(-in in.md : -np 1 "${gpu_lmp}" "${gpu_opts[@]}" -in in.dpd)

for n in "${counts[@]}"; do
    bound=$(( exchanges * (75 + 6000 / n) / 1000 + 600 ))
    # one segment: a stop past the run's end, no controller, no pool
    run_mscouple "n${n}" "${bound}" --no-grow --boundaries "$(( 2 * exchanges ))" \
        "${mpi_opts[@]}" "${host_opts[@]}" "${bindings[@]}" -np "${n}" "${cpu_lmp}" "${peers[@]}"
done

lib_stop_sampler
python cluster/sweep_report.py "${out_dir}" | tee "${out_dir}/report.txt"
