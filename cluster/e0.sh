#!/usr/bin/env bash
# E0 (REALLOCATION.md, Minimum cluster experiments): the static calibration
# sweep, on the package example widened E0_WIDTH times in x and y (default 5:
# md box 100 x 100 x 40 and DPD box 50 x 50 x 45, 25 times the example's
# particles; owner decision 2026-10-13). The sizing job 17166672 put this
# workload's balance count near 25 md ranks on the 64-core A100 nodes (17180458:
# near 19 on the 56-core ones), so one node spans the md-bound side, the
# balance and the rollover past it.
#
# One seed per job (job_e0.slurm runs three as an array). Each md rank count
# is one static mscouple run (--no-grow) of E0_EXCHANGES coupled exchanges,
# cut by fixed boundaries into E0_SEGMENTS segments at the same count: each
# boundary is a relaunch like the controller's, so the variance between
# segments a few minutes apart is measured the way the controller pools it,
# alongside the window scatter and its autocorrelation. Telemetry windows are
# 10 exchanges (--window 10), the window mscouple derives at this workload's
# cycle of 0.2-0.5 s (its floor of 10; the 1 s target alone would give
# fewer). The profile fix samples once, at the first production step, as in
# the sizing job (E0's PROFILES=no). e0_report.py reads one or more seed
# directories.
#
# Counts: E0_COUNTS, or derived from the job's md ceiling by
# e0_report.pick_counts: for targets at 1, 3/4, 1/2, 9/20, 3/8, 1/4 and 1/6 of
# the ceiling, the grid candidate nearest the target among those whose
# sub-domain shape is within mscouple's grid tolerance of the best within 1/8
# of the target: 60 48 30 28 24 15 10 on 64 cores. 9/20 adds a count between
# 1/2 and 3/8, where the sizing put the balance count. The ceiling itself also
# runs, as the use-all and static-at-start baseline (mscouple's derived start
# is the ceiling), and so does the controller's first release probe from it
# (e0_report.probe_count), the count a run from the start measures next. On
# 64 cores they are 62 = 2x31x1 and 46 = 2x23x1, slabs mscouple admits because
# their grids need one ghost swap per dimension. The fits leave both out:
# their residuals are the slabs' md active-service excess, and the report
# also fits the pair alone, as the controller first would. At 62 the GPU peer
# sets the cycle, so the start's wall-time cost is the static-at-start gap.
#
# Order: descending for seeds 0, 3, ..., ascending for 1, 4, ..., shuffled by
# the seed for 2, 5, ... (e0_report.run_order), so a drift over the task
# enters the count differences of the first two seeds with opposite signs.
# The task ends with its first count again (n<n>_repeat), which measures that
# drift over the task.
#
# Environment: E0_DIR (parent directory, default cluster/results/e0_<array job
# id, else job id>; this seed's runs go to its seed<k>), E0_SEED (default the
# array task id, else 0), E0_WIDTH, E0_COUNTS, E0_EXCHANGES (default 2000),
# E0_SEGMENTS (default 4). A run that an earlier job with the same E0_DIR
# finished is kept and an unfinished one is moved aside and run again, so a
# preempted seed is resubmitted with E0_DIR set to its parent. The earlier
# job's provenance then moves to earlier<k>/; a resubmission whose settings
# differ from the earlier job's stops before it runs anything, leaving its own
# files in refused<k>/ and the earlier job's in place.
#
# A job ended by its time limit or a preemption writes no report.txt; run
# cluster/e0_report.py on the copy.
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

width="${E0_WIDTH:-5}"
seed="${E0_SEED:-${SLURM_ARRAY_TASK_ID:-0}}"
exchanges="${E0_EXCHANGES:-2000}"
segments="${E0_SEGMENTS:-4}"
window=10                     # exchanges per telemetry window (--window), mscouple's floor
for value in "${width}" "${seed}" "${exchanges}" "${segments}" ${E0_COUNTS:-}; do
    [[ "${value}" =~ ^[0-9]+$ ]] || { echo "e0.sh: '${value}' is not a whole number (E0_* settings)" >&2; exit 1; }
