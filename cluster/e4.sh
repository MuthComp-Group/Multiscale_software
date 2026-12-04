#!/usr/bin/env bash
# E4 (REALLOCATION.md, Status 2026-12-01): GPU-node growth. example_couette with
# the roles of the hardware swapped: MD on the GPUs of one V100 node under
# Kokkos (one rank per GPU), DPD on the node's cores. The base job holds one
# whole GPU node (every core and every GPU); the auto run grows the MD peer by
# whole idle GPU nodes like it, whose cores go to the DPD peer. The scripts are
# copied into the result directory with only their production run line scaled
# (inputs/, inputs.diff) and the data they read linked, as in E3.
# E4_INPUTS=example_couette_wide runs the wide case the same way (owner,
# 2026-12-03): example_couette's 51,000 atoms leave two V100s short of force
# work, so more GPUs do not shorten MD there (jobs 22056047, 22088625); the
# wide MD has 1,275,000.
#
#   plain   the ordinary launch on the base node, without mscouple (run_plain,
#           lib.sh): MD on the node's GPUs, one rank each (GPU app context
#           first, so the by-slot placement gives its ranks the node-local
#           ranks 0..G-1 and `g G` one device each), DPD on every core but the
#           GPU ranks' and one (the core mscouple keeps for its manager, so
#           both runs use the same cores). Run alone first as the sizing job:
#           its md.log and dpd.log give each peer's time per exchange, which
#           decides whether growth over GPU nodes has anything to gain.
#   auto    the user's line, `-np auto` on both peers (GPU-node growth,
#           mscouple/README.md): MD starts on the node's GPUs, DPD on its
#           cores; the controller picks every GPU count and the satellites take
#           whole idle GPU nodes like the base node.
#   static  the auto line with --no-grow and one segment (a stop past the
#           run's end): mscouple's cost at the start count, as in E3.
#
# Environment: E4_DIR (default cluster/results/e4_<job id>), E4_RUNS (default
# "plain"; any of plain, auto, static, in the order given), E4_EXCHANGES
# (default 10000, the scripts' own length; a multiple of 10,000 scales their
# run lines as E3_EXCHANGES does), E4_BOUND_MS (default 100 ms per exchange
# plus 10 minutes per run), E4_INPUTS (default example_couette) and
# E4_KOKKOS (the GPU peer's Kokkos options, default
# "-k on g <GPUs> t 1 -sf kk -pk kokkos newton on neigh half": in.md's
# dpd/tstat needs half lists with newton on). The GPUs are the job's
# (CUDA_VISIBLE_DEVICES, lib_init's n_gpus). A run an earlier job with the
# same E4_DIR finished is kept when the settings match.
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

runs="${E4_RUNS:-plain}"
exchanges="${E4_EXCHANGES:-10000}"
bound_ms="${E4_BOUND_MS:-100}"
for value in "${exchanges}" "${bound_ms}"; do
    [[ "${value}" =~ ^[0-9]+$ ]] || { echo "e4.sh: '${value}' is not a whole number (E4_* settings)" >&2; exit 1; }
done
for run in ${runs}; do
    [[ "${run}" =~ ^(plain|auto|static)$ ]] || { echo "e4.sh: unknown run '${run}' (E4_RUNS: plain, auto, static)" >&2; exit 1; }
done
stamp="${SLURM_JOB_ID:-local_$(date +%Y%m%d_%H%M%S)}"
lib_init "${E4_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/results/e4_${stamp}}" e4
source_dir="$(cd "${E4_INPUTS:-${repo_root}/example_couette}" && pwd)"
[[ -f "${source_dir}/in.md" && -f "${source_dir}/in.dpd" ]] || { log "no in.md and in.dpd in ${source_dir}"; exit 1; }
(( n_gpus >= 1 )) || { log "no GPU in this job (CUDA_VISIBLE_DEVICES, nvidia-smi): E4 needs a GPU node"; exit 1; }
read -r -a kokkos_opts <<< "${E4_KOKKOS:--k on g ${n_gpus} t 1 -sf kk -pk kokkos newton on neigh half}"

job_files=(env.txt code_md5.txt git_diff.txt slurm_env.txt scontrol.txt alloc.json gpus.txt gpus.strace gpu_nodes.txt
           settings.json satellite_nodes.txt satellites.txt inputs.diff)
lib_keep_earlier "${job_files[@]}"

# the job's slots on its node and mscouple's reading of them: GPUs per node and the manager's core
slurm_gap
python -m mscouple.allocation --fixed-ranks "${n_gpus}" --no-grow > "${out_dir}/alloc.json"
read -r slots reserve < <(python -c "import json, sys; a = json.load(open(sys.argv[1]))
print(a['detect']['first_node'], a['manager_core']['reserve'])" "${out_dir}/alloc.json")
cpu_ranks=$(( slots - n_gpus - reserve ))   # DPD's ranks in the plain run: the cores mscouple's start gives it
(( cpu_ranks >= 1 )) || { log "the node's ${slots} slots leave no core for DPD beside ${n_gpus} GPU ranks"; exit 1; }

python -c 'import json, sys
s = dict(inputs=sys.argv[1], exchanges=int(sys.argv[2]), runs=sys.argv[3].split(), gpus=int(sys.argv[4]),
         cpu_ranks=int(sys.argv[5]), kokkos=sys.argv[6].split())
json.dump(s, open(sys.argv[7], "w"), indent=1)' \
    "${source_dir}" "${exchanges}" "${runs}" "${n_gpus}" "${cpu_ranks}" "${kokkos_opts[*]}" "${out_dir}/settings.json"
lib_guard_settings "plain auto static" "${job_files[@]}"

# the scripts as written, their one production run line scaled from 10,000 exchanges (e3.sh's copy)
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
        sys.exit(f"e4.sh: {src / name} has {len(runs)} run lines; expected its one production run")
    steps = int(runs[0].group(2))
    if steps * exchanges % SOURCE_EXCHANGES:
        sys.exit(f"e4.sh: {name}: run {steps} does not scale to {exchanges} exchanges")
    new = text[:runs[0].start(2)] + str(steps * exchanges // SOURCE_EXCHANGES) + text[runs[0].end(2):]
    (dst / name).write_text(new)
    diff += difflib.unified_diff(text.splitlines(True), new.splitlines(True), str(src / name), str(dst / name))
    for m in re.finditer(r"(?m)^\s*(?:read_data|read_restart|include|molecule\s+\S+)\s+(\S+)", text):
        needed.add(m.group(1))
for name in sorted(needed):
    if "$" in name or "/" in name:
        sys.exit(f"e4.sh: input '{name}' is not a plain file name beside the scripts; link it by hand")
    if not (src / name).exists():
        sys.exit(f"e4.sh: {src / name}, read by the scripts, is missing")
    link = dst / name
    if link.is_symlink() or link.exists():
        link.unlink()
    os.symlink(src / name, link)
pathlib.Path(diff_path).write_text("".join(diff))
PY

lib_provenance mscouple/*.py mscouple/src/* "${source_dir#"${repo_root}/"}"/in.* "${run_from}"/in.* cluster/env.sh \
    cluster/lib.sh cluster/e4.sh cluster/job_e4.slurm
# what the GPU ranks see and whether MPI can pass device memory (Kokkos asks MPIX_Query_cuda_support
# only with more than one GPU rank; a library that cannot answer needs -pk kokkos gpu/aware off)
cuda_starts=1
{
    echo "## nvidia-smi -L"; nvidia-smi -L 2>&1 || true
    echo "## nvidia-smi topo -m"; nvidia-smi topo -m 2>&1 || true
    echo "## CUDA_VISIBLE_DEVICES=${CUDA_VISIBLE_DEVICES:-}"
    echo "## ompi_info: CUDA support"; ompi_info --parsable --all 2>/dev/null | grep -i -E "cuda_support|mpi_built_with_cuda" || true
    # job 22036826's gpus.txt listed no CUDA transport and could not tell that from a failed ucx_info or
    # from another UCX than Open MPI's: the version, every transport, and the libraries Open MPI loads
    echo "## ucx_info -v (on PATH)"; ucx_info -v 2>&1 | head -3 || true
    echo "## ucx_info -d: transports"; ucx_info -d 2>&1 | grep -i -E "Transport:" | sort -u || true
    echo "## the UCX Open MPI loads (its pml ucx component, else libmpi)"
    ompi_prefix="$(dirname "$(dirname "$(command -v mpirun)")")"
    for lib in $(find "${ompi_prefix}/lib" -maxdepth 3 \( -name 'mca_pml_ucx.so' -o -name 'libmpi.so' \) 2>/dev/null); do
        echo "# ${lib}"; ldd "${lib}" 2>/dev/null | grep -E "libuc[pst]" || true
    done
    # whether CUDA starts here at all (job 22095741: nvidia-smi listed both P100s of node0005, and
    # every launch failed in Kokkos's first CUDA call); gpus.strace is the trace of a failed start
    lib_cuda_probe "${out_dir}/gpus.strace" || cuda_starts=0
} > "${out_dir}/gpus.txt" 2>&1
# the log names the tests and CUDA's return codes: job 22098545's said only that a test had failed
(( cuda_starts )) || log "warning: a CUDA start test failed on $(hostname -s):" \
    "$(lib_cuda_probe_results "${out_dir}/gpus.txt") (the record: the end of gpus.txt). The GPU peer may not start" \
    "on this node; cluster/job_gpu_probe.slurm probes other nodes"
# the partition's GPU nodes now (cores, GPUs, state, features): what growth could find
if [[ -n "${SLURM_JOB_PARTITION:-}" ]]; then
    slurm_gap
    sinfo -p "${SLURM_JOB_PARTITION}" -N -h -o '%N %c %G %t %f' 2>/dev/null | grep -i gpu > "${out_dir}/gpu_nodes.txt" || true
fi
lib_load_sampler
trap lib_stop_sampler EXIT
e4_start="$(date +%Y-%m-%dT%H:%M:%S)"     # sacct's window for the satellites

bound=$(( exchanges * bound_ms / 1000 + 600 ))
log "E4: inputs ${source_dir} at ${exchanges} exchanges (inputs.diff); runs ${runs}; ${n_gpus} GPU(s), ${slots} slots," \
    "manager core reserved ${reserve}; plain runs ${n_gpus} md GPU ranks and ${cpu_ranks} dpd ranks; each run bounded" \
    "at ${bound} s"
log "gpu ${gpu_lmp} ${kokkos_opts[*]}; cpu ${cpu_lmp}"
if [[ " ${runs} " == *" auto "* && "$(basename "${source_dir}")" == example_couette ]] && (( exchanges < 50000 )); then
    # job 22036826: at 10,000 exchanges (about 4 min) every consult held, since a growth must repay
    # the acquisition bound (about 6 min on Palmetto 2 until the run measures one)
    log "note: auto at ${exchanges} exchanges may never grow (it needed about 16,800 at 24 ms per exchange);" \
        "E4_EXCHANGES=50000 is E3's length"
fi
case "$(mpirun --version 2>/dev/null | head -1)" in
    *"Open MPI) 4."*) bindings=(--report-bindings) ;;
    *"Open MPI)"*)    bindings=(--display bind) ;;
    *)                bindings=() ;;
esac

for run in ${runs}; do
    case "${run}" in
        plain)
            # GPU peer first, each log named as the manager names it
            run_plain plain "${bound}" "${mpi_opts[@]}" "${bindings[@]}" \
                -np "${n_gpus}" "${gpu_lmp}" -log md.log "${kokkos_opts[@]}" -in in.md \
                : -np "${cpu_ranks}" "${cpu_lmp}" -log dpd.log -in in.dpd
            ;;
        auto)
            slurm_gap
            python -m mscouple.allocation --fixed-ranks "${n_gpus}" > "${out_dir}/alloc_grow.json" || true
            run_mscouple auto "${bound}" "${mpi_opts[@]}" "${bindings[@]}" \
                -np auto "${gpu_lmp}" "${kokkos_opts[@]}" -in in.md : -np auto "${cpu_lmp}" -in in.dpd
            # satellites still held when the run ended (a crash): none outlives the job
            scancel --user="${USER}" --name="mscouple-${SLURM_JOB_ID:-none}" 2>/dev/null || true
            satellite_record auto "${e4_start}"
            ;;
        static)
            run_mscouple static "${bound}" --no-grow --boundaries $(( 2 * exchanges )) "${mpi_opts[@]}" "${bindings[@]}" \
                -np auto "${gpu_lmp}" "${kokkos_opts[@]}" -in in.md : -np auto "${cpu_lmp}" -in in.dpd
            ;;
    esac
done
log "E4 done: ${out_dir}"