done
stamp="${SLURM_ARRAY_JOB_ID:-${SLURM_JOB_ID:-local_$(date +%Y%m%d_%H%M%S)}}"
parent="${E0_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/results/e0_${stamp}}"
lib_init "${parent}/seed${seed}" e0
# e0_report.py needs three steady windows per segment after the first
(( width >= 1 && segments >= 1 && exchanges >= 4 * window * segments )) ||
    { log "E0_WIDTH ${width}, E0_SEGMENTS ${segments}, E0_EXCHANGES ${exchanges}: need a width of at least 1" \
          "and $(( 4 * window )) exchanges per segment"; exit 1; }

job_files=(env.txt code_md5.txt git_diff.txt slurm_env.txt scontrol.txt alloc_nogrow.json settings.json report.txt)
lib_keep_earlier "${job_files[@]}"
lib_provenance mscouple/*.py mscouple/src/* mscouple/examples/couette/in.* cluster/env.sh cluster/lib.sh \
    cluster/e0.sh cluster/e0_report.py cluster/size_report.py cluster/job_e0.slurm
lib_load_sampler
trap lib_stop_sampler EXIT
lib_ceiling
baseline=()
probe=0
if [[ -n "${E0_COUNTS:-}" ]]; then
    read -r -a counts <<< "${E0_COUNTS}"
else
    # md's box is 20s x 20s x 40, periodic in x and y (boundary p p f), with
    # ghost cutoff 2.8 (lj/cut 2.5 plus skin 0.3)
    IFS='|' read -r picked base probe < <(python - "${repo_root}/cluster" "${ceiling}" "${start}" "${width}" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import e0_report
ceiling, start, s = (int(v) for v in sys.argv[2:])
picks, baseline, probe = e0_report.pick_counts(ceiling, start, (20.0 * s, 20.0 * s, 40.0), 2.8, (True, True, False))
print(" ".join(map(str, picks)) + "|" + " ".join(map(str, baseline)) + "|" + str(probe or 0))
PY
)
    read -r -a counts <<< "${picked} ${base}"
    read -r -a baseline <<< "${base}"
fi
read -r -a order < <(python - "${repo_root}/cluster" "${seed}" "${counts[@]}" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import e0_report
print(" ".join(map(str, e0_report.run_order(int(sys.argv[2]), [int(c) for c in sys.argv[3:]]))))
PY
)
(( ${#order[@]} )) || { log "no md rank counts (ceiling ${ceiling})"; exit 1; }

steps=$(( exchanges * 10 ))   # md_every = dpd_every = 10 in the example
boundaries=100000000          # past the end: one segment
if (( segments > 1 )); then
    boundaries="$(python -c 'import sys; e, k = int(sys.argv[1]), int(sys.argv[2]); print(",".join(str(e * i // k) for i in range(1, k)))' \
                  "${exchanges}" "${segments}")"
fi
python - "${out_dir}/settings.json" "${width}" "${seed}" "${exchanges}" "${segments}" "${boundaries}" \
    "${window}" "${ceiling}" "${start}" "${counts[*]}" "${baseline[*]:-}" "${probe:-0}" "${order[*]}" <<'PY'
import json, sys
path, width, seed, exchanges, segments, boundaries, window, ceiling, start, counts, baseline, probe, order = sys.argv[1:]
ints = lambda text: [int(v) for v in text.replace(",", " ").split()]
json.dump({"width": int(width), "seed": int(seed), "exchanges": int(exchanges), "segments": int(segments),
           "boundaries": ints(boundaries), "first_window": int(window), "ceiling": int(ceiling),
           "start": int(start), "counts": sorted(ints(counts), reverse=True), "baseline": ints(baseline),
           "probe": int(probe) or None, "order": ints(order), "repeat": ints(order)[0]}, open(path, "w"), indent=1)
PY
# A resubmission keeps finished runs only when they ran the same sweep: the
# reference is the newest settings.json an earlier job left (one that died
# before writing its own has none), and runs with no reference are refused.
reference=
for (( k = 1; ; k++ )); do
    [[ -d "${out_dir}/earlier${k}" ]] || break
    if [[ -e "${out_dir}/earlier${k}/settings.json" ]]; then
        reference="${out_dir}/earlier${k}/settings.json"
    fi
done
refuse=
if [[ -n "${reference}" ]]; then
    python -c 'import json, sys; sys.exit(0 if json.load(open(sys.argv[1])) == json.load(open(sys.argv[2])) else 1)' \
        "${reference}" "${out_dir}/settings.json" || refuse="settings.json differs from the earlier job's (${reference})"
elif compgen -G "${out_dir}/n[0-9]*" > /dev/null; then
    refuse="runs exist but no earlier settings.json says how they ran"
fi
if [[ -n "${refuse}" ]]; then
    log "${refuse}: nothing run; resubmit with the same settings, or into a new E0_DIR"
    lib_restore_earlier "${job_files[@]}"
    exit 1
fi
log "E0 seed ${seed}: width ${width} (md box $(( 20 * width )) x $(( 20 * width )) x 40, dpd box $(( 10 * width )) x" \
    "$(( 10 * width )) x 45); ${exchanges} exchanges in ${segments} segment(s), boundaries ${boundaries}"
log "md rank ceiling ${ceiling}, derived start ${start}; md ranks in run order ${order[*]}, then ${order[0]} again" \
    "(baseline only: ${baseline[*]:-none}); ${n_gpus} GPU(s) visible"
log "cpu ${cpu_lmp}; gpu ${gpu_lmp}"

common=(-var production_steps "${steps}" -var seed "${seed}" -var profile_samples 1 -var profile_frequency 100000000)

# run_count N NAME: one static run of N md ranks into OUT/NAME
run_count() {
    local n="$1" name="$2"
    if (( n > ceiling )); then
        log "${name}: skipped, above the md ceiling ${ceiling}"
        return 0
    fi
    # Wall bound: three times an estimate from the sizing jobs' per-area rates
    # on the slower 56-core type (ms per exchange per unit of area k: md about
    # 190/n + 2, the GPU peer about 11 + 0.07 n), with the 2000-step
    # equilibration and 15 s per segment.
    local k=$(( width * width ))
    local md_ms=$(( k * (190 + 2 * n) / n ))
    local gpu_ms=$(( k * (1100 + 7 * n) / 100 ))
    local cycle_ms=$(( (md_ms > gpu_ms ? md_ms : gpu_ms) + 10 ))
    local expect=$(( 40 + 2000 * md_ms / 10000 + exchanges * cycle_ms / 1000 + 15 * segments ))
    local bound=$(( 600 + 3 * expect ))
    log "${name}: ${n} md ranks, seed ${seed}; expected about ${expect} s, bound ${bound} s"
    run_mscouple "${name}" "${bound}" --no-grow --boundaries "${boundaries}" --window "${window}" "${mpi_opts[@]}" \
        -np "${n}" "${cpu_lmp}" -in in.md "${common[@]}" -var md_xhi $(( 20 * width )) -var md_yhi $(( 20 * width )) : \
        -np 1 "${gpu_lmp}" "${gpu_opts[@]}" -in in.dpd "${common[@]}" \
            -var dpd_xhi $(( 10 * width )) -var dpd_yhi $(( 10 * width ))
}

for n in "${order[@]}"; do
    run_count "${n}" "n${n}"
done
# the first count again, for the drift over the task
run_count "${order[0]}" "n${order[0]}_repeat"

lib_stop_sampler
python cluster/e0_report.py "${out_dir}" | tee "${out_dir}/report.txt"
